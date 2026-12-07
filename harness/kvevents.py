"""vLLM's KV-cache events, and the blocks each engine holds according to them.

This is the record of docs/design.md, section 5.10: an account of each
engine's cache built only from the engine's own events, independent of the
gateway's code. Nothing here talks to the network (harness/subscriber.py does).

The wire format, read in vLLM 0.34.0 (vllm/distributed/kv_events.py):
- a PUB message is three frames: topic, an 8-byte big-endian sequence number,
  and a msgpack payload;
- the payload is an EventBatch encoded as an array: [ts, events, dp_rank];
- each event is a msgpack map tagged with "type" (BlockStored, BlockRemoved,
  AllBlocksCleared); an array whose first item is the type is also accepted.

BlockStored carries the engine hashes of one or more blocks, the parent hash
of its first block (each later block chains from the one before), and the
token IDs of all its blocks. vLLM keeps duplicate copies of a block with the
same content and sends BlockStored for each copy and BlockRemoved for each
evicted copy (BlockHashToBlockMap, vllm/v1/core/block_pool.py), so the record
counts copies per hash.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import msgpack

STORED, REMOVED, CLEARED = "BlockStored", "BlockRemoved", "AllBlocksCleared"


def _hash_key(h) -> bytes | int:
    """Engine block hashes are ints by default: vLLM 0.34.0 sends the low 64 bits
    of its sha256 block hash unless VLLM_KV_EVENTS_USE_INT_BLOCK_HASHES=0, which
    sends the bytes (maybe_convert_block_hash, vllm/v1/core/kv_cache_utils.py).
    Both are dict keys."""
    if isinstance(h, (bytes, int)):
        return h
    if isinstance(h, bytearray):
        return bytes(h)
    raise ValueError(f"unexpected block hash type {type(h).__name__}")


def hash_hex(h: bytes | int | None) -> str | None:
    if h is None:
        return None
    return h.hex() if isinstance(h, bytes) else f"int:{h}"


@dataclass
class Event:
    kind: str
    block_hashes: list = field(default_factory=list)
    parent: bytes | int | None = None
    token_ids: list[int] = field(default_factory=list)
    block_size: int | None = None
    medium: str | None = None


def _event(raw) -> Event:
    if isinstance(raw, dict):
        kind = raw.get("type")
        get = raw.get
    elif isinstance(raw, (list, tuple)) and raw:
        kind = raw[0]
        names = {STORED: ("block_hashes", "parent_block_hash", "token_ids", "block_size", "lora_id", "medium"),
                 REMOVED: ("block_hashes", "medium"), CLEARED: ()}.get(kind, ())
        values = dict(zip(names, raw[1:]))
        get = values.get
    else:
        raise ValueError(f"unexpected event {raw!r:.80}")
    if kind == STORED:
        parent = get("parent_block_hash")
        return Event(STORED, [_hash_key(h) for h in get("block_hashes") or []],
                     None if parent is None else _hash_key(parent),
                     list(get("token_ids") or []), get("block_size"), get("medium"))
    if kind == REMOVED:
        return Event(REMOVED, [_hash_key(h) for h in get("block_hashes") or []], medium=get("medium"))
    if kind == CLEARED:
        return Event(CLEARED)
    raise ValueError(f"unknown event type {kind!r}")


def decode_batch(payload: bytes) -> tuple[float, list[Event]]:
    """The engine's timestamp and the events of one batch."""
    data = msgpack.unpackb(payload, raw=False, strict_map_key=False)
    if not isinstance(data, (list, tuple)) or len(data) < 2:
        raise ValueError(f"unexpected batch {data!r:.80}")
    return float(data[0]), [_event(e) for e in data[1]]


@dataclass
class _Block:
    parent: bytes | int | None
    tokens: tuple[int, ...]
    copies: int = 0


class EngineRecord:
    """The blocks one engine holds, from its events alone.

    A block is held while at least one copy is. Lookups go by (parent, tokens),
    which is how vLLM chains a prompt's blocks, so the record needs no block
    hash computed outside the engine.
    """

    def __init__(self) -> None:
        self.blocks: dict = {}           # engine hash -> _Block
        self.by_content: dict = {}       # (parent hash, tokens) -> engine hash
        self.unknown_removals = 0        # BlockRemoved for a hash not held
        self.bad_stores = 0              # BlockStored whose tokens do not split into its blocks
        self.block_sizes: set[int] = set()   # sizes of the blocks stored
        self.media: set[str | None] = set()  # media named by BlockStored and BlockRemoved

    def apply(self, event: Event) -> None:
        if event.kind == CLEARED:
            self.clear()
        elif event.kind == STORED:
            n = len(event.block_hashes)
            if n == 0:
                return
            self.media.add(event.medium)
            if len(event.token_ids) % n:
                self.bad_stores += 1
                return
            size = len(event.token_ids) // n
            self.block_sizes.add(size)
            parent = event.parent
            for i, h in enumerate(event.block_hashes):
                tokens = tuple(event.token_ids[i * size:(i + 1) * size])
                block = self.blocks.get(h)
                if block is None:
                    block = self.blocks[h] = _Block(parent, tokens)
                    self.by_content[(parent, tokens)] = h
                block.copies += 1
                parent = h
        elif event.kind == REMOVED:
            self.media.add(event.medium)
            for h in event.block_hashes:
                block = self.blocks.get(h)
                if block is None or block.copies == 0:
                    self.unknown_removals += 1
                    continue
                block.copies -= 1

    def clear(self) -> None:
        """Everything the engine held is gone (AllBlocksCleared, or a reset the harness made)."""
        for block in self.blocks.values():
            block.copies = 0

    def held_copies(self) -> int:
        return sum(b.copies for b in self.blocks.values())

    def held_blocks(self, token_ids: list[int], block_size: int) -> int:
        """How many of the prompt's full blocks the engine holds, counted from the start.

        A block counts when the engine holds a block with the same tokens whose
        parent is the block counted before it (no parent for the first).
        """
        parent = None
        count = 0
        for i in range(len(token_ids) // block_size):
            h = self.by_content.get((parent, tuple(token_ids[i * block_size:(i + 1) * block_size])))
            if h is None or self.blocks[h].copies <= 0:
                break
            count += 1
            parent = h
        return count


def summarize(seq: int, ts: float, events: list[Event]) -> dict:
    """One batch as a run-file row: enough to rebuild the record (tokens included)."""
    out = []
    for e in events:
        if e.kind == STORED:
            out.append({"type": STORED, "hashes": [hash_hex(h) for h in e.block_hashes],
                        "parent": hash_hex(e.parent), "token_ids": e.token_ids, "medium": e.medium})
        elif e.kind == REMOVED:
            out.append({"type": REMOVED, "hashes": [hash_hex(h) for h in e.block_hashes], "medium": e.medium})
        else:
            out.append({"type": e.kind})
    return {"seq": seq, "ts": ts, "events": out}
