import json

import pytest

from harness import faults
from harness.cluster import Pod, parse_block_size
from harness.faults import INPLACE_IMAGES, container_id, inplace_image_update, is_ready, restart_count

POD = {
    "status": {
        "containerStatuses": [{"name": "vllm", "containerID": "containerd://abc123", "restartCount": 2}],
        "conditions": [{"type": "Ready", "status": "True"}, {"type": "PodScheduled", "status": "True"}],
    }
}


def test_container_id_strips_runtime_prefix():
    assert container_id(POD, "vllm") == "abc123"


def test_restart_count_and_ready():
    assert restart_count(POD, "vllm") == 2
    assert is_ready(POD)
    assert not is_ready({"status": {"conditions": [{"type": "Ready", "status": "False"}]}})


def test_unknown_container_raises():
    with pytest.raises(ValueError):
        container_id(POD, "sidecar")


def test_parse_block_size():
    text = 'vllm:cache_config_info{block_size="128",cache_dtype="auto",engine="0"} 1.0\n'
    assert parse_block_size(text) == 128
    with pytest.raises(ValueError):
        parse_block_size("vllm:other 1\n")


class FakeKube:
    """Serves pods from a list of snapshots; each pods() call moves to the next one,
    and pod_json() reads the snapshot that pods() last returned."""

    def __init__(self, image, steps):
        self.image, self.steps, self.step, self.patches = image, steps, 0, []
        self.current = steps[0]

    def run(self, *args):
        if args[0] == "patch":
            self.patches.append(args)
            return ""
        return json.dumps({"spec": {"template": {"spec": {"roles": [
            {"template": {"spec": {"containers": [{"image": self.image}]}}}]}}}})

    def pods(self, selector):
        self.current = self.steps[min(self.step, len(self.steps) - 1)]
        self.step += 1
        return [Pod(n, p["status"]["podIP"], p["metadata"]["uid"], 0) for n, p in sorted(self.current.items())]

    def pod_json(self, name):
        return self.current[name]


def engine_pod(uid, ip, image, image_id, restarts, ready):
    return {"metadata": {"uid": uid},
            "spec": {"containers": [{"name": "vllm", "image": image}]},
            "status": {"podIP": ip,
                       "containerStatuses": [{"name": "vllm", "imageID": image_id, "containerID": f"c-{restarts}",
                                              "restartCount": restarts}],
                       "conditions": [{"type": "Ready", "status": "True" if ready else "False"}]}}


A, B = INPLACE_IMAGES


def test_inplace_image_update_waits_for_every_pod_in_place(monkeypatch):
    monkeypatch.setattr(faults.time, "sleep", lambda s: None)
    before = {"e-0": engine_pod("u0", "10.0.0.1", A, "id-a", 0, True),
              "e-1": engine_pod("u1", "10.0.0.2", A, "id-a", 0, True)}
    halfway = {"e-0": engine_pod("u0", "10.0.0.1", B, "id-b", 1, True),
               "e-1": engine_pod("u1", "10.0.0.2", B, "id-a", 0, False)}
    done = {"e-0": engine_pod("u0", "10.0.0.1", B, "id-b", 1, True),
            "e-1": engine_pod("u1", "10.0.0.2", B, "id-b", 1, True)}
    kube = FakeKube(A, [before, halfway, done])
    fault = inplace_image_update(kube, "app=x", "ss", timeout_s=60)
    assert json.loads(kube.patches[0][-1])[0]["value"] == B
    assert fault["image_before"] == A and fault["image_after"] == B
    assert fault["same_pods"]
    assert [(p["pod"], p["restart_count_before"], p["restart_count_after"]) for p in fault["pods"]] == \
        [("e-0", 0, 1), ("e-1", 0, 1)]


def test_inplace_image_update_rejects_recreated_pods(monkeypatch):
    monkeypatch.setattr(faults.time, "sleep", lambda s: None)
    before = {"e-0": engine_pod("u0", "10.0.0.1", B, "id-b", 0, True)}
    recreated = {"e-9": engine_pod("u9", "10.0.0.9", A, "id-a", 0, True)}
    with pytest.raises(RuntimeError, match="engine pods changed"):
        inplace_image_update(FakeKube(B, [before, recreated]), "app=x", "ss", timeout_s=60)


class SeqKube:
    """pod_json() returns the given pods in turn (the last one repeats); run() records its calls."""

    def __init__(self, pods):
        self.pods_seq, self.calls = list(pods), []

    def pod_json(self, name):
        return self.pods_seq.pop(0) if len(self.pods_seq) > 1 else self.pods_seq[0]

    def run(self, *args):
        self.calls.append(args)
        return ""


def one_engine(restarts, cid, ready, node="aibrix-rf-control-plane"):
    return {"metadata": {"uid": "u1"}, "spec": {"nodeName": node},
            "status": {"podIP": "10.0.0.1",
                       "containerStatuses": [{"name": "vllm", "containerID": f"containerd://{cid}",
                                              "restartCount": restarts}],
                       "conditions": [{"type": "Ready", "status": "True" if ready else "False"}]}}


def test_crash_engine_kills_the_engine_core_and_waits_for_the_restart(monkeypatch):
    monkeypatch.setattr(faults.time, "sleep", lambda s: None)
    kube = SeqKube([one_engine(0, "a", True), one_engine(0, "a", False), one_engine(1, "b", False),
                    one_engine(1, "b", True)])
    fault = faults.crash_engine(kube, "e-0", timeout_s=60)
    assert kube.calls == [("exec", "e-0", "-c", "vllm", "--", "pkill", "-9", "-f", "VLLM::EngineCore")]
    assert (fault["fault"], fault["restart_count_before"], fault["restart_count_after"]) == ("crash_engine", 0, 1)
    assert (fault["container_id_before"], fault["container_id_after"]) == ("a", "b")


def test_pause_engine_stops_and_continues_the_main_process(monkeypatch):
    monkeypatch.setattr(faults.time, "sleep", lambda s: None)
    sent = []

    def node_exec(node, *cmd):
        sent.append(cmd)
        return json.dumps({"info": {"pid": 4242}}) if cmd[-2] == "inspect" else ""

    monkeypatch.setattr(faults, "node_exec", node_exec)
    kube = SeqKube([one_engine(3, "a", True), one_engine(3, "a", True), one_engine(3, "a", False),
                    one_engine(3, "a", True)])
    fault = faults.pause_engine(kube, "e-0", timeout_s=60)
    assert sent == [("crictl", "--timeout", "60s", "inspect", "a"), ("kill", "-STOP", "4242"),
                    ("kill", "-CONT", "4242")]
    assert fault["fault"] == "pause_engine" and fault["host_pid"] == 4242
    assert (fault["restart_count_before"], fault["restart_count_after"]) == (3, 3)
    assert fault["container_id_before"] == fault["container_id_after"] == "a"


def test_pause_engine_continues_the_process_when_the_pod_never_turns_not_ready(monkeypatch):
    clock = iter(range(0, 10_000, 30))
    monkeypatch.setattr(faults.time, "sleep", lambda s: None)
    monkeypatch.setattr(faults.time, "monotonic", lambda: next(clock))
    sent = []

    def node_exec(node, *cmd):
        sent.append(cmd)
        return json.dumps({"info": {"pid": 7}}) if cmd[-2] == "inspect" else ""

    monkeypatch.setattr(faults, "node_exec", node_exec)
    with pytest.raises(TimeoutError, match="NotReady"):
        faults.pause_engine(SeqKube([one_engine(0, "a", True)]), "e-0", timeout_s=60)
    assert sent[-1] == ("kill", "-CONT", "7")


def test_restart_container_takes_the_container_to_restart(monkeypatch):
    monkeypatch.setattr(faults.time, "sleep", lambda s: None)
    sent = []
    monkeypatch.setattr(faults, "node_exec", lambda node, *cmd: sent.append(cmd) or "")

    def pod(sidecar_restarts, ready):
        p = one_engine(0, "a", ready)
        p["status"]["containerStatuses"].append({"name": "sidecar", "containerID": f"containerd://s{sidecar_restarts}",
                                                 "restartCount": sidecar_restarts})
        return p

    kube = SeqKube([pod(0, True), pod(1, False), pod(1, True)])
    fault = faults.restart_container(kube, "e-0", container="sidecar", timeout_s=60)
    assert sent == [("crictl", "--timeout", "60s", "stop", "s0")]
    assert (fault["container"], fault["restart_count_before"], fault["restart_count_after"]) == ("sidecar", 0, 1)


def test_started_utc_reads_the_running_containers_start():
    pod = one_engine(1, "b", True)
    pod["status"]["containerStatuses"][0]["state"] = {"running": {"startedAt": "2026-12-05T10:00:40Z"}}
    assert faults.started_utc(pod, "vllm") == "2026-12-05T10:00:40+00:00"
    assert faults.started_utc(one_engine(1, "b", False), "vllm") is None


def test_pause_engine_retries_the_resume(monkeypatch):
    monkeypatch.setattr(faults.time, "sleep", lambda s: None)
    sent, failures = [], iter([True, False])

    def node_exec(node, *cmd):
        sent.append(cmd)
        if cmd[:2] == ("kill", "-CONT") and next(failures):
            raise RuntimeError("docker exec failed")
        return json.dumps({"info": {"pid": 9}}) if cmd[-2] == "inspect" else ""

    monkeypatch.setattr(faults, "node_exec", node_exec)
    kube = SeqKube([one_engine(0, "a", True), one_engine(0, "a", False), one_engine(0, "a", True)])
    faults.pause_engine(kube, "e-0", timeout_s=60)
    assert sent[-2:] == [("kill", "-CONT", "9"), ("kill", "-CONT", "9")]
