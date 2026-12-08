"""Replace local paths in pprof profiles before they are committed
(docs/design.md, section 5.16, C5).

A Go profile is a gzipped `perftools.profiles.Profile` protocol buffer. Its
mappings name the binary that was profiled by its absolute path, which for
bench/run-profiles.sh is a per-user temporary directory. Every string of a
profile lives in its string table (field 6); this rewrites the strings that
start with a given prefix and copies every other field unchanged.

Usage: uv run python -m harness.pprofscrub <prefix> <replacement> <file.pprof>...
"""

from __future__ import annotations

import gzip
import sys
from pathlib import Path

STRING_TABLE = 6


def _varint(data: bytes, i: int) -> tuple[int, int]:
    shift = value = 0
    while True:
        b = data[i]
        i += 1
        value |= (b & 0x7F) << shift
        if not b & 0x80:
            return value, i
        shift += 7


def _put_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def rewrite_strings(message: bytes, prefix: str, replacement: str) -> tuple[bytes, int]:
    """The message with every string-table entry that starts with `prefix` given
    `replacement` in its place, and the number of entries changed."""
    out = bytearray()
    changed = i = 0
    while i < len(message):
        start = i
        key, i = _varint(message, i)
        field, wire = key >> 3, key & 7
        if wire == 0:
            _, i = _varint(message, i)
        elif wire == 1:
            i += 8
        elif wire == 5:
            i += 4
        elif wire == 2:
            n, j = _varint(message, i)
            value = message[j:j + n]
            i = j + n
            if field == STRING_TABLE:
                text = value.decode("utf-8")
                if text.startswith(prefix):
                    new = (replacement + text[len(prefix):]).encode("utf-8")
                    out += _put_varint(key) + _put_varint(len(new)) + new
                    changed += 1
                    continue
        else:
            raise ValueError(f"unsupported wire type {wire} at byte {start}")
        out += message[start:i]
    return bytes(out), changed


def scrub(path: Path, prefix: str, replacement: str) -> int:
    raw = gzip.decompress(path.read_bytes())
    new, changed = rewrite_strings(raw, prefix, replacement)
    if changed:
        path.write_bytes(gzip.compress(new))
    return changed


def main(argv: list[str]) -> None:
    if len(argv) < 3:
        sys.exit(__doc__.strip().splitlines()[-1])
    prefix, replacement = argv[0], argv[1]
    for name in argv[2:]:
        print(f"{name}: {scrub(Path(name), prefix, replacement)} strings replaced")


if __name__ == "__main__":
    main(sys.argv[1:])
