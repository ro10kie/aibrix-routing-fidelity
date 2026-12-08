"""The run checks of docs/design.md, section 5.7 (verifying the fix for #3728).

For one run, from its run file's rows, the gateway's log lines and a snapshot
of the cluster taken at the end of the run:

- validity: the scenario's own checks passed; the gateway runs the image of
  the arm the run states (--gateway-image) and is the same pod from start to
  end (name, UID, restartCount, image ID); the fault restarted what it should
  and nothing else (restartCount and container ID of every engine container,
  pod UID and IP); no pod in the system namespaces restarted or was replaced.
  Also (docs/design.md, section 5.8): the gateway ran with auto-blend on and
  the log levels whose lines the checks read (R7), and every warm request has
  a routing record and is a match (R5), so the gateway's log of the run is
  complete. The sequential scenarios' own checks already require the match.
- the restart boundary of each faulted pod: when its restarted container
  started (startedAt in the pod status, on the node's clock, which the
  gateway's log times also use). A request routed to the pod before that went
  to the old container: it failed, or an engine that still had its cache
  served it. startedAt has whole seconds, so for an engine container the
  boundary is one second after it (docs/design.md, section 5.8, R3); the pod
  is NotReady for tens of seconds after that, until the engine has loaded.
  A sidecar's restart (V8) keeps its startedAt: the engine never stopped. For
  a pause, which restarts nothing, the injection time.
- stale requests: over-estimates (G > E, docs/design.md, section 4) among the
  requests the gateway routed to a pod whose engine container the fault
  restarted, after its boundary. Every such request counts, of any status and
  with or without a routing record; one that cannot be classified (it failed,
  or has no record or no score) is reported as unclassified (docs/design.md,
  section 5.8, R1 and R2). The gateway logs no routing record when one
  candidate pod is left, and a request without one is timed by its send time.
  With first_per_prefix (the load scenario), only the first request for each
  prefix counts, whatever it is; a later one for the same prefix can be over
  while the earlier one is still running, without any stale state, and those
  are reported separately. Without it, the requests that follow a failed
  request for the same prefix on the same pod are reported apart: the gateway
  added the prefix to the pod's entries when it routed the failed request,
  and the engine never had it (R2).
- stale scores: for each prefix of a request routed to a restarted pod before
  its boundary, of any status (R6, as revised: the gateway added the prefix to
  the pod's entries when it routed the request), that pod's raw prefix-cache
  score on the first request for the prefix routed after its boundary while
  the pod was a candidate. The
  blended routing record lists every candidate's score, whichever pod the
  request went to. A request that reached the pod without a score ends the
  search for its prefix. The restarted engine's cache is empty, so a score
  above 0 can only come from stale entries. This also reads the index in runs
  where no request reached the restarted pod.
- the log pattern per faulted pod, from the gateway's subscription lines
  (pkg/kvevent/manager.go) and publisher resets (pkg/cache/kvcache/zmq_client.go)
  after the injection:
    H     Unsubscribed, then Subscribed, then Replayed from seq 0, with the
          Unsubscribed line before the first request the gateway routed to
          the pod after its boundary (the fix: the pod update with the new
          restartCount purges and resubscribes)
    B     no Unsubscribed or Subscribed line, and a publisher reset after the
          first request routed to the pod after its boundary (main: only the
          engine's first event batch clears the stale entries)
    none  none of these lines
    other anything else

Usage: the scenarios in harness/scenario.py append the row this module
builds; harness/summarize.py prints it.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta

from harness.cluster import MULTI_STRATEGY, klog_time
from harness.faults import ENGINE_CONTAINER

CLASSIFIED = ("match", "over", "under")


def _t(utc: str) -> datetime:
    return datetime.fromisoformat(utc)


def routed_utc(record: dict) -> str | None:
    """The gateway's own time of a request's routing decision (its last routing record)."""
    return (record.get("gateway") or [{}])[-1].get("logged_utc")


def expected_restarts(fault: dict) -> dict[tuple[str, str], int] | None:
    """How many times the fault restarts each (pod, container); containers not
    listed must not restart. None for delete_pod, which replaces the pod."""
    kind = fault.get("fault")
    if kind in ("restart_container", "crash_engine", "modal_kill"):
        return {(fault["pod"], fault.get("container", ENGINE_CONTAINER)): 1}
    if kind == "pause_engine":
        return {}
    if kind == "inplace_image_update":
        return {(p["pod"], fault.get("container", ENGINE_CONTAINER)): 1 for p in fault["pods"]}
    return None


def _engine_start(started_utc: str | None, container: str) -> str | None:
    """The boundary from a container's startedAt: one second later for the engine
    container, whose start lies within the second startedAt names (R3)."""
    if not started_utc or container != ENGINE_CONTAINER:
        return started_utc
    return (_t(started_utc) + timedelta(seconds=1)).isoformat()


def boundaries(fault: dict) -> dict[str, str]:
    """Per faulted pod: the time after which a request routed to it reaches the
    restarted container (module docstring). Falls back to the injection time
    for records without a start time."""
    kind = fault.get("fault")
    container = fault.get("container", ENGINE_CONTAINER)
    if kind in ("restart_container", "crash_engine", "modal_kill"):
        return {fault["pod"]: _engine_start(fault.get("container_started_utc"), container) or fault["injected_utc"]}
    if kind == "pause_engine":
        return {fault["pod"]: fault["injected_utc"]}
    if kind == "inplace_image_update":
        return {p["pod"]: _engine_start(p.get("started_after"), container) or fault["injected_utc"]
                for p in fault["pods"]}
    return {}


def engine_restarted_pods(fault: dict) -> list[str]:
    """The pods whose engine container the fault restarted: their KV cache is empty afterwards."""
    expected = expected_restarts(fault) or {}
    return sorted({pod for (pod, container), n in expected.items() if container == ENGINE_CONTAINER and n > 0})


def _digest(image_id: str | None) -> str:
    return (image_id or "").rsplit("sha256:", 1)[-1]


def image_problems(gateway: dict, expected: dict | None) -> list[str]:
    """Whether the gateway at the start of the run runs the image of the stated arm."""
    if not expected:
        return ["gateway image not stated (--gateway-image)"]
    problems = []
    if gateway.get("image") != expected["image"]:
        problems.append(f"gateway runs {gateway.get('image')}, not {expected['image']}")
    if not expected.get("image_id"):
        problems.append(f"{expected['image']} is not in local Docker")
    elif _digest(gateway.get("image_id")) != _digest(expected["image_id"]):
        problems.append(f"gateway image ID {_digest(gateway.get('image_id'))[:12]} is not that of "
                        f"{expected['image']} ({_digest(expected['image_id'])[:12]})")
    return problems


# The gateway configuration of section 5.7 (cluster/aibrix-kvsync-blend-v5):
# AIBrix's default routing, with auto-blend, and the log levels whose lines
# the checks read.
VMODULE = "-vmodule=router=4,zmq_client=5"


def config_problems(cfg: dict | None) -> list[str]:
    """What in the gateway's configuration at the start of a run is not that of
    section 5.7 (R7). The arm runner checks the same before an arm starts."""
    if not cfg:
        return ["gateway configuration not recorded"]
    problems = []
    if not cfg.get("auto_blend"):
        problems.append("gateway runs with auto-blend off")
    if VMODULE not in (cfg.get("args") or []):
        problems.append(f"gateway args lack {VMODULE}")
    return problems


def warm_problems(results: list[dict], records: list[dict]) -> list[str]:
    """Warm requests without a routing record, or not a match (R5). Without
    them, a run whose gateway log lines are incomplete would show no request on
    the restarted pod and still be valid."""
    by_index = {r["index"]: r for r in records}
    warm = [c for c in results if by_index[c["index"]].get("phase") == "warm"]
    missing = [c["index"] for c in warm if not by_index[c["index"]].get("gateway")]
    not_match = [f"{c['index']} ({c['kind']})" for c in warm if c["kind"] != "match" and c["index"] not in missing]
    return (([f"warm requests without a routing record: {missing}"] if missing else [])
            + ([f"warm requests not a match: {', '.join(not_match)}"] if not_match else []))


def snapshot_problems(start: dict, end: dict, fault: dict) -> list[str]:
    """What changed between two cluster snapshots that the fault does not explain."""
    problems = []
    g0, g1 = start.get("gateway") or {}, end.get("gateway") or {}
    for g in (g0, g1):
        if "error" in g:
            problems.append(f"gateway: {g['error']}")
    if "error" not in g0 and "error" not in g1:
        for key in ("pod", "uid", "restart_count", "image_id"):
            if g0.get(key) != g1.get(key):
                problems.append(f"gateway {key} changed: {g0.get(key)} -> {g1.get(key)}")

    s0, s1 = start.get("system", {}), end.get("system", {})
    for name, before in s0.items():
        after = s1.get(name)
        if after is None or after["uid"] != before["uid"]:
            problems.append(f"system pod gone or replaced: {name}")
        elif after["restarts"] != before["restarts"]:
            problems.append(f"system pod restarted: {name} ({before['restarts']} -> {after['restarts']})")
    problems += [f"new system pod: {name}" for name in sorted(set(s1) - set(s0))]

    expected = expected_restarts(fault)
    e0, e1 = start.get("engines", {}), end.get("engines", {})
    replaced = set()
    if expected is None:  # delete_pod: the victim goes, its replacement comes
        replaced = {fault.get("pod"), fault.get("replacement")}
        expected = {}
    for pod in sorted(set(e0) | set(e1)):
        if pod in replaced:
            continue
        if pod not in e0 or pod not in e1:
            problems.append(f"engine pod {'new' if pod not in e0 else 'gone'}: {pod}")
            continue
        a, b = e0[pod], e1[pod]
        if (a["uid"], a["ip"]) != (b["uid"], b["ip"]):
            problems.append(f"engine pod {pod} changed UID or IP")
        for container in sorted(set(a["containers"]) | set(b["containers"])):
            ca, cb = a["containers"].get(container), b["containers"].get(container)
            if ca is None or cb is None:
                problems.append(f"{pod}/{container} present at one end only")
                continue
            want = expected.get((pod, container), 0)
            got = cb["restart_count"] - ca["restart_count"]
            if got != want:
                problems.append(f"{pod}/{container} restarted {got} times, expected {want}")
            elif want == 0 and ca["container_id"] != cb["container_id"]:
                problems.append(f"{pod}/{container} container ID changed without a restart")
    return problems


# The gateway's lines about one pod's subscription and event stream.
_POD_LINES = {
    "unsubscribed": r"Unsubscribed from KV events for pod \S+/{pod}(?=\s|$)",
    "subscribed": r"Subscribed to KV events for pod \S+/{pod}(?=\s|$)",
    "replayed": r"Replayed (\d+) event batches from seq (-?\d+) for \S+/{pod}(?=\s|$)",
    "reset": r"KV event publisher \S+/{pod} restarted",
}


def pod_log_events(lines: list[str], pod: str, year: int) -> list[dict]:
    """The pod's subscription, replay and publisher-reset lines in log order."""
    patterns = {k: re.compile(v.format(pod=re.escape(pod))) for k, v in _POD_LINES.items()}
    events = []
    for line in lines:
        for kind, pattern in patterns.items():
            m = pattern.search(line)
            if m:
                event = {"kind": kind, "utc": klog_time(line, year)}
                if kind == "replayed":
                    event.update(batches=int(m.group(1)), from_seq=int(m.group(2)))
                events.append(event)
                break
    return events


def log_pattern(events: list[dict], injected_utc: str, first_routed: str | None, untimed: bool = False) -> dict:
    """Classify one faulted pod's log lines after the injection (module docstring).
    first_routed is the time of the first request routed to the pod after its
    boundary. untimed says that such a request exists but its time is not
    known (request_utc): then neither H nor B can be shown."""
    after = [e for e in events if e["utc"] and _t(e["utc"]) > _t(injected_utc)]
    unsub = next((e for e in after if e["kind"] == "unsubscribed"), None)
    sub = next((e for e in after if e["kind"] == "subscribed" and unsub and _t(e["utc"]) >= _t(unsub["utc"])), None)
    replay = next((e for e in after if e["kind"] == "replayed" and e["from_seq"] == 0
                   and sub and _t(e["utc"]) >= _t(sub["utc"])), None)
    resets = [e for e in after if e["kind"] == "reset"]
    subscriptions = [e for e in after if e["kind"] in ("unsubscribed", "subscribed")]
    if not untimed and unsub and sub and replay and (first_routed is None or _t(unsub["utc"]) < _t(first_routed)):
        pattern = "H"
    elif not untimed and not subscriptions and resets and first_routed and _t(resets[0]["utc"]) > _t(first_routed):
        pattern = "B"
    elif not after:
        pattern = "none"
    else:
        pattern = "other"
    return {"pattern": pattern, "first_routed_utc": first_routed,
            "unsubscribed_utc": unsub["utc"] if unsub else None,
            "subscribed_utc": sub["utc"] if sub else None,
            "replayed_batches": replay["batches"] if replay else None,
            "resets": len(resets), "first_reset_utc": resets[0]["utc"] if resets else None,
            "lines": [e["kind"] for e in after]}


def request_utc(record: dict) -> str | None:
    """When the gateway routed a request: the time of its routing record, or, for
    a request without one, its send time (this machine's clock, within 0.2 s of
    the node's in the runs of section 5.7; docs/design.md, section 5.8, R1).
    None for a request without a routing record that harness.replay sent: it
    records no send time. It sends the warm phase of every scenario, the
    sequential scenarios' requests after the fault, and the idle scenario's
    requests after its idle period, one at a time."""
    return routed_utc(record) or record.get("sent_utc")


def _after(record: dict, since: str) -> bool:
    """Whether a request was routed after `since`. A request without any time was
    sent by harness.replay (request_utc), where only the warm phase comes before
    the fault."""
    t = request_utc(record)
    return _t(t) > _t(since) if t else record.get("phase") != "warm"


def _in_order(records: list[dict]) -> list[dict]:
    """Requests in the order the gateway routed them: by time, or by index when
    one has no time (only requests harness.replay sent, one at a time and in
    the order of their index)."""
    if all(request_utc(r) for r in records):
        return sorted(records, key=lambda r: _t(request_utc(r)))
    return sorted(records, key=lambda r: r["index"])


def _routed_to(results: list[dict], records: list[dict], pod: str, since: str) -> list[tuple[dict, dict]]:
    """(classification, record) of every request routed to `pod` after `since`, of
    any status and with or without a routing record (R1, R2), in routing order."""
    kinds = {c["index"]: c for c in results}
    mine = [r for r in records if r.get("target_pod") == pod and _after(r, since)]
    return [(kinds[r["index"]], r) for r in _in_order(mine)]


def first_routed_to(results: list[dict], records: list[dict], pod: str, since: str) -> dict | None:
    """The first request, of any status and with or without a routing record, that
    the gateway routed to `pod` after `since`."""
    routed = _routed_to(results, records, pod, since)
    return routed[0][1] if routed else None


def stale_count(results: list[dict], records: list[dict], bounds: dict[str, str], first_per_prefix: bool) -> dict:
    """Over-estimates on the pods of `bounds` (module docstring)."""
    firsts, repeats, after_failed = [], [], []
    for pod, since in bounds.items():
        seen, failed = set(), set()
        for c, r in _routed_to(results, records, pod, since):
            prefix = r["prefix_id"]
            if first_per_prefix and prefix in seen:
                # The first request took the prefix's slot, whatever it was: one
                # without a score or that failed still put the prefix in the
                # gateway's entries for the pod.
                repeats.append(c)
            elif not first_per_prefix and prefix in failed:
                after_failed.append(c)
            else:
                firsts.append(c)
            seen.add(prefix)
            if r.get("status") != 200:
                failed.add(prefix)
    counted = [c for c in firsts if c["kind"] in CLASSIFIED]
    repeated = [c for c in repeats if c["kind"] in CLASSIFIED]
    return {"stale": sum(1 for c in counted if c["kind"] == "over"), "routed": len(counted),
            "under": sum(1 for c in counted if c["kind"] == "under"),
            "unclassified": len(firsts) - len(counted),
            "repeat_over": sum(1 for c in repeated if c["kind"] == "over") if first_per_prefix else None,
            "repeat_routed": len(repeated) if first_per_prefix else None,
            "repeat_unclassified": len(repeats) - len(repeated) if first_per_prefix else None,
            "after_failed": None if first_per_prefix else len(after_failed),
            "after_failed_over": None if first_per_prefix else sum(1 for c in after_failed if c["kind"] == "over")}


def faulted_pod_counts(results: list[dict], records: list[dict], bounds: dict[str, str]) -> dict[str, dict]:
    """Per faulted pod: the kinds of the requests routed to it after its boundary,
    of any status and with or without a routing record ("skip": not classified)."""
    return {pod: dict(Counter(c["kind"] for c, _ in _routed_to(results, records, pod, since)))
            for pod, since in bounds.items()}


def without_record(records: list[dict], bounds: dict[str, str]) -> dict[str, int]:
    """Per faulted pod: the requests routed to it after its boundary without a routing record."""
    return {pod: sum(1 for r in records if r.get("target_pod") == pod and not r.get("gateway") and _after(r, since))
            for pod, since in bounds.items()}


def held_before(records: list[dict], pod: str, since: str) -> list[int]:
    """The prefixes of every request routed to `pod` before `since`, its boundary,
    of any status (R6, as revised): the gateway added each to the pod's entries
    when it routed the request, and the old engine could serve a request routed
    after the injection."""
    return sorted({r["prefix_id"] for r in records if r.get("target_pod") == pod and not _after(r, since)})


def stale_scores(records: list[dict], bounds: dict[str, str], held: dict[str, list[int]]) -> list[dict]:
    """Each restarted pod's raw prefix-cache score on the first request, per
    prefix it held (`held`, R6), routed after its boundary while it was a
    candidate (module docstring). A request that reached the pod without a
    score, of any status and with or without a routing record, ends the search
    for its prefix: the gateway added the prefix to the pod's entries when it
    routed the request. Blend-off records list only the matched pods and are
    not read."""
    readings = []
    for pod, since in bounds.items():
        mine, seen = set(held.get(pod, ())), set()
        for r in _in_order([r for r in records if _after(r, since)]):
            prefix = r["prefix_id"]
            if prefix not in mine or prefix in seen:
                continue
            last = (r.get("gateway") or [{}])[-1]
            score = (last.get("prefix_cache_raw") or {}).get(pod) if last.get("msg") == MULTI_STRATEGY else None
            if score is not None:
                readings.append({"pod": pod, "prefix_id": prefix, "index": r["index"], "score": score,
                                 "target_pod": r.get("target_pod")})
                seen.add(prefix)
            elif r.get("target_pod") == pod:
                seen.add(prefix)
    return readings


def after_fault_counts(results: list[dict], records: list[dict], injected_utc: str) -> dict:
    """Kinds of the requests routed after the injection, on any pod. A request with no
    routing record counts by its send time, or, in the sequential scenarios,
    which record no send time, when it is not a warm request."""
    by_index = {r["index"]: r for r in records}
    kinds = Counter()
    for c in results:
        r = by_index[c["index"]]
        t = routed_utc(r) or r.get("sent_utc")
        if (t and _t(t) > _t(injected_utc)) or (not t and r.get("phase") != "warm"):
            kinds[c["kind"]] += 1
    return dict(kinds)


def verification(rows: list[dict], checks: dict, results: list[dict], lines: list[str], end: dict,
                 year: int, first_per_prefix: bool = False) -> dict:
    """The verification row of one run (module docstring)."""
    run = next(r for r in rows if r.get("type") == "run")
    fault = next(r for r in rows if r.get("type") == "fault")
    records = [r for r in rows if r.get("type") == "request"]
    injected = fault["injected_utc"]
    problems = (image_problems(run["snapshot_start"].get("gateway") or {}, run.get("expected_gateway"))
                + config_problems(run.get("gateway_config"))
                + snapshot_problems(run["snapshot_start"], end, fault)
                + warm_problems(results, records))
    bounds = boundaries(fault)
    restarted = {pod: bounds[pod] for pod in engine_restarted_pods(fault) if pod in bounds}
    held = {pod: held_before(records, pod, since) for pod, since in bounds.items()}
    patterns = {}
    for pod, since in bounds.items():
        first = first_routed_to(results, records, pod, since)
        first_utc = request_utc(first) if first else None
        patterns[pod] = log_pattern(pod_log_events(lines, pod, year), injected, first_utc,
                                    untimed=first is not None and first_utc is None)
        patterns[pod]["first_routed_index"] = first["index"] if first else None
    scores = stale_scores(records, restarted, held) if restarted else None
    return {"type": "verification", "valid": bool(checks.get("ok")) and not problems,
            "checks_ok": bool(checks.get("ok")), "problems": problems, "snapshot_end": end,
            "boundaries": bounds, "first_per_prefix": first_per_prefix,
            "engine_restarted_pods": sorted(restarted), "held_before_boundary": held,
            "after_fault_counts": after_fault_counts(results, records, injected),
            "faulted_pod_counts": faulted_pod_counts(results, records, bounds),
            "without_record_on_faulted_pods": without_record(records, bounds),
            "stale": stale_count(results, records, restarted, first_per_prefix) if restarted else None,
            "stale_scores": scores, "patterns": patterns}
