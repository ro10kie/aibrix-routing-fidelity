"""The comparison and the validity checks of docs/design.md, section 5.10, on
the rows of an eviction run. Pure functions: everything comes from the run file.

Per request routed through the gateway to pod P, with S the block size and
B = floor(prompt_tokens / S):
- G_Q: pod Q's raw prefix-cache score in the multi-strategy routing record;
- H_Q = floor(100 * h_Q / B), h_Q the blocks of the prompt that Q held, from
  the start, by the subscriber's record when the request was sent;
- E = floor(100 * floor(cached_tokens / S) / B), as in section 4.
Divergences: types 1 and 2 (G_P against E), view errors (G_Q against H_Q for
both pods), type 3 (another pod held more than P: H_Q > H_P).
"""

from __future__ import annotations

import re
from collections import Counter

from harness.cluster import MULTI_STRATEGY, _KV, _MSG, _value

# --- gateway log lines -------------------------------------------------------

_PROCESSED = re.compile(r"Processed event batch (\d+) from (\S+) \(")
_SUBSCRIBED = re.compile(r"Subscribed to KV events for pod (\S+) ")
_REPLAYED = re.compile(r"Replayed (\d+) event batches from seq (-?\d+) for (\S+)")
_ROUTE_HEAD = re.compile(r"Multi-strategy routing decision for request \[([^\]]*)\]")
BAD_LINES = ("Missed ", "Sequence gap", "restarted; resetting", "Attempting to reconnect",
             "Reconnection failed", "Event consumption error", "Failed to handle event from",
             "Failed to apply buffered event batch", "Replay from seq", "Unsubscribed from KV events",
             "Failed to recreate replay socket", "Failed to clear the cached view")
TOKENIZED = "tokenized using chat template"
# The lines a lost-event run expects for its victim (section 5.13), allowed
# there by validity(loss_pods=...). Every other line of BAD_LINES stays bad.
# Not "Replay retry ... failed": the startup replay's first attempt usually
# fails on a new pod and is retried (zmq_client.go, Start, retryReplayAsync).
LOSS_LINES = ("Missed ", "Sequence gap", "restarted; resetting", "Attempting to reconnect", "Replay from seq")


def log_facts(lines: list[str], pods: list[str], namespace: str = "default") -> dict:
    """What the checks read from the gateway's log, in log order.

    - route_line: the line index of each request's multi-strategy record;
    - processed: (line index, pod, seq) of each `Processed event batch` line;
    - tokenized: request ID -> token counts of `tokenized using chat template`;
    - subscribed / replayed: the subscription lines for the run's engine pods;
    - bad: lines that make a run invalid (missed events, gaps, resets, reconnects).
    """
    keys = {f"{namespace}/{p}": p for p in pods}
    facts = {"route_line": {}, "processed": [], "tokenized": {}, "subscribed": {}, "replayed": [], "bad": [],
             "bad_lines": []}
    for i, line in enumerate(lines):
        if m := _ROUTE_HEAD.search(line):
            facts["route_line"].setdefault(m.group(1), i)
        elif m := _PROCESSED.search(line):
            if m.group(2) in keys:
                facts["processed"].append((i, keys[m.group(2)], int(m.group(1))))
        elif m := _SUBSCRIBED.search(line):
            if m.group(1) in keys:
                facts["subscribed"].setdefault(keys[m.group(1)], []).append(i)
        elif m := _REPLAYED.search(line):
            if m.group(3) in keys:
                facts["replayed"].append({"line": i, "pod": keys[m.group(3)], "n": int(m.group(1)),
                                          "from": int(m.group(2))})
        elif TOKENIZED in line:
            m = _MSG.search(line)
            fields = {k: _value(v) for k, v in _KV.findall(m.group("rest"))} if m else {}
            if fields.get("request_id"):
                facts["tokenized"].setdefault(fields["request_id"], []).append(int(fields.get("token_count", -1)))
        if any(b in line for b in BAD_LINES) and any(k in line for k in keys):
            facts["bad"].append(line.strip()[:200])
            facts["bad_lines"].append({"line": line.strip()[:200],
                                       "pods": sorted(p for k, p in keys.items() if k in line),
                                       "loss": any(b in line for b in LOSS_LINES)})
    return facts


def last_processed_before(processed: list[tuple[int, str, int]], line: int) -> dict[str, int]:
    """Per pod, the highest batch sequence the gateway had processed before a log line."""
    out: dict[str, int] = {}
    for i, pod, seq in processed:
        if i < line:
            out[pod] = max(out.get(pod, -1), seq)
    return out


# --- classification ----------------------------------------------------------

def _cmp(a: int, b: int) -> str:
    return "match" if a == b else ("over" if a > b else "under")


def multi_record(rec: dict) -> dict | None:
    recs = [g for g in rec.get("gateway") or [] if g.get("msg") == MULTI_STRATEGY]
    return recs[-1] if recs else None


def classify(rec: dict, block_size: int, pods: list[str]) -> dict:
    """One request routed through the gateway: G, H and E, and its divergences."""
    out = {"index": rec["index"], "phase": rec.get("phase"), "prefix_id": rec.get("prefix_id"),
           "target_pod": rec.get("target_pod")}
    if rec.get("status") != 200:
        return {**out, "unclassified": "failed"}
    record = multi_record(rec)
    if record is None:
        return {**out, "unclassified": "no routing record"}
    raw = record.get("prefix_cache_raw") or {}
    if any(p not in raw for p in pods):
        return {**out, "unclassified": "routing record lacks a pod"}
    if any(raw[p] is None for p in pods):
        return {**out, "unclassified": "prefix-cache score N/A"}
    target = rec["target_pod"]
    b = rec["prompt_tokens"] // block_size
    if b == 0 or target not in pods:
        return {**out, "unclassified": "no full block" if b == 0 else "target not an engine pod"}
    g = {p: int(round(raw[p])) for p in pods}
    h_blocks = {p: rec["sub"][p]["h"] for p in pods}
    h = {p: 100 * h_blocks[p] // b for p in pods}
    e = 100 * (rec["cached_tokens"] // block_size) // b
    return {**out, "B": b, "G": g, "H": h, "E": e, "h_blocks": h_blocks,
            "kind": _cmp(g[target], e),
            "view": {p: _cmp(g[p], h[p]) for p in pods},
            "misroute": any(h[q] > h[target] for q in pods if q != target)}


def oracle_mismatches(records: list[dict], block_size: int) -> list[dict]:
    """Successful requests whose h on the serving pod differs from the engine's own hit."""
    bad = []
    for r in records:
        pod = r.get("served_by")
        if r.get("status") != 200 or pod is None or r.get("cached_tokens") is None:
            continue
        held = r["sub"][pod]["h"] * block_size
        if held != r["cached_tokens"]:
            bad.append({"index": r["index"], "phase": r.get("phase"), "pod": pod,
                        "h_tokens": held, "cached_tokens": r["cached_tokens"]})
    return bad


def group(h_blocks: int, shared: int) -> str:
    """A probe's group by what the victim held of the prefix's shared blocks."""
    if h_blocks <= 0:
        return "none"
    return "all" if h_blocks >= shared else "some"


def stop_reached(h_by_prefix: dict[int, int], shared: dict[int, int]) -> bool:
    """The fill's stopping rule: one warmed prefix with h = 0 and another with 0 < h < shared."""
    zero = any(h == 0 for h in h_by_prefix.values())
    some = any(0 < h < shared[p] for p, h in h_by_prefix.items())
    return zero and some


def shared_blocks(a: list[int], b: list[int], block_size: int) -> int:
    """The leading full blocks two token sequences have in common."""
    n = 0
    for i in range(min(len(a), len(b)) // block_size):
        if a[i * block_size:(i + 1) * block_size] != b[i * block_size:(i + 1) * block_size]:
            break
        n += 1
    return n


# --- validity ----------------------------------------------------------------

def validity(run: dict, records: list[dict], subs: list[dict], lines: list[str], end: dict,
             block_size: int, pods: list[str], loss_pods: tuple[str, ...] = ()) -> list[str]:
    """Every reason the run is not valid (section 5.10, "A valid run"); empty if valid.

    loss_pods: pods whose loss of events the run constructs (section 5.13). For
    them the gateway's loss lines (LOSS_LINES) and later replays are allowed."""
    problems = []
    # Engines: new for this run, the override in their logs, no restart during the run.
    before = set(run.get("engine_uids_before") or [])
    start_uids = {p: v["uid"] for p, v in run["snapshot_start"]["engines"].items()}
    if set(start_uids) != set(pods):
        problems.append(f"engine pods at the start {sorted(start_uids)} are not {sorted(pods)}")
    if before & set(start_uids.values()):
        problems.append("an engine pod was not recreated for this run")
    for p in pods:
        if not (run.get("engine_override_lines") or {}).get(p):
            problems.append(f"{p}: no evidence of the run's KV cache size (engine_override_lines)")
    end_engines = end.get("engines") or {}
    for p in pods:
        a, b = run["snapshot_start"]["engines"].get(p), end_engines.get(p)
        if not b or a["uid"] != b["uid"] or a["containers"] != b["containers"]:
            problems.append(f"{p}: engine pod or container changed during the run")
    gw_a, gw_b = run["snapshot_start"].get("gateway") or {}, end.get("gateway") or {}
    if gw_a.get("uid") != gw_b.get("uid") or gw_a.get("restart_count") != gw_b.get("restart_count"):
        problems.append("the gateway pod changed or restarted during the run")
    # Prompts: none a multiple of the block size, and the engine's /tokenize agrees with prompt_tokens.
    multiples = [r["index"] for r in records if r.get("token_count") and r["token_count"] % block_size == 0]
    if multiples:
        problems.append(f"prompts whose token count is a multiple of {block_size}: {multiples}")
    differ = [r["index"] for r in records if r.get("status") == 200 and r.get("prompt_tokens") != r.get("token_count")]
    if differ:
        problems.append(f"/tokenize count differs from prompt_tokens: {differ}")
    stray = [r["index"] for r in records if r.get("via") == "gateway" and r.get("status") == 200
             and r.get("target_pod") not in pods]
    if stray:
        problems.append(f"requests routed to a pod that is not an engine of the run: {stray}")
    # Warm.
    warm = [r for r in records if r.get("phase") == "warm"]
    by_prefix: dict[int, list[dict]] = {}
    for r in warm:
        by_prefix.setdefault(r["prefix_id"], []).append(r)
    for prefix, rs in sorted(by_prefix.items()):
        if len(rs) != 2 or any(r.get("status") != 200 for r in rs):
            problems.append(f"warm prefix {prefix}: not two successful requests")
            continue
        first, second = rs
        if first.get("cached_tokens") != 0:
            problems.append(f"warm prefix {prefix}: first request reused {first.get('cached_tokens')} tokens")
        c = classify(second, block_size, pods)
        if (second.get("target_pod") != first.get("target_pod") or c.get("kind") != "match"
                or (c.get("G") or {}).get(second.get("target_pod")) != 100):
            problems.append(f"warm prefix {prefix}: second request not a match of 100 on the same pod")
    for r in records:
        if r.get("status") != 200 or r.get("served_by") is None:
            continue
        delta = (r.get("engines") or {}).get(r["served_by"], {}).get("hit_tokens")
        if delta is None or r.get("cached_tokens") is None or int(delta) != int(r["cached_tokens"]):
            problems.append(f"request {r['index']}: cached_tokens {r.get('cached_tokens')} != counter delta {delta}")
    # Subscriber.
    for s in subs:
        if s["gaps"]:
            problems.append(f"subscriber {s['pod']}: sequence gaps {s['gaps'][:3]}")
        if s["fetched"]:
            problems.append(f"subscriber {s['pod']}: checks fetched batches {s['fetched'][:3]}")
        if s["held_pending"]:
            problems.append(f"subscriber {s['pod']}: batches still held {s['held_pending'][:5]}")
        if any(n.get("kind") == "decode_error" for n in s["notes"]):
            problems.append(f"subscriber {s['pod']}: batches it could not decode")
        if any(n.get("kind") == "live_error" for n in s["notes"]):
            problems.append(f"subscriber {s['pod']}: its live thread failed")
        if s.get("bad_stores") or s.get("unknown_removals"):
            problems.append(f"subscriber {s['pod']}: {s.get('bad_stores')} malformed stores, "
                            f"{s.get('unknown_removals')} removals of blocks not held")
        if s.get("block_sizes", [block_size]) not in ([block_size], []):
            problems.append(f"subscriber {s['pod']}: blocks of {s['block_sizes']} tokens")
        if s.get("media", ["GPU"]) not in (["GPU"], []):
            problems.append(f"subscriber {s['pod']}: media {s['media']}")
    if run.get("quiet_timeouts"):
        problems.append(f"the event stream was not quiet before a request: {run['quiet_timeouts'][:3]}")
    mism = oracle_mismatches(records, block_size)
    if mism:
        problems.append(f"h differs from cached_tokens on the serving pod: {mism[:3]}")
    # Gateway.
    facts = log_facts(lines, pods)
    first_route = min((facts["route_line"].get(r.get("request_id"), len(lines)) for r in warm), default=len(lines))
    for p in pods:
        subscribed = facts["subscribed"].get(p, [])
        if not subscribed or subscribed[0] >= first_route:
            problems.append(f"gateway: no Subscribed line for {p} before the warm phase")
        elif len(subscribed) > 1:
            problems.append(f"gateway: {len(subscribed)} Subscribed lines for {p}")
        startup = [x for x in facts["replayed"] if x["pod"] == p and x["line"] < first_route]
        if not any(x["n"] == 0 and x["from"] == 0 for x in startup):
            problems.append(f"gateway: no 'Replayed 0 event batches from seq 0' for {p} before the warm phase")
    extra = [x for x in facts["replayed"] if not (x["n"] == 0 and x["from"] == 0 and x["line"] < first_route)
             and x["pod"] not in loss_pods]
    if extra:
        problems.append(f"gateway: other Replayed lines {extra[:3]}")
    bad = [b["line"] for b in facts["bad_lines"]
           if not (b["loss"] and b["pods"] and all(p in loss_pods for p in b["pods"]))]
    if bad:
        problems.append(f"gateway: {bad[:3]}")
    for r in records:
        if r.get("via") != "gateway" or not r.get("request_id"):
            continue
        counts = facts["tokenized"].get(r["request_id"], [])
        if not counts or any(c != r.get("token_count") for c in counts):
            problems.append(f"request {r['index']}: gateway tokenized counts {counts}, token count {r.get('token_count')}")
    if run.get("gateway_problems"):
        problems.extend(run["gateway_problems"])
    cfg_pod = (run.get("gateway_config") or {}).get("pod")
    if cfg_pod != (run["snapshot_start"].get("gateway") or {}).get("pod"):
        problems.append(f"gateway pod of the configuration check {cfg_pod} is not the pod at the start")
    if run.get("kind") == "evict-reset" and not run.get("reset_ok"):
        problems.append("the reset did not answer success")
    return problems


def result(run: dict, records: list[dict], subs: list[dict], lines: list[str], block_size: int,
           pods: list[str]) -> dict:
    """The run's result row: per probe G, H, E, group and lag, and the counts."""
    facts = log_facts(lines, pods)
    victim = run["victim"]
    probes = []
    for r in records:
        if r.get("phase") != "probe":
            continue
        c = classify(r, block_size, pods)
        line = facts["route_line"].get(r.get("request_id"))
        processed = last_processed_before(facts["processed"], line) if line is not None else {}
        lag = {p: processed.get(p, -1) < r["sub"][p]["last_seq"] for p in pods} if line is not None else None
        c.update(group=group(r["sub"][victim]["h"], run["shared_blocks"][str(r["prefix_id"])]),
                 victim_prefix=r["prefix_id"] in run["victim_prefixes"],
                 lag=lag, gateway_processed=processed)
        probes.append(c)
    counts = {"type": Counter(), "view_routed": Counter(), "view_other": Counter(),
              "view_victim_pod": Counter(), "view_control_pod": Counter(),
              "misroute": 0, "lag": 0, "unclassified": Counter(), "group": Counter()}
    for c in probes:
        if "unclassified" in c:
            counts["unclassified"][c["unclassified"]] += 1
            continue
        if c["lag"] and any(c["lag"].values()):
            counts["lag"] += 1
            continue
        counts["type"][c["kind"]] += 1
        for p, v in c["view"].items():
            counts["view_routed" if p == c["target_pod"] else "view_other"][v] += 1
            counts["view_victim_pod" if p == victim else "view_control_pod"][v] += 1
        counts["misroute"] += int(c["misroute"])
        if c["victim_prefix"]:
            counts["group"][f"{c['group']}:{c['kind']}"] += 1
    return {"type": "evict_result", "probes": probes,
            "no_control": len(run["victim_prefixes"]) == len(probes),
            "counts": {k: (dict(v) if isinstance(v, Counter) else v) for k, v in counts.items()}}
