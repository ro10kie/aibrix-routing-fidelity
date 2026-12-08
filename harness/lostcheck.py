"""The comparison and checks of docs/design.md, section 5.13 (lost events), on
the rows of a run. Pure functions: everything comes from the run file.

The probes are classified as in section 5.10 (harness/evictcheck.py), but no
probe is set aside for lag: here the gateway is meant to miss batches. Instead,
each run reports what the gateway received of the victim's batches:
- live: the gateway logged `Processed event batch N` for it (also written for a
  batch held for a replay);
- replay: inside the range of a `Replayed N event batches from seq S` line;
- lost: neither.
"""

from __future__ import annotations

import re
from collections import Counter

from harness import evictcheck
from harness.blackout import rule_listed

KINDS = ("blackout-idle", "blackout-reveal", "blackout-noreplay", "halfopen")
RESET_KINDS = ("blackout-idle", "blackout-reveal", "blackout-noreplay")

# The gateway's lines about the victim's stream that each run reports (section 5.13).
_STREAM_LINES = {
    "missed": re.compile(r"Missed (\d+) events for (\S+) "),
    "gap_outgrew": re.compile(r"Sequence gap for (\S+) outgrew the buffer"),
    "gap_unreplayable": re.compile(r"Sequence gap for (\S+) could not be replayed"),
    "publisher_reset": re.compile(r"KV event publisher (\S+) restarted"),
    "reconnect": re.compile(r"Attempting to reconnect to (\S+) "),
    "replay_failed": re.compile(r"Replay (?:retry \d+/\d+ )?from seq (-?\d+) failed for (\S+?):"),
    "replayed": re.compile(r"Replayed (\d+) event batches from seq (-?\d+) for (\S+)"),
}
CLEARS = ("gap_outgrew", "gap_unreplayable", "publisher_reset")


def stream_lines(lines: list[str], pod: str, namespace: str = "default") -> list[dict]:
    """The gateway's lines about one pod's event stream, in log order."""
    key = f"{namespace}/{pod}"
    out = []
    for i, line in enumerate(lines):
        for name, rx in _STREAM_LINES.items():
            m = rx.search(line)
            if m and key in m.groups():
                out.append({"line": i, "kind": name, "text": line.strip()[:200]})
    return out


def batches_of(sub_rows: list[dict], pod: str) -> list[dict]:
    """The pod's batches as the subscriber received them: seq, and whether they stored or removed blocks."""
    sub = next(s for s in sub_rows if s["pod"] == pod)
    return [{"seq": b["seq"],
             "stored": any(e["type"] == "BlockStored" for e in b["events"]),
             "removed": any(e["type"] == "BlockRemoved" for e in b["events"])} for b in sub["batches"]]


def receipt(lines: list[str], pod: str, seqs: list[int]) -> dict[int, dict]:
    """Per batch of the pod: how the gateway got it (live, replay or lost), and the log line where."""
    facts = evictcheck.log_facts(lines, [pod])
    live = {}
    for i, p, seq in facts["processed"]:
        live.setdefault(seq, i)
    replayed = {}
    for r in facts["replayed"]:
        for seq in range(r["from"], r["from"] + r["n"]):
            replayed.setdefault(seq, r["line"])
    out = {}
    for seq in seqs:
        if seq in live:
            out[seq] = {"how": "live", "line": live[seq]}
        elif seq in replayed:
            out[seq] = {"how": "replay", "line": replayed[seq]}
        else:
            out[seq] = {"how": "lost", "line": None}
    return out


def gap_open(stream: list[dict], line: int) -> bool:
    """Whether the gateway had a gap open for the pod at `line`: a `Missed`
    line before it, with no replay that ran and no clear of the view in between."""
    open_ = False
    for x in stream:
        if x["line"] >= line:
            break
        if x["kind"] == "missed":
            open_ = True
        elif x["kind"] == "replayed" or x["kind"] in CLEARS:
            open_ = False
    return open_


def at_line(receipts: dict[int, dict], stream: list[dict], line: int, sent_last_seq: int) -> dict:
    """The victim's state as the gateway had it when it routed a request at `line`:
    the batches the engine had sent by then that the gateway had not received
    (lost so far), whether a gap was open, and whether the gateway had cleared the pod's view."""
    missing = [s for s, r in receipts.items() if s <= sent_last_seq and (r["line"] is None or r["line"] > line)]
    cleared = [x["kind"] for x in stream if x["kind"] in CLEARS and x["line"] < line]
    return {"missing": sorted(missing), "gap_open": gap_open(stream, line), "cleared_before": cleared}


def result(run: dict, records: list[dict], sub_rows: list[dict], lines: list[str], block_size: int,
           pods: list[str]) -> dict:
    """The run's result row: per probe G, H, E, group and the victim's stream
    state, the counts, and what the gateway received of the victim's batches."""
    victim = run["victim"]
    bl = run.get("blackout") or {}
    batches = batches_of(sub_rows, victim)
    receipts = receipt(lines, victim, [b["seq"] for b in batches])
    stream = stream_lines(lines, victim)
    facts = evictcheck.log_facts(lines, pods)
    probes = []
    for r in records:
        if r.get("phase") != "probe":
            continue
        c = evictcheck.classify(r, block_size, pods)
        line = facts["route_line"].get(r.get("request_id"))
        c.update(group=evictcheck.group(r["sub"][victim]["h"], run["shared_blocks"][str(r["prefix_id"])]),
                 victim_prefix=r["prefix_id"] in run["victim_prefixes"],
                 stream=at_line(receipts, stream, line, r["sub"][victim]["last_seq"]) if line is not None else None)
        probes.append(c)
    counts = {"type": Counter(), "view_victim_pod": Counter(), "view_control_pod": Counter(),
              "misroute": 0, "unclassified": Counter(), "group": Counter(), "routed_with_missing": 0,
              "routed_with_gap_open": 0}
    for c in probes:
        if "unclassified" in c:
            counts["unclassified"][c["unclassified"]] += 1
            continue
        counts["type"][c["kind"]] += 1
        for p, v in c["view"].items():
            counts["view_victim_pod" if p == victim else "view_control_pod"][v] += 1
        counts["misroute"] += int(c["misroute"])
        counts["routed_with_missing"] += int(bool(c["stream"] and c["stream"]["missing"]))
        counts["routed_with_gap_open"] += int(bool(c["stream"] and c["stream"]["gap_open"]))
        if c["victim_prefix"]:
            counts["group"][f"{c['group']}:{c['kind']}"] += 1
    add, lift = bl.get("seq_at_add"), bl.get("seq_at_lift")
    during = [b for b in batches if add is not None and lift is not None and add < b["seq"] <= lift]
    first = during[0]["seq"] if during else None
    how = Counter(r["how"] for r in receipts.values())
    after = bl.get("seq_after_reveal")
    reveal = [b["seq"] for b in batches if lift is not None and after is not None and lift < b["seq"] <= after]
    return {"type": "lost_result", "probes": probes,
            "counts": {k: (dict(v) if isinstance(v, Counter) else v) for k, v in counts.items()},
            "batches": {"victim": len(batches), "during_blackout": [b["seq"] for b in during],
                        "during_with_removed": [b["seq"] for b in during if b["removed"]],
                        "received": dict(how),
                        "lost": sorted(s for s, r in receipts.items() if r["how"] == "lost"),
                        "replayed": sorted(s for s, r in receipts.items() if r["how"] == "replay"),
                        "first_during_blackout": first,
                        "first_delivered_live": (receipts.get(first) or {}).get("how") == "live" if first is not None
                        else None,
                        "reveal": {str(s): receipts[s]["how"] for s in reveal}},
            "stream_lines": stream}


def blackout_problems(run: dict, sub_rows: list[dict], lines: list[str] | None = None) -> list[str]:
    """Section 5.13's checks of the blackout itself; empty if it did what the scenario needs."""
    problems = []
    bl = run.get("blackout")
    if not bl:
        return ["no blackout record"]
    log = bl.get("log") or []
    adds = [x for x in log if x["step"] == "add"]
    if len(adds) != len(bl.get("rules") or []) or not adds:
        problems.append(f"blackout: {len(adds)} rules added, expected {len(bl.get('rules') or [])}")
    for x in adds:
        if not rule_listed(x["rule"], x.get("listed") or [], bl.get("gateway_ip", "")):
            problems.append(f"blackout: rule {' '.join(x['rule'])} not listed after it was added")
    if any(x["step"] == "delete failed" for x in log):
        problems.append("blackout: a rule could not be deleted")
    if bl.get("rules_before"):
        problems.append(f"blackout: the victim's namespace had rules before the run: {bl['rules_before'][:2]}")
    if bl.get("rules_after") != []:
        problems.append(f"blackout: rules left after the run: {bl.get('rules_after')}")
    conn = bl.get("conn") or {}
    if not any(c["state"] == "ESTAB" for c in conn.get("before") or []):
        problems.append("blackout: the gateway had no connection to the victim's 5557 before the blackout")
    if run.get("kind") in RESET_KINDS:
        if any(c["state"] == "ESTAB" for c in conn.get("during") or []):
            problems.append("blackout: the gateway's connection to 5557 was still open at the end of the fill")
        if not any(c["state"] == "ESTAB" for c in conn.get("after") or []):
            timeout = (run.get("args") or {}).get("reconnect_timeout_s", 30)
            problems.append(f"blackout: the gateway did not connect to 5557 again within {timeout:g} s of the lift")
    add, lift = bl.get("seq_at_add"), bl.get("seq_at_lift")
    try:
        batches = batches_of(sub_rows, run["victim"])
    except (KeyError, StopIteration):
        return problems + ["blackout: no subscriber record of the victim"]
    during = [b for b in batches if add is not None and lift is not None and add < b["seq"] <= lift]
    if not during:
        problems.append("blackout: the victim sent no batch while the rule held")
    elif not any(b["removed"] for b in during):
        problems.append("blackout: no batch sent while the rule held removed a block")
    if run.get("kind") in ("blackout-reveal", "blackout-noreplay"):
        # The reveal must reach the gateway live, or the run is blackout-idle in effect.
        after = bl.get("seq_after_reveal")
        reveal = [b["seq"] for b in batches if lift is not None and after is not None and lift < b["seq"] <= after]
        if not reveal:
            problems.append("blackout: the reveal produced no batch")
        elif lines is not None and not any(receipt(lines, run["victim"], reveal)[s]["how"] == "live" for s in reveal):
            problems.append(f"blackout: no batch of the reveal {reveal} reached the gateway live")
    return problems


def connection_states(conns: list[dict]) -> str:
    return ",".join(sorted(c["state"] for c in conns)) or "none"


def table(rows_by_file: list[tuple[str, list[dict]]]) -> str:
    """One markdown row per run file. The counts of an invalid run are left out."""
    cols = ["file", "kind", "seed", "valid", "victim prefixes", "fills (stop)", "batches during (with removal)",
            "first delivered", "lost", "replayed", "types 1-2", "view, victim pod", "view, control pod",
            "mis-routes", "routed with batches lost so far", "routed with a gap open", "reveal received",
            "victim groups", "gateway lines", "connection during/after",
            "problems"]
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for name, data in rows_by_file:
        run = next(d for d in data if d["type"] == "run")
        res = next((d for d in data if d["type"] == "lost_result"), {})
        ver = next((d for d in data if d["type"] == "verification"), {})
        valid = bool(ver.get("valid"))
        c = res.get("counts", {}) if valid else {}
        b = res.get("batches", {}) if valid else {}
        conn = (run.get("blackout") or {}).get("conn") or {}
        kinds = Counter(x["kind"] for x in res.get("stream_lines", [])) if valid else {}
        cells = [name, run["kind"], run["args"]["seed"], valid, len(run.get("victim_prefixes") or []),
                 f"{run.get('fills', '-')} ({run.get('stop_reached', '-')})",
                 f"{len(b.get('during_blackout', []))} ({len(b.get('during_with_removed', []))})" if b else None,
                 b.get("first_delivered_live"), b.get("lost"), b.get("replayed"), c.get("type"),
                 c.get("view_victim_pod"), c.get("view_control_pod"), c.get("misroute"),
                 c.get("routed_with_missing"), c.get("routed_with_gap_open"), b.get("reveal"), c.get("group"), dict(kinds) if kinds else None,
                 f"{connection_states(conn.get('during') or [])} / {connection_states(conn.get('after') or [])}",
                 "; ".join(ver.get("problems") or [])[:200]]
        out.append("| " + " | ".join("-" if v is None else str(v) for v in cells) + " |")
    return "\n".join(out)
