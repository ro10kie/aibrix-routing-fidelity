"""Compare the gateway's view with the engines' for each replayed request.

The definition is in docs/design.md, section 4. For a request routed to pod P,
with engine block size S:

    B = floor(prompt_tokens / S)                 full blocks in the prompt
    G = the gateway's match percentage for P     (0 if P is not in matched_pods;
                                                  with the default blend, P's raw
                                                  prefix-cache score)
    E = floor(100 * floor(hit_tokens_P / S) / B) the engine's actual hit, on G's scale

    G == E  match
    G >  E  over   (the gateway believed P held more of the prefix than P reused)
    G <  E  under  (P reused more than the gateway knew)

A request is not classified ("skip") when it failed, has no gateway log record,
or its prompt has no full block (B == 0).

hit_tokens_P is the change in P's hit counter across the request, which only
belongs to one request when requests are sequential. A record with
e_source == "cached_tokens" (requests that overlap) uses the engine's own
per-request count from the response instead (docs/design.md, section 4).

Usage:
    uv run python -m harness.compare runs/<file>.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from harness.cluster import MULTI_STRATEGY


def gateway_percent(record: dict) -> int | None:
    """G for the pod the request was routed to, or None if the gateway logged none.

    The last log record of a request is the router's final decision (a skip can
    be followed by a fallback). Its matched_pods keys are namespace/name.

    Under the default blend the record is the multi-strategy decision, and G is
    the target pod's raw prefix-cache score: the kvSync scorer's match
    percentage, 0 for every pod when none matched (docs/design.md, section 4).
    None when that score is missing (N/A: the scorer failed).
    """
    if not record.get("gateway"):
        return None
    last = record["gateway"][-1]
    target = record.get("target_pod") or ""
    if last.get("msg") == MULTI_STRATEGY:
        raw = (last.get("prefix_cache_raw") or {}).get(target)
        return None if raw is None else int(round(raw))
    matched = last.get("matched_pods") or {}
    for key, pct in matched.items():
        if key.rsplit("/", 1)[-1] == target:
            return int(pct)
    return 0


def classify(record: dict, block_size: int) -> dict:
    out = {"index": record.get("index"), "phase": record.get("phase"), "target_pod": record.get("target_pod")}
    if record.get("status") != 200:
        return {**out, "kind": "skip", "reason": "request failed"}
    g = gateway_percent(record)
    if g is None:
        reason = "no prefix-cache score for the target" if record.get("gateway") else "no gateway record"
        return {**out, "kind": "skip", "reason": reason}
    b = (record.get("prompt_tokens") or 0) // block_size
    if b == 0:
        return {**out, "kind": "skip", "reason": "no full block"}
    if record.get("e_source") == "cached_tokens":
        hit = record.get("cached_tokens")
        if hit is None:
            return {**out, "kind": "skip", "reason": "no cached_tokens in the response"}
    else:
        hit = (record.get("engines", {}).get(record["target_pod"]) or {}).get("hit_tokens", 0)
    e = (100 * (int(hit) // block_size)) // b
    kind = "match" if g == e else ("over" if g > e else "under")
    return {**out, "kind": kind, "B": b, "G": g, "E": e}


def compare_run(rows: list[dict], block_size: int | None = None) -> tuple[list[dict], Counter]:
    meta = next((r for r in rows if r.get("type") == "run"), {})
    size = block_size or meta.get("block_size")
    if not size:
        raise ValueError("block size unknown: not in the run record and not given")
    results = [classify(r, size) for r in rows if r.get("type") == "request"]
    return results, Counter(r["kind"] for r in results)


def warm_not_match(results: list[dict]) -> list[dict]:
    """Warm-phase requests that were not a match.

    A sequential fault run tests what the gateway does with entries it holds
    before the fault, so it needs the gateway to know what each engine holds
    when the fault comes. If its index has expired while the engines kept
    their caches (an earlier run on the same prefixes, more than the eviction
    time ago), the warm requests come out under, and the after phase does not
    test the claim.
    """
    return [{"index": r["index"], "kind": r["kind"]} for r in results
            if r.get("phase") == "warm" and r["kind"] != "match"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Classify each replayed request as match, over or under.")
    ap.add_argument("run", type=Path)
    ap.add_argument("--block-size", type=int, help="override the block size recorded in the run")
    args = ap.parse_args(argv)

    rows = [json.loads(line) for line in args.run.read_text().splitlines() if line.strip()]
    results, counts = compare_run(rows, args.block_size)
    for r in results:
        detail = f"B={r['B']} G={r['G']} E={r['E']}" if "B" in r else r.get("reason", "")
        phase = f"{r['phase']:>7s} " if r.get("phase") else ""
        print(f"{r['index']:3d} {phase}{r['kind']:5s} {r['target_pod']} {detail}")
    print("\n" + ", ".join(f"{k}={counts.get(k, 0)}" for k in ("match", "over", "under", "skip")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
