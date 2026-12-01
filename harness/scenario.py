"""Fault scenarios: warm the caches, inject a fault into one engine, replay the
same shared prefixes again, and classify every request (harness.compare).

    warm    sessions over the shared prefixes, all turns
    fault   restart_container or delete_pod on the pod that served prefix 0
    after   new sessions over the same prefixes, all turns

If the gateway forgets a restarted engine's cache in time, the "after" requests
routed to that engine match the engine's real hits. If it keeps the stale
entries, they show up as "over" (docs/design.md, section 4).

The "burst" scenario (docs/design.md, section 4) measures how many requests
that arrive together right after an in-place restart are routed on the stale
view:

    warm    K distinct prefixes, each sent twice in a row; the pod that serves
            the second request holds the prefix
    fault   restart_container on the pod that holds the most prefixes
    burst   one new request per prefix, all K sent at the same moment

Burst requests overlap, so their engine hit comes from the response's
cached_tokens (e_source), and two checks tie it to the hit counters.

Usage:
    uv run python -m harness.scenario restart_container --seed 0
    uv run python -m harness.scenario delete_pod --seed 0
    uv run python -m harness.scenario burst --seed 0
"""

from __future__ import annotations

import argparse
import re
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from harness import faults
from harness.cluster import Kube
from harness.compare import compare_run
from harness.replay import (add_workload_args, attach_gateway_views, gateway_port, replay_requests,
                            run_meta, send_chat, write_run)
from harness.workload import build_sessions, interleaved_order

FAULTS = {"restart_container": faults.restart_container, "delete_pod": faults.delete_pod}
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


def burst_check(records: list[dict], hit_delta: dict[str, float]) -> dict[str, dict]:
    """Per pod: the burst's summed cached_tokens against the pod's hit-counter delta."""
    out = {}
    for pod, delta in hit_delta.items():
        summed = sum(int(r.get("cached_tokens") or 0) for r in records
                     if r["status"] == 200 and r.get("target_pod") == pod)
        out[pod] = {"cached_tokens_sum": summed, "hit_delta": delta, "ok": int(delta) == summed}
    return out


def send_burst(port: int, sessions, model: str, max_tokens: int, start_index: int) -> list[dict]:
    """Send turn 0 of every session at the same moment, one thread each."""
    barrier = threading.Barrier(len(sessions))

    def one(offset_session):
        offset, s = offset_session
        barrier.wait()
        sent = _now()
        res = send_chat(port, model, s.messages_for_turn(0), max_tokens)
        return {"type": "request", "index": start_index + offset, "phase": "burst", "e_source": "cached_tokens",
                "session": s.session_id, "turn": 0, "prefix_id": s.prefix_id, **res,
                "sent_utc": sent, "done_utc": _now()}

    with ThreadPoolExecutor(max_workers=len(sessions)) as pool:
        return list(pool.map(one, enumerate(sessions)))


def run_burst(kube: Kube, engines, args) -> int:
    k = args.burst_prefixes
    started = datetime.now(timezone.utc)
    run = run_meta(kube, engines, args, started, "scenario:burst")
    warm = build_sessions(k, k, 1, args.facts, args.seed)
    burst = renumber(build_sessions(k, k, 1, args.facts, args.seed + 1), 1000)

    with gateway_port(kube) as port:
        order = [(s.session_id, 0) for s in warm for _ in range(2)]
        records = replay_requests(kube, port, engines, warm, order, args.model, args.max_tokens, phase="warm")
        holders = prefix_holders(records)
        victim = pick_victim(holders)
        held = sorted(p for p, pod in holders.items() if pod == victim)
        print(f"\n-- restart_container on {victim} (holds prefixes {held}) --")
        fault = faults.restart_container(kube, victim)
        print(f"   ready at {fault['ready_utc']}; settling {args.settle_s}s\n")
        time.sleep(args.settle_s)
        fault.update(settle_s=args.settle_s, prefix_holders=holders, victim_prefixes=held)

        engines_after = kube.pods(args.engine_selector)
        before = {p.name: kube.engine_counters(p.name) for p in engines_after}
        burst_records = send_burst(port, burst, args.model, args.max_tokens, start_index=len(records))
        after = {p.name: kube.engine_counters(p.name) for p in engines_after}
        records += burst_records

    hit = "vllm:prefix_cache_hits_total"
    checks = {"type": "checks", "warm_mismatches": warm_check([r for r in records if r["phase"] == "warm"]),
              "burst": burst_check(burst_records, {n: after[n][hit] - before[n][hit] for n in after})}
    checks["ok"] = not checks["warm_mismatches"] and all(c["ok"] for c in checks["burst"].values())

    run["requests_without_gateway_record"] = attach_gateway_views(kube, records, run["started_utc"])
    fault["gateway_log"] = [line for line in kube.gateway_logs(run["started_utc"]) if GATEWAY_EVENT.search(line)]
    rows = [run, fault, checks, *records]
    path = write_run(args.out, started, "scenario-burst", rows)

    for r in burst_records:
        print(f"{r['index']:3d} burst p{r['prefix_id']} {r['status']} -> {r['target_pod']} "
              f"prompt={r['prompt_tokens']} cached={r['cached_tokens']} sent={r['sent_utc']} done={r['done_utc']}")
    print(f"\nchecks: warm mismatches={len(checks['warm_mismatches'])}, burst per pod={checks['burst']}")
    print("gateway restart/reset lines:")
    for line in fault["gateway_log"]:
        if re.search(r"restarted|resetting", line):
            print("   " + line)
    if not checks["ok"]:
        print(f"\nRUN FAILED a consistency check; not classified (docs/design.md, section 4). wrote {path}")
        return 2

    results, _ = compare_run(rows)
    burst_results = [r for r in results if r["phase"] == "burst"]
    print()
    for r in burst_results:
        detail = f"B={r['B']} G={r['G']} E={r['E']}" if "B" in r else r.get("reason", "")
        print(f"{r['index']:3d} burst {r['kind']:5s} {r['target_pod']} {detail}")
    counts = Counter(r["kind"] for r in burst_results)
    victim_over = sum(1 for r in burst_results if r["target_pod"] == victim and r["kind"] == "over")
    print(f"\nK={k}, victim held {len(held)}; burst: " + ", ".join(
        f"{kind}={counts.get(kind, 0)}" for kind in ("match", "over", "under", "skip"))
        + f"; over on the victim={victim_over}")
    print(f"wrote {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run a fault scenario and classify every request.")
    ap.add_argument("fault", choices=sorted([*FAULTS, "burst"]))
    ap.add_argument("--settle-s", type=float, default=5.0,
                    help="seconds to wait after the faulted engine is ready, before the 'after' phase")
    ap.add_argument("--burst-prefixes", type=int, default=12, help="K, the number of prefixes in the burst scenario")
    add_workload_args(ap)
    ap.set_defaults(turns=2)
    args = ap.parse_args(argv)

    kube = Kube(args.context)
    engines = kube.pods(args.engine_selector)
    if len(engines) < 2:
        print(f"need at least two engine pods matching {args.engine_selector}", file=sys.stderr)
        return 1
    if args.fault == "burst":
        return run_burst(kube, engines, args)

    started = datetime.now(timezone.utc)
    run = run_meta(kube, engines, args, started, f"scenario:{args.fault}")
    warm = build_sessions(args.sessions, args.prefixes, args.turns, args.facts, args.seed)
    after = renumber(build_sessions(args.sessions, args.prefixes, args.turns, args.facts, args.seed + 1), 1000)

    with gateway_port(kube) as port:
        records = replay_requests(kube, port, engines, warm, interleaved_order(warm, args.turns),
                                  args.model, args.max_tokens, phase="warm")
        victim = next(r["target_pod"] for r in records if r["prefix_id"] == 0 and r["status"] == 200)
        print(f"\n-- {args.fault} on {victim} (served prefix 0) --")
        if args.fault == "delete_pod":
            fault = faults.delete_pod(kube, victim, args.engine_selector)
        else:
            fault = faults.restart_container(kube, victim)
        print(f"   ready at {fault['ready_utc']}; settling {args.settle_s}s\n")
        time.sleep(args.settle_s)
        fault["settle_s"] = args.settle_s
        engines_after = kube.pods(args.engine_selector)
        records += replay_requests(kube, port, engines_after, after, interleaved_order(after, args.turns),
                                   args.model, args.max_tokens, phase="after", start_index=len(records))

    run["requests_without_gateway_record"] = attach_gateway_views(kube, records, run["started_utc"])
    fault["gateway_log"] = [line for line in kube.gateway_logs(run["started_utc"]) if GATEWAY_EVENT.search(line)]
    rows = [run, fault, *records]
    path = write_run(args.out, started, f"scenario-{args.fault}", rows)

    results, counts = compare_run(rows)
    print()
    for r in results:
        detail = f"B={r['B']} G={r['G']} E={r['E']}" if "B" in r else r.get("reason", "")
        print(f"{r['index']:3d} {r['phase']:>5s} {r['kind']:5s} {r['target_pod']} {detail}")
    print("\n" + ", ".join(f"{k}={counts.get(k, 0)}" for k in ("match", "over", "under", "skip")))
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
