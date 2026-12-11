"""The load scenario's log parsing and checks (harness/scenario.py)."""

import threading

from harness import scenario
from harness.scenario import first_batch_check, load_check, send_load, stream_events

POD = "vllm-smollm2-5ddb99cc97-bn7nh"
# Line formats from pkg/cache/kvcache/zmq_client.go at 5eb34877 (lines 384, 413, 421, 431, 539).
LINES = [
    f"I1203 10:00:01.000000       1 zmq_client.go:384] Processed event batch 41 from default/{POD} (topic=, 2 events)",
    f"I1203 10:00:01.500000       1 zmq_client.go:384] Processed event batch 7 from default/{POD}-x (topic=, 1 events)",
    f"W1203 10:01:30.100000       1 zmq_client.go:539] KV event publisher default/{POD} restarted; resetting sequence and cached view",
    f"I1203 10:01:30.100500       1 zmq_client.go:384] Processed event batch 0 from default/{POD} (topic=, 3 events)",
    f"I1203 10:01:31.000000       1 zmq_client.go:413] Skipping duplicate or stale event batch 0 from default/{POD} (last=0)",
    f"W1203 10:01:32.000000       1 zmq_client.go:421] Missed 2 events for default/{POD} (last live/applied=0, current=3)",
    f"W1203 10:01:33.000000       1 zmq_client.go:431] Sequence gap for default/{POD} outgrew the buffer; resetting the cached view",
]
INJECTED = "2026-12-03T10:01:00+00:00"


def test_stream_events_reads_one_pod_in_log_order():
    events = stream_events(LINES, POD, 2026)
    assert [(e["kind"], e["n"]) for e in events] == [
        ("processed", 41), ("reset", None), ("processed", 0), ("skipped", 0), ("missed", 2), ("gap_reset", None)]
    assert events[1]["utc"] == "2026-12-03T10:01:30.100+00:00"


def test_reset_before_seq_0_is_not_missing():
    out = first_batch_check(stream_events(LINES, POD, 2026), INJECTED, victim_served=3)
    assert out["missing_reset"] is False
    assert out["first_batch"]["n"] == 0 and out["resets"] == 1
    assert out["skipped"] == 1 and out["missed"] == [2] and out["gap_resets"] == 1


def test_first_batch_skipped_after_restart_is_missing():
    # seq 0 lost: the next batch is at or below the old engine's last sequence.
    lines = [LINES[0], f"I1203 10:01:31.000000       1 zmq_client.go:413] "
             f"Skipping duplicate or stale event batch 1 from default/{POD} (last=41)"]
    out = first_batch_check(stream_events(lines, POD, 2026), INJECTED, victim_served=1)
    assert out["missing_reset"] is True and out["reset_utc"] is None


def test_first_batch_not_zero_is_missing_even_with_a_later_reset():
    lines = [f"I1203 10:01:31.000000       1 zmq_client.go:384] Processed event batch 42 from default/{POD} (t)",
             LINES[2], LINES[3]]
    assert first_batch_check(stream_events(lines, POD, 2026), INJECTED, 1)["missing_reset"] is True


def test_batch_0_without_a_reset_before_it_is_missing():
    # No reset at all.
    out = first_batch_check(stream_events([LINES[3]], POD, 2026), INJECTED, victim_served=1)
    assert out["first_batch"]["n"] == 0 and out["resets"] == 0 and out["missing_reset"] is True
    # The reset logged only after batch 0.
    out = first_batch_check(stream_events([LINES[3], LINES[2]], POD, 2026), INJECTED, victim_served=1)
    assert out["first_batch"]["n"] == 0 and out["resets"] == 1 and out["missing_reset"] is True


def test_no_batch_after_restart():
    events = stream_events(LINES[:2], POD, 2026)  # only lines before the injection
    assert first_batch_check(events, INJECTED, victim_served=2)["missing_reset"] is True
    assert first_batch_check(events, INJECTED, victim_served=0)["missing_reset"] is None


def test_load_check_victim_counter_restarts_from_zero():
    req = lambda pod, sent, cached: {"status": 200, "target_pod": pod, "sent_utc": sent, "cached_tokens": cached}
    records = [req("victim", "2026-12-03T10:00:50+00:00", 768),   # before the restart: old counter
               req("victim", "2026-12-03T10:01:40+00:00", 0),
               req("victim", "2026-12-03T10:01:41+00:00", 768),
               req("other", "2026-12-03T10:01:20+00:00", 640)]
    out = load_check(records, "victim", INJECTED, before={"victim": 5000, "other": 100},
                     after={"victim": 768, "other": 740})
    assert out["victim"] == {"cached_tokens_sum": 768, "hit_counter": 768, "ok": True}
    assert out["other"] == {"cached_tokens_sum": 640, "hit_counter": 640, "ok": True}


def test_load_check_flags_a_sum_that_differs_from_the_counter():
    req = lambda pod, sent, cached: {"status": 200, "target_pod": pod, "sent_utc": sent, "cached_tokens": cached}
    records = [req("victim", "2026-12-03T10:00:50+00:00", 768),   # before the restart: not counted
               req("victim", "2026-12-03T10:01:40+00:00", 640),
               req("other", "2026-12-03T10:01:20+00:00", 640)]
    out = load_check(records, "victim", INJECTED, before={"victim": 5000, "other": 100},
                     after={"victim": 768, "other": 868})
    assert out["victim"] == {"cached_tokens_sum": 640, "hit_counter": 768, "ok": False}
    assert out["other"] == {"cached_tokens_sum": 640, "hit_counter": 768, "ok": False}


class FakeSession:
    def __init__(self, i):
        self.session_id, self.prefix_id = i, i % 3

    def messages_for_turn(self, turn):
        return [{"role": "user", "content": str(self.session_id)}]


def test_send_load_stops_and_keeps_order(monkeypatch):
    monkeypatch.setattr(scenario, "send_chat", lambda *a, **k: {"status": 200, "target_pod": "p", "cached_tokens": 0})
    stop, out = threading.Event(), []
    threading.Timer(0.5, stop.set).start()
    send_load(0, [FakeSession(i) for i in range(1000)], "m", 1, 20.0, 100, stop, out)
    assert 5 <= len(out) <= 15  # about 0.3 s of sending at 20/s
    assert [r["index"] for r in out] == list(range(100, 100 + len(out)))
    assert all(r["phase"] == "load" and r["e_source"] == "cached_tokens" for r in out)
