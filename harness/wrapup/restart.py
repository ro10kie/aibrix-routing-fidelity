"""Summary of the restart experiments: the restart window, and the cluster
verification of its fix (docs/design.md 5.6 to 5.8; 5.21 RD-B (a)).

Three parts, each read from its run files under runs/ with the harness
functions that made the numbers when they were reported:

- 2026-12-01, sequential in-place restarts (harness.scenario restart_container,
  blend off): harness.summarize.sequential_row, which calls
  harness.compare.compare_run.
- 2026-12-01, concurrent burst after a restart (K = 12, blend off): these files
  have no summary row, so harness.summarize cannot table them; the counts come
  from harness.compare.compare_run, harness.scenario.publisher_resets and
  harness.scenario.window_summary, called on the stored rows as
  harness.scenario calls them.
- 2026-12-06, arms B (base 1ec8682d) and H (fix c0aa8a82) of the verification:
  the verification rows written at run time (harness.verify.verification),
  read by harness.summarize.load and tabled by harness.summarize.verify_row.

Each headline number is compared with the value WORKLOG.md reports. The line
is found by its text (common.Worklog; WORKLOG.md grows at the top, so line
numbers move) and cited at WORKLOG.md's commit; a line that is not there
exactly once stops the summary. A number that differs from WORKLOG.md is left
out of the headline and its difference is recorded.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from harness import summarize as hsum
from harness.compare import compare_run
from harness.scenario import fresh_check, publisher_resets, window_summary
from harness.wrapup import common
from harness.wrapup.common import Stop, Worklog

EXPERIMENT = "restart"

SEQUENTIAL = [
    "runs/20261201T154917Z-scenario-restart_container.jsonl",
    "runs/20261201T155048Z-scenario-restart_container.jsonl",
    "runs/20261201T155205Z-scenario-restart_container.jsonl",
]
BURST = [
    "runs/20261201T223415Z-scenario-burst.jsonl",
    "runs/20261201T223602Z-scenario-burst.jsonl",
    "runs/20261201T223755Z-scenario-burst.jsonl",
]
# Arm name -> (its directory, the gateway image tag its runs must record).
ARMS = {
    "B": ("runs/arm-b2", "1ec8682d404deaf47f2b4b336824fcbc775cf619"),
    "H": ("runs/arm-h2", "c0aa8a82577beba12ca0d7031c883a85d8244ccf"),
}
RUN_FILES = SEQUENTIAL + BURST + [p for d, _ in ARMS.values() for p in (f"{d}/arm.jsonl", f"{d}/2026*.jsonl")]

# The lines of WORKLOG.md each number is checked against, by their text.
WL_SEQUENTIAL = "| `restart_container` | 0, 1, 2 | 3 | 1 per run | 0 | 15 per run |"
WL_BURST = {0: "| 0 | 6 | 6 | 6 | 6 | 1.7 s |", 1: "| 1 | 6 | 6 | 6 | 6 | 1.8 s |",
            2: "| 2 | 6 | 6 | 6 | 6 | 2.8 s |"}
WL_VALID = "- All 48 runs are valid, with no problem recorded; none was repeated."
WL_H_VERDICT = "  - no stale request in any run, and no stale score above 0;"
WL_B_VERDICT = "- V1 to V6, `B`: at least one stale request and the `B` pattern in every run."
WL_ZERO_SCORES = "the 83 of 83 zero-score readings behind the 0/0 cells"
WL_HARDWARE_1201 = ("- Runs on the local cluster (AIBrix `5eb34877ee63`; two vLLM 0.34.0 CPU engines, "
                    "`SmolLM2-135M-Instruct`; Docker Desktop VM 9.7 GiB, 10 CPUs).")
WL_HARDWARE_ARMS = ("  - the same kind cluster (one node; two vLLM 0.34.0 CPU engines, `smollm2-135m`; no GPU) "
                    "and the same gateway images;")
WL_ROUTED_1201 = "  - 15:50:12.588: the request was routed to it"
WL_NO_REQUEST = "In nine runs, one restarted pod got no request after its restart"

# The values WORKLOG.md reports at those lines.
EXPECTED_SEQUENTIAL = "match=15 over=1 under=0 skip=0"
EXPECTED_BURST = {0: ((6, 6, 6, 6), 1.7), 1: ((6, 6, 6, 6), 1.8), 2: ((6, 6, 6, 6), 2.8)}
EXPECTED_VALID = 48
EXPECTED_STALE = "18 of 18 vs 0 of 18"
EXPECTED_ZERO_SCORES = "83 of 83"
EXPECTED_NO_REQUEST = 9

HARDWARE = ("local kind cluster, one node, in a Docker Desktop VM with 9.7 GiB and 10 CPUs; "
            "two vLLM 0.34.0 CPU engines serving SmolLM2-135M-Instruct; no GPU")


# --- the three parts, computed on loaded run files (harness.summarize.load) --

def sequential_counts(runs: list[dict]) -> list[str]:
    """The counts cell of harness.summarize's row of each sequential run of
    2026-12-01 (harness.compare.compare_run). A run whose warm phase was not
    all match shows as a failed check there (harness.compare.warm_not_match)."""
    return [hsum.sequential_row(d)[hsum.SEQUENTIAL_HEAD.index("counts")] for d in runs]


def burst_numbers(d: dict) -> dict:
    """One 2026-12-01 burst run, as harness.scenario's burst run counts it."""
    run, fault, rows = d["run"], d["fault"], d["rows"]
    records = [r for r in rows if r.get("type") == "request"]
    results, _ = compare_run(rows)
    year = int(run["started_utc"][:4])
    resets = [t for t in publisher_resets(fault["gateway_log"], fault["pod"], year)
              if datetime.fromisoformat(t) > datetime.fromisoformat(fault["injected_utc"])]
    victim, held = fault["pod"], fault["victim_prefixes"]
    s = window_summary(results, records, "burst", victim, victim, held, resets[0] if resets else None)
    burst = [r for r in records if r["phase"] == "burst"]
    warm = [r for r in records if r["phase"] == "warm"]
    sent = min((r["sent_utc"] for r in burst), key=datetime.fromisoformat)
    reset_after_sent = None
    if resets:
        reset_after_sent = (datetime.fromisoformat(resets[0]) - datetime.fromisoformat(sent)).total_seconds()
    return {
        "seed": run["args"]["seed"],
        "checks_ok": (d.get("checks") or {}).get("ok"),
        # The fresh-prefix check of today's burst rule (harness.scenario: checks.ok needs no stale
        # prefix), applied to the stored warm records; the stored checks row may predate it.
        "fresh_checked": "stale_prefixes" in (d.get("checks") or {}),
        "stale_prefixes": len(fresh_check(warm)),
        "prefixes": len({r["prefix_id"] for r in warm}),
        "has_summary_row": d.get("summary") is not None,
        "summarize_cell": hsum.window_row(d)[hsum.WINDOW_HEAD.index("victim held")],
        "numbers": (len(held), s["counts"].get("match", 0), s["counts"].get("over", 0), s["over_on_victim"]),
        "reset_after_sent_s": reset_after_sent,
    }


def arm_numbers(runs: list[dict], arm_rows: list[dict]) -> dict:
    """One arm of the verification: its validity, images, stale requests and stale scores."""
    files = {d["file"] for d in runs}
    keys = [(r.get("label"), r.get("seed")) for r in arm_rows]
    restarted = [d["verification"] for d in runs if d.get("verification") and d["verification"].get("stale")]
    scored = [d["verification"]["stale_scores"] for d in runs
              if d.get("verification") and d["verification"].get("stale_scores") is not None]
    images = sorted({_image_tag(d["run"]) for d in runs})
    return {
        "runs": len(runs),
        "valid": sum(1 for d in runs if (d.get("verification") or {}).get("valid")),
        "arm_rows_valid": sum(1 for r in arm_rows if r.get("valid") and r.get("exit") == 0),
        "arm_rows_match_files": len(arm_rows) == len(runs) and {r.get("file") for r in arm_rows} == files,
        "repeated": len(keys) - len(set(keys)),
        "images": images,
        "aibrix_commit_not_image": sum(1 for d in runs if d["run"].get("aibrix_commit") != _image_tag(d["run"])),
        "aibrix_commits": sorted({d["run"].get("aibrix_commit") or "" for d in runs}),
        "harness": sorted({json.dumps(d["run"].get("harness"), sort_keys=True) for d in runs}),
        "restarted_runs": len(restarted),
        "stale_runs": sum(1 for v in restarted if v["stale"]["stale"] > 0),
        "scored_runs": len(scored),
        "score_readings": sum(len(s) for s in scored),
        "zero_scores": sum(1 for s in scored for x in s if x["score"] == 0),
        # Runs that restart an engine where a restarted pod got no request after
        # its restart: harness.summarize marks its log pattern "(no request routed to it)".
        "no_request_runs": sum(1 for d in runs if (d.get("verification") or {}).get("stale")
                               and "no request routed to it" in hsum.verify_row(d)[-1]),
        # Runs where no request reached any restarted pod after its restart: their count is 0 of 0.
        "no_routed_runs": sum(1 for v in restarted if v["stale"]["routed"] == 0),
        # Restarted pods that got no request and have no stale-score reading either: for them
        # the log pattern is the only evidence.
        "unscored_no_request_pods": sum(
            1 for v in restarted for pod, pat in (v.get("patterns") or {}).items()
            if "no request routed to it" in hsum._pattern(pat)
            and not any(x.get("pod") == pod for x in v.get("stale_scores") or [])),
    }


def _image_tag(run: dict) -> str:
    """The commit in the gateway image tag a run recorded (gateway_config.image), or ''."""
    image = (run.get("gateway_config") or {}).get("image") or ""
    name = image.rsplit("/", 1)[-1]
    return name.rsplit(":", 1)[-1] if ":" in name else ""


def verify_table(runs: list[dict]) -> str:
    """The verification table harness.summarize prints for these runs."""
    return hsum.table(hsum.VERIFY_HEAD, [hsum.verify_row(d) for d in runs])


# --- the summary ---------------------------------------------------------------

def build(seq: list[dict], bursts: list[dict], arms: dict[str, tuple[list[dict], list[dict]]],
          worklog: Worklog, run_files: list[dict]) -> dict:
    """The summary's data from the loaded run files. Every value is checked
    against what WORKLOG.md reports; one that differs goes to `differences`."""
    headline, derived, differences = [], [], []
    # The AIBrix of the 2026-12-01 runs (see the provenance below), named in their headlines.
    seq_runs = [d["run"] for d in seq + bursts]
    early = sorted({r.get("aibrix_commit") or "" for r in seq_runs})
    early_image = sorted({_image_tag(r) for r in seq_runs})
    early_ok = early_image == [""] and len(early) == 1 and bool(early[0])
    at = f"AIBrix `{early[0][:12]}`, " if early_ok else ""

    # 1. Sequential restarts, 2026-12-01.
    counts = sequential_counts(seq)
    ref = worklog.cite(WL_SEQUENTIAL)
    if len(seq) == 3 and all(c == EXPECTED_SEQUENTIAL for c in counts):
        headline.append({
            "text": f"over-estimate after each in-place restart ({at}sequential requests, blend off); "
                    "15 match, 0 under, in every run",
            "value": 1, "runs": len(seq),
            "source": "harness.summarize.sequential_row(harness.summarize.load(f)) for the 3 restart_container "
                      "run files of 2026-12-01 (harness.compare.compare_run)",
            "worklog": ref})
    else:
        differences.append(f"Sequential restarts ({ref}): WORKLOG.md reports '{EXPECTED_SEQUENTIAL}' in each of "
                           f"3 runs; harness.summarize.sequential_row gives {counts} over {len(seq)} runs. "
                           "Left out of the headline.")

    # 2. Concurrent burst after a restart, 2026-12-01.
    b = [burst_numbers(d) for d in bursts]
    ref = worklog.cite(WL_BURST[0], WL_BURST[2])
    got = {x["seed"]: x["numbers"] for x in b}
    want = {seed: numbers for seed, (numbers, _) in EXPECTED_BURST.items()}
    if got == want and all(x["checks_ok"] for x in b):
        unchecked = [x for x in b if not x["fresh_checked"]]
        stale = [x for x in unchecked if x["stale_prefixes"]]
        fresh = ""
        if stale:
            counts = [str(x["stale_prefixes"]) for x in stale]
            counts = counts[0] if len(counts) == 1 else ", ".join(counts[:-1]) + " and " + counts[-1]
            prefixes = " or ".join(str(n) for n in sorted({x["prefixes"] for x in stale}))
            runs = f"These {len(b)} runs" if len(unchecked) == len(b) else f"{len(unchecked)} of these runs"
            within = "In them" if len(stale) == len(unchecked) else f"In {len(stale)} of them"
            those = "them" if len(stale) == len(unchecked) else f"those {len(stale)}"
            fresh = (f". {runs} predate the fresh-prefix check (harness.scenario.fresh_check): their checks rows "
                     f"hold no stale_prefixes. {within} the first warm request of {counts} of the {prefixes} "
                     "prefixes already reused cached blocks (cached_tokens not 0), left in the engines' caches before "
                     "the run, so the warm phase did not place those prefixes by itself, and today's burst rule, "
                     f"which counts a run only if no prefix is stale, would count none of {those}. The counts are as "
                     "the stored rows give them")
        headline.append({
            "text": f"requests for a prefix the restarted engine held were over-estimated on it, in a concurrent "
                    f"burst after an in-place restart ({at}K = 12, blend off), in every run{fresh}",
            "value": "6 of 6", "runs": len(b),
            "source": "harness.compare.compare_run, harness.scenario.publisher_resets and "
                      "harness.scenario.window_summary on the 3 burst run files of 2026-12-01"
                      + ("; harness.scenario.fresh_check on their warm records" if fresh else ""),
            "worklog": ref})
    else:
        differences.append(f"Concurrent burst ({ref}): WORKLOG.md reports (victim held, match, over, over on "
                           f"victim) {want}; the run files give {got}, consistency checks "
                           f"{[x['checks_ok'] for x in b]}. Left out of the headline.")
    delays = {x["seed"]: x["reset_after_sent_s"] for x in b}
    rounded = {seed: None if v is None else round(v, 1) for seed, v in delays.items()}
    want_delays = {seed: delay for seed, (_, delay) in EXPECTED_BURST.items()}
    if rounded == want_delays:
        derived.append({
            "text": "In the 3 burst runs the gateway's publisher reset came 1.7, 1.8 and 2.8 s after the burst "
                    "was sent (seeds 0, 1, 2)",
            "method": "the first 'KV event publisher ... restarted' time after fault.injected_utc in "
                      "fault.gateway_log (harness.scenario.publisher_resets; the gateway's clock) minus the "
                      "earliest sent_utc of the burst requests (the laptop's clock), rounded to 0.1 s; these "
                      "files record no clock skew",
            "worklog": ref})
    else:
        differences.append(f"Burst reset delays ({ref}): WORKLOG.md reports {want_delays} s; the run files "
                           f"give {rounded} s. Left out.")
    if not any(x["has_summary_row"] for x in b):
        cells = sorted({x["summarize_cell"] for x in b})
        differences.append("The 2026-12-01 burst files have no summary row, so harness.summarize prints "
                           f"{' / '.join(repr(c) for c in cells)} with empty cells for them. Their numbers here come from "
                           "harness.compare.compare_run, harness.scenario.publisher_resets and "
                           "harness.scenario.window_summary, called on the stored rows as harness.scenario "
                           "calls them.")
    if not any(rec.get("logged_utc") for d in seq[:1] for r in d["rows"] if r.get("type") == "request"
               for rec in r.get("gateway") or []):
        differences.append(f"{worklog.cite(WL_ROUTED_1201)} gives 15:50:12.588 as the time the first request "
                           "after the restart (seed 0) was routed; the run file does not hold it, because its "
                           "gateway records carry no time.")

    # 3. Arms B and H, 2026-12-06.
    a = {name: arm_numbers(runs, rows) for name, (runs, rows) in arms.items()}
    valid = sum(x["valid"] for x in a.values())
    arms_ok = (valid == EXPECTED_VALID and all(x["runs"] == 24 and x["arm_rows_valid"] == 24
                                               and x["arm_rows_match_files"] and not x["repeated"]
                                               for x in a.values()))
    ref_valid = worklog.cite(WL_VALID)
    if not arms_ok:
        differences.append(f"Validity of the arms ({ref_valid}): WORKLOG.md reports 48 valid runs, none repeated; "
                           f"the run files give " + "; ".join(
                               f"{n}: {x['valid']} of {x['runs']} valid, arm.jsonl {x['arm_rows_valid']} valid, "
                               f"{x['repeated']} repeated" for n, x in a.items())
                           + ". The arms' numbers are left out of the headline.")
    for name, (_, tag) in ARMS.items():
        if a[name]["images"] != [tag]:
            arms_ok = False
            differences.append(f"Arm {name}: its runs record gateway images {a[name]['images']}, "
                               f"not only {tag}. The arms' numbers are left out of the headline.")

    stale = f"{a['B']['stale_runs']} of {a['B']['restarted_runs']} vs {a['H']['stale_runs']} of {a['H']['restarted_runs']}"
    ref = worklog.cite(WL_H_VERDICT, WL_B_VERDICT)
    table_ref = worklog.block(verify_table(arms["B"][0] + arms["H"][0]))
    if table_ref is None:
        differences.append("The verification table harness.summarize prints over runs/arm-b2 and runs/arm-h2 is "
                           "not in WORKLOG.md as printed.")
    # The fix's runs where a restarted pod got no request: there the evidence is the
    # log pattern and the stale scores, as WL_NO_REQUEST says.
    no_request = a["H"]["no_request_runs"]
    ref_no_request = worklog.cite(WL_NO_REQUEST)
    caveat = ""
    if no_request == EXPECTED_NO_REQUEST:
        h = a["H"]
        caveat = (f". Under the fix, no request reached a restarted pod in {h['no_routed_runs']} of the "
                  f"{h['restarted_runs']} runs, so their 0 is 0 of 0; in {no_request} runs a restarted pod got no "
                  "request, and there the evidence is the log pattern and the stale scores")
        if n := h["unscored_no_request_pods"]:
            caveat += (f", except for {n} such pod{'s' if n != 1 else ''} with no stale-score reading, where it "
                       "is the log pattern alone")
    else:
        differences.append(f"Runs of the fix where a restarted pod got no request ({ref_no_request}): WORKLOG.md "
                           f"reports {EXPECTED_NO_REQUEST}; harness.summarize.verify_row marks {no_request}. "
                           "Left out of the headline.")
    if arms_ok and stale == EXPECTED_STALE:
        headline.append({
            "text": f"runs that restart an engine with a request routed on stale entries, base "
                    f"`{ARMS['B'][1][:12]}` against the fix `{ARMS['H'][1][:12]}` (48 runs valid{caveat})",
            "value": stale, "runs": a["B"]["restarted_runs"] + a["H"]["restarted_runs"],
            "source": "the verification rows of runs/arm-b2 and runs/arm-h2 (harness.verify.verification, written "
                      "at run time), read by harness.summarize.load and tabled by harness.summarize.verify_row"
                      + (f"; the table equals {table_ref}" if table_ref else ""),
            "worklog": worklog.ref(*(worklog.line(x) for x in (WL_H_VERDICT, WL_B_VERDICT)
                                     + ((WL_NO_REQUEST,) if caveat else ())))})
    elif arms_ok:
        differences.append(f"Stale requests ({ref}): WORKLOG.md reports {EXPECTED_STALE} (B vs H, runs that "
                           f"restart an engine); the verification rows give {stale}. Left out of the headline.")
    zero = f"{a['H']['zero_scores']} of {a['H']['score_readings']}"
    ref = worklog.cite(WL_ZERO_SCORES)
    if arms_ok and zero == EXPECTED_ZERO_SCORES and a["H"]["zero_scores"] == a["H"]["score_readings"]:
        headline.append({
            "text": "stale-score readings of restarted pods were 0 under the fix",
            "value": zero, "runs": a["H"]["scored_runs"],
            "source": "stale_scores of the verification rows of runs/arm-h2 (harness.verify.verification), "
                      "read by harness.summarize.load",
            "worklog": ref})
    elif arms_ok:
        differences.append(f"Stale scores under the fix ({ref}): WORKLOG.md reports {EXPECTED_ZERO_SCORES} at 0; "
                           f"the verification rows give {zero}. Left out of the headline.")

    # Provenance: the gateway that ran, the harness, the hardware.
    aibrix = []
    if early_ok:
        aibrix.append(early[0])
        differences.append(f"The 2026-12-01 run rows record no gateway image. The AIBrix listed for them, "
                           f"{early[0][:12]}, is their aibrix_commit (the HEAD of the local AIBrix checkout), "
                           f"which {worklog.cite(WL_HARDWARE_1201)} names as the AIBrix of these runs.")
    else:
        differences.append(f"The 2026-12-01 run rows record aibrix_commit {early} and gateway images "
                           f"{early_image}; no AIBrix commit is listed for them.")
    for name, (directory, tag) in ARMS.items():
        if a[name]["images"] == [tag]:
            aibrix.append(tag)
        if n := a[name]["aibrix_commit_not_image"]:
            differences.append(f"In {directory}, {n} of {a[name]['runs']} run rows record aibrix_commit "
                               f"{', '.join(c[:12] for c in a[name]['aibrix_commits'])} (the HEAD of the local "
                               f"AIBrix checkout) while their gateway image is {tag[:12]}; the commit listed is "
                               f"the gateway image's.")
    harness_records = sorted({h for x in a.values() for h in x["harness"]})
    harness = []
    if len(harness_records) == 1 and (h := json.loads(harness_records[0])) and h.get("changed") is False:
        harness.append(h["commit"])
    else:
        differences.append(f"The arms' run rows record harness {harness_records}, not one unchanged commit.")
    if not any(r.get("harness") for r in seq_runs):
        differences.append("Only the arm-b2 and arm-h2 run rows record a harness commit; the 2026-12-01 rows "
                           "record none.")
    ref_hw = (f"{worklog.cite(WL_HARDWARE_1201)} (the 2026-12-01 runs, and the VM's size) and "
              f"{worklog.cite(WL_HARDWARE_ARMS)} (the arms: the same kind cluster; that entry does not restate "
              "the VM's size)")
    differences.append(f"No run file records the hardware; it is taken from {ref_hw}.")

    return {
        "experiment": EXPERIMENT,
        "finding": "An engine restarted inside its pod keeps its old index entries until its first event batch, "
                   "and the gateway routes on them; the fix (#3774) removes the window",
        "headline": headline,
        "runs": len(seq) + len(bursts) + sum(x["runs"] for x in a.values()),
        "aibrix": aibrix,
        "harness": harness,
        "hardware": HARDWARE,
        "hardware_source": f"{ref_hw}; not in the run files",
        "run_files": run_files,
        "command": common.command(EXPERIMENT),
        "differences": differences,
        "derived": derived,
    }


def summarize(repo: Path = common.REPO) -> dict:
    paths = common.resolve_run_files(RUN_FILES, repo)
    by_name = {p.relative_to(repo).as_posix(): p for p in paths}
    seq = [hsum.load(by_name[f]) for f in SEQUENTIAL]
    bursts = [hsum.load(by_name[f]) for f in BURST]
    arms = {}
    for name, (directory, _) in ARMS.items():
        runs = [hsum.load(p) for n, p in by_name.items() if n.startswith(f"{directory}/2026")]
        arm_rows = [json.loads(line) for line in by_name[f"{directory}/arm.jsonl"].read_text().splitlines()
                    if line.strip()]
        arms[name] = (runs, arm_rows)
    worklog = Worklog.read(repo)
    return build(seq, bursts, arms, worklog, [common.run_file_entry(p, repo) for p in paths])
