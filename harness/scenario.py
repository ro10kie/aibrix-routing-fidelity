"""Fault scenarios: warm the caches, inject a fault into one engine, replay the
same shared prefixes again, and classify every request (harness.compare).

    warm    sessions over the shared prefixes, all turns
    fault   restart_container, crash_engine, pause_engine or delete_pod on
            the pod that served prefix 0 (harness/faults.py), or
            inplace_image_update, which restarts every engine in place
    after   new sessions over the same prefixes, all turns

If the gateway forgets a restarted engine's cache in time, the "after" requests
routed to that engine match the engine's real hits. If it keeps the stale
entries, they show up as "over" (docs/design.md, section 4).

Three more scenarios (docs/design.md, section 4) measure what happens inside
the window between an in-place restart and the restarted engine's first event
batch. They share one warm phase:

    warm    K distinct prefixes, each sent twice in a row, in a seed-shuffled
            order; the pod that serves the second request holds the prefix.
            The prefix text depends on the seed, so placements vary by run.
    fault   --burst-fault (restart_container by default; delete_pod is the
            control) on the pod that holds the most prefixes, the victim

and then:

    burst   one new request per prefix, all K sent at the same moment
    stream  open-loop requests at --rate per second for --stream-s seconds,
            round-robin over the K prefixes
    idle    no request for --idle-s seconds, then one request per prefix the
            victim held, sequentially

A fourth answers whether the restarted engine's first event batch can be lost
under load (docs/design.md, section 4, "Lost first batch after a restart"):

    load    open-loop requests at --rate per second, round-robin over the K
            prefixes, from --lead-s seconds before restart_container until
            --after-s seconds after the victim is Ready. The gateway must log
            zmq_client.go at verbosity 5 (cluster/aibrix-kvsync-blend-v5): the
            run reports the victim's first event batch after the restart and
            whether the seq-0 reset came before it.

Burst and stream requests overlap, so their engine hit comes from the
response's cached_tokens (e_source), and two checks tie it to the hit counters.

Every run file ends with a verification row: the validity checks, the stale
requests and the gateway's log pattern per faulted pod of docs/design.md,
section 5.7 (harness/verify.py).

Usage:
    uv run python -m harness.scenario restart_container --seed 0
    uv run python -m harness.scenario delete_pod --seed 0
    uv run python -m harness.scenario crash_engine --seed 0
    uv run python -m harness.scenario pause_engine --seed 0
    uv run python -m harness.scenario restart_container --fault-container sidecar --seed 0
                                        (after kubectl apply -k cluster/vllm-sidecar)
    uv run python -m harness.scenario inplace_image_update --engine-selector app=vllm-smollm2-ss \
        --ready-timeout-s 900 --seed 0      (after cluster/vllm-stormservice/up.sh)
    uv run python -m harness.scenario burst --seed 0
    uv run python -m harness.scenario burst --burst-fault delete_pod --seed 0
    uv run python -m harness.scenario stream --rate 4 --seed 0
    uv run python -m harness.scenario idle --seed 0
    uv run python -m harness.scenario load --rate 2 --ready-timeout-s 900 --seed 0
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from harness import faults, verify
from harness.cluster import Kube, klog_time, local_image_id
from harness.compare import compare_run, warm_not_match
from harness.replay import (add_workload_args, attach_gateway_views, gateway_port, replay_requests,
                            run_meta, send_chat, write_run)
from harness.verify import routed_utc
from harness.workload import build_sessions, interleaved_order

FAULTS = {"restart_container": faults.restart_container, "delete_pod": faults.delete_pod,
          "crash_engine": faults.crash_engine, "pause_engine": faults.pause_engine,
          "inplace_image_update": faults.inplace_image_update}
WINDOW_FAULTS = ("delete_pod", "restart_container")
# Gateway log lines about subscriptions and event-stream resets, kept for the analysis.
GATEWAY_EVENT = re.compile(r"Subscribed|Unsubscribed|restarted|resetting|Missed|gap|Replayed|disconnect|purg", re.I)


def renumber(sessions, offset: int):
    for s in sessions:
        s.session_id += offset
    return sessions


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def prefix_holders(records: list[dict]) -> dict[int, str]:
    """The pod that served the last successful warm request of each prefix."""
    holders = {}
    for r in records:
        if r["status"] == 200 and r.get("target_pod"):
            holders[r["prefix_id"]] = r["target_pod"]
    return holders


def pick_victim(holders: dict[int, str]) -> str:
    """The pod that holds the most prefixes; ties go to the first name."""
    counts = Counter(holders.values())
    return min(counts, key=lambda pod: (-counts[pod], pod))


def warm_check(records: list[dict]) -> list[dict]:
    """Sequential requests whose cached_tokens differ from their hit-counter delta."""
    bad = []
    for r in records:
        if r["status"] != 200:
            continue
        delta = (r["engines"].get(r["target_pod"]) or {}).get("hit_tokens")
        if r.get("cached_tokens") is None or delta is None or int(delta) != int(r["cached_tokens"]):
            bad.append({"index": r["index"], "cached_tokens": r.get("cached_tokens"), "hit_delta": delta})
    return bad


def fresh_check(records: list[dict]) -> list[int]:
    """Prefixes whose first successful warm request already hit an engine's cache.

    Engines keep their caches between runs, so a prefix used by an earlier run
    can still be held by a pod that this run did not place it on. The first
    request of a new prefix reuses nothing (cached_tokens == 0): the text the
    chat template puts before the prefix is shorter than one block.
    """
    seen, stale = set(), []
    for r in records:
        if r["status"] != 200 or r["prefix_id"] in seen:
            continue
        seen.add(r["prefix_id"])
        if r.get("cached_tokens") != 0:  # None (not reported) fails too
            stale.append(r["prefix_id"])
    return stale


def default_salt(args, auto_blend: bool) -> str:
    """Prefix salt: one per gateway blend setting, scenario, fault, rate and seed,
    so experiments on the same engines do not share prefixes."""
    rate = f"-rate{args.rate:g}" if args.fault in ("stream", "load") else ""
    blend = "blend-" if auto_blend else ""
    return f"{blend}{args.fault}-{args.burst_fault}{rate}-seed{args.seed}"


def burst_check(records: list[dict], hit_delta: dict[str, float]) -> dict[str, dict]:
    """Per pod: the burst's summed cached_tokens against the pod's hit-counter delta."""
    out = {}
    for pod, delta in hit_delta.items():
        summed = sum(int(r.get("cached_tokens") or 0) for r in records
                     if r["status"] == 200 and r.get("target_pod") == pod)
        out[pod] = {"cached_tokens_sum": summed, "hit_delta": delta, "ok": int(delta) == summed}
    return out


def seconds_between(later_utc: str, earlier_utc: str) -> float:
    return round((datetime.fromisoformat(later_utc) - datetime.fromisoformat(earlier_utc)).total_seconds(), 3)


def _send_one(port, s, model, max_tokens, index, phase, ready_utc, **extra) -> dict:
    sent = _now()
    res = send_chat(port, model, s.messages_for_turn(0), max_tokens)
    return {"type": "request", "index": index, "phase": phase, "e_source": "cached_tokens",
            "session": s.session_id, "turn": 0, "prefix_id": s.prefix_id, **res,
            "sent_utc": sent, "done_utc": _now(), "since_ready_s": seconds_between(sent, ready_utc), **extra}


def send_burst(port: int, sessions, model: str, max_tokens: int, start_index: int, ready_utc: str) -> list[dict]:
    """Send turn 0 of every session at the same moment, one thread each."""
    barrier = threading.Barrier(len(sessions))

    def one(offset_session):
        offset, s = offset_session
        barrier.wait()
        return _send_one(port, s, model, max_tokens, start_index + offset, "burst", ready_utc)

    with ThreadPoolExecutor(max_workers=len(sessions)) as pool:
        return list(pool.map(one, enumerate(sessions)))


def send_stream(port: int, sessions, model: str, max_tokens: int, rate: float, start_index: int,
                ready_utc: str) -> list[dict]:
    """Send turn 0 of session i at i/rate seconds, open-loop: no request waits for an earlier one."""
    t0 = time.monotonic() + 0.2

    def one(offset, s):
        scheduled = offset / rate
        time.sleep(max(0.0, t0 + scheduled - time.monotonic()))
        return _send_one(port, s, model, max_tokens, start_index + offset, "stream", ready_utc,
                         scheduled_s=round(scheduled, 3))

    with ThreadPoolExecutor(max_workers=len(sessions)) as pool:
        futures = [pool.submit(one, i, s) for i, s in enumerate(sessions)]
        return [f.result() for f in futures]


def publisher_resets(lines: list[str], pod: str, year: int) -> list[str]:
    """Gateway times of its 'KV event publisher <ns>/<pod> restarted' lines."""
    return [t for line in lines
            if re.search(r"KV event publisher \S+/" + re.escape(pod) + r" restarted", line)
            and (t := klog_time(line, year))]


def window_summary(results: list[dict], records: list[dict], phase: str, victim: str, cold_pod: str,
                   held: list[int], reset_utc: str | None) -> dict:
    """What a burst or stream run reports (docs/design.md, section 4).

    - held_routed_to_cold: phase requests for a prefix the victim held that went
      to the cold pod (the restarted victim, or the replacement of a deleted one);
    - routed_before_reset: phase requests the gateway routed before the victim's
      first publisher reset after the fault, and how many of them were over on
      the victim. Both times are the gateway's log times, so the laptop's clock
      does not enter. None when no reset was logged (always so for delete_pod).
    - over_elsewhere: overs on any other pod. In a stream a prefix repeats, and a
      repeat routed while the earlier request is still running can be over
      without any stale state.
    """
    by_index = {r["index"]: r for r in records}
    rows = [(r, by_index[r["index"]]) for r in results if r["phase"] == phase]
    held_rows = [(c, r) for c, r in rows if r["prefix_id"] in held]
    routed = [routed_utc(r) for _, r in rows if routed_utc(r)]
    first_routed = min(routed, key=datetime.fromisoformat, default=None)
    out = {
        "type": "summary", "phase": phase, "victim": victim, "cold_pod": cold_pod, "victim_prefixes": held,
        "counts": dict(Counter(c["kind"] for c, _ in rows)),
        "gateway_record_kinds": dict(Counter(r["gateway"][-1].get("msg") for _, r in rows if r.get("gateway"))),
        "over_on_victim": sum(1 for c, _ in rows if c["kind"] == "over" and c["target_pod"] == victim),
        "over_elsewhere": sum(1 for c, _ in rows if c["kind"] == "over" and c["target_pod"] != victim),
        "held_requests": len(held_rows),
        "held_routed_to_cold": sum(1 for c, _ in held_rows if c["target_pod"] == cold_pod),
        "reset_utc": reset_utc,
        "first_routed_utc": first_routed,
        "first_routed_to_reset_s": None, "routed_before_reset": None, "over_on_victim_before_reset": None,
    }
    if reset_utc:
        reset = datetime.fromisoformat(reset_utc)
        before = [(c, r) for c, r in rows if routed_utc(r) and datetime.fromisoformat(routed_utc(r)) < reset]
        out.update(
            first_routed_to_reset_s=seconds_between(reset_utc, first_routed) if first_routed else None,
            routed_before_reset=len(before),
            over_on_victim_before_reset=sum(1 for c, _ in before if c["kind"] == "over" and c["target_pod"] == victim))
    return out


def warm_order(sessions, seed: int) -> list[tuple[int, int]]:
    """Each session's turn 0 twice in a row, sessions in a seed-shuffled order."""
    ids = [s.session_id for s in sessions]
    random.Random(f"warm-order-{seed}").shuffle(ids)
    return [(sid, 0) for sid in ids for _ in range(2)]


def warm_and_fault(kube: Kube, port: int, engines, args, warm) -> tuple[list[dict], dict, str, list[int]]:
    """Warm K prefixes, then inject args.burst_fault into the pod that holds the most of them."""
    records = replay_requests(kube, port, engines, warm, warm_order(warm, args.seed), args.model,
                              args.max_tokens, phase="warm")
    holders = prefix_holders(records)
    victim = pick_victim(holders)
    held = sorted(p for p, pod in holders.items() if pod == victim)
    print(f"\n-- {args.burst_fault} on {victim} (holds prefixes {held}) --")
    if args.burst_fault == "delete_pod":
        fault = faults.delete_pod(kube, victim, args.engine_selector, timeout_s=args.ready_timeout_s)
    else:
        fault = faults.restart_container(kube, victim, timeout_s=args.ready_timeout_s)
    fault.update(prefix_holders=holders, victim_prefixes=held)
    print(f"   ready at {fault['ready_utc']}")
    return records, fault, victim, held


def start_run(kube: Kube, engines, args, started: datetime, kind: str) -> dict:
    """The run row, with the gateway image the run states and a snapshot of the
    cluster, for the validity checks (harness/verify.py)."""
    run = run_meta(kube, engines, args, started, kind)
    if args.gateway_image:
        image = f"aibrix/gateway-plugins:{args.gateway_image}"
        run["expected_gateway"] = {"tag": args.gateway_image, "image": image, "image_id": local_image_id(image)}
    else:
        run["expected_gateway"] = None
    run["snapshot_start"] = kube.cluster_snapshot(args.engine_selector)
    return run


def append_verification(kube: Kube, args, path: Path, rows: list[dict], checks: dict, started: datetime,
                        first_per_prefix: bool = False) -> dict:
    """Append the checks of docs/design.md, section 5.7 (harness/verify.py) to the
    run file. An error here is recorded as an invalid run, not raised: the
    scenario's own rows are already written."""
    try:
        end = kube.cluster_snapshot(args.engine_selector)
        results, _ = compare_run(rows)
        lines = kube.gateway_logs(rows[0]["started_utc"])
        row = verify.verification(rows, checks, results, lines, end, started.year, first_per_prefix)
    except Exception as e:  # any failure makes the run invalid, and is kept
        row = {"type": "verification", "valid": False, "checks_ok": bool(checks.get("ok")),
               "problems": [f"verification failed: {type(e).__name__}: {e}"], "patterns": {},
               "after_fault_counts": {}, "faulted_pod_counts": {}, "stale": None, "stale_scores": None}
    with path.open("a") as f:
        f.write(json.dumps(row) + "\n")
    print(f"\nverification: valid={row['valid']} problems={row['problems']}")
    print(f"   stale on pods whose engine restarted: {row['stale']}")
    for pod, p in row["patterns"].items():
        print(f"   {pod}: log pattern {p['pattern']} {p['lines']}")
    return row


def finish_run(kube: Kube, args, run: dict, fault: dict, started: datetime, extra_rows: list[dict],
               records: list[dict], name: str) -> tuple[list[dict], Path]:
    run["requests_without_gateway_record"] = attach_gateway_views(kube, records, run["started_utc"])
    lines = kube.gateway_logs(run["started_utc"])
    fault["gateway_log"] = [line for line in lines if GATEWAY_EVENT.search(line)]
    # injected_utc is this machine's time and the resets are the gateway's; the
    # restart takes far longer than any clock skew (run["node_clock_skew_s"]).
    after_fault = [t for t in publisher_resets(lines, fault["pod"], started.year)
                   if datetime.fromisoformat(t) > datetime.fromisoformat(fault["injected_utc"])]
    fault["publisher_resets_utc"] = after_fault
    rows = [run, fault, *extra_rows, *records]
    return rows, write_run(args.out, started, name, rows)


def run_window(kube: Kube, engines, args) -> int:
    """The burst and stream scenarios: warm, fault, then requests inside the window."""
    k = args.burst_prefixes
    salt = args.prefix_salt
    started = datetime.now(timezone.utc)
    run = start_run(kube, engines, args, started, f"scenario:{args.fault}")
    warm = build_sessions(k, k, 1, args.facts, args.seed, prefix_salt=salt)
    n = k if args.fault == "burst" else round(args.rate * args.stream_s)
    phase_sessions = renumber(build_sessions(n, k, 1, args.facts, args.seed + 1, prefix_salt=salt), 1000)

    with gateway_port(kube) as port:
        records, fault, victim, held = warm_and_fault(kube, port, engines, args, warm)
        print(f"   settling {args.settle_s}s\n")
        time.sleep(args.settle_s)
        fault["settle_s"] = args.settle_s
        cold_pod = fault.get("replacement", victim)

        engines_after = kube.pods(args.engine_selector)
        before = {p.name: kube.engine_counters(p.name) for p in engines_after}
        if args.fault == "burst":
            phase_records = send_burst(port, phase_sessions, args.model, args.max_tokens, len(records),
                                       fault["ready_utc"])
        else:
            phase_records = send_stream(port, phase_sessions, args.model, args.max_tokens, args.rate, len(records),
                                        fault["ready_utc"])
        after = {p.name: kube.engine_counters(p.name) for p in engines_after}
        records += phase_records

    hit = "vllm:prefix_cache_hits_total"
    warm_records = [r for r in records if r["phase"] == "warm"]
    checks = {"type": "checks", "warm_mismatches": warm_check(warm_records),
              "stale_prefixes": fresh_check(warm_records),
              "phase": burst_check(phase_records, {n: after[n][hit] - before[n][hit] for n in after})}
    checks["ok"] = (not checks["warm_mismatches"] and not checks["stale_prefixes"]
                    and all(c["ok"] for c in checks["phase"].values()))
    rows, path = finish_run(kube, args, run, fault, started, [checks], records, f"scenario-{args.fault}")

    for r in phase_records:
        print(f"{r['index']:4d} {r['phase']} p{r['prefix_id']} {r['status']} -> {r['target_pod']} "
              f"cached={r['cached_tokens']} since_ready={r['since_ready_s']}s")
    print(f"\nchecks: warm mismatches={len(checks['warm_mismatches'])}, "
          f"stale prefixes={checks['stale_prefixes']}, per pod={checks['phase']}")
    print(f"publisher resets of {fault['pod']} after the fault: {fault['publisher_resets_utc']}")
    if not checks["ok"]:
        append_verification(kube, args, path, rows, checks, started)
        print(f"\nRUN FAILED a consistency check; not classified (docs/design.md, section 4). wrote {path}")
        return 2

    results, _ = compare_run(rows)
    resets = fault["publisher_resets_utc"]
    summary = window_summary(results, records, phase_records[0]["phase"], victim, cold_pod, held,
                             resets[0] if resets else None)
    summary.update(fault=args.burst_fault, rate=args.rate if args.fault == "stream" else None, k=k)
    with path.open("a") as f:
        f.write(json.dumps(summary) + "\n")
    print()
    for r in results:
        if r["phase"] != "warm":
            detail = f"B={r['B']} G={r['G']} E={r['E']}" if "B" in r else r.get("reason", "")
            print(f"{r['index']:4d} {r['phase']} {r['kind']:5s} {r['target_pod']} {detail}")
    print("\n" + json.dumps({k2: v for k2, v in summary.items() if k2 != "type"}))
    append_verification(kube, args, path, rows, checks, started)
    print(f"wrote {path}")
    return 0


def run_idle(kube: Kube, engines, args) -> int:
    """Warm, restart, leave every engine idle for args.idle_s, then ask for the victim's prefixes."""
    k = args.burst_prefixes
    salt = args.prefix_salt
    started = datetime.now(timezone.utc)
    run = start_run(kube, engines, args, started, "scenario:idle")
    warm = build_sessions(k, k, 1, args.facts, args.seed, prefix_salt=salt)
    later = renumber(build_sessions(k, k, 1, args.facts, args.seed + 1, prefix_salt=salt), 1000)

    with gateway_port(kube) as port:
        records, fault, victim, held = warm_and_fault(kube, port, engines, args, warm)
        print(f"   idle {args.idle_s}s\n")
        time.sleep(args.idle_s)
        fault["idle_s"] = args.idle_s
        after_start = _now()
        later = [s for s in later if s.prefix_id in held]
        records += replay_requests(kube, port, kube.pods(args.engine_selector), later,
                                   [(s.session_id, 0) for s in later], args.model, args.max_tokens,
                                   phase="after_idle", start_index=len(records))

    warm_records = [r for r in records if r["phase"] == "warm"]
    checks = {"type": "checks", "warm_mismatches": warm_check(warm_records),
              "stale_prefixes": fresh_check(warm_records)}
    checks["ok"] = not checks["warm_mismatches"] and not checks["stale_prefixes"]
    rows, path = finish_run(kube, args, run, fault, started, [checks], records, "scenario-idle")
    print(f"\nchecks: warm mismatches={len(checks['warm_mismatches'])}, stale prefixes={checks['stale_prefixes']}")
    print(f"publisher resets of {fault['pod']} after the fault: {fault['publisher_resets_utc']}")
    if not checks["ok"]:
        append_verification(kube, args, path, rows, checks, started)
        print(f"\nRUN FAILED a consistency check; not classified (docs/design.md, section 4). wrote {path}")
        return 2
    results, _ = compare_run(rows)
    resets = fault["publisher_resets_utc"]
    after_idle = [r for r in results if r["phase"] == "after_idle"]
    first = after_idle[0] if after_idle else None
    summary = {"type": "summary", "phase": "after_idle", "victim": victim, "victim_prefixes": held,
               "idle_s": args.idle_s, "after_start_utc": after_start,
               "reset_during_idle": any(datetime.fromisoformat(t) < datetime.fromisoformat(after_start)
                                        for t in resets),
               "reset_utc": resets[0] if resets else None,
               "first": first, "counts": dict(Counter(r["kind"] for r in after_idle))}
    with path.open("a") as f:
        f.write(json.dumps(summary) + "\n")
    for r in after_idle:
        detail = f"B={r['B']} G={r['G']} E={r['E']}" if "B" in r else r.get("reason", "")
        print(f"{r['index']:4d} after_idle {r['kind']:5s} {r['target_pod']} {detail}")
    print("\n" + json.dumps({k2: v for k2, v in summary.items() if k2 != "type"}))
    append_verification(kube, args, path, rows, checks, started)
    print(f"wrote {path}")
    return 0

# The gateway's log lines about one pod's event stream (pkg/cache/kvcache/zmq_client.go).
# "processed" and "skipped" are logged at verbosity 5 only.
_STREAM_LINES = {
    "reset": r"KV event publisher \S+/{pod} restarted",
    "processed": r"Processed event batch (\d+) from \S+/{pod}\s",
    "skipped": r"Skipping duplicate or stale event batch (\d+) from \S+/{pod}\s",
    "missed": r"Missed (\d+) events for \S+/{pod}\s",
    "gap_reset": r"Sequence gap for \S+/{pod}\s(?:outgrew|could not)",
}


def stream_events(lines: list[str], pod: str, year: int) -> list[dict]:
    """The pod's event-stream lines in log order: kind, the number in the line (the
    batch sequence, or the missed count), and the gateway's time."""
    patterns = {k: re.compile(v.format(pod=re.escape(pod))) for k, v in _STREAM_LINES.items()}
    events = []
    for line in lines:
        for kind, pattern in patterns.items():
            m = pattern.search(line)
            if m:
                events.append({"kind": kind, "n": int(m.group(1)) if m.groups() else None,
                               "utc": klog_time(line, year)})
                break
    return events


def first_batch_check(events: list[dict], injected_utc: str, victim_served: int) -> dict:
    """Whether the restarted engine's stream started with a seq-0 reset.

    Only lines logged after the injection count. The reset is logged before the
    "Processed event batch 0" line of the batch that caused it (applyEventBatch
    runs before processMessage logs). missing_reset is True when the first batch
    after the restart was skipped or not seq 0, or came before any reset, or when
    no batch was logged although the engine served requests; None when the engine
    served nothing and logged nothing, so there is nothing to judge.
    """
    injected = datetime.fromisoformat(injected_utc)
    after = [e for e in events if e["utc"] and datetime.fromisoformat(e["utc"]) > injected]
    batches = [i for i, e in enumerate(after) if e["kind"] in ("processed", "skipped")]
    resets = [i for i, e in enumerate(after) if e["kind"] == "reset"]
    first = after[batches[0]] if batches else None
    if first is None:
        missing = True if victim_served else None
    else:
        missing = not (first["kind"] == "processed" and first["n"] == 0 and resets and resets[0] < batches[0])
    return {
        "first_batch": first,
        "reset_utc": after[resets[0]]["utc"] if resets else None,
        "resets": len(resets),
        "skipped": sum(1 for e in after if e["kind"] == "skipped"),
        "missed": [e["n"] for e in after if e["kind"] == "missed"],
        "gap_resets": sum(1 for e in after if e["kind"] == "gap_reset"),
        "missing_reset": missing,
    }


def send_load(port: int, sessions, model: str, max_tokens: int, rate: float, start_index: int,
              stop: threading.Event, out: list[dict]) -> None:
    """Send turn 0 of session i at i/rate seconds, one thread per request (open-loop),
    until stop is set; then wait for the requests in flight. Records go to out."""
    t0 = time.monotonic() + 0.2
    lock = threading.Lock()
    threads = []

    def one(offset, s, scheduled):
        sent = _now()
        res = send_chat(port, model, s.messages_for_turn(0), max_tokens)
        rec = {"type": "request", "index": start_index + offset, "phase": "load", "e_source": "cached_tokens",
               "session": s.session_id, "turn": 0, "prefix_id": s.prefix_id, **res,
               "sent_utc": sent, "done_utc": _now(), "scheduled_s": round(scheduled, 3)}
        with lock:
            out.append(rec)

    for offset, s in enumerate(sessions):
        scheduled = offset / rate
        if stop.wait(max(0.0, t0 + scheduled - time.monotonic())):
            break
        th = threading.Thread(target=one, args=(offset, s, scheduled), daemon=True)
        th.start()
        threads.append(th)
    else:
        raise RuntimeError(f"load ran out of sessions ({len(sessions)}) before it was stopped")
    for th in threads:
        th.join()
    out.sort(key=lambda r: r["index"])


def load_check(records: list[dict], victim: str, injected_utc: str, before: dict[str, float],
               after: dict[str, float]) -> dict[str, dict]:
    """Per pod: the load phase's summed cached_tokens against the hit counter.

    The victim's counter starts again from zero when its engine restarts, so for
    the victim the counter after the load is compared with the requests it
    received after the injection; for the other pods, the counter's change over
    the load with all their requests.
    """
    injected = datetime.fromisoformat(injected_utc)
    out = {}
    for pod in after:
        mine = [r for r in records if r["status"] == 200 and r.get("target_pod") == pod]
        if pod == victim:
            mine = [r for r in mine if datetime.fromisoformat(r["sent_utc"]) > injected]
            counted = after[pod]
        else:
            counted = after[pod] - before[pod]
        summed = sum(int(r.get("cached_tokens") or 0) for r in mine)
        out[pod] = {"cached_tokens_sum": summed, "hit_counter": counted, "ok": int(counted) == summed}
    return out


def run_load(kube: Kube, engines, args) -> int:
    """Warm, then keep requests flowing across a restart of the pod holding the most prefixes."""
    k = args.burst_prefixes
    salt = args.prefix_salt
    started = datetime.now(timezone.utc)
    run = start_run(kube, engines, args, started, "scenario:load")
    warm = build_sessions(k, k, 1, args.facts, args.seed, prefix_salt=salt)
    n_max = int(args.rate * (args.lead_s + args.ready_timeout_s + args.after_s + 60)) + 1
    load_sessions = renumber(build_sessions(n_max, k, 1, args.facts, args.seed + 1, prefix_salt=salt), 1000)
    hit = "vllm:prefix_cache_hits_total"

    with gateway_port(kube) as port:
        records = replay_requests(kube, port, engines, warm, warm_order(warm, args.seed), args.model,
                                  args.max_tokens, phase="warm")
        holders = prefix_holders(records)
        victim = pick_victim(holders)
        held = sorted(p for p, pod in holders.items() if pod == victim)
        before = {p.name: kube.engine_counters(p.name)[hit] for p in engines}
        load_records: list[dict] = []
        stop = threading.Event()
        sender = threading.Thread(target=send_load, args=(port, load_sessions, args.model, args.max_tokens,
                                                          args.rate, len(records), stop, load_records))
        sender.start()
        print(f"\n-- load at {args.rate}/s; restart_container on {victim} (holds {held}) in {args.lead_s}s --")
        time.sleep(args.lead_s)
        try:
            fault = faults.restart_container(kube, victim, timeout_s=args.ready_timeout_s)
            print(f"   ready at {fault['ready_utc']}; load continues {args.after_s}s")
            time.sleep(args.after_s)
        finally:
            stop.set()
            sender.join()
        after = {p.name: kube.engine_counters(p.name)[hit] for p in kube.pods(args.engine_selector)}
    fault.update(prefix_holders=holders, victim_prefixes=held, lead_s=args.lead_s, after_s=args.after_s)
    for r in load_records:
        r["since_ready_s"] = seconds_between(r["sent_utc"], fault["ready_utc"])
    records += load_records

    warm_records = [r for r in records if r["phase"] == "warm"]
    checks = {"type": "checks", "warm_mismatches": warm_check(warm_records),
              "stale_prefixes": fresh_check(warm_records),
              "phase": load_check(load_records, victim, fault["injected_utc"], before, after)}
    checks["ok"] = (not checks["warm_mismatches"] and not checks["stale_prefixes"]
                    and all(c["ok"] for c in checks["phase"].values()))
    rows, path = finish_run(kube, args, run, fault, started, [checks], records, "scenario-load")
    lines = kube.gateway_logs(run["started_utc"])
    served = sum(1 for r in load_records if r["status"] == 200 and r.get("target_pod") == victim
                 and r["since_ready_s"] >= 0)
    stream = first_batch_check(stream_events(lines, victim, started.year), fault["injected_utc"], served)
    print(f"\nchecks: warm mismatches={len(checks['warm_mismatches'])}, "
          f"stale prefixes={checks['stale_prefixes']}, per pod={checks['phase']}")
    if not checks["ok"]:
        append_verification(kube, args, path, rows, checks, started, first_per_prefix=True)
        print(f"\nRUN FAILED a consistency check; not classified (docs/design.md, section 4). wrote {path}")
        return 2

    results, _ = compare_run(rows)
    by_index = {r["index"]: r for r in records}
    injected = datetime.fromisoformat(fault["injected_utc"])
    reset = datetime.fromisoformat(stream["reset_utc"]) if stream["reset_utc"] else None
    after_fault = [(c, by_index[c["index"]]) for c in results if c["phase"] == "load"
                   and routed_utc(by_index[c["index"]])
                   and datetime.fromisoformat(routed_utc(by_index[c["index"]])) > injected]
    before_reset = [(c, r) for c, r in after_fault
                    if reset is None or datetime.fromisoformat(routed_utc(r)) < reset]
    after_reset = [(c, r) for c, r in after_fault
                   if reset is not None and datetime.fromisoformat(routed_utc(r)) >= reset]
    summary = {"type": "summary", "phase": "load", "victim": victim, "victim_prefixes": held, "rate": args.rate,
               "k": k, "load_requests": len(load_records),
               "load_failed": sum(1 for r in load_records if r["status"] != 200),
               "victim_served_after_ready": served, **stream,
               "counts": dict(Counter(c["kind"] for c in results if c["phase"] == "load")),
               # Failed requests count no more: on main 1ec8682d, a 503 from the dying
               # engine carries its target-pod header and a routing record.
               "routed_to_victim_before_reset": sum(1 for c, r in before_reset
                                                    if c["target_pod"] == victim and r["status"] == 200),
               "over_on_victim_before_reset": sum(1 for c, _ in before_reset
                                                  if c["kind"] == "over" and c["target_pod"] == victim),
               "over_on_victim_after_reset": sum(1 for c, _ in after_reset
                                                 if c["kind"] == "over" and c["target_pod"] == victim)}
    with path.open("a") as f:
        f.write(json.dumps(summary) + "\n")
    print("\n" + json.dumps({k2: v for k2, v in summary.items() if k2 != "type"}))
    append_verification(kube, args, path, rows, checks, started, first_per_prefix=True)
    print(f"wrote {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run a fault scenario and classify every request.")
    ap.add_argument("fault", choices=sorted([*FAULTS, "burst", "stream", "idle", "load"]))
    ap.add_argument("--settle-s", type=float, default=5.0,
                    help="seconds to wait after the faulted engine is ready, before the 'after' phase")
    ap.add_argument("--burst-prefixes", type=int, default=12,
                    help="K, the number of prefixes in the burst, stream and idle scenarios")
    ap.add_argument("--burst-fault", choices=WINDOW_FAULTS, default="restart_container",
                    help="fault in the burst, stream and idle scenarios (delete_pod is the A3 control)")
    ap.add_argument("--rate", type=float, default=1.0, help="stream: requests per second")
    ap.add_argument("--stream-s", type=float, default=15.0, help="stream: seconds of requests")
    ap.add_argument("--idle-s", type=float, default=300.0, help="idle: seconds with no request after Ready")
    ap.add_argument("--lead-s", type=float, default=10.0, help="load: seconds of load before the restart")
    ap.add_argument("--after-s", type=float, default=60.0, help="load: seconds of load after the victim is Ready")
    ap.add_argument("--ready-timeout-s", type=float, default=300.0,
                    help="how long to wait for the faulted engine to be Ready again; the kubelet's restart "
                         "back-off grows when one container is restarted many times within 10 minutes")
    ap.add_argument("--stormservice", default="vllm-smollm2-ss",
                    help="inplace_image_update: the StormService whose engine image is switched "
                         "(cluster/vllm-stormservice)")
    ap.add_argument("--prefix-salt", help="burst, stream, idle and load: salt for the prefix text "
                    "(default: scenario, fault, rate and seed; pass a new one for a rerun on the same engines)")
    ap.add_argument("--gateway-image", help="the aibrix/gateway-plugins tag the gateway is meant to run (the arm "
                    "of docs/design.md, section 5.7, set with cluster/gateway-image.sh); the run is invalid if "
                    "the gateway runs another image or the tag is not given")
    ap.add_argument("--fault-container", default=faults.ENGINE_CONTAINER,
                    help="restart_container in the sequential scenario: the container to restart, for example "
                         "the sidecar of cluster/vllm-sidecar (docs/design.md, section 5.7, V8)")
    add_workload_args(ap)
    ap.set_defaults(turns=2)
    args = ap.parse_args(argv)

    kube = Kube(args.context)
    if args.fault in ("burst", "stream", "idle", "load"):
        if args.prefix_salt is None:
            args.prefix_salt = default_salt(args, kube.gateway_config()["auto_blend"])
    elif args.prefix_salt is not None:
        ap.error("--prefix-salt applies only to burst, stream, idle and load")
    if args.fault_container != faults.ENGINE_CONTAINER and args.fault != "restart_container":
        ap.error("--fault-container applies only to the sequential restart_container scenario")
    engines = kube.pods(args.engine_selector)
    if len(engines) < 2:
        print(f"need at least two engine pods matching {args.engine_selector}", file=sys.stderr)
        return 1
    if args.fault in ("burst", "stream"):
        return run_window(kube, engines, args)
    if args.fault == "idle":
        return run_idle(kube, engines, args)
    if args.fault == "load":
        return run_load(kube, engines, args)

    started = datetime.now(timezone.utc)
    run = start_run(kube, engines, args, started, f"scenario:{args.fault}")
    warm = build_sessions(args.sessions, args.prefixes, args.turns, args.facts, args.seed)
    after = renumber(build_sessions(args.sessions, args.prefixes, args.turns, args.facts, args.seed + 1), 1000)

    with gateway_port(kube) as port:
        records = replay_requests(kube, port, engines, warm, interleaved_order(warm, args.turns),
                                  args.model, args.max_tokens, phase="warm")
        victim = next(r["target_pod"] for r in records if r["prefix_id"] == 0 and r["status"] == 200)
        holders = prefix_holders(records)
        print(f"\n-- {args.fault} on {victim} (served prefix 0) --")
        if args.fault == "delete_pod":
            fault = faults.delete_pod(kube, victim, args.engine_selector, timeout_s=args.ready_timeout_s)
        elif args.fault == "inplace_image_update":
            # Restarts every engine of the role, the victim included.
            fault = faults.inplace_image_update(kube, args.engine_selector, args.stormservice,
                                                timeout_s=args.ready_timeout_s)
            print(f"   {fault['image_before']} -> {fault['image_after']}; same pods: {fault['same_pods']}")
        elif args.fault == "restart_container":
            fault = faults.restart_container(kube, victim, container=args.fault_container,
                                             timeout_s=args.ready_timeout_s)
        else:  # crash_engine, pause_engine
            fault = FAULTS[args.fault](kube, victim, timeout_s=args.ready_timeout_s)
        print(f"   ready at {fault['ready_utc']}; settling {args.settle_s}s\n")
        time.sleep(args.settle_s)
        fault.update(settle_s=args.settle_s, prefix_holders=holders)
        engines_after = kube.pods(args.engine_selector)
        records += replay_requests(kube, port, engines_after, after, interleaved_order(after, args.turns),
                                   args.model, args.max_tokens, phase="after", start_index=len(records))

    run["requests_without_gateway_record"] = attach_gateway_views(kube, records, run["started_utc"])
    fault["gateway_log"] = [line for line in kube.gateway_logs(run["started_utc"]) if GATEWAY_EVENT.search(line)]
    rows = [run, fault, *records]
    path = write_run(args.out, started, f"scenario-{args.fault}", rows)

    results, counts = compare_run(rows)
    checks = {"type": "checks", "warm_not_match": warm_not_match(results)}
    checks["ok"] = not checks["warm_not_match"]
    with path.open("a") as f:
        f.write(json.dumps(checks) + "\n")
    append_verification(kube, args, path, rows, checks, started)
    print()
    for r in results:
        detail = f"B={r['B']} G={r['G']} E={r['E']}" if "B" in r else r.get("reason", "")
        print(f"{r['index']:3d} {r['phase']:>5s} {r['kind']:5s} {r['target_pod']} {detail}")
    if not checks["ok"]:
        print(f"\nRUN FAILED: {len(checks['warm_not_match'])} warm requests were not a match, so the gateway did "
              f"not know what the engines held before the fault. wrote {path}")
        return 2
    print("\n" + ", ".join(f"{k}={counts.get(k, 0)}" for k in ("match", "over", "under", "skip")))
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
