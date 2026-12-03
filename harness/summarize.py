"""Tables of the restart runs, from their run files.

Burst, stream, idle and load run files end with a summary row written by
harness.scenario; this module reads those rows. Sequential runs (one fault
between a warm and an after phase) have no summary row: their counts come from
harness.compare, the same classification the scenario prints, and a run whose
warm phase was not all match is shown as failed (harness.compare.warm_not_match). Either way the
numbers in WORKLOG.md and the docs come from the run files.

Usage:
    uv run python -m harness.summarize runs/<file>.jsonl [...]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from harness.compare import compare_run, warm_not_match


def load(path: Path) -> dict:
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    by_type: dict[str, dict] = {}
    for r in rows:
        if r.get("type") in ("run", "fault", "checks", "summary"):
            by_type[r["type"]] = r
    return {"file": path.name, "rows": rows, **by_type}


def _blend(run: dict) -> str:
    cfg = run.get("gateway_config") or {}
    return "on" if cfg.get("auto_blend") else "off"


def window_row(d: dict) -> list:
    run, s, checks = d["run"], d.get("summary"), d.get("checks") or {}
    a = run["args"]
    base = [d["file"], a["fault"], a.get("burst_fault", "restart_container"), _blend(run),
            a["rate"] if a["fault"] == "stream" else "", a["seed"]]
    if not s:
        return base + [f"failed checks: ok={checks.get('ok')}"] + [""] * 6
    counts = s["counts"]
    return base + [
        len(s["victim_prefixes"]),
        " ".join(f"{k}={counts.get(k, 0)}" for k in ("match", "over", "under", "skip")),
        f"{s['over_on_victim']} / {s['over_elsewhere']}",
        f"{s['held_routed_to_cold']}/{s['held_requests']}",
        "" if s["routed_before_reset"] is None else f"{s['over_on_victim_before_reset']}/{s['routed_before_reset']}",
        "" if s["first_routed_to_reset_s"] is None else s["first_routed_to_reset_s"],
        run.get("node_clock_skew_s"),
    ]


WINDOW_HEAD = ["run file", "scenario", "fault", "blend", "rate", "seed", "victim held", "phase counts",
               "over on victim / elsewhere", "held prefixes to cold pod", "over on victim / routed before reset",
               "first routed to reset (s)", "clock skew (s)"]


def idle_row(d: dict) -> list:
    run, s, checks = d["run"], d.get("summary"), d.get("checks") or {}
    base = [d["file"], run["args"]["seed"]]
    if not s:
        return base + [f"failed checks: ok={checks.get('ok')}", "", "", "", ""]
    first = s["first"] or {}
    detail = f"{first.get('kind')} (G={first.get('G')}, E={first.get('E')})" if first else "none"
    counts = " ".join(f"{k}={s['counts'].get(k, 0)}" for k in ("match", "over", "under", "skip"))
    return base + [len(s["victim_prefixes"]), detail, counts, s["reset_during_idle"], s["reset_utc"]]


IDLE_HEAD = ["run file", "seed", "victim held", "first request after idle", "after-idle counts",
             "reset during idle", "reset (gateway time)"]


def sequential_row(d: dict) -> list:
    run, fault = d["run"], d.get("fault") or {}
    results, counts = compare_run(d["rows"])
    # Computed here rather than read from the checks row, so that runs from
    # before the check existed are held to it too.
    bad = warm_not_match(results)
    took = ""
    if fault.get("injected_utc") and fault.get("ready_utc"):
        took = round((datetime.fromisoformat(fault["ready_utc"])
                      - datetime.fromisoformat(fault["injected_utc"])).total_seconds(), 1)
    pods = fault.get("pods") or [fault]
    same = all(p.get("uid_before", p.get("pod_uid")) == p.get("uid_after", p.get("pod_uid"))
               and p.get("ip_before", p.get("pod_ip")) == p.get("ip_after", p.get("pod_ip")) for p in pods)
    restarted = "" if fault.get("fault") == "delete_pod" else f"{len(pods)}, same UID and IP: {same}"
    counted = " ".join(f"{k}={counts.get(k, 0)}" for k in ("match", "over", "under", "skip"))
    if bad:
        counted = f"failed check: {len(bad)} warm requests not a match ({counted})"
    return [d["file"], run["args"]["fault"], _blend(run), run["args"]["seed"], took, restarted, counted]


SEQUENTIAL_HEAD = ["run file", "fault", "blend", "seed", "injected to Ready (s)", "engines restarted in place",
                   "counts"]


def load_row(d: dict) -> list:
    run, s, checks = d["run"], d.get("summary"), d.get("checks") or {}
    base = [d["file"], run["args"]["seed"], _blend(run), run["args"]["rate"]]
    if not s:
        return base + [f"failed checks: ok={checks.get('ok')}"] + [""] * 7
    first = s.get("first_batch") or {}
    first_txt = f"{first.get('kind')} {first.get('n')}" if first else "none"
    return base + [
        len(s["victim_prefixes"]),
        s["victim_served_after_ready"],
        first_txt,
        {True: "yes", False: "no", None: "n/a"}[s["missing_reset"]],
        f"{s['skipped']} / {len(s['missed'])} / {s['gap_resets']}",
        f"{s['over_on_victim_before_reset']}/{s['routed_to_victim_before_reset']}",
        s["over_on_victim_after_reset"],
        f"{s['load_requests']} ({s['load_failed']} failed)",
    ]


LOAD_HEAD = ["run file", "seed", "blend", "rate", "victim held", "victim served after Ready",
             "victim's first batch after restart", "reset missing", "skipped / missed lines / gap resets",
             "over on victim / routed to victim before reset", "over on victim after reset",
             "load requests"]


def table(head: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("runs", type=Path, nargs="+")
    args = ap.parse_args(argv)
    runs = [load(p) for p in args.runs]
    window = [d for d in runs if d["run"]["args"]["fault"] in ("burst", "stream")]
    load_runs = [d for d in runs if d["run"]["args"]["fault"] == "load"]
    idle = [d for d in runs if d["run"]["args"]["fault"] == "idle"]
    sequential = [d for d in runs if d["run"]["args"]["fault"] not in ("burst", "stream", "idle", "load")]
    if window:
        print(table(WINDOW_HEAD, [window_row(d) for d in window]))
    if idle:
        print("\n" + table(IDLE_HEAD, [idle_row(d) for d in idle]))
    if load_runs:
        print("\n" + table(LOAD_HEAD, [load_row(d) for d in load_runs]))
    if sequential:
        print("\n" + table(SEQUENTIAL_HEAD, [sequential_row(d) for d in sequential]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
