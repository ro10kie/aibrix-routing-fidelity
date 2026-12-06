"""The run checks of docs/design.md, section 5.7 (harness/verify.py)."""

import copy
import json

from harness.verify import (VMODULE, after_fault_counts, boundaries, config_problems, engine_restarted_pods,
                            expected_restarts, faulted_pod_counts, first_routed_to, held_before, image_problems,
                            log_pattern, pod_log_events, request_utc, snapshot_problems, stale_count, stale_scores,
                            verification, warm_problems, without_record)

POD, OTHER = "vllm-a-xyz12", "vllm-b-abc34"
INJECTED = "2026-12-05T10:00:00+00:00"
STARTED = "2026-12-05T10:00:40+00:00"   # the restarted container's startedAt
BOUNDARY = "2026-12-05T10:00:41+00:00"  # one second later, for an engine container (R3)
IMAGE = "aibrix/gateway-plugins:base"


def snap(vllm_a=0, cid_a="c-a0", sidecar_a=None, vllm_b=0, gateway_restarts=0, image_id="sha256:base",
         system_restarts=0):
    containers_a = {"vllm": {"restart_count": vllm_a, "container_id": cid_a}}
    if sidecar_a is not None:
        containers_a["sidecar"] = {"restart_count": sidecar_a, "container_id": f"s-{sidecar_a}"}
    return {
        "engines": {POD: {"uid": "ua", "ip": "10.0.0.1", "containers": containers_a},
                    OTHER: {"uid": "ub", "ip": "10.0.0.2",
                            "containers": {"vllm": {"restart_count": vllm_b, "container_id": f"c-b{vllm_b}"}}}},
        "system": {"kube-system/kube-apiserver": {"uid": "k1", "restarts": system_restarts}},
        "gateway": {"pod": "gw", "uid": "g1", "ready": True, "restart_count": gateway_restarts,
                    "image": IMAGE, "image_id": f"docker.io/library/import@{image_id}"},
    }


RESTART = {"fault": "restart_container", "pod": POD, "container": "vllm", "injected_utc": INJECTED,
           "container_started_utc": STARTED, "prefix_holders": {"0": POD, "1": POD, "2": OTHER}}
EXPECTED = {"tag": "base", "image": IMAGE, "image_id": "sha256:base"}


def test_an_engine_restart_that_restarted_only_the_engine_is_valid():
    assert snapshot_problems(snap(), snap(vllm_a=1, cid_a="c-a1"), RESTART) == []


def test_validity_catches_every_unexplained_change():
    problems = snapshot_problems(snap(), snap(vllm_a=2, cid_a="c-a2", vllm_b=1, gateway_restarts=1,
                                              image_id="sha256:head", system_restarts=3), RESTART)
    assert f"{POD}/vllm restarted 2 times, expected 1" in problems
    assert f"{OTHER}/vllm restarted 1 times, expected 0" in problems
    assert "gateway restart_count changed: 0 -> 1" in problems
    assert "gateway image_id changed: docker.io/library/import@sha256:base -> " \
           "docker.io/library/import@sha256:head" in problems
    assert "system pod restarted: kube-system/kube-apiserver (0 -> 3)" in problems


def test_the_gateway_must_run_the_stated_arm():
    gateway = snap()["gateway"]
    assert image_problems(gateway, EXPECTED) == []
    assert image_problems(gateway, None) == ["gateway image not stated (--gateway-image)"]
    head = {"tag": "head", "image": "aibrix/gateway-plugins:head", "image_id": "sha256:head"}
    assert image_problems(gateway, head) == [
        "gateway runs aibrix/gateway-plugins:base, not aibrix/gateway-plugins:head",
        "gateway image ID base is not that of aibrix/gateway-plugins:head (head)"]
    assert image_problems(gateway, {**EXPECTED, "image_id": None}) == [f"{IMAGE} is not in local Docker"]


def test_a_pause_must_keep_the_container():
    pause = {"fault": "pause_engine", "pod": POD, "container": "vllm", "injected_utc": INJECTED}
    assert snapshot_problems(snap(), snap(), pause) == []
    assert snapshot_problems(snap(), snap(cid_a="c-new"), pause) == \
        [f"{POD}/vllm container ID changed without a restart"]
    assert engine_restarted_pods(pause) == []
    assert boundaries(pause) == {POD: INJECTED}


def test_a_sidecar_restart_restarts_the_sidecar_and_not_the_engine():
    sidecar = {"fault": "restart_container", "pod": POD, "container": "sidecar", "injected_utc": INJECTED,
               "container_started_utc": STARTED}
    assert expected_restarts(sidecar) == {(POD, "sidecar"): 1}
    assert snapshot_problems(snap(sidecar_a=0), snap(sidecar_a=1), sidecar) == []
    assert snapshot_problems(snap(sidecar_a=0), snap(sidecar_a=1, vllm_a=1, cid_a="c-a1"), sidecar) == \
        [f"{POD}/vllm restarted 1 times, expected 0"]
    assert engine_restarted_pods(sidecar) == []
    assert boundaries(sidecar) == {POD: STARTED}


def test_a_replaced_system_pod_or_gateway_error_is_a_problem():
    end = snap()
    end["system"] = {"kube-system/kube-apiserver-new": {"uid": "k2", "restarts": 0}}
    end["gateway"] = {"error": "found 2 gateway pods"}
    problems = snapshot_problems(snap(), end, RESTART)
    assert "gateway: found 2 gateway pods" in problems
    assert "system pod gone or replaced: kube-system/kube-apiserver" in problems
    assert "new system pod: kube-system/kube-apiserver-new" in problems


def test_inplace_update_expects_every_engine_restarted_once_and_has_a_boundary_per_pod():
    inplace = {"fault": "inplace_image_update", "container": "vllm", "injected_utc": INJECTED,
               "pods": [{"pod": POD, "started_after": STARTED}, {"pod": OTHER, "started_after": None}]}
    assert snapshot_problems(snap(), snap(vllm_a=1, cid_a="c-a1", vllm_b=1), inplace) == []
    assert engine_restarted_pods(inplace) == sorted([POD, OTHER])
    assert boundaries(inplace) == {POD: BOUNDARY, OTHER: INJECTED}


def test_an_engine_restart_starts_one_second_after_its_whole_second_start():
    # startedAt names the second the engine started in; a request routed within
    # it can still reach the old engine (docs/design.md, section 5.8, R3).
    assert boundaries(RESTART) == {POD: BOUNDARY}
    assert boundaries({**RESTART, "fault": "crash_engine"}) == {POD: BOUNDARY}
    assert boundaries({**RESTART, "container_started_utc": None}) == {POD: INJECTED}


# Line formats from pkg/kvevent/manager.go:407 and :527 and
# pkg/cache/kvcache/zmq_client.go:539 and :744 at 1ec8682d.
def line(time, text):
    return f"I1205 {time}       1 x.go:1] {text}"


H_LINES = [
    line("09:59:00.000000", f"Subscribed to KV events for pod default/{POD} (model: m, IP: 10.0.0.1)"),
    line("10:00:41.000000", f"Unsubscribed from KV events for pod default/{POD}"),
    line("10:00:41.500000", f"Unsubscribed from KV events for pod default/{POD}-other"),
    line("10:01:30.000000", f"Subscribed to KV events for pod default/{POD} (model: m, IP: 10.0.0.1)"),
    line("10:01:30.013000", f"Replayed 0 event batches from seq 0 for default/{POD}"),
]
B_LINES = [
    line("10:01:36.000000", f"KV event publisher default/{POD} restarted; resetting sequence and cached view"),
]


def test_log_pattern_of_the_fix():
    events = pod_log_events(H_LINES, POD, 2026)
    assert [e["kind"] for e in events] == ["subscribed", "unsubscribed", "subscribed", "replayed"]
    p = log_pattern(events, INJECTED, first_routed="2026-12-05T10:01:35+00:00")
    assert p["pattern"] == "H" and p["replayed_batches"] == 0 and p["resets"] == 0
    assert p["lines"] == ["unsubscribed", "subscribed", "replayed"]


def test_the_fix_needs_the_unsubscribe_first_and_a_replay_from_seq_0():
    events = pod_log_events(H_LINES, POD, 2026)
    # A request reached the restarted container (10:00:40.5) before the Unsubscribed line (10:00:41).
    assert log_pattern(events, INJECTED, first_routed="2026-12-05T10:00:40.500+00:00")["pattern"] == "other"
    later = pod_log_events(H_LINES[:-1] + [H_LINES[-1].replace("from seq 0", "from seq 7")], POD, 2026)
    assert log_pattern(later, INJECTED, first_routed=None)["pattern"] == "other"


def test_a_reset_line_does_not_change_the_pattern_of_the_fix():
    # Section 5.7: a reset line in H would clear only the new client's
    # entries; it is reported, and does not fail the run.
    lines = H_LINES + [line("10:01:40.000000", f"KV event publisher default/{POD} restarted; "
                                               "resetting sequence and cached view")]
    p = log_pattern(pod_log_events(lines, POD, 2026), INJECTED, first_routed="2026-12-05T10:01:35+00:00")
    assert p["pattern"] == "H" and p["resets"] == 1


def test_log_pattern_of_main_and_of_a_quiet_pod():
    p = log_pattern(pod_log_events(B_LINES, POD, 2026), INJECTED, first_routed="2026-12-05T10:01:35+00:00")
    assert p["pattern"] == "B" and p["resets"] == 1
    assert log_pattern(pod_log_events(B_LINES, POD, 2026), INJECTED, first_routed=None)["pattern"] == "other"
    assert log_pattern([], INJECTED, first_routed=None)["pattern"] == "none"


def req(index, pod, prefix, routed, status=200, phase="after", raw=None, sent=None):
    gateway = []
    if routed:
        gateway = [{"logged_utc": f"2026-12-05T{routed}+00:00", "msg": "multi_strategy_decision",
                    "prefix_cache_raw": raw or {}}]
    return {"type": "request", "index": index, "phase": phase, "status": status, "target_pod": pod,
            "prefix_id": prefix, "gateway": gateway, "sent_utc": f"2026-12-05T{sent}+00:00" if sent else None}


def res(index, pod, kind):
    return {"index": index, "target_pod": pod, "kind": kind}


RECORDS = [req(0, POD, 0, "09:59:30", phase="warm", raw={POD: 100.0, OTHER: 0.0}),  # before the fault
           req(1, POD, 8, "10:00:00.170", status=503),           # to the old container, after the injection
           req(2, POD, 1, "10:00:01", raw={POD: 100.0}),          # served by the old engine before it died
           req(3, OTHER, 0, "10:01:00", raw={OTHER: 0.0}),        # the restarted pod is not a candidate yet
           req(4, POD, 0, "10:01:35", raw={POD: 100.0, OTHER: 0.0}),   # first for prefix 0: stale
           req(5, POD, 0, "10:01:36", raw={POD: 100.0, OTHER: 0.0}),   # repeat, the first still running
           req(6, POD, 1, "10:01:37", status=503, raw={POD: 0.0, OTHER: 0.0}),  # failed, but read the index
           req(7, POD, 1, "10:01:38", raw={POD: 100.0, OTHER: 0.0}),   # after the failed request for prefix 1
           req(8, OTHER, 2, "10:01:39", raw={POD: 0.0, OTHER: 100.0}),  # another pod's prefix
           req(9, OTHER, 3, None),                                       # no routing record
           req(10, POD, 1, "09:59:40", phase="warm", raw={POD: 0.0, OTHER: 0.0})]  # before the fault
RESULTS = [res(0, POD, "match"), res(1, POD, "skip"), res(2, POD, "match"), res(3, OTHER, "match"),
           res(4, POD, "over"), res(5, POD, "over"), res(6, POD, "skip"), res(7, POD, "match"),
           res(8, OTHER, "match"), res(9, OTHER, "skip"), res(10, POD, "match")]
BOUNDS = {POD: STARTED}


def test_requests_to_the_old_container_are_not_counted():
    # Requests 1 and 2 were routed after the injection, but before the
    # restarted container started.
    assert request_utc(first_routed_to(RESULTS, RECORDS, POD, STARTED)) == "2026-12-05T10:01:35+00:00"
    assert request_utc(first_routed_to(RESULTS, RECORDS, POD, INJECTED)) == "2026-12-05T10:00:00.170+00:00"


def test_stale_counts_every_request_to_the_restarted_container():
    # 4 and 5 are over. 6 failed: unclassified, and it left prefix 1 in the
    # gateway's entries for the pod, so 7 is reported apart (R2).
    assert stale_count(RESULTS, RECORDS, BOUNDS, first_per_prefix=False) == \
        {"stale": 2, "routed": 2, "under": 0, "unclassified": 1, "repeat_over": None, "repeat_routed": None,
         "repeat_unclassified": None, "after_failed": 1, "after_failed_over": 0}


def test_stale_in_the_load_scenario_counts_the_first_request_per_prefix():
    # Prefix 0: 4 first (over), 5 a repeat. Prefix 1: 6 first, failed, so
    # unclassified; 7 a repeat.
    assert stale_count(RESULTS, RECORDS, BOUNDS, first_per_prefix=True) == \
        {"stale": 1, "routed": 1, "under": 0, "unclassified": 1, "repeat_over": 1, "repeat_routed": 2,
         "repeat_unclassified": 0, "after_failed": None, "after_failed_over": None}


def test_counts_on_the_faulted_pod():
    assert faulted_pod_counts(RESULTS, RECORDS, BOUNDS) == {POD: {"over": 2, "skip": 1, "match": 1}}


def test_stale_scores_read_the_restarted_pods_first_score_per_held_prefix():
    readings = stale_scores(RECORDS, BOUNDS, {POD: [0, 1]})
    # prefix 0: request 4 (100, stale); prefix 1: request 6, failed, still read the index (0).
    assert [(s["prefix_id"], s["index"], s["score"]) for s in readings] == [(0, 4, 100.0), (1, 6, 0.0)]


def test_stale_scores_skip_blend_off_records():
    off = copy.deepcopy(RECORDS)
    for r in off:
        for g in r["gateway"]:
            g["msg"] = "prefix_cache_matched_pods"
    assert stale_scores(off, BOUNDS, {POD: [0, 1]}) == []


# The gateway routes without a routing record when one candidate pod is left,
# and adds the prefix to that pod's entries all the same (docs/design.md,
# section 5.8). In a load run, the load-imbalance gate can leave the restarted pod.
ONE_POD = [req(0, POD, 0, "09:59:30", phase="warm", raw={POD: 100.0, OTHER: 0.0}),
           req(1, POD, 0, None, phase="load", sent="10:01:30"),                     # no record: first for prefix 0
           req(2, POD, 0, "10:01:35", phase="load", raw={POD: 100.0, OTHER: 0.0}),  # G = 100 from request 1
           req(3, OTHER, 1, "10:01:36", phase="load", raw={POD: 0.0, OTHER: 0.0})]
ONE_POD_RESULTS = [res(0, POD, "match"), res(1, POD, "skip"), res(2, POD, "match"), res(3, OTHER, "match")]


def test_a_request_without_a_routing_record_counts():
    first = first_routed_to(ONE_POD_RESULTS, ONE_POD, POD, STARTED)
    assert first["index"] == 1 and request_utc(first) == "2026-12-05T10:01:30+00:00"
    # It takes prefix 0's first slot, unclassified; request 2 is a repeat (R1).
    assert stale_count(ONE_POD_RESULTS, ONE_POD, BOUNDS, first_per_prefix=True) == \
        {"stale": 0, "routed": 0, "under": 0, "unclassified": 1, "repeat_over": 0, "repeat_routed": 1,
         "repeat_unclassified": 0, "after_failed": None, "after_failed_over": None}
    assert faulted_pod_counts(ONE_POD_RESULTS, ONE_POD, BOUNDS) == {POD: {"skip": 1, "match": 1}}
    assert without_record(ONE_POD, BOUNDS) == {POD: 1}
    # It ends the stale-score search for prefix 0: request 2's 100 is not stale.
    assert stale_scores(ONE_POD, BOUNDS, {POD: [0]}) == []


def test_a_sequential_request_without_a_record_or_a_send_time():
    records = [req(0, POD, 0, "09:59:30", phase="warm", raw={POD: 100.0, OTHER: 0.0}),
               req(1, POD, 0, None),   # after the warm phase, so after the boundary
               req(2, POD, 1, "10:01:40", raw={POD: 0.0, OTHER: 0.0})]
    results = [res(0, POD, "match"), res(1, POD, "skip"), res(2, POD, "match")]
    first = first_routed_to(results, records, POD, STARTED)
    assert first["index"] == 1 and request_utc(first) is None
    assert stale_count(results, records, BOUNDS, first_per_prefix=False)["unclassified"] == 1
    # Its time is not known, so it cannot be shown to come after the Unsubscribed line.
    events = pod_log_events(H_LINES, POD, 2026)
    assert log_pattern(events, INJECTED, None, untimed=True)["pattern"] == "other"


def test_held_prefixes_are_those_of_every_request_routed_before_the_boundary():
    # docs/design.md, section 5.8, R6 as revised: the gateway added each to the
    # pod's entries when it routed the request, whether it then succeeded or not.
    records = [req(0, POD, 5, "09:59:10", phase="warm"),
               req(1, OTHER, 5, "09:59:20", phase="warm"),           # the last holder is another pod
               req(2, POD, 6, "09:59:50", status=503, phase="warm"),  # failed: still in the entries
               req(3, POD, 7, None, phase="load", sent="09:59:59"),   # before the fault, no record
               req(4, POD, 9, "10:00:05", phase="load"),               # after the injection, old engine
               req(5, POD, 4, None, phase="warm"),                     # warm, no time: before the fault
               req(6, POD, 11, "10:00:42", phase="load")]              # after the boundary
    assert held_before(records, POD, BOUNDARY) == [4, 5, 6, 7, 9]
    assert held_before(records, OTHER, BOUNDARY) == [5]


def test_after_fault_counts_use_routing_time_or_phase():
    assert after_fault_counts(RESULTS, RECORDS, INJECTED) == {"skip": 3, "match": 4, "over": 2}


CONFIG = {"image": IMAGE, "auto_blend": True, "args": ["--enable-kv-sync", VMODULE]}


def run_rows(expected=EXPECTED, config=CONFIG):
    run = {"type": "run", "started_utc": "2026-12-05T09:58:00+00:00", "snapshot_start": snap(),
           "expected_gateway": expected, "gateway_config": config}
    return [run, {"type": "fault", **RESTART}, *copy.deepcopy(RECORDS)]


def test_verification_row():
    row = verification(run_rows(), {"ok": True}, RESULTS, H_LINES, snap(vllm_a=1, cid_a="c-a1"), 2026)
    assert row["valid"] and row["problems"] == []
    assert row["engine_restarted_pods"] == [POD] and row["boundaries"] == {POD: BOUNDARY}
    assert row["stale"]["stale"] == 2 and row["stale"]["after_failed"] == 1
    # Prefix 8: request 1 failed on the old container after the injection, before the boundary.
    assert row["held_before_boundary"] == {POD: [0, 1, 8]}
    assert [s["score"] for s in row["stale_scores"]] == [100.0, 0.0]
    # Unsubscribed at 10:00:41, before request 4 was routed to the restarted container at 10:01:35.
    assert row["patterns"][POD]["pattern"] == "H" and row["patterns"][POD]["first_routed_index"] == 4
    assert row["faulted_pod_counts"] == {POD: {"over": 2, "skip": 1, "match": 1}}
    assert row["without_record_on_faulted_pods"] == {POD: 0}
    json.dumps(row)  # the row goes into the run file


def test_a_run_whose_scenario_checks_failed_or_that_names_no_arm_is_not_valid():
    row = verification(run_rows(), {"ok": False}, RESULTS, [], snap(vllm_a=1, cid_a="c-a1"), 2026)
    assert not row["valid"] and not row["checks_ok"] and row["problems"] == []
    row = verification(run_rows(expected=None), {"ok": True}, RESULTS, [], snap(vllm_a=1, cid_a="c-a1"), 2026)
    assert not row["valid"] and row["problems"] == ["gateway image not stated (--gateway-image)"]


def test_every_run_checks_the_gateway_configuration():
    # docs/design.md, section 5.8, R7: what the arm runner checks at its start.
    assert config_problems(CONFIG) == []
    assert config_problems({**CONFIG, "auto_blend": False}) == ["gateway runs with auto-blend off"]
    assert config_problems({**CONFIG, "args": ["-v=4"]}) == [f"gateway args lack {VMODULE}"]
    assert config_problems(None) == ["gateway configuration not recorded"]
    row = verification(run_rows(config={**CONFIG, "auto_blend": False}), {"ok": True}, RESULTS, H_LINES,
                       snap(vllm_a=1, cid_a="c-a1"), 2026)
    assert not row["valid"] and row["problems"] == ["gateway runs with auto-blend off"]


def test_every_warm_request_needs_a_routing_record_and_a_match():
    # docs/design.md, section 5.8, R5: without its records, the gateway's view
    # of the run is not known to be complete.
    assert warm_problems(RESULTS, RECORDS) == []
    records = copy.deepcopy(RECORDS)
    records[0]["gateway"] = []
    results = [res(0, POD, "skip"), *RESULTS[1:10], res(10, POD, "under")]
    assert warm_problems(results, records) == ["warm requests without a routing record: [0]",
                                               "warm requests not a match: 10 (under)"]
    row = verification([*run_rows()[:2], *records], {"ok": True}, results, H_LINES,
                       snap(vllm_a=1, cid_a="c-a1"), 2026)
    assert not row["valid"]


def test_a_request_is_timed_by_its_routing_record_before_its_send_time():
    r = req(0, POD, 0, "10:01:35", sent="10:01:34.900")
    assert request_utc(r) == "2026-12-05T10:01:35+00:00"
    assert request_utc(req(1, POD, 0, None, sent="10:01:34.900")) == "2026-12-05T10:01:34.900+00:00"
    assert request_utc(req(2, POD, 0, None)) is None


def test_a_warm_request_without_any_time_comes_before_the_fault():
    records = [req(0, POD, 3, None, phase="warm"), req(1, POD, 3, "10:01:35", raw={POD: 100.0, OTHER: 0.0})]
    results = [res(0, POD, "skip"), res(1, POD, "over")]
    assert first_routed_to(results, records, POD, STARTED)["index"] == 1
    assert held_before(records, POD, BOUNDARY) == [3]
    assert stale_count(results, records, BOUNDS, first_per_prefix=False)["stale"] == 1


def test_requests_are_ordered_by_routing_time_not_by_index():
    # Concurrent requests: index 1 was sent first but routed after index 2.
    records = [req(1, POD, 0, "10:01:36", phase="load", raw={POD: 100.0, OTHER: 0.0}),
               req(2, POD, 0, "10:01:35", phase="load", raw={POD: 100.0, OTHER: 0.0})]
    results = [res(1, POD, "match"), res(2, POD, "over")]
    assert first_routed_to(results, records, POD, STARTED)["index"] == 2
    assert stale_count(results, records, BOUNDS, first_per_prefix=True)["stale"] == 1
    assert [s["index"] for s in stale_scores(records, BOUNDS, {POD: [0]})] == [2]


def test_the_verification_of_a_run_whose_first_request_has_no_time():
    # A sequential request without a routing record: it cannot be shown to come
    # after the Unsubscribed line, so the pattern is not H.
    records = [req(0, POD, 0, "09:59:30", phase="warm", raw={POD: 100.0, OTHER: 0.0}),
               req(1, POD, 0, None),
               req(2, POD, 1, "10:01:40", raw={POD: 0.0, OTHER: 0.0})]
    results = [res(0, POD, "match"), res(1, POD, "skip"), res(2, POD, "match")]
    row = verification([*run_rows()[:2], *records], {"ok": True}, results, H_LINES,
                       snap(vllm_a=1, cid_a="c-a1"), 2026)
    assert row["valid"]
    assert row["patterns"][POD]["pattern"] == "other" and row["patterns"][POD]["first_routed_index"] == 1


def test_a_request_without_a_record_before_the_boundary_is_not_counted_on_the_pod():
    early = req(9, POD, 2, None, phase="load", sent="10:00:20")   # before the boundary
    assert without_record([early, *ONE_POD], BOUNDS) == {POD: 1}


def test_a_failed_request_without_a_score_ends_the_stale_score_search():
    records = [req(1, POD, 0, None, status=503, phase="load", sent="10:01:30"),
               req(2, OTHER, 0, "10:01:35", phase="load", raw={POD: 100.0, OTHER: 0.0})]
    # The 100 comes from request 1's entry: the gateway added it when it routed request 1.
    assert stale_scores(records, BOUNDS, {POD: [0]}) == []


def test_each_restarted_pod_keeps_its_own_failed_prefixes():
    # V3 restarts both engines. A failed request on one pod says nothing about
    # the other pod's entries for the same prefix.
    records = [req(1, POD, 0, "10:01:30", status=503),
               req(2, OTHER, 0, "10:01:35", raw={POD: 0.0, OTHER: 100.0}),
               req(3, POD, 0, "10:01:40", raw={POD: 100.0, OTHER: 0.0})]
    results = [res(1, POD, "skip"), res(2, OTHER, "over"), res(3, POD, "over")]
    assert stale_count(results, records, {POD: STARTED, OTHER: STARTED}, first_per_prefix=False) == \
        {"stale": 1, "routed": 1, "under": 0, "unclassified": 1, "repeat_over": None, "repeat_routed": None,
         "repeat_unclassified": None, "after_failed": 1, "after_failed_over": 1}


def test_a_failed_warm_request_is_not_a_match():
    records = copy.deepcopy(RECORDS)
    records[0]["status"] = 503
    assert warm_problems([res(0, POD, "skip"), *RESULTS[1:]], records) == ["warm requests not a match: 0 (skip)"]


def test_the_configuration_needs_both_log_levels():
    assert config_problems({**CONFIG, "args": ["-vmodule=router=4"]}) == [f"gateway args lack {VMODULE}"]


def test_a_failing_verification_is_recorded_as_an_invalid_run(tmp_path):
    import argparse
    from harness.scenario import append_verification

    class BrokenKube:
        def cluster_snapshot(self, selector):
            raise RuntimeError("Unable to connect to the server")

    path = tmp_path / "r.jsonl"
    path.write_text("")
    row = append_verification(BrokenKube(), argparse.Namespace(engine_selector="app=x"), path, run_rows(),
                              {"ok": True}, None)
    assert not row["valid"]
    assert row["problems"] == ["verification failed: RuntimeError: Unable to connect to the server"]
    assert json.loads(path.read_text())["type"] == "verification"
