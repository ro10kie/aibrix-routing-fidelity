"""Capture the KV-event batches one vLLM engine publishes during a short
multi-turn, shared-prefix replay, as test data for the ingestion benchmark
(docs/design.md, section 5.16, Q-B (a) and its amendments).

- The script subscribes to a Ready engine pod's PUB port (5557) through a
  port-forward and records every live batch from then on.
- The replay's prompts are salted with the capture's start time, so that the
  engine holds none of their blocks beforehand: every block is stored after the
  subscription, and a fresh index can take every event.
- A start sentinel, a unique prompt of several blocks, is sent first, and the
  script waits for a batch, which shows the subscription is live. The replay
  then goes straight to the engine's HTTP port (no gateway). An end sentinel
  follows, and the script waits for a batch after it and then for QUIET_S
  without a batch, counted from the later of the last batch and the end
  sentinel's reply.
- It stops without writing if the sequence numbers have a gap, if the receive
  thread failed, or if a BlockStored's parent was not stored earlier in the
  capture (the engine held blocks from before).

It writes:
- <out>.bin: each batch's payload (the last frame), as a 4-byte big-endian
  length and the bytes, in the order received;
- <out>.json: the engine pod and its image, the engine's block size, the
  replay's settings and salt, the counts of batches and events, the sequence
  numbers, the .bin's sha256, and the harness commit.

Usage: uv run python -m bench.capture_kv_batches --context kind-aibrix-rf --out bench/testdata/vllm-0.34-cpu
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import msgpack
import zmq

from harness.cluster import Kube
from harness.replay import send_chat
from harness.workload import build_sessions, interleaved_order

PUB_PORT, HTTP_PORT = 5557, 8000


def _events(payload: bytes) -> list:
    batch = msgpack.unpackb(payload, raw=False, strict_map_key=False)
    return batch[1] if isinstance(batch, list) and len(batch) >= 2 else []


def _field(event, name: str, index: int):
    """A field of a map-encoded event (vLLM 0.24 and later) or of an array-encoded one."""
    if isinstance(event, dict):
        return event.get(name)
    return event[index] if isinstance(event, list) and len(event) > index else None


def _type(event) -> str:
    if isinstance(event, dict):
        return str(event.get("type"))
    if isinstance(event, list) and event:
        return str(event[0])
    return type(event).__name__


def event_types(payload: bytes) -> list[str]:
    """The type of each event in a vLLM batch, [ts, events] or [ts, events, rank]."""
    return [_type(e) for e in _events(payload)]


def orphans(payloads: list[bytes]) -> tuple[int, int]:
    """(BlockStored events, those whose parent was not stored earlier and still
    held), over the batches in order. Removals and clears are followed."""
    live: set = set()
    stored = bad = 0
    for p in payloads:
        for e in _events(p):
            t = _type(e)
            if t == "BlockStored":
                stored += 1
                parent = _field(e, "parent_block_hash", 2)
                if parent is not None and parent not in live:
                    bad += 1
                live.update(_field(e, "block_hashes", 1) or [])
            elif t == "BlockRemoved":
                live.difference_update(_field(e, "block_hashes", 1) or [])
            elif t == "AllBlocksCleared":
                live.clear()
    return stored, bad


def write_records(path: Path, payloads: list[bytes]) -> None:
    with path.open("wb") as f:
        for p in payloads:
            f.write(struct.pack(">I", len(p)))
            f.write(p)


def read_records(path: Path) -> list[bytes]:
    data, out, i = path.read_bytes(), [], 0
    while i < len(data):
        (n,) = struct.unpack_from(">I", data, i)
        out.append(data[i + 4:i + 4 + n])
        i += 4 + n
    if i != len(data):
        raise ValueError(f"{path}: trailing bytes")
    return out


def seq_gaps(seqs: list[int]) -> list[tuple[int, int]]:
    """(after, before) for each place where consecutive sequence numbers skip."""
    return [(a, b) for a, b in zip(seqs, seqs[1:]) if b != a + 1]


def ready_pod(pods: dict) -> dict:
    """The first pod that is Ready and not being deleted, from `kubectl get pods -o json`."""
    for p in pods.get("items", []):
        ready = any(c.get("type") == "Ready" and c.get("status") == "True"
                    for c in p.get("status", {}).get("conditions", []))
        if ready and not p["metadata"].get("deletionTimestamp"):
            return p
    raise SystemExit("no Ready engine pod")


def sentinel(name: str, salt: str) -> list[dict]:
    """A unique prompt of a few hundred tokens: several blocks, well under the
    engines' 2,048-token context (cluster/vllm/vllm.yaml)."""
    words = " ".join(f"{name}-{salt}-{i}" for i in range(25))
    return [{"role": "system", "content": f"Capture sentinel {name} {salt}. {words}"},
            {"role": "user", "content": "Say ok."}]


def git_head() -> str:
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "bench", "harness"],
                           capture_output=True, text=True).stdout.strip()
    return head + (" (with uncommitted or untracked changes in bench/ or harness/)" if dirty else "")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--context", required=True)
    ap.add_argument("--namespace", default="default")
    ap.add_argument("--selector", default="app=vllm-smollm2")
    ap.add_argument("--model", default="smollm2-135m")
    ap.add_argument("--out", required=True, help="path without extension")
    ap.add_argument("--sessions", type=int, default=12)
    ap.add_argument("--prefixes", type=int, default=3)
    ap.add_argument("--turns", type=int, default=4)
    ap.add_argument("--facts", type=int, default=40)
    ap.add_argument("--max-tokens", type=int, default=16)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--quiet-s", type=float, default=5.0)
    ap.add_argument("--wait-s", type=float, default=60.0, help="the longest wait for a sentinel's batch")
    args = ap.parse_args()

    kube = Kube(args.context, args.namespace)
    pod_obj = ready_pod(json.loads(kube.run("get", "pods", "-l", args.selector, "-o", "json")))
    pod = pod_obj["metadata"]["name"]
    status = next(c for c in pod_obj["status"]["containerStatuses"] if c["name"] == "vllm") \
        if any(c["name"] == "vllm" for c in pod_obj["status"]["containerStatuses"]) else pod_obj["status"]["containerStatuses"][0]
    block_size = kube.engine_block_size(pod)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    # Appended, not with_suffix: a name such as vllm-0.34-cpu has a dot of its own.
    bin_path, json_path = Path(f"{out}.bin"), Path(f"{out}.json")
    salt = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    harness = git_head()  # before the capture writes its own files into bench/

    received: list[tuple[int, float, bytes]] = []
    errors: list[str] = []
    stop = threading.Event()
    ctx = zmq.Context()
    with kube.port_forward(f"pod/{pod}", PUB_PORT, args.namespace) as pub, \
            kube.port_forward(f"pod/{pod}", HTTP_PORT, args.namespace) as http:
        sub = ctx.socket(zmq.SUB)
        sub.setsockopt(zmq.SUBSCRIBE, b"")
        sub.setsockopt(zmq.RCVHWM, 0)
        sub.connect(f"tcp://127.0.0.1:{pub}")

        def live() -> None:
            try:
                poller = zmq.Poller()
                poller.register(sub, zmq.POLLIN)
                while not stop.is_set():
                    if dict(poller.poll(100)):
                        frames = sub.recv_multipart()
                        received.append((int.from_bytes(frames[-2], "big", signed=True), time.monotonic(), frames[-1]))
            except Exception as e:  # the capture is then invalid
                errors.append(f"{type(e).__name__}: {e}")

        def send(messages: list[dict], what: str) -> None:
            r = send_chat(http, args.model, messages, args.max_tokens)
            if r["status"] != 200:
                raise SystemExit(f"{what} failed: {r['error']}")
            return r

        def wait_for_batch_after(t0: float, what: str) -> None:
            deadline = time.monotonic() + args.wait_s
            while not any(t > t0 for _, t, _ in received):
                if errors or time.monotonic() > deadline:
                    raise SystemExit(f"no batch after the {what} sentinel: {errors or 'timeout'}")
                time.sleep(0.1)

        thread = threading.Thread(target=live, daemon=True)
        thread.start()
        time.sleep(1.0)  # let the subscription reach the publisher
        started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        t0 = time.monotonic()
        send(sentinel("start", salt), "start sentinel")
        wait_for_batch_after(t0, "start")
        sessions = build_sessions(args.sessions, args.prefixes, args.turns, args.facts, args.seed, prefix_salt=salt)
        for sid, turn in interleaved_order(sessions, args.turns):
            s = sessions[sid]
            r = send(s.messages_for_turn(turn), f"session {sid} turn {turn}")
            s.assistant_replies.append(r["reply"])
        t1 = time.monotonic()
        send(sentinel("end", salt), "end sentinel")
        t_end = time.monotonic()
        wait_for_batch_after(t1, "end")
        while time.monotonic() - max(received[-1][1], t_end) < args.quiet_s:
            time.sleep(0.2)
        stop.set()
        thread.join(timeout=2)
        sub.close(linger=0)
    ctx.term()

    if errors:
        raise SystemExit(f"the receive thread failed: {errors}")
    seqs = [s for s, _, _ in received]
    gaps = seq_gaps(seqs)
    if gaps:
        raise SystemExit(f"sequence gaps {gaps}: the capture is incomplete")
    payloads = [p for _, _, p in received]
    stored, bad = orphans(payloads)
    if bad:
        raise SystemExit(f"{bad} of {stored} BlockStored events have a parent the capture never stored")
    types = Counter(t for p in payloads for t in event_types(p))
    write_records(bin_path, payloads)
    meta = {
        "pod": f"{args.namespace}/{pod}", "selector": args.selector, "model": args.model,
        "image": status.get("image"), "image_id": status.get("imageID"),
        "restart_count": status.get("restartCount"),
        "started_at": (status.get("state", {}).get("running") or {}).get("startedAt"),
        "block_size": block_size, "started": started, "salt": salt,
        "replay": {k: getattr(args, k) for k in ("sessions", "prefixes", "turns", "facts", "max_tokens", "seed", "quiet_s")},
        "requests": len(sessions) * args.turns + 2,
        "batches": len(payloads), "bytes": sum(len(p) for p in payloads),
        "events": dict(sorted(types.items())), "block_stored_orphans": bad,
        "seq_first": seqs[0], "seq_last": seqs[-1],
        "sha256": hashlib.sha256(bin_path.read_bytes()).hexdigest(),
        "harness": harness,
    }
    json_path.write_text(json.dumps(meta, indent=2) + "\n")
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
