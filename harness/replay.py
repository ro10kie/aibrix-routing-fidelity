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


def send_chat(port: int, model: str, messages: list[dict], max_tokens: int, timeout: float = 120.0,
              routing_strategy: str = "prefix-cache") -> dict:
    # routing_strategy is the gateway's routing-strategy header. Every experiment so far
    # measures the prefix-cache router, hence the default. harness/gatewayexport.py sends
    # "random" (docs/design.md, 5.20, V1-D): with the remote tokenizer on, as on this
    # cluster, the gateway under prefix-cache makes a remote tokenizer that posts each
    # routed prompt, and a health probe every 30 s, to the /tokenize of one ready pod of
    # the model picked at random (with no tokenizer endpoint configured;
    # prefixcache/tokenizer_pool.go, findEndpointForModel); a random request makes none.
    body = json.dumps({"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0}).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=body,
        headers={"Content-Type": "application/json", "routing-strategy": routing_strategy},
    )
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status, headers, payload = resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as e:
        status, headers, payload = e.code, e.headers, e.read()
    except (urllib.error.URLError, OSError) as e:  # timeout or connection reset: recorded as a failed request
        return {"status": None, "latency_s": round(time.monotonic() - start, 4), "request_id": None,
                "target_pod": None, "prompt_tokens": None, "cached_tokens": None, "reply": "",
                "error": f"{type(e).__name__}: {e}"}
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
        **usage_fields(data),
        "reply": reply,
        "error": None if status == 200 else data,
        # The engine's own timing, when it runs with --enable-per-request-metrics
        # (docs/design.md, section 5.12); None otherwise.
        "engine_metrics": data.get("metrics") if status == 200 else None,
    }


def usage_fields(data: dict) -> dict:
    """prompt_tokens, and the engine's per-request prefix-cache hit (cached_tokens).

    cached_tokens is None when the engine does not report it (vLLM without
    --enable-prompt-tokens-details).
    """
    usage = data.get("usage") or {}
    details = usage.get("prompt_tokens_details") or {}
    return {"prompt_tokens": usage.get("prompt_tokens"), "cached_tokens": details.get("cached_tokens")}


def aibrix_commit() -> str | None:
    try:
        return subprocess.run(
            ["git", "-C", str(REPO.parent / "aibrix"), "rev-parse", "HEAD"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def harness_commit(repo: Path = REPO) -> dict:
    """This repository's commit, and whether the files a run uses (harness/ and
    cluster/, new files included) differ from it, so that a run file names the
    harness that wrote it and checked it. Changes elsewhere, for example to
    WORKLOG.md while an arm runs, do not count."""
    try:
        head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                              check=True, capture_output=True, text=True).stdout.strip()
        changes = subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--", "harness", "cluster"],
                                 check=True, capture_output=True, text=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return {"commit": None, "changed": None}
    return {"commit": head, "changed": bool(changes)}


def gateway_port(kube: Kube):
    """Context manager: a local port forwarded to the AIBrix gateway's Envoy Service."""
    return kube.port_forward(f"svc/{kube.gateway_service()}", 80, "envoy-gateway-system")


def run_meta(kube: Kube, engines, args: argparse.Namespace, started: datetime, kind: str) -> dict:
    return {
        "type": "run",
        "kind": kind,
        "started_utc": started.isoformat(timespec="seconds"),
        "aibrix_commit": aibrix_commit(),
        "harness": harness_commit(),
        "context": kube.context,
        "block_size": kube.engine_block_size(engines[0].name),
        "gateway_config": kube.gateway_config(),
        "node_clock_skew_s": kube.node_clock_skew_s(),
        "engines": [p.__dict__ for p in engines],
        "args": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(args).items()},
    }


def replay_requests(kube: Kube, port: int, engines, sessions, order, model: str, max_tokens: int,
                    phase: str | None = None, start_index: int = 0) -> list[dict]:
    """Send (session, turn) pairs one at a time and record each request.

    `engines` are the engine pods whose counters are read before and after each
    request; pass the current pods (names change when a pod is replaced).
    """
    by_id = {s.session_id: s for s in sessions}
    records = []
    for offset, (sid, turn) in enumerate(order):
        s = by_id[sid]
        before = {p.name: kube.engine_counters(p.name) for p in engines}
        res = send_chat(port, model, s.messages_for_turn(turn), max_tokens)
        after = {p.name: kube.engine_counters(p.name) for p in engines}
        s.assistant_replies.append(res["reply"] if res["status"] == 200 else "")  # keep later turns sendable
        engine_delta = {
            name: {
                "query_tokens": after[name]["vllm:prefix_cache_queries_total"] - before[name]["vllm:prefix_cache_queries_total"],
                "hit_tokens": after[name]["vllm:prefix_cache_hits_total"] - before[name]["vllm:prefix_cache_hits_total"],
            }
            for name in after
        }
        i = start_index + offset
        rec = {"type": "request", "index": i, "phase": phase, "session": sid, "turn": turn,
               "prefix_id": s.prefix_id, **res, "engines": engine_delta}
        records.append(rec)
        tag = f"{phase} " if phase else ""
        print(f"{i:3d} {tag}s{sid} t{turn} p{s.prefix_id} {res['status']} -> {res['target_pod']} "
              f"prompt={res['prompt_tokens']} hit={engine_delta.get(res['target_pod'] or '', {}).get('hit_tokens')}")
    return records


def attach_gateway_views(kube: Kube, records: list[dict], since_rfc3339: str) -> int:
    """Join the gateway's per-request log records by request ID. Returns how many have none."""
    time.sleep(2)  # let the gateway flush its log lines
    routes = parse_route_logs(kube.gateway_logs(since_rfc3339), datetime.fromisoformat(since_rfc3339).year)
    for rec in records:
        rec["gateway"] = routes.get(rec["request_id"] or "", [])
    return sum(1 for r in records if not r["gateway"])


def write_run(out_dir: Path, started: datetime, suffix: str, rows: list[dict]) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{started.strftime('%Y%m%dT%H%M%SZ')}-{suffix}.jsonl"
    with path.open("w") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    return path


def add_workload_args(ap: argparse.ArgumentParser) -> None:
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    add_workload_args(ap)
    args = ap.parse_args(argv)

    kube = Kube(args.context)
    engines = kube.pods(args.engine_selector)
    if not engines:
        print(f"no engine pods match {args.engine_selector}", file=sys.stderr)
        return 1
    sessions = build_sessions(args.sessions, args.prefixes, args.turns, args.facts, args.seed)
    order = interleaved_order(sessions, args.turns)

    started = datetime.now(timezone.utc)
    run = run_meta(kube, engines, args, started, "replay")
    with gateway_port(kube) as port:
        records = replay_requests(kube, port, engines, sessions, order, args.model, args.max_tokens)
    run["requests_without_gateway_record"] = attach_gateway_views(kube, records, run["started_utc"])
    path = write_run(args.out, started, "replay", [run, *records])
    print(f"\nwrote {path} ({len(records)} requests, "
          f"{run['requests_without_gateway_record']} without a gateway log record)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
