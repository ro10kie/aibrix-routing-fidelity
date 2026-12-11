"""Black-box tests of the reduction, comparison and validity rules of the
live-cluster evidence (docs/design.md, section 5.20; harness/gatewayexport.py).

These tests are written from the protocol and the module's specification
alone. Where the specification leaves a return or input shape open (the Page
type's fields, the structure of a reading, what `table` takes), the test goes
through the documented string outputs and problem lists, and every place that
has to guess a shape says so with the comment "shape assumed".

The gateway pages here are synthetic. No gateway /metrics page has been
captured yet; they follow the format of Go's text writer (client_golang,
text format 0.0.4): label names sorted, `le` last, `_sum` before `_count`,
values such as `1`, `+Inf`, `0.30000000000000004` and `1e+06`. That this is
what the live gateway writes is an assumption that the step-1 smoke checks.
The engine pages are real vLLM 0.34.0 CPU pages from bench/testdata.
"""

import itertools
import json
import lzma
from functools import lru_cache
from pathlib import Path

import pytest

from harness.gatewayexport import (counts, differences, engine_histogram_lines, evaluate, load_reading,
                                   load_requests, parse_page, prompt, prompt_digest, reduce_gateway, rule_arms,
                                   rule_deployment, rule_engine_pods, rule_engines_during_reading,
                                   rule_engines_unchanged, rule_image, rule_order, rule_requests, rule_s0, rule_s1,
                                   rule_stable, stable, state_valid, table)

REPO = Path(__file__).resolve().parents[1]
CAPTURE = REPO / "bench" / "testdata" / "vllm-0.34-cpu-metrics-2"

A = "vllm-smollm2-569b975d48-2pzch"   # engine pod
B = "vllm-smollm2-569b975d48-7wqzt"   # engine pod
C = "vllm-smollm2-6f7c8d9e10-old01"   # a pod the gateway still reports that is not an engine pod of the state
ENGINES = [A, B]
GW = "aibrix-gateway-plugins-6d5b8c7f9-k2m4p"
GW_OTHER = "aibrix-gateway-plugins-7a1e2f3c4-p9r8s"
MASK = "GATEWAY_POD"


# --- label sets as Go's text writer prints them (sorted by name, `le` appended last) ---

def model_labels(pod: str, gw: str = GW) -> str:
    """A model-scoped vllm:* series on the gateway: the 9 default labels plus the engine's engine, model_name."""
    return (f'engine="0",engine_type="vllm",gateway_pod="{gw}",lora_adapter="",model="smollm2-135m",'
            f'model_name="smollm2-135m",namespace="default",pod="{pod}",role="",role_replica_index="",roleset=""')


def pod_labels(pod: str, gw: str = GW) -> str:
    """A pod-scoped series (model="") with no extras, like http_request_duration_highr_seconds."""
    return (f'engine_type="vllm",gateway_pod="{gw}",lora_adapter="",model="",namespace="default",pod="{pod}",'
            f'role="",role_replica_index="",roleset=""')


def http_labels(pod: str, gw: str = GW) -> str:
    return (f'engine_type="vllm",gateway_pod="{gw}",handler="/v1/chat/completions",lora_adapter="",method="POST",'
            f'model="",namespace="default",pod="{pod}",role="",role_replica_index="",roleset=""')


def highr_lines(pod: str, gw: str = GW) -> list[str]:
    n = "http_request_duration_highr_seconds"
    return [f'{n}_bucket{{{pod_labels(pod, gw)},le="0.01"}} 0',
            f'{n}_bucket{{{pod_labels(pod, gw)},le="+Inf"}} 0',
            f'{n}_sum{{{pod_labels(pod, gw)}}} 0',
            f'{n}_count{{{pod_labels(pod, gw)}}} 0']


def http_lines(pod: str, gw: str = GW) -> list[str]:
    n = "http_request_duration_seconds"
    return [f'{n}_bucket{{{http_labels(pod, gw)},le="0.5"}} 16',
            f'{n}_bucket{{{http_labels(pod, gw)},le="+Inf"}} 20',
            f'{n}_sum{{{http_labels(pod, gw)}}} 12.5',
            f'{n}_count{{{http_labels(pod, gw)}}} 20']


def iteration_lines(pod: str, gw: str = GW) -> list[str]:
    # A histogram whose name ends in _total: it must be kept by its TYPE, not dropped as a "counter".
    n = "iteration_tokens_total"
    return [f'{n}_bucket{{{model_labels(pod, gw)},le="1"}} 693',
            f'{n}_bucket{{{model_labels(pod, gw)},le="16384"}} 740',
            f'{n}_bucket{{{model_labels(pod, gw)},le="+Inf"}} 740',
            f'{n}_sum{{{model_labels(pod, gw)}}} 1e+06',
            f'{n}_count{{{model_labels(pod, gw)}}} 740']


def ttft_lines(pod: str, counts_by_le: tuple, total: str, gw: str = GW) -> list[str]:
    n = "time_to_first_token_seconds"
    les = ("0.001", "0.25", "1", "+Inf")
    return ([f'{n}_bucket{{{model_labels(pod, gw)},le="{le}"}} {v}' for le, v in zip(les, counts_by_le)]
            + [f'{n}_sum{{{model_labels(pod, gw)}}} {total}',
               f'{n}_count{{{model_labels(pod, gw)}}} {counts_by_le[-1]}'])


TTFT_A = ((0, 14, 44, 47), "17.295982599258423")
TTFT_B = ((0, 0, 0, 0), "0")
TTFT_C = ((0, 1, 1, 1), "0.30000000000000004")
P50_A, P90_A, P99_A = "0.33796296296296297", "0.6625000000000005", "2.2650000000000006"


def percentile_line(q: str, pod: str, value: str, gw: str = GW) -> str:
    return f"time_to_first_token_seconds_{q}{{{model_labels(pod, gw)}}} {value}"


def gateway_page(gw: str = GW) -> str:
    """A gateway page after requests (S1-like), families in Go's name order, with every trap of the reduction."""
    kv = "aibrix_kvcache_zmq_event_processing_duration_seconds"
    lines = [
        # A gateway histogram labelled pod_key, not pod: dropped.
        f"# HELP {kv} Time to process one KV event batch.",
        f"# TYPE {kv} histogram",
        f'{kv}_bucket{{pod_key="default/{A}",le="0.001"}} 2',
        f'{kv}_bucket{{pod_key="default/{A}",le="+Inf"}} 3',
        f'{kv}_sum{{pod_key="default/{A}"}} 0.0042',
        f'{kv}_count{{pod_key="default/{A}"}} 3',
        # A _p50 gauge whose base is not declared on the page at all: dropped.
        "# HELP e2e_request_latency_seconds_p50 End to end request latency.",
        "# TYPE e2e_request_latency_seconds_p50 gauge",
        f"e2e_request_latency_seconds_p50{{{model_labels(A, gw)}}} 0.5",
        # A metric whose name begins with gateway_pod_ (not the label); a counter: dropped.
        "# HELP gateway_pod_routing_total Requests routed by this gateway pod.",
        "# TYPE gateway_pod_routing_total counter",
        f'gateway_pod_routing_total{{gateway_pod="{gw}",pod="{A}"}} 7',
        "# HELP go_goroutines Number of goroutines that currently exist.",
        "# TYPE go_goroutines gauge",
        "go_goroutines 143",
        "# HELP http_request_duration_highr_seconds Latency with many buckets but no API specific labels.",
        "# TYPE http_request_duration_highr_seconds histogram",
        *highr_lines(A, gw), *highr_lines(B, gw),
        "# HELP http_request_duration_seconds Latency with only few buckets by handler.",
        "# TYPE http_request_duration_seconds histogram",
        *http_lines(A, gw),
        "# HELP iteration_tokens_total Histogram of number of tokens per engine_step.",
        "# TYPE iteration_tokens_total histogram",
        *iteration_lines(A, gw),
        # A plain gauge with an engine pod label: dropped.
        "# HELP kv_cache_usage_perc KV-cache usage.",
        "# TYPE kv_cache_usage_perc gauge",
        f"kv_cache_usage_perc{{{model_labels(A, gw)}}} 0.25",
        # A _p50 gauge whose base is a gauge, not a histogram: dropped.
        "# HELP kv_cache_usage_perc_p50 KV-cache usage.",
        "# TYPE kv_cache_usage_perc_p50 gauge",
        f"kv_cache_usage_perc_p50{{{model_labels(A, gw)}}} 0.25",
        "# HELP promhttp_metric_handler_requests_total Total number of scrapes by HTTP status code.",
        "# TYPE promhttp_metric_handler_requests_total counter",
        'promhttp_metric_handler_requests_total{code="200"} 12',
        # A histogram family declared with no samples.
        "# HELP request_prefill_time_seconds Histogram of time spent in PREFILL phase for request.",
        "# TYPE request_prefill_time_seconds histogram",
        # A gauge family whose name ends in _sum, with no histogram request_queue_time_seconds: dropped.
        "# HELP request_queue_time_seconds_sum Not a histogram sample.",
        "# TYPE request_queue_time_seconds_sum gauge",
        f"request_queue_time_seconds_sum{{{model_labels(A, gw)}}} 1.5",
        # A counter with an engine pod label: dropped.
        "# HELP request_success_total Count of successfully processed requests.",
        "# TYPE request_success_total counter",
        f"request_success_total{{{model_labels(A, gw)}}} 46",
        "# HELP time_to_first_token_seconds Time to first token in seconds",
        "# TYPE time_to_first_token_seconds histogram",
        *ttft_lines(A, *TTFT_A, gw=gw), *ttft_lines(B, *TTFT_B, gw=gw), *ttft_lines(C, *TTFT_C, gw=gw),
        # The engine-side _created gauge, as if exported: a gauge, not a histogram sample: dropped.
        "# HELP time_to_first_token_seconds_created Time to first token in seconds",
        "# TYPE time_to_first_token_seconds_created gauge",
        f"time_to_first_token_seconds_created{{{model_labels(A, gw)}}} 1.7968521514404466e+09",
        "# HELP time_to_first_token_seconds_p50 Time to first token in seconds",
        "# TYPE time_to_first_token_seconds_p50 gauge",
        percentile_line("p50", A, P50_A, gw), percentile_line("p50", C, "0.25", gw),
        # Not one of p50, p90, p99: dropped.
        "# HELP time_to_first_token_seconds_p75 Time to first token in seconds",
        "# TYPE time_to_first_token_seconds_p75 gauge",
        percentile_line("p75", A, "0.5", gw),
        "# HELP time_to_first_token_seconds_p90 Time to first token in seconds",
        "# TYPE time_to_first_token_seconds_p90 gauge",
        percentile_line("p90", A, P90_A, gw),
        "# HELP time_to_first_token_seconds_p99 Time to first token in seconds",
        "# TYPE time_to_first_token_seconds_p99 gauge",
        percentile_line("p99", A, P99_A, gw),
    ]
    return "\n".join(lines) + "\n"


def expected_reduction() -> list[str]:
    """Hand-picked: what the reduction of gateway_page() must be for ENGINES."""
    kept = (highr_lines(A, MASK) + highr_lines(B, MASK) + http_lines(A, MASK) + iteration_lines(A, MASK)
            + ttft_lines(A, *TTFT_A, gw=MASK) + ttft_lines(B, *TTFT_B, gw=MASK)
            + [percentile_line("p50", A, P50_A, MASK), percentile_line("p90", A, P90_A, MASK),
               percentile_line("p99", A, P99_A, MASK)])
    return sorted(kept)


def s0_gateway_page(gw: str = GW) -> str:
    """A gateway page before any request: histograms at zero for both engines, no _pNN family at all."""
    return "\n".join([
        "# HELP go_goroutines Number of goroutines that currently exist.",
        "# TYPE go_goroutines gauge",
        "go_goroutines 120",
        "# HELP http_request_duration_highr_seconds Latency with many buckets but no API specific labels.",
        "# TYPE http_request_duration_highr_seconds histogram",
        *highr_lines(A, gw), *highr_lines(B, gw),
        "# HELP time_to_first_token_seconds Time to first token in seconds",
        "# TYPE time_to_first_token_seconds histogram",
        *ttft_lines(A, *TTFT_B, gw=gw), *ttft_lines(B, *TTFT_B, gw=gw),
    ]) + "\n"


# --- real engine pages ---

@lru_cache(maxsize=None)
def engine_load_page() -> str:
    """The last load-phase body of capture 2 (638 lines; requests served, _count values above 0)."""
    return (CAPTURE / "payload-load.txt").read_text(encoding="utf-8")


@lru_cache(maxsize=None)
def capture_bodies(phase: str) -> tuple[str, str]:
    """Slots 0 and 1 of a phase. Only the first two records are decompressed: the whole phase is ~60 MB."""
    with lzma.open(CAPTURE / f"{phase}.jsonl.xz", "rt", encoding="utf-8", newline="\n") as f:
        records = [json.loads(line) for line in itertools.islice(f, 2)]
    assert [r["slot"] for r in records] == [0, 1]
    return records[0]["body"], records[1]["body"]


def sample_name(line: str) -> str:
    return line.split("{", 1)[0].split(" ", 1)[0]


# ============================================================================
# parse_page
# ============================================================================

def page_types(page) -> dict:
    # shape assumed: the TYPE lines are a mapping family -> type under one of these attribute names.
    for attr in ("types", "families", "family_types", "type_of"):
        if hasattr(page, attr):
            return dict(getattr(page, attr))
    if isinstance(page, tuple):
        return dict(page[0])
    raise AssertionError(f"cannot find the TYPE lines on {type(page).__name__} (shape assumed)")


def page_samples(page) -> list[tuple]:
    # shape assumed: the samples are a sequence of (line, name, labels, value), as tuples or as objects
    # with attributes of these names; labels an ordered sequence of (name, value) pairs.
    seq = None
    for attr in ("samples", "sample_lines", "lines"):
        if hasattr(page, attr):
            seq = getattr(page, attr)
            break
    if seq is None and isinstance(page, tuple):
        seq = page[1]
    assert seq is not None, f"cannot find the samples on {type(page).__name__} (shape assumed)"
    out = []
    for s in seq:
        if isinstance(s, tuple):
            line, name, labels, value = s
        else:
            line = next(getattr(s, a) for a in ("line", "raw", "text") if hasattr(s, a))
            name, labels, value = s.name, s.labels, s.value
        out.append((line, name, [tuple(p) for p in labels], value))
    return out


def test_parse_page_reads_type_lines_and_samples_with_exact_lines():
    text = ("# HELP h A histogram.\n"
            "# TYPE h histogram\n"
            'h_bucket{pod="vllm-a",le="+Inf"} 3\n'
            'h_sum{pod="vllm-a"} 0.30000000000000004\n'
            'h_count{pod="vllm-a"} 3\n'
            "# TYPE go_goroutines gauge\n"
            "go_goroutines 143\n"
            "# TYPE empty_h histogram\n"
            "\n")
    page = parse_page(text)
    assert page_types(page) == {"h": "histogram", "go_goroutines": "gauge", "empty_h": "histogram"}  # shape assumed
    assert page_samples(page) == [  # shape assumed
        ('h_bucket{pod="vllm-a",le="+Inf"} 3', "h_bucket", [("pod", "vllm-a"), ("le", "+Inf")], "3"),
        ('h_sum{pod="vllm-a"} 0.30000000000000004', "h_sum", [("pod", "vllm-a")], "0.30000000000000004"),
        ('h_count{pod="vllm-a"} 3', "h_count", [("pod", "vllm-a")], "3"),
        ("go_goroutines 143", "go_goroutines", [], "143"),
    ]


def test_parse_page_unescapes_label_values_and_keeps_the_line_verbatim():
    line = r'h_count{gateway_pod="gw",pod="other",zone="x\",pod=\"vllm-a",note="a\\b\nc"} 1'
    page = parse_page("# TYPE h histogram\n" + line + "\n")
    [(raw, name, labels, value)] = page_samples(page)  # shape assumed
    assert raw == line
    assert name == "h_count"
    assert labels == [("gateway_pod", "gw"), ("pod", "other"), ("zone", 'x",pod="vllm-a'), ("note", "a\\b\nc")]
    assert value == "1"


def test_parse_page_keeps_pod_key_and_gateway_pod_apart_from_pod():
    line = 'h_count{gateway_pod="vllm-a",pod_key="default/vllm-a"} 1'
    [(_, _, labels, _)] = page_samples(parse_page("# TYPE h histogram\n" + line + "\n"))  # shape assumed
    assert "pod" not in [n for n, _ in labels]
    assert labels == [("gateway_pod", "vllm-a"), ("pod_key", "default/vllm-a")]


# ============================================================================
# reduce_gateway
# ============================================================================

def test_the_reduction_keeps_exactly_the_engine_histograms_and_their_percentiles_masked_and_sorted():
    assert reduce_gateway(gateway_page(), ENGINES) == expected_reduction()


def test_the_reduction_has_32_lines_and_every_kept_line_is_masked():
    reduction = reduce_gateway(gateway_page(), ENGINES)
    assert len(reduction) == 19 + 3 + 10
    assert all(f'gateway_pod="{MASK}"' in line for line in reduction)
    assert not any(GW in line for line in reduction)
    assert reduction == sorted(reduction)


def test_the_reduction_drops_every_trap_family():
    names = {sample_name(line) for line in reduce_gateway(gateway_page(), ENGINES)}
    assert names == {
        "http_request_duration_highr_seconds_bucket", "http_request_duration_highr_seconds_sum",
        "http_request_duration_highr_seconds_count",
        "http_request_duration_seconds_bucket", "http_request_duration_seconds_sum",
        "http_request_duration_seconds_count",
        "iteration_tokens_total_bucket", "iteration_tokens_total_sum", "iteration_tokens_total_count",
        "time_to_first_token_seconds_bucket", "time_to_first_token_seconds_sum",
        "time_to_first_token_seconds_count",
        "time_to_first_token_seconds_p50", "time_to_first_token_seconds_p90", "time_to_first_token_seconds_p99",
    }


def test_the_reduction_drops_lines_of_pods_that_are_not_engine_pods_of_the_state():
    reduction = reduce_gateway(gateway_page(), ENGINES)
    assert not any(f'pod="{C}"' in line for line in reduction)
    only_a = reduce_gateway(gateway_page(), [A])
    assert only_a == [line for line in expected_reduction() if f',pod="{A}",' in line]
    assert len(only_a) == 22


def test_the_same_engines_under_two_gateway_pods_reduce_to_the_same_lines():
    assert reduce_gateway(gateway_page(GW), ENGINES) == reduce_gateway(gateway_page(GW_OTHER), ENGINES)


def test_pod_is_matched_by_exact_label_name_never_as_a_substring():
    text = ("# TYPE h histogram\n"
            # gateway_pod holds an engine pod's name, pod does not: a `pod="` substring match would keep it.
            'h_count{gateway_pod="vllm-a",pod="other"} 1\n'
            # pod_key is not pod.
            'h_count{pod_key="vllm-a"} 2\n'
            # No pod label at all.
            'h_count{gateway_pod="vllm-a"} 3\n'
            'h_count{gateway_pod="gw",pod="vllm-a"} 4\n')
    assert reduce_gateway(text, ["vllm-a"]) == [f'h_count{{gateway_pod="{MASK}",pod="vllm-a"}} 4']


def test_an_escaped_pod_inside_another_label_value_is_not_the_pod_label():
    # Split naively on commas, the zone value would yield a second pod="vllm-a" after the real pod="other".
    text = ("# TYPE h histogram\n"
            r'h_count{gateway_pod="gw",pod="other",zone="x\",pod=\"vllm-a"} 1' "\n")
    assert reduce_gateway(text, ["vllm-a"]) == []


def test_masking_replaces_only_the_gateway_pod_value_and_nothing_else_in_the_line():
    # role holds the gateway pod's name, zone holds the text gateway_pod="gw-1" (escaped), the value has
    # escapes of every kind: only the value of the label named exactly gateway_pod changes.
    line = (r'h_bucket{gateway_pod="gw-1",note="a\\b\nc",pod="vllm-a",role="gw-1",'
            r'zone="gateway_pod=\"gw-1\"",le="+Inf"} 1e+06')
    masked = (r'h_bucket{gateway_pod="GATEWAY_POD",note="a\\b\nc",pod="vllm-a",role="gw-1",'
              r'zone="gateway_pod=\"gw-1\"",le="+Inf"} 1e+06')
    assert reduce_gateway("# TYPE h histogram\n" + line + "\n", ["vllm-a"]) == [masked]


def test_a_label_whose_name_only_ends_in_gateway_pod_is_not_masked():
    line = 'h_count{gateway_pod="gw-1",old_gateway_pod="gw-0",pod="vllm-a"} 5'
    assert reduce_gateway("# TYPE h histogram\n" + line + "\n", ["vllm-a"]) == [
        'h_count{gateway_pod="GATEWAY_POD",old_gateway_pod="gw-0",pod="vllm-a"} 5']


def test_a_metric_named_gateway_pod_something_is_not_masked():
    # The family name begins with gateway_pod_; only the label value is masked.
    line = 'gateway_pod_latency_seconds_count{gateway_pod="gw-1",pod="vllm-a"} 2'
    assert reduce_gateway("# TYPE gateway_pod_latency_seconds histogram\n" + line + "\n", ["vllm-a"]) == [
        'gateway_pod_latency_seconds_count{gateway_pod="GATEWAY_POD",pod="vllm-a"} 2']


def test_the_reduction_is_sorted_after_masking():
    # Unmasked, the vllm-b line sorts first (gateway_pod="a" < "z"); masked, the vllm-a line does.
    text = ("# TYPE h histogram\n"
            'h_count{gateway_pod="z",pod="vllm-a"} 1\n'
            'h_count{gateway_pod="a",pod="vllm-b"} 2\n')
    assert reduce_gateway(text, ["vllm-a", "vllm-b"]) == [
        'h_count{gateway_pod="GATEWAY_POD",pod="vllm-a"} 1',
        'h_count{gateway_pod="GATEWAY_POD",pod="vllm-b"} 2']


def test_a_percentile_gauge_counts_when_its_histogram_is_declared_later_on_the_page():
    # The specification says "a histogram family on the same page", not "above".
    text = ("# TYPE h_p50 gauge\n"
            'h_p50{gateway_pod="gw",pod="vllm-a"} 0.5\n'
            "# TYPE h histogram\n"
            'h_count{gateway_pod="gw",pod="vllm-a"} 1\n')
    assert reduce_gateway(text, ["vllm-a"]) == [
        'h_count{gateway_pod="GATEWAY_POD",pod="vllm-a"} 1',
        'h_p50{gateway_pod="GATEWAY_POD",pod="vllm-a"} 0.5']


def test_a_percentile_gauge_of_a_family_declared_as_histogram_but_without_samples_is_kept():
    text = ("# TYPE h histogram\n"
            "# TYPE h_p99 gauge\n"
            'h_p99{gateway_pod="gw",pod="vllm-a"} 0.9\n')
    assert reduce_gateway(text, ["vllm-a"]) == ['h_p99{gateway_pod="GATEWAY_POD",pod="vllm-a"} 0.9']


def test_a_page_with_no_engine_lines_reduces_to_nothing():
    assert reduce_gateway("# TYPE go_goroutines gauge\ngo_goroutines 1\n", ENGINES) == []
    assert reduce_gateway("", ENGINES) == []


def test_an_s0_page_reduces_to_histograms_only():
    reduction = reduce_gateway(s0_gateway_page(), ENGINES)
    assert len(reduction) == 20
    assert not any("_p50" in line or "_p90" in line or "_p99" in line for line in reduction)


# ============================================================================
# engine_histogram_lines (real vLLM 0.34 pages)
# ============================================================================

def test_engine_histogram_lines_of_a_load_page_are_the_histogram_samples_in_page_order():
    page = engine_load_page()
    lines = engine_histogram_lines(page)
    page_lines = page.split("\n")
    assert len(lines) == 342
    assert sum(line.startswith("vllm:") for line in lines) == 312
    assert lines[0] == 'vllm:request_prompt_tokens_bucket{engine="0",le="1.0",model_name="smollm2-135m"} 0.0'
    assert lines[-1] == ('vllm:request_render_duration_seconds_sum{model_name="smollm2-135m",request_type="chat"} '
                         '0.11214325300034034')
    positions = [page_lines.index(line) for line in lines]
    assert positions == sorted(positions) and len(set(positions)) == len(positions)


def test_engine_histogram_lines_leave_out_created_gauges_and_summaries():
    lines = engine_histogram_lines(engine_load_page())
    names = {sample_name(line) for line in lines}
    assert not any(name.endswith("_created") for name in names)
    # Summaries also have _sum and _count samples.
    assert "http_request_size_bytes_count" not in names and "http_response_size_bytes_sum" not in names
    # A histogram whose name ends in _total is a histogram.
    assert "vllm:iteration_tokens_total_count" in names
    assert sum(sample_name(line).startswith("http_request_duration_seconds_") for line in lines) == 6
    assert len({sample_name(line).rsplit("_", 1)[0] for line in lines}) == 19


def test_engine_histogram_lines_of_an_idle_page_are_all_at_zero_and_skip_the_empty_family():
    idle, _ = capture_bodies("idle")
    lines = engine_histogram_lines(idle)
    assert len(lines) == 317
    count_values = [line.rsplit(" ", 1)[1] for line in lines if sample_name(line).endswith("_count")]
    assert count_values and set(count_values) == {"0.0"}
    # http_request_duration_seconds is declared as a histogram with no samples on an idle page.
    assert "# TYPE http_request_duration_seconds histogram" in idle
    assert not any(line.startswith("http_request_duration_seconds_") for line in lines)
    assert not any(line.startswith("vllm:request_render_duration_seconds") for line in lines)


def test_two_idle_pages_differ_but_their_histogram_lines_do_not():
    first, second = capture_bodies("idle")
    assert first != second
    assert engine_histogram_lines(first) == engine_histogram_lines(second)


def test_two_load_pages_differ_in_their_histogram_lines():
    first, second = capture_bodies("load")
    only_first, only_second = differences(engine_histogram_lines(first), engine_histogram_lines(second))
    assert (len(only_first), len(only_second)) == (36, 36)


def test_engine_histogram_lines_of_a_synthetic_page():
    text = ("# TYPE x histogram\n"
            'x_bucket{le="+Inf"} 1.0\n'
            "x_count 1.0\n"
            "x_sum 0.5\n"
            "# TYPE x_created gauge\n"
            "x_created 1.7e+09\n"
            "# TYPE s summary\n"
            "s_count 1.0\n"
            "s_sum 2.0\n"
            "# TYPE y_count gauge\n"
            "y_count 4.0\n"
            "# TYPE e histogram\n")
    assert engine_histogram_lines(text) == ['x_bucket{le="+Inf"} 1.0', "x_count 1.0", "x_sum 0.5"]


# ============================================================================
# differences, counts, stable
# ============================================================================

def test_differences_of_equal_reductions_are_empty():
    only_a, only_b = differences(["x", "y"], ["x", "y"])
    assert (list(only_a), list(only_b)) == ([], [])


def test_differences_are_sorted_lists_of_the_lines_each_side_lacks():
    only_a, only_b = differences(["z", "b", "a"], ["c", "a"])
    assert (only_a, only_b) == (["b", "z"], ["c"])


def test_differences_count_a_repeated_line_as_a_multiset():
    only_a, only_b = differences(["x", "y", "y"], ["y", "x"])
    assert (only_a, only_b) == (["y"], [])
    only_a, only_b = differences(["y"], ["y", "y", "y"])
    assert (only_a, only_b) == ([], ["y", "y"])


def test_one_changed_value_is_one_difference_each_way():
    base = reduce_gateway(gateway_page(GW), ENGINES)
    changed = gateway_page(GW_OTHER).replace(f" {P90_A}\n", " 0.6625000000000006\n")
    head = reduce_gateway(changed, ENGINES)
    only_base, only_head = differences(base, head)
    assert only_base == [percentile_line("p90", A, P90_A, MASK)]
    assert only_head == [percentile_line("p90", A, "0.6625000000000006", MASK)]


def test_counts_splits_kept_lines_into_histogram_and_percentile_lines_per_engine_pod():
    reduction = reduce_gateway(gateway_page(), ENGINES)
    assert counts(reduction, ENGINES) == {A: {"histogram": 19, "percentile": 3},
                                          B: {"histogram": 10, "percentile": 0}}


def test_counts_lists_an_engine_pod_with_no_lines_at_zero():
    # shape assumed: every engine pod is a key, even one with no kept line.
    reduction = reduce_gateway(gateway_page(), [A])
    assert counts(reduction, ENGINES) == {A: {"histogram": 19, "percentile": 3},
                                          B: {"histogram": 0, "percentile": 0}}


def test_stable_when_two_consecutive_reductions_are_equal_with_lines_for_each_engine():
    previous = reduce_gateway(gateway_page(GW), ENGINES)
    current = reduce_gateway(gateway_page(GW), ENGINES)
    assert stable(previous, current, ENGINES) is True


def test_not_stable_when_the_reductions_differ():
    previous = reduce_gateway(gateway_page(), ENGINES)
    current = reduce_gateway(gateway_page().replace(f" {P50_A}\n", " 0.34\n"), ENGINES)
    assert stable(previous, current, ENGINES) is False


def test_not_stable_while_an_engine_pod_has_no_lines_yet():
    # The gateway's first scrape of one engine is still under way: equal twice, but B is missing.
    partial = reduce_gateway(gateway_page(), [A])
    assert stable(partial, list(partial), ENGINES) is False
    assert stable([], [], ENGINES) is False


def test_not_stable_when_the_previous_reduction_lacks_a_line_the_current_one_has():
    current = reduce_gateway(gateway_page(), ENGINES)
    assert stable(current[:-1], current, ENGINES) is False


# ============================================================================
# The validity rules (5.20 "A valid state")
# ============================================================================

BASE_TAG, HEAD_TAG = "5303a54b", "90497457"
DIGEST = {"base": "b" * 64, "head": "c" * 64}
CONTAINER = {"name": "gateway-plugin", "args": ["-v=4"],
             "env": [{"name": "AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS", "value": "1000"}],
             "ports": [{"containerPort": 8080, "name": "metrics", "protocol": "TCP"}]}


def engine_pod(name: str, uid: str, ready: bool = True, restarts: int = 0) -> dict:
    return {"name": name, "uid": uid, "ready": ready, "restart_count": restarts}


PODS = [engine_pod(A, "uid-a"), engine_pod(B, "uid-b")]


# The protocol's order (V1-B): S0 base, S0 head, the requests, S1 head, S1 base. shape assumed: each
# reading.json holds started_utc and finished_utc as ISO times; one reading every 10 min from 10:00 UTC,
# each taking 2 min; the requests between 10:13 and 10:15.
ORDER = [("S0", "base"), ("S0", "head"), ("S1", "head"), ("S1", "base")]


def at(minute: int, second: int = 0) -> str:
    return f"2026-12-10T10:{minute:02d}:{second:02d}.000+00:00"


def reading(state: str = "S0", arm: str = "base", *, before=None, after=None, engine_pages=None,
            gateway_text=None, image=None, image_id=None, local_image_id="default", container=None,
            stable_=True, gw=None, engine_pages_end=None, started=None, finished=None, tag=None) -> dict:
    """One reading of one state under one arm. shape assumed: the keys follow the list of what reading.json
    holds in the specification (pods before and after, gateway pod, image, image ID, local image ID, the
    Deployment's container without image, stable or not, the accepted page); the image fields are given
    both flat and under "gateway" as harness.cluster.gateway_state returns them; the pages are loaded.
    engine_pages_end, the engines read again after the gateway (V1-E), are the first pages by default."""
    tag = tag or (BASE_TAG if arm == "base" else HEAD_TAG)
    k = ORDER.index((state, arm))
    gw = gw or (GW if arm == "base" else GW_OTHER)
    image = image or f"aibrix/gateway-plugins:{tag}"
    image_id = image_id or f"docker.io/library/import-2026-12-10@sha256:{DIGEST[arm]}"
    if local_image_id == "default":
        local_image_id = f"sha256:{DIGEST[arm]}"
    if gateway_text is None:
        gateway_text = s0_gateway_page(gw) if state == "S0" else gateway_page(gw)
    if engine_pages is None:
        page = capture_bodies("idle")[0] if state == "S0" else engine_load_page()
        engine_pages = {A: page, B: page}
    return {
        "state": state, "arm": arm, "tag": tag,
        "started_utc": started or at(10 * k), "finished_utc": finished or at(10 * k + 2),
        "pods_before": before if before is not None else [dict(p) for p in PODS],
        "pods_after": after if after is not None else [dict(p) for p in PODS],
        "gateway": {"pod": gw, "uid": f"uid-{gw}", "ready": True, "restart_count": 0,
                    "image": image, "image_id": image_id},
        "gateway_pod": gw, "image": image, "image_id": image_id, "local_image_id": local_image_id,
        "deployment_container": dict(container if container is not None else CONTAINER),
        "stable": stable_, "accepted": 2,
        "engine_pages": dict(engine_pages),
        "engine_pages_end": dict(engine_pages if engine_pages_end is None else engine_pages_end),
        "gateway_page": gateway_text,
        "reduction": reduce_gateway(gateway_text, ENGINES),
    }


def s0_pair(**head_overrides) -> list[dict]:
    return [reading("S0", "base"), reading("S0", "head", **head_overrides)]


def s1_pair(**base_overrides) -> list[dict]:
    return [reading("S1", "head"), reading("S1", "base", **base_overrides)]


def requests_record(**settle) -> dict:
    """The session's record of the requests as the protocol has them (V1-D): 20 requests, status 200,
    random, max_tokens 16, settled. shape assumed: load_requests's dict, rows and settle.json."""
    rows = [{"index": i, "utc": at(13, i), "prompt_sha256": prompt_digest(prompt(i)), "status": 200,
             "latency_s": 0.2, "target_pod": A if i % 2 else B, "error": None}
            for i in range(20)]
    meta = {"started_utc": at(13), "count": 20, "max_tokens": 16, "routing_strategy": "random", "settled": True,
            "finished_utc": at(15), **settle}
    return {"requests": rows, "settle": meta, "errors": []}


def names_rule(problem: str, rule: str) -> bool:
    """A problem names its rule: the rule's name, without rule_, with _, - or a space between words."""
    norm = problem.lower().replace("-", "_").replace(" ", "_")
    return rule in norm


def assert_fails(problems: list[str], rule: str) -> None:
    assert problems, f"expected {rule} to fail"
    assert all(isinstance(p, str) for p in problems)
    assert all(names_rule(p, rule) for p in problems), problems


# rule_engine_pods

def test_rule_engine_pods_holds_for_the_same_ready_pods_at_both_readings():
    assert rule_engine_pods(s0_pair()) == []


def test_rule_engine_pods_fails_when_a_pod_is_not_ready():
    after = [engine_pod(A, "uid-a", ready=False), engine_pod(B, "uid-b")]
    assert_fails(rule_engine_pods(s0_pair(after=after)), "engine_pods")


def test_rule_engine_pods_fails_when_a_pod_was_recreated_under_the_same_name():
    after = [engine_pod(A, "uid-a2"), engine_pod(B, "uid-b")]
    assert_fails(rule_engine_pods(s0_pair(after=after)), "engine_pods")


def test_rule_engine_pods_fails_when_an_engine_restarted():
    before = after = [engine_pod(A, "uid-a", restarts=1), engine_pod(B, "uid-b")]
    assert_fails(rule_engine_pods(s0_pair(before=before, after=after)), "engine_pods")


def test_rule_engine_pods_fails_when_a_different_pod_appears():
    after = [engine_pod(A, "uid-a"), engine_pod(C, "uid-c")]
    assert_fails(rule_engine_pods(s0_pair(after=after)), "engine_pods")


def test_rule_engine_pods_fails_when_a_restart_happens_inside_one_reading():
    after = [engine_pod(A, "uid-a"), engine_pod(B, "uid-b", restarts=1)]
    assert_fails(rule_engine_pods([reading("S0", "base", after=after), reading("S0", "head", before=after,
                                                                                after=after)]), "engine_pods")


# rule_engines_unchanged

def test_rule_engines_unchanged_holds_when_only_non_histogram_lines_changed():
    first, second = capture_bodies("idle")   # they differ in process_cpu_seconds_total only
    readings = [reading("S0", "base", engine_pages={A: first, B: first}),
                reading("S0", "head", engine_pages={A: second, B: first})]
    assert rule_engines_unchanged(readings) == []


def test_rule_engines_unchanged_fails_when_an_engine_histogram_moved():
    first, second = capture_bodies("load")
    readings = [reading("S1", "head", engine_pages={A: first, B: first}),
                reading("S1", "base", engine_pages={A: first, B: second})]
    assert_fails(rule_engines_unchanged(readings), "engines_unchanged")


# rule_engines_during_reading (V1-E (a))

def test_rule_engines_during_reading_holds_when_the_engine_pages_at_both_ends_have_the_same_histograms():
    assert rule_engines_during_reading(reading("S0", "base")) == []
    assert rule_engines_during_reading(reading("S1", "head")) == []


def test_rule_engines_during_reading_ignores_a_counter_and_a_gauge_that_changed():
    first, second = capture_bodies("idle")   # they differ in process_cpu_seconds_total (a counter) only
    gauge = 'vllm:num_requests_waiting{engine="0",model_name="smollm2-135m"} 0.0'
    assert gauge in second
    second = second.replace(gauge, gauge[:-3] + "3.0")
    r = reading("S0", "head", engine_pages={A: first, B: first}, engine_pages_end={A: second, B: second})
    assert rule_engines_during_reading(r) == []


def test_rule_engines_during_reading_fails_when_an_engine_histogram_moved_during_the_reading():
    first, second = capture_bodies("load")
    r = reading("S1", "base", engine_pages={A: first, B: first}, engine_pages_end={A: first, B: second})
    problems = rule_engines_during_reading(r)
    assert_fails(problems, "engines_during_reading")
    assert len(problems) == 1 and B in problems[0] and A not in problems[0]


def test_rule_engines_during_reading_fails_when_the_histogram_lines_come_in_another_order():
    lines = engine_load_page().split("\n")
    i = next(k for k, line in enumerate(lines) if "_bucket{" in line)
    swapped = "\n".join(lines[:i] + [lines[i + 1], lines[i]] + lines[i + 2:])
    r = reading("S1", "head", engine_pages_end={A: engine_load_page(), B: swapped})
    problems = rule_engines_during_reading(r)
    assert_fails(problems, "engines_during_reading")
    assert len(problems) == 1 and B in problems[0]


@pytest.mark.parametrize("end", ["start", "end"])
def test_rule_engines_during_reading_names_the_pod_and_the_end_of_a_missing_page(end):
    page = capture_bodies("idle")[0]
    pages = {"engine_pages": {A: page, B: page}, "engine_pages_end": {A: page, B: page}}
    del pages["engine_pages" if end == "start" else "engine_pages_end"][A]
    problems = rule_engines_during_reading(reading("S0", "base", **pages))
    assert_fails(problems, "engines_during_reading")
    assert len(problems) == 1 and A in problems[0] and end in problems[0]


def test_a_state_with_an_engine_that_moved_inside_one_reading_is_invalid():
    first, second = capture_bodies("load")
    pair = [reading("S1", "head", engine_pages={A: first, B: first}, engine_pages_end={A: second, B: first}),
            reading("S1", "base", engine_pages={A: first, B: first})]
    assert rule_engines_unchanged(pair) == []       # the first pages of the two readings agree
    valid, problems = state_valid(pair, None, requests_record())
    assert valid is False
    assert any(names_rule(p, "engines_during_reading") for p in problems)


def test_load_reading_keeps_the_second_engine_pages_apart_from_the_first(tmp_path):
    # shape assumed: the read command names the second pages end-engine-<pod>.txt.
    first, second = capture_bodies("idle")
    session = write_session(tmp_path / "session")
    d = session / "S0-base"
    for pod in ENGINES:
        (d / f"end-engine-{pod}.txt").write_text(second, encoding="utf-8")
    loaded = load_reading(d)
    assert loaded["engine_pages"] == {A: first, B: first}
    assert loaded["engine_pages_end"] == {A: second, B: second}


# rule_requests (V1-D (a))

def test_rule_requests_holds_for_the_protocols_record():
    assert rule_requests(requests_record()) == []


@pytest.mark.parametrize("change", [
    {"routing_strategy": "prefix-cache"}, {"max_tokens": 64}, {"settled": False}])
def test_rule_requests_fails_for_another_strategy_length_or_unsettled_engines(change):
    assert_fails(rule_requests(requests_record(**change)), "requests")


def test_rule_requests_fails_for_19_requests_or_a_status_other_than_200():
    record = requests_record()
    record["requests"] = record["requests"][:19]
    assert_fails(rule_requests(record), "requests")
    record = requests_record(count=21)
    record["requests"].append(dict(record["requests"][0], index=20, prompt_sha256=prompt_digest(prompt(20))))
    problems = rule_requests(record)
    assert_fails(problems, "requests")
    assert any("21" in p for p in problems)
    record = requests_record()
    record["requests"][5]["status"] = 500
    problems = rule_requests(record)
    assert_fails(problems, "requests")
    assert "5" in problems[0]


@pytest.mark.parametrize("missing", ["requests", "settle"])
def test_rule_requests_fails_when_a_file_of_the_record_is_missing(missing):
    record = requests_record()
    record[missing] = None
    problems = rule_requests(record)
    assert_fails(problems, "requests")
    assert ("requests.jsonl" if missing == "requests" else "settle.json") in problems[0]


def test_s1_is_invalid_without_the_record_and_s0_does_not_need_it():
    valid, problems = state_valid(s1_pair())
    assert valid is False and problems and all(names_rule(p, "requests") for p in problems)
    assert state_valid(s0_pair()) == (True, [])
    assert state_valid(s0_pair(), None, requests_record(settled=False)) == (True, [])


# rule_arms (V1-F (a))

def test_rule_arms_holds_for_one_tag_per_arm_with_different_image_ids():
    assert rule_arms(all_states()) == []


def test_rule_arms_fails_when_both_arms_are_read_under_one_image():
    readings = s0_pair() + s1_pair()
    for r in readings:
        if r["arm"] == "head":
            r["tag"], r["local_image_id"] = BASE_TAG, f"sha256:{DIGEST['base']}"
    assert_fails(rule_arms(readings), "arms")


def test_a_session_whose_s1_base_runs_another_tag_is_invalid_in_both_states():
    # S1-base carries its own tag and local image ID, so rule_image alone passes it.
    other = reading("S1", "base", tag="0123abcd", image="aibrix/gateway-plugins:0123abcd",
                    image_id=f"docker.io/library/import-2026-12-10@sha256:{'e' * 64}",
                    local_image_id=f"sha256:{'e' * 64}")
    assert rule_image(other) == []
    readings = {(r["state"], r["arm"]): r for r in s0_pair() + [reading("S1", "head"), other]}
    result = evaluate(readings, requests_record())
    for state in ("S0", "S1"):
        assert result[state]["valid"] is False
        assert any(names_rule(p, "arms") for p in result[state]["problems"])


# rule_order (V1-B: S0 base, S0 head, the requests, S1 head, S1 base)

def test_rule_order_holds_for_the_protocols_order():
    assert rule_order(all_states(), requests_record()) == []


def test_a_session_whose_s0_readings_came_in_the_other_order_is_invalid():
    readings = [reading("S0", "base", started=at(11)), reading("S0", "head", started=at(10))] + s1_pair()
    assert_fails(rule_order(readings, requests_record()), "order")
    valid, problems = state_valid(readings[:2], readings, requests_record())
    assert valid is False and any(names_rule(p, "order") for p in problems)


def test_a_session_whose_s1_readings_came_in_the_other_order_is_invalid():
    readings = s0_pair() + [reading("S1", "head", started=at(31)), reading("S1", "base", started=at(30))]
    assert_fails(rule_order(readings, requests_record()), "order")


def test_requests_sent_before_s0_ended_or_after_s1_started_break_the_order():
    early = requests_record(started_utc=at(1))
    assert_fails(rule_order(all_states(), early), "order")
    late = requests_record()
    late["requests"][19]["utc"] = at(25)
    assert_fails(rule_order(all_states(), late), "order")
    unsettled_at_s1 = requests_record(finished_utc=at(21))
    valid, problems = state_valid(s1_pair(), all_states(), unsettled_at_s1)
    assert valid is False and any(names_rule(p, "order") for p in problems)


# rule_image

def test_rule_image_holds_when_the_running_image_is_the_arms_tag_with_its_local_digest():
    assert rule_image(reading("S0", "base")) == []
    assert rule_image(reading("S1", "head")) == []


def test_rule_image_fails_when_the_gateway_runs_the_other_arms_tag():
    wrong = reading("S0", "base", image=f"aibrix/gateway-plugins:{HEAD_TAG}")
    assert_fails(rule_image(wrong), "image")


def test_rule_image_fails_when_the_digest_is_not_the_local_one():
    wrong = reading("S0", "head", image_id=f"docker.io/library/import-2026-12-10@sha256:{'d' * 64}")
    assert_fails(rule_image(wrong), "image")


def test_rule_image_fails_when_the_local_image_is_missing():
    assert_fails(rule_image(reading("S0", "base", local_image_id=None)), "image")


# rule_deployment

def all_states() -> list[dict]:
    return s0_pair() + s1_pair()


def test_rule_deployment_holds_when_the_container_is_the_same_at_every_reading():
    assert rule_deployment(all_states()) == []


def test_rule_deployment_fails_when_the_environment_changed():
    changed = dict(CONTAINER, env=CONTAINER["env"] + [{"name": "AIBRIX_EXTRA", "value": "1"}])
    readings = s0_pair() + s1_pair(container=changed)
    assert_fails(rule_deployment(readings), "deployment")


def test_rule_deployment_fails_when_the_arguments_changed():
    readings = s0_pair(container=dict(CONTAINER, args=["-v=5"])) + s1_pair()
    assert_fails(rule_deployment(readings), "deployment")


def test_rule_deployment_ignores_the_image_if_a_container_still_carries_it():
    # shape assumed: the specification says the container is compared "with image removed"; if the stored
    # container still holds image, the two arms must not count as a change.
    readings = [reading("S0", arm, container=dict(CONTAINER, image=f"aibrix/gateway-plugins:{tag}"))
                for arm, tag in (("base", BASE_TAG), ("head", HEAD_TAG))]
    assert rule_deployment(readings) == []


# rule_stable

def test_rule_stable_holds_for_an_accepted_reading():
    assert rule_stable(reading("S0", "base")) == []


def test_rule_stable_fails_when_the_page_never_became_stable():
    assert_fails(rule_stable(reading("S0", "base", stable_=False)), "stable")


# rule_s0 / rule_s1

def test_rule_s0_holds_with_no_percentile_line_under_either_image():
    assert rule_s0(s0_pair()) == []


def test_rule_s0_fails_when_one_arm_has_a_percentile_line():
    page = s0_gateway_page(GW_OTHER) + ("# TYPE time_to_first_token_seconds_p50 gauge\n"
                                        + percentile_line("p50", B, "0.1", GW_OTHER) + "\n")
    assert_fails(rule_s0(s0_pair(gateway_text=page)), "s0")


def test_rule_s1_holds_with_observations_and_percentiles_in_both_arms():
    assert rule_s1(s1_pair()) == []


def test_rule_s1_fails_when_no_engine_histogram_has_observations():
    idle, _ = capture_bodies("idle")
    readings = [reading("S1", "head", engine_pages={A: idle, B: idle}),
                reading("S1", "base", engine_pages={A: idle, B: idle})]
    assert_fails(rule_s1(readings), "s1")


def test_rule_s1_fails_when_one_arm_has_no_percentile_line():
    assert_fails(rule_s1(s1_pair(gateway_text=s0_gateway_page(GW))), "s1")


# state_valid

def test_a_state_whose_rules_all_hold_is_valid():
    assert state_valid(s0_pair()) == (True, [])
    assert state_valid(s1_pair(), None, requests_record()) == (True, [])


def test_a_state_with_one_unstable_reading_is_invalid_and_says_why():
    valid, problems = state_valid(s1_pair(stable_=False), None, requests_record())
    assert valid is False
    assert problems and any(names_rule(p, "stable") for p in problems)


def test_an_s0_state_with_a_percentile_line_is_invalid():
    page = s0_gateway_page(GW_OTHER) + ("# TYPE time_to_first_token_seconds_p99 gauge\n"
                                        + percentile_line("p99", A, "0.9", GW_OTHER) + "\n")
    valid, problems = state_valid(s0_pair(gateway_text=page))
    assert valid is False
    assert any(names_rule(p, "s0") for p in problems)


def test_problems_of_several_rules_are_all_reported():
    after = [engine_pod(A, "uid-a", ready=False), engine_pod(B, "uid-b")]
    valid, problems = state_valid(s0_pair(after=after, local_image_id=None))
    assert valid is False
    assert any(names_rule(p, "engine_pods") for p in problems)
    assert any(names_rule(p, "image") for p in problems)


# ============================================================================
# table
# ============================================================================

def write_session(root: Path, overrides: dict | None = None, record: dict | None = None) -> Path:
    """The four readings as the read command lays them out: <state>-<arm>/ with engine-<pod>.txt,
    gateway-<n>.txt, gateway.txt, end-engine-<pod>.txt and reading.json, and the record of the requests
    (requests.jsonl, settle.json) in the session. shape assumed: reading.json holds the keys of reading()
    without the loaded pages. record=False writes no record."""
    overrides = overrides or {}
    for state, arm in ORDER:
        r = reading(state, arm, **overrides.get((state, arm), {}))
        d = root / f"{state}-{arm}"
        d.mkdir(parents=True)
        for pod, text in r.pop("engine_pages").items():
            (d / f"engine-{pod}.txt").write_text(text, encoding="utf-8")
        for pod, text in r.pop("engine_pages_end").items():
            (d / f"end-engine-{pod}.txt").write_text(text, encoding="utf-8")
        page = r.pop("gateway_page")
        r.pop("reduction")
        for n in (1, 2):
            (d / f"gateway-{n}.txt").write_text(page, encoding="utf-8")
        (d / "gateway.txt").write_text(page, encoding="utf-8")
        (d / "reading.json").write_text(json.dumps(r, indent=2), encoding="utf-8")
    if record is not False:
        record = record or requests_record()
        (root / "requests.jsonl").write_text("".join(json.dumps(row) + "\n" for row in record["requests"]),
                                             encoding="utf-8")
        (root / "settle.json").write_text(json.dumps(record["settle"]), encoding="utf-8")
    return root


def table_of(session: Path) -> str:
    # shape assumed: table takes the session directory.
    return table(session)


def test_the_table_of_a_passing_session(tmp_path):
    out = table_of(write_session(tmp_path / "session"))
    assert "harness.gatewayexport table" in out
    for word in ("S0", "S1", "base", "head"):
        assert word in out
    rows = [line for line in out.splitlines() if line.startswith("|")]
    arms = [("base" if DIGEST["base"][:12] in row else "head")
            for row in rows if DIGEST["base"][:12] in row or DIGEST["head"][:12] in row]
    assert arms == ["base", "head", "head", "base"]
    # The kept lines per engine pod: S1 has 19 histogram and 3 percentile lines for A.
    assert any("19" in row and "3" in row for row in rows)
    last = [line for line in out.splitlines() if line.strip()][-1].lower()
    assert "pass" in last
    assert "not" not in last and "fail" not in last


def test_the_table_of_a_session_with_one_difference_does_not_pass(tmp_path):
    changed = gateway_page(GW).replace(f" {P99_A}\n", " 2.3\n")
    session = write_session(tmp_path / "session", {("S1", "base"): {"gateway_text": changed}})
    out = table_of(session)
    last = [line for line in out.splitlines() if line.strip()][-1].lower()
    assert "not" in last or "fail" in last


def test_the_table_of_a_session_with_an_invalid_state_does_not_pass(tmp_path):
    session = write_session(tmp_path / "session", {("S0", "head"): {"stable_": False}})
    out = table_of(session)
    assert any(names_rule(line, "stable") for line in out.splitlines())
    last = [line for line in out.splitlines() if line.strip()][-1].lower()
    assert "not" in last or "fail" in last


def test_the_table_of_a_session_without_the_record_of_the_requests_does_not_pass(tmp_path):
    session = write_session(tmp_path / "session", record=False)
    assert load_requests(session)["requests"] is None
    out = table_of(session)
    s1_row = next(line for line in out.splitlines() if line.startswith("| S1 |") and "sha256" not in line)
    s0_row = next(line for line in out.splitlines() if line.startswith("| S0 |") and "sha256" not in line)
    assert names_rule(s1_row, "requests") and "| no |" in s1_row
    assert "| yes |" in s0_row
    last = [line for line in out.splitlines() if line.strip()][-1].lower()
    assert "not" in last or "fail" in last


def test_the_table_of_a_session_whose_requests_used_prefix_cache_does_not_pass(tmp_path):
    session = write_session(tmp_path / "session", record=requests_record(routing_strategy="prefix-cache"))
    out = table_of(session)
    assert "prefix-cache" in out
    last = [line for line in out.splitlines() if line.strip()][-1].lower()
    assert "not" in last or "fail" in last


@pytest.mark.parametrize("pod", ENGINES)
def test_the_session_layout_used_by_the_table_tests_has_one_page_per_engine(tmp_path, pod):
    # A check of this file's own helper, so a table failure is not a broken fixture.
    session = write_session(tmp_path / "session")
    for state, arm in ORDER:
        assert (session / f"{state}-{arm}" / f"engine-{pod}.txt").is_file()
        assert (session / f"{state}-{arm}" / f"end-engine-{pod}.txt").is_file()
        assert (session / f"{state}-{arm}" / "gateway.txt").is_file()
    assert (session / "requests.jsonl").is_file() and (session / "settle.json").is_file()


def test_the_table_of_a_session_whose_records_name_no_harness_commit_node_or_engine_image(tmp_path):
    # write_session's readings and settle.json carry none of the keys that name the code and the
    # cluster (harness, node, engine_images), as the smoke's session: the table is still made, says
    # so, and the evidence still passes, since these lines are no rule.
    out = table_of(write_session(tmp_path / "session"))
    cluster = next(line for line in out.splitlines() if line.startswith("- cluster:"))
    assert "node: not recorded" in cluster and "image not recorded" in cluster
    lines = out.splitlines()
    harness = lines[lines.index(cluster) + 1]
    assert harness.startswith("- harness")
    for record in ("S0-base", "S0-head", "S1-head", "S1-base", "settle.json"):
        assert f"{record} not recorded" in harness
    last = [line for line in out.splitlines() if line.strip()][-1].lower()
    assert "pass" in last and "not" not in last
