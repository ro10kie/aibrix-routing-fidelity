from harness.cluster import parse_prometheus, parse_route_logs

METRICS = """# HELP vllm:prefix_cache_hits_total hits
# TYPE vllm:prefix_cache_hits_total counter
vllm:prefix_cache_queries_total{engine="0",model_name="m"} 4048.0
vllm:prefix_cache_hits_total{engine="0",model_name="m"} 3200.0
vllm:prefix_cache_hits_total{engine="1",model_name="m"} 10.0
vllm:other_total 5.0
"""


def test_parse_prometheus_sums_label_sets():
    got = parse_prometheus(METRICS, ("vllm:prefix_cache_queries_total", "vllm:prefix_cache_hits_total"))
    assert got == {"vllm:prefix_cache_queries_total": 4048.0, "vllm:prefix_cache_hits_total": 3210.0}


def test_parse_prometheus_missing_metric_is_zero():
    assert parse_prometheus("", ("x_total",)) == {"x_total": 0.0}


LOGS = [
    'I1201 03:10:00.000001       1 router.go:1075] "prefix_cache_matched_pods" request_id="abc-1" '
    'target_pod="vllm-a" target_pod_ip="10.0.0.1" matched_pods=map[default/vllm-a:100 default/vllm-b:40] '
    'pod_request_count=map[default/vllm-a:0 default/vllm-b:1]',
    # Real line from the gateway at 5eb34877ee63 (maps rendered as JSON).
    'I1201 03:06:56.703317       1 router.go:1098] "prefix_cache_fallback_least_request_count" '
    'request_id="abc-2" target_pod="vllm-b" target_pod_ip="10.244.0.28" matched_pods={} '
    'pod_request_count={"default/vllm-a":0,"default/vllm-b":0}',
    'I1201 03:10:00.000003       1 other.go:1] "unrelated" request_id="abc-1"',
]


def test_parse_route_logs():
    got = parse_route_logs(LOGS, year=2026)
    assert set(got) == {"abc-1", "abc-2"}
    rec = got["abc-1"][0]
    assert rec["msg"] == "prefix_cache_matched_pods"
    assert rec["target_pod"] == "vllm-a"
    assert rec["matched_pods"] == {"default/vllm-a": 100, "default/vllm-b": 40}
    assert got["abc-2"][0]["matched_pods"] == {}
    assert got["abc-2"][0]["pod_request_count"] == {"default/vllm-a": 0, "default/vllm-b": 0}
    assert rec["logged_utc"] == "2026-12-01T03:10:00.000+00:00"


# Real lines from the gateway at 5eb34877ee63 with the default blend (2026-12-02).
MULTI = [
    "I1202 16:23:29.897122       1 router.go:670] Multi-strategy routing decision for request "
    "[94c42c4d-7a5b-49f7-a8aa-994e21dfa679]. Selected target pod: [vllm-smollm2-5ddb99cc97-5mxjm]. "
    "Candidate pod details:",
    "  [*] Pod: vllm-smollm2-5ddb99cc97-5mxjm  | FinalScore: 1.0000 | Outstanding: 0    | Details: "
    "prefix-cache(raw:100.00, norm:1.00, weight:0.556), load-balance(raw:0.00, norm:1.00, weight:0.444)",
    "  [ ] Pod: vllm-smollm2-5ddb99cc97-526nz  | FinalScore: 0.4444 | Outstanding: 0    | Details: "
    "prefix-cache(raw:0.00, norm:0.00, weight:0.000), load-balance(raw:0.00, norm:1.00, weight:0.444)",
    'I1202 16:23:29.897175       1 gateway_req_body.go:234] "request_start" '
    'request_id="94c42c4d-7a5b-49f7-a8aa-994e21dfa679" target_pod="vllm-smollm2-5ddb99cc97-5mxjm"',
]


def test_parse_multi_strategy_record():
    got = parse_route_logs(MULTI, year=2026)
    assert list(got) == ["94c42c4d-7a5b-49f7-a8aa-994e21dfa679"]
    (rec,) = got["94c42c4d-7a5b-49f7-a8aa-994e21dfa679"]
    assert rec["msg"] == "multi_strategy_decision"
    assert rec["target_pod"] == "vllm-smollm2-5ddb99cc97-5mxjm"
    assert rec["prefix_cache_raw"] == {"vllm-smollm2-5ddb99cc97-5mxjm": 100.0, "vllm-smollm2-5ddb99cc97-526nz": 0.0}
    assert rec["final_scores"]["vllm-smollm2-5ddb99cc97-526nz"] == 0.4444
    assert rec["outstanding"] == {"vllm-smollm2-5ddb99cc97-5mxjm": 0, "vllm-smollm2-5ddb99cc97-526nz": 0}
    assert rec["logged_utc"] == "2026-12-02T16:23:29.897+00:00"


def test_parse_multi_strategy_na_score():
    # Constructed, not captured: a scorer that fails logs raw:N/A on every pod
    # (router.go, scoreAndRank), and the router prints Outstanding: N/A when the
    # cache is unavailable.
    head = MULTI[0]
    na = ("  [*] Pod: vllm-smollm2-5ddb99cc97-5mxjm  | FinalScore: 0.4444 | Outstanding: N/A  | Details: "
          "prefix-cache(raw:N/A, norm:0.00, weight:0.000), load-balance(raw:0.00, norm:1.00, weight:0.444)")
    (rec,) = parse_route_logs([head, na])["94c42c4d-7a5b-49f7-a8aa-994e21dfa679"]
    assert rec["prefix_cache_raw"] == {"vllm-smollm2-5ddb99cc97-5mxjm": None}
    assert rec["outstanding"] == {"vllm-smollm2-5ddb99cc97-5mxjm": None}
    assert "logged_utc" not in rec


def test_multi_strategy_record_does_not_swallow_the_next_record():
    got = parse_route_logs(MULTI[:2] + LOGS[:1])
    assert set(got) == {"94c42c4d-7a5b-49f7-a8aa-994e21dfa679", "abc-1"}


def k8s_pod(ns, name, uid, restarts, labels=None, ready=True, image=None, image_id=None, deleting=False,
            containers=("main",)):
    meta = {"namespace": ns, "name": name, "uid": uid, "labels": labels or {}}
    if deleting:
        meta["deletionTimestamp"] = "2026-12-05T10:00:00Z"
    return {"metadata": meta,
            "spec": {"containers": [{"name": c, "image": image} for c in containers]},
            "status": {"podIP": "10.0.0.9",
                       "containerStatuses": [{"name": c, "restartCount": restarts, "imageID": image_id,
                                              "containerID": f"containerd://{name}-{c}"} for c in containers],
                       "conditions": [{"type": "Ready", "status": "True" if ready else "False"}]}}


def test_snapshot_reads_engines_system_pods_and_the_gateway():
    from harness.cluster import snapshot
    gw = k8s_pod("aibrix-system", "gw-1", "g1", 2, {"app": "gateway-plugins"}, image="aibrix/gateway-plugins:abc",
                 image_id="docker.io/library/import@sha256:feed", containers=("gateway-plugin",))
    old_gw = k8s_pod("aibrix-system", "gw-0", "g0", 0, {"app": "gateway-plugins"}, deleting=True,
                     containers=("gateway-plugin",))
    api = k8s_pod("kube-system", "kube-apiserver", "k1", 1)
    engine = k8s_pod("default", "e-0", "e0", 3, containers=("vllm", "sidecar"))
    snap = snapshot([engine], [gw, old_gw, api, engine])
    assert snap["engines"] == {"e-0": {"uid": "e0", "ip": "10.0.0.9", "containers": {
        "vllm": {"restart_count": 3, "container_id": "containerd://e-0-vllm"},
        "sidecar": {"restart_count": 3, "container_id": "containerd://e-0-sidecar"}}}}
    assert snap["system"] == {"aibrix-system/gw-1": {"uid": "g1", "restarts": 2},
                              "kube-system/kube-apiserver": {"uid": "k1", "restarts": 1}}
    assert snap["gateway"] == {"pod": "gw-1", "uid": "g1", "ready": True, "restart_count": 2,
                               "image": "aibrix/gateway-plugins:abc",
                               "image_id": "docker.io/library/import@sha256:feed"}


def test_gateway_state_wants_exactly_one_live_gateway_pod():
    from harness.cluster import gateway_state
    a = k8s_pod("aibrix-system", "gw-1", "g1", 0, {"app": "gateway-plugins"}, containers=("gateway-plugin",))
    b = k8s_pod("aibrix-system", "gw-2", "g2", 0, {"app": "gateway-plugins"}, containers=("gateway-plugin",))
    assert gateway_state([a, b]) == {"error": "found 2 gateway pods"}
    assert gateway_state([])["error"] == "found 0 gateway pods"
