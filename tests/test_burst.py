from harness.replay import usage_fields
from harness.scenario import burst_check, pick_victim, prefix_holders, warm_check


def req(index, prefix, pod, cached=None, hit=None, status=200):
    return {"type": "request", "index": index, "prefix_id": prefix, "target_pod": pod, "status": status,
            "cached_tokens": cached, "engines": {pod: {"hit_tokens": hit}}}


def test_usage_fields_reads_cached_tokens():
    data = {"usage": {"prompt_tokens": 700, "prompt_tokens_details": {"cached_tokens": 640}}}
    assert usage_fields(data) == {"prompt_tokens": 700, "cached_tokens": 640}


def test_usage_fields_without_details_gives_none():
    assert usage_fields({"usage": {"prompt_tokens": 700, "prompt_tokens_details": None}}) == \
        {"prompt_tokens": 700, "cached_tokens": None}
    assert usage_fields({"raw": "error"}) == {"prompt_tokens": None, "cached_tokens": None}


def test_holder_is_the_pod_of_the_last_successful_request():
    records = [req(0, 0, "a"), req(1, 0, "b"), req(2, 1, "a"), req(3, 1, "b", status=500)]
    assert prefix_holders(records) == {0: "b", 1: "a"}


def test_victim_holds_the_most_prefixes_and_ties_go_to_the_first_name():
    assert pick_victim({0: "b", 1: "b", 2: "a"}) == "b"
    assert pick_victim({0: "b", 1: "a"}) == "a"


def test_warm_check_flags_a_response_that_disagrees_with_the_counter():
    records = [req(0, 0, "a", cached=0, hit=0.0), req(1, 0, "a", cached=640, hit=640.0),
               req(2, 1, "a", cached=512, hit=640.0), req(3, 1, "a", cached=None, hit=0.0),
               req(4, 2, "a", status=500)]
    assert [b["index"] for b in warm_check(records)] == [2, 3]


def test_burst_check_sums_cached_tokens_per_pod():
    records = [req(0, 0, "a", cached=0), req(1, 1, "b", cached=640), req(2, 2, "b", cached=640),
               req(3, 3, "b", cached=640, status=500)]
    checks = burst_check(records, {"a": 0.0, "b": 1280.0})
    assert checks["a"]["ok"] and checks["b"] == {"cached_tokens_sum": 1280, "hit_delta": 1280.0, "ok": True}
    assert not burst_check(records, {"a": 128.0, "b": 1280.0})["a"]["ok"]


def test_warm_order_sends_each_session_twice_in_a_seeded_shuffle():
    from harness.scenario import warm_order
    from harness.workload import build_sessions
    sessions = build_sessions(6, 6, 1, 5, seed=0)
    order = warm_order(sessions, 3)
    assert order == warm_order(sessions, 3)
    assert order[0::2] == order[1::2]
    assert sorted(sid for sid, _ in order[0::2]) == list(range(6))
    assert {tuple(warm_order(sessions, s)) for s in range(5)} != {tuple(order)}


def test_publisher_resets_reads_klog_time_for_the_named_pod_only():
    from harness.scenario import publisher_resets
    lines = [
        "W1201 22:39:54.927519       1 zmq_client.go:539] KV event publisher default/vllm-a restarted; "
        "resetting sequence and cached view",
        "W1201 22:40:01.000001       1 zmq_client.go:539] KV event publisher default/vllm-ab restarted; x",
        "I1201 22:39:55.000000       1 other.go:1] unrelated",
    ]
    assert publisher_resets(lines, "vllm-a", 2026) == ["2026-12-01T22:39:54.927+00:00"]


def test_send_chat_records_a_connection_failure_instead_of_raising():
    from harness.replay import send_chat
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # nothing listens here once closed
    got = send_chat(port, "m", [{"role": "user", "content": "x"}], 1, timeout=2)
    assert got["status"] is None and got["error"] and got["target_pod"] is None


def _phase(index, prefix, pod, routed, kind):
    rec = {"index": index, "prefix_id": prefix, "target_pod": pod, "phase": "stream",
           "gateway": [{"msg": "prefix_cache_matched_pods", "logged_utc": routed}]}
    res = {"index": index, "phase": "stream", "target_pod": pod, "kind": kind}
    return rec, res


def _window_inputs():
    pairs = [_phase(10, 0, "victim", "2026-12-02T10:00:00.000+00:00", "over"),
             _phase(11, 1, "other", "2026-12-02T10:00:01.000+00:00", "match"),
             _phase(12, 0, "victim", "2026-12-02T10:00:02.000+00:00", "over"),
             _phase(13, 0, "other", "2026-12-02T10:00:03.000+00:00", "over")]
    warm = ({"index": 0, "prefix_id": 0, "target_pod": "victim"}, {"index": 0, "phase": "warm", "kind": "match"})
    return [warm[0], *(p[0] for p in pairs)], [warm[1], *(p[1] for p in pairs)]


def test_window_summary_counts_requests_routed_before_the_reset_and_held_prefixes_to_the_cold_pod():
    from harness.scenario import window_summary
    records, results = _window_inputs()
    got = window_summary(results, records, "stream", "victim", "victim", [0], "2026-12-02T10:00:02.500+00:00")
    assert got["counts"] == {"over": 3, "match": 1}
    assert got["over_on_victim"] == 2 and got["over_elsewhere"] == 1
    assert got["gateway_record_kinds"] == {"prefix_cache_matched_pods": 4}
    assert got["held_requests"] == 3 and got["held_routed_to_cold"] == 2
    assert got["routed_before_reset"] == 3 and got["over_on_victim_before_reset"] == 2
    assert got["first_routed_to_reset_s"] == 2.5


def test_window_summary_without_a_reset_reports_no_window():
    from harness.scenario import window_summary
    records, results = _window_inputs()
    got = window_summary(results, records, "stream", "victim", "replacement", [0], None)
    assert got["routed_before_reset"] is None and got["over_on_victim_before_reset"] is None
    assert got["first_routed_to_reset_s"] is None
    assert got["held_routed_to_cold"] == 0


def test_send_stream_keeps_its_schedule_when_requests_are_slow(monkeypatch):
    import time
    import harness.scenario as sc
    from harness.workload import build_sessions
    starts = []

    def slow_chat(port, model, messages, max_tokens):
        starts.append(time.monotonic())
        time.sleep(0.3)
        return {"status": 200, "target_pod": "a", "cached_tokens": 0}

    monkeypatch.setattr(sc, "send_chat", slow_chat)
    recs = sc.send_stream(0, build_sessions(5, 2, 1, 2, seed=0), "m", 1, rate=20.0, start_index=7,
                          ready_utc="2026-12-02T10:00:00.000+00:00")
    starts.sort()
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    assert all(0.03 < g < 0.08 for g in gaps), gaps  # 0.05 s apart, not 0.3 s: open loop
    assert [r["index"] for r in recs] == [7, 8, 9, 10, 11]
    assert [r["scheduled_s"] for r in recs] == [0.0, 0.05, 0.1, 0.15, 0.2]
    assert [r["prefix_id"] for r in recs] == [0, 1, 0, 1, 0]


def test_fresh_check_flags_a_prefix_whose_first_request_hit_the_cache():
    from harness.scenario import fresh_check
    records = [req(0, 0, "a", cached=0), req(1, 0, "a", cached=640), req(2, 1, "b", status=500),
               req(3, 1, "b", cached=640), req(4, 2, "a", cached=None)]
    assert fresh_check(records) == [1, 2]


def test_default_salt_differs_by_blend_scenario_fault_rate_and_seed():
    from argparse import Namespace
    from harness.scenario import default_salt
    salts = {default_salt(Namespace(fault=f, burst_fault=b, rate=r, seed=s), blend)
             for f in ("burst", "stream", "idle") for b in ("restart_container", "delete_pod")
             for r in (1.0, 4.0) for s in (0, 1) for blend in (False, True)}
    assert len(salts) == (2 * 2 * 2 + 2 * 2 * 2) * 2  # burst+idle, stream x rate; rate only matters for stream


def test_auto_blend_is_on_unless_the_weight_is_zero():
    from harness.cluster import auto_blend_on
    assert auto_blend_on({})
    assert not auto_blend_on({"AIBRIX_ROUTING_AUTO_BLEND_LOAD_BALANCE_WEIGHT": "0",
                              "AIBRIX_ROUTING_AUTO_BLEND_PREFIX_CACHE_LOAD_BALANCE_WEIGHT": "0"})
    assert not auto_blend_on({"AIBRIX_ROUTING_AUTO_BLEND_LOAD_BALANCE_WEIGHT": "0"})
    assert not auto_blend_on({"AIBRIX_ROUTING_AUTO_BLEND_PREFIX_CACHE_LOAD_BALANCE_WEIGHT": "0"})
