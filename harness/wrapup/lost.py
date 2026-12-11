"""Summary of the lost-event experiment (docs/design.md, sections 5.13 and 5.14).

Three sets of run files, all from 2026-12-08:
- the lost-event runs: 3 seeds x blackout-idle, blackout-reveal,
  blackout-noreplay and halfopen (`uv run python -m harness.lost <scenario>
  --seed <n> --out runs/lost`). Their result and validity rows are computed
  again here with the functions the runs called (harness.lostcheck.result,
  harness.evictcheck.validity, harness.lostcheck.blackout_problems), from the
  raw request and subscriber rows and the saved gateway log;
- the minimal reproduction of the half-open subscription with a REJECT rule,
  3 halfopen and 3 control runs of repro/halfopen-subscriber/repro.sh;
- the same state made by a network partition, 3 partition (tcp_retries2 5)
  and 3 partition-control runs of the same script.
The reproduction and partition numbers come from the script's text output,
read by parse_repro below; no harness function makes them.

Every headline number is compared with what WORKLOG.md reports (WORKLOG
below). One that differs is left out of the headline and its difference is
written into `differences`.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from harness import evictcheck, lost, lostcheck
from harness.kvevents import EngineRecord, Event
from harness.wrapup import common
from harness.wrapup.common import Stop, Worklog

EXPERIMENT = "lost-events"

LOST_STEMS = [
    "20261208T035418Z-blackout-idle",
    "20261208T035654Z-blackout-idle",
    "20261208T035921Z-blackout-idle",
    "20261208T040201Z-blackout-reveal",
    "20261208T040426Z-blackout-reveal",
    "20261208T040653Z-blackout-reveal",
    "20261208T040925Z-blackout-noreplay",
    "20261208T041230Z-blackout-noreplay",
    "20261208T041506Z-blackout-noreplay",
    "20261208T041737Z-halfopen",
    "20261208T042030Z-halfopen",
    "20261208T042322Z-halfopen",
]
LOST_FILES = [f"runs/lost/{s}.jsonl" for s in LOST_STEMS]
LOG_FILES = [f"runs/lost/{s}.gateway.log" for s in LOST_STEMS]
# The counted REJECT runs (WORKLOG.md, 2026-12-08, the minimal reproduction's command line); the
# earlier and inconclusive ones are not read.
REJECT_FILES = [
    "runs/20261208T051847Z-repro-halfopen-subscriber-halfopen.txt",
    "runs/20261208T052154Z-repro-halfopen-subscriber-control.txt",
    "runs/20261208T052459Z-repro-halfopen-subscriber-halfopen.txt",
    "runs/20261208T052805Z-repro-halfopen-subscriber-control.txt",
    "runs/20261208T053111Z-repro-halfopen-subscriber-halfopen.txt",
    "runs/20261208T053417Z-repro-halfopen-subscriber-control.txt",
]
# The partition runs at tcp_retries2 5 and their controls (WORKLOG.md, 2026-12-08, the partition entry).
PARTITION_FILES = [
    "runs/20261208T134219Z-repro-halfopen-partition.txt",
    "runs/20261208T134750Z-repro-halfopen-partition-control.txt",
    "runs/20261208T135247Z-repro-halfopen-partition.txt",
    "runs/20261208T135840Z-repro-halfopen-partition-control.txt",
    "runs/20261208T140326Z-repro-halfopen-partition.txt",
    "runs/20261208T140856Z-repro-halfopen-partition-control.txt",
]
RUN_FILES = LOST_FILES + LOG_FILES + REJECT_FILES + PARTITION_FILES

# What WORKLOG.md reports: key -> (the entry, the texts of the cited lines
# inside it, the value). common.Worklog finds each line by its text inside its
# entry, so entries added above do not move what is cited; summarize() stops if
# one is not there exactly once.
E_LOST = "## 2026-12-08 — Lost events: blackouts are repaired once noticed; a half-open subscription is never noticed"
E_REJECT = "## 2026-12-08 — The half-open subscription: minimal reproduction and duplicate search"
E_PART = "## 2026-12-08 — The half-open subscription arises from a network partition"
WORKLOG = {
    "valid": (E_LOST, ("All twelve runs were valid",), 12),
    "reconnect": (E_LOST, ("connected again within 0.04 to 0.62 s",), (0.04, 0.62)),
    "halfopen_same_port": (E_LOST, ("The gateway's side kept the connection it had before the blackout, on the "
                                    "same local port",), None),
    "idle_repaired": (E_LOST, ("Then it logged `Missed`, replayed the gap from the engine's buffer",), None),
    "idle_over": (E_LOST, ("Over-estimates: 0, 1 and 1 per run",), [0, 1, 1]),
    "reveal_repaired": (E_LOST, ("The gap was replayed before the probes",), None),
    "noreplay_cleared": (E_LOST, ("and cleared the victim's view",), None),
    "noreplay_under": (E_LOST, ("under-estimates 1, 2 and 3 per run, and no over-estimate",), [1, 2, 3]),
    "noreplay_misroute": (E_LOST, ("mis-routes (type 3): 2, 2 and 3",), [2, 2, 3]),
    "halfopen_quiet": (E_LOST, ("Replayed 0 event batches from seq 0",), None),
    "halfopen_over": (E_LOST, ("2, 5 and 5 of 8 probes, 12 of 24",), [(2, 8), (5, 8), (5, 8)]),
    "cascade_lost": (E_LOST, ("6 of the 12 had lost blocks to the fill by the lift",), 6),
    "cascade_held": (E_LOST, ("seed 1: probes 37, 40 and 42; seed 2: probes 39, 40 and 41",),
                     {1: [37, 40, 42], 2: [39, 40, 41]}),
    "last_over_s": (E_LOST, ("49, 56 and 55 s after the lift",), [49, 56, 55]),
    "table": (E_LOST, ("| file | kind | seed | valid | victim prefixes |", "| 20261208T042322Z-halfopen.jsonl |"),
              None),
    "gateway": (E_LOST, ("Gateway: AIBrix `1d3b1b00`",), "1d3b1b00"),
    "harness": (E_LOST, ("Harness commit `4e7a0e8`",), "4e7a0e8"),
    "hardware": (E_LOST, ("- Engines: `cluster/vllm-evict`", "node kernel `7.0.14-linuxkit`"), None),
    "reject_halfopen": (E_REJECT, ("| halfopen | 3 | 100 | 0 and 0 in 3 of 3",), 3),
    "reject_control": (E_REJECT, ("| control | 3 | 100 | 100 and 100 in 3 of 3",), 3),
    "reject_setup": (E_REJECT, ("kind, one node running Kubernetes `v1.32.0` in Docker Desktop's VM. No GPU.",
                                "The engines of `cluster/vllm/vllm.yaml`"), None),
    "partition": (E_PART, ("| partition (`tcp_retries2` 5, 60 s) | 3 | gone in 3 of 3",), 3),
    "partition_control": (E_PART, ("| partition-control (15, 60 s) | 3 | open in 3 of 3",), 3),
    "partition_script": (E_PART, ("`repro/halfopen-subscriber/repro.sh` at `baaa57c`",), None),
    "partition_setup": (E_PART, ("Setup as in the entry below: kind, one node",), None),
}

# harness.lost.Runner.wait_connection reads the gateway's connections, then
# sleeps this long before the next reading (tests/test_wrapup_lost.py checks it
# against that method's source). Its clock starts after the rule's deletion and
# the listing of the rules that follows it (harness.blackout.delete_rule), so
# run.blackout.reconnect_s is the time at which a reading first saw the
# connection open: the reading's own duration plus 0.5 s per earlier reading.
POLL_S = 0.5

HARDWARE = ("kind cluster, one node, Kubernetes v1.32.0 in Docker Desktop's VM (node kernel 7.0.14-linuxkit); "
            "two vLLM 0.34.0 CPU engines (vllm/vllm-openai-cpu:v0.34.0-arm64) serving SmolLM2-135M-Instruct, "
            "64 KV blocks of 128 tokens in the lost-event runs; no GPU")
FINDING = ("Blackouts that the gateway's connection notices are repaired from the engine's buffer once the engine "
           "publishes again, or end in a cleared view when the replay fails; a half-open KV-event subscription is "
           "never noticed, and the gateway keeps routing on its stale view")


def cite(worklog: Worklog, *keys: str) -> str:
    """The citation of the WORKLOG lines of `keys` (one entry), first to last."""
    entry = WORKLOG[keys[0]][0]
    return worklog.ref(*(worklog.line(a, entry) for k in keys for a in WORKLOG[k][1]))


def worklog_problems(worklog: Worklog) -> list[str]:
    """Each text the summary cites is on exactly one line of its entry."""
    out = []
    for entry, anchors, _ in WORKLOG.values():
        for a in anchors:
            try:
                worklog.line(a, entry)
            except Stop as e:
                out.append(str(e))
    return out


# --- the lost-event runs -----------------------------------------------------

def _rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _utc(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _event(e: dict) -> Event:
    """A subscriber row's event (harness.kvevents.summarize's shape) as an Event."""
    return Event(e["type"], e.get("hashes") or [], e.get("parent"), e.get("token_ids") or [])


def lost_run(path: Path | str) -> dict:
    """What one lost-event run file gives: the result and validity rows computed
    again from its raw rows and gateway log, whether they equal the stored ones,
    the reconnect time, the over-estimate probes and the provenance fields."""
    path = Path(path)
    rows = _rows(path)
    run = next(r for r in rows if r["type"] == "run")
    subs = [r for r in rows if r["type"] == "subscriber"]
    records = [r for r in rows if r["type"] == "request"]
    stored = next((r for r in rows if r["type"] == "lost_result"), None)
    ver = next(r for r in rows if r["type"] == "verification")
    # harness.evict wrote the log as "\n".join(lines) + "\n".
    lines = path.with_suffix(".gateway.log").read_text().splitlines()
    pods = [e["name"] for e in run["engines"]]
    block_size = run["block_size"]
    result = lostcheck.result(run, records, subs, lines, block_size, pods)
    problems = (evictcheck.validity(run, records, subs, lines, ver["snapshot_end"], block_size, pods,
                                    loss_pods=(run["victim"],))
                + lostcheck.blackout_problems(run, subs, lines))
    bl = run.get("blackout") or {}
    by_index = {r["index"]: r for r in records}
    over = sorted((p for p in result["probes"] if p.get("kind") == "over"), key=lambda p: p["index"])
    lift = next((x["utc"] for x in bl.get("log", []) if x["step"] == "delete" and x["rule"] == bl["rules"][0]), None)
    out = {
        "name": path.name, "kind": run["kind"], "seed": run["args"]["seed"],
        "valid": not problems, "stored_valid": bool(ver.get("valid")),
        "same_as_stored": stored is not None and json.loads(json.dumps(result)) == stored,
        "result": result,
        "reconnect_s": bl.get("reconnect_s"),
        "new_local_port": new_local_port(bl.get("conn") or {}),
        "wait_s": run["args"].get("reconnect_timeout_s"),
        "probes": len(result["probes"]),
        "over": [p["index"] for p in over],
        "over_after_lift_s": [round((_utc(by_index[p["index"]]["sent_utc"]) - _utc(lift)).total_seconds(), 1)
                              for p in over] if lift else [],
        "after_last_over": ([p.get("kind") for p in result["probes"] if p["index"] > over[-1]["index"]]
                            if over else []),
        "pinned_commit": run.get("pinned_commit"), "aibrix_commit": run.get("aibrix_commit"),
        "image_id": (run.get("gateway_config") or {}).get("image_id", ""),
        "gateway_problems": run.get("gateway_problems"),
        "harness": run.get("harness") or {},
    }
    if run["kind"] == "halfopen":
        out["cascade"] = cascade(run, subs, records, over)
    return out


def new_local_port(conn: dict) -> bool:
    """The reading after the lift (run.blackout.conn.after) has an open connection,
    and none of its open connections is on a local port the gateway used before
    the blackout (conn.before): a new connection, not the old one."""
    before = {c.get("local") for c in conn.get("before") or []}
    after = {c.get("local") for c in conn.get("after") or [] if c.get("state") == "ESTAB"}
    return bool(after) and after.isdisjoint(before)


def cascade(run: dict, subs: list[dict], records: list[dict], over: list[dict]) -> dict:
    """Splits a halfopen run's over-estimates into those whose prefix the victim
    had lost blocks of by the lift, and those it still held in full then. The
    victim's record is rebuilt with harness.kvevents.EngineRecord from the
    subscriber's batches up to blackout.seq_at_lift; a prefix is held in full
    when held_blocks(probe tokens) reaches run.shared_blocks[prefix]."""
    victim, lift = run["victim"], run["blackout"]["seq_at_lift"]
    sub = next(s for s in subs if s["pod"] == victim)
    rec = EngineRecord()
    for batch in sub["batches"]:
        if batch["seq"] <= lift:
            for e in batch["events"]:
                rec.apply(_event(e))
    by_index = {r["index"]: r for r in records}
    lost_by_lift, held_full, held_full_b = [], [], []
    for p in over:
        r = by_index[p["index"]]
        held = rec.held_blocks(r["token_ids"], run["block_size"])
        (held_full if held >= run["shared_blocks"][str(r["prefix_id"])] else lost_by_lift).append(p["index"])
        if held >= p["B"]:  # the other reference: the probe's full blocks of its whole prompt
            held_full_b.append(p["index"])
    return {"lost_by_lift": lost_by_lift, "held_full": held_full, "held_full_b": held_full_b}


def table_rows_in_worklog(paths: list[Path], repo: Path = common.REPO) -> bool:
    """Every row of `uv run python -m harness.lost table` on the files is a line of WORKLOG.md."""
    worklog = set((repo / "WORKLOG.md").read_text().splitlines())
    rows = lost.table(paths).splitlines()
    return all(row in worklog for row in [rows[0]] + rows[2:])


# --- the reproduction and partition runs (repro.sh text output) --------------

_MODE = re.compile(r"; mode (\S+)\s*$", re.M)
_IMAGE = re.compile(r"@sha256:([0-9a-f]{64})")
_RESTARTS = re.compile(r"restarts (\d+)")
_SCORE = re.compile(r"scored ([\d.]+); went to")
_PROCESSED = re.compile(r"event batches from A that the gateway processed after the rule went in: (\d+)")
_LIFT = re.compile(r"at the lift, \d+ s in: connections to A:5557: gateway: .*?\| engine: (\S+)")
_RESULT = re.compile(r"^RESULT: ([^.]*)\.", re.M)


def parse_repro(text: str) -> dict:
    """The fields of one repro/halfopen-subscriber/repro.sh output: the mode,
    the gateway's image ID and restart counts (line 0), A's score in steps 1, 3
    and 4, the batches from A processed after the rule, A's end at the lift
    (partition modes), and the RESULT."""
    first = text.split("\n", 1)[0]
    image = _IMAGE.search(first)
    mode = _MODE.search(first)
    processed = _PROCESSED.search(text)
    lift = _LIFT.search(text)
    result = _RESULT.search(text)
    return {"mode": mode.group(1) if mode else None,
            "image_id": image.group(1) if image else None,
            "restarts": [int(n) for n in _RESTARTS.findall(first)],
            "scores": [float(s) for s in _SCORE.findall(text)],
            "processed": int(processed.group(1)) if processed else None,
            "engine_at_lift": lift.group(1) if lift else None,
            "result": result.group(1) if result else None}


def repro_holds(r: dict, mode: str) -> bool:
    """The run came out as WORKLOG.md's table reports for its mode."""
    if r["mode"] != mode or any(r["restarts"]):
        return False
    if mode in ("halfopen", "partition"):
        ok = r["scores"] == [100.0, 0.0, 0.0] and r["processed"] == 0 and r["result"] == "no events received"
    else:
        ok = r["scores"] == [100.0, 100.0, 100.0] and r["processed"] == 3 and r["result"] == "events received"
    if mode == "partition":
        ok = ok and r["engine_at_lift"] == "none"
    if mode == "partition-control":
        ok = ok and r["engine_at_lift"] == "ESTAB"
    return ok


# --- the summary -------------------------------------------------------------

def _fmt(x: float) -> str:
    return f"{x:g}"


def assemble(runs: list[dict], reject: list[dict], partition: list[dict], run_files: list[dict],
             table_matches: bool, worklog: Worklog) -> dict:
    """The summary from the facts of the run files (lost_run, parse_repro).
    Pure: everything it reports comes from its arguments and WORKLOG above;
    `worklog` gives the lines it cites."""
    headline: list[dict] = []
    derived: list[dict] = []
    differences: list[str] = []
    n_lost = len(runs)

    def c(*keys: str) -> str:
        return cite(worklog, *keys)

    # Validity and the stored rows.
    valid = sum(r["valid"] for r in runs)
    if valid != WORKLOG["valid"][2] or n_lost != WORKLOG["valid"][2]:
        differences.append(f"Valid lost-event runs: {valid} of {n_lost} under the current checks; "
                           f"{c('valid')} reports all twelve valid.")
    if changed := [r["name"] for r in runs if r["valid"] != r["stored_valid"]]:
        differences.append("Validity computed again differs from the stored verification row in: " + ", ".join(changed))
    if changed := [r["name"] for r in runs if not r["same_as_stored"]]:
        differences.append("harness.lostcheck.result computed again differs from the stored lost_result row in: "
                           + ", ".join(changed))
    if not table_matches:
        differences.append("`uv run python -m harness.lost table` on the run files does not reproduce every row "
                           f"of the table at {c('table')}.")

    # 1. Reset blackouts: the gateway reconnects; then the gap is replayed, or the view cleared.
    reset = [r for r in runs if r["kind"] in lostcheck.RESET_KINDS and r["valid"]]
    secs = [r["reconnect_s"] for r in reset]
    _, _, (lo, hi) = WORKLOG["reconnect"]

    def by_seed(kind: str) -> list[dict]:
        return sorted((r for r in reset if r["kind"] == kind), key=lambda r: r["seed"])

    def kinds(r: dict) -> list[str]:
        return [x["kind"] for x in r["result"]["stream_lines"]]

    def count(r: dict, key: str) -> int:
        return Counter(p.get("kind") for p in r["result"]["probes"])[key]

    repaired = by_seed("blackout-idle") + by_seed("blackout-reveal")
    idle_over = [count(r, "over") for r in by_seed("blackout-idle")]
    reveal_over = [count(r, "over") for r in by_seed("blackout-reveal")]
    noreplay = by_seed("blackout-noreplay")
    nr_under = [count(r, "under") for r in noreplay]
    nr_over = [count(r, "over") for r in noreplay]
    nr_mis = [r["result"]["counts"].get("misroute") for r in noreplay]
    replayed_ok = (len(repaired) == 6 and all(kinds(r) == ["replayed", "missed", "replayed"] for r in repaired)
                   and idle_over == WORKLOG["idle_over"][2] and reveal_over == [0, 0, 0])
    cleared_ok = (len(noreplay) == 3
                  and all({"missed", "replay_failed", "gap_unreplayable"} <= set(kinds(r)) for r in noreplay)
                  and nr_under == WORKLOG["noreplay_under"][2] and nr_over == [0, 0, 0]
                  and nr_mis == WORKLOG["noreplay_misroute"][2])
    new_port = sum(bool(r.get("new_local_port")) for r in reset)
    # A reading that ends less than POLL_S after the clock starts is the first, less than 2 * POLL_S the
    # first or second: every later reading starts after at least one more sleep.
    by_poll = secs and None not in secs and max(secs) < 2 * POLL_S
    if by_poll and (min(secs), max(secs)) == (lo, hi) and new_port == len(reset):
        text = (f"blackouts the connection notices (a reset) after which the gateway's connection to the engine "
                f"was open again on a new local port, in {len(secs)} of {len(secs)} runs: at the harness's first "
                f"or second poll, at most {_fmt(hi)} s after polling began, which is after the rule's removal and "
                f"a listing of the rules; the harness polls every {_fmt(POLL_S)} s, so {_fmt(hi)} s is an upper "
                "bound, not a reconnect time")
        keys = ["reconnect"]
        if replayed_ok:
            text += (f". With the replay reachable the gap was replayed once the engine published again "
                     f"({len(repaired)} runs; {', '.join(map(str, idle_over))} over-estimates before that in "
                     "blackout-idle)")
            keys += ["idle_repaired", "idle_over", "reveal_repaired"]
        if cleared_ok:
            text += (f"; with it blocked the victim's view was cleared ({len(noreplay)} runs: under-estimates "
                     f"{', '.join(map(str, nr_under))}, mis-routes {', '.join(map(str, nr_mis))}, no over-estimate)")
            keys += ["noreplay_cleared", "noreplay_under", "noreplay_misroute"]
        headline.append({
            "text": text,
            "value": f"{new_port} of {len(secs)}", "runs": len(secs),
            "source": f"run.blackout.reconnect_s (harness.lost.Runner.wait_connection, a reading every "
                      f"{_fmt(POLL_S)} s) and the gateway's local ports in run.blackout.conn.before and .after "
                      f"of the {len(secs)} reset runs in runs/lost; the stream_lines, probes[].kind and "
                      "counts.misroute of harness.lostcheck.result(...) on each",
            "worklog": c(*keys)})
        first = sorted(s for s in secs if s < POLL_S)
        second = sorted(s for s in secs if s >= POLL_S)
        differences.append(
            f"{c('reconnect')} says the gateway 'connected again within {_fmt(lo)} to {_fmt(hi)} s'. These are "
            f"the times at which the harness's poll first saw the new connection: {_fmt(first[0])} to "
            f"{_fmt(first[-1])} s in {len(first)} runs (the first poll, which ends before the first "
            f"{_fmt(POLL_S)} s sleep) and {_fmt(second[0])} to {_fmt(second[-1])} s in {len(second)} (the first "
            "or second poll), counted from after the rule's deletion and the listing that follows it; the "
            "connection may have been open earlier. They bound the reconnect from above; they do not measure it."
            if first and second else
            f"{c('reconnect')} says the gateway 'connected again within {_fmt(lo)} to {_fmt(hi)} s'. These are "
            "the times at which the harness's poll first saw the new connection, counted from after the rule's "
            "deletion and the listing that follows it; they bound the reconnect from above.")
    else:
        differences.append(f"Connection after the lift: the run files give run.blackout.reconnect_s {secs} s and "
                           f"a new local port in {new_port} of {len(reset)} valid reset runs; {c('reconnect')} "
                           f"reports {_fmt(lo)} to {_fmt(hi)} s, on a new local port.")
    if not replayed_ok:
        differences.append(f"Blackouts with the replay reachable: the run files give gateway lines "
                           f"{[kinds(r) for r in repaired]} and over-estimates {idle_over} (idle), {reveal_over} "
                           f"(reveal); {c('idle_repaired', 'reveal_repaired')} report a Missed line, the gap "
                           "replayed, 0, 1 and 1 over-estimates in blackout-idle and none in blackout-reveal.")
    if not cleared_ok:
        differences.append(f"blackout-noreplay: the run files give gateway lines {[kinds(r) for r in noreplay]}, "
                           f"under-estimates {nr_under}, over-estimates {nr_over} and mis-routes {nr_mis}; "
                           f"{c('noreplay_cleared', 'noreplay_misroute')} report a failed replay, a cleared view, "
                           "1, 2 and 3 under-estimates, no over-estimate and 2, 2 and 3 mis-routes.")

    # 2. halfopen: never noticed; over-estimates.
    half = sorted((r for r in runs if r["kind"] == "halfopen" and r["valid"]), key=lambda r: r["seed"])
    got = [(Counter(p.get("kind") for p in r["result"]["probes"])["over"], r["probes"]) for r in half]
    quiet = all([x["kind"] for x in r["result"]["stream_lines"]] == ["replayed"]
                and "Replayed 0 event batches from seq 0" in r["result"]["stream_lines"][0]["text"] for r in half)
    want = WORKLOG["halfopen_over"][2]
    over, probes = sum(o for o, _ in got), sum(n for _, n in got)
    if got == want and quiet:
        headline.append({
            "text": f"probes over-estimated under a half-open subscription ({', '.join(str(o) for o, _ in got)} of "
                    f"{got[0][1]} per run), which the gateway never noticed: no Missed, reconnect or replay line "
                    "after subscribing",
            "value": f"{over} of {probes}", "runs": len(half),
            "source": "harness.lostcheck.result(...)['counts']['type'] and ['stream_lines'] on "
                      "runs/lost/*-halfopen.jsonl and their gateway logs", "worklog": c("halfopen_quiet", "halfopen_over")})
    else:
        differences.append(f"halfopen: the run files give over-estimates per run {got} (over, probes) and "
                           f"only the subscribe-time replay line: {quiet}; {c('halfopen_over')} and "
                           f"{c('halfopen_quiet')} report {want} and no other line.")

    half_secs = [r["reconnect_s"] for r in half]
    if half and not any(r.get("new_local_port") for r in half):
        shown = ", ".join(_fmt(x) for x in half_secs if x is not None)
        waits = sorted({r.get("wait_s") for r in half} - {None})
        end = f"the end of its {_fmt(waits[0])} s wait" if len(waits) == 1 else "the end of its wait"
        differences.append(
            f"The halfopen runs also record run.blackout.reconnect_s ({shown} s). It is not a reconnect: the "
            "gateway's side still had the connection from before the blackout, on the same local port, at "
            f"{end} ({c('halfopen_same_port')}).")
    elif half:
        differences.append(f"halfopen: a run shows a new local port after the lift; {c('halfopen_same_port')} says "
                           "the gateway kept the connection it had before the blackout.")

    # 3. The REJECT reproduction.
    h = sum(repro_holds(r, "halfopen") for r in reject)
    k = sum(repro_holds(r, "control") for r in reject)
    nh = sum(r["mode"] == "halfopen" for r in reject)
    nk = sum(r["mode"] == "control" for r in reject)
    if (h, nh, k, nk) == (3, 3, 3, 3):
        headline.append({
            "text": "minimal reproductions with a REJECT rule where the gateway processed 0 batches from the engine "
                    "and scored 0 for prompts it held; 3 of 3 controls recovered",
            "value": "3 of 3", "runs": len(reject),
            "source": "the score, processed-count and RESULT lines of repro/halfopen-subscriber/repro.sh "
                      "(MODE=halfopen|control), read by harness.wrapup.lost.parse_repro",
            "worklog": c("reject_halfopen", "reject_control")})
    else:
        differences.append(f"REJECT reproduction: {h} of {nh} halfopen and {k} of {nk} control runs come out as "
                           f"{c('reject_halfopen', 'reject_control')} reports (3 of 3 each).")

    # 4. The partition.
    p = sum(repro_holds(r, "partition") for r in partition)
    pc = sum(repro_holds(r, "partition-control") for r in partition)
    np_ = sum(r["mode"] == "partition" for r in partition)
    npc = sum(r["mode"] == "partition-control" for r in partition)
    if (p, np_, pc, npc) == (3, 3, 3, 3):
        headline.append({
            "text": "partitions that outlast the engine's TCP retransmission timeout (tcp_retries2 5, 60 s) and leave "
                    "the same state: the engine's end gone at the lift, no events received; 3 of 3 controls (at 15) "
                    "received events",
            "value": "3 of 3", "runs": len(partition),
            "source": "the score, processed-count, lift and RESULT lines of repro/halfopen-subscriber/repro.sh "
                      "(MODE=partition|partition-control), read by harness.wrapup.lost.parse_repro",
            "worklog": c("partition", "partition_control")})
    else:
        differences.append(f"Partition: {p} of {np_} partition and {pc} of {npc} partition-control runs come out "
                           f"as {c('partition', 'partition_control')} reports (3 of 3 each).")

    # Derived: the cascade, and the last over-estimate after the lift.
    lost_by_lift = sum(len(r["cascade"]["lost_by_lift"]) for r in half)
    held = {r["seed"]: r["cascade"]["held_full"] for r in half if r["cascade"]["held_full"]}
    if lost_by_lift == WORKLOG["cascade_lost"][2] and held == WORKLOG["cascade_held"][2]:
        derived.append({
            "text": f"Of the {over} halfopen over-estimates, {lost_by_lift} were on prefixes the victim had lost "
                    f"blocks of by the lift; the other {over - lost_by_lift} (seed 1: probes "
                    f"{', '.join(map(str, held.get(1, [])))}; seed 2: probes {', '.join(map(str, held.get(2, [])))}) "
                    "were still held in full then",
            "method": "harness.kvevents.EngineRecord rebuilt from the victim's subscriber batches up to "
                      "run.blackout.seq_at_lift; held_blocks(probe token_ids, block_size) compared with "
                      "run.shared_blocks[prefix_id] (harness.wrapup.lost.cascade)",
            "worklog": c("cascade_lost", "cascade_held")})
    else:
        differences.append(f"halfopen cascade: {lost_by_lift} over-estimates lost blocks by the lift and "
                           f"{held} were held in full; {c('cascade_lost', 'cascade_held')} reports 6 and "
                           f"{WORKLOG['cascade_held'][2]}.")
    held_b = sum(len(r["cascade"]["held_full_b"]) for r in half)
    differences.append(f"{c('cascade_lost', 'cascade_held')} does not say what a prefix held in full is measured "
                       f"against. With the prefix's shared blocks (run.shared_blocks) the split is {lost_by_lift} and "
                       f"{over - lost_by_lift}; with the probe's full blocks of its whole prompt (B) it is "
                       f"{over - held_b} and {held_b}. No harness command prints this split.")
    last = [r["over_after_lift_s"][-1] for r in half if r["over_after_lift_s"]]
    want_last = WORKLOG["last_over_s"][2]
    tail_ok = [r["after_last_over"] for r in half] == [["match"] * 3, [], []]
    if len(last) == len(want_last) and all(abs(a - b) <= 0.5 for a, b in zip(last, want_last)) and tail_ok:
        derived.append({
            "text": f"The last over-estimate of each halfopen run came {', '.join(_fmt(s) for s in last)} s after "
                    "the lift; seeds 1 and 2 ended there, and in seed 0 three probes followed, all matches",
            "method": "the probe's request sent_utc minus the utc of the 'delete' step of the first rule in "
                      "run.blackout.log, for the last probe classified over by harness.lostcheck.result",
            "worklog": c("last_over_s")})
        differences.append(f"{c('last_over_s')} reports 49, 56 and 55 s after the lift with no time origin; from the "
                           f"rule's delete to the probe's send the run files give {', '.join(_fmt(s) for s in last)} s, "
                           "which round to those.")
    else:
        differences.append(f"halfopen: the last over-estimates come {last} s after the lift, followed by "
                           f"{[r['after_last_over'] for r in half]}; {c('last_over_s')} reports 49, 56 and 55 s, with "
                           "three matches after it in seed 0.")

    # Provenance.
    ok_image = [r for r in runs if r["gateway_problems"] == []]
    aibrix = sorted({r["pinned_commit"] for r in ok_image if r["pinned_commit"]})
    if len(ok_image) != n_lost:
        differences.append("The run's own gateway image check (harness.evict.gateway_image_problems) is not empty in: "
                           + ", ".join(r["name"] for r in runs if r["gateway_problems"] != []))
    if any(r["aibrix_commit"] != r["pinned_commit"] for r in runs):
        differences.append("aibrix_commit (the fork checkout's HEAD) differs from pinned_commit in some lost runs.")
    if not any(x.startswith(WORKLOG["gateway"][2]) for x in aibrix):
        differences.append(f"The run files' gateway commit {aibrix} is not the {WORKLOG['gateway'][2]} that "
                           f"{c('gateway')} names.")
    image_ids = {r["image_id"].rsplit(":", 1)[-1] for r in runs}
    repro_ids = {r["image_id"] for r in reject + partition}
    differences.append(
        "The gateway image's tag (nightly) names no commit. In the lost-event runs the AIBrix commit is the run "
        "row's pinned_commit, which each run's own check (harness.evict.gateway_image_problems, empty in "
        f"{len(ok_image)} of {n_lost} runs) tied to the running gateway's image ID; {c('gateway')} names the same "
        "commit. The repro.sh outputs record only that image ID and no AIBrix commit"
        + ("; theirs is the same image ID as the lost-event runs'." if repro_ids == image_ids and len(image_ids) == 1
           else "; theirs is NOT the image ID of the lost-event runs."))
    harness = sorted({r["harness"].get("commit") for r in runs if r["harness"].get("commit")})
    if any(r["harness"].get("changed") for r in runs):
        differences.append("Some lost-event runs record harness files changed from their commit.")
    differences.append(
        "The repro.sh outputs record no harness or script commit. The partition runs' script commit baaa57c comes "
        f"from {c('partition_script')} only; the counted REJECT runs (05:18Z to 05:37Z) ran before repro.sh was first "
        "committed (2bd3ceb, 05:37:45Z), and WORKLOG names no script commit for them.")
    hardware_source = (f"{c('hardware')} (the lost-event runs; {c('reject_setup')} and {c('partition_setup')} give "
                       "the same cluster and engines, without the block override, for the reproduction and "
                       "partition runs); not recorded in the run files")
    differences.append(
        f"The hardware is not recorded in the run files; it is quoted from {c('hardware')}, and from "
        f"{c('partition_setup')} and {c('reject_setup')} for the reproduction and partition runs.")

    return {
        "experiment": EXPERIMENT,
        "finding": FINDING,
        "headline": headline,
        "runs": n_lost + len(reject) + len(partition),
        "aibrix": aibrix,
        "harness": harness,
        "hardware": HARDWARE,
        "hardware_source": hardware_source,
        "run_files": run_files,
        "command": common.command(EXPERIMENT),
        "differences": differences,
        "derived": derived,
    }


def summarize(repo: Path = common.REPO) -> dict:
    """The lost-events summary, computed from RUN_FILES under `repo`. The WORKLOG
    lines it cites must each be there exactly once in their entry."""
    paths = common.resolve_run_files(RUN_FILES, repo)
    worklog = Worklog.read(repo)
    if problems := worklog_problems(worklog):
        raise Stop(2, "the WORKLOG lines this summary cites are not found, nothing written:\n" + "\n".join(problems))
    lost_paths = [repo / f for f in LOST_FILES]
    runs = [lost_run(p) for p in lost_paths]
    reject = [parse_repro((repo / f).read_text()) for f in REJECT_FILES]
    partition = [parse_repro((repo / f).read_text()) for f in PARTITION_FILES]
    files = [common.run_file_entry(p, repo) for p in paths]
    return assemble(runs, reject, partition, files, table_rows_in_worklog(lost_paths, repo), worklog)
