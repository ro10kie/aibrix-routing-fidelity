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
    got = parse_route_logs(LOGS)
    assert set(got) == {"abc-1", "abc-2"}
    rec = got["abc-1"][0]
    assert rec["msg"] == "prefix_cache_matched_pods"
    assert rec["target_pod"] == "vllm-a"
    assert rec["matched_pods"] == {"default/vllm-a": 100, "default/vllm-b": 40}
    assert got["abc-2"][0]["matched_pods"] == {}
    assert got["abc-2"][0]["pod_request_count"] == {"default/vllm-a": 0, "default/vllm-b": 0}
