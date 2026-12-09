"""The table of M2, the gateway's metric refresh loop against the number of pods
(docs/design.md, section 5.17), from what bench/scrape/run-scrape-loop.sh
writes on the rented machine.

Inputs, in one run directory (for example results/scrape/m2-20865462):
- raw.jsonl: one JSON object per case and round, the fields of rfResult in
  bench/scrape/loop_test.go (FIELDS below);
- meta.txt: `key: value` lines; the header of the table copies some of them.

Per case (GOMAXPROCS, pods), over its rounds, each measure is shown as the
median with the lowest and the highest value. The median of an even number of
rounds is the mean of the two middle values. Within a round, the record ages
are nearest-rank percentiles of every read in the window (the test computes
them); the number of reads behind them (amendment E2 of 5.17) is shown next to
them for each case, and for each round in a second table. No pass or fail
verdicts: 5.17 defines none for M2.

Every record must name the same engine encoding (gzip or plain, the fake
engine's switch), and the same as meta.txt's `engine encoding:` line if it has
one; the table's header states it.

Usage: uv run python -m harness.scrapeloop table results/scrape/m2-20865462
Writes table.md into that directory.
"""

from __future__ import annotations

import json
import re
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path

# The fields of rfResult (bench/scrape/loop_test.go), in its order.
FIELDS = (
    "round", "pods", "gomaxprocs", "cpus_allowed", "interval_ms", "workers", "queue",
    "fetch_timeout_ms", "warmup_s", "window_s",
    "cpu_user_s", "cpu_sys_s", "cores",
    "engine_encoding", "engine_responses", "engine_gzip_responses", "fetch_failures",
    "scrapes_completed",
    "count_window_s", "scrapes_per_s", "target_per_s",
    "sample_jitter", "sample_seed", "sample_slots", "slots_late",
    "age_samples", "age_missing", "age_p50_ms", "age_p99_ms",
    "engine_cpu_s", "engine_cores",
    "test_cpus_busy_ticks", "test_cpus_steal_ticks",
    "payload_model", "payload_sha256",
)

# The meta lines copied into the table's header, in this order, when present.
HEADER_KEYS = (
    "measurement", "aibrix", "harness", "payload", "served", "engine encoding", "go", "machine", "os",
    "kernel", "gce", "pinning", "settings", "sampling", "cpu", "scrapes",
    "engine cpu", "other load", "idle", "unset variables", "smoke",
)

# The table's columns: (title, measure, format). A measure is a key of
# measures() below.
COLUMNS = (
    ("CPU (cores)", "cores", "{:.2f}"),
    ("scrapes/s", "scrapes_per_s", "{:.0f}"),
    ("of target", "of_target", "{:.1%}"),
    ("fetch failures", "fetch_failures", "{:.0f}"),
    ("record age p50 (ms)", "age_p50_ms", "{:.1f}"),
    ("record age p99 (ms)", "age_p99_ms", "{:.1f}"),
    # The N behind both percentiles of a round: they are taken over the same reads.
    ("reads behind p50 and p99, a round", "age_samples", "{:.0f}"),
    ("missing", "age_missing", "{:.0f}"),
    ("late slots", "slots_late", "{:.0f}"),
    ("engine CPU (cores)", "engine_cores", "{:.2f}"),
    ("test CPUs busy (cores)", "test_cpus_busy_cores", "{:.2f}"),
    ("test CPUs steal (cores)", "test_cpus_steal_cores", "{:.2f}"),
)


def load(path: Path) -> list[dict]:
    """The records of raw.jsonl. Every field of rfResult must be present, and a
    second record of the same (round, gomaxprocs, pods) is an error."""
    records: list[dict] = []
    seen: set[tuple[int, int, int]] = set()
    for number, line in enumerate(Path(path).read_text().splitlines(), 1):
        if not line.strip():
            continue
        record = json.loads(line)
        missing = [f for f in FIELDS if f not in record]
        if missing:
            raise ValueError(f"line {number}: missing {', '.join(missing)}")
        key = (record["round"], record["gomaxprocs"], record["pods"])
        if key in seen:
            raise ValueError(f"line {number}: round {key[0]}, GOMAXPROCS {key[1]}, "
                             f"{key[2]} pods appears twice")
        seen.add(key)
        records.append(record)
    if not records:
        raise ValueError(f"{Path(path).name} holds no records")
    return records


def encoding(records: list[dict], meta: dict[str, str]) -> str:
    """The one engine encoding of the run. Records that disagree with each
    other, or with meta.txt's `engine encoding:` line, are an error."""
    found = sorted({r["engine_encoding"] for r in records})
    if len(found) != 1 or found[0] not in ("gzip", "plain"):
        raise ValueError(f"the records name the engine encodings {found}, expected one of gzip, plain")
    in_meta = meta.get("engine encoding", "").split(" ", 1)[0]
    if in_meta and in_meta != found[0]:
        raise ValueError(f"meta.txt says engine encoding {in_meta}, the records {found[0]}")
    return found[0]


def read_meta(path: Path) -> dict[str, str]:
    """key -> value of meta.txt's `key: value` lines. The first value of a key
    is kept; indented lines are skipped."""
    meta: dict[str, str] = {}
    for line in Path(path).read_text().splitlines():
        if not line or line[0].isspace() or ": " not in line:
            continue
        key, value = line.split(": ", 1)
        meta.setdefault(key, value)
    return meta


def expected_rounds(meta: dict[str, str]) -> int:
    """The number of rounds, from the `settings:` line the runner writes."""
    match = re.search(r"\brounds (\d+)\b", meta.get("settings", ""))
    if not match:
        raise ValueError("meta.txt has no 'rounds N' in its settings line")
    return int(match.group(1))


def clock_ticks(meta: dict[str, str]) -> int:
    """Clock ticks a second (/proc/stat counts in these), from meta.txt."""
    match = re.match(r"(\d+)\b", meta.get("clock ticks", ""))
    if not match:
        raise ValueError("meta.txt has no 'clock ticks' line")
    return int(match.group(1))


def measures(record: dict, ticks: int) -> dict[str, float | None]:
    """The measures of one record that the table shows. The CPU-tick measures
    are None where /proc/stat was not read (-1: not Linux, or no pinning)."""
    out: dict[str, float | None] = {name: record[name] for _, name, _ in COLUMNS
                                    if name in record}
    out["of_target"] = record["scrapes_per_s"] / record["target_per_s"]
    for field, name in (("test_cpus_busy_ticks", "test_cpus_busy_cores"),
                        ("test_cpus_steal_ticks", "test_cpus_steal_cores")):
        value = record[field]
        out[name] = None if value < 0 else value / ticks / record["window_s"]
    return out


def median_range(values: list[float]) -> tuple[float, float, float]:
    """(median, lowest, highest)."""
    return statistics.median(values), min(values), max(values)


@dataclass
class Row:
    gomaxprocs: int
    pods: int
    rounds: int
    complete: bool  # rounds equals the run's number of rounds
    cells: dict[str, tuple[float, float, float] | None]  # measure -> median_range


def summarize(records: list[dict], rounds: int, ticks: int) -> list[Row]:
    """One row per (GOMAXPROCS, pods), sorted by both."""
    groups: dict[tuple[int, int], list[dict]] = {}
    for record in records:
        groups.setdefault((record["gomaxprocs"], record["pods"]), []).append(record)
    rows = []
    for (procs, pods), group in sorted(groups.items()):
        per_round = [measures(r, ticks) for r in group]
        cells: dict[str, tuple[float, float, float] | None] = {}
        for _, name, _ in COLUMNS:
            values = [m[name] for m in per_round]
            cells[name] = None if any(v is None for v in values) else median_range(values)
        rows.append(Row(procs, pods, len(group), len(group) == rounds, cells))
    return rows


def _cell(value: tuple[float, float, float] | None, fmt: str) -> str:
    if value is None:
        return "n/a"
    med, lo, hi = value
    return f"{fmt.format(med)} ({fmt.format(lo)}-{fmt.format(hi)})"


def round_lines(records: list[dict]) -> list[str]:
    """The second table: each case and round's record ages with the number of
    reads behind them, sorted by GOMAXPROCS, pods and round."""
    lines = ["| GOMAXPROCS | pods | round | record age p50 (ms) | record age p99 (ms) "
             "| reads behind both | missing | late slots |",
             "|---|---|---|---|---|---|---|---|"]
    for r in sorted(records, key=lambda r: (r["gomaxprocs"], r["pods"], r["round"])):
        lines.append(f"| {r['gomaxprocs']} | {r['pods']} | {r['round']} | {r['age_p50_ms']:.1f} "
                     f"| {r['age_p99_ms']:.1f} | {r['age_samples']} | {r['age_missing']} "
                     f"| {r['slots_late']} of {r['sample_slots']} |")
    return lines


def render(rows: list[Row], meta: dict[str, str], run_name: str, rounds: int,
           records: list[dict] | None = None, engine_encoding: str | None = None) -> str:
    """The table as Markdown. run_name is the run directory's name only, so that
    no local path is written. With records, the per-round table of the ages
    follows the notes; engine_encoding, when given, is stated in the header."""
    lines = [
        f"# M2: the metric refresh loop against pods ({run_name})",
        "",
        f"Made by `uv run python -m harness.scrapeloop table results/scrape/{run_name}` "
        "from raw.jsonl and meta.txt. docs/design.md, section 5.17.",
        "",
    ]
    if "smoke" in meta:
        lines += ["**A smoke run: not a result.**", ""]
    lines += [f"- {key}: {meta[key]}" for key in HEADER_KEYS if key in meta and key != "smoke"]
    if engine_encoding is not None:
        lines.append(f"- engine encoding of every round (raw.jsonl): {engine_encoding}")
    head = ["GOMAXPROCS", "pods", "rounds"] + [title for title, _, _ in COLUMNS]
    lines += ["", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for row in rows:
        cells = [str(row.gomaxprocs), str(row.pods), f"{row.rounds}{'' if row.complete else ' *'}"]
        cells += [_cell(row.cells[name], fmt) for _, name, fmt in COLUMNS]
        lines.append("| " + " | ".join(cells) + " |")
    lines += [
        "",
        "Notes:",
        f"- Each cell is the median over the rounds ({rounds} per case), with the lowest and "
        "the highest in brackets. The median of an even number of rounds is the mean of the "
        "two middle values.",
        "- CPU: user plus system time of the test process (getrusage) over the window, divided "
        "by the window. It includes the workers, the scheduler, the HTTP client, GC and the "
        "sampler, and excludes the fake engine, which is another process.",
        "- scrapes/s: responses the fake engine finished writing, less the gateway's fetch "
        "failures, a second, over the time between the test's two reads of the engine's "
        "count, which encloses the CPU window. The target is 20 a pod (pods × 1000 / 50 ms).",
        "- Record age: the age of each pod's KV-cache usage record when it was read, once in "
        "each 100 ms slot of the window; p50 and p99 by the nearest-rank rule over every read "
        "of the round. A pod with no record counts as missing; a slot the sampler reached "
        "only after it ended counts as late.",
        "- reads behind p50 and p99, a round: the number of reads that found a record in one "
        "round, the N of both of that round's percentiles (the median over the rounds, with "
        "the lowest and the highest). Each round's own figures are in the second table.",
        "- engine CPU: the fake engine's user plus system time over the window.",
        "- test CPUs busy and steal: /proc/stat ticks of the CPUs the test ran on, by every "
        "process (the test included), over the window; n/a where they were not read.",
    ]
    incomplete = [r for r in rows if not r.complete]
    if incomplete:
        lines.append("- * Incomplete: " + "; ".join(
            f"GOMAXPROCS {r.gomaxprocs}, {r.pods} pods: {r.rounds} of {rounds} rounds"
            for r in incomplete) + ".")
    if records:
        lines += ["", "## Record ages per round, with the reads behind them", ""]
        lines += round_lines(records)
    return "\n".join(lines) + "\n"


def table(run_dir: Path) -> Path:
    """Writes table.md into run_dir and returns its path."""
    run_dir = Path(run_dir)
    meta = read_meta(run_dir / "meta.txt")
    rounds = expected_rounds(meta)
    records = load(run_dir / "raw.jsonl")
    engine_encoding = encoding(records, meta)
    rows = summarize(records, rounds, clock_ticks(meta))
    out = run_dir / "table.md"
    out.write_text(render(rows, meta, run_dir.resolve().name, rounds, records, engine_encoding))
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "table":
        print("usage: python -m harness.scrapeloop table <run directory>", file=sys.stderr)
        return 2
    print(table(Path(argv[1])).name)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
