"""Tables of the burst, stream and idle restart runs, from their run files.

Each run file ends with a summary row written by harness.scenario. This module
only reads those rows and prints them as Markdown tables, so the numbers in
WORKLOG.md and the docs come from the run files.

Usage:
    uv run python -m harness.summarize runs/<file>.jsonl [...]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load(path: Path) -> dict:
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    by_type: dict[str, dict] = {}
    for r in rows:
        if r.get("type") in ("run", "fault", "checks", "summary"):
            by_type[r["type"]] = r
    return {"file": path.name, **by_type}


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
    idle = [d for d in runs if d["run"]["args"]["fault"] == "idle"]
    if window:
        print(table(WINDOW_HEAD, [window_row(d) for d in window]))
    if idle:
        print("\n" + table(IDLE_HEAD, [idle_row(d) for d in idle]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
