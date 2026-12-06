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


def test_verify_row_names_the_image_and_the_checks(tmp_path):
    from harness.summarize import verify_row
    rows = [{"type": "run", "args": {"fault": "restart_container", "seed": 1, "fault_container": "sidecar"},
             "gateway_config": {"image": "aibrix/gateway-plugins:1ec8682d404deaf47f2b",
                                "image_id": "docker.io/library/import-2026-12-04@sha256:a6c1b6a8bc97eaf8"}},
            {"type": "fault", "fault": "restart_container", "pod": "vllm-x-gq8j9", "container": "sidecar",
             "prefix_holders": {"0": "vllm-x-gq8j9", "1": "vllm-x-zz111"}},
            {"type": "verification", "valid": False, "checks_ok": True,
             "problems": ["vllm-x-gq8j9/vllm restarted 1 times, expected 0"],
             "after_fault_counts": {"match": 7, "under": 1},
             "faulted_pod_counts": {"vllm-x-gq8j9": {"match": 3, "under": 1}}, "stale": None, "stale_scores": None,
             "patterns": {"vllm-x-gq8j9": {"pattern": "H", "first_routed_utc": "x", "replayed_batches": 24,
                                           "resets": 0}}}]
    path = tmp_path / "v.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows))
    assert verify_row(load(path)) == [
        "v.jsonl", "restart_container [sidecar]", "1ec8682d404d (a6c1b6a8bc97)", 1,
        "no: vllm-x-gq8j9/vllm restarted 1 times, expected 0", "gq8j9: 1", "match=7 over=0 under=1 skip=0", "",
        "gq8j9: match=3 over=0 under=1 skip=0", "", "", "", "gq8j9: H, replayed 24"]


def test_verify_row_of_a_load_run(tmp_path):
    from harness.summarize import verify_row
    rows = [{"type": "run", "args": {"fault": "load", "seed": 0, "rate": 2.0, "burst_fault": "restart_container"},
             "gateway_config": {"image": "aibrix/gateway-plugins:nightly", "image_id": "sha256:0123456789abcdef"}},
            {"type": "fault", "fault": "restart_container", "pod": "p-11111",
             "prefix_holders": {"0": "p-11111", "3": "p-11111", "5": "p-11111", "1": "p-22222"}},
            {"type": "verification", "valid": True, "checks_ok": True, "problems": [],
             "after_fault_counts": {"match": 40, "over": 2},
             "faulted_pod_counts": {"p-11111": {"match": 20, "over": 2}},
             "stale": {"stale": 1, "routed": 4, "repeat_over": 1, "repeat_routed": 9},
             "stale_scores": [{"score": 100.0}, {"score": 0.0}, {"score": 0.0}],
             "patterns": {"p-11111": {"pattern": "H", "first_routed_utc": None, "replayed_batches": 0,
                                      "resets": 0}}}]
    path = tmp_path / "l.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows))
    assert verify_row(load(path)) == [
        "l.jsonl", "load 2.0/s", "nightly (0123456789ab)", 0, "yes", "11111: 3", "match=40 over=2 under=0 skip=0",
        "", "11111: match=20 over=2 under=0 skip=0", "1/4", "1/9", "1/3",
        "11111: H (no request routed to it), replayed 0"]


def test_verify_row_shows_the_requests_the_checks_could_not_classify(tmp_path):
    # docs/design.md, section 5.8, R4 (and R1, R2, R6 for the counts it shows).
    from harness.summarize import verify_row
    rows = [{"type": "run", "args": {"fault": "load", "seed": 1, "rate": 2.0},
             "gateway_config": {"image": "aibrix/gateway-plugins:nightly", "image_id": "sha256:0123456789abcdef"},
             "requests_without_gateway_record": 204},
            {"type": "fault", "fault": "restart_container", "pod": "p-11111", "prefix_holders": {"0": "p-22222"}},
            {"type": "verification", "valid": True, "checks_ok": True, "problems": [],
             "held_before_boundary": {"p-11111": [0, 1, 3]},
             "after_fault_counts": {"match": 120, "over": 2, "skip": 206},
             "without_record_on_faulted_pods": {"p-11111": 2},
             "faulted_pod_counts": {"p-11111": {"over": 2, "match": 26, "skip": 2}},
             "stale": {"stale": 2, "routed": 2, "under": 0, "unclassified": 1, "repeat_over": 0,
                       "repeat_routed": 26, "repeat_unclassified": 1, "after_failed": None},
             "stale_scores": [{"score": 100.0}, {"score": 0.0}],
             "patterns": {"p-11111": {"pattern": "B", "first_routed_utc": "x", "first_routed_index": 249,
                                      "replayed_batches": None, "resets": 1}}}]
    path = tmp_path / "a.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows))
    assert verify_row(load(path)) == [
        "a.jsonl", "load 2.0/s", "nightly (0123456789ab)", 1, "yes", "11111: 3", "match=120 over=2 under=0 skip=206",
        "204 (2 on faulted pods)", "11111: match=26 over=2 under=0 skip=2", "2/2, 1 unclassified",
        "0/26, 1 unclassified", "1/2", "11111: B, resets 1"]


def test_verify_row_of_a_sequential_run_with_a_failed_request(tmp_path):
    from harness.summarize import verify_row
    rows = [{"type": "run", "args": {"fault": "restart_container", "seed": 0},
             "gateway_config": {"image": "aibrix/gateway-plugins:nightly", "image_id": "sha256:0123456789abcdef"},
             "requests_without_gateway_record": 0},
            {"type": "fault", "fault": "restart_container", "pod": "p-11111"},
            {"type": "verification", "valid": True, "checks_ok": True, "problems": [],
             "held_before_boundary": {"p-11111": [0, 1]}, "after_fault_counts": {"match": 5, "skip": 1},
             "without_record_on_faulted_pods": {"p-11111": 0},
             "faulted_pod_counts": {"p-11111": {"match": 3, "skip": 1}},
             "stale": {"stale": 0, "routed": 1, "under": 0, "unclassified": 1, "repeat_over": None,
                       "repeat_routed": None, "repeat_unclassified": None, "after_failed": 2,
                       "after_failed_over": 1},
             "stale_scores": [{"score": 0.0}, {"score": 0.0}],
             "patterns": {"p-11111": {"pattern": "H", "first_routed_utc": None, "first_routed_index": None,
                                      "replayed_batches": 0, "resets": 0}}}]
    path = tmp_path / "s.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows))
    row = verify_row(load(path))
    assert row[5:] == ["11111: 2", "match=5 over=0 under=0 skip=1", "0", "11111: match=3 over=0 under=0 skip=1",
                       "0/1, 1 unclassified, 2 after a failed request (1 over)", "", "0/2",
                       "11111: H (no request routed to it), replayed 0"]
