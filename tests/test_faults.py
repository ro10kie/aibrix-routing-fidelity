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
