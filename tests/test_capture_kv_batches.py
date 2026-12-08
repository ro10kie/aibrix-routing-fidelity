import msgpack
import pytest

from bench import capture_kv_batches as cap


def test_event_types_map_and_array_forms():
    new = msgpack.packb([1.5, [{"type": "BlockStored", "block_hashes": [1]}, {"type": "BlockRemoved"}]])
    old = msgpack.packb([1.5, [["BlockStored", [1], None, [], 16]], 0])
    assert cap.event_types(new) == ["BlockStored", "BlockRemoved"]
    assert cap.event_types(old) == ["BlockStored"]


def test_records_round_trip(tmp_path):
    path = tmp_path / "b.bin"
    payloads = [b"", b"abc", bytes(range(256))]
    cap.write_records(path, payloads)
    assert cap.read_records(path) == payloads


def test_read_records_rejects_a_truncated_file(tmp_path):
    path = tmp_path / "b.bin"
    cap.write_records(path, [b"abcdef"])
    path.write_bytes(path.read_bytes()[:-2])
    with pytest.raises(Exception):
        cap.read_records(path)


def test_seq_gaps():
    assert cap.seq_gaps([3, 4, 5]) == []
    assert cap.seq_gaps([3, 5, 6, 9]) == [(3, 5), (6, 9)]


def test_orphans_follow_parents_removals_and_clears():
    a = msgpack.packb([1.0, [{"type": "BlockStored", "block_hashes": [1, 2], "parent_block_hash": None},
                             {"type": "BlockStored", "block_hashes": [3], "parent_block_hash": 2}]])
    b = msgpack.packb([2.0, [{"type": "BlockRemoved", "block_hashes": [3]},
                             {"type": "BlockStored", "block_hashes": [4], "parent_block_hash": 3}]])
    c = msgpack.packb([3.0, [{"type": "AllBlocksCleared"},
                             ["BlockStored", [5], 1, [], 16]]])
    assert cap.orphans([a]) == (2, 0)
    assert cap.orphans([a, b]) == (3, 1)
    assert cap.orphans([a, c]) == (3, 1)


def test_ready_pod_skips_unready_and_deleting():
    def pod(name, ready, deleting=False):
        md = {"name": name}
        if deleting:
            md["deletionTimestamp"] = "x"
        return {"metadata": md, "status": {"conditions": [{"type": "Ready", "status": "True" if ready else "False"}]}}
    pods = {"items": [pod("a", False), pod("b", True, deleting=True), pod("c", True)]}
    assert cap.ready_pod(pods)["metadata"]["name"] == "c"
    with pytest.raises(SystemExit):
        cap.ready_pod({"items": [pod("a", False)]})
