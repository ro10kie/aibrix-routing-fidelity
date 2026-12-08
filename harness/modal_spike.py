"""The Modal spike of docs/design.md, section 5.9, P4a: two vLLM engines on
Modal GPUs, reached by the laptop's gateway through TCP tunnels and a stand-in
pod per engine. A check of the setup, not a result.

It passes if:
  1. each of two containers on Modal serves vLLM on a GPU with its three ports
     behind three tunnels;
  2. the gateway subscribes to both engines through their stand-in pods, and
     each startup replay succeeds;
  3. a new prompt sent straight to one engine, then through the gateway, is
     scored 100 on that engine's pod and 0 on the other, goes to that engine,
     and its cached_tokens show the hit;
  4. the same check, with a new prompt every minute for 30 minutes,
     alternating the engines, passes every time, and the gateway logs no
     `Missed` line for either engine;
  5. when one engine's vLLM process on Modal is killed, its stand-in's
     container restarts in place, and the gateway logs `Unsubscribed` and then
     `Subscribed` for that pod.

The local vLLM engines (cluster/vllm) serve the same model name, so they are
scaled to 0 for the spike and back to 2 after it; the gateway runs
cluster/aibrix-kvsync-blend-v5 during it and cluster/aibrix-kvsync after it.

Usage:
    uv run python -m harness.modal_spike --minutes 30 --out runs/modal-spike
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from harness import evictcheck
from harness.cluster import Kube, parse_block_size, parse_route_logs
from harness.evictcheck import MULTI_STRATEGY
from harness.replay import REPO, gateway_port, send_chat

MODEL = "HuggingFaceTB/SmolLM2-135M-Instruct"
SERVED = "smollm2-135m"
ENGINES = ("e0", "e1")
STANDIN_LABEL = "app=vllm-modal"
SOCAT_IMAGE = "alpine/socat:1.8.0.3"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def standin_manifest(name: str, tunnels: dict, served: str = SERVED) -> dict:
    """A pod that looks like a vLLM engine to the gateway and forwards its three
    ports to the engine's tunnels. Its container exits when the engine stops
    answering /health, so that the kubelet restarts it in place."""
    h_host, h_port = tunnels["http"]
    p_host, p_port = tunnels["pub"]
    r_host, r_port = tunnels["replay"]
    health = f"wget -q -T 5 -O /dev/null http://{h_host}:{h_port}/health"
    script = ("trap 'exit 0' TERM; "
              f"socat TCP-LISTEN:8000,fork,reuseaddr TCP:{h_host}:{h_port} & "
              f"socat TCP-LISTEN:5557,fork,reuseaddr TCP:{p_host}:{p_port} & "
              f"socat TCP-LISTEN:5558,fork,reuseaddr TCP:{r_host}:{r_port} & "
              # Wait until the engine answers (it may be starting again), then
              # exit only after four failed probes in a row (about 30 s).
              f"until {health}; do sleep 2; done; fails=0; "
              f"while [ $fails -lt 4 ]; do if {health}; then fails=0; else fails=$((fails+1)); fi; sleep 2; done; "
              "echo engine stopped answering; exit 1")
    return {
        "apiVersion": "v1", "kind": "Pod",
        "metadata": {"name": f"modal-{name}", "namespace": "default",
                     "labels": {"app": "vllm-modal", "model.aibrix.ai/name": served,
                                "model.aibrix.ai/port": "8000", "model.aibrix.ai/engine": "vllm",
                                "model.aibrix.ai/kv-events-enabled": "true"}},
        "spec": {"restartPolicy": "Always", "terminationGracePeriodSeconds": 1, "containers": [{
            "name": "standin", "image": SOCAT_IMAGE, "command": ["sh", "-c", script],
            "ports": [{"name": "http", "containerPort": 8000}, {"name": "kv-events", "containerPort": 5557},
                      {"name": "kv-replay", "containerPort": 5558}],
            "readinessProbe": {"httpGet": {"path": "/health", "port": 8000}, "periodSeconds": 5,
                               "timeoutSeconds": 5, "failureThreshold": 3}}]},
    }


def check_record(record: dict | None, target: str, pods: list[str], cached: int | None, prompt_tokens: int,
                 block_size: int) -> dict:
    """Criterion 3 for one request: the engine that holds the prompt is scored
    100 and the other 0, the request goes there, and cached_tokens show the hit."""
    if record is None:
        return {"ok": False, "why": "no routing record"}
    raw = record.get("prefix_cache_raw") or {}
    others = [p for p in pods if p != target]
    full = (prompt_tokens - 1) // block_size * block_size  # vLLM never reuses a prompt's last token
    ok = (record.get("target_pod") == target and raw.get(target) == 100.0
          and all(raw.get(p) == 0.0 for p in others) and cached == full)
    return {"ok": ok, "target": record.get("target_pod"), "raw": raw, "cached_tokens": cached, "expected_cached": full}


def kubectl(context: str, *args: str, stdin: str | None = None, timeout_s: float = 900) -> str:
    """kubectl, bounded in time; the longest waits it is given are 10 minutes."""
    return subprocess.run(["kubectl", "--context", context, *args], input=stdin, check=True,
                          capture_output=True, text=True, timeout=timeout_s).stdout


def engine_url(tunnels: dict) -> str:
    host, port = tunnels["http"]
    return f"http://{host}:{port}"


def http_ok(url: str, timeout: float = 5) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def direct_chat(tunnels: dict, messages: list[dict]) -> dict:
    body = json.dumps({"model": SERVED, "messages": messages, "max_tokens": 4, "temperature": 0}).encode()
    req = urllib.request.Request(engine_url(tunnels) + "/v1/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def prompt(i: int, block_size: int, tunnels: dict) -> list[dict]:
    """A new prompt of several blocks whose token count is not a multiple of the block size."""
    text = " ".join(f"Note {k} of spike {i} at {time.time():.0f}: record {k * 37} sits on shelf {k * 11}."
                    for k in range(40))
    msgs = [{"role": "system", "content": text}, {"role": "user", "content": "Which shelf holds record 74?"}]
    for _ in range(8):
        body = json.dumps({"model": SERVED, "messages": msgs}).encode()
        req = urllib.request.Request(engine_url(tunnels) + "/tokenize", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            n = json.loads(r.read())["count"]
        if n % block_size:
            return msgs
        msgs[-1]["content"] += " please"
    raise RuntimeError("could not move the prompt off a multiple of the block size")


class Spike:
    def __init__(self, args):
        self.args = args
        self.kube = Kube(args.context)
        self.out: dict = {"type": "modal_spike", "started_utc": _now(), "criteria": {}, "checks": [], "notes": []}
        self.replicas_before: int | None = None
        self.cluster_changed = False

    def log(self, msg: str) -> None:
        print(f"[{_now()}] {msg}", flush=True)

    # -- the cluster ------------------------------------------------------------

    def setup_cluster(self) -> None:
        c = self.args.context
        kubectl(c, "-n", "default", "delete", "pod", "-l", STANDIN_LABEL, "--ignore-not-found", "--wait=true")
        self.replicas_before = int(kubectl(c, "-n", "default", "get", "deployment/vllm-smollm2",
                                           "-o", "jsonpath={.spec.replicas}") or 0)
        self.cluster_changed = True
        kubectl(c, "-n", "default", "scale", "deployment/vllm-smollm2", "--replicas=0")
        kubectl(c, "apply", "-k", str(REPO / "cluster/aibrix-kvsync-blend-v5"), "--server-side", "--force-conflicts")
        kubectl(c, "-n", "aibrix-system", "rollout", "status", "--timeout=5m", "deployment/aibrix-gateway-plugins")

    def restore_cluster(self) -> None:
        """Each step on its own, so one failure does not skip the others."""
        if not self.cluster_changed:
            return
        c = self.args.context
        steps = [["-n", "default", "delete", "pod", "-l", STANDIN_LABEL, "--ignore-not-found", "--wait=true"],
                 ["apply", "-k", str(REPO / "cluster/aibrix-kvsync"), "--server-side", "--force-conflicts"],
                 ["-n", "default", "scale", "deployment/vllm-smollm2", f"--replicas={self.replicas_before or 2}"]]
        for step in steps:
            try:
                kubectl(c, *step)
            except Exception as e:  # recorded; the others still run
                self.out["notes"].append(f"restore {' '.join(step[:3])}: {type(e).__name__}: {e}")

    def standin_restarts(self) -> dict:
        try:
            items = json.loads(kubectl(self.args.context, "-n", "default", "get", "pods", "-l", STANDIN_LABEL,
                                       "-o", "json"))["items"]
            return {p["metadata"]["name"]: p["status"]["containerStatuses"][0]["restartCount"] for p in items}
        except Exception as e:
            return {"error": f"{type(e).__name__}: {e}"}

    # -- the engines ------------------------------------------------------------

    def wait_engines(self, state, calls: dict, timeout_s: float) -> dict:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            for n, call in calls.items():
                from modal.exception import TimeoutError as ModalTimeout
                try:
                    result = call.get(timeout=0)
                except (ModalTimeout, TimeoutError):  # still running
                    continue
                raise RuntimeError(f"engine {n} ended before it was up: {result}")
            tunnels = {n: state.get(n) for n in ENGINES}
            for n, t in tunnels.items():
                if t and t.get("restarts"):
                    raise RuntimeError(f"engine {n} restarted before it was up: {t}")
            if all(tunnels.values()) and all(http_ok(engine_url(t) + "/health") for t in tunnels.values()):
                return tunnels
            time.sleep(10)
        raise RuntimeError("the engines on Modal did not come up in time")

    def wait_processed(self, pod: str, since_line: int, timeout_s: float = 15) -> tuple[float | None, int]:
        """Seconds until the gateway logs a processed batch from `pod` after line `since_line`."""
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout_s:
            lines = self.kube.gateway_logs(self.out["started_utc"])
            facts = evictcheck.log_facts(lines, [pod])
            if any(i >= since_line and p == pod for i, p, _ in facts["processed"]):
                return round(time.monotonic() - t0, 2), len(lines)
            time.sleep(0.5)
        return None, since_line

    def one_check(self, i: int, engine: str, tunnels: dict, block_size: int) -> dict:
        pods = [f"modal-{n}" for n in ENGINES]
        c: dict = {"i": i, "engine": engine, "utc": _now(), "standin_restarts": self.standin_restarts()}
        try:
            msgs = prompt(i, block_size, tunnels[engine])
            mark = len(self.kube.gateway_logs(self.out["started_utc"]))
            direct_chat(tunnels[engine], msgs)
            c["event_delay_s"], _ = self.wait_processed(f"modal-{engine}", mark)
            with gateway_port(self.kube) as gw:
                res = send_chat(gw, SERVED, msgs, 4)
            time.sleep(2)
            routes = parse_route_logs(self.kube.gateway_logs(self.out["started_utc"]), datetime.now(timezone.utc).year)
            recs = [r for r in routes.get(res.get("request_id") or "", []) if r.get("msg") == MULTI_STRATEGY]
            c.update(check_record(recs[-1] if recs else None, f"modal-{engine}", pods, res.get("cached_tokens"),
                                  res.get("prompt_tokens") or 0, block_size))
            c.update(status=res.get("status"), request_id=res.get("request_id"), error=res.get("error"))
        except Exception as e:  # recorded as a failed check; the spike goes on
            c.update(ok=False, error=f"{type(e).__name__}: {e}")
        self.out["checks"].append(c)
        self.log(f"check {i} via {engine}: ok={c.get('ok')} target={c.get('target')} raw={c.get('raw')} "
                 f"cached={c.get('cached_tokens')}/{c.get('expected_cached')} event_delay={c.get('event_delay_s')} "
                 f"error={c.get('error')}")
        return c

    # -- the spike --------------------------------------------------------------

    def criteria(self, state, calls: dict) -> None:
        a = self.args
        pods = [f"modal-{n}" for n in ENGINES]
        tunnels = self.wait_engines(state, calls, a.engine_timeout_s)
        self.out["gpus"] = {n: t.get("gpu") for n, t in tunnels.items()}
        self.out["criteria"]["1_three_tunnels_each"] = all(
            all(k in t for k in ("http", "pub", "replay")) and "L4" in (t.get("gpu") or "") for t in tunnels.values())
        block_size = parse_block_size(urllib.request.urlopen(
            engine_url(tunnels["e0"]) + "/metrics", timeout=10).read().decode())
        self.out["block_size"] = block_size
        self.setup_cluster()
        for n in ENGINES:
            kubectl(a.context, "apply", "-f", "-", stdin=json.dumps(standin_manifest(n, tunnels[n])))
        kubectl(a.context, "-n", "default", "wait", "--for=condition=Ready", "pod", "-l", STANDIN_LABEL,
                "--timeout=5m")
        time.sleep(10)
        facts = evictcheck.log_facts(self.kube.gateway_logs(self.out["started_utc"]), pods)
        self.out["criteria"]["2_subscribed_and_replayed"] = all(
            facts["subscribed"].get(p) and any(x["pod"] == p for x in facts["replayed"]) for p in pods)
        first = self.one_check(0, "e0", tunnels, block_size)
        self.out["criteria"]["3_direct_then_gateway"] = bool(first.get("ok"))
        deadline = time.monotonic() + a.minutes * 60
        i = 1
        while time.monotonic() < deadline:
            time.sleep(60)
            self.one_check(i, ENGINES[i % 2], tunnels, block_size)
            i += 1
        facts = evictcheck.log_facts(self.kube.gateway_logs(self.out["started_utc"]), pods)
        missed = [b for b in facts["bad"] if "Missed" in b]
        self.out["missed_lines"] = missed
        self.out["standin_restarts_after_checks"] = self.standin_restarts()
        self.out["criteria"]["4_all_checks_no_missed"] = all(c.get("ok") for c in self.out["checks"]) and not missed
        # 5: kill one engine's vLLM process group.
        rc0 = self.standin_restarts().get("modal-e0")
        kill_utc = _now()
        state["e0:command"] = "kill"
        self.log("killed vLLM on e0; waiting for the stand-in to restart and the engine to return")
        deadline = time.monotonic() + a.engine_timeout_s
        rc1, ready = rc0, False
        while time.monotonic() < deadline:
            try:
                pod = json.loads(kubectl(a.context, "-n", "default", "get", "pod", "modal-e0", "-o", "json"))
                rc1 = pod["status"]["containerStatuses"][0]["restartCount"]
                ready = any(c["type"] == "Ready" and c["status"] == "True" for c in pod["status"].get("conditions", []))
            except Exception as e:
                self.out["notes"].append(f"criterion 5 poll: {type(e).__name__}: {e}")
            if isinstance(rc0, int) and rc1 > rc0 and ready:
                break
            time.sleep(5)
        time.sleep(10)
        lines = self.kube.gateway_logs(kill_utc)
        unsub = next((i for i, l in enumerate(lines) if "Unsubscribed from KV events for pod default/modal-e0" in l), None)
        sub = next((i for i, l in enumerate(lines) if "Subscribed to KV events for pod default/modal-e0 " in l
                    and unsub is not None and i > unsub), None)
        self.out["kill"] = {"utc": kill_utc, "restart_count": [rc0, rc1], "ready_after": ready,
                            "unsubscribed_line": unsub, "subscribed_line": sub}
        self.out["criteria"]["5_restart_seen"] = (isinstance(rc0, int) and rc1 > rc0 and ready
                                                  and unsub is not None and sub is not None)

    def run(self) -> int:
        from harness.modal_engines import APP, STATE, serve
        import modal
        import signal

        def interrupt(signum, frame):
            raise KeyboardInterrupt(f"signal {signum}")

        signal.signal(signal.SIGTERM, interrupt)
        signal.signal(signal.SIGHUP, interrupt)
        aborted = None
        try:
            with modal.enable_output(), APP.run():
                self.log(f"Modal app {APP.app_id}; if this script dies, stop it with: uv run modal app stop {APP.app_id}")
                self.out["app_id"] = APP.app_id
                for n in ENGINES:
                    STATE.pop(n, None)
                    STATE.pop(f"{n}:command", None)
                calls = {n: serve.spawn(n, MODEL, SERVED) for n in ENGINES}
                try:
                    self.criteria(STATE, calls)
                finally:
                    for n in ENGINES:
                        STATE[f"{n}:command"] = "stop"
                    for n, call in calls.items():
                        try:
                            self.out.setdefault("engines", {})[n] = call.get(timeout=180)
                        except Exception as e:  # recorded
                            self.out["notes"].append(f"{n}: {type(e).__name__}: {e}")
        except BaseException as e:  # KeyboardInterrupt included: recorded, then the cluster is put back
            aborted = f"{type(e).__name__}: {e}"
            self.out["notes"].append(f"aborted: {aborted}")
            self.log(f"aborted: {aborted}")
        finally:
            self.restore_cluster()
            self.out["finished_utc"] = _now()
            self.out["passed"] = sorted(k for k, v in self.out["criteria"].items() if v)
            self.args.out.mkdir(parents=True, exist_ok=True)
            path = self.args.out / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-modal-spike.json"
            path.write_text(json.dumps(self.out, indent=1))
            self.log(f"criteria: {self.out['criteria']}; wrote {path}")
        all_pass = len(self.out["criteria"]) == 5 and all(self.out["criteria"].values())
        return 0 if all_pass and not aborted else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--minutes", type=float, default=30.0, help="criterion 4: minutes of checks, one a minute")
    ap.add_argument("--engine-timeout-s", type=float, default=1800.0)
    ap.add_argument("--context", default="kind-aibrix-rf")
    ap.add_argument("--out", type=Path, default=REPO / "runs" / "modal-spike")
    return Spike(ap.parse_args(argv)).run()


if __name__ == "__main__":
    sys.exit(main())
