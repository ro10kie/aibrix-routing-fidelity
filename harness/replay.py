"""Replay a multi-turn, shared-prefix workload through the AIBrix gateway and
record, for every request, where it was routed and what the engines saw.

Requests are sent one at a time, so each engine's prefix-cache counters can be
read before and after a request and the change attributed to that request.

Per request the output records three things:
- the routing decision: the `target-pod` response header;
- the gateway's view: the prefix-match percentage per pod that the
  prefix-cache router logged for this request ID (needs the gateway at -v=4,
  see cluster/aibrix-kvsync);
- the engines' view: the change in each engine's prefix-cache query and hit
  counters (tokens) across the request.

This module only records observations. What counts as a divergence between the
gateway's view and the engines' is defined separately (docs/design.md, section 4).

Usage:
    uv run python -m harness.replay --sessions 4 --prefixes 2 --turns 3 --seed 0
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from harness.cluster import Kube, parse_route_logs
from harness.workload import build_sessions, interleaved_order

REPO = Path(__file__).resolve().parent.parent


def send_chat(port: int, model: str, messages: list[dict], max_tokens: int, timeout: float = 120.0) -> dict:
    body = json.dumps({"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0}).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=body,
        headers={"Content-Type": "application/json", "routing-strategy": "prefix-cache"},
    )
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status, headers, payload = resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as e:
        status, headers, payload = e.code, e.headers, e.read()
    latency = time.monotonic() - start
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        data = {"raw": payload.decode(errors="replace")[:500]}
    reply = ""
    if status == 200:
        reply = data["choices"][0]["message"]["content"]
    return {
        "status": status,
        "latency_s": round(latency, 4),
        "request_id": headers.get("request-id"),
        "target_pod": headers.get("target-pod"),
        "prompt_tokens": (data.get("usage") or {}).get("prompt_tokens"),
        "reply": reply,
        "error": None if status == 200 else data,
    }


def aibrix_commit() -> str | None:
    try:
        return subprocess.run(
            ["git", "-C", str(REPO.parent / "aibrix"), "rev-parse", "HEAD"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--sessions", type=int, default=4)
    ap.add_argument("--prefixes", type=int, default=2)
    ap.add_argument("--turns", type=int, default=3)
    ap.add_argument("--facts", type=int, default=40, help="sentences in each shared system prompt")
    ap.add_argument("--max-tokens", type=int, default=16)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--model", default="smollm2-135m")
    ap.add_argument("--engine-selector", default="app=vllm-smollm2")
    ap.add_argument("--context", default="kind-aibrix-rf")
    ap.add_argument("--out", type=Path, default=REPO / "runs")
    args = ap.parse_args(argv)

    kube = Kube(args.context)
    engines = kube.pods(args.engine_selector)
    if not engines:
        print(f"no engine pods match {args.engine_selector}", file=sys.stderr)
        return 1
    sessions = build_sessions(args.sessions, args.prefixes, args.turns, args.facts, args.seed)
    order = interleaved_order(sessions, args.turns)

    started = datetime.now(timezone.utc)
    run = {
        "type": "run",
        "started_utc": started.isoformat(timespec="seconds"),
        "aibrix_commit": aibrix_commit(),
        "context": args.context,
        "engines": [p.__dict__ for p in engines],
        "args": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(args).items()},
    }
    records = []
    gw_svc = kube.gateway_service()
    with kube.port_forward(f"svc/{gw_svc}", 80, "envoy-gateway-system") as port:
        for i, (sid, turn) in enumerate(order):
            s = sessions[sid]
            before = {p.name: kube.engine_counters(p.name) for p in engines}
            res = send_chat(port, args.model, s.messages_for_turn(turn), args.max_tokens)
            after = {p.name: kube.engine_counters(p.name) for p in engines}
            if res["status"] == 200:
                s.assistant_replies.append(res["reply"])
            else:
                s.assistant_replies.append("")  # keep later turns sendable
            engine_delta = {
                name: {
                    "query_tokens": after[name]["vllm:prefix_cache_queries_total"] - before[name]["vllm:prefix_cache_queries_total"],
                    "hit_tokens": after[name]["vllm:prefix_cache_hits_total"] - before[name]["vllm:prefix_cache_hits_total"],
                }
                for name in after
            }
            rec = {"type": "request", "index": i, "session": sid, "turn": turn, "prefix_id": s.prefix_id, **res,
                   "engines": engine_delta}
            records.append(rec)
            print(f"{i:3d} s{sid} t{turn} p{s.prefix_id} {res['status']} -> {res['target_pod']} "
                  f"prompt={res['prompt_tokens']} hit={engine_delta.get(res['target_pod'] or '', {}).get('hit_tokens')}")

    time.sleep(2)  # let the gateway flush its log lines
    routes = parse_route_logs(kube.gateway_logs(run["started_utc"]))
    for rec in records:
        rec["gateway"] = routes.get(rec["request_id"] or "", [])
    run["requests_without_gateway_record"] = sum(1 for r in records if not r["gateway"])

    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{started.strftime('%Y%m%dT%H%M%SZ')}-replay.jsonl"
    with path.open("w") as f:
        for row in [run, *records]:
            f.write(json.dumps(row) + "\n")
    print(f"\nwrote {path} ({len(records)} requests, "
          f"{run['requests_without_gateway_record']} without a gateway log record)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
