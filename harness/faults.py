"""Faults injected into engine pods on the local kind cluster.

- restart_container: stop the engine container through the node's container
  runtime (crictl). The kubelet starts it again inside the same pod, so the pod
  keeps its name, UID and IP while the engine starts with an empty KV cache.
  This is what a crashed engine process looks like to Kubernetes.
- delete_pod: delete the pod. Its ReplicaSet creates a replacement with a new
  name and IP.
- inplace_image_update: change the engine image of an AIBrix StormService
  whose role updates in place (cluster/vllm-stormservice). The controller
  patches the image on each existing pod and the kubelet restarts the engine
  container inside it, as in an engine upgrade. Every engine of the role is
  restarted; each keeps its pod name, UID and IP.

Each returns a record of what was done and when, for the run file.
"""

from __future__ import annotations

import json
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


# The two images of cluster/vllm-stormservice/up.sh: same contents, different
# image IDs, so the controller sees the in-place update complete.
INPLACE_IMAGES = ("vllm/vllm-openai-cpu:v0.34.0-arm64", "aibrix-rf/vllm-openai-cpu:v0.34.0-arm64-relabel")
_IMAGE_PATH = "/spec/template/spec/roles/0/template/spec/containers/0/image"


def _engine_state(pod: dict, container: str) -> dict:
    status = next(cs for cs in pod["status"].get("containerStatuses", []) if cs["name"] == container)
    image = next(c["image"] for c in pod["spec"]["containers"] if c["name"] == container)
    return {"uid": pod["metadata"]["uid"], "ip": pod["status"].get("podIP"), "image": image,
            "image_id": status.get("imageID"), "container_id": status.get("containerID"),
            "restart_count": status.get("restartCount", 0), "ready": is_ready(pod)}


def inplace_image_update(kube: Kube, selector: str, stormservice: str, container: str = "vllm",
                         images: tuple[str, str] = INPLACE_IMAGES, timeout_s: float = 900) -> dict:
    """Switch the StormService's engine image to the other of `images` and wait
    until every engine pod runs it again, Ready, in the same pod."""
    ss = json.loads(kube.run("get", "stormservice", stormservice, "-o", "json"))
    current = ss["spec"]["template"]["spec"]["roles"][0]["template"]["spec"]["containers"][0]["image"]
    if current not in images:
        raise ValueError(f"{stormservice} runs {current}, which is not one of {images}")
    target = images[1] if current == images[0] else images[0]
    before = {p.name: _engine_state(kube.pod_json(p.name), container) for p in kube.pods(selector)}
    injected = _now()
    kube.run("patch", "stormservice", stormservice, "--type=json",
             "-p", json.dumps([{"op": "replace", "path": _IMAGE_PATH, "value": target}]))
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        names = {p.name for p in kube.pods(selector)}
        if names != set(before):
            # The controller fell back to recreating pods: not an in-place update.
            raise RuntimeError(f"engine pods changed from {sorted(before)} to {sorted(names)}")
        after = {n: _engine_state(kube.pod_json(n), container) for n in names}
        if all(a["image"] == target and a["restart_count"] > before[n]["restart_count"]
               and a["image_id"] != before[n]["image_id"] and a["ready"] for n, a in after.items()):
            pods = [{"pod": n, **{f"{k}_before": v for k, v in before[n].items()},
                     **{f"{k}_after": v for k, v in after[n].items()}} for n in sorted(names)]
            return {"type": "fault", "fault": "inplace_image_update", "stormservice": stormservice,
                    "image_before": current, "image_after": target, "pods": pods,
                    "same_pods": all(p["uid_before"] == p["uid_after"] and p["ip_before"] == p["ip_after"]
                                     for p in pods),
                    "injected_utc": injected, "ready_utc": _now()}
        time.sleep(2)
    raise TimeoutError(f"{stormservice}: engines did not all restart on {target} and become ready in {timeout_s}s")
