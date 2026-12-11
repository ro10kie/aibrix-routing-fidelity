"""The live-cluster evidence of docs/design.md, section 5.20 (harness/gatewayexport.py).

No gateway /metrics page has been captured yet. The gateway pages here are
synthetic, modelled on Go's text format as client_golang writes it: label
names sorted, `le` last, `_sum` before `_count`, values such as `1`, `+Inf`,
`0.30000000000000004` and `1e+06`. That is an assumption, which the smoke of
step 1 checks against the first real page. The engine pages are real: pieces
of the vLLM 0.34 CPU captures in bench/testdata.
"""

import http.server
import itertools
import json
import lzma
import re
import subprocess
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from harness import gatewayexport as gx
from harness.replay import send_chat
from harness.scrapeimport import whole_word

REPO = Path(__file__).resolve().parents[1]
CAPTURE = REPO / "bench" / "testdata" / "vllm-0.34-cpu-metrics-2"


def _bodies(phase: str, n: int = 2) -> list[str]:
    # Only the first records: a whole phase decompresses to about 60 MB.
    with lzma.open(CAPTURE / f"{phase}.jsonl.xz", "rt", encoding="utf-8", newline="\n") as f:
        return [json.loads(line)["body"] for line in itertools.islice(f, n)]


IDLE0, IDLE1 = _bodies("idle")
LOAD0, LOAD1 = _bodies("load")
PAYLOAD = (CAPTURE / "payload-load.txt").read_text()

A, B = "vllm-smollm2-569b975d48-aaaaa", "vllm-smollm2-569b975d48-bbbbb"
MOCK = "mock-llama2-7b-7c9d5f6b8-xxxxx"
GW = "aibrix-gateway-plugins-6d9f8c7b5-abcde"
BASE, HEAD = "b" * 40, "c" * 40
DIGEST = {BASE: "1" * 64, HEAD: "2" * 64}
MODEL = "smollm2-135m"
ENGINE_EXTRAS = {"engine": "0", "model_name": MODEL}


# --- A synthetic gateway page -------------------------------------------------------

def gw_line(name, pod, value, gateway_pod=GW, le=None, extra=None, model=MODEL):
    labels = {"engine_type": "vllm", "gateway_pod": gateway_pod, "lora_adapter": "", "model": model,
              "namespace": "default", "pod": pod, "role": "", "role_replica_index": "", "roleset": "",
              **(extra or {})}
    body = ",".join(f'{k}="{v}"' for k, v in sorted(labels.items()))
    if le is not None:
        body += f',le="{le}"'
    return f"{name}{{{body}}} {value}"


def histogram(name, pods, buckets, total, count, extra=None, model=MODEL, gateway_pod=GW):
    lines = [f"# HELP {name} help text", f"# TYPE {name} histogram"]
    for pod in pods:
        lines += [gw_line(f"{name}_bucket", pod, v, gateway_pod, le, extra, model) for le, v in buckets]
        lines.append(gw_line(f"{name}_sum", pod, total, gateway_pod, None, extra, model))
        lines.append(gw_line(f"{name}_count", pod, count, gateway_pod, None, extra, model))
    return lines


def gauges(name, pods, value, extra=None, gateway_pod=GW):
    return [f"# HELP {name} help text", f"# TYPE {name} gauge"] + [
        gw_line(name, pod, value, gateway_pod, None, extra) for pod in pods]


def gateway_page(pods=(A, B, MOCK), gateway_pod=GW, observed=True, ttft_count=47):
    """A gateway page in Go's text format: three engine histograms and, with
    observations, their percentile gauges, plus every kind of line the
    reduction must drop."""
    if observed:
        ttft = [("0.25", 14), ("1", 44), ("+Inf", ttft_count)], "17.295982599258423", ttft_count
        prompt = [("1000", 92), ("1e+06", 95), ("+Inf", 95)], "88378", 95
    else:
        ttft = [("0.25", 0), ("1", 0), ("+Inf", 0)], "0", 0
        prompt = [("1000", 0), ("1e+06", 0), ("+Inf", 0)], "0", 0
    lines = [
        # Not engine histograms: no `pod` label (pod_key is another label), or not a histogram.
        "# HELP aibrix_kvcache_zmq_event_processing_duration_seconds help text",
        "# TYPE aibrix_kvcache_zmq_event_processing_duration_seconds histogram",
        f'aibrix_kvcache_zmq_event_processing_duration_seconds_bucket{{gateway_pod="{gateway_pod}",'
        f'pod_key="default/{A}",le="+Inf"}} 3',
        f'aibrix_kvcache_zmq_event_processing_duration_seconds_sum{{gateway_pod="{gateway_pod}",'
        f'pod_key="default/{A}"}} 0.30000000000000004',
        f'aibrix_kvcache_zmq_event_processing_duration_seconds_count{{gateway_pod="{gateway_pod}",'
        f'pod_key="default/{A}"}} 3',
        "# HELP gateway_pod_requests_total help text",
        "# TYPE gateway_pod_requests_total counter",
        f'gateway_pod_requests_total{{gateway_pod="{gateway_pod}",pod="{A}"}} 12',
        "# HELP go_gc_duration_seconds help text",
        "# TYPE go_gc_duration_seconds summary",
        'go_gc_duration_seconds{quantile="0.5"} 3.1e-05',
        "go_gc_duration_seconds_sum 0.001",
        "go_gc_duration_seconds_count 20",
    ]
    lines += histogram("http_request_duration_highr_seconds", pods, [("0.01", 0), ("+Inf", 0)], "0", 0, model="")
    lines += gauges("num_requests_running", pods, 0, ENGINE_EXTRAS, gateway_pod)
    lines += ["# HELP prompt_tokens_total help text", "# TYPE prompt_tokens_total counter"]
    lines += [gw_line("prompt_tokens_total", pod, 88378, gateway_pod, None, ENGINE_EXTRAS) for pod in pods]
    lines += ["# HELP promhttp_metric_handler_requests_total help text",
              "# TYPE promhttp_metric_handler_requests_total counter",
              'promhttp_metric_handler_requests_total{code="200"} 7']
    lines += histogram("request_prompt_tokens", pods, *prompt, ENGINE_EXTRAS, gateway_pod=gateway_pod)
    if observed:
        for suffix, v in (("_p50", "0.30000000000000004"), ("_p90", "900"), ("_p99", "1e+06")):
            lines += gauges(f"request_prompt_tokens{suffix}", pods, v, ENGINE_EXTRAS, gateway_pod)
    lines += histogram("time_to_first_token_seconds", pods, *ttft, ENGINE_EXTRAS, gateway_pod=gateway_pod)
    if observed:
        for suffix, v in (("_p50", "0.33796296296296297"), ("_p90", "0.6625000000000005"),
                          ("_p99", "2.2650000000000006")):
            lines += gauges(f"time_to_first_token_seconds{suffix}", pods, v, ENGINE_EXTRAS, gateway_pod)
        # Not one of the three percentiles.
        lines += gauges("time_to_first_token_seconds_p75", pods, "0.5", ENGINE_EXTRAS, gateway_pod)
    return "\n".join(lines) + "\n"


# --- Parsing --------------------------------------------------------------------------

def test_a_sample_line_is_parsed_with_its_escapes_and_original_text():
    line = r'x{a="1,2}",b="q\"uote",c="back\\slash",d="new\nline",} 3 1700000000'
    s = gx.parse_sample(line)
    assert s.line == line
    assert s.name == "x"
    assert s.labels == (("a", "1,2}"), ("b", 'q"uote'), ("c", "back\\slash"), ("d", "new\nline"))
    assert s.value == "3"
    assert gx.parse_sample("up 1").labels == ()
    assert gx.parse_sample("up{} +Inf").value == "+Inf"
    assert gx.parse_sample('vllm:x{le="1.0"} 0.0').name == "vllm:x"


@pytest.mark.parametrize("line", ['x{a="1"', 'x{a=1} 2', "x", 'x{a="1"}', 'x{a="1" b="2"} 3', "x-y 1",
                                  'x{a="1"} hello', "x 1_0", 'x {a="1"}', "x 0x1g"])
def test_a_malformed_line_is_refused(line):
    with pytest.raises(ValueError, match="not a sample line"):
        gx.parse_sample(line)


def test_blanks_between_the_name_and_its_labels_keep_the_labels():
    # Go's expfmt reads this form as a labelled sample; read as label-less, it would drop out of the reduction.
    s = gx.parse_sample(f'x_count \t{{pod="{A}"}} 1')
    assert (s.name, s.labels, s.value) == ("x_count", (("pod", A),), "1")
    assert gx.reduce_gateway(f'# TYPE x histogram\nx_count {{pod="{A}"}} 1\n', [A]) == [f'x_count {{pod="{A}"}} 1']


@pytest.mark.parametrize("value", ["+Inf", "-Inf", "NaN", "1e+06", "0.30000000000000004", "-0", "17"])
def test_a_value_is_any_prometheus_float(value):
    assert gx.parse_sample(f"x {value}").value == value


@pytest.mark.parametrize("char", ["\x85", "\u2028", "\x1c", "\x0b", "\x0c", "\r"])
def test_a_label_value_may_hold_a_character_that_splitlines_breaks_at(char):
    # The page is split at "\n" only: splitlines() would cut this line in two and refuse both halves.
    page = gx.parse_page(f'# TYPE h histogram\nh_count{{pod="u{char}v"}} 1\n')
    assert [(s.name, s.labels) for s in page.samples] == [("h_count", (("pod", f"u{char}v"),))]


def test_labels_are_matched_by_exact_name():
    s = gx.parse_sample(f'm{{gateway_pod="{A}",pod="{MOCK}",pod_key="default/{B}"}} 1')
    assert s.label("pod") == MOCK
    assert s.label("gateway_pod") == A
    assert gx.parse_sample(f'm{{gateway_pod="{A}",pod_key="default/{A}"}} 1').label("pod") is None


def test_the_page_keeps_its_type_lines():
    page = gx.parse_page("# HELP h help\n# TYPE h histogram\n# a comment\n\nh_count 1\n# TYPE g gauge\ng 2\n")
    assert page.types == {"h": "histogram", "g": "gauge"}
    assert [s.name for s in page.samples] == ["h_count", "g"]


# --- Histogram families by TYPE ---------------------------------------------------------

def test_engine_histogram_lines_of_a_real_page_follow_the_type_lines():
    lines = gx.engine_histogram_lines(PAYLOAD)
    # bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt: 19 histogram families, 342 sample lines.
    assert len(lines) == 342
    assert sum(1 for line in lines if line.startswith("vllm:")) == 312
    assert not [line for line in lines if "_created" in line.split("{")[0].split(" ")[0]]
    assert len(gx.histogram_families(PAYLOAD)) == 19
    # Verbatim and in page order.
    assert lines == [line for line in PAYLOAD.split("\n") if line in set(lines)]
    assert 'vllm:request_prompt_tokens_bucket{engine="0",le="1.0",model_name="smollm2-135m"} 0.0' in lines


def test_an_idle_engine_page_has_histograms_without_observations():
    lines = gx.engine_histogram_lines(IDLE0)
    assert len(lines) == 317
    assert all(line.endswith(" 0.0") for line in lines if line.split("{")[0].split(" ")[0].endswith("_count"))
    assert not gx._observed(IDLE0)
    assert gx._observed(LOAD0)


def test_a_suffix_alone_does_not_make_a_histogram_line():
    text = ("# TYPE x_bucket gauge\nx_bucket 1\n# TYPE y_created gauge\ny_created 2\n"
            "# TYPE y histogram\ny_bucket{le=\"+Inf\"} 1\ny_count 1\ny_sum 1\ny 5\n")
    assert gx.engine_histogram_lines(text) == ['y_bucket{le="+Inf"} 1', "y_count 1", "y_sum 1"]


# --- The reduction ------------------------------------------------------------------------

def test_the_reduction_keeps_engine_histograms_and_their_percentiles_masked_and_sorted():
    text = "\n".join(histogram("time_to_first_token_seconds", [A, MOCK], [("1", 1), ("+Inf", 1)], "0.5", 1)
                     + gauges("time_to_first_token_seconds_p50", [A, MOCK], "0.30000000000000004")) + "\n"
    masked = lambda line: line.replace(f'gateway_pod="{GW}"', f'gateway_pod="{gx.MASK}"')  # noqa: E731
    expected = sorted(masked(gw_line(n, A, v, le=le)) for n, v, le in (
        ("time_to_first_token_seconds_bucket", 1, "1"), ("time_to_first_token_seconds_bucket", 1, "+Inf"),
        ("time_to_first_token_seconds_sum", "0.5", None), ("time_to_first_token_seconds_count", 1, None),
        ("time_to_first_token_seconds_p50", "0.30000000000000004", None)))
    assert gx.reduce_gateway(text, [A, B]) == expected
    assert all(f'gateway_pod="{gx.MASK}"' in line and GW not in line for line in expected)


def test_the_reduction_drops_every_line_the_change_cannot_affect():
    reduction = gx.reduce_gateway(gateway_page(), [A, B])
    names = {gx.parse_sample(line).name for line in reduction}
    assert names == {f"{f}{s}" for f in ("http_request_duration_highr_seconds", "request_prompt_tokens",
                                         "time_to_first_token_seconds") for s in ("_bucket", "_sum", "_count")} \
        | {f"{f}{s}" for f in ("request_prompt_tokens", "time_to_first_token_seconds")
           for s in ("_p50", "_p90", "_p99")}
    assert {gx.parse_sample(line).label("pod") for line in reduction} == {A, B}
    assert reduction == sorted(reduction)


def test_masking_changes_only_the_gateway_pod_value():
    page = gateway_page()
    originals = set(page.split("\n"))
    for line in gx.reduce_gateway(page, [A, B]):
        assert line.replace(f'gateway_pod="{gx.MASK}"', f'gateway_pod="{GW}"') in originals
    # A value with escapes is replaced whole; the label named pod is left alone.
    s = gx.parse_sample(r'm{gateway_pod="a\"b,c",pod="gateway_pod"} 1')
    assert gx.mask_gateway_pod(s) == f'm{{gateway_pod="{gx.MASK}",pod="gateway_pod"}} 1'


def test_a_gateway_pod_label_naming_an_engine_pod_does_not_keep_a_line():
    text = "# TYPE h histogram\n" + gw_line("h_count", MOCK, 1, gateway_pod=A) + "\n"
    assert gx.reduce_gateway(text, [A, B]) == []


def test_two_gateway_pods_on_the_same_engines_give_the_same_reduction():
    a = gx.reduce_gateway(gateway_page(gateway_pod="gw-base-1"), [A, B])
    b = gx.reduce_gateway(gateway_page(gateway_pod="gw-head-2"), [A, B])
    assert a == b
    assert gx.differences(a, b) == ([], [])


def test_a_percentile_gauge_needs_its_histogram_on_the_page():
    text = "# TYPE x_p50 gauge\n" + gw_line("x_p50", A, 1) + "\n"
    assert gx.reduce_gateway(text, [A]) == []


@pytest.mark.parametrize("declared", ["# TYPE x_p50 untyped\n", "# TYPE x_p50 counter\n", ""])
def test_a_percentile_line_counts_only_when_declared_a_gauge(declared):
    histogram_lines = "\n".join(histogram("x", [A], [("+Inf", 1)], "1", 1)) + "\n"
    p50 = gw_line("x_p50", A, "0.5") + "\n"
    assert len(gx.reduce_gateway(histogram_lines + "# TYPE x_p50 gauge\n" + p50, [A])) == 4
    assert gx.reduce_gateway(histogram_lines + declared + p50, [A]) == gx.reduce_gateway(histogram_lines, [A])


def test_differences_count_repeated_lines():
    assert gx.differences(["a", "a", "b"], ["a", "c"]) == (["a", "b"], ["c"])
    assert gx.differences(["b", "a"], ["a", "b"]) == ([], [])


def test_counts_per_engine_pod():
    observed = gx.counts(gx.reduce_gateway(gateway_page(), [A, B]), [A, B])
    # 3 + 2 lines of the highr histogram's two buckets, sum and count are 4; the others 5 each.
    assert observed == {A: {"histogram": 14, "percentile": 6}, B: {"histogram": 14, "percentile": 6}}
    idle = gx.counts(gx.reduce_gateway(gateway_page(observed=False), [A, B]), [A, B])
    assert idle == {A: {"histogram": 14, "percentile": 0}, B: {"histogram": 14, "percentile": 0}}
    assert gx.counts([], [A]) == {A: {"histogram": 0, "percentile": 0}}


def test_stable_needs_two_equal_reductions_with_lines_for_every_engine_pod():
    full = gx.reduce_gateway(gateway_page(), [A, B])
    only_a = gx.reduce_gateway(gateway_page(pods=(A,)), [A, B])
    assert gx.stable(full, list(full), [A, B])
    assert not gx.stable(None, full, [A, B])
    assert not gx.stable(only_a, list(only_a), [A, B])
    assert not gx.stable(gx.reduce_gateway(gateway_page(ttft_count=48), [A, B]), full, [A, B])


# --- The validity rules ---------------------------------------------------------------------

CONTAINER = {"name": "gateway-plugin", "args": ["-vmodule=router=4"], "imagePullPolicy": "IfNotPresent",
             "env": [{"name": "POD_NAME", "valueFrom": {"fieldRef": {"fieldPath": "metadata.name"}}},
                     {"name": "AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS", "value": "50"}]}


def utc(minute, second=0.0):
    """A time as _now writes it, on 2026-12-10 from 10:00 UTC."""
    t = datetime(2026, 12, 10, 10, tzinfo=timezone.utc) + timedelta(minutes=minute, seconds=second)
    return t.isoformat(timespec="milliseconds")


def reading_times(state, arm):
    """The protocol's order: one reading every 10 min from 10:00, each taking 2 min,
    with the requests between 10:13 and 10:15 (record)."""
    k = gx.READING_ORDER.index((state, arm))
    return utc(10 * k), utc(10 * k + 2)


def pod_entry(name, uid=None, ready=True, restarts=0):
    return {"name": name, "uid": uid or f"uid-{name[-5:]}", "ready": ready, "restart_count": restarts}


def reading(state="S0", arm="base", tag=None, observed=None, gateway_pod=None, engine_pages=None,
            engines=None, after=None, stable=True, image_id=None, local_id="default", container=None,
            engine_pages_end=None, started=None, finished=None):
    tag = tag or (BASE if arm == "base" else HEAD)
    default_start, default_end = reading_times(state, arm)
    observed = state == "S1" if observed is None else observed
    page = gateway_page(gateway_pod=gateway_pod or f"gw-{arm}-{state}", observed=observed)
    engines = engines or [pod_entry(A), pod_entry(B)]
    return {
        "state": state, "arm": arm, "tag": tag,
        "started_utc": started or default_start, "finished_utc": finished or default_end,
        "pods_before": engines, "pods_after": after or engines,
        "engine_pages": engine_pages or ({A: IDLE0, B: IDLE0} if state == "S0" else {A: LOAD0, B: IDLE0}),
        # The second read of each engine, after the gateway (V1-E): the same page unless a test says otherwise.
        "engine_pages_end": engine_pages_end if engine_pages_end is not None else
        dict(engine_pages or ({A: IDLE0, B: IDLE0} if state == "S0" else {A: LOAD0, B: IDLE0})),
        "gateway": {"pod": gateway_pod or f"gw-{arm}-{state}", "uid": "g", "ready": True, "restart_count": 0,
                    "image": f"aibrix/gateway-plugins:{tag}",
                    "image_id": image_id or f"docker.io/library/import-2026-12-10@sha256:{DIGEST.get(tag, '9' * 64)}"},
        "local_image_id": f"sha256:{DIGEST.get(tag, '9' * 64)}" if local_id == "default" else local_id,
        "deployment_container": container or CONTAINER,
        "gateway_reads": [{"n": 1}, {"n": 2}], "stable": stable,
        "gateway_page": page if stable else None,
        "reduction": gx.reduce_gateway(page, [A, B]) if stable else None,
    }


def s0():
    return [reading("S0", "base"), reading("S0", "head", engine_pages={A: IDLE1, B: IDLE1})]


def s1():
    return [reading("S1", "head"), reading("S1", "base")]


def row(i, **change):
    """One row of requests.jsonl as send_requests writes it, for request i of the protocol."""
    return {"index": i, "utc": utc(13, i), "prompt_sha256": gx.prompt_digest(gx.prompt(i)), "status": 200,
            "latency_s": 0.1, "target_pod": A, "error": None, **change}


def record(rows=None, **settle):
    """The session's record of the requests as load_requests returns it: the protocol's by default."""
    rows = [row(i) for i in range(20)] if rows is None else rows
    meta = {"started_utc": utc(13), "count": len(rows), "max_tokens": 16, "model": MODEL,
            "routing_strategy": "random", "failed": [], "settled": True, "waited_s": 10.0, "reads": 6,
            "finished_utc": utc(15), **settle}
    return {"requests": rows, "settle": meta, "errors": [], "unreadable": []}


def test_both_states_of_a_good_session_are_valid():
    everything = s0() + s1()
    assert gx.state_valid(s0(), everything) == (True, [])
    assert gx.state_valid(s1(), everything, record()) == (True, [])


def test_rule_engine_pods():
    assert gx.rule_engine_pods(s0()) == []
    a, b = s0()
    b["pods_after"] = [pod_entry(A, restarts=1), pod_entry(B)]
    assert gx.rule_engine_pods([a, b]) == [
        "engine pods: S0-head after differ from S0-base before (name, UID or restart counts)"]
    b["pods_after"] = [pod_entry(A, ready=False), pod_entry(B)]
    assert gx.rule_engine_pods([a, b]) == [f"engine pods: S0-head after: {A} not Ready"]
    b["pods_after"] = [pod_entry(A)]
    assert gx.rule_engine_pods([a, b]) == [
        "engine pods: S0-head after: 1 pods, expected 2",
        "engine pods: S0-head after differ from S0-base before (name, UID or restart counts)"]
    b["pods_after"] = [pod_entry(A, uid="new"), pod_entry(B)]
    assert gx.rule_engine_pods([a, b])[0].startswith("engine pods: S0-head after differ")


def test_rule_engines_unchanged_on_real_pages():
    # Idle slots 0 and 1: the bodies differ (process_cpu_seconds_total), the histogram lines do not.
    assert IDLE0 != IDLE1
    assert gx.rule_engines_unchanged(s0()) == []
    a, b = s0()
    b["engine_pages"] = {A: LOAD0, B: IDLE1}
    problems = gx.rule_engines_unchanged([a, b])
    assert len(problems) == 1 and problems[0].startswith(f"engines unchanged: {A}: ")
    # Load slots 0 and 1: the histogram lines changed between two scrapes.
    only_0, only_1 = gx.differences(gx.engine_histogram_lines(LOAD0), gx.engine_histogram_lines(LOAD1))
    assert only_0 and len(only_0) == len(only_1)
    b["engine_pages"] = {A: IDLE1}
    assert gx.rule_engines_unchanged([a, b]) == [f"engines unchanged: no page of {B} in S0-head"]
    a["engine_pages"], b["engine_pages"] = {A: IDLE0}, {A: IDLE1}
    assert gx.rule_engines_unchanged([a, b]) == [f"engines unchanged: no page of {B} in S0-base",
                                                 f"engines unchanged: no page of {B} in S0-head"]


def test_rule_engines_during_reading_holds_when_the_histograms_did_not_move():
    assert gx.rule_engines_during_reading(reading()) == []
    assert gx.rule_engines_during_reading(reading("S1", "head")) == []


def test_rule_engines_during_reading_ignores_gauges_and_counters():
    # Idle slots 0 and 1 differ in a counter, process_cpu_seconds_total, and not in a histogram line.
    assert [l for l in IDLE0.split("\n") if l not in IDLE1.split("\n")] == ["process_cpu_seconds_total 55.77"]
    gauge = 'vllm:num_requests_running{engine="0",model_name="smollm2-135m"} 0.0'
    assert gauge in IDLE1
    moved = IDLE1.replace(gauge, gauge[:-3] + "1.0")
    assert moved != IDLE1
    r = reading(engine_pages={A: IDLE0, B: IDLE0}, engine_pages_end={A: IDLE1, B: moved})
    assert gx.rule_engines_during_reading(r) == []


def test_rule_engines_during_reading_fails_when_an_engine_histogram_moved():
    r = reading("S1", "head", engine_pages={A: LOAD0, B: IDLE0}, engine_pages_end={A: LOAD1, B: IDLE0})
    only_0, only_1 = gx.differences(gx.engine_histogram_lines(LOAD0), gx.engine_histogram_lines(LOAD1))
    assert gx.rule_engines_during_reading(r) == [
        f"engines during reading: S1-head: {A}: {len(only_0)} histogram lines only at the start, "
        f"{len(only_1)} only at the end"]
    # The same lines in another order: compared as rule_engines_unchanged compares, in order.
    lines = IDLE0.split("\n")
    i = next(k for k, l in enumerate(lines) if l.startswith("vllm:") and "_bucket{" in l)
    j = i + 1
    swapped = "\n".join(lines[:i] + [lines[j], lines[i]] + lines[j + 1:])
    assert gx.engine_histogram_lines(swapped) != gx.engine_histogram_lines(IDLE0)
    r = reading(engine_pages={A: IDLE0, B: IDLE0}, engine_pages_end={A: IDLE0, B: swapped})
    assert gx.rule_engines_during_reading(r) == [
        f"engines during reading: S0-base: {B}: the same histogram lines in another order"]


def test_rule_engines_during_reading_fails_when_a_page_is_missing_at_either_end():
    r = reading(engine_pages={A: IDLE0, B: IDLE0}, engine_pages_end={A: IDLE0})
    assert gx.rule_engines_during_reading(r) == [f"engines during reading: S0-base: no page of {B} at the end"]
    r = reading(engine_pages={A: IDLE0}, engine_pages_end={A: IDLE0, B: IDLE0})
    assert gx.rule_engines_during_reading(r) == [f"engines during reading: S0-base: no page of {B} at the start"]
    # A pod of the reading with no page at all is missed at both ends.
    r = reading(engine_pages={A: IDLE0}, engine_pages_end={A: IDLE0})
    assert gx.rule_engines_during_reading(r) == [f"engines during reading: S0-base: no page of {B} at the start",
                                                 f"engines during reading: S0-base: no page of {B} at the end"]
    r = reading(engine_pages={A: IDLE0}, engine_pages_end={})
    r["engine_pages"], r["pods_before"] = {}, []
    assert gx.rule_engines_during_reading(r) == [
        "engines during reading: S0-base: no engine pod and no engine page"]


def test_state_valid_runs_the_engine_rule_for_both_readings_of_the_state():
    everything = s0() + s1()
    pair = [reading("S1", "head", engine_pages_end={A: LOAD1, B: IDLE0}),
            reading("S1", "base", engine_pages_end={A: LOAD0})]
    valid, problems = gx.state_valid(pair, everything, record())
    assert not valid
    n = len(gx.differences(gx.engine_histogram_lines(LOAD0), gx.engine_histogram_lines(LOAD1))[0])
    assert [p for p in problems if p.startswith("engines during reading")] == [
        f"engines during reading: S1-head: {A}: {n} histogram lines only at the start, {n} only at the end",
        f"engines during reading: S1-base: no page of {B} at the end"]
    # rule_engines_unchanged, between the two readings, is unchanged: the first pages are equal.
    assert gx.rule_engines_unchanged(pair) == []


def test_rule_requests_holds_for_the_protocols_requests():
    assert gx.rule_requests(record()) == []


@pytest.mark.parametrize("change, problem", [
    (dict(rows=[]), "requests: 0 requests in requests.jsonl, expected 20"),
    (dict(rows=[row(i) for i in range(19)]), "requests: 19 requests in requests.jsonl, expected 20"),
    (dict(rows=[row(i) for i in range(21)]), "requests: 21 requests in requests.jsonl, expected 20"),
    (dict(rows=[row(i, status=503 if i in (3, 7) else 200) for i in range(20)]),
     "requests: requests 3, 7 not answered with status 200"),
    # No status at all is not 200 either.
    (dict(rows=[row(i) for i in range(4)] + [{k: v for k, v in row(4).items() if k != "status"}]
          + [row(i) for i in range(5, 20)]), "requests: requests 4 not answered with status 200"),
    (dict(rows=[row(i, prompt_sha256=row(0)["prompt_sha256"] if i == 9 else row(i)["prompt_sha256"])
                for i in range(20)]),
     "requests: requests 0, 9 repeat a prompt; the prompts must be distinct"),
    (dict(rows=[row(i, prompt_sha256=None if i == 2 else row(i)["prompt_sha256"]) for i in range(20)]),
     "requests: requests 2 have no prompt digest"),
    (dict(count=21), "requests: settle.json counts 21 requests, requests.jsonl has 20"),
    (dict(routing_strategy="prefix-cache"), "requests: routing strategy 'prefix-cache', expected 'random'"),
    (dict(routing_strategy=None), "requests: routing strategy None, expected 'random'"),
    (dict(max_tokens=32), "requests: max_tokens 32, expected 16"),
    (dict(settled=False), "requests: the engines did not settle"),
    # Only True counts as settled.
    (dict(settled=1), "requests: the engines did not settle"),
])
def test_rule_requests_fails_for_each_way_the_record_differs(change, problem):
    assert gx.rule_requests(record(**change)) == [problem]


def test_rule_requests_fails_without_the_record_or_one_of_its_files():
    assert gx.rule_requests(None) == ["requests: no requests.jsonl in the session",
                                      "requests: no settle.json in the session"]
    assert gx.rule_requests({**record(), "requests": None}) == ["requests: no requests.jsonl in the session"]
    assert gx.rule_requests({**record(), "settle": None}) == ["requests: no settle.json in the session"]
    meta = record()["settle"]
    del meta["max_tokens"]
    assert gx.rule_requests({**record(), "settle": meta}) == ["requests: max_tokens None, expected 16"]


def test_load_requests_reads_the_two_files_of_the_session(tmp_path):
    assert gx.load_requests(tmp_path) == {"requests": None, "settle": None, "errors": [], "unreadable": []}
    (tmp_path / "requests.jsonl").write_text('{"index": 0, "status": 200}\n\n')
    (tmp_path / "settle.json").write_text('{"settled": true}')
    assert gx.load_requests(tmp_path) == {"requests": [{"index": 0, "status": 200}], "settle": {"settled": True},
                                          "errors": [], "unreadable": []}
    (tmp_path / "settle.json").write_text("{")
    r = gx.load_requests(tmp_path)
    assert r["settle"] is None and r["errors"][0].startswith("settle.json is not JSON")
    assert gx.rule_requests(r)[0].startswith("requests: settle.json is not JSON")
    # A file that exists but cannot be read is never reported as missing.
    assert "requests: no settle.json in the session" not in gx.rule_requests(r)


@pytest.mark.parametrize("requests_text, settle_text, problem", [
    ("{\n", '{"settled": true}', "requests: requests.jsonl is not JSON lines: "),
    ('{"index": 0, "status": 200}\nnull\n[]\n', '{"settled": true}',
     "requests: requests.jsonl lines 2, 3 are not JSON objects"),
    ('{"index": 0, "status": 200}\n', "[]", "requests: settle.json is not a JSON object"),
    ('{"index": 0, "status": 200}\n', "null", "requests: settle.json is not a JSON object"),
])
def test_a_record_file_that_is_not_what_send_requests_writes_is_an_error(tmp_path, requests_text, settle_text,
                                                                         problem):
    (tmp_path / "requests.jsonl").write_text(requests_text)
    (tmp_path / "settle.json").write_text(settle_text)
    r = gx.load_requests(tmp_path)
    problems = gx.rule_requests(r)
    assert problems[0].startswith(problem)
    unread = "requests.jsonl" if problem.startswith("requests: requests.jsonl") else "settle.json"
    assert r["requests" if unread == "requests.jsonl" else "settle"] is None and r["unreadable"] == [unread]
    assert f"requests: no {unread} in the session" not in problems
    # The table reports it instead of stopping at a traceback.
    assert gx._requests_line(r) is None or "requests between S0 and S1" in gx._requests_line(r)


def test_s1_needs_the_record_and_s0_does_not():
    everything = s0() + s1()
    valid, problems = gx.state_valid(s1(), everything)
    assert not valid and problems == ["requests: no requests.jsonl in the session",
                                      "requests: no settle.json in the session"]
    valid, problems = gx.state_valid(s1(), everything, record(routing_strategy="prefix-cache"))
    assert not valid and problems == ["requests: routing strategy 'prefix-cache', expected 'random'"]
    assert gx.state_valid(s0(), everything) == (True, [])
    assert gx.state_valid(s0(), everything, record(settled=False, rows=[])) == (True, [])


def test_rule_image():
    assert gx.rule_image(reading()) == []
    assert gx.rule_image(reading(local_id=None)) == [
        f"image: S0-base: aibrix/gateway-plugins:{BASE} is not in local Docker"]
    problems = gx.rule_image(reading(image_id=f"sha256:{DIGEST[HEAD]}"))
    assert problems == [f"image: S0-base: gateway image ID {DIGEST[HEAD][:12]} is not that of "
                        f"aibrix/gateway-plugins:{BASE} ({DIGEST[BASE][:12]})"]
    r = reading()
    r["gateway"]["image"] = "aibrix/gateway-plugins:nightly"
    assert gx.rule_image(r) == [f"image: S0-base: gateway runs aibrix/gateway-plugins:nightly, "
                                f"not aibrix/gateway-plugins:{BASE}"]
    r["gateway"] = {"error": "found 2 gateway pods"}
    assert gx.rule_image(r) == ["image: S0-base: found 2 gateway pods"]


def test_rule_deployment():
    everything = s0() + s1()
    assert gx.rule_deployment(everything) == []
    everything[3]["deployment_container"] = {**CONTAINER, "args": ["-vmodule=router=4,zmq_client=5"]}
    assert gx.rule_deployment(everything) == [
        "deployment: the gateway-plugin container at S1-base differs from S0-base in args"]
    valid, problems = gx.state_valid(s0(), everything)
    assert not valid and problems == [
        "deployment: the gateway-plugin container at S1-base differs from S0-base in args"]
    valid, problems = gx.state_valid(s1(), everything, record())
    assert not valid and problems == [
        "deployment: the gateway-plugin container at S1-base differs from S0-base in args"]
    everything[3]["deployment_container"] = None
    assert gx.rule_deployment(everything) == ["deployment: S1-base: no container gateway-plugin recorded"]
    # The image is the one field the arms change, even in a container that still carries it.
    with_image = [reading("S0", arm, container={**CONTAINER, "image": f"aibrix/gateway-plugins:{arm}"})
                  for arm in ("base", "head")]
    assert gx.rule_deployment(with_image) == []


def test_rule_stable():
    assert gx.rule_stable(reading()) == []
    assert gx.rule_stable(reading(stable=False)) == [
        "stable: S0-base: the gateway page did not become stable within 120 s (2 reads)"]


def test_rule_s0():
    assert gx.rule_s0(s0()) == []
    a, b = s0()
    b = reading("S0", "head", observed=True, engine_pages={A: IDLE1, B: IDLE1})
    assert gx.rule_s0([a, b]) == ["S0: S0-head: 12 percentile lines, expected none"]
    assert gx.rule_s0([a, reading("S0", "head", stable=False)]) == ["S0: S0-head: no accepted gateway page to check"]


def test_rule_s1():
    assert gx.rule_s1(s1()) == []
    idle = [reading("S1", arm, observed=False, engine_pages={A: IDLE0, B: IDLE0}) for arm in ("head", "base")]
    assert gx.rule_s1(idle) == ["S1: no engine page has a histogram _count above 0",
                                "S1: S1-head: no percentile line", "S1: S1-base: no percentile line"]


def test_rule_arms():
    assert "Not in section 5.20" not in gx.rule_arms.__doc__ and "V1-F" in gx.rule_arms.__doc__
    assert gx.rule_arms(s0() + s1()) == []
    everything = s0() + [reading("S1", "head"), reading("S1", "base", tag=HEAD)]
    assert gx.rule_arms(everything) == [f"arms: base is read with tags {BASE}, {HEAD}",
                                        f"arms: base and head are both read with tag {HEAD}",
                                        "arms: base and head have the same local image ID"]


def test_rule_engines_unchanged_fails_when_the_histogram_lines_come_in_another_order():
    lines = IDLE0.split("\n")
    i = next(k for k, l in enumerate(lines) if l.startswith("vllm:") and "_bucket{" in l)
    swapped = "\n".join(lines[:i] + [lines[i + 1], lines[i]] + lines[i + 2:])
    a, b = s0()
    b["engine_pages"] = {A: IDLE1, B: swapped}
    assert gx.rule_engines_unchanged([a, b]) == [
        f"engines unchanged: {B}: the same histogram lines in another order"]


def test_an_engine_page_that_does_not_parse_is_a_problem_not_a_traceback():
    a, b = s0()
    b["engine_pages"] = {A: IDLE1, B: "<html>oops</html>\n"}
    assert gx.rule_engines_unchanged([a, b]) == [
        f"engines unchanged: {B}: the page in S0-head does not parse: not a sample line: '<html>oops</html>'"]
    r = reading(engine_pages_end={A: IDLE0, B: "<html>oops</html>\n"})
    assert gx.rule_engines_during_reading(r) == [
        f"engines during reading: S0-base: {B}: the page at the end does not parse: "
        "not a sample line: '<html>oops</html>'"]
    assert not gx._observed("<html>oops</html>\n")
    # In a state: the page read at the start of S0-head breaks both engine rules, each with its message.
    valid, problems = gx.state_valid([reading("S0", "base"), b], s0() + s1())
    assert not valid and problems == [
        f"engines unchanged: {B}: the page in S0-head does not parse: not a sample line: '<html>oops</html>'",
        f"engines during reading: S0-head: {B}: the page at the start does not parse: "
        "not a sample line: '<html>oops</html>'"]


NO_HISTOGRAM = "# HELP up a gauge\n# TYPE up gauge\nup 1\n"


def test_an_engine_page_without_a_histogram_line_is_a_problem():
    # Two pages without any histogram line would compare equal and show nothing.
    assert gx.engine_histogram_lines(NO_HISTOGRAM) == []
    a, b = s0()
    a["engine_pages"], b["engine_pages"] = {A: IDLE0, B: NO_HISTOGRAM}, {A: IDLE1, B: NO_HISTOGRAM}
    assert gx.rule_engines_unchanged([a, b]) == [
        f"engines unchanged: {B}: the page in S0-base has no histogram line",
        f"engines unchanged: {B}: the page in S0-head has no histogram line"]
    # One page without: the problem of that page, and the difference.
    a["engine_pages"] = {A: IDLE0, B: IDLE0}
    assert gx.rule_engines_unchanged([a, b]) == [
        f"engines unchanged: {B}: the page in S0-head has no histogram line",
        f"engines unchanged: {B}: 317 histogram lines only in S0-base, 0 only in S0-head"]


def test_a_state_whose_engine_pages_have_no_histogram_line_is_invalid():
    # Every engine page of S0, at the start and at the end of both readings, without a histogram line.
    empty = {A: NO_HISTOGRAM, B: NO_HISTOGRAM}
    pair = [reading("S0", "base", engine_pages=empty), reading("S0", "head", engine_pages=empty)]
    assert all(gx.rule_engines_during_reading(r) == [] for r in pair)
    valid, problems = gx.state_valid(pair, pair + s1())
    assert not valid and problems == [f"engines unchanged: {pod}: the page in {name} has no histogram line"
                                      for pod in (A, B) for name in ("S0-base", "S0-head")]
    # Only a page read at the end without one: the end differs from the start, and the state is invalid.
    a, b = s0()
    b["engine_pages_end"] = {A: IDLE1, B: NO_HISTOGRAM}
    valid, problems = gx.state_valid([a, b], s0() + s1())
    assert not valid and problems == [
        f"engines during reading: S0-head: {B}: 317 histogram lines only at the start, 0 only at the end"]


def test_a_session_whose_arm_changes_its_tag_between_the_states_is_invalid_in_both():
    # S0 alone is good; S1-base runs another tag, with its own local image ID, so rule_image passes it.
    other = "d" * 40
    s1_other = [reading("S1", "head"), reading("S1", "base", tag=other)]
    assert gx.rule_image(s1_other[1]) == []
    assert gx.state_valid(s0(), s0() + s1()) == (True, [])
    readings = {(r["state"], r["arm"]): r for r in s0() + s1_other}
    result = gx.evaluate(readings, record())
    problem = f"arms: base is read with tags {BASE}, {other}"
    assert result["S0"]["valid"] is False and result["S0"]["problems"] == [problem]
    assert result["S1"]["valid"] is False and result["S1"]["problems"] == [problem]


def test_rule_order_holds_for_the_protocols_order():
    assert gx.rule_order(s0() + s1(), record()) == []
    assert gx.rule_order(s0() + s1()) == []


@pytest.mark.parametrize("change, problem", [
    # The two S0 readings in the other order.
    ({("S0", "head"): dict(started=utc(-5))},
     f"order: S0-head started at {utc(-5)}, not after S0-base ({utc(0)})"),
    # The two S1 readings in the other order: S1 base first.
    ({("S1", "base"): dict(started=utc(19))},
     f"order: S1-base started at {utc(19)}, not after S1-head ({utc(20)})"),
    # An S0 reading after an S1 reading.
    ({("S0", "head"): dict(started=utc(25), finished=utc(27))},
     f"order: S1-head started at {utc(20)}, not after S0-head ({utc(25)})"),
    ({("S0", "base"): dict(started="not a time")}, "order: S0-base: no start time"),
])
def test_rule_order_fails_for_readings_out_of_the_protocols_order(change, problem):
    readings = [reading(st, arm, **change.get((st, arm), {}),
                        engine_pages={A: IDLE1, B: IDLE1} if (st, arm) == ("S0", "head") else None)
                for st, arm in gx.READING_ORDER]
    problems = gx.rule_order(readings, record())
    assert problem in problems and all(p.startswith("order: ") for p in problems)
    result = gx.evaluate({(r["state"], r["arm"]): r for r in readings}, record())
    assert problem in result["S0"]["problems"] and problem in result["S1"]["problems"]
    assert not result["S0"]["valid"] and not result["S1"]["valid"]


@pytest.mark.parametrize("rows, settle, problem", [
    # The requests began while S0-head was still being read (it ended at 10:12).
    (None, dict(started_utc=utc(11)), f"order: the start of the requests not after S0-head ended ({utc(12)})"),
    ([row(i, utc=utc(1, i)) if i < 2 else row(i) for i in range(20)], {},
     f"order: request 0, request 1 not after S0-head ended ({utc(12)})"),
    # The engines settled only after S1-head had started (10:20): S1-head did not wait for them.
    (None, dict(finished_utc=utc(21)),
     f"order: the end of the wait for the engines not before S1-head started ({utc(20)})"),
    ([row(i, utc=utc(30)) if i == 19 else row(i) for i in range(20)], {},
     f"order: request 19 not before S1-head started ({utc(20)})"),
    ([row(i, utc=None) if i == 4 else row(i) for i in range(20)], {}, "order: no time for request 4"),
    (None, dict(finished_utc=None), "order: no time for the end of the wait for the engines"),
])
def test_rule_order_fails_for_requests_outside_the_gap_between_s0_and_s1(rows, settle, problem):
    rec = record(rows, **settle)
    assert gx.rule_order(s0() + s1(), rec) == [problem]
    everything = s0() + s1()
    for pair in (s0(), s1()):
        valid, problems = gx.state_valid(pair, everything, rec)
        assert not valid and problem in problems


# The boundaries of rule_order, at equal times. S0-head ends at 10:12 and S1-head starts at
# 10:20 (reading_times); a time in the record must be strictly between them.

@pytest.mark.parametrize("rows, settle, problem", [
    # A time equal to the end of the last S0 reading is not after it.
    (None, dict(started_utc=utc(12)), f"order: the start of the requests not after S0-head ended ({utc(12)})"),
    ([row(i, utc=utc(12)) if i == 0 else row(i) for i in range(20)], {},
     f"order: request 0 not after S0-head ended ({utc(12)})"),
    # The same instant written without a zone (read as UTC) is still equal.
    (None, dict(started_utc="2026-12-10T10:12:00"),
     f"order: the start of the requests not after S0-head ended ({utc(12)})"),
    # A time equal to the start of the first S1 reading is not before it.
    (None, dict(finished_utc=utc(20)),
     f"order: the end of the wait for the engines not before S1-head started ({utc(20)})"),
    ([row(i, utc=utc(20)) if i == 19 else row(i) for i in range(20)], {},
     f"order: request 19 not before S1-head started ({utc(20)})"),
])
def test_rule_order_fails_for_a_record_time_equal_to_the_s0_end_or_the_s1_start(rows, settle, problem):
    rec = record(rows, **settle)
    everything = s0() + s1()
    assert gx.rule_order(everything, rec) == [problem]
    for pair in (s0(), s1()):
        valid, problems = gx.state_valid(pair, everything, rec)
        assert not valid and problem in problems


def test_rule_order_holds_for_record_times_one_millisecond_inside_the_gap():
    # The other side of the boundary: _now writes milliseconds, so this is the closest a time can be.
    rows = [row(i, utc=utc(12, 0.001)) if i == 0 else row(i, utc=utc(19, 59.999)) if i == 19 else row(i)
            for i in range(20)]
    rec = record(rows, started_utc=utc(12, 0.001), finished_utc=utc(19, 59.999))
    assert gx.rule_order(s0() + s1(), rec) == []


@pytest.mark.parametrize("change, problem", [
    # Two readings with the same start time: the second is not after the first.
    ({("S0", "head"): dict(started=utc(0))}, f"order: S0-head started at {utc(0)}, not after S0-base ({utc(0)})"),
    ({("S1", "base"): dict(started=utc(20))}, f"order: S1-base started at {utc(20)}, not after S1-head ({utc(20)})"),
])
def test_rule_order_fails_for_two_readings_with_equal_start_times(change, problem):
    readings = [reading(st, arm, **change.get((st, arm), {}),
                        engine_pages={A: IDLE1, B: IDLE1} if (st, arm) == ("S0", "head") else None)
                for st, arm in gx.READING_ORDER]
    assert gx.rule_order(readings, record()) == [problem]
    assert gx.rule_order(readings) == [problem]
    result = gx.evaluate({(r["state"], r["arm"]): r for r in readings}, record())
    for state in gx.STATES:
        assert result[state]["valid"] is False and problem in result[state]["problems"]


@pytest.mark.parametrize("finish", ["missing", None, "not a time"])
def test_rule_order_reports_a_last_s0_reading_without_a_finish_time(finish):
    # Without S0-head's finish time the record cannot be placed after S0: that is a problem, not a pass.
    head = reading("S0", "head", engine_pages={A: IDLE1, B: IDLE1})
    if finish == "missing":
        del head["finished_utc"]
    else:
        head["finished_utc"] = finish
    readings = [reading("S0", "base"), head] + s1()
    problem = "order: S0-head: no finish time"
    assert gx.rule_order(readings, record()) == [problem]
    # Even with requests that began before S0 ended, the missing time is what is reported.
    assert gx.rule_order(readings, record(started_utc=utc(1))) == [problem]
    result = gx.evaluate({(r["state"], r["arm"]): r for r in readings}, record())
    for state in gx.STATES:
        assert result[state]["valid"] is False and problem in result[state]["problems"]


def test_a_state_needs_one_reading_per_arm():
    assert gx.state_valid([reading("S0", "base")]) == (
        False, ["readings: expected one reading per arm of one state, got S0-base"])
    assert gx.state_valid([reading("S0", "base"), reading("S1", "head")])[0] is False


# --- The commands, against a fake cluster -------------------------------------------------------

# What the commands record about the code and the cluster, for the table only (no rule reads them).
# Realistic but impersonal values.
ENGINE_IMAGE = "vllm/vllm-openai-cpu:v0.34.0-arm64"
NODE_INFO = {"kubeletVersion": "v1.32.0", "osImage": "Debian GNU/Linux 12 (bookworm)",
             "containerRuntimeVersion": "containerd://1.7.24", "architecture": "arm64"}
NODE_TEXT = "kubelet v1.32.0, Debian GNU/Linux 12 (bookworm), containerd://1.7.24, arm64"
HARNESS = {"commit": "e" * 40, "changed": False}


def k8s_engine(name, restarts=0, ready=True, deleting=False, image=ENGINE_IMAGE):
    meta = {"name": name, "uid": f"uid-{name[-5:]}", "namespace": "default", "labels": {"app": "vllm-smollm2"}}
    if deleting:
        meta["deletionTimestamp"] = "2026-12-10T00:00:00Z"
    return {"metadata": meta,
            "spec": {"initContainers": [{"name": "init", "image": "busybox:1.36"}],
                     "containers": [{"name": "vllm", "image": image}]},
            "status": {"conditions": [{"type": "Ready", "status": "True" if ready else "False"}],
                       "containerStatuses": [{"name": "vllm", "restartCount": restarts,
                                              "containerID": "containerd://x"}]}}


def k8s_gateway(name, tag):
    return {"metadata": {"name": name, "uid": f"uid-{name}", "namespace": "aibrix-system",
                         "labels": {"app": "gateway-plugins"}},
            "spec": {"containers": [{"name": "gateway-plugin", "image": f"aibrix/gateway-plugins:{tag}"}]},
            "status": {"conditions": [{"type": "Ready", "status": "True"}],
                       "containerStatuses": [{"name": "gateway-plugin", "restartCount": 0,
                                              "imageID": f"docker.io/library/import-2026-12-10@sha256:{DIGEST[tag]}"}]}}


def k8s_node(name="aibrix-rf-control-plane", **info):
    return {"metadata": {"name": name}, "status": {"nodeInfo": {**NODE_INFO, "kernelVersion": "6.10.14",
                                                                "operatingSystem": "linux", **info}}}


def deployment(tag, container=None):
    c = {**(container or CONTAINER), "image": f"aibrix/gateway-plugins:{tag}"}
    return {"spec": {"template": {"spec": {"initContainers": [{"name": "init-c"}], "containers": [c]}}}}


_RAW = re.compile(r"/api/v1/namespaces/([^/]+)/pods/([^/:]+):(\d+)/proxy/metrics")


class FakeKube:
    """kubectl against a cluster that exists only here. Each page entry is a text
    or a list of texts served in turn (the last one repeats); an exception in
    the list is raised. Any other command fails the test."""

    def __init__(self, tag=BASE, gateway="gw-1", engines=None, engine_pages=None, gateway_pages=None,
                 container=None, gateways=None, engines_after=None, nodes=None):
        self.context = "kind-aibrix-rf"
        # The node listing: a list of nodes, or an exception to raise.
        self.nodes = nodes if nodes is not None else [k8s_node()]
        self.engines = engines if engines is not None else [k8s_engine(A), k8s_engine(B)]
        # What the engine pods are from the second listing on: a list of pods, an exception to
        # raise, or a text to return as kubectl's output. None: the same as the first.
        self.engines_after = engines_after
        self.gateways = gateways if gateways is not None else [k8s_gateway(gateway, tag)]
        self.deployment = deployment(tag, container)
        self.engine_pages = engine_pages or {A: IDLE0, B: IDLE0}
        self.gateway_pages = gateway_pages or [gateway_page(gateway_pod=gateway)]
        self.served = {}
        self.calls = []

    def _next(self, key, pages):
        if isinstance(pages, str):
            return pages
        i = self.served.get(key, 0)
        self.served[key] = i + 1
        page = pages[min(i, len(pages) - 1)]
        if isinstance(page, Exception):
            raise page
        return page

    def run(self, *args, namespace=None):
        self.calls.append((args, namespace))
        if args[:3] == ("get", "pods", "-l") and args[3:] == ("app=vllm-smollm2", "-o", "json"):
            assert namespace == "default"
            listing = self.served.get("engines", 0)
            self.served["engines"] = listing + 1
            if listing == 0 or self.engines_after is None:
                return json.dumps({"items": self.engines})
            if isinstance(self.engines_after, Exception):
                raise self.engines_after
            if isinstance(self.engines_after, str):
                return self.engines_after
            return json.dumps({"items": self.engines_after})
        if args[:3] == ("get", "pods", "-l") and args[3:] == ("app=gateway-plugins", "-o", "json"):
            assert namespace == "aibrix-system"
            return json.dumps({"items": self.gateways})
        if args == ("get", "deployment", "aibrix-gateway-plugins", "-o", "json"):
            assert namespace == "aibrix-system"
            return json.dumps(self.deployment)
        if args == ("get", "nodes", "-o", "json"):
            assert namespace is None
            if isinstance(self.nodes, Exception):
                raise self.nodes
            return json.dumps({"items": self.nodes})
        if args[:2] == ("get", "--raw") and (m := _RAW.fullmatch(args[2])):
            ns, pod, port = m.groups()
            assert ns == namespace
            if port == "8000":
                assert ns == "default"
                return self._next(pod, self.engine_pages[pod])
            assert (ns, port) == ("aibrix-system", "8080")
            return self._next("gateway", self.gateway_pages)
        pytest.fail(f"unexpected kubectl call: {args} -n {namespace}")

    def kinds(self):
        """The calls in order, shortened: engines, gateway, deployment, nodes, raw <pod>."""
        out = []
        for args, _ in self.calls:
            if args[:2] == ("get", "--raw"):
                out.append(f"raw {_RAW.fullmatch(args[2]).group(2)}")
            elif args[1] in ("deployment", "nodes"):
                out.append(args[1])
            else:
                out.append("engines" if "vllm" in args[3] else "gateway")
        return out


@pytest.fixture(autouse=True)
def no_cluster(monkeypatch):
    """Nothing here may reach a real cluster or Docker, or run git: a test that needs them installs a fake.
    harness_commit, which runs git in this repository, gives a fixed clean commit."""
    monkeypatch.setattr(gx, "Kube", lambda *a, **k: pytest.fail("touched the cluster"))
    monkeypatch.setattr(gx, "harness_commit", lambda *a, **k: dict(HARNESS))
    monkeypatch.setattr(gx, "local_image_id", lambda image: pytest.fail("ran docker"))
    monkeypatch.setattr(gx, "gateway_port", lambda kube: pytest.fail("opened a port-forward"))


class Clock:
    def __init__(self):
        self.now = 0.0
        self.stamps = 0

    def sleep(self, s):
        self.now += s

    def monotonic(self):
        return self.now

    def utc(self):
        # Each call a millisecond later than the one before, so that the commands' times
        # follow the order they ran in, however fast the fakes make them.
        self.stamps += 1
        return utc(0, self.now + self.stamps / 1000)


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(gx.time, "sleep", c.sleep)
    monkeypatch.setattr(gx.time, "monotonic", c.monotonic)
    monkeypatch.setattr(gx, "_now", c.utc)
    return c


@pytest.fixture
def docker(monkeypatch):
    """docker image inspect, faked: the two arms' images are in local Docker."""
    images = {f"aibrix/gateway-plugins:{t}": f"sha256:{d}" for t, d in DIGEST.items()}
    asked = []
    monkeypatch.setattr(gx, "local_image_id", lambda image: asked.append(image) or images.get(image))
    return asked


def test_read_writes_one_reading_in_the_order_of_the_protocol(tmp_path, clock, docker, monkeypatch):
    partial = gateway_page(pods=(A,), gateway_pod="gw-1")
    full = gateway_page(gateway_pod="gw-1", observed=False)
    kube = FakeKube(gateway_pages=[partial, full, full])
    monkeypatch.setattr(gx, "Kube", lambda context, namespace="default": kube)
    code = gx.main(["read", "--session", str(tmp_path / "s"), "--state", "S0", "--arm", "base", "--tag", BASE])
    assert code == 0
    assert kube.kinds() == ["engines", "gateway", "deployment", "nodes", f"raw {A}", f"raw {B}",
                            "raw gw-1", "raw gw-1", "raw gw-1", f"raw {A}", f"raw {B}", "engines"]
    assert docker == [f"aibrix/gateway-plugins:{BASE}"]
    out = tmp_path / "s" / "S0-base"
    assert sorted(p.name for p in out.iterdir()) == sorted(
        [f"engine-{A}.txt", f"engine-{B}.txt", "gateway-1.txt", "gateway-2.txt", "gateway-3.txt", "gateway.txt",
         f"end-engine-{A}.txt", f"end-engine-{B}.txt", "reading.json"])
    assert (out / "gateway.txt").read_text() == full
    assert (out / f"engine-{A}.txt").read_text() == IDLE0
    r = json.loads((out / "reading.json").read_text())
    assert (r["state"], r["arm"], r["tag"], r["stable"], r["accepted"]) == ("S0", "base", BASE, True, "gateway-3.txt")
    assert r["pods_before"] == r["pods_after"] == [pod_entry(A), pod_entry(B)]
    assert r["local_image_id"] == f"sha256:{DIGEST[BASE]}"
    assert r["deployment_container"] == CONTAINER  # without its image
    assert r["engine_page_errors"] == r["engine_page_errors_end"] == {}
    assert [g["n"] for g in r["gateway_reads"]] == [1, 2, 3]
    assert clock.now == 4.0
    loaded = gx.load_reading(out)
    assert gx.rule_image(loaded) == [] and gx.rule_stable(loaded) == []
    assert loaded["engine_pages"] == loaded["engine_pages_end"] == {A: IDLE0, B: IDLE0}
    assert gx.rule_engines_during_reading(loaded) == []
    assert loaded["reduction"] == gx.reduce_gateway(full, [A, B])


def test_read_gives_up_after_120_s_and_still_writes_the_reading(tmp_path, clock, docker):
    # Each read differs from the one before: never stable.
    pages = [gateway_page(gateway_pod="gw-1", ttft_count=n) for n in range(1, 200)]
    kube = FakeKube(gateway_pages=pages)
    assert gx.read_state(kube, tmp_path, "S1", "base", BASE) == 3
    r = json.loads((tmp_path / "S1-base" / "reading.json").read_text())
    assert (r["stable"], r["accepted"]) == (False, None)
    assert len(r["gateway_reads"]) == 61  # at 0, 2, ..., 120 s
    assert not (tmp_path / "S1-base" / "gateway.txt").exists()
    assert gx.rule_stable(gx.load_reading(tmp_path / "S1-base")) == [
        "stable: S1-base: the gateway page did not become stable within 120 s (61 reads)"]
    # The engines are read again although no page was accepted (V1-E).
    assert kube.kinds()[-3:] == [f"raw {A}", f"raw {B}", "engines"]
    assert (tmp_path / "S1-base" / f"end-engine-{A}.txt").read_text() == IDLE0


def test_read_reads_the_engines_again_and_exits_3_when_one_moved(tmp_path, clock, docker, capsys):
    page = gateway_page(gateway_pod="gw-1")
    kube = FakeKube(engine_pages={A: [LOAD0, LOAD1], B: IDLE0}, gateway_pages=[page, page])
    assert gx.read_state(kube, tmp_path, "S1", "head", HEAD) == 3
    out = tmp_path / "S1-head"
    assert (out / f"engine-{A}.txt").read_text() == LOAD0
    assert (out / f"end-engine-{A}.txt").read_text() == LOAD1
    loaded = gx.load_reading(out)
    # The second read never stands for the first.
    assert loaded["engine_pages"] == {A: LOAD0, B: IDLE0}
    assert loaded["engine_pages_end"] == {A: LOAD1, B: IDLE0}
    assert loaded["stable"] is True
    problem = gx.rule_engines_during_reading(loaded)
    assert len(problem) == 1 and problem[0].startswith(f"engines during reading: S1-head: {A}: ")
    assert f"  problem: {problem[0]}" in capsys.readouterr().out


def test_read_exits_3_when_an_engine_page_fails_at_the_end(tmp_path, clock, docker, capsys):
    page = gateway_page(gateway_pod="gw-1")
    failed = subprocess.CalledProcessError(1, "kubectl", stderr="Error from server (NotFound)")
    kube = FakeKube(engine_pages={A: IDLE0, B: [IDLE0, failed]}, gateway_pages=[page, page])
    assert gx.read_state(kube, tmp_path, "S0", "base", BASE) == 3
    out = capsys.readouterr().out
    assert f"  problem: engines during reading: S0-base: no page of {B} at the end" in out
    assert f"  problem: engine page of {B} at the end: CalledProcessError: Error from server (NotFound)" in out
    r = json.loads((tmp_path / "S0-base" / "reading.json").read_text())
    assert r["engine_page_errors_end"][B].startswith("CalledProcessError")
    assert not (tmp_path / "S0-base" / f"end-engine-{B}.txt").exists()


def test_read_exits_3_when_the_image_is_wrong_although_the_page_was_stable(tmp_path, clock, capsys, monkeypatch):
    monkeypatch.setattr(gx, "local_image_id", lambda image: None)
    page = gateway_page(gateway_pod="gw-1")
    kube = FakeKube(gateway_pages=[page, page])
    assert gx.read_state(kube, tmp_path, "S0", "base", BASE) == 3
    out = capsys.readouterr().out
    assert ", stable" in out
    assert f"  problem: image: S0-base: aibrix/gateway-plugins:{BASE} is not in local Docker" in out


def test_a_failed_gateway_read_is_recorded_and_restarts_the_comparison(tmp_path, clock, docker):
    full = gateway_page(gateway_pod="gw-1")
    failed = subprocess.CalledProcessError(1, "kubectl", stderr="Error from server (ServiceUnavailable)")
    kube = FakeKube(gateway_pages=[full, failed, full, full])
    assert gx.read_state(kube, tmp_path, "S1", "head", BASE) == 0
    r = json.loads((tmp_path / "S1-head" / "reading.json").read_text())
    assert r["gateway_reads"][1]["error"].startswith("CalledProcessError: Error from server")
    assert r["accepted"] == "gateway-4.txt"


def test_read_refuses_an_existing_reading_and_touches_nothing(tmp_path):
    (tmp_path / "S0-base").mkdir()
    kube = FakeKube()
    with pytest.raises(SystemExit, match="never overwritten"):
        gx.read_state(kube, tmp_path, "S0", "base", BASE)
    assert kube.calls == []


def test_read_needs_exactly_one_gateway_pod(tmp_path, docker):
    kube = FakeKube(gateways=[k8s_gateway("gw-1", BASE), k8s_gateway("gw-2", HEAD)])
    with pytest.raises(SystemExit, match="found 2 gateway pods; nothing written"):
        gx.read_state(kube, tmp_path, "S0", "base", BASE)
    assert not (tmp_path / "S0-base").exists()


def test_terminating_engine_pods_are_not_read(tmp_path, clock, docker):
    kube = FakeKube(engines=[k8s_engine(A), k8s_engine(B), k8s_engine(MOCK, deleting=True)],
                    gateway_pages=[gateway_page(gateway_pod="gw-1", observed=False)] * 2)
    assert gx.read_state(kube, tmp_path, "S0", "base", BASE) == 0
    assert [p["name"] for p in json.loads((tmp_path / "S0-base" / "reading.json").read_text())["pods_before"]] \
        == [A, B]
    assert not (tmp_path / "S0-base" / f"engine-{MOCK}.txt").exists()


@contextmanager
def fake_port(kube):
    yield 12345


def test_requests_go_through_the_gateway_one_after_another_then_wait_for_the_engines(tmp_path, clock,
                                                                                    monkeypatch):
    sent = []

    def fake_send(port, model, messages, max_tokens, timeout=120.0, routing_strategy="prefix-cache"):
        sent.append((port, model, messages[0]["content"], max_tokens, routing_strategy))
        return {"status": 200, "latency_s": 0.4, "target_pod": A if len(sent) % 2 else B, "error": None,
                "request_id": "r", "reply": "x", "prompt_tokens": 10, "cached_tokens": 0}

    monkeypatch.setattr(gx, "send_chat", fake_send)
    monkeypatch.setattr(gx, "gateway_port", fake_port)
    # Engine A's histograms still change at the first two reads, then stay.
    kube = FakeKube(engine_pages={A: [LOAD0, LOAD1, LOAD1], B: IDLE0})
    monkeypatch.setattr(gx, "Kube", lambda context, namespace="default": kube)
    assert gx.main(["requests", "--session", str(tmp_path)]) == 0
    assert len(sent) == 20 and len({c for _, _, c, _, _ in sent}) == 20
    assert {(p, m, t, s) for p, m, _, t, s in sent} == {(12345, MODEL, 16, "random")}
    rows = [json.loads(line) for line in (tmp_path / "requests.jsonl").read_text().splitlines()]
    assert [r["index"] for r in rows] == list(range(20))
    assert set(rows[0]) == {"index", "utc", "prompt_sha256", "status", "latency_s", "target_pod", "error"}
    assert len({r["prompt_sha256"] for r in rows}) == 20
    meta = json.loads((tmp_path / "settle.json").read_text())
    # LOAD1 first seen at the read at 2 s; unchanged at 12 s.
    assert (meta["settled"], meta["waited_s"], meta["routing_strategy"], meta["failed"]) == (True, 12.0, "random", [])
    # The record holds what rule_requests checks, and this one shows the protocol's requests.
    assert (meta["count"], meta["max_tokens"]) == (20, 16)
    assert gx.rule_requests(gx.load_requests(tmp_path)) == []


def test_a_record_of_other_requests_does_not_count(tmp_path, clock, monkeypatch):
    monkeypatch.setattr(gx, "send_chat", lambda *a, **k: {"status": 200, "latency_s": 0.1, "target_pod": A,
                                                          "error": None})
    monkeypatch.setattr(gx, "gateway_port", fake_port)
    assert gx.send_requests(FakeKube(), tmp_path, 20, 32, "prefix-cache") == 0
    assert gx.rule_requests(gx.load_requests(tmp_path)) == [
        "requests: routing strategy 'prefix-cache', expected 'random'", "requests: max_tokens 32, expected 16"]


def test_a_failed_request_stops_before_the_wait(tmp_path, clock, monkeypatch):
    monkeypatch.setattr(gx, "send_chat", lambda *a, **k: {"status": 503 if a[2][0]["content"].startswith(
        "Request 3:") else 200, "latency_s": 0.1, "target_pod": A, "error": None})
    monkeypatch.setattr(gx, "gateway_port", fake_port)
    kube = FakeKube()
    assert gx.send_requests(kube, tmp_path, 20, 16, "random") == 3
    assert not [c for c in kube.calls if c[0][:2] == ("get", "--raw")]
    meta = json.loads((tmp_path / "settle.json").read_text())
    assert (meta["settled"], meta["failed"]) == (False, [3])
    assert gx.rule_requests(gx.load_requests(tmp_path)) == [
        "requests: requests 3 not answered with status 200", "requests: the engines did not settle"]
    with pytest.raises(SystemExit, match="sent once per session"):
        gx.send_requests(kube, tmp_path, 20, 16, "random")


def test_engines_that_keep_changing_do_not_settle(tmp_path, clock, monkeypatch):
    monkeypatch.setattr(gx, "send_chat", lambda *a, **k: {"status": 200, "latency_s": 0.1, "target_pod": A,
                                                          "error": None})
    monkeypatch.setattr(gx, "gateway_port", fake_port)
    kube = FakeKube(engine_pages={A: [LOAD0, LOAD1] * 200, B: IDLE0})
    assert gx.send_requests(kube, tmp_path, 2, 16, "random") == 3
    assert json.loads((tmp_path / "settle.json").read_text())["settled"] is False
    assert clock.now == 300.0
    assert gx.rule_requests(gx.load_requests(tmp_path)) == [
        "requests: 2 requests in requests.jsonl, expected 20", "requests: the engines did not settle"]


def test_a_run_of_the_requests_that_stops_part_way_leaves_its_rows_and_blocks_a_second_run(tmp_path, clock,
                                                                                         monkeypatch):
    sent = []

    def send(*a, **k):
        if len(sent) == 3:
            raise RuntimeError("the port-forward died")
        sent.append(a[2])
        return {"status": 200, "latency_s": 0.1, "target_pod": A, "error": None}

    monkeypatch.setattr(gx, "send_chat", send)
    monkeypatch.setattr(gx, "gateway_port", fake_port)
    with pytest.raises(RuntimeError, match="port-forward died"):
        gx.send_requests(FakeKube(), tmp_path, 20, 16, "random")
    rows = [json.loads(line) for line in (tmp_path / "requests.jsonl").read_text().splitlines()]
    assert [r["index"] for r in rows] == [0, 1, 2]
    assert [r["prompt_sha256"] for r in rows] == [gx.prompt_digest(m) for m in sent]
    assert not (tmp_path / "settle.json").exists()
    with pytest.raises(SystemExit, match="sent once per session"):
        gx.send_requests(FakeKube(), tmp_path, 20, 16, "random")
    assert gx.rule_requests(gx.load_requests(tmp_path)) == [
        "requests: 3 requests in requests.jsonl, expected 20", "requests: no settle.json in the session"]


@pytest.mark.parametrize("bad", [subprocess.CalledProcessError(1, "kubectl", stderr="Error from server"),
                                 "<html>oops</html>\n"])
def test_engines_that_cannot_be_read_never_settle(tmp_path, clock, monkeypatch, bad):
    monkeypatch.setattr(gx, "send_chat", lambda *a, **k: {"status": 200, "latency_s": 0.1, "target_pod": A,
                                                          "error": None})
    monkeypatch.setattr(gx, "gateway_port", fake_port)
    kube = FakeKube(engine_pages={A: [bad], B: IDLE0})
    assert gx.send_requests(kube, tmp_path, 20, 16, "random") == 3
    meta = json.loads((tmp_path / "settle.json").read_text())
    assert (meta["settled"], meta["waited_s"]) == (False, 300.0)
    assert clock.now == 300.0
    assert gx.rule_requests(gx.load_requests(tmp_path)) == ["requests: the engines did not settle"]


def test_a_failed_engine_read_inside_the_quiet_window_starts_the_window_again(tmp_path, clock, monkeypatch):
    monkeypatch.setattr(gx, "send_chat", lambda *a, **k: {"status": 200, "latency_s": 0.1, "target_pod": A,
                                                          "error": None})
    monkeypatch.setattr(gx, "gateway_port", fake_port)
    failed = subprocess.CalledProcessError(1, "kubectl", stderr="Error from server")
    # Reads at 0, 2 and 4 s agree; the read at 6 s fails; the window starts again at 8 s and ends at 18 s.
    kube = FakeKube(engine_pages={A: [LOAD1, LOAD1, LOAD1, failed, LOAD1], B: IDLE0})
    assert gx.send_requests(kube, tmp_path, 20, 16, "random") == 0
    meta = json.loads((tmp_path / "settle.json").read_text())
    assert (meta["settled"], meta["waited_s"], meta["reads"]) == (True, 18.0, 10)


@pytest.mark.parametrize("state, kube_args, problem", [
    ("S0", dict(engines=[k8s_engine(A)], engine_pages={A: IDLE0}),
     "engine pods: S0-base before: 1 pods, expected 2"),
    ("S0", dict(engines=[k8s_engine(A, ready=False), k8s_engine(B)]),
     f"engine pods: S0-base before: {A} not Ready"),
    ("S0", dict(engines_after=[k8s_engine(A, restarts=1), k8s_engine(B)]),
     "engine pods: S0-base after differ from S0-base before (name, UID or restart counts)"),
    ("S0", dict(gateway_pages=[gateway_page(gateway_pod="gw-1")] * 2),
     "S0: S0-base: 12 percentile lines, expected none"),
])
def test_read_exits_3_when_this_reading_alone_shows_it_cannot_count(tmp_path, clock, docker, capsys, state,
                                                                    kube_args, problem):
    kube_args.setdefault("gateway_pages", [gateway_page(gateway_pod="gw-1", observed=False)] * 2)
    kube = FakeKube(**kube_args)
    assert gx.read_state(kube, tmp_path, state, "base", BASE) == 3
    assert f"  problem: {problem}" in capsys.readouterr().out
    assert (tmp_path / f"{state}-base" / "reading.json").exists()


@pytest.mark.parametrize("after, error", [
    (subprocess.CalledProcessError(1, "kubectl", stderr="Unable to connect to the server"),
     "CalledProcessError: Unable to connect to the server"),
    ("not json", "JSONDecodeError: Expecting value: line 1 column 1 (char 0)"),
])
def test_a_failure_after_the_reading_directory_is_made_is_recorded_and_exits_3(tmp_path, clock, docker, capsys,
                                                                              after, error):
    page = gateway_page(gateway_pod="gw-1", observed=False)
    kube = FakeKube(gateway_pages=[page, page], engines_after=after)
    assert gx.read_state(kube, tmp_path, "S0", "base", BASE) == 3
    assert f"  problem: reading: S0-base: {error}" in capsys.readouterr().out
    r = json.loads((tmp_path / "S0-base" / "reading.json").read_text())
    assert r["error"] == error and r["pods_after"] is None and r["stable"] is True
    loaded = gx.load_reading(tmp_path / "S0-base")
    assert gx.rule_reading(loaded) == [f"reading: S0-base: {error}"]
    valid, problems = gx.state_valid([loaded, reading("S0", "head")])
    assert not valid and f"reading: S0-base: {error}" in problems
    with pytest.raises(SystemExit, match="never overwritten"):
        gx.read_state(kube, tmp_path, "S0", "base", BASE)


def test_a_gateway_page_that_does_not_parse_is_a_failed_read(tmp_path, clock, docker):
    full = gateway_page(gateway_pod="gw-1", observed=False)
    kube = FakeKube(gateway_pages=[full + "  # an indented comment\n", full, full])
    assert gx.read_state(kube, tmp_path, "S0", "base", BASE) == 0
    r = json.loads((tmp_path / "S0-base" / "reading.json").read_text())
    assert r["gateway_reads"][0]["error"].startswith("ValueError: not a sample line: '  # an indented comment'")
    assert (tmp_path / "S0-base" / "gateway-1.txt").exists()
    assert r["accepted"] == "gateway-3.txt"


def test_an_engine_page_that_does_not_parse_at_the_end_exits_3_with_its_problem(tmp_path, clock, docker, capsys):
    page = gateway_page(gateway_pod="gw-1", observed=False)
    kube = FakeKube(engine_pages={A: IDLE0, B: [IDLE0, "<html>oops</html>\n"]}, gateway_pages=[page, page])
    assert gx.read_state(kube, tmp_path, "S0", "base", BASE) == 3
    assert (f"  problem: engines during reading: S0-base: {B}: the page at the end does not parse: "
            "not a sample line: '<html>oops</html>'") in capsys.readouterr().out


def test_smoke_reads_once_and_says_it_is_not_a_result(tmp_path, capsys, docker, monkeypatch):
    kube = FakeKube(engine_pages={A: IDLE0, B: PAYLOAD}, gateway_pages=[gateway_page(gateway_pod="gw-1")])
    monkeypatch.setattr(gx, "Kube", lambda context, namespace="default": kube)
    assert gx.main(["smoke", "--session", str(tmp_path / "x")]) == 0
    out = capsys.readouterr().out
    assert "not a result" in out
    assert f"reduction, {A}: 14 histogram lines, 6 percentile lines" in out
    # 18 histogram TYPE lines; http_request_duration_seconds has no sample before a request.
    assert f"engine {A}: 317 histogram lines in 17 families" in out
    assert f"engine {B}: 342 histogram lines in 19 families" in out
    assert "any engine histogram line: True" in out
    summary = json.loads((tmp_path / "x" / "smoke" / "smoke.json").read_text())
    assert "not a result" in summary["note"]
    assert summary["gateway_histogram_families_with_an_engine_pod"] == [
        "http_request_duration_highr_seconds", "request_prompt_tokens", "time_to_first_token_seconds"]
    assert kube.kinds() == ["gateway", "engines", f"raw {A}", f"raw {B}", "raw gw-1"]


# --- The table, from a whole session against the fake cluster ------------------------------------

@pytest.fixture
def no_identity(monkeypatch):
    """The privacy check's identity part, fixed: the tests must not depend on this laptop's names."""
    monkeypatch.setattr(gx, "identity_patterns", lambda repo: [("laptop user", whole_word("exampleuser"))])


def run_session(tmp_path, clock, docker, monkeypatch, s1_base_page=None, routing_strategy="random",
                send=True) -> Path:
    session = tmp_path / "gwexport-1"
    steps = [("S0", "base", BASE, "gw-b1", False, IDLE0), ("S0", "head", HEAD, "gw-h1", False, IDLE1),
             ("S1", "head", HEAD, "gw-h1", True, LOAD1), ("S1", "base", BASE, "gw-b2", True, LOAD1)]
    for state, arm, tag, gw, observed, page in steps:
        if (state, arm) == ("S1", "head") and send:
            monkeypatch.setattr(gx, "send_chat", lambda *a, **k: {"status": 200, "latency_s": 0.1,
                                                                  "target_pod": A, "error": None})
            monkeypatch.setattr(gx, "gateway_port", fake_port)
            assert gx.send_requests(FakeKube(engine_pages={A: LOAD1, B: IDLE0}), session, 20, 16,
                                    routing_strategy) == 0
        text = gateway_page(gateway_pod=gw, observed=observed)
        if (state, arm) == ("S1", "base") and s1_base_page is not None:
            text = s1_base_page
        kube = FakeKube(tag=tag, gateway=gw, engine_pages={A: page, B: IDLE0}, gateway_pages=[text, text])
        assert gx.read_state(kube, session, state, arm, tag) == 0
    return session


def test_a_good_session_passes_and_places_only_the_table_and_reductions(tmp_path, clock, docker, monkeypatch,
                                                                       no_identity):
    session = run_session(tmp_path, clock, docker, monkeypatch)
    out = tmp_path / "results" / "gwexport-1"
    assert gx.main(["table", "--session", str(session), "--out", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["S0-base.txt", "S0-head.txt", "S1-base.txt", "S1-head.txt",
                                                     "table.md"]
    table = (out / "table.md").read_text()
    assert ("Made by `uv run python -m harness.gatewayexport table --session gwexport-1 --out gwexport-1`"
            in table)
    assert "| S0 | yes | 0 | none |" in table and "| S1 | yes | 0 | none |" in table
    assert f"sha256:{DIGEST[HEAD]} | {A} 14, {B} 14 | {A} 6, {B} 6 |" in table
    assert f"sha256:{DIGEST[BASE]} | {A} 14, {B} 14 | {A} 0, {B} 0 |" in table
    assert "routing strategy random; served by " + A + " 20" in table
    assert "**Evidence passes**" in table
    # Reading order: S0 base, S0 head, S1 head, S1 base.
    rows = [line.split(" | ")[:2] for line in table.splitlines() if line.startswith("| S") and "sha256" in line]
    assert rows == [["| S0", "base"], ["| S0", "head"], ["| S1", "head"], ["| S1", "base"]]
    assert (out / "S1-head.txt").read_text() == "".join(
        f"{line}\n" for line in gx.reduce_gateway(gateway_page(gateway_pod="x"), [A, B]))
    assert "gw-h1" not in (out / "S1-head.txt").read_text()
    # The second engine pages are in the session, next to the first, and never placed.
    assert (session / "S1-head" / f"end-engine-{A}.txt").read_text() == LOAD1
    assert not [p for p in out.iterdir() if "engine" in p.name]
    with pytest.raises(SystemExit, match="never overwritten"):
        gx.write_table(session, out)


def test_the_guard_against_placing_pages_knows_the_second_engine_pages():
    assert gx.PLACED_PAGES.match(f"end-engine-{A}.txt") and gx.PLACED_PAGES.match(f"engine-{A}.txt")
    assert not gx.PLACED_PAGES.match("S1-head.txt") and not gx.PLACED_PAGES.match("table.md")


def test_the_table_counts_s1_only_with_the_record_of_the_protocols_requests(tmp_path, clock, docker, monkeypatch,
                                                                          no_identity):
    table = gx.table(run_session(tmp_path / "none", clock, docker, monkeypatch, send=False))
    assert "| S0 | yes | 0 | none |" in table
    assert ("| S1 | no | 0 | requests: no requests.jsonl in the session; requests: no settle.json in the session |"
            in table)
    assert "**Evidence does not pass**" in table
    table = gx.table(run_session(tmp_path / "pc", clock, docker, monkeypatch, routing_strategy="prefix-cache"))
    assert "| S1 | no | 0 | requests: routing strategy 'prefix-cache', expected 'random' |" in table
    assert "**Evidence does not pass**" in table


def test_an_engine_that_moved_during_a_reading_makes_its_state_invalid(tmp_path, clock, docker, monkeypatch,
                                                                      no_identity):
    session = run_session(tmp_path, clock, docker, monkeypatch)
    (session / "S0-head" / f"end-engine-{A}.txt").write_text(LOAD0)
    table = gx.table(session)
    assert f"| S0 | no | 0 | engines during reading: S0-head: {A}: " in table
    assert "| S1 | yes | 0 | none |" in table


def test_a_difference_fails_the_evidence_and_is_placed(tmp_path, clock, docker, monkeypatch, no_identity):
    changed = gateway_page(gateway_pod="gw-b2").replace(
        f'pod="{A}",role="",role_replica_index="",roleset=""}} 0.33796296296296297',
        f'pod="{A}",role="",role_replica_index="",roleset=""}} 0.3379629629629629')
    session = run_session(tmp_path, clock, docker, monkeypatch, s1_base_page=changed)
    out = tmp_path / "results" / "x"
    gx.write_table(session, out)
    table = (out / "table.md").read_text()
    assert "| S1 | yes | 2 | none |" in table
    assert "**Evidence does not pass**" in table
    diff = (out / "S1-differences.txt").read_text()
    assert diff.startswith("# only in base\ntime_to_first_token_seconds_p50{")
    assert "0.3379629629629629\n# only in head\n" in diff


def test_an_invalid_state_fails_the_evidence(tmp_path, clock, docker, monkeypatch, no_identity):
    session = run_session(tmp_path, clock, docker, monkeypatch)
    r = json.loads((session / "S0-head" / "reading.json").read_text())
    r["pods_after"][0]["restart_count"] = 1
    (session / "S0-head" / "reading.json").write_text(json.dumps(r))
    table = gx.table(session)
    assert "| S0 | no | 0 | engine pods: S0-head after differ from S0-base before" in table
    assert "**Evidence does not pass**" in table


def test_a_session_read_out_of_order_fails_the_evidence(tmp_path, clock, docker, monkeypatch, no_identity):
    session = run_session(tmp_path, clock, docker, monkeypatch)
    # As if S1 had been read under the base first: S1-base's start moved before S1-head's.
    r = json.loads((session / "S1-base" / "reading.json").read_text())
    head = json.loads((session / "S1-head" / "reading.json").read_text())
    settle = json.loads((session / "settle.json").read_text())
    r["started_utc"] = settle["finished_utc"]
    (session / "S1-base" / "reading.json").write_text(json.dumps(r))
    table = gx.table(session)
    problem = f"order: S1-base started at {r['started_utc']}, not after S1-head ({head['started_utc']})"
    assert f"| S0 | no | 0 | {problem} |" in table and f"| S1 | no | 0 | {problem} |" in table
    assert "**Evidence does not pass**" in table


def test_an_accepted_gateway_page_that_does_not_parse_makes_its_state_invalid(tmp_path, clock, docker, monkeypatch,
                                                                            no_identity):
    session = run_session(tmp_path, clock, docker, monkeypatch)
    (session / "S0-head" / "gateway.txt").write_text("<html>oops</html>\n")
    table = gx.table(session)
    assert ("| S0 | no | n/a | stable: S0-head: the accepted gateway page does not parse: "
            "not a sample line: '<html>oops</html>'; S0: S0-head: no accepted gateway page to check |") in table


def test_the_table_refuses_a_session_without_its_four_readings(tmp_path):
    (tmp_path / "S0-base").mkdir()
    with pytest.raises(SystemExit, match="no reading S0-base, S0-head, S1-head, S1-base"):
        gx.table(tmp_path)


def test_the_table_refuses_to_place_what_names_this_machine(tmp_path, clock, docker, monkeypatch, no_identity):
    session = run_session(tmp_path, clock, docker, monkeypatch)
    assert gx.privacy_hits({"t.md": "ok\nby exampleuser\n/Users/someone/x\n"}) == [
        "t.md:2: laptop user", "t.md:3: path /Users/"]
    real_table = gx.table
    monkeypatch.setattr(gx, "table", lambda s, o=None: real_table(s, o) + "made on exampleuser's laptop\n")
    out = tmp_path / "results" / "y"
    with pytest.raises(SystemExit, match="privacy check found, nothing written"):
        gx.write_table(session, out)
    assert not out.exists()
    with pytest.raises(SystemExit, match="inside the session"):
        gx.write_table(session, session / "results")


def test_the_privacy_check_uses_the_shared_identity_patterns():
    from harness import scrapeimport
    assert gx.identity_patterns is scrapeimport.identity_patterns


# --- What the records say about the code and the cluster (not a rule) ----------------------------

def harness_at_start(monkeypatch, kube, value):
    """harness_commit, faked to give value and to note how many kubectl calls came before it."""
    seen = []
    monkeypatch.setattr(gx, "harness_commit", lambda *a, **k: seen.append(len(kube.calls)) or dict(value))
    return seen


def test_read_records_the_harness_commit_the_node_and_the_engine_images(tmp_path, clock, docker, monkeypatch,
                                                                        capsys):
    page = gateway_page(gateway_pod="gw-1", observed=False)
    kube = FakeKube(gateway_pages=[page, page])
    value = {"commit": "a" * 40, "changed": True}
    seen = harness_at_start(monkeypatch, kube, value)
    assert gx.read_state(kube, tmp_path, "S0", "base", BASE) == 0
    assert seen == [0]  # once, when the command starts, before any kubectl call
    r = json.loads((tmp_path / "S0-base" / "reading.json").read_text())
    assert r["harness"] == value
    # The four fields of status.nodeInfo and the node's name; nothing else of nodeInfo.
    assert r["node"] == {"name": "aibrix-rf-control-plane", **NODE_INFO}
    # The containers of each engine pod's spec, without its init containers.
    assert r["engine_images"] == {A: [ENGINE_IMAGE], B: [ENGINE_IMAGE]}
    # The pods' identity, which the rules compare, is unchanged by the images.
    assert r["pods_before"] == [pod_entry(A), pod_entry(B)]
    assert "note:" not in capsys.readouterr().out


@pytest.mark.parametrize("nodes, error", [
    ([k8s_node("node-1"), k8s_node("node-2", kubeletVersion="v1.32.1")], "found 2 nodes, expected 1"),
    ([], "found 0 nodes, expected 1"),
    (subprocess.CalledProcessError(1, "kubectl", stderr="Error from server (Forbidden)"),
     "CalledProcessError: Error from server (Forbidden)"),
])
def test_read_records_what_it_found_when_there_is_not_one_node_and_still_counts(tmp_path, clock, docker, capsys,
                                                                                nodes, error):
    page = gateway_page(gateway_pod="gw-1", observed=False)
    kube = FakeKube(gateway_pages=[page, page], nodes=nodes)
    assert gx.read_state(kube, tmp_path, "S0", "base", BASE) == 0  # not a rule
    r = json.loads((tmp_path / "S0-base" / "reading.json").read_text())
    assert r["node"]["error"] == error
    if isinstance(nodes, list):
        assert r["node"]["nodes"] == [{"name": n["metadata"]["name"],
                                       **{k: n["status"]["nodeInfo"][k] for k in NODE_INFO}} for n in nodes]
    assert f"  note: node: {error} (recorded; not a rule)" in capsys.readouterr().out
    assert gx.rule_reading(gx.load_reading(tmp_path / "S0-base")) == []


@pytest.mark.parametrize("fail", [False, True])
def test_requests_record_the_harness_commit_in_settle_json(tmp_path, clock, monkeypatch, fail):
    monkeypatch.setattr(gx, "send_chat", lambda *a, **k: {"status": 503 if fail else 200, "latency_s": 0.1,
                                                          "target_pod": A, "error": None})
    kube = FakeKube()
    value = {"commit": "a" * 40, "changed": False}
    seen = harness_at_start(monkeypatch, kube, value)

    @contextmanager
    def port(k):
        # The commit is taken before the port-forward opens.
        assert seen == [0]
        yield 12345

    monkeypatch.setattr(gx, "gateway_port", port)
    assert gx.send_requests(kube, tmp_path, 20, 16, "random") == (3 if fail else 0)
    assert seen == [0]
    assert json.loads((tmp_path / "settle.json").read_text())["harness"] == value
    assert gx.load_requests(tmp_path)["settle"]["harness"] == value


def edit_record(path, change):
    """Rewrite a JSON record of the session with change(record) applied."""
    r = json.loads(path.read_text())
    change(r)
    path.write_text(json.dumps(r, indent=1) + "\n")


def table_lines(table):
    """The lines of the table above its first row: the arms, the cluster, the harness, the requests."""
    return [line for line in table.splitlines() if line.startswith("- ")][:5]


def test_the_table_names_one_clean_harness_commit_once_after_the_cluster(tmp_path, clock, docker, monkeypatch,
                                                                         no_identity):
    session = run_session(tmp_path, clock, docker, monkeypatch)
    lines = table_lines(gx.table(session))
    assert lines[2] == (f"- cluster: kube context kind-aibrix-rf; node: {NODE_TEXT}; engines: Deployment "
                        f"vllm-smollm2 (default), model {MODEL}, image {ENGINE_IMAGE}")
    assert lines[3] == (f"- harness: commit {'e' * 40} in every record of the session (the four readings and "
                        "settle.json), none with uncommitted changes in harness/ or cluster/")
    assert lines[4].startswith("- requests between S0 and S1: 20")


def test_the_table_names_each_records_commit_when_they_differ(tmp_path, clock, docker, monkeypatch, no_identity):
    session = run_session(tmp_path, clock, docker, monkeypatch)
    edit_record(session / "S1-base" / "reading.json", lambda r: r["harness"].update(commit="f" * 40))
    table = gx.table(session)
    e, f = "e" * 40, "f" * 40
    assert table_lines(table)[3] == (f"- harness, by record: S0-base {e}; S0-head {e}; S1-head {e}; S1-base {f}; "
                                     f"settle.json {e}")
    assert "**Evidence passes**" in table  # not a rule


@pytest.mark.parametrize("record", ["S0-head/reading.json", "settle.json"])
def test_the_table_names_each_records_commit_when_one_has_a_change(tmp_path, clock, docker, monkeypatch,
                                                                   no_identity, record):
    session = run_session(tmp_path, clock, docker, monkeypatch)
    edit_record(session / record, lambda r: r["harness"].update(changed=True))
    table = gx.table(session)
    e, changed = "e" * 40, f"{'e' * 40} with uncommitted changes in harness/ or cluster/"
    texts = {"S0-head/reading.json": [e, changed, e, e, e], "settle.json": [e, e, e, e, changed]}[record]
    names = ["S0-base", "S0-head", "S1-head", "S1-base", "settle.json"]
    assert table_lines(table)[3] == "- harness, by record: " + "; ".join(
        f"{n} {t}" for n, t in zip(names, texts))
    assert "**Evidence passes**" in table


def test_the_table_prints_a_record_without_the_commit_as_not_recorded(tmp_path, clock, docker, monkeypatch,
                                                                     no_identity):
    session = run_session(tmp_path, clock, docker, monkeypatch)
    edit_record(session / "S0-base" / "reading.json", lambda r: r.pop("harness"))
    edit_record(session / "settle.json", lambda r: r.pop("harness"))
    e = "e" * 40
    assert table_lines(gx.table(session))[3] == (
        f"- harness, by record: S0-base not recorded; S0-head {e}; S1-head {e}; S1-base {e}; "
        "settle.json not recorded")


def test_the_table_prints_a_record_written_when_git_failed(tmp_path, clock, docker, monkeypatch, no_identity):
    # replay.harness_commit gives {"commit": None, "changed": None} when git fails or is missing.
    session = run_session(tmp_path, clock, docker, monkeypatch)
    edit_record(session / "S1-head" / "reading.json",
                lambda r: r.update(harness={"commit": None, "changed": None}))
    table = gx.table(session)
    e = "e" * 40
    assert table_lines(table)[3] == (
        f"- harness, by record: S0-base {e}; S0-head {e}; S1-head commit not known (git failed); "
        f"S1-base {e}; settle.json {e}")
    assert "- harness: commit" not in table  # no single-commit line
    assert "**Evidence passes**" in table  # not a rule


def test_the_table_prints_each_readings_node_and_engine_image_when_they_differ(tmp_path, clock, docker,
                                                                              monkeypatch, no_identity):
    session = run_session(tmp_path, clock, docker, monkeypatch)
    edit_record(session / "S1-head" / "reading.json", lambda r: r["node"].update(kubeletVersion="v1.32.1"))
    other = "vllm/vllm-openai-cpu:v0.35.0-arm64"
    edit_record(session / "S1-base" / "reading.json", lambda r: r["engine_images"].update({B: [other]}))
    newer = NODE_TEXT.replace("v1.32.0", "v1.32.1")
    assert table_lines(gx.table(session))[2] == (
        f"- cluster: kube context kind-aibrix-rf; node: by reading: S0-base [{NODE_TEXT}], "
        f"S0-head [{NODE_TEXT}], S1-head [{newer}], S1-base [{NODE_TEXT}]; engines: Deployment vllm-smollm2 "
        f"(default), model {MODEL}, image by reading: S0-base [{ENGINE_IMAGE}], S0-head [{ENGINE_IMAGE}], "
        f"S1-head [{ENGINE_IMAGE}], S1-base [{A} {ENGINE_IMAGE}, {B} {other}]")


def test_the_table_says_what_was_found_instead_of_one_node(tmp_path, clock, docker, monkeypatch, no_identity):
    session = run_session(tmp_path, clock, docker, monkeypatch)
    two = {"error": "found 2 nodes, expected 1",
           "nodes": [{"name": "node-1", **NODE_INFO}, {"name": "node-2", **NODE_INFO}]}
    for s, a in gx.READING_ORDER:
        edit_record(session / f"{s}-{a}" / "reading.json", lambda r: r.update(node=two))
    assert f"; node: found 2 nodes, expected 1: node-1 ({NODE_TEXT}), node-2 ({NODE_TEXT}); engines:" in \
        gx.table(session)


def test_the_table_prints_only_the_kind_of_a_failed_node_read(tmp_path, clock, docker, monkeypatch, no_identity):
    # kubectl's stderr can name a local path; the table prints only the error's kind, and the
    # full text stays in reading.json, which stays under the session directory.
    session = run_session(tmp_path, clock, docker, monkeypatch)
    failed = subprocess.CalledProcessError(
        1, "kubectl", stderr="error: open /Users/someone/.kube/config: permission denied")
    node = gx.node_info(FakeKube(nodes=failed))
    assert node == {"error": "CalledProcessError: error: open /Users/someone/.kube/config: permission denied"}
    for s, a in gx.READING_ORDER:
        edit_record(session / f"{s}-{a}" / "reading.json", lambda r: r.update(node=node))
    table = gx.table(session)
    assert table_lines(table)[2] == (f"- cluster: kube context kind-aibrix-rf; node: node not read "
                                     f"(CalledProcessError); engines: Deployment vllm-smollm2 (default), "
                                     f"model {MODEL}, image {ENGINE_IMAGE}")
    assert gx.privacy_hits({"table.md": table}) == []
    out = tmp_path / "results" / "n"
    gx.write_table(session, out)  # the privacy check passes: nothing refused
    assert "/Users/" not in (out / "table.md").read_text()
    assert "/Users/someone/.kube/config" in (session / "S0-base" / "reading.json").read_text()
    assert "**Evidence passes**" in table  # not a rule


def test_a_session_whose_records_lack_the_new_keys_still_makes_its_table(tmp_path, clock, docker, monkeypatch,
                                                                        no_identity):
    # As the smoke's session and every reading made before these keys: none of them.
    session = run_session(tmp_path, clock, docker, monkeypatch)
    for s, a in gx.READING_ORDER:
        edit_record(session / f"{s}-{a}" / "reading.json",
                    lambda r: [r.pop(k) for k in ("harness", "node", "engine_images")])
    edit_record(session / "settle.json", lambda r: r.pop("harness"))
    loaded = gx.load_reading(session / "S0-base")
    assert "harness" not in loaded and "node" not in loaded
    table = gx.table(session)
    lines = table_lines(table)
    assert lines[2] == (f"- cluster: kube context kind-aibrix-rf; node: not recorded; engines: Deployment "
                        f"vllm-smollm2 (default), model {MODEL}, image not recorded")
    assert lines[3] == ("- harness, by record: S0-base not recorded; S0-head not recorded; S1-head not recorded; "
                        "S1-base not recorded; settle.json not recorded")
    assert "| S0 | yes | 0 | none |" in table and "| S1 | yes | 0 | none |" in table
    assert "**Evidence passes**" in table


def test_the_privacy_check_passes_with_the_lines_of_the_cluster_and_the_harness(tmp_path, clock, docker,
                                                                               monkeypatch, no_identity):
    session = run_session(tmp_path, clock, docker, monkeypatch)
    edit_record(session / "S0-head" / "reading.json", lambda r: r["harness"].update(changed=True))
    out = tmp_path / "results" / "z"
    gx.write_table(session, out)
    table = (out / "table.md").read_text()
    assert f"node: {NODE_TEXT}" in table and f"image {ENGINE_IMAGE}" in table
    assert "with uncommitted changes in harness/ or cluster/" in table
    assert gx.privacy_hits({"table.md": table}) == []
    # The check still sees these lines: a path in one of them is refused.
    edit_record(session / "S0-base" / "reading.json", lambda r: r["node"].update(osImage="/Users/someone/os"))
    with pytest.raises(SystemExit, match="privacy check found, nothing written"):
        gx.write_table(session, tmp_path / "results" / "z2")


# --- send_chat's routing strategy ----------------------------------------------------------------

@contextmanager
def chat_server():
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(self.headers.get("routing-strategy"))
            self.rfile.read(int(self.headers["Content-Length"]))
            body = json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1], seen
    finally:
        server.shutdown()
        server.server_close()


def test_send_chat_keeps_prefix_cache_unless_told_otherwise():
    with chat_server() as (port, seen):
        assert send_chat(port, "m", [{"role": "user", "content": "x"}], 1, timeout=5)["status"] == 200
        assert send_chat(port, "m", [{"role": "user", "content": "x"}], 1, timeout=5,
                         routing_strategy="random")["status"] == 200
    assert seen == ["prefix-cache", "random"]
