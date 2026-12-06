"""Tables of the restart runs, from their run files.

Burst, stream, idle and load run files end with a summary row written by
harness.scenario; this module reads those rows. Sequential runs (one fault
between a warm and an after phase) have no summary row: their counts come from
harness.compare, the same classification the scenario prints, and a run whose
warm phase was not all match is shown as failed (harness.compare.warm_not_match). Either way the
numbers in WORKLOG.md and the docs come from the run files.

Runs with a verification row (docs/design.md, section 5.7; harness/verify.py)
also get one row each in a last table, which names the gateway image. It
also shows the requests the checks could not classify: unclassified ones in
the stale counts, skipped ones on the faulted pod, and requests without a
routing record (docs/design.md, section 5.8, R4).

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
        if r.get("type") in ("run", "fault", "checks", "summary", "verification"):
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
    if fault.get("fault") == "pause_engine":
        restarted = f"none (paused), same UID and IP: {same}"
    elif fault.get("container", "vllm") != "vllm":
        restarted = f"none ({fault['container']} restarted), same UID and IP: {same}"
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


def _image(run: dict) -> str:
    """The gateway build a run used: its image tag and the start of its image ID."""
    cfg = run.get("gateway_config") or {}
    image, image_id = cfg.get("image"), cfg.get("image_id") or ""
    if not image:
        return ""
    name = image.rsplit("/", 1)[-1]
    tag = name.rsplit(":", 1)[-1] if ":" in name else "latest"
    return f"{tag[:12]} ({image_id.rsplit('sha256:', 1)[-1][:12]})"


def _scenario(run: dict) -> str:
    a = run["args"]
    name = a["fault"]
    if name in ("burst", "stream", "idle", "load"):
        if a.get("burst_fault", "restart_container") != "restart_container":
            name += f" ({a['burst_fault']})"
        if name.startswith(("stream", "load")):
            name += f" {a.get('rate')}/s"
    elif a.get("fault_container", "vllm") != "vllm":
        name += f" [{a['fault_container']}]"
    return name


def _per_pod(pods: dict, text) -> str:
    return "; ".join(f"{pod[-5:]}: {text(value)}" for pod, value in sorted(pods.items()))


def _pattern(p: dict) -> str:
    text = p["pattern"]
    # first_routed_index is None when no request was routed to the pod; rows
    # written before it existed have only first_routed_utc.
    routed = p["first_routed_index"] is not None if "first_routed_index" in p else bool(p.get("first_routed_utc"))
    if p["pattern"] == "H" and not routed:
        text += " (no request routed to it)"
    if p.get("replayed_batches") is not None:
        text += f", replayed {p['replayed_batches']}"
    if p.get("resets"):
        text += f", resets {p['resets']}"
    return text


def _with(text: str, extras: list[tuple[int | None, str]]) -> str:
    """text, followed by each count above 0 with what it counts."""
    return ", ".join([text] + [f"{n} {what}" for n, what in extras if n])


def _held(v: dict, fault: dict, pods) -> str:
    """How many prefixes the requests routed to each faulted pod before its
    boundary had (R6). Rows written before held_before_boundary existed count
    the last warm holder."""
    if "held_before_boundary" in v:
        return _per_pod({pod: len(prefixes) for pod, prefixes in v["held_before_boundary"].items()}, str)
    holders = fault.get("prefix_holders") or {}
    return _per_pod({pod: sum(1 for h in holders.values() if h == pod) for pod in pods}, str) if holders else ""


def _without_record(run: dict, v: dict) -> str:
    """Requests without a routing record: in the run, and on faulted pods after their boundary."""
    total = run.get("requests_without_gateway_record")
    if not total:
        return "" if total is None else "0"
    if "without_record_on_faulted_pods" not in v:  # a row written before the count existed
        return str(total)
    return f"{total} ({sum(v['without_record_on_faulted_pods'].values())} on faulted pods)"


def verify_row(d: dict) -> list:
    """One run under the checks of docs/design.md, section 5.7 (harness/verify.py)."""
    run, fault, v = d["run"], d.get("fault") or {}, d["verification"]
    patterns = v.get("patterns") or {}
    stale, scores = v.get("stale"), v.get("stale_scores")
    reasons = ([] if v["checks_ok"] else ["scenario checks failed"]) + v["problems"]
    return [
        d["file"], _scenario(run), _image(run), run["args"]["seed"],
        "yes" if v["valid"] else "no: " + "; ".join(reasons),
        _held(v, fault, patterns),
        " ".join(f"{k}={v['after_fault_counts'].get(k, 0)}" for k in ("match", "over", "under", "skip")),
        _without_record(run, v),
        _per_pod(v.get("faulted_pod_counts") or {},
                 lambda c: " ".join(f"{k}={c.get(k, 0)}" for k in ("match", "over", "under", "skip"))),
        "" if stale is None else _with(f"{stale['stale']}/{stale['routed']}",
                                       [(stale.get("unclassified"), "unclassified"),
                                        (stale.get("after_failed"),
                                         f"after a failed request ({stale.get('after_failed_over')} over)")]),
        "" if stale is None or stale.get("repeat_routed") is None else
        _with(f"{stale['repeat_over']}/{stale['repeat_routed']}", [(stale.get("repeat_unclassified"), "unclassified")]),
        "" if scores is None else f"{sum(1 for s in scores if s['score'] > 0)}/{len(scores)}",
        _per_pod(patterns, _pattern),
    ]


VERIFY_HEAD = ["run file", "scenario", "gateway image", "seed", "valid", "prefixes the faulted pod held",
               "after-fault counts", "requests without a routing record", "on the faulted pod after its restart",
               "stale / routed (restarted pods)", "later repeats over / routed", "stale scores",
               "log pattern per faulted pod"]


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
    verified = [d for d in runs if d.get("verification")]
    if verified:
        print("\n" + table(VERIFY_HEAD, [verify_row(d) for d in verified]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
