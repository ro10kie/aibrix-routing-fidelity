"""M4 of docs/design.md, section 5.17: how much of a scrape changes between
scrapes, from a capture of one vLLM engine's /metrics (bench/capture_metrics.py)
and the gateway's own assignment of lines to families
(bench/scrapechange/familylines_test.go, run by bench/run-scrape-change.sh).

The method (5.17, M4):
- The engine's /metrics is fetched every 50 ms for 60 s, idle and under the
  harness's replay load. Slot k of a phase is the k-th 50 ms tick.
- For each family the gateway reads (the set rawFamiliesToParse gives for the
  cache's list of names): the share of consecutive pairs of scrapes in which
  the family's lines are byte-identical.
- For each scrape: the share of the bytes the gateway reads that lie in
  unchanged families.
- The estimate for item 3, not a bound: M1's parse share, taken again on a
  captured payload, times the unchanged share of the read bytes.

Definitions used here and printed in the table:
- "Bytes the gateway reads" are the bytes of the lines the gateway's family
  filter passes to the parser for the read set: the read families' lines plus
  the lines it keeps whatever the set ("always kept"). The whole body, which
  the fetch reads and the filter scans, is shown beside it.
- A "consecutive pair" is two captured scrapes in adjacent slots, 50 ms apart
  by schedule. A phase's scheduled pairs are its adjacent slots; a pair whose
  slot was missed is dropped and counted. A phase that drops more than
  DROPPED_LIMIT (10 %) of its scheduled pairs is marked "not usable for the
  estimate"; the table is still written (amendment E2, 3(c)).
- A family "unchanged" in a pair is present in both scrapes with the same
  bytes and the same sha256. A family present in one scrape of the pair only
  counts as changed; a family absent from both is not counted.
- The unchanged share that enters the estimate is the load phase's ratio of
  sums: unchanged bytes over read bytes, summed over all pairs (byte-weighted).
  Shown beside it (E2, 3(a)): the idle phase's ratio; the load median per
  scrape; the "every-pair floor", the share of the read bytes in families
  unchanged in every pair of the load phase, which does not depend on how
  busy the CPU engine was; and the engine's finished requests a second.
- A median is the middle value, or the mean of the two middle values when
  their number is even (statistics.median). The other percentiles (p10, p90,
  p99) are nearest-rank: the value at rank ceil(q * n) of the sorted values.
- Every share is an exact fraction of integer counts (bytes, pairs, M1's
  samples), printed and judged by harness.scrapebench's one rule: percent to
  one decimal, rounded half up, and a threshold is reached when the printed
  figure reaches it (E2, item 4).
- Item 3 is judged as M1 judges an item (S-F (b); E2, 3(d) and 4): the
  estimate is made from M1's CPU parse share and from its bytes parse share
  (M1's run on payload-load.txt); item 3 is listed if either reaches 5 %.
- "Together" with item 3: M1's union of the listed items 1, 2 and 4, per
  measure, plus item 3's estimate on the same measure, only if no sample of
  that M1 run lies both under parseFamilies and under a listed item (M1's
  shares.json, parsing_and_listed); otherwise the script stops and writes
  no table. It passes if either measure reaches 20 %. If the load phase is
  not usable, no estimate is made, item 3 is not listed, and "together" is
  M1's union alone.
- Each scrape's response time is kept in the capture and summarised here.

Commands (run from the repository root; paths are repository-relative):
  bodies <phase.jsonl.xz> <out.bin>        the captured bodies, for the Go test
  bodies --raw <file> <out.bin>            one file as one body (upstream's sample)
  sample <lines.jsonl> [--expect P K]      families present and bytes kept on the sample
  check-capture <capture dir>              file hashes against capture.json
  store <tmp> <out> --capture DIR --commit C --go TEXT --harness TEXT
  table <capture dir> <out dir> [--m1-run DIR]

Usage: bench/run-scrape-change.sh runs them in order.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import lzma
import math
import re
import socket
import statistics
import struct
import sys
from collections import Counter
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

from harness.cluster import parse_prometheus
# MAIN: upstream main fixed for M2 and M4 (docs/design.md 5.17, amendment E1),
# defined once in harness.scrapebench. _meta reads a "key: value" line of
# M1's meta.txt, as M1's own table does.
from harness.scrapebench import (ITEM_NAMES, ITEM_THRESHOLD, MAIN, TOGETHER_THRESHOLD, _meta, exceeds, pct_text,
                                 bound_text, reaches, share)
from harness.scrapeimport import whole_word

PHASES = ("idle", "load")
# ITEM_THRESHOLD (5 %) and TOGETHER_THRESHOLD (20 %) are S-F (b)'s, imported
# from harness.scrapebench so that M1 and M4 judge alike.
# A phase that drops more than this share of its scheduled pairs, in percent,
# is not usable for the estimate (amendment E2, 3(c)).
DROPPED_LIMIT = 10
# The engine's count of finished requests, one series per finished_reason.
FINISHED = "vllm:request_success_total"
# The files a capture directory holds; capture.json lists the sha256 of the others.
CAPTURE_FILES = ("idle.jsonl.xz", "load.jsonl.xz", "payload-load.txt")
# Path fragments that must not reach a committed file.
PATH_MARKERS = ("/Users/", "/home/", "/private/", "/var/folders/", "/root/", "/tmp/")


# --- Records: one JSON line per slot, in xz ----------------------------------

def write_phase(path: Path, records: list[dict]) -> None:
    """One JSON line per record. xz, because consecutive bodies are nearly
    identical and gzip's 32 KB window is smaller than one body."""
    # newline="\n": no newline translation, so a body comes back byte for byte.
    with lzma.open(path, "wt", preset=9, encoding="utf-8", newline="\n") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_phase(path: Path) -> list[dict]:
    with lzma.open(path, "rt", encoding="utf-8", newline="\n") as f:
        return [json.loads(line) for line in f]


def captured(records: list[dict]) -> dict[int, dict]:
    """Slot -> record, for the scrapes that were made and answered 200."""
    return {r["slot"]: r for r in records if not r.get("missed") and r.get("status") == 200}


def pairs(slots) -> list[tuple[int, int]]:
    """The consecutive pairs (k, k+1) among the captured slots. Two captured
    scrapes on either side of a missed slot form no pair; scheduled_pairs
    counts the pairs dropped that way."""
    s = sorted(slots)
    return [(a, b) for a, b in zip(s, s[1:]) if b == a + 1]


def scheduled_pairs(records: list[dict]) -> int:
    """The pairs the phase's schedule holds: adjacent slots (k, k+1) that both
    have a record, whether scraped, missed or answered other than 200. The
    capture writes one record per slot, so for slots 0..n-1 this is n - 1.
    The pairs not formed among them are the dropped pairs."""
    slots = {r["slot"] for r in records}
    return sum(1 for k in slots if k + 1 in slots)


def header(record: dict, name: str) -> str | None:
    """A response header of a record, by name in any case; None if absent."""
    for key, value in record.get("headers", []):
        if key.lower() == name.lower():
            return value
    return None


# --- The bodies file for the Go test ------------------------------------------

def _write_records(path: Path, blobs: list[bytes]) -> None:
    # Each body as a 4-byte big-endian length and its bytes (readBodies in
    # familylines_test.go; the format of bench/capture_kv_batches.py).
    with path.open("wb") as f:
        for blob in blobs:
            f.write(struct.pack(">I", len(blob)))
            f.write(blob)


def write_bodies(records: list[dict], path: Path) -> int:
    """The bodies of the captured scrapes, in slot order. Returns their count."""
    cap = captured(records)
    _write_records(path, [cap[slot]["body"].encode("utf-8") for slot in sorted(cap)])
    return len(cap)


def write_raw_body(src: Path, path: Path) -> None:
    """One file, unchanged, as the only body."""
    _write_records(path, [src.read_bytes()])


def read_lines(path: Path) -> tuple[list[str], list[dict]]:
    """The Go test's output, plain or xz: the family set, then one report per body."""
    opener = lzma.open if path.suffix == ".xz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    if not rows or "families" not in rows[0] or not isinstance(rows[0]["families"], list):
        raise ValueError(f"{path}: the first line is not the family set")
    return rows[0]["families"], rows[1:]


# --- Reading a body -------------------------------------------------------------

def has_series(text: str, name: str) -> bool:
    """Whether a sample line of the metric `name` (exactly) is in the body."""
    return re.search(rf"^{re.escape(name)}[{{ ]", text, re.M) is not None


def finished_requests(text: str) -> float | None:
    """vllm:request_success_total summed over its label sets (every
    finished_reason); None if the body does not name it. parse_prometheus
    matches names exactly, so vllm:request_success_created is not summed."""
    if not has_series(text, FINISHED):
        return None
    return parse_prometheus(text, (FINISHED,))[FINISHED]


# --- Privacy -------------------------------------------------------------------

def local_paths(text: str, extra: tuple[str, ...] = ()) -> list[str]:
    """What in text could name this machine or its user: path fragments, and
    the user name and short host name as whole words if at least 4 characters
    long (shorter ones match too much). The names are looked up here and never
    written; the result names the kind of hit, not the string.

    "Whole word" is harness.scrapeimport.whole_word: case-insensitive, with no
    letter, digit or `_` just before or after. So `build-alice` holds the name
    `alice`, and `scrape_benchmark` does not hold `scrape`. `extra` adds names
    to look for (the tests use it)."""
    hits = [m for m in PATH_MARKERS if m in text]
    names = {"the user name": getpass.getuser(),
             "the host name": socket.gethostname().split(".")[0]}
    names.update({f"marker {i + 1}": s for i, s in enumerate(extra)})
    for label, value in names.items():
        if len(value) >= 4 and whole_word(value).search(text):
            hits.append(label)
    return hits


def _refuse_paths(text: str, what: str) -> None:
    hits = local_paths(text)
    if hits:
        raise SystemExit(f"{what}: found {', '.join(hits)}; nothing written")


def _relative(path: Path, what: str) -> None:
    if path.is_absolute() or ".." in path.parts:
        raise SystemExit(f"{what} must be a relative path inside the repository: {path}")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- Checks on the inputs ---------------------------------------------------------

def check_capture(capture: Path) -> dict:
    """The capture directory holds its files, their sha256 match capture.json,
    and payload-load.txt is the last captured load body. Returns capture.json."""
    meta_path = capture / "capture.json"
    if not meta_path.is_file():
        raise SystemExit(f"{meta_path} is missing")
    meta = json.loads(meta_path.read_text())
    for name in CAPTURE_FILES:
        path = capture / name
        if not path.is_file():
            raise SystemExit(f"{path} is missing")
        if meta.get("files", {}).get(name) != sha256_file(path):
            raise SystemExit(f"{path}: its sha256 differs from capture.json")
    load = captured(read_phase(capture / "load.jsonl.xz"))
    if not load or (capture / "payload-load.txt").read_bytes() != load[max(load)]["body"].encode("utf-8"):
        raise SystemExit("payload-load.txt is not the last captured load body")
    return meta


def sample_check(path: Path, expect: tuple[int, int] | None = None) -> dict:
    """Families present and bytes kept on upstream's sample (one body). With
    expect = (present, kept), stop unless both match."""
    families, reports = read_lines(path)
    if len(reports) != 1:
        raise SystemExit(f"{path}: {len(reports)} reports, expected 1")
    r = reports[0]
    got = {"families_in_set": len(families), "families_present": len(r["families"]),
           "kept_bytes": r["kept_bytes"], "body_bytes": r["body_bytes"],
           "always_kept_bytes": r["always_kept"]["bytes"]}
    if expect is not None and (got["families_present"], got["kept_bytes"]) != tuple(expect):
        raise SystemExit(f"upstream's sample: {got['families_present']} families present and "
                         f"{got['kept_bytes']} bytes kept, expected {expect[0]} and {expect[1]}")
    return got


# --- store: align the Go reports with the slots, and keep them ------------------------

def store(tmp: Path, out: Path, capture: Path, commit: str, go: str, harness: str) -> None:
    """Check the Go reports against the captured bodies, add each report's
    slot, and write family-lines-<phase>.jsonl.xz, families.json and meta.txt."""
    names = json.loads((tmp / "names.json").read_text())
    sample_families = read_lines(tmp / "sample-lines.jsonl")[0]
    sample = sample_check(tmp / "sample-lines.jsonl")
    targets = [out / f"family-lines-{p}.jsonl.xz" for p in PHASES] + [out / "families.json", out / "meta.txt"]
    for t in targets:
        if t.exists():
            raise SystemExit(f"{t} exists; nothing written")
    texts = {}
    for phase in PHASES:
        cap = captured(read_phase(capture / f"{phase}.jsonl.xz"))
        families, reports = read_lines(tmp / f"{phase}-lines.jsonl")
        if families != sample_families:
            raise SystemExit(f"{phase}: another family set than on the sample")
        slots = sorted(cap)
        # The Go test reports the bodies in the order write_bodies wrote them,
        # which is slot order. The counts and each body's length guard that.
        if len(reports) != len(slots):
            raise SystemExit(f"{phase}: {len(reports)} reports for {len(slots)} captured scrapes")
        for i, (slot, report) in enumerate(zip(slots, reports)):
            if report["index"] != i or report["body_bytes"] != len(cap[slot]["body"].encode("utf-8")):
                raise SystemExit(f"{phase}: report {i} does not match the body of slot {slot}")
            report["slot"] = slot
        text = "".join(json.dumps(row) + "\n" for row in [{"families": families}] + reports)
        _refuse_paths(text, f"{phase} family lines")
        texts[phase] = text
    out.mkdir(parents=True, exist_ok=True)
    for phase in PHASES:
        with lzma.open(out / f"family-lines-{phase}.jsonl.xz", "wt", preset=9, encoding="utf-8", newline="\n") as f:
            f.write(texts[phase])
    families_json = {
        "aibrix": commit,
        "go": go,
        "metric_names": names,
        "families": sample_families,
        "how": "rawFamiliesToParse(getAllAvailableMetrics(), EngineNameVLLM, preferOmni true)",
        "upstream_sample": {"file": "pkg/metrics/testdata/vllm_metrics.txt", **sample},
    }
    files = {name: sha256_file(capture / name) for name in ("capture.json",) + CAPTURE_FILES}
    meta = [
        "measurement: M4, docs/design.md 5.17",
        f"aibrix: {commit}, exported with git archive",
        f"harness: {harness}",
        f"go: {go}",
        f"capture: {capture}; " + ", ".join(f"{n} sha256 {h}" for n, h in files.items()),
        f"families: {len(sample_families)} in the set from {len(names)} metric names",
        f"upstream sample: {sample['families_present']} families present, "
        f"{sample['kept_bytes']} of {sample['body_bytes']} bytes kept",
        f"stored: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
    ]
    for text, what in ((json.dumps(families_json, indent=2) + "\n", "families.json"), ("\n".join(meta) + "\n", "meta.txt")):
        _refuse_paths(text, what)
        (out / what).write_text(text)
    print(f"wrote {out}: {len(sample_families)} families, "
          + ", ".join(f"{p} {texts[p].count(chr(10)) - 1} scrapes" for p in PHASES))


# --- The computations ------------------------------------------------------------

def family_change(reports: dict[int, dict], pair_list: list[tuple[int, int]], families: list[str]) -> dict:
    """For each family of the set: the pairs in which it is present in at least
    one scrape, those in which it is unchanged, their share (None with no such
    pair), how many scrapes hold it, and its mean bytes over those scrapes."""
    out = {}
    for name in families:
        present = unchanged = 0  # integer counts of pairs
        for a, b in pair_list:
            fa, fb = reports[a]["families"].get(name), reports[b]["families"].get(name)
            if fa is None and fb is None:
                continue  # absent from both: not counted
            present += 1
            if fa == fb:  # same bytes and same sha256
                unchanged += 1
        sizes = [r["families"][name]["bytes"] for r in reports.values() if name in r["families"]]
        out[name] = {"pairs_present": present, "pairs_unchanged": unchanged,
                     "share": share(unchanged, present) if present else None,
                     "scrapes": len(sizes), "mean_bytes": statistics.fmean(sizes) if sizes else None}
    return out


def scrape_unchanged(reports: dict[int, dict], pair_list: list[tuple[int, int]]) -> list[dict]:
    """For the second scrape of each pair: the bytes the gateway reads, those
    in families (or always-kept lines) unchanged since the previous slot, and
    their share. The first scrape of a phase, and a scrape after a gap, have
    no previous scrape and so no share."""
    rows = []
    for a, b in pair_list:
        prev, cur = reports[a], reports[b]
        same = sum(fl["bytes"] for name, fl in cur["families"].items() if prev["families"].get(name) == fl)
        if cur["always_kept"]["bytes"] and prev["always_kept"] == cur["always_kept"]:
            same += cur["always_kept"]["bytes"]
        read = cur["kept_bytes"]
        if read <= 0:
            raise ValueError(f"slot {b}: the gateway reads no bytes")
        rows.append({"slot": b, "read_bytes": read, "unchanged_bytes": same, "share": share(same, read),
                     "body_bytes": cur["body_bytes"]})
    return rows


def every_pair_floor(reports: dict[int, dict], pair_list: list[tuple[int, int]]) -> dict:
    """The share of the read bytes that lies in families unchanged in EVERY
    pair of the phase (amendment E2, 3(a)).

    A family is "unchanged in every pair" if, in each pair where it is
    present in at least one scrape, it is present in both with the same bytes
    and sha256 (family_change's rule), and it is present in at least one
    pair. The always-kept lines count as one more such part. The share is a
    ratio of sums over the same pairs and the same read bytes as
    ratio_of_sums: the bytes of those families in the second scrape of each
    pair, over the read bytes of that scrape.

    It is a floor of ratio_of_sums: a family unchanged in every pair is
    unchanged in each one. It does not depend on how often the engine
    finished requests, only on which families never moved."""
    names = sorted({n for a, b in pair_list for n in (*reports[a]["families"], *reports[b]["families"])})
    change = family_change(reports, pair_list, names)
    stable = {n for n, c in change.items() if c["pairs_present"] and c["pairs_unchanged"] == c["pairs_present"]}
    always_stable = bool(pair_list) and all(
        reports[a]["always_kept"] == reports[b]["always_kept"] for a, b in pair_list)
    kept = read = 0
    for _, b in pair_list:
        cur = reports[b]
        kept += sum(fl["bytes"] for n, fl in cur["families"].items() if n in stable)
        if always_stable:
            kept += cur["always_kept"]["bytes"]
        read += cur["kept_bytes"]
    return {"share": share(kept, read) if read else None, "families": sorted(stable),
            "always_kept": always_stable}


def nearest_rank(values: list[float], q: float) -> float:
    """The value at rank ceil(q * n) of the sorted values (rank 1 at least)."""
    s = sorted(values)
    return s[max(1, math.ceil(q * len(s))) - 1]


def summary(values: list) -> dict:
    """n, median, mean, p10 and min. statistics.median and statistics.mean
    keep exact Fractions exact (a median of an even count is the mean of the
    two middle values, still a Fraction)."""
    if not values:
        return {"n": 0, "median": None, "mean": None, "p10": None, "min": None}
    return {"n": len(values), "median": statistics.median(values), "mean": statistics.mean(values),
            "p10": nearest_rank(values, 0.10), "min": min(values)}


def ratio_of_sums(rows: list[dict]) -> Fraction | None:
    """Unchanged bytes over read bytes, summed over all pairs: byte-weighted,
    as an exact Fraction of the integer byte counts."""
    read = sum(r["read_bytes"] for r in rows)
    return share(sum(r["unchanged_bytes"] for r in rows), read) if read else None


def response_summary(ms: list[float]) -> dict:
    """The scrapes' response times in ms: n, the median (the mean of the two
    middle values when n is even), p90 and p99 (nearest-rank) and max.
    Context only; no verdict depends on them."""
    if not ms:
        return {"n": 0, "median": None, "p90": None, "p99": None, "max": None}
    return {"n": len(ms), "median": statistics.median(ms), "p90": nearest_rank(ms, 0.90),
            "p99": nearest_rank(ms, 0.99), "max": max(ms)}


def phase_context(records: list[dict], reports: dict[int, dict]) -> dict:
    """What the table reports beside the shares for one phase."""
    cap = captured(records)
    slots = sorted(cap)
    pair_list = pairs(slots)
    finished = [finished_requests(cap[s]["body"]) for s in slots]
    if not slots or finished[0] is None or finished[-1] is None:
        raise SystemExit(f"{FINISHED} is missing from the first or the last scrape")
    window = cap[slots[-1]]["start_s"] - cap[slots[0]]["start_s"]
    scheduled = scheduled_pairs(records)
    dropped = scheduled - len(pair_list)
    dropped_share = share(dropped, scheduled)
    return {
        "scrapes": len(slots),
        "missed": sum(1 for r in records if r.get("missed")),
        "pairs": len(pair_list),
        "scheduled_pairs": scheduled,
        "dropped_pairs": dropped,
        "dropped_share": dropped_share,
        # E2, 3(c): more than DROPPED_LIMIT % dropped, judged on the printed
        # figure, or no pair at all, and the phase gives no estimate.
        "usable": bool(pair_list) and not exceeds(dropped_share, DROPPED_LIMIT),
        "response_ms": response_summary([cap[s]["response_ms"] for s in slots]),
        "encodings": Counter(header(cap[s], "content-encoding") or "none" for s in slots),
        "types": Counter(header(cap[s], "content-type") or "none" for s in slots),
        "wire_median": statistics.median(cap[s]["wire_bytes"] for s in slots),
        "body_median": statistics.median(len(cap[s]["body"].encode("utf-8")) for s in slots),
        "read_median": statistics.median(reports[s]["kept_bytes"] for s in slots),
        "always_mean": statistics.fmean(reports[s]["always_kept"]["bytes"] for s in slots),
        "finished_first": finished[0],
        "finished_last": finished[-1],
        "window_s": window,
        "finished_per_s": (finished[-1] - finished[0]) / window if window > 0 else None,
    }


# --- M1's parse share on the captured payload -----------------------------------------

def m1_shares(m1_dir: Path, payload_sha: str, commit: str = MAIN) -> dict:
    """What M4 needs from M1's run on the captured payload, as integer counts
    from its shares.json, for each measure ("cpu": the worker's CPU samples;
    "bytes": its allocated bytes):

    - focus_total: everything under the worker's focus;
    - parse: the part under parseFamilies (the parsing group);
    - together: the union of the items 1, 2 and 4 that this run lists;
    - parsing_and_listed: the part under both parseFamilies and a listed item;
    - cut: c of amendment E3, the value of the possibly cut samples outside the
      focus; every share above may be off by up to cut / focus_total.

    and "listed", the items that run lists. Refuses unless the run is at
    `commit`, its payload has the sha256 of payload-load.txt, and it is a
    valid run (meta has done:, and shares.json exists, which M1 writes only
    when the floor and the cross-check passed)."""
    meta_path, shares_path = m1_dir / "meta.txt", m1_dir / "shares.json"
    if not meta_path.is_file():
        raise SystemExit(f"{meta_path} is missing")
    meta = meta_path.read_text()
    aibrix = _meta(meta, "aibrix")
    if aibrix is None or aibrix.split(",")[0].strip() != commit:
        raise SystemExit(f"{m1_dir}: M1 ran at {aibrix!r}, not at {commit}")
    payload = _meta(meta, "payload") or ""
    m = re.search(r"sha256 ([0-9a-f]{64})", payload)
    if not m or m.group(1) != payload_sha:
        raise SystemExit(f"{m1_dir}: M1's payload is not payload-load.txt (sha256 {payload_sha})")
    if _meta(meta, "done") is None or not shares_path.is_file():
        raise SystemExit(f"{m1_dir}: not a valid M1 run (no done: line or no shares.json)")
    s = json.loads(shares_path.read_text())
    out = {"listed": list(s["listed"])}
    for measure, key in (("cpu", "cpu"), ("bytes", "alloc_space")):
        out[measure] = {"focus_total": s[key]["focus_total"],
                        "parse": s[key]["groups"]["parsing"]["value"],
                        "together": s["together"][key]["value"],
                        "parsing_and_listed": s["parsing_and_listed"][key],
                        # Amendment E3: c, the value of the samples that may
                        # have lost the worker's frame, over the focus.
                        "cut": s["cut_stacks"][key]["value"]}
    return out


# --- The table ---------------------------------------------------------------------------

def _pct(x: Fraction | None) -> str:
    """An exact share (a fraction of 1) as the tables print it, by M1's rule;
    reaches() and exceeds() judge this printed figure."""
    return "–" if x is None else f"{pct_text(x)} %"


def _bytes(n: float | None) -> str:
    return "–" if n is None else f"{n:,.0f}"


def _counts(c: Counter) -> str:
    return ", ".join(f"`{k}` {v}" for k, v in sorted(c.items()))


def _ms(x: float | None) -> str:
    return "–" if x is None else f"{x:.1f}"


def _usable(c: dict) -> str:
    """The phase's verdict on its dropped pairs (E2, 3(c))."""
    figure = f"{c['dropped_pairs']:,} of {c['scheduled_pairs']:,} dropped, {_pct(c['dropped_share'])}"
    if c["usable"]:
        return f"yes ({figure})"
    if not c["pairs"]:
        return f"**not usable for the estimate** (no pair formed; {figure})"
    return f"**not usable for the estimate** ({figure}, more than {DROPPED_LIMIT} %)"


# The host's state, as bench/capture_metrics.py records it from the second
# capture on: a settle wait before the idle phase ("settle" in capture.json)
# and the host at the start and end of each phase ("host" in each phase). It
# is shown, not used: no share, pair or estimate depends on it.
NOT_RECORDED = "not recorded by the capture"
HOST_MOMENTS = [(phase, moment) for phase in PHASES for moment in ("start", "end")]


def _num(x, fmt: str = "{:.2f}") -> str:
    return "–" if x is None else fmt.format(x)


def settle_text(cmeta: dict) -> str:
    """The settle wait's result and bounds, one paragraph."""
    settle = cmeta.get("settle")
    if settle is None:
        return f"Settle wait before the idle phase: {NOT_RECORDED}."
    b = settle["bounds"]
    return (f"Settle wait before the idle phase: settled {'yes' if settle['settled'] else '**no**'}, "
            f"waited {settle['waited_s']:.0f} s, {len(settle['samples'])} samples. Bounds: every engine pod "
            f"Ready and the laptop's 1-minute load at most {b['load1']} at the last sample, and the kind node's "
            f"(`{b.get('node')}`) CPU at most {b['node_cpu_pct']:g} % in each of the last {b['samples']} "
            f"samples, {b['interval_s']:g} s apart; at most {b['max_s']:g} s, then the capture goes on either way."
            + _outside_bound_text(b))


def _outside_bound_text(b: dict) -> str:
    """The optional bound on the CPU outside the Docker VM (--settle-outside-cpu)."""
    if b.get("outside_cpu_pct") is None:
        return " No bound on the CPU of the processes outside the Docker VM."
    return (f" Also the summed CPU of the processes outside the Docker VM (`ps`) at most "
            f"{b['outside_cpu_pct']:g} % in each of the last {b['samples']} samples, and on macOS at most "
            f"one VM process in each of them (with two, the other VM's CPU counts as Docker's).")


def _docker_cell(r: dict) -> str:
    """The CPU of Docker's processes, how many they are and, when recorded
    (macOS), how many of them are VM processes. More than one VM process
    means another VM matched Docker's names: its CPU is in this cell, not in
    the "all other processes" row (bench/capture_metrics.py, "The
    processes"). A record without vm_processes (Linux, or an older capture)
    shows the first two only."""
    if r.get("docker_cpu_pct") is None:
        return "–"
    text = f"{r['docker_cpu_pct']:.1f} % ({r['docker_processes']} processes"
    vms = r.get("vm_processes")
    if vms is None:
        return text + ")"
    text += f", {vms} VM{'s' if vms != 1 else ''})"
    if vms > 1:
        text += " **more than one VM: includes other VMs' CPU**"
    elif vms == 0:
        text += " **no VM matched: the VM's CPU is in the next row**"
    return text


def _cell(text: str) -> str:
    """A table cell: a | in its text would end the cell."""
    return text.replace("|", "\\|")


def host_lines(cmeta: dict) -> list[str]:
    """The settle wait, then the host at the start and end of each phase."""
    lines = ["", settle_text(cmeta), ""]
    phases = cmeta.get("phases", {})
    records = {(ph, m): phases.get(ph, {}).get("host", {}).get(m) for ph, m in HOST_MOMENTS}
    if all(r is None for r in records.values()):
        return lines + [f"Host at the start and end of each phase: {NOT_RECORDED}."]

    def row(label, fn):
        cells = [NOT_RECORDED if records[k] is None else _cell(fn(records[k])) for k in HOST_MOMENTS]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")

    lines += ["| host | " + " | ".join(f"{ph}: {m}" for ph, m in HOST_MOMENTS) + " |",
              "|---|" + "---|" * len(HOST_MOMENTS)]
    row("time (UTC)", lambda r: r["utc"])
    row("laptop load average, 1 / 5 / 15 min",
        lambda r: " / ".join(_num(r[k]) for k in ("load1", "load5", "load15")))
    row("kind node CPU (% of one core), `docker stats`", lambda r: _num(r["node_cpu_pct"], "{:.1f} %"))
    row("kind node memory, `docker stats`", lambda r: r["node_mem"] or "–")
    # The process figures name no program (bench/capture_metrics.py, "The
    # processes"); .get: a record without them shows "–".
    row("Docker VM's processes: CPU (% of one core), `ps`", _docker_cell)
    row("all other processes: CPU summed (% of one core), `ps`",
        lambda r: _num(r.get("outside_cpu_pct"), "{:.1f} %"))
    row("other processes above 10 % CPU", lambda r: _num(r.get("outside_over_10"), "{:d}"))
    if any(r and r.get("errors") for r in records.values()):
        row("errors", lambda r: "; ".join(r.get("errors", {}).values()) or "–")
    how = cmeta.get("host_processes", {}).get("how")
    if how:
        lines += ["", f"Process figures: {how}. `ps` CPU shares are averages, not instant readings "
                      "(macOS: decaying, over up to a minute; Linux: over the process's life); no process name "
                      "is recorded."]
    return lines


def cut_stacks_line(m1: dict) -> str:
    """M1's bound for stacks cut by the profiler (amendment E3), printed next
    to the parse share M4 takes from M1. M4's verdicts are not judged again
    with it: the estimate moves with the engine's load by far more than the
    bound, which is at most a tenth of a point in a run that passed M1."""
    parts = [f"{label} c = {m1[key]['cut']:,} of {m1[key]['focus_total']:,}, at most "
             f"{bound_text(m1[key]['cut'], m1[key]['focus_total'])} points"
             for key, label in (("cpu", "CPU samples:"), ("bytes", "allocated bytes:"))]
    return ("M1's bound for stacks cut by the profiler (amendment E3), on the parse share above: "
            + "; ".join(parts) + ". M4's verdicts are not judged again for cut stacks: the estimate "
            "moves with the load by far more than a tenth of a point.")


def estimate_lines(m1: dict | None, ctx: dict, shares: dict, commit: str) -> list[str]:
    """The item 3 estimate and "together" (amendment E2, 3(a), 3(d) and 4).

    m1 is m1_shares()'s result, or None before M1 has run on the payload.
    ctx is phase_context() per phase. shares[phase] holds that phase's exact
    unchanged shares: "ratio" (ratio of sums), "median" (per scrape) and
    "floor" (families unchanged in every pair), each a Fraction or None.

    The estimate on a measure is M1's parse share on it times the load
    phase's ratio. Item 3 is listed if either estimate reaches ITEM_THRESHOLD.
    Then it is added, on each measure, to the union of the items M1 lists,
    but only if M1 found no sample under both parseFamilies and a listed item
    (SystemExit otherwise); "together" passes if either measure reaches
    TOGETHER_THRESHOLD. If the load phase is not usable, no estimate is made
    and "together" is M1's union alone."""
    lines = ["## Item 3: the estimate", "",
             "An estimate, not a bound (section 5.17): M1's share of the worker's work in `parseFamilies`, "
             "taken again on `payload-load.txt`, times the unchanged share of the bytes the gateway reads. "
             "It overstates what skipping unchanged families could save: parsing does not cost the same for "
             "every byte; in M1's profile `parseFamilies` also holds reading the body from the connection "
             "(Go's HTTP client reads in the caller's goroutine) and the line filter's pass over every byte, "
             "which skipping a family's parse would not remove; and a byte comparison would be added.",
             ""]
    if m1 is None:
        lines += [f"Waits for M1 at {commit} on `payload-load.txt` (`--m1-run`).", ""]
        return lines
    load = ctx["load"]
    rate = row_rate(load)
    estimate = None  # measure -> Fraction, when the load phase is usable
    if not load["usable"]:
        lines += [f"The load phase is not usable for the estimate: {_usable(load)}. No estimate is made, "
                  "and item 3 is not listed.", "", cut_stacks_line(m1), ""]
    else:
        lines += [f"Load phase: the unchanged share of the read bytes is {_pct(shares['load']['ratio'])} "
                  f"(ratio of sums, which enters the estimate) at {rate} finished requests a second; "
                  f"the families unchanged in every pair hold {_pct(shares['load']['floor'])} of the read "
                  "bytes, a floor that does not depend on how busy the engine was.", "",
                  "| M1 parse share | value | × load, ratio of sums | × idle, ratio of sums | × load, median "
                  f"| × load, every-pair floor | load: finished requests a second "
                  f"| estimate reaches {ITEM_THRESHOLD} % |",
                  "|---|---:|---:|---:|---:|---:|---:|---|"]
        estimate = {}
        for key, label in (("cpu", "of the worker's CPU samples"), ("bytes", "of its allocated bytes")):
            # M1's parse share on this measure, exact, times the load ratio.
            parse = share(m1[key]["parse"], m1[key]["focus_total"])
            estimate[key] = parse * shares["load"]["ratio"]
            # The columns beside it: the same parse share times the other
            # unchanged shares (the idle ratio only if idle is usable).
            idle = _pct(parse * shares["idle"]["ratio"]) if ctx["idle"]["usable"] else "not usable"
            median = _pct(parse * shares["load"]["median"])
            floor = _pct(parse * shares["load"]["floor"])
            ok = reaches(estimate[key], ITEM_THRESHOLD)
            lines.append(f"| {label} | {_pct(parse)} | {_pct(estimate[key])} | {idle} | {median} | {floor} | "
                         f"{rate} | {'yes' if ok else 'no'} |")
        lines += ["", cut_stacks_line(m1)]
        listed3 = any(reaches(x, ITEM_THRESHOLD) for x in estimate.values())
        lines += ["", f"Item 3 is listed by its estimate (S-F (b), {ITEM_THRESHOLD} % on either measure, "
                  f"judged on the load column as printed): {'yes' if listed3 else 'no'}.", ""]
        if not listed3:
            estimate = None

    # Together: M1's union of its listed items, plus item 3's estimate if listed.
    if estimate is not None:
        both = {k: m1[k]["parsing_and_listed"] for k in ("cpu", "bytes")}
        if any(both.values()):
            raise SystemExit("M1's run has samples under both parseFamilies and a listed item "
                             f"(CPU {both['cpu']}, bytes {both['bytes']}): item 3's estimate cannot be "
                             "added to the listed items' union; nothing written")
    names = [ITEM_NAMES[k] for k in m1["listed"]] + (["item 3"] if estimate is not None else [])
    lines += ["## The listed items together", "",
              f"Items 1, 2 and 4 as M1's run on `payload-load.txt` lists them, their samples counted once "
              "(the union), plus item 3's estimate if item 3 is listed. The estimate is added only if M1 found "
              "no sample under both `parseFamilies` and a listed item; otherwise this table is not written. "
              "S-F (b): "
              f"{TOGETHER_THRESHOLD} % on either measure.", "",
              "| measure | items 1, 2, 4 listed by M1 (union) | item 3 estimate | together "
              f"| reaches {TOGETHER_THRESHOLD} % |",
              "|---|---:|---:|---:|---|"]
    passed = []
    for key, label in (("cpu", "the worker's CPU samples"), ("bytes", "its allocated bytes")):
        union = share(m1[key]["together"], m1[key]["focus_total"])
        add = estimate[key] if estimate is not None else Fraction(0)
        ok = reaches(union + add, TOGETHER_THRESHOLD)
        if ok:
            passed.append("CPU" if key == "cpu" else "bytes")
        lines.append(f"| {label} | {_pct(union)} | {_pct(add) if estimate is not None else 'not added'} | "
                     f"{_pct(union + add)} | {'yes' if ok else 'no'} |")
    lines += ["", f"Listed: {', '.join(names) or 'none'}. Together: "
              + (f"yes ({', '.join(passed)})." if passed else "no."), ""]
    return lines


def table(capture: Path, out: Path, m1_dir: Path | None = None) -> str:
    """Write out/table.md from the capture and the stored family lines; return the text."""
    _relative(capture, "the capture directory")
    _relative(out, "the output directory")
    if m1_dir is not None:
        _relative(m1_dir, "the M1 run")
    cmeta = json.loads((capture / "capture.json").read_text())
    fam_meta = json.loads((out / "families.json").read_text())
    families = fam_meta["families"]
    commit = fam_meta["aibrix"]
    ctx, change, rows, floor = {}, {}, {}, {}
    for phase in PHASES:
        records = read_phase(capture / f"{phase}.jsonl.xz")
        fams, reports = read_lines(out / f"family-lines-{phase}.jsonl.xz")
        if fams != families:
            raise SystemExit(f"{phase}: the stored family set differs from families.json")
        by_slot = {r["slot"]: r for r in reports}
        if set(by_slot) != set(captured(records)):
            raise SystemExit(f"{phase}: the stored reports do not cover the captured slots")
        pair_list = pairs(by_slot)
        ctx[phase] = phase_context(records, by_slot)
        change[phase] = family_change(by_slot, pair_list, families)
        rows[phase] = scrape_unchanged(by_slot, pair_list)
        floor[phase] = every_pair_floor(by_slot, pair_list)
    m1 = None
    if m1_dir is not None:
        m1 = m1_shares(m1_dir, sha256_file(capture / "payload-load.txt"), commit)
    # The exact unchanged shares of each phase (None for a phase with no pair).
    shares = {phase: {"ratio": ratio_of_sums(rows[phase]),
                      "median": summary([r["share"] for r in rows[phase]])["median"],
                      "floor": floor[phase]["share"]}
              for phase in PHASES}

    cmd = f"uv run python -m harness.scrapechange table {capture} {out}" + (f" --m1-run {m1_dir}" if m1_dir else "")
    replay = cmeta.get("replay", {})
    lines = [
        "# M4: how much of a scrape changes between scrapes", "",
        f"Generated by `{cmd}` from committed files (docs/design.md, section 5.17, M4).", "",
        f"- AIBrix: {commit}. The family set is `rawFamiliesToParse` (engine vLLM, preferOmni true) over "
        f"the cache's `getAllAvailableMetrics`: {len(families)} families from {len(fam_meta['metric_names'])} "
        "names. Lines are assigned to families by the gateway's own filter (`familyLineFilter`), run in "
        f"Go: {fam_meta['go']}.",
        f"- Capture: `{capture}`, engine pod `{cmeta.get('pod')}`, image `{cmeta.get('image')}` "
        f"(`{cmeta.get('image_id')}`), a scrape every {cmeta.get('interval_ms')} ms for "
        f"{cmeta.get('duration_s')} s per phase, with the gateway's request headers, on one keep-alive "
        "connection through `kubectl port-forward` on the laptop's kind cluster.",
        f"- Load: the harness's replay, one request in flight, straight to the engine "
        f"({', '.join(f'{k} {v}' for k, v in replay.items() if k != 'salt')}); the window starts after "
        "the first finished replay request.",
        "- Bytes the gateway reads: the lines its family filter passes to the parser (the read families "
        "and the lines kept whatever the set); the whole body, which the fetch reads and the filter scans, "
        "is shown beside it.",
        "- A consecutive pair is two captured scrapes in adjacent slots, 50 ms apart by schedule; pairs "
        "across a missed slot are dropped and counted. A phase that drops more than "
        f"{DROPPED_LIMIT} % of its scheduled pairs is not usable for the estimate.",
        "- The CPU engine finishes few requests a second, so its families change less often than a busy "
        "GPU engine's: the unchanged shares here are too high for such an engine (S-C (b)). The rate of "
        "finished requests is given beside the shares.",
        "- A median is the middle value, or the mean of the two middle values when their number is even; "
        "p10, p90 and p99 are nearest-rank. Shares are exact fractions of integer counts, printed to one "
        "decimal rounded half up as M1's tables print them, and judged on the figure as printed.", "",
        "## The phases", "",
        "| | idle | load |", "|---|---:|---:|",
    ]

    def row(label, fn):
        lines.append(f"| {label} | {fn(ctx['idle'])} | {fn(ctx['load'])} |")

    row("scrapes captured", lambda c: f"{c['scrapes']:,}")
    row("slots missed", lambda c: f"{c['missed']:,}")
    row("pairs scheduled (adjacent slots)", lambda c: f"{c['scheduled_pairs']:,}")
    row("consecutive pairs", lambda c: f"{c['pairs']:,}")
    row(f"usable for the estimate (at most {DROPPED_LIMIT} % of the scheduled pairs dropped)", _usable)
    row("response time, ms: median / p90 / p99 / max (n) (through kubectl port-forward; context only)",
        lambda c: " / ".join(_ms(c["response_ms"][k]) for k in ("median", "p90", "p99", "max"))
        + f" ({c['response_ms']['n']:,})")
    row("Content-Encoding", lambda c: _counts(c["encodings"]))
    row("Content-Type", lambda c: _counts(c["types"]))
    row("bytes on the wire, median", lambda c: _bytes(c["wire_median"]))
    row("body bytes, median (the fetch reads them all)", lambda c: _bytes(c["body_median"]))
    row("bytes the gateway reads, median", lambda c: _bytes(c["read_median"]))
    row("finished requests, first → last scrape",
        lambda c: f"{c['finished_first']:,.0f} → {c['finished_last']:,.0f} in {c['window_s']:.1f} s")
    row("finished requests a second",
        lambda c: "–" if c["finished_per_s"] is None else f"{c['finished_per_s']:.2f}")
    # The host's state during the capture, shown only (see host_lines).
    lines += host_lines(cmeta)

    lines += ["", "## Families: unchanged share of the consecutive pairs", "",
              f"Finished requests a second: idle {row_rate(ctx['idle'])}, load {row_rate(ctx['load'])}. "
              "A cell is the share of pairs in which the family is unchanged, with the counts; the mean "
              "bytes are over the scrapes that hold the family.", "",
              "| family | idle: mean bytes | idle: unchanged | load: mean bytes | load: unchanged |",
              "|---|---:|---:|---:|---:|"]
    absent = []

    def cell(c):
        if c["share"] is None:
            return "no pair"
        return f"{_pct(c['share'])} ({c['pairs_unchanged']:,}/{c['pairs_present']:,})"

    order = sorted(families, key=lambda n: (-(change["load"][n]["mean_bytes"] or 0), n))
    for name in order:
        i, l = change["idle"][name], change["load"][name]
        if i["scrapes"] == 0 and l["scrapes"] == 0:
            absent.append(name)
            continue
        lines.append(f"| `{name}` | {_bytes(i['mean_bytes'])} | {cell(i)} | {_bytes(l['mean_bytes'])} | {cell(l)} |")
    lines += ["", f"Absent from both phases ({len(absent)}): " + (", ".join(f"`{n}`" for n in absent) or "none") + ".",
              "", "Lines kept whatever the family set (always kept), mean bytes a scrape: "
              f"idle {_bytes(ctx['idle']['always_mean'])}, load {_bytes(ctx['load']['always_mean'])}.", ""]

    lines += ["## Scrapes: unchanged share of the bytes the gateway reads", "",
              "Per scrape that has a previous scrape in the adjacent slot.", "",
              "\"Every-pair floor\": the share of the read bytes in families unchanged in every pair of "
              "the phase (and the always-kept lines if they never changed), over the same pairs as the ratio "
              "of sums.", "",
              "| phase | n | median | mean | p10 | min | ratio of sums | every-pair floor "
              "| finished requests a second |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for phase in PHASES:
        s = summary([r["share"] for r in rows[phase]])
        lines.append(f"| {phase} | {s['n']:,} | {_pct(s['median'])} | {_pct(s['mean'])} | {_pct(s['p10'])} | "
                     f"{_pct(s['min'])} | {_pct(shares[phase]['ratio'])} | {_pct(shares[phase]['floor'])} | "
                     f"{row_rate(ctx[phase])} |")
    lines.append("")

    lines += estimate_lines(m1, ctx, shares, commit)
    text = "\n".join(lines).rstrip() + "\n"
    _refuse_paths(text, "table.md")
    (out / "table.md").write_text(text)
    return text


def row_rate(c: dict) -> str:
    return "–" if c["finished_per_s"] is None else f"{c['finished_per_s']:.2f}"


# --- Commands ------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="harness.scrapechange", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bodies")
    b.add_argument("--raw", action="store_true", help="the input is one body, not a phase file")
    b.add_argument("src", type=Path)
    b.add_argument("dst", type=Path)
    s = sub.add_parser("sample")
    s.add_argument("lines", type=Path)
    s.add_argument("--expect", type=int, nargs=2, metavar=("PRESENT", "KEPT"))
    c = sub.add_parser("check-capture")
    c.add_argument("capture", type=Path)
    st = sub.add_parser("store")
    st.add_argument("tmp", type=Path)
    st.add_argument("out", type=Path)
    st.add_argument("--capture", type=Path, required=True)
    st.add_argument("--commit", required=True)
    st.add_argument("--go", required=True, help="the toolchain and flags, as text")
    st.add_argument("--harness", required=True, help="this repository's commit, as text")
    t = sub.add_parser("table")
    t.add_argument("capture", type=Path)
    t.add_argument("out", type=Path)
    t.add_argument("--m1-run", type=Path)
    args = ap.parse_args(argv)

    if args.cmd == "bodies":
        if args.raw:
            write_raw_body(args.src, args.dst)
            print(f"wrote 1 body to {args.dst}")
        else:
            print(f"wrote {write_bodies(read_phase(args.src), args.dst)} bodies to {args.dst}")
    elif args.cmd == "sample":
        print(json.dumps(sample_check(args.lines, tuple(args.expect) if args.expect else None)))
    elif args.cmd == "check-capture":
        check_capture(args.capture)
        print(f"{args.capture}: files match capture.json")
    elif args.cmd == "store":
        _relative(args.out, "the output directory")
        _relative(args.capture, "the capture directory")
        store(args.tmp, args.out, args.capture, args.commit, args.go, args.harness)
    else:
        table(args.capture, args.out, args.m1_run)
        print(f"wrote {args.out / 'table.md'}")


if __name__ == "__main__":
    main(sys.argv[1:])
