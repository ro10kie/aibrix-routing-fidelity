"""The cost of a wrong route (docs/design.md, section 5.11): the client that
times requests to one vLLM engine, and the statistics, validity checks, table
and figures of the measurement.

The client runs inside the engine's Modal container (harness/modal_ttft.py),
against localhost, so it uses only the standard library. Everything after the
run reads the per-request records it returns.
"""

from __future__ import annotations

import http.client
import json
import random
import re
import time
from dataclasses import dataclass

from harness.cluster import parse_prometheus

COUNTERS = ("vllm:request_success_total", "vllm:time_to_first_token_seconds_count", "vllm:num_preemptions_total",
            "vllm:num_requests_running", "vllm:num_requests_waiting")


# --- talking to the engine (standard library only) ---------------------------

def post_json(port: int, path: str, body: dict, timeout: float = 600) -> dict:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    conn.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    if resp.status != 200:
        raise RuntimeError(f"{path}: HTTP {resp.status}: {data[:200]!r}")
    return json.loads(data)


def get_text(port: int, path: str, timeout: float = 60) -> str:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    conn.request("GET", path)
    resp = conn.getresponse()
    text = resp.read().decode()
    conn.close()
    return text


def counters(port: int) -> dict[str, float]:
    return parse_prometheus(get_text(port, "/metrics"), COUNTERS)


def missing_metrics(text: str, names=COUNTERS) -> list[str]:
    """The names with no sample in a /metrics text. parse_prometheus counts a
    missing metric as 0, which would let the idle and preemption checks pass
    without data, so the preflight requires every one."""
    return [n for n in names if not re.search(rf"^{re.escape(n)}[{{ ]", text, re.M)]


@dataclass
class Timed:
    sent: float                      # time.monotonic() when the request was sent
    first_choice: float | None       # first streamed chunk that carries a choice
    first_text: float | None         # first chunk with non-empty text
    status: int
    usage: dict | None
    metrics: dict | None
    error: str | None = None

    def row(self) -> dict:
        ttft = None if self.first_choice is None else self.first_choice - self.sent
        text = None if self.first_text is None else self.first_text - self.sent
        details = (self.usage or {}).get("prompt_tokens_details") or {}
        return {"status": self.status, "ttft_s": ttft, "first_text_s": text,
                "prompt_tokens": (self.usage or {}).get("prompt_tokens"),
                "cached_tokens": details.get("cached_tokens"), "engine_metrics": self.metrics,
                "usage": self.usage, "error": self.error}


def parse_stream(lines) -> tuple[float | None, float | None, dict | None, dict | None]:
    """From (time, line) pairs of an SSE stream: the times of the first chunk with
    a choice and of the first with text, and the last usage and metrics seen."""
    first_choice = first_text = None
    usage = metrics = None
    for t, line in lines:
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        chunk = json.loads(payload)
        choices = chunk.get("choices") or []
        if choices and first_choice is None:
            first_choice = t
        if first_text is None and any((c.get("delta") or {}).get("content") for c in choices):
            first_text = t
        if chunk.get("usage"):
            usage = chunk["usage"]
        if chunk.get("metrics"):
            metrics = chunk["metrics"]
    return first_choice, first_text, usage, metrics


def chat(port: int, model: str, messages: list[dict], cache_salt: str, max_tokens: int = 16) -> Timed:
    """One streamed chat request, timed from sending it."""
    body = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0, "stream": True,
            "stream_options": {"include_usage": True}, "cache_salt": cache_salt}
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=600)
    sent = time.monotonic()
    try:
        conn.request("POST", "/v1/chat/completions", json.dumps(body), {"Content-Type": "application/json"})
        resp = conn.getresponse()
        if resp.status != 200:
            return Timed(sent, None, None, resp.status, None, None, resp.read()[:300].decode(errors="replace"))
        lines = []
        for raw in resp:
            lines.append((time.monotonic(), raw.decode().rstrip("\r\n")))
        fc, ft, usage, metrics = parse_stream(lines)
        return Timed(sent, fc, ft, 200, usage, metrics)
    except Exception as e:  # recorded as a failed request
        return Timed(sent, None, None, 0, None, None, f"{type(e).__name__}: {e}")
    finally:
        conn.close()


# --- prompts -------------------------------------------------------------------

def filler(seed: str, words: int) -> str:
    rng = random.Random(seed)
    nouns = ["shelf", "record", "ledger", "archive", "drawer", "folio", "volume", "index"]
    return " ".join(f"Item {i}: the {rng.choice(nouns)} numbered {rng.randint(10, 9999)} is kept in room "
                    f"{rng.randint(1, 99)}." for i in range(words))


def content_of(port: int, model: str, seed: str, length: int) -> str:
    """Text whose tokenization alone is exactly `length` tokens."""
    text = filler(seed, length // 4 + 20)
    tokens = post_json(port, "/tokenize", {"model": model, "prompt": text, "add_special_tokens": False})["tokens"]
    if len(tokens) < length:
        raise RuntimeError("filler too short")
    for cut in [length] + [length + d for d in (-1, 1, -2, 2, -3, 3)]:
        out = post_json(port, "/detokenize", {"model": model, "tokens": tokens[:cut]})["prompt"]
        n = len(post_json(port, "/tokenize", {"model": model, "prompt": out, "add_special_tokens": False})["tokens"])
        if n == length:
            return out
    raise RuntimeError(f"could not make {length} tokens of content")


def chat_tokens(port: int, model: str, messages: list[dict]) -> list[int]:
    return post_json(port, "/tokenize", {"model": model, "messages": messages})["tokens"]


def common_prefix(a: list[int], b: list[int]) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def messages(system: str, question: str) -> list[dict]:
    return [{"role": "system", "content": system}, {"role": "user", "content": question}]


# --- the measurement loop ------------------------------------------------------

def smi() -> str:
    """The GPU as nvidia-smi reports it, or "" where there is none (the laptop's smoke run)."""
    import subprocess
    try:
        return subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total,clocks.sm,clocks.max.sm,"
                               "temperature.gpu,power.draw,power.limit", "--format=csv,noheader"],
                              capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def gpu_ok(gpu: str, label: str) -> bool:
    """`label` is Modal's GPU name. An A100 80 GB must report about 80 GB of memory."""
    name = gpu.split(",")[0] if gpu else ""
    if label == "L4":
        return "L4" in name
    if label == "A100-80GB":
        try:
            mib = int(gpu.split(",")[2].strip().split()[0])
        except (IndexError, ValueError):
            return False
        return "A100" in name and mib >= 79000
    return label == "none"


def engine_settings(port: int) -> dict:
    """The engine's effective scheduler and cache settings, from its own
    /server_info (served with VLLM_SERVER_DEV_MODE=1; only on localhost here)."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    conn.request("GET", "/server_info?config_format=json")
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    if resp.status != 200:
        return {"error": f"/server_info: HTTP {resp.status}"}
    cfg = json.loads(data).get("vllm_config") or {}
    sched, cache = cfg.get("scheduler_config") or {}, cfg.get("cache_config") or {}
    return {"max_num_batched_tokens": sched.get("max_num_batched_tokens"),
            "enable_chunked_prefill": sched.get("enable_chunked_prefill"),
            "max_num_seqs": sched.get("max_num_seqs"), "block_size": cache.get("block_size"),
            "num_gpu_blocks": cache.get("num_gpu_blocks"), "gpu_memory_utilization": cache.get("gpu_memory_utilization")}


def idle(port: int) -> bool:
    c = counters(port)
    return c["vllm:num_requests_running"] == 0 and c["vllm:num_requests_waiting"] == 0


def preflight(port: int, model: str, run: dict, gpu_label: str) -> list[str]:
    """Checks made once the engine is up and before any measured request."""
    problems = []
    if not gpu_ok(run.get("gpu", ""), gpu_label):
        problems.append(f"GPU {run.get('gpu')!r} is not {gpu_label}")
    if not run.get("block_size"):
        problems.append("no block size in vllm:cache_config_info")
    if run.get("max_num_batched_tokens") is None:
        problems.append("max_num_batched_tokens not found in the engine's /server_info")
    if not run.get("attention_backend") and gpu_label != "none":
        problems.append("attention backend not found in the engine log")
    t = chat(port, model, messages("Preflight.", "Say hello."), "preflight")
    r = t.row()
    if r["status"] != 200 or r["ttft_s"] is None:
        problems.append(f"preflight request failed: {r['error']}")
    elif r["cached_tokens"] is None:
        problems.append("the reply carries no cached_tokens")
    elif (r["engine_metrics"] or {}).get("time_to_first_token_ms") is None:
        problems.append("the reply carries no per-request metrics")
    missing = missing_metrics(get_text(port, "/metrics"))  # after a request, which some series need
    if missing:
        problems.append(f"metrics missing from /metrics: {missing}")
    return problems


def run_lengths(port: int, model: str, run: dict, lengths, pairs: int, seed: int, gap_s: float,
                warmups: int = 5) -> None:
    """The requests of section 5.11, appended to run["requests"] as they complete,
    so that a failure keeps what was measured."""
    rng = random.Random(seed)
    for length in lengths:
        def question(k: str) -> str:
            return f"Which room holds the item numbered {rng.randint(10, 9999)}? ({k})"

        def send(system, q, salt, kind, pair, common=None):
            time.sleep(gap_s)
            was_idle = idle(port)
            t = chat(port, model, messages(system, q), salt)
            run["requests"].append({"length": length, "kind": kind, "pair": pair, "salt": salt,
                                    "idle_before": was_idle, "common_prefix": common, **t.row()})

        before, smi_before = counters(port), smi()
        s0 = content_of(port, model, f"{seed}-{length}-warmup", length)
        plan = [("wu", "prime"), ("wu", "hit"), ("wu", "hit"), ("wu-miss-1", "miss"), ("wu-miss-2", "miss")]
        for salt, _ in plan[:warmups]:
            send(s0, question("warm-up"), f"{seed}-{length}-{salt}", "warmup", None)
        for i in range(pairs):
            system = content_of(port, model, f"{seed}-{length}-{i}", length)
            qa, qb = question("a"), question("b")
            salt = f"{seed}-{length}-{i}-k"
            common = common_prefix(chat_tokens(port, model, messages(system, qa)),
                                   chat_tokens(port, model, messages(system, qb)))
            send(system, qa, salt, "prime", i)
            order = ["cold", "warm"]
            rng.shuffle(order)
            for kind in order:
                send(system, qb, salt if kind == "warm" else f"{seed}-{length}-{i}-cold", kind, i, common)
        run["metrics_per_length"][str(length)] = {"before": before, "after": counters(port),
                                                  "requests_sent": min(warmups, 5) + 3 * pairs}
        run["smi_per_length"][str(length)] = {"before": smi_before, "after": smi()}


def smoke_main(argv: list[str] | None = None) -> int:
    """A smoke run of the loop against an engine already reachable on a local port
    (for example the laptop's CPU engine through kubectl port-forward). Not a result."""
    import argparse
    import re
    import sys
    from datetime import datetime, timezone
    from pathlib import Path

    ap = argparse.ArgumentParser(description=smoke_main.__doc__)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--model", default="smollm2-135m")
    ap.add_argument("--lengths", default="64,128")
    ap.add_argument("--pairs", type=int, default=2)
    ap.add_argument("--gap-s", type=float, default=0.1)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent.parent / "runs" / "ttft-smoke")
    a = ap.parse_args(argv)
    text = get_text(a.port, "/metrics")
    info = dict(re.findall(r'(\w+)="([^"]*)"', next(
        (l for l in text.splitlines() if l.startswith("vllm:cache_config_info{")), "")))
    settings = engine_settings(a.port)
    run = {"gpu": smi(), "gpu_label": "none", "block_size": int(info.get("block_size", 0) or 0),
           "engine_settings": settings, "max_num_batched_tokens": settings.get("max_num_batched_tokens"),
           "attention_backend": [], "lengths": [int(x) for x in a.lengths.split(",")],
           "pairs": a.pairs, "requests": [], "metrics_per_length": {}, "smi_per_length": {}}
    run["preflight_problems"] = preflight(a.port, a.model, run, "none")
    if not run["preflight_problems"]:
        run_lengths(a.port, a.model, run, run["lengths"], a.pairs, 0, a.gap_s)
    run["problems"] = run["preflight_problems"] + validity(run, "none")
    run["summary"] = summarize(run)
    a.out.mkdir(parents=True, exist_ok=True)
    path = a.out / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-ttft-smoke.json"
    path.write_text(json.dumps(run, indent=1))
    print(table([run]))
    print(f"problems={run['problems']}\nwrote {path}")
    return 0 if not run["problems"] else 1


# --- statistics ----------------------------------------------------------------

def percentile(values: list[float], q: float) -> float:
    """numpy's default (linear) percentile, q in [0, 100]."""
    xs = sorted(values)
    if not xs:
        raise ValueError("no values")
    pos = (len(xs) - 1) * q / 100
    lo, hi = int(pos), min(int(pos) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def median(values: list[float]) -> float:
    return percentile(values, 50)


def bootstrap_median(values: list[float], resamples: int = 10_000, seed: int = 0) -> tuple[float, float]:
    """95% percentile-bootstrap interval of the median."""
    rng = random.Random(seed)
    meds = sorted(median([rng.choice(values) for _ in values]) for _ in range(resamples))
    return percentile(meds, 2.5), percentile(meds, 97.5)


def summarize(run: dict) -> list[dict]:
    """Per length: the numbers section 5.11 reports, from the timed requests."""
    out = []
    for length in run["lengths"]:
        rs = [r for r in run["requests"] if r["length"] == length and r["kind"] in ("cold", "warm")]
        ok = [r for r in rs if r["ttft_s"] is not None and r.get("prompt_tokens") is not None]
        cold = {r["pair"]: r for r in ok if r["kind"] == "cold"}
        warm = {r["pair"]: r for r in ok if r["kind"] == "warm"}
        pairs = sorted(set(cold) & set(warm))
        c = [cold[p]["ttft_s"] for p in pairs]
        w = [warm[p]["ttft_s"] for p in pairs]
        d = [cold[p]["ttft_s"] - warm[p]["ttft_s"] for p in pairs]
        if not pairs:
            out.append({"length": length, "pairs": 0})
            continue
        lo, hi = bootstrap_median(d)
        uncached_cold = median([cold[p]["prompt_tokens"] - (cold[p]["cached_tokens"] or 0) for p in pairs])
        uncached_warm = median([warm[p]["prompt_tokens"] - (warm[p]["cached_tokens"] or 0) for p in pairs])
        out.append({
            "length": length, "pairs": len(pairs),
            "prompt_tokens": median([cold[p]["prompt_tokens"] for p in pairs]),
            "cold_p10": percentile(c, 10), "cold_p50": median(c), "cold_p90": percentile(c, 90),
            "warm_p10": percentile(w, 10), "warm_p50": median(w), "warm_p90": percentile(w, 90),
            "diff_p50": median(d), "diff_ci95": [lo, hi], "ratio_of_medians": median(c) / median(w),
            "uncached_cold": uncached_cold, "uncached_warm": uncached_warm,
            "prefill_tokens_per_s": (uncached_cold - uncached_warm) / median(d) if median(d) > 0 else None,
            "engine_ttft_ms_cold_p50": _engine_median(cold, pairs, "time_to_first_token_ms"),
            "engine_ttft_ms_warm_p50": _engine_median(warm, pairs, "time_to_first_token_ms"),
            "queue_ms_p50": _median_of([(r.get("engine_metrics") or {}).get("queue_time_ms")
                                        for p in pairs for r in (cold[p], warm[p])]),
            "first_text_later": sum(1 for p in pairs for r in (cold[p], warm[p])
                                    if r["first_text_s"] is None or r["first_text_s"] > r["ttft_s"] + 1e-6),
        })
    return out


def _median_of(values: list) -> float | None:
    vals = [v for v in values if v is not None]
    return median(vals) if vals else None


def _engine_median(by_pair: dict, pairs: list[int], key: str) -> float | None:
    return _median_of([(by_pair[p].get("engine_metrics") or {}).get(key) for p in pairs])


# --- validity ------------------------------------------------------------------

def validity(run: dict, expected_gpu: str) -> list[str]:
    """Every reason the run is not valid (section 5.11, "A valid run")."""
    problems = []
    block = run.get("block_size")
    if not gpu_ok(run.get("gpu") or "", expected_gpu):
        problems.append(f"GPU is {run.get('gpu')!r}, not {expected_gpu}")
    if not block:
        problems.append("block size not recorded")
    for r in run["requests"]:
        tag = f"L={r['length']} pair={r.get('pair')} {r['kind']}"
        if r["status"] != 200 or r["ttft_s"] is None:
            problems.append(f"{tag}: failed ({r.get('error')})")
            continue
        if r.get("usage") is None or r.get("prompt_tokens") is None:
            problems.append(f"{tag}: no usage in the reply")
            continue
        if r["kind"] in ("cold", "warm") and not all(
                (r.get("engine_metrics") or {}).get(k) is not None for k in ("time_to_first_token_ms", "queue_time_ms")):
            problems.append(f"{tag}: no per-request metrics in the reply")
        if r["kind"] == "cold" and r["cached_tokens"] != 0:
            problems.append(f"{tag}: cold request reused {r['cached_tokens']} tokens")
        if r["kind"] == "warm" and block and r["cached_tokens"] != r["common_prefix"] // block * block:
            problems.append(f"{tag}: warm request reused {r['cached_tokens']}, expected "
                            f"{r['common_prefix'] // block * block}")
        if r["kind"] in ("cold", "warm") and not r.get("idle_before"):
            problems.append(f"{tag}: the engine was not idle before it")
    records = run.get("metrics_per_length", {})
    # run_lengths writes a length's counter record after its pairs, so a run
    # can hold every pair of a length and still lack the record the checks
    # below need.
    for length in run["lengths"]:
        if str(length) not in records:
            problems.append(f"L={length}: no engine-counter record")
    for length, m in records.items():
        sent = m["requests_sent"]
        for key in ("vllm:request_success_total", "vllm:time_to_first_token_seconds_count"):
            rose = m["after"][key] - m["before"][key]
            if rose != sent:
                problems.append(f"L={length}: {key} rose by {rose}, {sent} requests were sent")
        if m["after"]["vllm:num_preemptions_total"] != m["before"]["vllm:num_preemptions_total"]:
            problems.append(f"L={length}: preemptions during the length")
    for length in run["lengths"]:
        n = sum(1 for r in run["requests"] if r["length"] == length and r["kind"] == "cold" and r["ttft_s"] is not None)
        if n != run["pairs"]:
            problems.append(f"L={length}: {n} timed pairs, not {run['pairs']}")
    return problems


# --- the table and figures -----------------------------------------------------

def table(runs: list[dict]) -> str:
    """One markdown row per GPU and length; times in milliseconds."""
    cols = ["GPU", "L", "prompt tokens", "pairs", "cold p50 (p10-p90)", "warm p50 (p10-p90)",
            "cold - warm p50 [95% CI]", "cold/warm", "uncached tokens cold / warm", "prefill tokens/s",
            "engine TTFT cold / warm p50", "queue p50", "valid"]
    rows = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for run in runs:
        valid = not run.get("problems")
        for s in run.get("summary", []):
            if not s.get("pairs"):
                continue
            ms = lambda x: f"{x * 1000:.0f}"  # noqa: E731
            eng = (f"{s['engine_ttft_ms_cold_p50']:.0f} / {s['engine_ttft_ms_warm_p50']:.0f}"
                   if s.get("engine_ttft_ms_cold_p50") is not None and s.get("engine_ttft_ms_warm_p50") is not None
                   else "-")
            rows.append("| " + " | ".join(str(v) for v in [
                run["gpu_label"], s["length"], f"{s['prompt_tokens']:.0f}", s["pairs"],
                f"{ms(s['cold_p50'])} ({ms(s['cold_p10'])}-{ms(s['cold_p90'])})",
                f"{ms(s['warm_p50'])} ({ms(s['warm_p10'])}-{ms(s['warm_p90'])})",
                f"{ms(s['diff_p50'])} [{ms(s['diff_ci95'][0])}, {ms(s['diff_ci95'][1])}]",
                f"{s['ratio_of_medians']:.1f}", f"{s['uncached_cold']:.0f} / {s['uncached_warm']:.0f}",
                "-" if s.get("prefill_tokens_per_s") is None else f"{s['prefill_tokens_per_s']:.0f}",
                eng, "-" if s.get("queue_ms_p50") is None else f"{s['queue_ms_p50']:.1f}", valid]) + " |")
    return "\n".join(rows)


def figures(runs: list[dict], out_prefix) -> list[str]:
    """TTFT against L (cold and warm, both GPUs) and TTFT against pair index."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    paths = []
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    for run in runs:
        ls = [s["length"] for s in run["summary"] if s.get("pairs")]
        for kind, style in (("cold", "-o"), ("warm", "--s")):
            ys = [s[f"{kind}_p50"] * 1000 for s in run["summary"] if s.get("pairs")]
            ax.plot(ls, ys, style, label=f"{run['gpu_label']}, {kind}")
    ax.set_xscale("log", base=2)
    ax.set_yscale("log")
    ax.set_xlabel("shared prefix length L (tokens)")
    ax.set_ylabel("time to first token, median (ms)")
    ax.set_title("Prefix cached (warm) vs not cached (cold), one idle engine")
    ax.legend(fontsize=8)
    fig.tight_layout()
    p = f"{out_prefix}-ttft-vs-length.png"
    fig.savefig(p, dpi=150)
    plt.close(fig)
    paths.append(p)

    fig, axes = plt.subplots(len(runs), 1, figsize=(6.4, 2.6 * len(runs)), squeeze=False)
    for ax, run in zip(axes[:, 0], runs):
        for length in run["lengths"]:
            for kind in ("cold", "warm"):
                rs = sorted((r for r in run["requests"] if r["length"] == length and r["kind"] == kind
                             and r["ttft_s"] is not None), key=lambda r: r["pair"])
                ax.plot([r["pair"] for r in rs], [r["ttft_s"] * 1000 for r in rs],
                        "-" if kind == "cold" else ":", linewidth=1, label=f"L={length} {kind}")
        ax.set_yscale("log")
        ax.set_title(f"{run['gpu_label']}: TTFT by pair index", fontsize=9)
        ax.set_xlabel("pair")
        ax.set_ylabel("ms")
    axes[0, 0].legend(fontsize=6, ncol=2)
    fig.tight_layout()
    p = f"{out_prefix}-ttft-by-pair.png"
    fig.savefig(p, dpi=150)
    plt.close(fig)
    paths.append(p)
    return paths


if __name__ == "__main__":
    import sys
    sys.exit(smoke_main())
