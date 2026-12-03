import pytest

from harness.compare import classify, compare_run, gateway_percent


def rec(prompt_tokens=912, hit=768, g=None, status=200, target="vllm-a", gateway=True):
    matched = {} if g is None else {f"default/{target}": g}
    return {
        "type": "request", "index": 0, "status": status, "target_pod": target, "prompt_tokens": prompt_tokens,
        "engines": {target: {"query_tokens": prompt_tokens, "hit_tokens": hit}, "vllm-b": {"query_tokens": 0, "hit_tokens": 0}},
        "gateway": [{"msg": "prefix_cache_matched_pods", "matched_pods": matched}] if gateway else [],
    }


def test_match_when_gateway_and_engine_agree():
    # 912 tokens -> 7 full blocks; 768 hit tokens -> 6 blocks -> 85 on the gateway's scale.
    assert classify(rec(g=85), 128) | {} == {"index": 0, "phase": None, "target_pod": "vllm-a",
                                             "kind": "match", "B": 7, "G": 85, "E": 85}


def test_over_when_gateway_believes_more_than_the_engine_reused():
    assert classify(rec(g=100, hit=0), 128)["kind"] == "over"


def test_under_when_engine_reused_more_than_the_gateway_knew():
    assert classify(rec(g=None, hit=768), 128)["kind"] == "under"


def test_target_missing_from_matched_pods_counts_as_zero():
    r = rec(g=None, hit=0)
    r["gateway"][0]["matched_pods"] = {"default/vllm-b": 100}
    assert gateway_percent(r) == 0
    assert classify(r, 128)["kind"] == "match"


def test_last_gateway_record_wins():
    r = rec(g=100)
    r["gateway"].append({"msg": "prefix_cache_fallback_least_request_count", "matched_pods": {}})
    assert gateway_percent(r) == 0


@pytest.mark.parametrize("kwargs,reason", [
    ({"status": 400}, "request failed"),
    ({"gateway": False}, "no gateway record"),
    ({"prompt_tokens": 100, "g": 0}, "no full block"),
])
def test_skips(kwargs, reason):
    out = classify(rec(**kwargs), 128)
    assert (out["kind"], out["reason"]) == ("skip", reason)


def test_compare_run_uses_block_size_from_run_record():
    rows = [{"type": "run", "block_size": 128}, {"type": "fault"}, rec(g=85)]
    results, counts = compare_run(rows)
    assert counts == {"match": 1}


def test_compare_run_needs_a_block_size():
    with pytest.raises(ValueError):
        compare_run([rec(g=85)])


def test_overlapping_request_uses_cached_tokens_not_the_counter_delta():
    # The counter delta (768) is shared with other requests; the response says this one reused nothing.
    r = rec(g=100, hit=768) | {"e_source": "cached_tokens", "cached_tokens": 0}
    assert classify(r, 128) | {} == {"index": 0, "phase": None, "target_pod": "vllm-a",
                                     "kind": "over", "B": 7, "G": 100, "E": 0}


def test_overlapping_request_without_cached_tokens_is_skipped():
    r = rec(g=100) | {"e_source": "cached_tokens", "cached_tokens": None}
    assert classify(r, 128)["kind"] == "skip"


def blend(raw, target="vllm-a"):
    r = rec(g=None)
    r["gateway"] = [{"msg": "multi_strategy_decision", "prefix_cache_raw": raw, "target_pod": target}]
    return r


def test_blend_g_is_the_target_pods_raw_prefix_cache_score():
    assert gateway_percent(blend({"vllm-a": 100.0, "vllm-b": 0.0})) == 100
    assert classify(blend({"vllm-a": 100.0}, ), 128) | {} == {"index": 0, "phase": None, "target_pod": "vllm-a",
                                                            "kind": "over", "B": 7, "G": 100, "E": 85}


def test_blend_without_a_score_for_the_target_is_skipped():
    got = classify(blend({"vllm-a": None, "vllm-b": 0.0}), 128)
    assert got["kind"] == "skip" and got["reason"] == "no prefix-cache score for the target"
    assert classify(blend({"vllm-b": 0.0}), 128)["kind"] == "skip"


def test_warm_not_match_flags_only_warm_requests():
    from harness.compare import warm_not_match
    results = [{"index": 0, "phase": "warm", "kind": "match"},
               {"index": 1, "phase": "warm", "kind": "under"},
               {"index": 2, "phase": "warm", "kind": "skip"},
               {"index": 3, "phase": "after", "kind": "over"}]
    assert warm_not_match(results) == [{"index": 1, "kind": "under"}, {"index": 2, "kind": "skip"}]
