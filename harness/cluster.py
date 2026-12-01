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
        cmd = ["kubectl", "--context", self.context, "-n", namespace or self.namespace, *args]
        out = subprocess.run(cmd, check=True, capture_output=True, text=True)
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


def parse_route_logs(lines: list[str]) -> dict[str, list[dict]]:
    """The prefix-cache router's per-request log records, keyed by request ID.

    A request can have more than one record (for example skip, then fallback),
    so each key maps to a list in log order.
    """
    by_request: dict[str, list[dict]] = {}
    for line in lines:
        m = _MSG.search(line)
        if not m or m.group("msg") not in ROUTE_MESSAGES:
            continue
        fields = {k: _value(v) for k, v in _KV.findall(m.group("rest"))}
        fields["msg"] = m.group("msg")
        rid = fields.get("request_id")
        if rid:
            by_request.setdefault(rid, []).append(fields)
    return by_request
