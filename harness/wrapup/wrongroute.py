"""Summary of the cost of a wrong route (docs/design.md 5.11; WORKLOG.md 2026-12-08,
"The cost of a wrong route: time to first token, cached and not cached").

The numbers are recomputed from the run files with the functions that made
them when they were reported: harness.ttft.summarize (the per-length medians,
the difference and its bootstrap interval) and harness.ttft.validity (the
checks of a valid run). The report command of WORKLOG printed harness.ttft.table
over the summary and problems stored in the run files; both are compared with
the recomputation here. harness.modal_ttft is not imported, so no Modal object
is built.

Every number is compared with what WORKLOG.md reports (EXPECTED, DERIVED).
A number that differs is left out of the headline and named in `differences`.
Each cited WORKLOG line is found by its text inside ENTRY (common.Worklog) and
cited at WORKLOG.md's commit; a text that is not there exactly once stops the
command (exit 2).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from harness import ttft
from harness.wrapup import common
from harness.wrapup.common import Worklog

EXPERIMENT = "wrong-route"

L4_RUN = "runs/ttft/20261208T010700Z-ttft-L4.json"
A100_RUN = "runs/ttft/20261208T010720Z-ttft-A100-80GB.json"
# The first run of each GPU, stopped at the preflight before any measured
# request (WORKLOG "Failed attempts"); read for their app ids in the billing.
STOPPED_RUNS = ("runs/ttft/20261208T005243Z-ttft-L4.json",
                "runs/ttft/20261208T005539Z-ttft-A100-80GB.json")
# Modal's billing export (`uv run modal billing report --start 2026-12-08
# --end 2026-12-09 --show-resources --json`, WORKLOG's entry, under the cost). It also holds
# other apps of the workspace; only the rows of the run files' app ids are read,
# and no name from it is written.
BILLING = "runs/ttft/billing/20261208-report.json"
RUN_FILES = [L4_RUN, A100_RUN, *STOPPED_RUNS, BILLING]

# The harness commit the runs started after (COMMIT_TEXT); its commit time,
# from `git show -s --format=%cI 5f5df16` (tests/test_wrapup_wrongroute.py checks it).
HARNESS_COMMIT = "5f5df16"
HARNESS_COMMIT_TIME = "2026-12-07T20:02:34-05:00"

# The WORKLOG entry every cited line is in.
ENTRY = "## 2026-12-08 — The cost of a wrong route: time to first token, cached and not cached"
# Headline: GPU label -> (the WORKLOG text of its line, [(length, unit, the value WORKLOG reports)]).
EXPECTED = {
    "L4": ("L4: 104 ms at 512 tokens of prefix, 2.44 s at 8,192", [(512, "ms", "104 ms"), (8192, "s", "2.44 s")]),
    "A100-80GB": ("A100 80 GB: 27 ms at 512, 0.60 s at 8,192", [(512, "ms", "27 ms"), (8192, "s", "0.60 s")]),
}
VALID_TEXT, VALID_REQUESTS = "Both runs valid: 475 requests each, all succeeded.", 475

# Derived numbers: key -> (the value WORKLOG reports, the texts of its lines).
DERIVED = {
    "doubling": ("2.1 to 2.5", ("multiplies that difference by 2.1 to 2.5 on both GPUs",)),
    "a100_share": ("0.24 to 0.29", ("The A100's difference is 0.24 to 0.29 of the L4's",)),
    "engine_gap": ("5 to 28 ms", ("is 5 to 28 ms below the client's median",)),
    "warm_a100_gap_share": ("26 to 47 %", ("it is 26 to 47 % of the time",)),
    "first_text": ("0.19 ms", ("by at most 0.19 ms",)),
    "cost": ("$0.53, $0.68, $0.26, $1.47", ("| L4, valid | $0.53 |", "| A100 80 GB, valid | $0.68 |",
                                            "| The two stopped at the preflight | $0.26 |",
                                            "| **Total** | **$1.47** |")),
}
POWER_TEXT = "at about 280 of 300 W"
COMMIT_TEXT = "The runs started 4.5 minutes after `5f5df16`"
BILLING_TEXT = "The two valid runs' figures were read again from `uv run modal billing report"


def summarize(repo: Path = common.REPO) -> dict:
    """The summary of the wrong-route experiment (common.SHAPE)."""
    paths = common.resolve_run_files(RUN_FILES, repo)
    run_files = [common.run_file_entry(p, repo) for p in paths]
    load = lambda name: json.loads((repo / name).read_text(encoding="utf-8"))  # noqa: E731
    runs = {name: load(name) for name in (L4_RUN, A100_RUN)}
    stopped = [load(name) for name in STOPPED_RUNS]
    billing = load(BILLING)
    worklog = Worklog.read(repo)

    differences: list[str] = []
    summaries = {}
    for name, run in runs.items():
        s = ttft.summarize(run)
        if s != run.get("summary"):
            differences.append(f"{name}: harness.ttft.summarize(run) differs from the summary stored in the "
                               "run file, which the report command printed.")
        summaries[run["gpu_label"]] = {row["length"]: row for row in s}

    headline = []
    for gpu, (quote, lengths) in EXPECTED.items():
        ref = worklog.cite(quote, entry=ENTRY)
        name = L4_RUN if gpu == "L4" else A100_RUN
        source = (f"harness.ttft.summarize(load('{name}')), L={' and '.join(str(L) for L, _, _ in lengths)}: "
                  "diff_p50, diff_ci95")
        cells = []
        for length, unit, expected in lengths:
            row = summaries.get(gpu, {}).get(length)
            got = _fmt(row["diff_p50"], unit) if row and row.get("pairs") else "no timed pairs"
            if got != expected:
                differences.append(f"{ref} reports {expected} for {gpu} at L={length}; harness.ttft.summarize(load("
                                   f"'{name}')) gives {got}. Left out of the headline.")
                continue
            lo, hi = row["diff_ci95"]
            cells.append((length, expected, f"{lo * 1000:,.0f} to {hi * 1000:,.0f} ms", row["pairs"]))
        if not cells:
            continue
        pairs = sorted({c[3] for c in cells})
        headline.append({
            "text": f"{gpu}: median of the per-pair differences in TTFT, a cold request (prefix not cached) minus "
                    "a warm one with the same tokens, at "
                    + " and ".join(f"{c[0]:,}" for c in cells) + " tokens of prefix (95% CIs "
                    + "; ".join(c[2] for c in cells) + f"; {', '.join(map(str, pairs))} pairs each)",
            "value": " → ".join(c[1] for c in cells), "runs": 1, "source": source, "worklog": ref})

    valid_ref = worklog.cite(VALID_TEXT, entry=ENTRY)
    # As harness.modal_ttft.run_on: a run that stopped early ('aborted') is not valid.
    problems = {n: ([f"aborted: {r['aborted']}"] if r.get("aborted") else []) + r.get("preflight_problems", [])
                + ttft.validity(r, r["gpu_label"]) for n, r in runs.items()}
    for n, r in runs.items():
        if problems[n] != r.get("problems"):
            differences.append(f"{n}: harness.ttft.validity(run) differs from the problems stored in the run file.")
    counts = {n: len(r["requests"]) for n, r in runs.items()}
    all_ok = all(rq["status"] == 200 for r in runs.values() for rq in r["requests"])
    valid_source = ("harness.ttft.validity(run, run['gpu_label']), run['preflight_problems'] and run['aborted'] "
                    "on both runs; len(run['requests'])")
    if all(not p for p in problems.values()) and all_ok and set(counts.values()) == {VALID_REQUESTS}:
        headline.append({
            "text": "requests per run, all with status 200; both runs valid by harness.ttft.validity",
            "value": VALID_REQUESTS, "runs": len(runs), "source": valid_source,
            "worklog": valid_ref})
    else:
        n_problems = {n: len(p) for n, p in problems.items()}
        differences.append(f"{valid_ref} reports both runs valid with {VALID_REQUESTS} requests each; "
                           f"{valid_source} gives {n_problems} problems, {counts} requests, all status 200: "
                           f"{all_ok}. Left out of the headline.")

    derived = _derived(runs, summaries, stopped, billing, worklog, differences)
    differences += _other_differences(runs, worklog)

    return {
        "experiment": EXPERIMENT,
        "finding": "On an idle engine, a request routed to a pod without its prefix waits for the prefix's "
                   "prefill: its median TTFT exceeds the cached case's, and the excess grows a little faster "
                   "than linearly with the prefix length (engine only, no gateway in the path)",
        "headline": headline,
        "runs": len(runs),
        "aibrix": [],
        "harness": [],
        "hardware": _hardware(runs),
        "hardware_source": "the run files' gpu (nvidia-smi), cpu, memory_mib, image and model fields",
        "run_files": run_files,
        "command": common.command(EXPERIMENT),
        "differences": differences,
        "derived": derived,
    }


# --- derived numbers ----------------------------------------------------------

def _derived(runs, summaries, stopped, billing, worklog, differences) -> list[dict]:
    out = []

    def add(key, got, text, method):
        expected, quotes = DERIVED[key]
        ref = worklog.cite(*quotes, entry=ENTRY)
        if got != expected:
            differences.append(f"{ref} reports {expected}; {method} gives {got}. Left out of derived.")
            return
        out.append({"text": text.format(expected), "method": method, "worklog": ref})

    rows = {gpu: [s[L] for L in sorted(s) if s[L].get("pairs")] for gpu, s in summaries.items()}
    ratios = [b["diff_p50"] / a["diff_p50"] for gpu_rows in rows.values() for a, b in zip(gpu_rows, gpu_rows[1:])]
    add("doubling", _range(ratios, "{:.1f}"),
        "Each doubling of L multiplies the median per-pair cold-minus-warm TTFT difference by {} on both GPUs",
        "diff_p50 of each length divided by that of the length before, from harness.ttft.summarize, both runs")

    l4, a100 = summaries.get("L4", {}), summaries.get("A100-80GB", {})
    shares = [a100[L]["diff_p50"] / l4[L]["diff_p50"] for L in sorted(set(l4) & set(a100))
              if l4[L].get("pairs") and a100[L].get("pairs")]
    add("a100_share", _range(shares, "{:.2f}"),
        "The A100's median per-pair cold-minus-warm TTFT difference is {} of the L4's at every length",
        "A100 diff_p50 divided by L4 diff_p50 at each length, from harness.ttft.summarize")

    gaps = [s[f"{k}_p50"] * 1000 - s[f"engine_ttft_ms_{k}_p50"]
            for gpu_rows in rows.values() for s in gpu_rows for k in ("cold", "warm")]
    add("engine_gap", _range(gaps, "{:.0f}") + " ms",
        "The client's median TTFT exceeds the engine's own (vLLM per-request metrics) by {}",
        "cold_p50 * 1000 - engine_ttft_ms_cold_p50 and the same for warm, from harness.ttft.summarize, "
        "every GPU and length")
    warm_share = [(s["warm_p50"] * 1000 - s["engine_ttft_ms_warm_p50"]) / (s["warm_p50"] * 1000) * 100
                  for s in rows.get("A100-80GB", [])]
    add("warm_a100_gap_share", _range(warm_share, "{:.0f}") + " %",
        "For warm requests on the A100 that gap is {} of the client's median TTFT",
        "(warm_p50 * 1000 - engine_ttft_ms_warm_p50) / (warm_p50 * 1000), from harness.ttft.summarize, A100 run")

    timed = [rq for r in runs.values() for rq in r["requests"] if rq["kind"] in ("cold", "warm")]
    later = [(rq["first_text_s"] - rq["ttft_s"]) * 1000 for rq in timed
             if rq.get("first_text_s") is not None and rq.get("ttft_s") is not None]
    every = len(later) == len(timed) and all(g > 0 for g in later)
    add("first_text", (f"{max(later):.2f} ms" if later else "no timed request") +
        ("" if every else " (not in every timed request)"),
        f"In every timed request ({len(timed)}) the first chunk with a choice came before the first non-empty "
        "text, by at most {}; TTFT is taken from the first",
        "max of first_text_s - ttft_s over the cold and warm requests of both runs")

    cost = {}
    for row in billing:
        cost[row["object_id"]] = cost.get(row["object_id"], 0.0) + float(row["cost"])
    valid_l4, valid_a100 = (cost.get(runs[n]["app_id"], 0.0) for n in (L4_RUN, A100_RUN))
    stopped_cost = sum(cost.get(r["app_id"], 0.0) for r in stopped)
    stopped_requests = [len(r.get("requests", [])) for r in stopped]
    total = valid_l4 + valid_a100 + stopped_cost
    got = ", ".join(f"${v:.2f}" for v in (valid_l4, valid_a100, stopped_cost, total))
    if stopped_requests != [0, 0]:
        got += f" (stopped runs sent {stopped_requests} requests)"
    add("cost", got,
        "Modal's billed cost (GPU, CPU, memory and network): L4 run, A100 run, the two runs stopped at the "
        "preflight before any request, and the total: {}",
        f"sum of 'cost' over the rows of {BILLING} whose object_id is a run file's app_id, per run")
    return out


def _other_differences(runs, worklog) -> list[str]:
    out = ["No AIBrix commit: the experiment has no gateway (the client runs in the engine's container against "
           "localhost), and neither the run files nor WORKLOG name one."]
    commit_ref = worklog.cite(COMMIT_TEXT, entry=ENTRY)
    if any("harness" in r for r in runs.values()):
        out.append("A run file has a 'harness' key, but this summary does not read it.")
    else:
        commit_time = datetime.fromisoformat(HARNESS_COMMIT_TIME)
        after = ", ".join(f"{_mmss(datetime.fromisoformat(r['started_utc']) - commit_time)} ({r['gpu_label']})"
                          for r in runs.values())
        out.append(f"Harness commit not recorded in the run files (no 'harness' key), as {commit_ref} "
                   f"says. It says the runs started 4.5 minutes after {HARNESS_COMMIT}; the run files' started_utc "
                   f"and the commit's time give {after}.")
    power_ref = worklog.cite(POWER_TEXT, entry=ENTRY)
    readings = [(float(v.split(",")[6].strip().split()[0]), when, L)
                for L, m in runs[A100_RUN]["smi_per_length"].items() for when, v in m.items()]
    limit = float(runs[A100_RUN]["gpu"].split(",")[7].strip().split()[0])
    low = [x for x in readings if x[0] < limit / 2]
    rest = [x[0] for x in readings if x[0] >= limit / 2]
    text = (f"{power_ref} says the A100 ran 'at about 280 of 300 W'. Its nvidia-smi power readings "
            f"(before and after each length) are {min(rest):.0f} to {max(rest):.0f} W")
    if low:
        text += ", except " + ", ".join(f"{p:.2f} W ({when} L={L})" for p, when, L in low)
    out.append(text + ".")
    out.append("The costs are not in the run files: they come from Modal's billing export "
               f"{BILLING} ({worklog.cite(BILLING_TEXT, entry=ENTRY)}).")
    return out


def _hardware(runs) -> str:
    parts = []
    for r in runs.values():
        f = [x.strip() for x in r["gpu"].split(",")]
        parts.append(f"{f[0]} (driver {f[1]}, {f[2]}, power limit {f[7]})")
    r = runs[L4_RUN]
    return (f"{' and '.join(parts)}, one engine per Modal container ({r['cpu']} CPU and {r['memory_mib']} MiB "
            f"requested); {r['image'].split('@')[0]}, {r['model']}; no gateway")


# --- helpers ------------------------------------------------------------------

def _fmt(seconds: float, unit: str) -> str:
    return f"{seconds * 1000:.0f} ms" if unit == "ms" else f"{seconds:.2f} s"


def _range(values: list[float], fmt: str) -> str:
    return f"{fmt.format(min(values))} to {fmt.format(max(values))}" if values else "no values"


def _mmss(delta) -> str:
    s = round(delta.total_seconds())
    return f"{s // 60} min {s % 60} s"
