import pytest

from harness.cluster import parse_block_size
from harness.faults import container_id, is_ready, restart_count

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
