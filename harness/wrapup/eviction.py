"""The summary of the eviction experiment (docs/design.md 5.10): scenarios
`evict` and `evict-reset`, seeds 0, 1 and 2 of each, on the local kind
cluster on 2026-12-07 (WORKLOG.md, 2026-12-07, "Eviction results").

    uv run python -m harness.wrapup summary eviction

The numbers are recomputed from the run files under runs/evict/ by the
harness functions that made them: harness.evictcheck.result, .validity and
.oracle_mismatches, and harness.evict.table. The two reset fields of
harness.evict.Runner.checks (first probe to the victim, AllBlocksCleared
sequences) are recomputed with that method's own expressions, because the
method needs a live cluster. A headline number enters the summary only if it
equals what WORKLOG.md reports; otherwise the difference is recorded and the
number left out. The stale time after a reset is arithmetic on stored fields
that no harness function prints, so it is a derived number. WORKLOG lines are
found by their text inside the entry (common.Worklog) and cited at
WORKLOG.md's commit.

Run files are read, never written.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from harness import evict, evictcheck
from harness.wrapup import common
from harness.wrapup.common import REPO, Stop, Worklog

EXPERIMENT = "eviction"

_RUNS = ["20261207T214922Z-evict", "20261207T215131Z-evict", "20261207T215347Z-evict",
         "20261207T215616Z-evict-reset", "20261207T215817Z-evict-reset", "20261207T220004Z-evict-reset"]
# Each run file with the gateway log written next to it, then the index of the six runs.
RUN_FILES = [f"runs/evict/{r}{ext}" for r in _RUNS for ext in (".jsonl", ".gateway.log")] + ["runs/evict/runs.jsonl"]

# What WORKLOG.md reports: each line is found by its text inside ENTRY, so the
# entries added above it do not move what is cited.
ENTRY = "## 2026-12-07 — Eviction results: the view stays correct; a reset gives one stale route"
A_SETUP = "AIBrix `1d3b1b00`; gateway image ID `1e0e4450bb2a`"
A_ENGINES = "Two vLLM 0.34.0 CPU engines of `cluster/vllm-evict` (SmolLM2-135M-Instruct, 64 KV blocks of 128 tokens)"
A_VM = "kind `v1.32.0`, one node, Docker Desktop VM (9.7 GiB, 10 CPUs)"
A_EVICT = "*Eviction.* In 24 of 24 probes"
A_RESET = "*Reset.* In each run exactly one probe diverged"
A_ORACLE = "On every request of the six runs"
A_OTHER = "In all three divergent probes the other pod held nothing"
A_STALE = "10.1 to 11.6 s, with no request to that pod in between"
A_TABLE_FIRST = "| file | kind | seed | valid | victim | victim prefixes |"
A_TABLE_LAST = "| 20261207T220004Z-evict-reset.jsonl | evict-reset | 2 |"
WORKLOG_ANCHORS = (A_SETUP, A_ENGINES, A_VM, A_EVICT, A_RESET, A_ORACLE, A_OTHER, A_STALE,
                   A_TABLE_FIRST, A_TABLE_LAST)
EXPECTED = {
    "evict_match": ("24 of 24", A_EVICT),
    "evict_misroute_lag": ("0 mis-routes, 0 lag", A_EVICT),
    "reset_runs": ("3 of 3", A_RESET),
    "reset_other_match": ("21 of 24", A_RESET),
    "stale_range": ("10.1 to 11.6 s", A_STALE),
}
HARDWARE = ("Local kind v1.32.0 cluster, one node, in a Docker Desktop VM (9.7 GiB, 10 CPUs); two vLLM 0.34.0 "
            "CPU engines (SmolLM2-135M-Instruct, 64 KV blocks of 128 tokens); no GPU")
FINDING = ("Eviction leaves the gateway's view correct; a prefix-cache reset of an awake, idle engine "
           "leaves one stale over-estimate per reset")
RESULT_CALL = "harness.evictcheck.result(run, records, subs, gateway_log_lines, block_size, pods)"


# --- reading the run files ---------------------------------------------------

def _log_lines(path: Path) -> list[str]:
    """The gateway log as harness.evict wrote it: "\\n".join(lines) + "\\n"."""
    lines = path.read_text().split("\n")
    return lines[:-1] if lines and lines[-1] == "" else lines


def run_facts(jsonl: Path) -> dict:
    """What the summary needs from one run file and its gateway log, recomputed
    by the harness functions; pod names and addresses are not kept."""
    rows = [json.loads(line) for line in jsonl.read_text().splitlines()]
    run = next(r for r in rows if r["type"] == "run")
    records = [r for r in rows if r["type"] == "request"]
    subs = [r for r in rows if r["type"] == "subscriber"]
    stored = next((r for r in rows if r["type"] == "evict_result"), None)
    ver = next((r for r in rows if r["type"] == "verification"), {})
    lines = _log_lines(jsonl.with_suffix(".gateway.log"))
    pods = [e["name"] for e in run["engines"]]
    bs = run["block_size"]
    victim = run["victim"]

    result = evictcheck.result(run, records, subs, lines, bs, pods)
    if run["kind"] == "evict-reset":  # the expressions of harness.evict.Runner.checks
        victim_sub = next(s for s in subs if s["pod"] == victim)
        result["all_blocks_cleared_seqs"] = [b["seq"] for b in victim_sub["batches"]
                                             if any(e["type"] == "AllBlocksCleared" for e in b["events"])]
        result["first_probe_to_victim"] = next((r["index"] for r in records if r["phase"] == "probe"
                                                and r["served_by"] == victim), None)
    problems_now = evictcheck.validity(run, records, subs, lines, ver.get("snapshot_end") or {}, bs, pods)
    gw = run.get("gateway_config") or {}
    facts = {
        "file": jsonl.name, "kind": run["kind"], "seed": run["args"]["seed"],
        "valid_stored": bool(ver.get("valid")), "problems_stored": len(ver.get("problems") or []),
        "problems_now": len(problems_now),
        "result_equal": stored is not None and json.loads(json.dumps(result)) == stored,
        "counts": json.loads(json.dumps(result["counts"])),
        "n_probes": sum(1 for r in records if r.get("phase") == "probe"),
        "oracle_mismatches": len(evictcheck.oracle_mismatches(records, bs)),
        "pinned_commit": run.get("pinned_commit"), "aibrix_commit": run.get("aibrix_commit"),
        "harness_commit": (run.get("harness") or {}).get("commit"),
        "image": gw.get("image"),
        "image_digest": (gw.get("image_id") or "").rsplit("@", 1)[-1].removeprefix("sha256:")[:12],
        "gateway_problems": len(run.get("gateway_problems") or []),
    }
    if run["kind"] == "evict-reset":
        diverging = [p for p in result["probes"] if "unclassified" not in p and p["kind"] != "match"]
        facts["diverging"] = [{"kind": p["kind"], "index": p["index"], "to_victim": p["target_pod"] == victim,
                               "E": p["E"], "other_G": max(v for q, v in p["G"].items() if q != victim),
                               "other_H": max(v for q, v in p["H"].items() if q != victim)}
                              for p in diverging]
        facts["first_probe_to_victim"] = result["first_probe_to_victim"]
        first = next(r for r in records if r["phase"] == "probe" and r["served_by"] == victim)
        t_reset = datetime.fromisoformat(run["reset_utc"])
        t_first = datetime.fromisoformat(first["sent_utc"])
        facts["stale_s"] = (t_first - t_reset).total_seconds()
        facts["victim_requests_between"] = sum(
            1 for r in records if r.get("served_by") == victim
            and t_reset < datetime.fromisoformat(r["sent_utc"]) < t_first)
    return facts


def index_problems(index_path: Path, jsonl_names: list[str]) -> list[str]:
    """runs/evict/runs.jsonl lists exactly the summary's runs, each valid."""
    rows = [json.loads(line) for line in index_path.read_text().splitlines() if line.strip()]
    p = []
    if sorted(r.get("file") for r in rows) != sorted(jsonl_names):
        p.append("runs/evict/runs.jsonl does not list exactly the six run files")
    if any(str(r.get("valid")) != "True" for r in rows):
        p.append("runs/evict/runs.jsonl marks a run not valid")
    return p


def worklog_problems(wl: Worklog) -> list[str]:
    """Each text the summary cites is on exactly one line of the entry."""
    out = []
    for anchor in WORKLOG_ANCHORS:
        try:
            wl.line(anchor, ENTRY)
        except Stop as e:
            out.append(str(e))
    return out


# --- the summary ---------------------------------------------------------------

def _sum(counters: list[dict]) -> dict:
    out: dict = {}
    for c in counters:
        for k, v in c.items():
            out[k] = out.get(k, 0) + v
    return out


def _valid(r: dict) -> bool:
    """The run's stored verification row says valid, with no problem, and harness.evictcheck.validity finds none now."""
    return bool(r["valid_stored"]) and not r["problems_stored"] and not r["problems_now"]


def build(runs: list[dict], run_files: list[dict], table_in_worklog: bool, other: list[str],
          worklog: Worklog) -> dict:
    """The summary from the per-run facts (run_facts), the run-file entries,
    whether harness.evict.table's output is in WORKLOG.md verbatim, other
    check problems, and WORKLOG.md (the lines it cites). A headline number
    that differs from WORKLOG goes to `differences` instead."""
    headline: list[dict] = []
    differences: list[str] = []
    # A run counts only if it is valid, stored and now: an invalid run is left out of every
    # count below and named in `differences`.
    counted = [r for r in runs if _valid(r)]
    evicts = [r for r in counted if r["kind"] == "evict"]
    resets = [r for r in counted if r["kind"] == "evict-reset"]

    def cite(*anchors: str) -> str:
        return worklog.cite(*anchors, entry=ENTRY)

    def same(key: str, what: str, value) -> bool:
        """The value equals what WORKLOG reports; if not, the difference is recorded."""
        want, anchor = EXPECTED[key]
        if value != want:
            differences.append(f"{what}: the run files give {value!r}, {cite(anchor)} reports {want!r}; "
                               "left out of the headline")
        return value == want

    def add(key: str, text: str, value, n_runs: int, source: str) -> None:
        if same(key, text, value):
            headline.append({"text": text, "value": value, "runs": n_runs, "source": source,
                             "worklog": cite(EXPECTED[key][1])})

    ev_type = _sum([r["counts"]["type"] for r in evicts])
    ev_probes = sum(r["n_probes"] for r in evicts)
    match = f"{ev_type.get('match', 0)} of {ev_probes}"
    mis = sum(r["counts"]["misroute"] for r in evicts)
    lag = sum(r["counts"]["lag"] for r in evicts)
    misroute_lag = f"{mis} mis-routes, {lag} lag"
    match_ok = same("evict_match", "Eviction: probes whose gateway score on the routed pod equalled the "
                    "engine's hit", match)
    misroute_lag_ok = same("evict_misroute_lag", "Eviction: mis-routes, and probes routed before the gateway had "
                           "processed the engines' events (lag)", misroute_lag)
    source = f"{RESULT_CALL} counts.type, summed over the evict runs"
    if match_ok:
        headline.append({
            "text": "eviction probes where the gateway's score on the routed pod equalled the engine's hit"
                    + (f"; {mis} mis-routes, {lag} probes routed before the gateway had the engines' events"
                       if misroute_lag_ok else ""),
            "value": match, "runs": len(evicts),
            "source": source + ("; counts.misroute and counts.lag, summed likewise" if misroute_lag_ok else ""),
            "worklog": cite(A_EVICT)})
    elif misroute_lag_ok:
        headline.append({
            "text": "in the eviction probes: mis-routes, and probes routed before the gateway had the engines' events",
            "value": misroute_lag, "runs": len(evicts),
            "source": f"{RESULT_CALL} counts.misroute and counts.lag, summed over the evict runs",
            "worklog": cite(A_EVICT)})

    def one_stale(r: dict) -> bool:
        d = r["diverging"]
        return (len(d) == 1 and d[0]["kind"] == "over" and d[0]["to_victim"]
                and d[0]["index"] == r["first_probe_to_victim"])
    k = sum(one_stale(r) for r in resets)
    add("reset_runs",
        "runs where a reset of an awake, idle engine's prefix cache left exactly 1 over-estimate, at the first "
        "probe routed to the reset pod",
        f"{k} of {len(resets)}", len(resets),
        f"{RESULT_CALL} probes[].kind and target_pod, with first_probe_to_victim as in "
        "harness.evict.Runner.checks")
    rs_type = _sum([r["counts"]["type"] for r in resets])
    rs_probes = sum(r["n_probes"] for r in resets)
    add("reset_other_match",
        "probes of those runs matched; the rest are those over-estimates",
        f"{rs_type.get('match', 0)} of {rs_probes}", len(resets),
        f"{RESULT_CALL} counts.type, summed over the evict-reset runs")

    derived: list[dict] = []
    stale = [r["stale_s"] for r in resets]
    between = sum(r["victim_requests_between"] for r in resets)
    if stale:
        rng = f"{round(min(stale), 1):.1f} to {round(max(stale), 1):.1f} s"
        want, anchor = EXPECTED["stale_range"]
        derived.append({
            "text": (f"After the reset the view stayed stale for {', '.join(f'{s:.2f}' for s in stale)} s "
                     f"({rng}), until the first probe routed to the reset pod"
                     + ("" if between else ", with no request to that pod in between")),
            "method": ("per evict-reset run: sent_utc of the first probe record with served_by == run.victim "
                       "minus run.reset_utc, from the run rows; no harness function prints it"),
            "worklog": cite(anchor)})
        if rng != want:
            differences.append(f"stale time after the reset: the run files give {rng}, "
                               f"{cite(anchor)} reports {want}")
    if between:
        differences.append("a request reached the reset pod between the reset and the first probe routed to it; "
                           f"{cite(A_STALE)} says none did")

    # Checks that hold when the run files give what WORKLOG reports; each failure is a difference.
    for r in runs:
        name = r["file"]
        if not _valid(r):
            differences.append(f"{name}: not valid (stored valid {r['valid_stored']}, {r['problems_stored']} stored "
                               f"problems, {r['problems_now']} from harness.evictcheck.validity now), so left out of "
                               f"every count; {cite(A_VM)} says all six are valid")
        if not r["result_equal"]:
            differences.append(f"{name}: harness.evictcheck.result now differs from the stored evict_result row")
        if r["oracle_mismatches"]:
            differences.append(f"{name}: {r['oracle_mismatches']} requests where the subscriber's h times the "
                               f"block size differs from cached_tokens; {cite(A_ORACLE)} reports none")
        for d in r.get("diverging", []):
            if d["other_G"] or d["other_H"] or d["E"]:
                differences.append(f"{name}: in the diverging probe the other pod's G or H, or E, is not 0; "
                                   f"{cite(A_RESET)} and {cite(A_OTHER)} report 0")
    if not table_in_worklog:
        differences.append("the output of harness.evict.table on the six run files is not in WORKLOG.md "
                           f"verbatim ({cite(A_TABLE_FIRST, A_TABLE_LAST)})")
    differences += other

    # The gateway that ran: its image tag is not a commit, so the commit is the pinned one
    # that harness.evict.gateway_image_problems matched the running image against.
    pinned = sorted({r["pinned_commit"] for r in runs if r["pinned_commit"]})
    checked = all(r["gateway_problems"] == 0 and r["pinned_commit"] for r in runs)
    tags = sorted({r["image"] or "none" for r in runs})
    digests = sorted({r["image_digest"] for r in runs if r["image_digest"]})
    if checked:
        differences.append(
            f"The run rows do not record the gateway's commit in its image: the tag is {', '.join(tags)}. "
            "The AIBrix commit here is the run rows' pinned_commit; at run time "
            "harness.evict.gateway_image_problems compared the running image with the local build of that "
            f"commit and found no problem in any run (gateway_problems empty). Image digest "
            f"{', '.join(digests)}, as {cite(A_SETUP)} names it.")
        aibrix = pinned
    else:
        differences.append(
            f"The run rows do not record the gateway's commit in its image (tag {', '.join(tags)}), and the "
            "image check against pinned_commit did not pass in every run; the AIBrix commit is the one "
            f"{cite(A_SETUP)} names.")
        aibrix = ["1d3b1b00"]
    hardware_source = cite(A_ENGINES, A_VM)
    differences.append(f"The run files do not record the hardware ({cite(A_VM)} says so); it is taken from "
                       f"{hardware_source}.")

    return {
        "experiment": EXPERIMENT,
        "finding": FINDING,
        "headline": headline,
        "runs": len(runs),
        "aibrix": aibrix,
        "harness": sorted({r["harness_commit"] for r in runs if r["harness_commit"]}),
        "hardware": HARDWARE,
        "hardware_source": hardware_source,
        "run_files": run_files,
        "command": common.command(EXPERIMENT),
        "differences": differences,
        "derived": derived,
    }


def summarize(repo: Path = REPO) -> dict:
    """The eviction summary, recomputed from the run files (read only)."""
    paths = common.resolve_run_files(RUN_FILES, repo)
    worklog = Worklog.read(repo)
    if problems := worklog_problems(worklog):
        raise Stop(2, "the WORKLOG lines this summary cites are not found, nothing written:\n" + "\n".join(problems))
    jsonls = [p for p in paths if p.name.endswith(".jsonl") and p.name != "runs.jsonl"]
    runs = [run_facts(p) for p in jsonls]
    table = evict.table(jsonls)
    other = index_problems(repo / "runs/evict/runs.jsonl", [p.name for p in jsonls])
    return build(runs, [common.run_file_entry(p, repo) for p in paths], table in worklog.text, other, worklog)
