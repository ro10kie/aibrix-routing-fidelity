"""The validation on GPU engines (docs/design.md, section 5.12): the laptop's
restart, evict and evict-reset scenarios, run with two vLLM engines on Modal L4
GPUs behind stand-in pods (the setup of the Modal spike, section 5.9, P4a).

One session starts both engines once and runs a list of scenario runs:
  smoke  restart, evict and evict-reset with seed 0 each; not results;
  runs   each scenario with seeds 0, 1 and 2; a run that is not valid is
         repeated with seed 3, then 4, at most twice per scenario.

Before each run both stand-in pods are deleted, both engines get `kill` (vLLM
starts again with an empty cache and a publisher at sequence 0), and the
stand-ins are created again once both engines answer. The restart fault is
`kill` on the engine behind the pod that served prefix 0 (modal_kill below),
seen by the cluster as a restart of the stand-in's container. The cache reset
is a command that the engine's container sends to vLLM on localhost: vLLM's
development endpoints are not reachable through the tunnel
(harness/allowproxy.py).

Each run file ends with a modal_check row: whether the engines restarted only
as the run meant them to, and whether the gateway runs the pinned build. A run
is valid when its verification row is valid and that row has no problem.

Usage:
    uv run python -m harness.modal_validate smoke --out runs/gpu-smoke
    uv run python -m harness.modal_validate runs --out runs/gpu-validate
    uv run python -m harness.modal_validate table --laptop <laptop run files> --gpu <GPU run files>
    uv run python -m harness.modal_validate timing <run files>
"""

from __future__ import annotations

import argparse
import json
import re
import signal
import subprocess
import sys
import time
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from harness import evict, evictcheck, faults, scenario
from harness.cluster import Kube
from harness.modal_spike import engine_url, http_ok, kubectl, standin_manifest
from harness.replay import REPO

MODEL = "HuggingFaceTB/SmolLM2-135M-Instruct"
REVISION = "12fd25f77366fa6b3b4b768ec3050bf629380bac"  # huggingface.co, 2026-12-08
SERVED = "smollm2-135m"
ENGINES = ("e0", "e1")
SELECTOR = "app=vllm-modal"
CONTAINER = faults.ENGINE_CONTAINER  # the stand-in's container is named as an engine's, for harness/verify.py
BLOCK_SIZE, NUM_BLOCKS = 64, 128
ENGINE_EXTRA = [f"--num-gpu-blocks-override={NUM_BLOCKS}", "--enable-per-request-metrics"]
SCENARIOS = ("restart", "evict", "evict-reset")
SEEDS, SPARE_SEEDS = (0, 1, 2), (3, 4)
LOCAL_ENGINES = "deployment/vllm-smollm2"
ENGINE_TIMEOUT_S = 0.0  # the engine containers' time limit (harness/modal_engines.py), set when a session starts
MIN_LEFT_FOR_A_RUN_S = 25 * 60  # no run starts with less of it left

_STATE = None  # the engines' modal.Dict while a session runs


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def pod_of(engine: str, generation: int) -> str:
    """A stand-in's pod name: new for every run, as a recreated engine pod's is
    on the laptop, so that no log line of an earlier run's pod matches it."""
    return f"modal-{engine}-g{generation}"


def engine_of(pod: str) -> str:
    return pod.split("-")[1]


def standin(engine: str, tunnels: dict, generation: int) -> dict:
    m = standin_manifest(engine, tunnels, SERVED)
    m["metadata"]["name"] = pod_of(engine, generation)
    m["spec"]["containers"][0]["name"] = CONTAINER
    return m


_CACHE_INFO = re.compile(r"^vllm:cache_config_info\{([^}]*)\}", re.M)


def cache_facts(metrics_text: str) -> dict[str, str]:
    """The labels of vllm:cache_config_info."""
    m = _CACHE_INFO.search(metrics_text)
    return dict(re.findall(r'(\w+)="([^"]*)"', m.group(1))) if m else {}


def cache_line(facts: dict[str, str]) -> list[str]:
    """The evidence of section 5.12 that an engine's KV cache has the run's size,
    as the one line evictcheck.validity looks for; empty if it has not."""
    if facts.get("block_size") == str(BLOCK_SIZE) and facts.get("num_gpu_blocks") == str(NUM_BLOCKS):
        return [f"vllm:cache_config_info block_size={BLOCK_SIZE} num_gpu_blocks={NUM_BLOCKS}"]
    return []


def engine_counts(state) -> dict[str, dict]:
    """Each engine's restarts and unasked exits, as its container reports them."""
    out = {}
    for e in ENGINES:
        info = state.get(e) or {}
        out[e] = {"restarts": info.get("restarts"), "unasked": info.get("unasked")}
    return out


def restart_problems(before: dict, after: dict, killed: list[str]) -> list[str]:
    """Section 5.12: each engine in `killed` restarted once during the run, the
    others not at all, and none exited without being told to."""
    problems = []
    for e in ENGINES:
        a, b = before.get(e) or {}, after.get(e) or {}
        if a.get("restarts") is None or b.get("restarts") is None:
            problems.append(f"engine {e}: restarts not recorded")
            continue
        want = 1 if e in killed else 0
        if b["restarts"] - a["restarts"] != want:
            problems.append(f"engine {e}: restarted {b['restarts'] - a['restarts']} times, expected {want}")
        if b.get("unasked") != a.get("unasked") and b.get("unasked"):
            problems.append(f"engine {e}: exited without being told to")
    return problems


def modal_kill(kube: Kube, pod_name: str, container: str = CONTAINER, timeout_s: float = 900) -> dict:
    """The restart fault of section 5.12: kill vLLM's process group on the engine
    behind `pod_name`, then wait until the stand-in's container has restarted
    and the pod is Ready."""
    engine = engine_of(pod_name)
    pod = kube.pod_json(pod_name)
    before = faults.restart_count(pod, container)
    engine_before = dict(_STATE.get(engine) or {})
    injected = faults._now()
    _STATE[f"{engine}:command"] = "kill"
    after = faults._wait_pod(kube, pod_name,
                             lambda p: faults.restart_count(p, container) > before and faults.is_ready(p),
                             timeout_s, f"stand-in {container} did not restart and become ready")
    rec = faults._restart_record("modal_kill", pod_name, container, pod, after, injected, faults._now())
    engine_after = dict(_STATE.get(engine) or {})
    rec.update(engine=engine, engine_restarts=[engine_before.get("restarts"), engine_after.get("restarts")],
               engine_unasked=[engine_before.get("unasked"), engine_after.get("unasked")])
    return rec


class ModalEvictRunner(evict.Runner):
    """section 5.10's runner, with the engines on Modal."""

    def __init__(self, args, session: "GpuSession"):
        super().__init__(args)
        self.session = session

    def recreate_engines(self) -> list[str]:
        return self.session.prepare()

    def engine_setup_lines(self) -> dict[str, list[str]]:
        return {p: cache_line(cache_facts(self.kube.engine_metrics(p))) for p in self.pods}

    def reset_engine(self, pod: str, port: int) -> tuple[bool, str | None]:
        return self.session.reset(pod)


def run_valid(rows: list[dict]) -> tuple[bool, list[str]]:
    """A run is valid when its verification row is valid and its modal_check row has no problem."""
    ver = next((r for r in rows if r.get("type") == "verification"), None)
    chk = next((r for r in rows if r.get("type") == "modal_check"), None)
    problems = list((ver or {}).get("problems") or ([] if ver else ["no verification row"]))
    problems += (chk or {}).get("problems", []) if chk else ["no modal_check row"]
    return bool(ver and ver.get("valid")) and not problems, problems


def read_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def plan(mode: str) -> list[tuple[str, int]]:
    """The first runs of a session; spares are added as runs fail."""
    if mode == "smoke":
        return [(k, 0) for k in SCENARIOS]
    return [(k, s) for k in SCENARIOS for s in SEEDS]


class GpuSession:
    def __init__(self, args):
        self.args = args
        self.kube = Kube(args.context)
        self.tunnels: dict[str, dict] = {}
        self.out: dict = {"type": "gpu_session", "mode": args.mode, "started_utc": _now(), "runs": [], "notes": []}
        self.replicas_before: int | None = None
        self.cluster_changed = False
        self.generation = int(time.time()) % 100_000  # pod names differ from any earlier session's
        self.prepared_counts: dict | None = None

    def log(self, msg: str) -> None:
        print(f"[{_now()}] {msg}", flush=True)

    # -- the cluster ------------------------------------------------------------

    def setup_cluster(self) -> None:
        c = self.args.context
        kubectl(c, "-n", "default", "delete", "pod", "-l", SELECTOR, "--ignore-not-found", "--wait=true")
        self.replicas_before = int(kubectl(c, "-n", "default", "get", LOCAL_ENGINES,
                                           "-o", "jsonpath={.spec.replicas}") or 0)
        self.cluster_changed = True
        kubectl(c, "-n", "default", "scale", LOCAL_ENGINES, "--replicas=0")
        kubectl(c, "apply", "-k", str(REPO / "cluster/aibrix-kvsync-blend-v5"), "--server-side", "--force-conflicts")
        kubectl(c, "-n", "aibrix-system", "rollout", "status", "--timeout=5m", "deployment/aibrix-gateway-plugins")
        deadline = time.monotonic() + 300
        while self.kube.pods("app=vllm-smollm2"):
            if time.monotonic() > deadline:
                raise RuntimeError("the local engine pods did not go away")
            time.sleep(3)

    def restore_cluster(self) -> None:
        """Each step on its own, so one failure does not skip the others."""
        if not self.cluster_changed:
            return
        c = self.args.context
        steps = [["-n", "default", "delete", "pod", "-l", SELECTOR, "--ignore-not-found", "--wait=true"],
                 ["apply", "-k", str(REPO / "cluster/aibrix-kvsync"), "--server-side", "--force-conflicts"],
                 ["-n", "default", "scale", LOCAL_ENGINES,
                  f"--replicas={2 if self.replicas_before is None else self.replicas_before}"]]
        for step in steps:
            try:
                kubectl(c, *step)
            except Exception as e:  # recorded; the others still run
                self.out["notes"].append(f"restore {' '.join(step[:3])}: {type(e).__name__}: {e}")

    # -- the engines ------------------------------------------------------------

    def wait_engines(self, calls: dict, timeout_s: float) -> None:
        from modal.exception import TimeoutError as ModalTimeout
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            for n, call in calls.items():
                try:
                    result = call.get(timeout=0)
                except (ModalTimeout, TimeoutError):  # still running
                    continue
                raise RuntimeError(f"engine {n} ended before it was up: {result}")
            info = {n: _STATE.get(n) for n in ENGINES}
            if all(info.values()) and all(http_ok(engine_url(t) + "/health") for t in info.values()):
                self.tunnels = info
                return
            time.sleep(10)
        raise RuntimeError("the engines on Modal did not come up in time")

    def check_engines(self) -> list[str]:
        """Both engines on an L4, with the KV cache of section 5.12."""
        problems = []
        facts = {}
        for n, t in self.tunnels.items():
            if "L4" not in (t.get("gpu") or ""):
                problems.append(f"engine {n} is not on an L4: {t.get('gpu')}")
            text = urllib.request.urlopen(engine_url(t) + "/metrics", timeout=30).read().decode()
            facts[n] = cache_facts(text)
            if not cache_line(facts[n]):
                problems.append(f"engine {n}: cache {facts[n]}")
        self.out["engines"] = {n: {"gpu": t.get("gpu"), "cache": facts.get(n), "args": t.get("args")}
                               for n, t in self.tunnels.items()}
        return problems

    def prepare(self) -> list[str]:
        """Empty caches and new stand-in pods for a run (section 5.12, "Before
        each run"). Returns the stand-ins' UIDs before."""
        c = self.args.context
        before = [p.uid for p in self.kube.pods(SELECTOR)]
        kubectl(c, "-n", "default", "delete", "pod", "-l", SELECTOR, "--ignore-not-found", "--wait=true")
        counts = {e: (_STATE.get(e) or {}).get("restarts", 0) for e in ENGINES}
        for e in ENGINES:
            _STATE[f"{e}:command"] = "kill"
        deadline = time.monotonic() + self.args.engine_timeout_s
        while time.monotonic() < deadline:
            info = {e: _STATE.get(e) or {} for e in ENGINES}
            if all(info[e].get("restarts", 0) > counts[e] for e in ENGINES) and \
                    all(http_ok(engine_url(self.tunnels[e]) + "/health") for e in ENGINES):
                break
            time.sleep(5)
        else:
            raise RuntimeError("the engines did not come back after kill")
        self.generation += 1
        for e in ENGINES:
            kubectl(c, "apply", "-f", "-", stdin=json.dumps(standin(e, self.tunnels[e], self.generation)))
        kubectl(c, "-n", "default", "wait", "--for=condition=Ready", "pod", "-l", SELECTOR, "--timeout=10m")
        # The engines' restart counts from here on belong to the run (modal_check).
        self.prepared_counts = engine_counts(_STATE)
        return before

    def wait_subscribed(self, since: str, timeout_s: float = 180) -> None:
        pods = [pod_of(e, self.generation) for e in ENGINES]
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            facts = evictcheck.log_facts(self.kube.gateway_logs(since), pods)
            if all(p in facts["subscribed"] for p in pods) and \
                    all(any(x["pod"] == p and x["from"] == 0 for x in facts["replayed"]) for p in pods):
                return
            time.sleep(2)
        raise RuntimeError("the gateway did not subscribe to both stand-ins in time")

    def reset(self, pod: str) -> tuple[bool, str | None]:
        """The reset of evict-reset, as a command to the engine's container."""
        e = engine_of(pod)
        _STATE.pop(f"{e}:reset", None)
        _STATE[f"{e}:command"] = "reset"
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            reply = _STATE.get(f"{e}:reset")
            if reply:
                self.out.setdefault("resets", []).append({"pod": pod, **reply})
                self.last_reset = {"pod": pod, **reply}
                if reply.get("status") != 200:
                    return False, f"reset: {reply}"
                try:
                    return bool(json.loads(reply.get("reply") or "{}").get("success")), None
                except json.JSONDecodeError:
                    return False, f"reset reply is not JSON: {reply.get('reply')!r}"
            time.sleep(0.5)
        return False, "no reply to the reset command in 90 s"

    # -- the runs ---------------------------------------------------------------

    def run_restart(self, seed: int, out: Path) -> Path | None:
        since = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.prepare()
        self.wait_subscribed(since)
        t0 = time.time()
        argv = ["modal_kill", "--seed", str(seed), "--engine-selector", SELECTOR, "--gateway-image", "nightly",
                "--ready-timeout-s", str(self.args.engine_timeout_s), "--context", self.args.context,
                "--model", SERVED, "--out", str(out)]
        scenario.main(argv)
        files = [p for p in out.glob("*-scenario-modal_kill.jsonl") if p.stat().st_mtime >= t0 - 1]
        return max(files, key=lambda p: p.stat().st_mtime) if files else None

    def run_evict(self, kind: str, seed: int, out: Path) -> Path | None:
        args = evict.parser().parse_args([kind, "--seed", str(seed), "--engine-selector", SELECTOR,
                                          "--model", SERVED, "--context", self.args.context, "--out", str(out)])
        runner = ModalEvictRunner(args, self)
        runner.run()
        return getattr(runner, "path", None)

    def one_run(self, kind: str, seed: int) -> dict:
        out = self.args.out
        self.prepared_counts = None
        self.last_reset = None
        entry: dict = {"kind": kind, "seed": seed, "started_utc": _now()}
        self.log(f"run {kind} seed {seed}")
        try:
            path = self.run_restart(seed, out) if kind == "restart" else self.run_evict(kind, seed, out)
        except Exception as e:  # recorded; the run is not valid
            path = None
            entry["error"] = f"{type(e).__name__}: {e}"
        before, after = self.prepared_counts, engine_counts(_STATE)
        entry.update(file=str(path) if path else None, finished_utc=_now())
        if path:
            rows = read_rows(path)
            killed = [engine_of(r["pod"]) for r in rows if r.get("type") == "fault" and r.get("fault") == "modal_kill"]
            if kind == "restart" and not killed:
                killed_problem = ["no modal_kill fault row"]
            else:
                killed_problem = []
            try:
                cfg = self.kube.gateway_config()
                pinned = evict.gateway_image_problems(cfg)
            except Exception as e:
                pinned = [f"gateway configuration: {type(e).__name__}: {e}"]
            check = {"type": "modal_check", "engines_before": before, "engines_after": after,
                     "problems": killed_problem + pinned + (restart_problems(before, after, killed) if before
                                                            else ["engines not prepared for the run"]),
                     "proxy": {e: (_STATE.get(e) or {}).get("proxy_stats") for e in ENGINES},
                     "reset_reply": self.last_reset}
            with path.open("a") as f:
                f.write(json.dumps(check) + "\n")
            entry["valid"], entry["problems"] = run_valid(rows + [check])
        else:
            entry["valid"], entry["problems"] = False, [entry.get("error") or "no run file"]
        self.out["runs"].append(entry)
        self.log(f"run {kind} seed {seed}: valid={entry['valid']} problems={entry['problems'][:3]} file={entry['file']}")
        return entry

    def engines_alive(self, calls: dict) -> None:
        """Stop the session if an engine's container has ended, or if too little of
        the containers' time limit is left for another run."""
        from modal.exception import TimeoutError as ModalTimeout
        for n, call in calls.items():
            try:
                result = call.get(timeout=0)
            except (ModalTimeout, TimeoutError):  # still running
                continue
            raise RuntimeError(f"engine {n} has ended: {result}")
        left = ENGINE_TIMEOUT_S - (time.monotonic() - self.spawned)
        if left < MIN_LEFT_FOR_A_RUN_S:
            raise RuntimeError(f"only {left:.0f} s of the engines' time limit left")

    def runs(self, calls: dict) -> None:
        spares = {k: list(SPARE_SEEDS) if self.args.mode == "runs" else [] for k in SCENARIOS}
        for kind, seed in plan(self.args.mode):
            self.engines_alive(calls)
            entry = self.one_run(kind, seed)
            while not entry["valid"] and spares[kind]:  # at most two repeats per scenario
                self.engines_alive(calls)
                entry = self.one_run(kind, spares[kind].pop(0))

    # -- the session ------------------------------------------------------------

    def run(self) -> int:
        global _STATE
        import modal

        from harness.modal_engines import APP, STATE, TIMEOUT_S, serve

        global ENGINE_TIMEOUT_S
        ENGINE_TIMEOUT_S = TIMEOUT_S

        def interrupt(signum, frame):
            raise KeyboardInterrupt(f"signal {signum}")

        signal.signal(signal.SIGTERM, interrupt)
        signal.signal(signal.SIGHUP, interrupt)
        _STATE = STATE
        scenario.FAULTS["modal_kill"] = modal_kill
        aborted = None
        try:
            self.setup_cluster()  # before the GPUs start, so that they do not wait for it
            with modal.enable_output(), APP.run():
                self.log(f"Modal app {APP.app_id}; if this script dies, stop it with: uv run modal app stop {APP.app_id}")
                self.out["app_id"] = APP.app_id
                for n in ENGINES:
                    for key in (n, f"{n}:command", f"{n}:reset"):
                        STATE.pop(key, None)
                self.spawned = time.monotonic()
                calls = {n: serve.spawn(n, MODEL, SERVED, extra=ENGINE_EXTRA, revision=REVISION, dev_reset=True)
                         for n in ENGINES}
                try:
                    self.wait_engines(calls, self.args.engine_timeout_s)
                    problems = self.check_engines()
                    if problems:
                        raise RuntimeError(f"engines: {problems}")
                    self.runs(calls)
                finally:
                    for n in ENGINES:
                        STATE[f"{n}:command"] = "stop"
                    for n, call in calls.items():
                        try:
                            self.out.setdefault("engine_results", {})[n] = call.get(timeout=180)
                        except Exception as e:  # recorded
                            self.out["notes"].append(f"{n}: {type(e).__name__}: {e}")
        except BaseException as e:  # KeyboardInterrupt included: recorded, then the cluster is put back
            aborted = f"{type(e).__name__}: {e}"
            self.out["notes"].append(f"aborted: {aborted}")
            self.log(f"aborted: {aborted}")
        finally:
            self.restore_cluster()
            self.out["finished_utc"] = _now()
            self.args.out.mkdir(parents=True, exist_ok=True)
            path = self.args.out / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-gpu-session.json"
            path.write_text(json.dumps(self.out, indent=1, default=str))
            self.log(f"wrote {path}")
        ok = not aborted and self.out["runs"] and all(
            any(r["valid"] for r in self.out["runs"] if r["kind"] == k) for k in {r["kind"] for r in self.out["runs"]})
        return 0 if ok else 1


# -- reports --------------------------------------------------------------------

def kind_of(rows: list[dict]) -> str:
    run = rows[0]
    k = run.get("kind", "")
    return "restart" if k.startswith("scenario:") else k


def outcome(rows: list[dict]) -> dict:
    """What a run showed, in the terms section 5.12 compares."""
    kind = kind_of(rows)
    ver = next((r for r in rows if r.get("type") == "verification"), {})
    if kind == "restart":
        stale = ver.get("stale") or {}
        patterns = sorted({p.get("pattern") for p in (ver.get("patterns") or {}).values()})
        scores = [s.get("score") for s in ver.get("stale_scores") or []]
        return {"stale": stale.get("stale"), "routed_after": stale.get("routed"), "pattern": patterns,
                "stale_scores": scores}
    res = next((r for r in rows if r.get("type") == "evict_result"), {})
    c = res.get("counts") or {}
    out = {"types": c.get("type"), "view_victim": c.get("view_victim_pod"), "view_control": c.get("view_control_pod"),
           "misroute": c.get("misroute"), "lag": c.get("lag"), "unclassified": c.get("unclassified")}
    if kind == "evict-reset":
        first = res.get("first_probe_to_victim")
        probe = next((p for p in res.get("probes") or [] if p.get("index") == first), None)
        out.update(first_probe_to_victim=first, first_probe_kind=(probe or {}).get("kind"),
                   all_blocks_cleared_seqs=res.get("all_blocks_cleared_seqs"))
    return out


def table(laptop: list[Path], gpu: list[Path]) -> str:
    """One row per run file, laptop runs first, with its setup, validity and outcome.
    The outcome of a run that is not valid is left out."""
    cols = ["setup", "scenario", "seed", "valid", "outcome", "file", "problems"]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for setup, paths in (("laptop CPU", laptop), ("Modal L4", gpu)):
        for p in sorted(paths, key=lambda q: (kind_of(read_rows(q)), q.name)):
            rows = read_rows(p)
            if setup == "Modal L4":
                valid, problems = run_valid(rows)
            else:
                ver = next((r for r in rows if r.get("type") == "verification"), {})
                valid, problems = bool(ver.get("valid")), ver.get("problems") or []
            cells = [setup, kind_of(rows), rows[0]["args"].get("seed"), valid,
                     json.dumps(outcome(rows), sort_keys=True) if valid else "-", p.name,
                     "; ".join(problems)[:200] or "-"]
            lines.append("| " + " | ".join(str(c) for c in cells) + " |")
    return "\n".join(lines)


def timing(paths: list[Path]) -> dict:
    """Section 5.12, P4b: the engine's share of each request's time at the
    harness, from vLLM's per-request metrics."""
    shares = []
    for p in paths:
        for r in read_rows(p):
            m = r.get("engine_metrics") if r.get("type") in (None, "request") else None
            if not m or r.get("status") != 200 or not r.get("latency_s"):
                continue
            parts = [m.get("queue_time_ms"), m.get("time_to_first_token_ms"), m.get("generation_time_ms")]
            if any(x is None for x in parts):
                continue
            shares.append(sum(parts) / 1000 / r["latency_s"])
    shares.sort()
    if not shares:
        return {"requests": 0}
    return {"requests": len(shares), "median": round(shares[len(shares) // 2], 4), "max": round(shares[-1], 4),
            "over_half": sum(s > 0.5 for s in shares)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for mode in ("smoke", "runs"):
        s = sub.add_parser(mode)
        s.add_argument("--out", type=Path, default=REPO / "runs" / ("gpu-smoke" if mode == "smoke" else "gpu-validate"))
        s.add_argument("--engine-timeout-s", type=float, default=1200.0)
        s.add_argument("--context", default="kind-aibrix-rf")
    t = sub.add_parser("table")
    t.add_argument("--laptop", nargs="*", type=Path, default=[])
    t.add_argument("--gpu", nargs="*", type=Path, default=[])
    tm = sub.add_parser("timing")
    tm.add_argument("files", nargs="+", type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "table":
        print(table(a.laptop, a.gpu))
        return 0
    if a.cmd == "timing":
        print(json.dumps(timing(a.files)))
        return 0
    a.mode = a.cmd
    return GpuSession(a).run()


if __name__ == "__main__":
    sys.exit(main())
