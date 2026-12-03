import json

from harness.summarize import idle_row, load, sequential_row, window_row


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
