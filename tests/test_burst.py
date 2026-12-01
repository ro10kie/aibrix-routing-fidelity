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
