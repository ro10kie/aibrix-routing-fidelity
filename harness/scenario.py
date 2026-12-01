"""Fault scenarios: warm the caches, inject a fault into one engine, replay the
same shared prefixes again, and classify every request (harness.compare).

    warm    sessions over the shared prefixes, all turns
    fault   restart_container or delete_pod on the pod that served prefix 0
    after   new sessions over the same prefixes, all turns

If the gateway forgets a restarted engine's cache in time, the "after" requests
routed to that engine match the engine's real hits. If it keeps the stale
entries, they show up as "over" (docs/design.md, section 4).

Usage:
    uv run python -m harness.scenario restart_container --seed 0
    uv run python -m harness.scenario delete_pod --seed 0
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import datetime, timezone

from harness import faults
from harness.cluster import Kube
from harness.compare import compare_run
from harness.replay import (add_workload_args, attach_gateway_views, gateway_port, replay_requests,
                            run_meta, write_run)
from harness.workload import build_sessions, interleaved_order

FAULTS = {"restart_container": faults.restart_container, "delete_pod": faults.delete_pod}
# Gateway log lines about subscriptions and event-stream resets, kept for the analysis.
GATEWAY_EVENT = re.compile(r"Subscribed|Unsubscribed|restarted|resetting|Missed|gap|Replayed|disconnect|purg", re.I)


def renumber(sessions, offset: int):
    for s in sessions:
        s.session_id += offset
    return sessions


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run a fault scenario and classify every request.")
    ap.add_argument("fault", choices=sorted(FAULTS))
    ap.add_argument("--settle-s", type=float, default=5.0,
                    help="seconds to wait after the faulted engine is ready, before the 'after' phase")
    add_workload_args(ap)
    ap.set_defaults(turns=2)
    args = ap.parse_args(argv)

    kube = Kube(args.context)
    engines = kube.pods(args.engine_selector)
    if len(engines) < 2:
        print(f"need at least two engine pods matching {args.engine_selector}", file=sys.stderr)
        return 1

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
