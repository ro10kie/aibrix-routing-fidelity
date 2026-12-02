"""Faults injected into engine pods on the local kind cluster.

- restart_container: stop the engine container through the node's container
  runtime (crictl). The kubelet starts it again inside the same pod, so the pod
  keeps its name, UID and IP while the engine starts with an empty KV cache.
  This is what a crashed engine process looks like to Kubernetes.
- delete_pod: delete the pod. Its ReplicaSet creates a replacement with a new
  name and IP.

Each returns a record of what was done and when, for the run file.
"""

from __future__ import annotations

import subprocess
import time
from datetime import datetime, timezone

from harness.cluster import Kube


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def container_id(pod: dict, container: str) -> str:
    """The runtime ID of a container from a pod's status ("containerd://<id>" -> "<id>")."""
    for cs in pod.get("status", {}).get("containerStatuses", []):
        if cs["name"] == container:
            cid = cs.get("containerID", "")
            return cid.split("://", 1)[-1]
    raise ValueError(f"container {container!r} not found in pod status")


def restart_count(pod: dict, container: str) -> int:
    for cs in pod.get("status", {}).get("containerStatuses", []):
        if cs["name"] == container:
            return cs.get("restartCount", 0)
    raise ValueError(f"container {container!r} not found in pod status")


def is_ready(pod: dict) -> bool:
    return any(c["type"] == "Ready" and c["status"] == "True" for c in pod.get("status", {}).get("conditions", []))


def restart_container(kube: Kube, pod_name: str, container: str = "vllm", timeout_s: float = 300) -> dict:
    pod = kube.pod_json(pod_name)
    node = pod["spec"]["nodeName"]  # a kind node is a Docker container of the same name
    before = restart_count(pod, container)
    cid = container_id(pod, container)
    injected = _now()
    # crictl's connection timeout defaults to 2 s; on a busy node the stop can
    # outlast it, and crictl then reports an error although the runtime stops
    # the container.
    out = subprocess.run(["docker", "exec", node, "crictl", "--timeout", "60s", "stop", cid],
                         capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"crictl stop {cid} failed ({out.returncode}): {out.stderr.strip() or out.stdout.strip()}")
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        pod = kube.pod_json(pod_name)
        if restart_count(pod, container) > before and is_ready(pod):
            return {"type": "fault", "fault": "restart_container", "pod": pod_name, "container": container,
                    "pod_ip": pod["status"].get("podIP"), "pod_uid": pod["metadata"]["uid"],
                    "restart_count_before": before, "restart_count_after": restart_count(pod, container),
                    "injected_utc": injected, "ready_utc": _now()}
        time.sleep(2)
    raise TimeoutError(f"{pod_name}: container {container} did not restart and become ready in {timeout_s}s")


def delete_pod(kube: Kube, pod_name: str, selector: str, timeout_s: float = 300) -> dict:
    old = {p.name for p in kube.pods(selector)}
    injected = _now()
    kube.run("delete", "pod", pod_name, "--wait=true")
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        pods = kube.pods(selector)
        new = [p for p in pods if p.name not in old]
        if new and len(pods) == len(old) and all(is_ready(kube.pod_json(p.name)) for p in pods):
            return {"type": "fault", "fault": "delete_pod", "pod": pod_name, "replacement": new[0].name,
                    "replacement_ip": new[0].ip, "injected_utc": injected, "ready_utc": _now()}
        time.sleep(2)
    raise TimeoutError(f"no ready replacement for {pod_name} within {timeout_s}s")
