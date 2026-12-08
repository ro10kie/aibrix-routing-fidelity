"""Access to the local cluster through kubectl: engine pods, engine counters,
the gateway port-forward and the gateway's routing log lines."""

from __future__ import annotations

import json
import re
import socket
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone

ENGINE_COUNTERS = ("vllm:prefix_cache_queries_total", "vllm:prefix_cache_hits_total")


@dataclass(frozen=True)
class Pod:
    name: str
    ip: str
    uid: str
    restarts: int


class Kube:
    def __init__(self, context: str, namespace: str = "default"):
        self.context = context
        self.namespace = namespace

    def run(self, *args: str, namespace: str | None = None) -> str:
        # A bound on reads: engine metrics go through the API server's pod proxy,
        # and on Modal through a tunnel that could stall (docs/design.md, section
        # 5.12). Commands that wait on purpose (rollout status, delete --wait) are not bounded.
        bounded = args[:1] == ("get",)
        cmd = ["kubectl", "--context", self.context, *(["--request-timeout=120s"] if bounded else []),
               "-n", namespace or self.namespace, *args]
        out = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=180 if bounded else None)
        return out.stdout

    def pods(self, selector: str) -> list[Pod]:
        data = json.loads(self.run("get", "pods", "-l", selector, "-o", "json"))
        pods = []
        for item in data["items"]:
            status = item.get("status", {})
            restarts = sum(c.get("restartCount", 0) for c in status.get("containerStatuses", []))
            pods.append(Pod(item["metadata"]["name"], status.get("podIP", ""), item["metadata"]["uid"], restarts))
        return sorted(pods, key=lambda p: p.name)

    def engine_metrics(self, pod: str, port: int = 8000) -> str:
        """The engine's /metrics text, read through the API server's pod proxy."""
        return self.run("get", "--raw", f"/api/v1/namespaces/{self.namespace}/pods/{pod}:{port}/proxy/metrics")

    def engine_counters(self, pod: str, port: int = 8000) -> dict[str, float]:
        """The engine's prefix-cache counters (tokens)."""
        return parse_prometheus(self.engine_metrics(pod, port), ENGINE_COUNTERS)

    def engine_block_size(self, pod: str, port: int = 8000) -> int:
        """The engine's KV block size in tokens, from vllm:cache_config_info."""
        return parse_block_size(self.engine_metrics(pod, port))

    def pod_json(self, name: str) -> dict:
        return json.loads(self.run("get", "pod", name, "-o", "json"))

    def gateway_logs(self, since_rfc3339: str) -> list[str]:
        out = self.run(
            "logs", "deploy/aibrix-gateway-plugins", "-c", "gateway-plugin",
            f"--since-time={since_rfc3339}", namespace="aibrix-system",
        )
        return out.splitlines()

    def gateway_config(self) -> dict:
        """The running gateway plugin pod's args, AIBRIX_* env and image.

        Read from the pods, not the Deployment: right after an apply, the old
        pod can still be serving. Fails unless exactly one gateway pod exists
        and it is Ready, so a run never starts during a rollout.

        image and image_id say which gateway build runs. The two arms of
        docs/design.md, section 5.7 run different images on the same cluster,
        and the checkout's HEAD (aibrix_commit in the run row) need not be
        the image that runs.
        """
        pods = json.loads(self.run("get", "pods", "-l", "app=gateway-plugins", "-o", "json",
                                   namespace="aibrix-system"))["items"]
        state = gateway_state(pods)
        if "error" in state or not state["ready"]:
            raise RuntimeError(f"expected one Ready gateway pod: {state}")
        pod = next(p for p in pods if p["metadata"]["name"] == state["pod"])
        c = next(c for c in pod["spec"]["containers"] if c["name"] == GATEWAY_CONTAINER)
        env = {e["name"]: e.get("value") for e in c.get("env", []) if e["name"].startswith("AIBRIX_")}
        return {"pod": state["pod"], "args": c.get("args", []), "env": env, "auto_blend": auto_blend_on(env),
                "image": state["image"], "image_id": state["image_id"], "restart_count": state["restart_count"]}

    def cluster_snapshot(self, engine_selector: str) -> dict:
        """What the validity checks of docs/design.md, section 5.7 compare between
        the start and the end of a run: the engine pods' containers, the pods of
        the system namespaces, and the gateway pod."""
        engines = json.loads(self.run("get", "pods", "-l", engine_selector, "-o", "json"))["items"]
        everything = json.loads(self.run("get", "pods", "-A", "-o", "json"))["items"]
        return snapshot(engines, everything)

    def node_clock_skew_s(self, node: str = "aibrix-rf-control-plane") -> float:
        """The kind node's clock (which the gateway's log times use) minus this machine's, in seconds."""
        t0 = time.time()
        out = subprocess.run(["docker", "exec", node, "date", "+%s.%N"], check=True,
                             capture_output=True, text=True).stdout.strip()
        t1 = time.time()
        return round(float(out) - (t0 + t1) / 2, 3)

    def gateway_service(self) -> str:
        return self.run(
            "get", "svc", "-l", "gateway.envoyproxy.io/owning-gateway-name=aibrix-eg",
            "-o", "jsonpath={.items[0].metadata.name}", namespace="envoy-gateway-system",
        ).strip()

    @contextmanager
    def port_forward(self, target: str, remote_port: int, namespace: str):
        """Forward a free local port to `target` and yield the local port."""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            local = s.getsockname()[1]
        proc = subprocess.Popen(
            ["kubectl", "--context", self.context, "-n", namespace, "port-forward", target, f"{local}:{remote_port}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                try:
                    socket.create_connection(("127.0.0.1", local), timeout=0.5).close()
                    break
                except OSError:
                    time.sleep(0.2)
            else:
                raise RuntimeError(f"port-forward to {target} did not come up")
            yield local
        finally:
            proc.terminate()
            proc.wait(timeout=5)


GATEWAY_CONTAINER = "gateway-plugin"
# Namespaces whose pods must not restart during a run (docs/design.md, section 5.7).
SYSTEM_NAMESPACES = ("kube-system", "aibrix-system", "envoy-gateway-system")


def _live(items: list[dict]) -> list[dict]:
    return [p for p in items if not p["metadata"].get("deletionTimestamp")]


def _is_ready(pod: dict) -> bool:
    return any(c["type"] == "Ready" and c["status"] == "True" for c in pod.get("status", {}).get("conditions", []))


def container_states(pod: dict) -> dict[str, dict]:
    """Each regular container's restartCount and runtime ID, by container name."""
    return {cs["name"]: {"restart_count": cs.get("restartCount", 0), "container_id": cs.get("containerID", "")}
            for cs in pod.get("status", {}).get("containerStatuses", [])}


def gateway_state(items: list[dict]) -> dict:
    """The gateway plugin pod among `items`: name, UID, readiness, restartCount,
    image and image ID. An "error" key instead when there is not exactly one."""
    live = [p for p in _live(items) if (p["metadata"].get("labels") or {}).get("app") == "gateway-plugins"]
    if len(live) != 1:
        return {"error": f"found {len(live)} gateway pods"}
    pod = live[0]
    spec = next((c for c in pod["spec"]["containers"] if c["name"] == GATEWAY_CONTAINER), {})
    status = next((cs for cs in pod.get("status", {}).get("containerStatuses", [])
                   if cs["name"] == GATEWAY_CONTAINER), {})
    return {"pod": pod["metadata"]["name"], "uid": pod["metadata"]["uid"], "ready": _is_ready(pod),
            "restart_count": status.get("restartCount", 0), "image": spec.get("image"),
            "image_id": status.get("imageID")}


def snapshot(engine_items: list[dict], all_items: list[dict]) -> dict:
    """Engine pods (UID, IP, containers), the system namespaces' pods (UID and
    total restarts) and the gateway pod, at one moment."""
    engines = {p["metadata"]["name"]: {"uid": p["metadata"]["uid"], "ip": p.get("status", {}).get("podIP", ""),
                                       "containers": container_states(p)}
               for p in _live(engine_items)}
    system = {f"{p['metadata']['namespace']}/{p['metadata']['name']}":
              {"uid": p["metadata"]["uid"],
               "restarts": sum(c["restart_count"] for c in container_states(p).values())}
              for p in _live(all_items) if p["metadata"]["namespace"] in SYSTEM_NAMESPACES}
    gateway = gateway_state([p for p in all_items if p["metadata"]["namespace"] == "aibrix-system"])
    return {"utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "engines": engines, "system": system, "gateway": gateway}


def local_image_id(image: str) -> str | None:
    """The image's ID in local Docker (sha256:...), or None if it is not there."""
    out = subprocess.run(["docker", "image", "inspect", image, "--format", "{{.Id}}"], capture_output=True, text=True)
    if out.returncode != 0:
        return None
    return out.stdout.strip() or None


def auto_blend_on(env: dict[str, str | None]) -> bool:
    """Whether a bare prefix-cache request gets the load-balance blend.

    appendLoadBalanceBlend (pkg/plugins/gateway/algorithms/router.go) adds
    nothing when AIBRIX_ROUTING_AUTO_BLEND_LOAD_BALANCE_WEIGHT (default 1) is 0;
    otherwise a bare prefix-cache request gets load-balance at
    AIBRIX_ROUTING_AUTO_BLEND_PREFIX_CACHE_LOAD_BALANCE_WEIGHT (default 4).
    cluster/aibrix-kvsync sets both to 0. A model config profile can override
    these; the harness does not use one.
    """
    return (env.get("AIBRIX_ROUTING_AUTO_BLEND_LOAD_BALANCE_WEIGHT", "1") != "0"
            and env.get("AIBRIX_ROUTING_AUTO_BLEND_PREFIX_CACHE_LOAD_BALANCE_WEIGHT", "4") != "0")


_BLOCK_SIZE = re.compile(r'^vllm:cache_config_info\{[^}]*\bblock_size="(\d+)"', re.M)


def parse_block_size(metrics_text: str) -> int:
    m = _BLOCK_SIZE.search(metrics_text)
    if not m:
        raise ValueError("vllm:cache_config_info with block_size not found in engine metrics")
    return int(m.group(1))


def parse_prometheus(text: str, names: tuple[str, ...]) -> dict[str, float]:
    """Sum each named metric over all its label sets."""
    totals = {n: 0.0 for n in names}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        name = line.split("{", 1)[0].split(" ", 1)[0]
        if name in totals:
            totals[name] += float(line.rsplit(" ", 1)[1])
    return totals


# klog structured lines, for example:
# I1201 03:06:56.703317  1 router.go:1098] "msg" request_id="..." matched_pods={} pod_request_count={"default/a":0}
# klog renders maps as JSON objects; older formats used map[k:v k:v], kept for safety.
_MSG = re.compile(r'\] "(?P<msg>[^"]+)"(?P<rest>.*)$')
_KV = re.compile(r'(\w+)=("(?:[^"\\]|\\.)*"|\{[^}]*\}|map\[[^\]]*\]|\S+)')
ROUTE_MESSAGES = ("prefix_cache_matched_pods", "prefix_cache_fallback_least_request_count", "prefix_cache_skip_matched_pods")


def _value(raw: str):
    if raw.startswith(('"', "{")):
        return json.loads(raw)
    if raw.startswith("map["):
        body = raw[4:-1].strip()
        out = {}
        for item in body.split() if body else []:
            k, _, v = item.rpartition(":")
            out[k] = int(v) if v.lstrip("-").isdigit() else v
        return out
    return raw


# The blended path (multi-strategy router, pkg/plugins/gateway/algorithms/router.go)
# logs one multi-line record per request at verbosity 4:
# I1202 16:23:29.897122  1 router.go:670] Multi-strategy routing decision for request [<id>]. Selected target pod: [<pod>]. Candidate pod details:
#   [*] Pod: <pod>  | FinalScore: 1.0000 | Outstanding: 0    | Details: prefix-cache(raw:100.00, norm:1.00, weight:0.556), load-balance(...)
MULTI_STRATEGY = "multi_strategy_decision"
_MULTI_HEAD = re.compile(r"\] Multi-strategy routing decision for request \[(?P<rid>[^\]]*)\]\. "
                         r"Selected target pod: \[(?P<target>[^\]]*)\]")
_MULTI_POD = re.compile(r"^\s+\[(?P<flag>[* ])\] Pod: (?P<pod>\S+)\s*\| FinalScore: (?P<final>\S+) \| "
                        r"Outstanding: (?P<out>\S+)\s*\| Details: (?P<details>.*)$")
_PREFIX_RAW = re.compile(r"\bprefix-cache\(raw:(?P<raw>[^,]+),")


def _multi_strategy_record(head: re.Match, pod_lines: list[re.Match]) -> dict:
    raw, final, outstanding, details = {}, {}, {}, {}
    for m in pod_lines:
        pod = m.group("pod")
        r = _PREFIX_RAW.search(m.group("details"))
        raw[pod] = float(r.group("raw")) if r and r.group("raw") != "N/A" else None
        final[pod] = float(m.group("final"))
        outstanding[pod] = int(m.group("out")) if m.group("out").isdigit() else None
        details[pod] = m.group("details")
    return {"msg": MULTI_STRATEGY, "request_id": head.group("rid"), "target_pod": head.group("target"),
            "prefix_cache_raw": raw, "final_scores": final, "outstanding": outstanding, "details": details}


_KLOG_TIME = re.compile(r"^[IWEF](\d\d)(\d\d) (\d\d):(\d\d):(\d\d)\.(\d+)")


def klog_time(line: str, year: int) -> str | None:
    """The UTC time of a klog line as ISO 8601; klog lines carry no year, so it is passed in."""
    m = _KLOG_TIME.match(line)
    if not m:
        return None
    mo, d, h, mi, sec, frac = m.groups()
    t = datetime(year, int(mo), int(d), int(h), int(mi), int(sec), int(frac[:6].ljust(6, "0")), tzinfo=timezone.utc)
    return t.isoformat(timespec="milliseconds")


def parse_route_logs(lines: list[str], year: int | None = None) -> dict[str, list[dict]]:
    """The gateway's per-request routing records, keyed by request ID.

    Two kinds: the prefix-cache router's own records (blend off), and the
    multi-strategy record of the blended path, whose per-pod lines follow its
    first line. A request can have more than one record (for example skip,
    then fallback), so each key maps to a list in log order. With a year, each
    record gets logged_utc, the gateway's own time of the routing decision.
    """
    by_request: dict[str, list[dict]] = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        head = _MULTI_HEAD.search(line)
        if head:
            pod_lines = []
            while i < len(lines) and (m := _MULTI_POD.match(lines[i])):
                pod_lines.append(m)
                i += 1
            rec = _multi_strategy_record(head, pod_lines)
            if year is not None:
                rec["logged_utc"] = klog_time(line, year)
            by_request.setdefault(head.group("rid"), []).append(rec)
            continue
        m = _MSG.search(line)
        if not m or m.group("msg") not in ROUTE_MESSAGES:
            continue
        fields = {k: _value(v) for k, v in _KV.findall(m.group("rest"))}
        fields["msg"] = m.group("msg")
        if year is not None:
            fields["logged_utc"] = klog_time(line, year)
        rid = fields.get("request_id")
        if rid:
            by_request.setdefault(rid, []).append(fields)
    return by_request
