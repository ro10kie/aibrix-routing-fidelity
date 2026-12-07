"""The subscriber's record (harness/kvevents.py): decoding vLLM's batches and
counting the blocks an engine holds from its events alone."""

import msgpack
import pytest

from harness.kvevents import CLEARED, REMOVED, STORED, EngineRecord, Event, decode_batch, summarize

S = 4  # block size in these tests


def stored(hashes, parent, tokens):
    return Event(STORED, list(hashes), parent, list(tokens), S, "GPU")


def removed(*hashes):
    return Event(REMOVED, list(hashes), medium="GPU")


def blocks(*ids):
    """Token IDs of whole blocks: block i is [i]*S."""
    out = []
    for i in ids:
        out += [i] * S
    return out


def test_decode_map_events():
    payload = msgpack.packb([1.5, [
        {"type": "BlockStored", "block_hashes": [b"h1", b"h2"], "parent_block_hash": None,
         "token_ids": blocks(1, 2), "block_size": S, "lora_id": None, "medium": "GPU"},
        {"type": "BlockRemoved", "block_hashes": [b"h2"], "medium": "GPU"},
        {"type": "AllBlocksCleared"},
    ], None], use_bin_type=True)
    ts, events = decode_batch(payload)
    assert ts == 1.5
    assert [e.kind for e in events] == [STORED, REMOVED, CLEARED]
    assert events[0].block_hashes == [b"h1", b"h2"] and events[0].parent is None
    assert events[0].token_ids == blocks(1, 2)
    assert events[1].block_hashes == [b"h2"]


def test_decode_array_events():
    payload = msgpack.packb([2.0, [["BlockStored", [7], 3, blocks(5), S, None, "GPU"],
                                   ["BlockRemoved", [7], "GPU"]]], use_bin_type=True)
    _, events = decode_batch(payload)
    assert events[0].kind == STORED and events[0].block_hashes == [7] and events[0].parent == 3
    assert events[1].kind == REMOVED and events[1].block_hashes == [7]


def test_decode_rejects_unknown_type():
    with pytest.raises(ValueError):
        decode_batch(msgpack.packb([0.0, [{"type": "Nope"}]], use_bin_type=True))


def test_held_blocks_counts_from_the_start_along_the_chain():
    r = EngineRecord()
    r.apply(stored([b"a", b"b", b"c"], None, blocks(1, 2, 3)))
    assert r.held_blocks(blocks(1, 2, 3), S) == 3
    assert r.held_blocks(blocks(1, 2, 3, 4), S) == 3
    assert r.held_blocks(blocks(1, 2) + [9, 9], S) == 2   # a partial last block never counts
    assert r.held_blocks(blocks(2, 3), S) == 0            # same tokens, wrong place in the chain


def test_later_event_chains_from_its_parent():
    r = EngineRecord()
    r.apply(stored([b"a"], None, blocks(1)))
    r.apply(stored([b"b", b"c"], b"a", blocks(2, 3)))
    assert r.held_blocks(blocks(1, 2, 3), S) == 3


def test_removal_from_the_end_and_from_the_middle():
    r = EngineRecord()
    r.apply(stored([b"a", b"b", b"c"], None, blocks(1, 2, 3)))
    r.apply(removed(b"c"))
    assert r.held_blocks(blocks(1, 2, 3), S) == 2
    r.apply(removed(b"a"))
    assert r.held_blocks(blocks(1, 2, 3), S) == 0          # the chain breaks at its first block


def test_duplicate_copies_are_counted():
    r = EngineRecord()
    r.apply(stored([b"a"], None, blocks(1)))
    r.apply(stored([b"a"], None, blocks(1)))               # a second copy of the same block
    r.apply(removed(b"a"))
    assert r.held_blocks(blocks(1), S) == 1                # one copy is still held
    r.apply(removed(b"a"))
    assert r.held_blocks(blocks(1), S) == 0


def test_restored_block_is_held_again():
    r = EngineRecord()
    r.apply(stored([b"a"], None, blocks(1)))
    r.apply(removed(b"a"))
    r.apply(stored([b"a"], None, blocks(1)))
    assert r.held_blocks(blocks(1), S) == 1


def test_all_blocks_cleared_and_clear():
    r = EngineRecord()
    r.apply(stored([b"a", b"b"], None, blocks(1, 2)))
    r.apply(Event(CLEARED))
    assert r.held_blocks(blocks(1, 2), S) == 0
    r.apply(stored([b"a"], None, blocks(1)))
    r.clear()
    assert r.held_blocks(blocks(1), S) == 0 and r.held_copies() == 0


def test_unknown_removal_and_bad_store_are_counted():
    r = EngineRecord()
    r.apply(removed(b"x"))
    r.apply(stored([b"a", b"b"], None, blocks(1) + [2]))  # tokens do not split into two blocks
    assert r.unknown_removals == 1 and r.bad_stores == 1
    assert r.held_blocks(blocks(1), S) == 0


def test_summarize_keeps_tokens_and_hex_hashes():
    row = summarize(4, 1.0, [stored([b"\x01"], None, blocks(1)), removed(b"\x01"), Event(CLEARED)])
    assert row["seq"] == 4
    assert row["events"][0] == {"type": STORED, "hashes": ["01"], "parent": None,
                                "token_ids": blocks(1), "medium": "GPU"}
    assert row["events"][1]["hashes"] == ["01"] and row["events"][2] == {"type": CLEARED}


def test_decode_vllm_shape_with_uint64_hashes():
    """As vLLM 0.34.0 sends it: integer hashes (the low 64 bits, so up to 2**64 - 1),
    the optional fields present or omitted, and a data-parallel rank."""
    big = 2**64 - 5
    payload = msgpack.packb([3.25, [
        {"type": "BlockStored", "block_hashes": [big, 2**63 + 1], "parent_block_hash": None,
         "token_ids": blocks(1, 2), "block_size": S, "lora_id": None, "medium": "GPU", "lora_name": None,
         "group_idx": 0},
        {"type": "BlockRemoved", "block_hashes": [2**63 + 1], "medium": "GPU"},
    ], 0], use_bin_type=True)
    ts, events = decode_batch(payload)
    r = EngineRecord()
    for e in events:
        r.apply(e)
    assert ts == 3.25 and events[0].block_hashes == [big, 2**63 + 1]
    assert r.held_blocks(blocks(1, 2), S) == 1 and r.block_sizes == {S} and r.media == {"GPU"}
