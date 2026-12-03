import json

from harness.summarize import idle_row, load, load_row, sequential_row, window_row


def test_window_row_reads_the_summary(tmp_path):
    rows = [{"type": "run", "args": {"fault": "stream", "burst_fault": "restart_container", "rate": 4.0, "seed": 1},
             "gateway_config": {"auto_blend": False}, "node_clock_skew_s": 0.07},
            {"type": "checks", "ok": True},
            {"type": "request", "index": 0},
            {"type": "summary", "victim_prefixes": [1, 2], "counts": {"over": 2, "match": 5},
             "over_on_victim": 2, "over_elsewhere": 0, "held_requests": 4, "held_routed_to_cold": 3,
             "routed_before_reset": None, "over_on_victim_before_reset": None, "first_routed_to_reset_s": None}]
    path = tmp_path / "r.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows))
    row = window_row(load(path))
    assert row[:6] == ["r.jsonl", "stream", "restart_container", "off", 4.0, 1]
    assert row[6:] == [2, "match=5 over=2 under=0 skip=0", "2 / 0", "3/4", "", "", 0.07]


def test_failed_run_has_no_summary_row(tmp_path):
    path = tmp_path / "f.jsonl"
    path.write_text(json.dumps({"type": "run", "args": {"fault": "idle", "seed": 0}}) + "\n"
                    + json.dumps({"type": "checks", "ok": False}))
    assert idle_row(load(path))[2] == "failed checks: ok=False"


def test_sequential_row_counts_and_in_place_check(tmp_path):
    fault = {"type": "fault", "fault": "inplace_image_update",
             "injected_utc": "2026-12-03T00:48:55.752+00:00", "ready_utc": "2026-12-03T00:50:14.739+00:00",
             "pods": [{"pod": "a", "uid_before": "u", "uid_after": "u", "ip_before": "1", "ip_after": "1"},
                      {"pod": "b", "uid_before": "v", "uid_after": "v", "ip_before": "2", "ip_after": "2"}]}
    rows = [{"type": "run", "block_size": 128, "args": {"fault": "inplace_image_update", "seed": 0},
             "gateway_config": {"auto_blend": True}}, fault]
    path = tmp_path / "s.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows))
    d = load(path)
    row = sequential_row(d)
    assert row[:6] == ["s.jsonl", "inplace_image_update", "on", 0, 79.0, "2, same UID and IP: True"]
    assert row[6] == "match=0 over=0 under=0 skip=0"


def test_sequential_row_fails_a_run_whose_warm_phase_was_not_all_match(tmp_path):
    # 912 prompt tokens -> 7 blocks; 768 hit tokens -> E = 85. The gateway
    # matched nothing (G = 0): its index had expired while the engine kept the
    # prefix, so the warm request is under.
    warm = {"type": "request", "index": 0, "phase": "warm", "status": 200, "target_pod": "a",
            "prompt_tokens": 912, "engines": {"a": {"hit_tokens": 768}},
            "gateway": [{"msg": "prefix_cache_matched_pods", "matched_pods": {}}]}
    rows = [{"type": "run", "block_size": 128, "args": {"fault": "restart_container", "seed": 3},
             "gateway_config": {"auto_blend": False}},
            {"type": "fault", "fault": "restart_container", "pod": "a", "pod_uid": "u", "pod_ip": "1",
             "injected_utc": "2026-12-03T01:00:00+00:00", "ready_utc": "2026-12-03T01:01:00+00:00"},
            warm]
    path = tmp_path / "f.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows))
    assert sequential_row(load(path))[6] == \
        "failed check: 1 warm requests not a match (match=0 over=0 under=1 skip=0)"


def test_load_row_reads_the_summary(tmp_path):
    rows = [{"type": "run", "args": {"fault": "load", "seed": 4, "rate": 2.0}, "gateway_config": {"auto_blend": True}},
            {"type": "checks", "ok": True},
            {"type": "summary", "victim_prefixes": [1, 3], "victim_served_after_ready": 12,
             "first_batch": {"kind": "processed", "n": 0, "utc": "x"}, "missing_reset": False,
             "skipped": 0, "missed": [], "gap_resets": 0, "over_on_victim_before_reset": 1,
             "routed_to_victim_before_reset": 1, "over_on_victim_after_reset": 0,
             "load_requests": 270, "load_failed": 6}]
    path = tmp_path / "l.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows))
    assert load_row(load(path)) == ["l.jsonl", 4, "on", 2.0, 2, 12, "processed 0", "no", "0 / 0 / 0", "1/1", 0,
                                    "270 (6 failed)"]
