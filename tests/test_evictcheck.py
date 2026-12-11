"""The comparison and validity checks of the eviction scenarios (harness/evictcheck.py)."""

import copy

from harness import evictcheck as ec
from harness.cluster import MULTI_STRATEGY

S = 128
PODS = ["vllm-a", "vllm-b"]


def gw(rid, target, raw):
    return [{"msg": MULTI_STRATEGY, "request_id": rid, "target_pod": target, "prefix_cache_raw": raw}]


def req(index, phase, prefix, target, raw, h, cached, prompt=900, via="gateway", status=200, last_seq=(5, 5)):
    rid = f"r{index}"
    return {"type": "request", "index": index, "phase": phase, "via": via, "prefix_id": prefix,
            "status": status, "request_id": rid if via == "gateway" else None,
            "target_pod": target if via == "gateway" else None, "served_by": target,
            "prompt_tokens": prompt, "cached_tokens": cached, "token_count": prompt,
            "sub": {p: {"h": h[i], "last_seq": last_seq[i]} for i, p in enumerate(PODS)},
            "engines": {target: {"hit_tokens": cached, "query_tokens": prompt}},
            "gateway": gw(rid, target, raw) if via == "gateway" else []}


# --- classify ----------------------------------------------------------------

def test_classify_match_and_views():
    c = ec.classify(req(0, "probe", 1, "vllm-a", {"vllm-a": 100.0, "vllm-b": 0.0}, (7, 0), 7 * S), S, PODS)
    assert c["B"] == 7 and c["E"] == 100 and c["kind"] == "match"
    assert c["view"] == {"vllm-a": "match", "vllm-b": "match"} and not c["misroute"]


def test_classify_stale_entry_is_over_on_both_measures():
    # The gateway still scores the victim 100; it holds nothing and reused nothing.
    c = ec.classify(req(0, "probe", 1, "vllm-a", {"vllm-a": 100.0, "vllm-b": 0.0}, (0, 0), 0), S, PODS)
    assert c["kind"] == "over" and c["view"]["vllm-a"] == "over"


def test_classify_misroute_comes_from_the_held_blocks():
    c = ec.classify(req(0, "probe", 1, "vllm-a", {"vllm-a": 100.0, "vllm-b": 0.0}, (0, 7), 0), S, PODS)
    assert c["misroute"] and c["view"]["vllm-b"] == "under"


def test_classify_unclassified_cases():
    na = req(0, "probe", 1, "vllm-a", {"vllm-a": None, "vllm-b": 0.0}, (0, 0), 0)
    lacks = req(1, "probe", 1, "vllm-a", {"vllm-a": 0.0}, (0, 0), 0)
    failed = req(2, "probe", 1, "vllm-a", {"vllm-a": 0.0, "vllm-b": 0.0}, (0, 0), 0, status=503)
    none = req(3, "probe", 1, "vllm-a", {}, (0, 0), 0)
    none["gateway"] = []
    assert ec.classify(na, S, PODS)["unclassified"] == "prefix-cache score N/A"
    assert ec.classify(lacks, S, PODS)["unclassified"] == "routing record lacks a pod"
    assert ec.classify(failed, S, PODS)["unclassified"] == "failed"
    assert ec.classify(none, S, PODS)["unclassified"] == "no routing record"


def test_oracle_mismatch_includes_fills():
    good = req(0, "probe", 1, "vllm-a", {"vllm-a": 0.0, "vllm-b": 0.0}, (3, 0), 3 * S)
    fill = req(1, "fill", 1000, "vllm-a", {}, (1, 0), 0, via="engine")
    assert ec.oracle_mismatches([good, fill], S) == [
        {"index": 1, "phase": "fill", "pod": "vllm-a", "h_tokens": S, "cached_tokens": 0}]


# --- groups and the stopping rule --------------------------------------------

def test_group_and_stop_rule():
    assert [ec.group(0, 6), ec.group(3, 6), ec.group(6, 6)] == ["none", "some", "all"]
    assert ec.stop_reached({1: 0, 2: 3}, {1: 6, 2: 6})
    assert not ec.stop_reached({1: 0, 2: 6}, {1: 6, 2: 6})
    assert not ec.stop_reached({1: 2, 2: 3}, {1: 6, 2: 6})


def test_shared_blocks():
    a = [1] * S + [2] * S + [3] * 10
    b = [1] * S + [2] * S + [4] * S
    assert ec.shared_blocks(a, b, S) == 2
    assert ec.shared_blocks(a, [9] * S, S) == 0


# --- gateway log -------------------------------------------------------------

LINES = [
    'I1207 20:00:00.000000       1 manager.go:426] Subscribed to KV events for pod default/vllm-a (model: m, IP: 1)',
    'I1207 20:00:00.000000       1 manager.go:426] Subscribed to KV events for pod default/vllm-b (model: m, IP: 2)',
    'I1207 20:00:00.100000       1 zmq_client.go:744] Replayed 0 event batches from seq 0 for default/vllm-a',
    'I1207 20:00:00.100000       1 zmq_client.go:744] Replayed 0 event batches from seq 0 for default/vllm-b',
    'I1207 20:00:01.000000       1 router.go:991] "tokenized using chat template" request_id="r0" message_count=2 '
    'tools_included=false token_count=900 add_generation_prompt=true add_special_tokens=false',
    'I1207 20:00:01.000000       1 router.go:670] Multi-strategy routing decision for request [r0]. Selected target pod: [vllm-a]. Candidate pod details:',
    'I1207 20:00:01.500000       1 zmq_client.go:384] Processed event batch 0 from default/vllm-a (topic=, 1 events)',
    'I1207 20:00:02.000000       1 router.go:991] "tokenized using chat template" request_id="r1" message_count=2 '
    'tools_included=false token_count=900 add_generation_prompt=true add_special_tokens=false',
    'I1207 20:00:02.000000       1 router.go:670] Multi-strategy routing decision for request [r1]. Selected target pod: [vllm-a]. Candidate pod details:',
]


def test_log_facts_and_last_processed():
    f = ec.log_facts(LINES, PODS)
    assert set(f["subscribed"]) == set(PODS)
    assert [(x["pod"], x["n"], x["from"]) for x in f["replayed"]] == [("vllm-a", 0, 0), ("vllm-b", 0, 0)]
    assert f["tokenized"] == {"r0": [900], "r1": [900]}
    assert f["route_line"] == {"r0": 5, "r1": 8}
    assert ec.last_processed_before(f["processed"], 5) == {}
    assert ec.last_processed_before(f["processed"], 8) == {"vllm-a": 0}
    assert f["bad"] == []


def test_log_facts_bad_lines_only_for_the_run_pods():
    lines = ['W1207 20:00:03.000000 1 zmq_client.go:421] Missed 2 events for default/vllm-a (last live/applied=1, current=4)',
             'W1207 20:00:03.000000 1 zmq_client.go:421] Missed 2 events for default/other (last live/applied=1, current=4)']
    assert len(ec.log_facts(lines, PODS)["bad"]) == 1


# --- validity ----------------------------------------------------------------

def valid_run():
    """A run that meets every check: two warm requests, one probe."""
    snap = {"engines": {p: {"uid": f"u-{p}", "containers": {"vllm": {"restart_count": 0}}} for p in PODS},
            "gateway": {"uid": "g", "pod": "gw-pod", "restart_count": 0}}
    run = {"kind": "evict", "engine_uids_before": ["old1", "old2"], "snapshot_start": snap,
           "gateway_config": {"pod": "gw-pod"},
           "engine_override_lines": {p: ["Overriding ... num_gpu_blocks_override=64"] for p in PODS},
           "gateway_problems": [], "victim": "vllm-a", "victim_prefixes": [1], "shared_blocks": {"1": 6}}
    w0 = req(0, "warm", 1, "vllm-a", {"vllm-a": 0.0, "vllm-b": 0.0}, (0, 0), 0)
    w1 = req(1, "warm", 1, "vllm-a", {"vllm-a": 100.0, "vllm-b": 0.0}, (7, 0), 7 * S)
    p = req(2, "probe", 1, "vllm-a", {"vllm-a": 85.0, "vllm-b": 0.0}, (6, 0), 6 * S)
    records = [w0, w1, p]
    subs = [{"pod": q, "gaps": [], "fetched": [], "held_pending": [], "notes": [], "bad_stores": 0,
             "unknown_removals": 0, "block_sizes": [S], "media": ["GPU"]} for q in PODS]
    lines = LINES[:4]
    for r in records:
        lines = lines + [
            f'I1207 20:00:0{r["index"]}.000000 1 router.go:991] "tokenized using chat template" '
            f'request_id="{r["request_id"]}" message_count=2 tools_included=false token_count=900 '
            'add_generation_prompt=true add_special_tokens=false',
            f'I1207 20:00:0{r["index"]}.000000 1 router.go:670] Multi-strategy routing decision for request '
            f'[{r["request_id"]}]. Selected target pod: [vllm-a]. Candidate pod details:']
    return run, records, subs, lines, copy.deepcopy(snap)


def test_valid_run_has_no_problems():
    run, records, subs, lines, end = valid_run()
    assert ec.validity(run, records, subs, lines, end, S, PODS) == []


def test_validity_catches_each_kind_of_problem():
    run, records, subs, lines, end = valid_run()
    run["engine_uids_before"] = ["u-vllm-a"]                       # not recreated
    records[2]["prompt_tokens"] = records[2]["token_count"] = 7 * S   # a multiple of the block size
    records[2]["engines"]["vllm-a"]["hit_tokens"] = 5 * S          # counter delta differs
    subs[0]["gaps"] = [{"expected": 3, "got": 5}]
    lines = lines + ['I1207 20:00:09.000000 1 zmq_client.go:744] Replayed 2 event batches from seq 3 for default/vllm-a']
    end["engines"]["vllm-b"]["containers"]["vllm"]["restart_count"] = 1
    problems = " | ".join(ec.validity(run, records, subs, lines, end, S, PODS))
    for needle in ("not recreated", "multiple of 128", "counter delta", "sequence gaps",
                   "other Replayed lines", "changed during the run"):
        assert needle in problems, needle


def test_validity_requires_the_gateway_tokenization_to_match():
    run, records, subs, lines, end = valid_run()
    lines = [l.replace("token_count=900", "token_count=901") if 'request_id="r2"' in l else l for l in lines]
    problems = ec.validity(run, records, subs, lines, end, S, PODS)
    assert any("gateway tokenized counts [901]" in p for p in problems)


def test_validity_warm_second_must_match_on_the_same_pod():
    run, records, subs, lines, end = valid_run()
    records[1]["gateway"] = gw("r1", "vllm-a", {"vllm-a": 85.0, "vllm-b": 0.0})
    problems = ec.validity(run, records, subs, lines, end, S, PODS)
    assert any("second request not a match of 100" in p for p in problems)


def test_validity_oracle_mismatch_is_a_problem():
    run, records, subs, lines, end = valid_run()
    records[2]["sub"]["vllm-a"]["h"] = 7
    problems = ec.validity(run, records, subs, lines, end, S, PODS)
    assert any("h differs from cached_tokens" in p for p in problems)


# --- result ------------------------------------------------------------------

def test_result_counts_and_lag():
    run, records, subs, lines, end = valid_run()
    res = ec.result(run, records, subs, lines, S, PODS)
    probe = res["probes"][0]
    assert probe["kind"] == "match" and probe["group"] == "all" and probe["victim_prefix"]
    # The subscriber had batch 5 of each engine; the gateway had processed none: lag.
    assert probe["lag"] == {"vllm-a": True, "vllm-b": True}
    assert res["counts"]["lag"] == 1 and res["counts"]["type"] == {}
    # With the gateway's processed lines up to date, the probe counts.
    for r in records:
        r["sub"] = {p: {**v, "last_seq": -1} for p, v in r["sub"].items()}
    res = ec.result(run, records, subs, lines, S, PODS)
    assert res["counts"]["type"] == {"match": 1} and res["counts"]["group"] == {"all:match": 1}


def test_validity_subscriber_and_gateway_problems():
    run, records, subs, lines, end = valid_run()
    subs[0].update(bad_stores=1, media=["CPU"], notes=[{"kind": "live_error"}])
    subs[1].update(block_sizes=[16])
    run["quiet_timeouts"] = ["t"]
    run["gateway_config"] = {"pod": "other"}
    records[2]["token_count"] = 901                                  # /tokenize disagrees with the engine
    records[1]["target_pod"] = "stranger"
    lines = lines[:1] + lines                                        # a second Subscribed line for vllm-a
    problems = " | ".join(ec.validity(run, records, subs, lines, end, S, PODS))
    for needle in ("malformed stores", "media ['CPU']", "live thread failed", "blocks of [16] tokens",
                   "not quiet", "not the pod at the start", "/tokenize count differs",
                   "not an engine of the run", "2 Subscribed lines"):
        assert needle in problems, needle


def test_validity_missing_startup_lines_and_override():
    run, records, subs, lines, end = valid_run()
    run["engine_override_lines"]["vllm-b"] = []
    lines = [l for l in lines if "Replayed" not in l and "vllm-b (model" not in l]
    problems = " | ".join(ec.validity(run, records, subs, lines, end, S, PODS))
    assert "no evidence of the run's KV cache size" in problems
    assert "no Subscribed line for vllm-b" in problems
    assert "no 'Replayed 0 event batches from seq 0' for vllm-a" in problems


def test_validity_subscriber_checks_must_fetch_nothing():
    # A batch fetched by a check means the subscriber did not have every batch before a request.
    run, records, subs, lines, end = valid_run()
    subs[1]["fetched"] = [4]
    assert ec.validity(run, records, subs, lines, end, S, PODS) == [
        "subscriber vllm-b: checks fetched batches [4]"]


def test_validity_subscribed_line_must_come_before_the_warm_phase():
    run, records, subs, lines, end = valid_run()
    late = [l for l in lines if "vllm-b (model" in l]
    lines = [l for l in lines if l not in late] + late       # Subscribed for vllm-b after every request
    assert ec.validity(run, records, subs, lines, end, S, PODS) == [
        "gateway: no Subscribed line for vllm-b before the warm phase"]


def test_validity_warm_first_request_must_be_fresh_and_reset_must_succeed():
    run, records, subs, lines, end = valid_run()
    records[0]["cached_tokens"] = records[0]["engines"]["vllm-a"]["hit_tokens"] = S
    records[0]["sub"]["vllm-a"]["h"] = 1
    run["kind"] = "evict-reset"
    problems = " | ".join(ec.validity(run, records, subs, lines, end, S, PODS))
    assert "first request reused 128 tokens" in problems and "reset did not answer success" in problems


def test_result_view_by_pod_role_misroute_and_unclassified():
    run, records, subs, lines, end = valid_run()
    for r in records:
        r["sub"] = {p: {**v, "last_seq": -1} for p, v in r["sub"].items()}
    # The probe went to the victim, which holds nothing, while the control pod holds the prefix.
    records[2]["sub"] = {"vllm-a": {"h": 0, "last_seq": -1}, "vllm-b": {"h": 6, "last_seq": -1}}
    records[2]["cached_tokens"] = records[2]["engines"]["vllm-a"]["hit_tokens"] = 0
    extra = req(3, "probe", 2, "vllm-a", {"vllm-a": None, "vllm-b": 0.0}, (0, 0), 0, last_seq=(-1, -1))
    run["shared_blocks"]["2"] = 6
    res = ec.result(run, records + [extra], subs, lines, S, PODS)
    c = res["counts"]
    assert c["type"] == {"over": 1} and c["misroute"] == 1
    assert c["view_victim_pod"] == {"over": 1} and c["view_control_pod"] == {"under": 1}
    assert c["unclassified"] == {"prefix-cache score N/A": 1}
    assert c["group"] == {"none:over": 1} and not res["no_control"]


def test_result_lag_on_one_pod_only():
    run, records, subs, lines, end = valid_run()
    for r in records:
        r["sub"] = {"vllm-a": {**r["sub"]["vllm-a"], "last_seq": -1}, "vllm-b": {**r["sub"]["vllm-b"], "last_seq": 4}}
    res = ec.result(run, records, subs, lines, S, PODS)
    assert res["probes"][0]["lag"] == {"vllm-a": False, "vllm-b": True} and res["counts"]["lag"] == 1


def test_validity_allows_loss_lines_for_the_loss_pods_only():
    run, records, subs, lines, end = valid_run()
    missed_a = 'W1207 20:00:09.000000 1 zmq_client.go:421] Missed 2 events for default/vllm-a (last live/applied=1, current=4)'
    replay_a = 'I1207 20:00:09.100000 1 zmq_client.go:744] Replayed 2 event batches from seq 2 for default/vllm-a'
    missed_b = missed_a.replace("vllm-a", "vllm-b")
    unsub_a = 'I1207 20:00:09.200000 1 manager.go:546] Unsubscribed from KV events for pod default/vllm-a'
    with_a = lines + [missed_a, replay_a]
    assert ec.validity(run, records, subs, with_a, end, S, PODS, loss_pods=("vllm-a",)) == []
    assert ec.validity(run, records, subs, with_a, end, S, PODS) != []           # the default stays strict
    problems = " | ".join(ec.validity(run, records, subs, lines + [missed_b], end, S, PODS, loss_pods=("vllm-a",)))
    assert "Missed 2 events for default/vllm-b" in problems
    problems = " | ".join(ec.validity(run, records, subs, lines + [unsub_a], end, S, PODS, loss_pods=("vllm-a",)))
    assert "Unsubscribed" in problems


def test_socket_and_clear_failures_are_bad_but_startup_replay_retries_are_not():
    retry = 'W1207 20:00:03.000000 1 zmq_client.go:686] Replay retry 1/3 from seq 5 failed for default/vllm-a: timeout'
    socket = 'E1207 20:00:03.000000 1 zmq_client.go:830] Failed to recreate replay socket for default/vllm-a: x'
    clear = 'E1207 20:00:03.000000 1 zmq_client.go:532] Failed to clear the cached view of default/vllm-a: x'
    reopened = 'I1207 20:00:03.000000 1 zmq_client.go:645] Reopened the replay socket for default/vllm-a'
    f = ec.log_facts([retry, socket, clear, reopened], PODS)
    assert [b["line"][:5] for b in f["bad_lines"]] == ["E1207", "E1207"]
    assert not any(b["loss"] for b in f["bad_lines"])
