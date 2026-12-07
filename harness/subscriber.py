"""The subscriber of docs/design.md, section 5.10: each engine's KV events,
received directly from the engine, kept as a record of what it holds.

For each engine pod it opens two port-forwards from this machine, to the PUB
socket (5557) and the replay socket (5558), and:
- at the start, asks the replay socket for every batch from sequence 0;
- then applies live batches in sequence order, in a background thread;
- before each request (catch_up), asks the replay socket for the batches after
  the last one applied. vLLM puts a batch in its replay buffer when it sends it
  (ZmqEventPublisher, vllm/distributed/kv_events.py), so an answer with only the
  end marker shows that the record has every batch the engine has sent.

Batches that arrive out of order are held until the gap is filled from the
replay socket. Every gap and every batch that a check had to fetch is kept, for
the validity checks.
"""

from __future__ import annotations

import threading
import time
from contextlib import ExitStack
from datetime import datetime, timezone

import zmq

from harness.cluster import Kube
from harness.kvevents import CLEARED, EngineRecord, decode_batch, summarize

PUB_PORT, REPLAY_PORT = 5557, 5558
END_SEQ = -1


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class EngineSubscriber:
    def __init__(self, kube: Kube, pod: str, namespace: str = "default", replay_timeout_s: float = 5.0):
        self.kube, self.pod, self.namespace = kube, pod, namespace
        self.replay_timeout_ms = int(replay_timeout_s * 1000)
        self.record = EngineRecord()
        self.lock = threading.Lock()
        self.next_seq = 0
        self.pending: dict[int, bytes] = {}
        self.batches: list[dict] = []     # every applied batch, summarized, in order
        self.gaps: list[dict] = []        # live batches that arrived ahead of next_seq
        self.fetched: list[dict] = []     # replies with batches to a check after the start
        self.notes: list[dict] = []       # resets the harness made, decode errors
        self.last_arrival = time.monotonic()
        self._stack = ExitStack()
        self._ctx = zmq.Context()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- applying batches ---------------------------------------------------

    def _apply_locked(self, seq: int, payload: bytes, source: str) -> None:
        try:
            ts, events = decode_batch(payload)
        except Exception as e:  # kept for the checks; the batch still counts as received
            self.notes.append({"utc": _now(), "kind": "decode_error", "seq": seq, "error": f"{type(e).__name__}: {e}"})
            ts, events = 0.0, []
        for event in events:
            self.record.apply(event)
        row = summarize(seq, ts, events)
        row.update(source=source, received_utc=_now())
        self.batches.append(row)
        self.next_seq = seq + 1

    def _offer_locked(self, seq: int, payload: bytes, source: str) -> bool:
        """Apply a batch if it is the next one, hold it if it is ahead. True if it was new."""
        if seq < self.next_seq or seq in self.pending:
            return False
        if seq > self.next_seq:
            if source == "live" and not self.pending:
                self.gaps.append({"utc": _now(), "expected": self.next_seq, "got": seq})
            self.pending[seq] = payload
            return True
        self._apply_locked(seq, payload, source)
        while self.next_seq in self.pending:
            self._apply_locked(self.next_seq, self.pending.pop(self.next_seq), source + "+held")
        return True

    # -- sockets ------------------------------------------------------------

    def start(self) -> None:
        try:
            self._start()
        except Exception:
            self.close()
            raise

    def _start(self) -> None:
        pub = self._stack.enter_context(self.kube.port_forward(f"pod/{self.pod}", PUB_PORT, self.namespace))
        rep = self._stack.enter_context(self.kube.port_forward(f"pod/{self.pod}", REPLAY_PORT, self.namespace))
        self._sub = self._ctx.socket(zmq.SUB)
        self._sub.setsockopt(zmq.SUBSCRIBE, b"")
        self._sub.setsockopt(zmq.RCVHWM, 0)
        self._sub.connect(f"tcp://127.0.0.1:{pub}")
        self._dealer = self._ctx.socket(zmq.DEALER)
        self._dealer.setsockopt(zmq.LINGER, 0)
        self._dealer.connect(f"tcp://127.0.0.1:{rep}")
        time.sleep(0.5)  # let the subscription reach the publisher before the replay
        self._replay_into(0, check=False)
        self._thread = threading.Thread(target=self._live, name=f"sub-{self.pod}", daemon=True)
        self._thread.start()

    def _live(self) -> None:
        try:
            poller = zmq.Poller()
            poller.register(self._sub, zmq.POLLIN)
            while not self._stop.is_set():
                if not dict(poller.poll(100)):
                    continue
                frames = self._sub.recv_multipart()
                if len(frames) < 3:
                    with self.lock:
                        self.notes.append({"utc": _now(), "kind": "live_error", "error": f"{len(frames)} frames"})
                    continue
                seq = int.from_bytes(frames[-2], "big", signed=True)
                with self.lock:
                    self.last_arrival = time.monotonic()
                    self._offer_locked(seq, frames[-1], "live")
        except Exception as e:  # recorded: a dead live thread makes the run invalid
            if not self._stop.is_set():
                with self.lock:
                    self.notes.append({"utc": _now(), "kind": "live_error", "error": f"{type(e).__name__}: {e}"})

    def _replay_into(self, start_seq: int, check: bool) -> list[int]:
        """Ask the replay socket for batches from start_seq and apply them.
        Returns every sequence number that came back, before the end marker."""
        self._dealer.send_multipart([b"", start_seq.to_bytes(8, "big")])
        returned, new = [], []
        while True:
            if not self._dealer.poll(self.replay_timeout_ms):
                raise RuntimeError(f"replay from {self.pod} timed out (from seq {start_seq})")
            frames = self._dealer.recv_multipart()
            seq = int.from_bytes(frames[-2], "big", signed=True)
            if seq == END_SEQ:
                break
            returned.append(seq)
            with self.lock:
                if self._offer_locked(seq, frames[-1], "replay"):
                    new.append(seq)
        if check and returned:
            self.fetched.append({"utc": _now(), "from_seq": start_seq, "returned": returned, "new": new})
        return returned

    def catch_up(self) -> list[int]:
        """Fetch any batch the engine has sent and the record lacks. Empty when up to date."""
        with self.lock:
            start = self.next_seq
        return self._replay_into(start, check=True)

    def clear(self, why: str) -> None:
        """Empty the record now: the harness's own reset of the engine succeeded."""
        with self.lock:
            self.record.clear()
            self.notes.append({"utc": _now(), "kind": "cleared", "why": why, "after_seq": self.next_seq - 1})

    def close(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        alive = bool(self._thread and self._thread.is_alive())
        for name in ("_dealer",) if alive else ("_sub", "_dealer"):
            s = getattr(self, name, None)
            if s is not None:
                s.close(linger=0)
        if not alive:  # a context with an open socket would block term()
            self._ctx.term()
        self._stack.close()

    # -- reading ------------------------------------------------------------

    def held_blocks(self, token_ids: list[int], block_size: int) -> int:
        with self.lock:
            return self.record.held_blocks(token_ids, block_size)

    def last_seq(self) -> int:
        with self.lock:
            return self.next_seq - 1

    def row(self) -> dict:
        with self.lock:
            return {"type": "subscriber", "pod": self.pod, "last_seq": self.next_seq - 1,
                    "held_pending": sorted(self.pending), "gaps": self.gaps, "fetched": self.fetched,
                    "notes": self.notes, "unknown_removals": self.record.unknown_removals,
                    "bad_stores": self.record.bad_stores, "block_sizes": sorted(self.record.block_sizes),
                    "media": sorted(m for m in self.record.media if m is not None)
                    + (["<none>"] if None in self.record.media else []),
                    "batches": self.batches}


class Subscribers:
    """One EngineSubscriber per engine pod."""

    def __init__(self, kube: Kube, pods: list[str], namespace: str = "default"):
        self.by_pod = {p: EngineSubscriber(kube, p, namespace) for p in pods}
        self.quiet_timeouts: list[str] = []

    def __enter__(self) -> Subscribers:
        started = []
        try:
            for s in self.by_pod.values():
                s.start()
                started.append(s)
        except Exception:
            for s in started:
                s.close()
            raise
        return self

    def __exit__(self, *exc) -> None:
        for s in self.by_pod.values():
            s.close()

    def settle(self, since_reply: float, quiet_s: float = 0.5, max_wait_s: float = 30.0) -> dict:
        """Wait until quiet_s has passed since the last reply and since the last
        batch from any engine, then fetch what the record lacks (section 5.10).
        Returns what each engine's check fetched, empty when up to date."""
        deadline = time.monotonic() + max_wait_s
        while True:
            now = time.monotonic()
            last = max(s.last_arrival for s in self.by_pod.values())
            if now - since_reply >= quiet_s and now - last >= quiet_s:
                break
            if now > deadline:  # recorded: the quiet period was not reached
                self.quiet_timeouts.append(_now())
                break
            time.sleep(0.05)
        return {pod: s.catch_up() for pod, s in self.by_pod.items()}

    def snapshot(self, token_ids: list[int], block_size: int) -> dict:
        return {pod: {"h": s.held_blocks(token_ids, block_size), "last_seq": s.last_seq()}
                for pod, s in self.by_pod.items()}

    def rows(self) -> list[dict]:
        return [s.row() for s in self.by_pod.values()]
