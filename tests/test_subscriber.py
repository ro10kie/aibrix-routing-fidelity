"""The subscriber's sequence handling (harness/subscriber.py), without sockets:
batches in order, ahead of a gap, twice (live and replay), and the checks."""

import msgpack

from harness.subscriber import END_SEQ, EngineSubscriber

S = 4


def payload(*events, ts=1.0):
    return msgpack.packb([ts, list(events), None], use_bin_type=True)


def store(h, parent, tokens):
    return {"type": "BlockStored", "block_hashes": [h], "parent_block_hash": parent,
            "token_ids": tokens, "block_size": S, "lora_id": None, "medium": "GPU", "lora_name": None}


def sub():
    s = EngineSubscriber(kube=None, pod="p")
    return s


class FakeDealer:
    """Answers a replay request with the given batches, then the end marker."""

    def __init__(self, batches):
        self.batches = batches
        self.out = []

    def send_multipart(self, frames):
        start = int.from_bytes(frames[-1], "big")
        self.out = [[b"", b"", seq.to_bytes(8, "big"), p] for seq, p in self.batches if seq >= start]
        self.out.append([b"", b"", END_SEQ.to_bytes(8, "big", signed=True), b""])

    def poll(self, timeout):
        return bool(self.out)

    def recv_multipart(self):
        return self.out.pop(0)


def test_in_order_ahead_and_duplicate():
    s = sub()
    with s.lock:
        assert s._offer_locked(0, payload(store(1, None, [1] * S)), "live")
        assert s._offer_locked(2, payload(store(3, 2, [3] * S)), "live")      # ahead: held, a gap
        assert s.gaps and s.pending == {2: s.pending[2]}
        assert s._offer_locked(1, payload(store(2, 1, [2] * S)), "replay")    # fills the gap, drains
        assert not s._offer_locked(1, payload(store(2, 1, [2] * S)), "live")  # seen already
    assert s.next_seq == 3 and not s.pending
    assert s.held_blocks([1] * S + [2] * S + [3] * S, S) == 3
    assert [b["seq"] for b in s.batches] == [0, 1, 2]
    s._ctx.term()


def test_catch_up_records_every_returned_batch():
    s = sub()
    batches = [(0, payload(store(1, None, [1] * S))), (1, payload(store(2, 1, [2] * S)))]
    s._dealer = FakeDealer(batches)
    assert s._replay_into(0, check=False) == [0, 1] and s.fetched == []     # the start is not a check
    assert s.catch_up() == [] and s.fetched == []                         # up to date: only the end marker
    s._dealer = FakeDealer(batches + [(2, payload(store(3, 2, [3] * S)))])
    assert s.catch_up() == [2]
    assert s.fetched[0]["returned"] == [2] and s.fetched[0]["new"] == [2]
    # A batch that arrived live while the check was asking for it is recorded too:
    # the check asked from 2, and the record already had 2 when the answer came.
    s._dealer = FakeDealer(batches + [(2, payload(store(3, 2, [3] * S)))])
    assert s._replay_into(2, check=True) == [2]
    assert s.fetched[1]["returned"] == [2] and s.fetched[1]["new"] == []
    s._ctx.term()


def test_clear_empties_the_record_and_is_noted():
    s = sub()
    with s.lock:
        s._offer_locked(0, payload(store(1, None, [1] * S)), "live")
    s.clear("reset by the harness")
    assert s.held_blocks([1] * S, S) == 0
    assert s.notes[-1]["kind"] == "cleared" and s.notes[-1]["after_seq"] == 0
    s._ctx.term()


def test_decode_error_is_noted_and_counted_as_received():
    s = sub()
    with s.lock:
        s._offer_locked(0, b"not msgpack \xc1", "live")
    assert s.next_seq == 1 and s.notes[0]["kind"] == "decode_error"
    s._ctx.term()
