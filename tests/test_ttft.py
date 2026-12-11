"""The cost-of-a-wrong-route measurement's pure parts (harness/ttft.py)."""

import json

import pytest

from harness import ttft


def sse(*chunks):
    return [(float(i), "data: " + json.dumps(c)) for i, c in enumerate(chunks)] + [(9.0, "data: [DONE]")]


def test_parse_stream_times_and_usage():
    lines = sse({"choices": [{"delta": {"role": "assistant", "content": ""}}]},
                {"choices": [{"delta": {"content": ""}}]},
                {"choices": [{"delta": {"content": "Room"}}]},
                {"choices": [], "usage": {"prompt_tokens": 900, "prompt_tokens_details": {"cached_tokens": 896}},
                 "metrics": {"time_to_first_token_ms": 12.5, "queue_time_ms": 0.3}})
    fc, ft, usage, metrics = ttft.parse_stream([(0.0, ": keep-alive")] + lines)
    assert (fc, ft) == (0.0, 2.0)
    assert usage["prompt_tokens_details"]["cached_tokens"] == 896 and metrics["queue_time_ms"] == 0.3


def test_timed_row():
    row = ttft.Timed(10.0, 10.25, 10.5, 200, {"prompt_tokens": 9, "prompt_tokens_details": {"cached_tokens": 0}},
                     None).row()
    assert row["ttft_s"] == pytest.approx(0.25) and row["first_text_s"] == pytest.approx(0.5)
    assert row["cached_tokens"] == 0 and row["prompt_tokens"] == 9


def test_percentile_is_numpys_linear_default():
    xs = [1, 2, 3, 4, 10]
    assert ttft.percentile(xs, 50) == 3
    assert ttft.percentile(xs, 90) == pytest.approx(7.6)       # numpy.percentile([1,2,3,4,10], 90)
    assert ttft.percentile(xs, 10) == pytest.approx(1.4)
    assert ttft.median([4, 1, 3, 2]) == 2.5


def test_bootstrap_is_deterministic_and_brackets_the_median():
    vals = [0.1 * i for i in range(30)]
    a, b = ttft.bootstrap_median(vals, resamples=500), ttft.bootstrap_median(vals, resamples=500)
    assert a == b and a[0] <= ttft.median(vals) <= a[1]


def test_common_prefix():
    assert ttft.common_prefix([1, 2, 3, 4], [1, 2, 9]) == 2 and ttft.common_prefix([], [1]) == 0


def run_with(requests, block=64, pairs=1, gpu="NVIDIA L4, 620.70.06, 23034 MiB"):
    sent = 5 + 3 * pairs
    m = {"before": {k: 0 for k in ttft.COUNTERS}, "after": {**{k: 0 for k in ttft.COUNTERS},
         "vllm:request_success_total": sent, "vllm:time_to_first_token_seconds_count": sent}}
    return {"gpu": gpu, "block_size": block, "lengths": [512], "pairs": pairs, "requests": requests,
            "metrics_per_length": {"512": {**m, "requests_sent": sent}}}


def req(kind, ttft_s, cached, pair=0, prompt=540, common=530, idle=True, status=200):
    return {"length": 512, "kind": kind, "pair": pair, "ttft_s": ttft_s, "first_text_s": ttft_s, "status": status,
            "prompt_tokens": None if status != 200 else prompt, "cached_tokens": cached, "common_prefix": common,
            "idle_before": idle, "usage": None if status != 200 else {"prompt_tokens": prompt},
            "engine_metrics": None if ttft_s is None else {"time_to_first_token_ms": ttft_s * 900, "queue_time_ms": 0.1}, "error": None}


def test_valid_run_and_summary():
    run = run_with([req("cold", 0.4, 0), req("warm", 0.05, 512)])     # 530 // 64 * 64 = 512
    assert ttft.validity(run, "L4") == []
    s = ttft.summarize(run)[0]
    assert s["pairs"] == 1 and s["diff_p50"] == pytest.approx(0.35) and s["ratio_of_medians"] == pytest.approx(8)
    assert s["uncached_cold"] == 540 and s["uncached_warm"] == 28
    assert s["prefill_tokens_per_s"] == pytest.approx(512 / 0.35)


def test_validity_problems():
    run = run_with([req("cold", 0.4, 64), req("warm", 0.05, 448, idle=False)], gpu="NVIDIA A10")
    run["metrics_per_length"]["512"]["after"]["vllm:num_preemptions_total"] = 1
    run["metrics_per_length"]["512"]["after"]["vllm:request_success_total"] = 7
    problems = " | ".join(ttft.validity(run, "L4"))
    for needle in ("not L4", "cold request reused 64", "expected 512", "not idle", "preemptions",
                   "request_success_total rose by 7"):
        assert needle in problems, needle


def test_validity_counts_missing_pairs_and_failures():
    run = run_with([req("cold", None, None, status=500), req("warm", 0.05, 512)])
    problems = " | ".join(ttft.validity(run, "L4"))
    assert "failed" in problems and "0 timed pairs, not 1" in problems


def test_table_rows():
    run = run_with([req("cold", 0.4, 0), req("warm", 0.05, 512)])
    run.update(gpu_label="L4", problems=[], summary=ttft.summarize(run))
    out = ttft.table([run])
    assert ("| L4 | 512 | 540 | 1 | 400 (400-400) | 50 (50-50) | 350 [350, 350] | 8.0 | 540 / 28 | 1463 | "
            "360 / 45 | 0.1 | True |") in out


def test_gpu_ok_requires_80gb_for_the_a100():
    assert ttft.gpu_ok("NVIDIA A100-SXM4-80GB, 620.70.06, 81920 MiB", "A100-80GB")
    assert not ttft.gpu_ok("NVIDIA A100-SXM4-40GB, 620.70.06, 40960 MiB", "A100-80GB")
    assert ttft.gpu_ok("NVIDIA L4, 620.70.06, 23034 MiB", "L4") and not ttft.gpu_ok("", "L4")


def test_validity_requires_usage_and_engine_metrics():
    w = req("warm", 0.05, 512)
    w["engine_metrics"] = {"time_to_first_token_ms": 40.0}          # no queue time
    c = req("cold", 0.4, 0)
    c["usage"] = None
    problems = " | ".join(ttft.validity(run_with([c, w]), "L4"))
    assert "no usage in the reply" in problems and "no per-request metrics" in problems


def test_missing_metrics_names_only_those_without_a_sample():
    text = ("# HELP vllm:num_requests_running x\n# TYPE vllm:num_requests_running gauge\n"
            'vllm:num_requests_running{model_name="m"} 0.0\n'
            "vllm:request_success_total 3.0\n"
            'vllm:num_requests_waiting_by_reason{reason="x"} 0.0\n')
    names = ("vllm:num_requests_running", "vllm:request_success_total", "vllm:num_requests_waiting")
    assert ttft.missing_metrics(text, names) == ["vllm:num_requests_waiting"]


def test_validity_requires_a_counter_record_for_every_length():
    """A length whose pairs are all there but whose engine-counter record is not
    (run_lengths writes it after the pairs) leaves the run invalid."""
    run = run_with([req("cold", 0.4, 0), req("warm", 0.05, 512)])
    assert ttft.validity(run, "L4") == []
    run["metrics_per_length"] = {}
    assert ttft.validity(run, "L4") == ["L=512: no engine-counter record"]
    run = run_with([req("cold", 0.4, 0), req("warm", 0.05, 512)])
    run["lengths"] = [512, 1024]
    assert "L=1024: no engine-counter record" in ttft.validity(run, "L4")
