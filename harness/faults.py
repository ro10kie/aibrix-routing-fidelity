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
- crash_engine: SIGKILL the engine core process (VLLM::EngineCore) only, as
  a crash of the engine would. vLLM's API server then exits on its own
  (terminate_if_errored in vllm/entrypoints/launchers/launcher.py, unless
  VLLM_KEEP_ALIVE_ON_ENGINE_DEATH=1), and the kubelet restarts the container
  in the same pod.
- pause_engine: a readiness flap without a restart. SIGSTOP the container's
  main process, the vLLM API server, until the pod is NotReady, then SIGCONT
  until it is Ready. The signals are sent from the node, as crictl stop is.

Each returns a record of what was done and when, for the run file.
"""

from __future__ import annotations

import json
import signal
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime, timezone

from harness.cluster import Kube

ENGINE_CONTAINER = "vllm"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def node_exec(node: str, *cmd: str) -> str:
    """Run a command on a kind node (a Docker container of the same name)."""
    out = subprocess.run(["docker", "exec", node, *cmd], capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} on {node} failed ({out.returncode}): "
                           f"{out.stderr.strip() or out.stdout.strip()}")
    return out.stdout


def container_id(pod: dict, container: str) -> str:
    """The runtime ID of a container from a pod's status ("containerd://<id>" -> "<id>")."""
    for cs in pod.get("status", {}).get("containerStatuses", []):
        if cs["name"] == container:
            cid = cs.get("containerID", "")
            return cid.split("://", 1)[-1]
    raise ValueError(f"container {container!r} not found in pod status")


def started_utc(pod: dict, container: str) -> str | None:
    """When the container's current instance started (status.containerStatuses[].state.running.startedAt,
    whole seconds), as ISO 8601. The kubelet sets it on the node, whose clock the gateway's log times
    also use. None while the container is not running."""
    for cs in pod.get("status", {}).get("containerStatuses", []):
        if cs["name"] == container:
            t = ((cs.get("state") or {}).get("running") or {}).get("startedAt")
            return t.replace("Z", "+00:00") if t else None
    raise ValueError(f"container {container!r} not found in pod status")


def restart_count(pod: dict, container: str) -> int:
    for cs in pod.get("status", {}).get("containerStatuses", []):
        if cs["name"] == container:
            return cs.get("restartCount", 0)
    raise ValueError(f"container {container!r} not found in pod status")


def is_ready(pod: dict) -> bool:
    return any(c["type"] == "Ready" and c["status"] == "True" for c in pod.get("status", {}).get("conditions", []))


def _wait_pod(kube: Kube, pod_name: str, done, timeout_s: float, what: str, interval_s: float = 2) -> dict:
    """Poll the pod until done(pod) holds; return that pod."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        pod = kube.pod_json(pod_name)
        if done(pod):
            return pod
        time.sleep(interval_s)
    raise TimeoutError(f"{pod_name}: {what} within {timeout_s}s")


def _restart_record(fault: str, pod_name: str, container: str, before_pod: dict, after_pod: dict,
                    injected: str, ready: str) -> dict:
    return {"type": "fault", "fault": fault, "pod": pod_name, "container": container,
            "pod_ip": after_pod["status"].get("podIP"), "pod_uid": after_pod["metadata"]["uid"],
            "restart_count_before": restart_count(before_pod, container),
            "restart_count_after": restart_count(after_pod, container),
            "container_id_before": container_id(before_pod, container),
            "container_id_after": container_id(after_pod, container),
            "container_started_utc": started_utc(after_pod, container),
            "injected_utc": injected, "ready_utc": ready}


def restart_container(kube: Kube, pod_name: str, container: str = ENGINE_CONTAINER, timeout_s: float = 300) -> dict:
    pod = kube.pod_json(pod_name)
    node = pod["spec"]["nodeName"]  # a kind node is a Docker container of the same name
    before = restart_count(pod, container)
    cid = container_id(pod, container)
    injected = _now()
    # crictl's connection timeout defaults to 2 s; on a busy node the stop can
    # outlast it, and crictl then reports an error although the runtime stops
    # the container.
    node_exec(node, "crictl", "--timeout", "60s", "stop", cid)
    after = _wait_pod(kube, pod_name, lambda p: restart_count(p, container) > before and is_ready(p), timeout_s,
                      f"container {container} did not restart and become ready")
    return _restart_record("restart_container", pod_name, container, pod, after, injected, _now())


def crash_engine(kube: Kube, pod_name: str, container: str = ENGINE_CONTAINER, timeout_s: float = 300) -> dict:
    pod = kube.pod_json(pod_name)
    before = restart_count(pod, container)
    injected = _now()
    # As repro/engine-restart-window/repro.sh with RESTART=engine-core.
    kube.run("exec", pod_name, "-c", container, "--", "pkill", "-9", "-f", "VLLM::EngineCore")
    after = _wait_pod(kube, pod_name, lambda p: restart_count(p, container) > before and is_ready(p), timeout_s,
                      f"container {container} did not restart and become ready after the engine core was killed")
    return _restart_record("crash_engine", pod_name, container, pod, after, injected, _now())


@contextmanager
def _exit_on_termination():
    """While the engine is stopped, turn SIGTERM and SIGHUP into SystemExit, so
    that the finally block that resumes it runs. Nothing helps against SIGKILL:
    the engine has no liveness probe and would stay stopped (resume it with
    `docker exec <node> kill -CONT <pid>`, the pid is printed)."""
    def stop(signum, frame):
        raise SystemExit(128 + signum)

    old = {s: signal.signal(s, stop) for s in (signal.SIGTERM, signal.SIGHUP)}
    try:
        yield
    finally:
        for s, handler in old.items():
            signal.signal(s, handler)


def _resume(node: str, pid: str, attempts: int = 3) -> None:
    for attempt in range(1, attempts + 1):
        try:
            node_exec(node, "kill", "-CONT", pid)
            return
        except RuntimeError:
            if attempt == attempts:
                raise
            time.sleep(1)


def pause_engine(kube: Kube, pod_name: str, container: str = ENGINE_CONTAINER, timeout_s: float = 300) -> dict:
    """SIGSTOP the container's main process until the pod is NotReady, then
    SIGCONT until it is Ready. The container is meant not to restart; whether
    it did is recorded (restart count and container ID before and after), and
    the run's validity check rejects a run in which it did."""
    pod = kube.pod_json(pod_name)
    node = pod["spec"]["nodeName"]
    cid = container_id(pod, container)
    # The container's PID 1 as the node sees it: for the engine image, the
    # vLLM API server (`vllm serve`), whose children are the engine core and
    # its worker.
    pid = str(json.loads(node_exec(node, "crictl", "--timeout", "60s", "inspect", cid))["info"]["pid"])
    print(f"   pausing {pod_name}: SIGSTOP to pid {pid} on {node}")
    injected = _now()
    with _exit_on_termination():
        try:
            node_exec(node, "kill", "-STOP", pid)
            _wait_pod(kube, pod_name, lambda p: not is_ready(p), timeout_s, "did not turn NotReady while paused",
                      interval_s=1)
            not_ready = _now()
        finally:
            resumed = _now()
            _resume(node, pid)
    after = _wait_pod(kube, pod_name, is_ready, timeout_s, "did not turn Ready again after SIGCONT", interval_s=1)
    record = _restart_record("pause_engine", pod_name, container, pod, after, injected, _now())
    record.update(host_pid=int(pid), not_ready_utc=not_ready, resumed_utc=resumed)
    return record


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
            "restart_count": status.get("restartCount", 0), "ready": is_ready(pod),
            "started": started_utc(pod, container)}


def inplace_image_update(kube: Kube, selector: str, stormservice: str, container: str = ENGINE_CONTAINER,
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
                    "container": container, "image_before": current, "image_after": target, "pods": pods,
                    "same_pods": all(p["uid_before"] == p["uid_after"] and p["ip_before"] == p["ip_after"]
                                     for p in pods),
                    "injected_utc": injected, "ready_utc": _now()}
        time.sleep(2)
    raise TimeoutError(f"{stormservice}: engines did not all restart on {target} and become ready in {timeout_s}s")
