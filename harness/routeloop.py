"""The table, the verdicts and the upstream drafts of M3, routing latency while
the metric loop runs (docs/design.md, section 5.18), from what
bench/scrape/run-route-loop.sh writes on the rented machine. It also writes
the session order, bench/scrape/route-order.txt.

Inputs, in one run directory (for example results/scrape/m3-20865462):
- raw-test.jsonl, raw-sender.jsonl, raw-runner.jsonl: one JSON object per
  window, the fields of rfRouteResult (bench/scrape/routeloop_test.go,
  TEST_FIELDS), of senderResult (bench/scrape/routesender/main.go,
  SENDER_FIELDS) and the runner's own (RUNNER_FIELDS);
- checks.txt: `window`, `cell` and `gate` lines (a stopped window's
  unevaluated checks are `-`);
- order.txt: the copy of bench/scrape/route-order.txt the session used;
- stamps/<window>.csv.gz: one row per counted message;
- meta.txt: `key: value` lines; the header of the table copies some of them.

`table(run)` writes table.md and upstream.md into the run directory.

Exact arithmetic. Every value a verdict, a band, a label or an outcome is
decided on is an integer (nanoseconds, counts) or a `fractions.Fraction`
made from integers or from the exact binary value of a JSON number; no
decision uses a float. Medians of five are the third value; the medians the
table shows over an even number of windows are the mean of the two middle
values. Percentiles are nearest rank: the k-th smallest of n with
k = ceil(p * n / 100) (p99.9: ceil(999 * n / 1000)), in integer arithmetic.

S3-N (b), per case (a main cell, or P1) and judged quantity, over its complete
rounds r; off1 and off2 are the round's two loop-off windows in time order,
on its loop-on window (P1's spinner window for P1):
    base_r = (off1_r + off2_r) / 2, d_r = on_r - base_r, q_r = on_r / base_r,
    aa_r = |off1_r - off2_r|.
- Not judged: fewer than 5 complete rounds; or any of the case's windows has
  n * (1 - q) < 20 for the percentile q (p99: n < 2,000; p50: n < 40; shares
  exempt); or max_r(aa_r / base_r) > 1/5 (p99) or > 1/10 (p50); or for a
  share max_r aa_r > 1/1000.
- Effect: on_r > off1_r and on_r > off2_r in all 5 rounds, median d_r >
  max_r aa_r, and median q_r >= 11/10 (latencies) or median d_r >= 1/1000
  (shares).
- Else no effect resolved, with the largest d_r and aa_r.
Primary family: decision p99 at the four main cells. Secondary: decision
p50 and the decision shares above 1 ms and 2 ms at the four cells. No-op
figures, p99.9, maxima and pooled figures are reported, not judged.

Complete rounds: a cell-round whose `cell` line says ok. A re-run replaces
the original only if the re-run is complete.

Usage: uv run python -m harness.routeloop table <run directory>
       uv run python -m harness.routeloop order --seed 20261209
"""

from __future__ import annotations

import csv
import gzip
import json
import math
import random
import re
import sys
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Callable

from harness.scrapeloop import read_meta

USAGE = "\n".join(line.strip() for line in __doc__.strip().splitlines()[-2:])

# --- Interfaces (code design I2, I8, I9, I10) --------------------------------

# rfRouteResult in bench/scrape/routeloop_test.go, in its order (I8).
TEST_FIELDS = (
    "window", "case", "round", "cpus", "pods", "arm", "position", "seed",
    "count_s", "gomaxprocs", "cpus_allowed", "klog", "clock_pair_gap_ns",
    "t0_mono_ns", "t0_real_ns",
    "n", "received", "finished", "unfinished", "status_errors", "id_errors",
    "end_received", "end_count", "writer_replies", "resolved_strategies",
    "guard_a_rel_ns", "guard_b_rel_ns",
    "cpu_user_s", "cpu_sys_s", "cores",
    "cg_usage_usec", "cg_user_usec", "cg_system_usec", "cg_nr_periods",
    "cg_nr_throttled", "cg_throttled_usec", "cpu_max",
    "gc_cycles", "gc_pauses", "gc_pause_upper_ns", "gc_pause_inf",
    "gc_cpu_s", "gc_assist_cpu_s", "cpu_classes_total_s",
    "alloc_bytes", "alloc_objects", "live_heap_bytes", "harness_heap_bytes",
    "sched_latency_p99_upper_ns",
    "engine_responses", "scrapes_per_s", "target_per_s", "of_target",
    "fetch_failures_k2_d",
    "k2_missing", "k2_age_ms_median", "k2_age_ms_max", "capacity_positive",
    "drain_age_ms_min", "drain_age_ms_median", "drain_age_ms_max",
    "rejections", "rejections_stale",
    "close_rel_ns", "window_port_responses_ad", "responses_after_close",
    "spin_bursts", "spin_ns", "spin_late_max_ns",
    "payload_model", "payload_sha256", "prompt_pool_sha256",
    "checks",
)

# senderResult in bench/scrape/routesender/main.go, in its order (I9).
SENDER_FIELDS = (
    "window", "seed", "rate", "count_s", "n", "n_decisions", "n_noops",
    "clock_pair_gap_ns", "sent", "acked", "lost", "bad_replies", "negative",
    "status_errors", "overload", "overload_reason", "max_outstanding",
    "max_unacked_age_ns", "counted_decisions", "counted_noops",
    "lag_p50_ns", "lag_p99_ns", "lag_p999_ns", "lag_max_ns",
    "dec_p50_ns", "dec_p99_ns", "dec_max_ns", "max_send_gap_ns", "k11", "k12",
)

# The runner's object per window in raw-runner.jsonl, in its order (I10).
RUNNER_FIELDS = (
    "window", "arm", "t0_real_ns", "k1_done_rel_ns",
    "a_start_rel_ns", "a_end_rel_ns", "b_start_rel_ns", "b_end_rel_ns",
    "band_a_ok", "band_b_ok",
    "mem_a_rel_ns", "dirty_kb_a", "writeback_kb_a",
    "mem_b_rel_ns", "dirty_kb_b", "writeback_kb_b",
    "scope_usage_usec", "scope_nr_periods", "scope_nr_throttled", "scope_throttled_usec",
    "test_run_delay_ns", "clk_tck",
    "cpu0_busy_ticks", "cpu0_total_ticks", "cpu123_busy_ticks", "cpu123_steal_ticks",
    "redis_cpu_user_s", "redis_cpu_sys_s", "redis_commands", "redis_run_delay_ns",
    "closed_at_rel_ns", "prefix_cache_route_lines", "other_stderr_lines", "sync_ns",
    "warmup_sync_ns",
)

# The checks of a `window` line in checks.txt, in order (I10). K8 is P1's gate.
WINDOW_CHECKS = ("K1", "K2", "K3", "K4", "K5", "K6", "K7", "K9", "K10", "K11", "K12")

STAMP_HEADER = ("id", "kind", "prompt", "status", "t_sched", "t_send", "t_recv",
                "t_start", "t_end", "t_ack", "delay")
KIND_DECISION, KIND_NOOP = 1, 2
UNACKED = 255  # the stamp file's status of a message without a reply

# --- The session (5.18, I2) ---------------------------------------------------

ORDER_SEED = 20261209
CASE_CODES = {"main": 0, "p1": 1, "selfcheck": 2}
CELLS = ((1, 16), (1, 32), (2, 32), (2, 64))  # (CPUs, pods), the primary family
P1_CELL = (1, 16)
SELFCHECK_CELL = (1, 4)
ROUNDS = 5
COUNT_S = 40
SELFCHECK_COUNT_S = 5
RATE_PER_POD = 16
COUNT_START_NS = 7_200_000_000  # counting starts at t0 + 7.2 s

WINDOW_ID = re.compile(r"^(main|p1|selfcheck)-r([1-9])-c([12])-p([0-9]+)-w([123])(-rerun)?$")
CELL_ID = re.compile(r"^(main|p1|selfcheck)-r([1-9])-c([12])-p([0-9]+)(-rerun)?$")

# --- Thresholds (5.18 (6), code design 6.3-6.5) ------------------------------

MS = 1_000_000  # ns
NEGLIGIBLE_NS = 100_000         # band: median p99 d_r under 0.1 ms
VISIBLE_NS = 1_000_000          # band: 1 ms or more
FLOOR_NS = 100_000              # harness floor: off no-op p50 under 0.1 ms
P1_MIN_D_NS = 2_000_000         # P1 passes with median d_r of at least 2 ms
GATE_MIN_2D_NS = 4_000_000      # gate: 2 p1 - off1 - off2 >= 4 ms (d_1 >= 2 ms)
K12X_NS = 20_000                # cross-window K12: on lag p99 over 20 us above both offs
EFFECT_Q = Fraction(11, 10)
EFFECT_SHARE_D = Fraction(1, 1000)
KEEPS_UP = Fraction(99, 100)
DOES_NOT_KEEP_UP = Fraction(9, 10)
SLOW_SERVICE_NS = 100 * MS
P999_MIN_N = 20_000
MIN_TAIL = 20                   # n * (1 - q) >= 20
SHARE_LIMITS = ((1, 1 * MS), (2, 2 * MS))  # share of decisions with L above 1 and 2 ms

LINE_3651 = "#3651: 25-30 µs per request, called invisible next to TTFT"

EFFECT = "effect"
NO_EFFECT = "no effect resolved"
NOT_JUDGED = "not judged"

KEEPS = "keeps up"
DOES_NOT = "does not keep up"
PARTLY = "partly"

# M2's labels (results/scrape/m2-20865462/table.md, median share of target:
# 100.2 %, 78.7 %, 100.2 %, 75.7 %) under the same rule.
M2_LABELS = {(1, 16): KEEPS, (1, 32): DOES_NOT, (2, 32): KEEPS, (2, 64): DOES_NOT}


@dataclass(frozen=True)
class Quantity:
    title: str
    kind: str                    # "latency" or "share"
    level: Fraction | None       # the percentile as a fraction of 1 (n rule); None: exempt
    noise: Fraction              # latency: max aa_r/base_r; share: max aa_r


QUANTITIES = {
    "p99": Quantity("decision p99", "latency", Fraction(99, 100), Fraction(1, 5)),
    "p50": Quantity("decision p50", "latency", Fraction(1, 2), Fraction(1, 10)),
    "share1": Quantity("decision share above 1 ms", "share", None, Fraction(1, 1000)),
    "share2": Quantity("decision share above 2 ms", "share", None, Fraction(1, 1000)),
}
PRIMARY = "p99"
SECONDARY = ("p50", "share1", "share2")

# meta.txt lines copied into the table's header, in this order, when present.
HEADER_KEYS = (
    "measurement", "aibrix", "harness", "verdict script", "payload", "served",
    "engine encoding", "go", "binary", "machine", "os", "kernel", "gce", "cpuidle",
    "clock source", "layout", "cfs bandwidth slice us", "redis", "settings", "rate",
    "timeline", "seeds", "order", "klog", "prompt pool", "journal", "kv critical free",
    "idle", "unset variables", "done",
)


# --- The order (I2) -----------------------------------------------------------

def seed_of(case: str, rnd: int, cpus: int, pods: int) -> int:
    """5.18's seed: 100000 x case code + round x 10000 + CPUs x 1000 + pods."""
    return 100000 * CASE_CODES[case] + rnd * 10000 + cpus * 1000 + pods


def order_lines(seed: int = ORDER_SEED) -> list[tuple[str, int, int, int, int]]:
    """(case, round, CPUs, pods, position) in session order. position is the
    on window's place (1-3) in time, drawn once per line in that order."""
    cells = [("selfcheck", 1) + SELFCHECK_CELL, ("p1", 1) + P1_CELL]
    for rnd in range(1, ROUNDS + 1):
        cells += [("main", rnd) + cell for cell in CELLS]
    cells += [("p1", rnd) + P1_CELL for rnd in range(2, ROUNDS + 1)]
    rng = random.Random(seed)
    return [cell + (rng.randrange(3) + 1,) for cell in cells]


def order_text(seed: int = ORDER_SEED) -> str:
    """The text of bench/scrape/route-order.txt."""
    lines = [f"# order seed {seed}"]
    lines += [" ".join(str(x) for x in line) for line in order_lines(seed)]
    return "\n".join(lines) + "\n"


def read_order(path: Path) -> list[tuple[str, int, int, int, int]]:
    """The lines of a run's order.txt. It must equal order_text(ORDER_SEED)."""
    text = Path(path).read_text()
    match = re.match(r"# order seed (\d+)\n", text)
    if not match:
        raise ValueError("order.txt: no '# order seed N' first line")
    if int(match.group(1)) != ORDER_SEED:
        raise ValueError(f"order.txt: seed {match.group(1)}, expected {ORDER_SEED}")
    if text != order_text(ORDER_SEED):
        raise ValueError("order.txt differs from the order its seed gives")
    return order_lines(ORDER_SEED)


def expected_positions(lines, windows: dict[str, "Window"], smoke: bool) -> dict:
    """(case, round, CPUs, pods) -> position. With SMOKE, the j-th smoke cell of
    round r (in the order the cells ran, by their windows' t0) takes the
    position of the j-th main line of round r (I2); P1 and the self-check as
    in the file."""
    positions = {line[:4]: line[4] for line in lines}
    if not smoke:
        return positions
    out = {k: v for k, v in positions.items() if k[0] != "main"}
    main_by_round: dict[int, list[int]] = {}
    for case, rnd, _, _, position in lines:
        if case == "main":
            main_by_round.setdefault(rnd, []).append(position)
    started: dict[tuple[int, int, int], tuple[int, int]] = {}
    for w in windows.values():
        if w.case == "main":
            key = (w.round, w.cpus, w.pods)
            when = (1 if w.rerun else 0, w.test["t0_real_ns"])
            started[key] = min(started.get(key, when), when)
    for rnd in sorted({k[0] for k in started}):
        cells = sorted((k for k in started if k[0] == rnd), key=lambda k: started[k])
        slots = main_by_round.get(rnd, [])
        if len(cells) > len(slots):
            raise ValueError(f"smoke round {rnd}: {len(cells)} cells, order.txt has "
                             f"{len(slots)} main lines")
        for j, (_, cpus, pods) in enumerate(cells):
            out[("main", rnd, cpus, pods)] = slots[j]
    return out


# --- Exact helpers --------------------------------------------------------------

def nearest_rank(sorted_values: list[int], num: int, den: int) -> int | None:
    """The k-th smallest value, k = ceil(num * n / den), of an ascending list;
    None for an empty list."""
    n = len(sorted_values)
    if n == 0:
        return None
    k = -(-num * n // den)
    return sorted_values[max(k, 1) - 1]


def median(values) -> Fraction | None:
    """The exact median: the middle value, or the mean of the two middle
    values for an even count. None for no values."""
    v = sorted(Fraction(x) for x in values)
    if not v:
        return None
    m = len(v) // 2
    return v[m] if len(v) % 2 else (v[m - 1] + v[m]) / 2


def sign_test(n_plus: int, n_minus: int) -> Fraction:
    """Two-sided sign test, ties already dropped:
    p = min(1, 2 * sum_{k <= min(n+, n-)} C(n, k) / 2^n)."""
    n = n_plus + n_minus
    tail = sum(math.comb(n, k) for k in range(min(n_plus, n_minus) + 1))
    return min(Fraction(1), Fraction(2 * tail, 2 ** n))


# --- Loading ---------------------------------------------------------------------

@dataclass
class KindStats:
    """One kind of message (decisions or no-ops) of one window, from its stamps.
    Latencies are L = t_ack - t_send in ns, over acknowledged rows."""
    n: int
    unacked: int
    p50: int | None
    p99: int | None
    p999: int | None            # only if n >= 20,000
    max: int | None
    share1: Fraction            # count(L > 1 ms) / n
    share2: Fraction            # count(L > 2 ms) / n
    parts: dict[str, tuple[int | None, int | None]]  # name -> (p50, p99)
    slow_service: int           # service t_end - t_start > 100 ms
    values: list[int] = field(repr=False, default_factory=list)  # sorted L


# Parts (6.1): name -> index pair (a, b) for row[b] - row[a], or the delay column.
PARTS = (
    ("lag", "t_sched", "t_send"),
    ("delivery", "t_send", "t_recv"),
    ("start", "t_recv", "t_start"),
    ("service", "t_start", "t_end"),
    ("return", "t_end", "t_ack"),
    ("delay", None, "delay"),
    ("end - send", "t_send", "t_end"),
    ("end - sched", "t_sched", "t_end"),
)
_COL = {name: i for i, name in enumerate(STAMP_HEADER)}
# The stamp differences that must not be negative (the sender's `negative`).
_ORDERED = ("t_sched", "t_send", "t_recv", "t_start", "t_end", "t_ack")


def kind_stats(rows: list[tuple[int, ...]]) -> KindStats:
    acked = [r for r in rows if r[_COL["status"]] != UNACKED]
    t_send, t_ack = _COL["t_send"], _COL["t_ack"]
    values = sorted(r[t_ack] - r[t_send] for r in acked)
    n = len(values)
    parts = {}
    for name, a, b in PARTS:
        ib = _COL[b]
        if a is None:
            part = sorted(r[ib] for r in acked)
        else:
            ia = _COL[a]
            part = sorted(r[ib] - r[ia] for r in acked)
        parts[name] = (nearest_rank(part, 50, 100), nearest_rank(part, 99, 100))
    start, end = _COL["t_start"], _COL["t_end"]
    return KindStats(
        n=n, unacked=len(rows) - n,
        p50=nearest_rank(values, 50, 100), p99=nearest_rank(values, 99, 100),
        p999=nearest_rank(values, 999, 1000) if n >= P999_MIN_N else None,
        max=values[-1] if values else None,
        share1=Fraction(sum(1 for v in values if v > SHARE_LIMITS[0][1]), n) if n else Fraction(0),
        share2=Fraction(sum(1 for v in values if v > SHARE_LIMITS[1][1]), n) if n else Fraction(0),
        parts=parts,
        slow_service=sum(1 for r in acked if r[end] - r[start] > SLOW_SERVICE_NS),
        values=values,
    )


def read_stamps(path: Path, count_s: int) -> tuple[list[tuple[int, ...]], list[tuple[int, ...]], int]:
    """(decision rows, no-op rows, rows with a negative stamp difference) of a
    stamp file. Refuses a wrong header, ids out of order, a row outside the
    counting interval, an unknown kind or status, or an unacknowledged row
    without -1 in its test and reply stamps."""
    end = COUNT_START_NS + count_s * 1_000_000_000
    decisions, noops, negative = [], [], 0
    last = -1
    with gzip.open(path, "rt", newline="") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if tuple(header or ()) != STAMP_HEADER:
            raise ValueError(f"{path.name}: header {header}, expected {','.join(STAMP_HEADER)}")
        for number, raw in enumerate(reader, 2):
            if len(raw) != len(STAMP_HEADER):
                raise ValueError(f"{path.name} line {number}: {len(raw)} fields")
            row = tuple(int(x) for x in raw)
            if row[0] <= last:
                raise ValueError(f"{path.name} line {number}: id {row[0]} not after {last}")
            last = row[0]
            if not COUNT_START_NS <= row[_COL["t_sched"]] < end:
                raise ValueError(f"{path.name} line {number}: t_sched {row[_COL['t_sched']]} "
                                 "outside the counting interval")
            status = row[_COL["status"]]
            if status not in (0, 1, 2, UNACKED):
                raise ValueError(f"{path.name} line {number}: status {status}")
            if status == UNACKED:
                if any(row[_COL[c]] != -1 for c in ("t_recv", "t_start", "t_end", "t_ack", "delay")):
                    raise ValueError(f"{path.name} line {number}: no reply, but stamps not -1")
                if row[_COL["t_send"]] < row[_COL["t_sched"]]:
                    negative += 1
            elif any(row[_COL[b]] < row[_COL[a]] for a, b in zip(_ORDERED, _ORDERED[1:])):
                negative += 1
            kind = row[_COL["kind"]]
            if kind == KIND_DECISION:
                decisions.append(row)
            elif kind == KIND_NOOP:
                if row[_COL["delay"]] not in (0, -1):
                    raise ValueError(f"{path.name} line {number}: a no-op with a routing delay")
                noops.append(row)
            else:
                raise ValueError(f"{path.name} line {number}: kind {kind}")
    return decisions, noops, negative


@dataclass
class Check:
    """A `window` line of checks.txt."""
    arm: str
    values: dict[str, str]  # K1 ... K12 -> ok | void | stop, or - (not evaluated; a stop only)
    result: str
    reason: str


@dataclass
class CellLine:
    k12x: str
    result: str
    reason: str


@dataclass
class GateLine:
    cell_round: str
    d1_ns: int
    result: str


@dataclass
class Checks:
    windows: dict[str, Check]
    cells: dict[str, CellLine]
    gates: list[GateLine]


def read_checks(path: Path) -> Checks:
    """The three line kinds of checks.txt (I10). A repeated id is refused."""
    out = Checks({}, {}, [])
    seen_gates: set[str] = set()
    for number, line in enumerate(Path(path).read_text().splitlines(), 1):
        if not line.strip():
            continue
        where = f"checks.txt line {number}"
        head, sep, reason = line.partition(" reason=")
        tokens = head.split(" ")
        if tokens[0] in ("window", "cell") and not sep:
            raise ValueError(f"{where}: no reason=")
        if len(tokens) < 2:
            raise ValueError(f"{where}: {line!r}")
        kind, ident = tokens[0], tokens[1]
        pairs = {}
        for token in tokens[2:]:
            key, eq, value = token.partition("=")
            if not eq or key in pairs:
                raise ValueError(f"{where}: bad field {token!r}")
            pairs[key] = value
        if kind == "window":
            if not WINDOW_ID.match(ident):
                raise ValueError(f"{where}: bad window id {ident!r}")
            if list(pairs) != ["arm", *WINDOW_CHECKS, "result"]:
                raise ValueError(f"{where}: fields {list(pairs)}")
            if ident in out.windows:
                raise ValueError(f"{where}: window {ident} appears twice")
            values = {k: pairs[k] for k in WINDOW_CHECKS}
            allowed = ("ok", "void", "stop", "-") if pairs["result"] == "stop" else ("ok", "void", "stop")
            if any(v not in allowed for v in values.values()) or \
                    pairs["result"] not in ("ok", "void", "stop"):
                raise ValueError(f"{where}: a check value is not ok, void or stop (or - in a stop)")
            out.windows[ident] = Check(pairs["arm"], values, pairs["result"], reason)
        elif kind == "cell":
            if not CELL_ID.match(ident):
                raise ValueError(f"{where}: bad cell-round id {ident!r}")
            if list(pairs) != ["K12x", "result"] or pairs["K12x"] not in ("ok", "void") \
                    or pairs["result"] not in ("ok", "void"):
                raise ValueError(f"{where}: {line!r}")
            if ident in out.cells:
                raise ValueError(f"{where}: cell-round {ident} appears twice")
            out.cells[ident] = CellLine(pairs["K12x"], pairs["result"], reason)
        elif kind == "gate":
            if sep or not CELL_ID.match(ident) or list(pairs) != ["d1_ns", "result"] \
                    or pairs["result"] not in ("pass", "fail", "void") \
                    or not re.fullmatch(r"-?\d+", pairs["d1_ns"]):
                raise ValueError(f"{where}: {line!r}")
            if ident in seen_gates:
                raise ValueError(f"{where}: gate {ident} appears twice")
            seen_gates.add(ident)
            out.gates.append(GateLine(ident, int(pairs["d1_ns"]), pairs["result"]))
        else:
            raise ValueError(f"{where}: unknown line kind {kind!r}")
    return out


@dataclass
class Window:
    id: str
    case: str
    round: int
    cpus: int
    pods: int
    k: int          # the window's place in time, 1-3
    rerun: bool
    test: dict
    sender: dict
    runner: dict
    check: Check
    arm: str = ""
    dec: KindStats | None = None
    noop: KindStats | None = None

    @property
    def cell_round(self) -> str:
        return f"{self.case}-r{self.round}-c{self.cpus}-p{self.pods}" + ("-rerun" if self.rerun else "")


@dataclass
class CellRound:
    id: str
    case: str
    round: int
    cpus: int
    pods: int
    rerun: bool
    windows: dict[int, Window]
    line: CellLine | None = None

    @property
    def complete(self) -> bool:
        return self.line is not None and self.line.result == "ok"

    @property
    def on(self) -> Window:
        return next(w for w in self.windows.values() if w.arm != "off")

    @property
    def offs(self) -> tuple[Window, Window]:
        offs = [self.windows[k] for k in sorted(self.windows) if self.windows[k].arm == "off"]
        return offs[0], offs[1]


@dataclass
class Run:
    name: str
    meta: dict[str, str]
    smoke: bool
    windows: dict[str, Window]
    cell_rounds: dict[str, CellRound]
    checks: Checks
    stopped: list[str]  # window lines with result=stop and no raw lines


def _read_jsonl(path: Path, fields: tuple[str, ...]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for number, line in enumerate(Path(path).read_text().splitlines(), 1):
        if not line.strip():
            continue
        record = json.loads(line)
        missing = [f for f in fields if f not in record]
        if missing:
            raise ValueError(f"{path.name} line {number}: missing {', '.join(missing)}")
        ident = record["window"]
        if not isinstance(ident, str) or not WINDOW_ID.match(ident):
            raise ValueError(f"{path.name} line {number}: bad window id {ident!r}")
        if ident in out:
            raise ValueError(f"{path.name} line {number}: window {ident} appears twice")
        out[ident] = record
    return out


def _expected_arm(case: str, k: int, position: int) -> str:
    if k != position:
        return "off"
    return "p1" if case == "p1" else "on"


def _check_window(w: Window, position: int, smoke: bool) -> None:
    t, s, where = w.test, w.sender, w.id
    for name, want in (("case", w.case), ("round", w.round), ("cpus", w.cpus), ("pods", w.pods)):
        if t[name] != want:
            raise ValueError(f"{where}: raw-test.jsonl {name} {t[name]!r}, the id says {want!r}")
    if t["position"] != position:
        raise ValueError(f"{where}: position {t['position']}, order.txt gives {position}")
    w.arm = _expected_arm(w.case, w.k, position)
    for name, got in (("raw-test.jsonl", t["arm"]), ("raw-runner.jsonl", w.runner["arm"]),
                      ("checks.txt", w.check.arm)):
        if got != w.arm:
            raise ValueError(f"{where}: {name} says arm {got}, the order gives {w.arm}")
    seed = seed_of(w.case, w.round, w.cpus, w.pods)
    for name, got in (("raw-test.jsonl", t["seed"]), ("raw-sender.jsonl", s["seed"])):
        if got != seed:
            raise ValueError(f"{where}: {name} seed {got}, expected {seed}")
    if s["n"] != t["n"]:
        raise ValueError(f"{where}: the sender's n {s['n']} differs from the test's {t['n']}")
    if s["rate"] != RATE_PER_POD * w.pods:
        raise ValueError(f"{where}: rate {s['rate']}, expected {RATE_PER_POD * w.pods}")
    if s["count_s"] != t["count_s"]:
        raise ValueError(f"{where}: count_s {s['count_s']} (sender), {t['count_s']} (test)")
    if not smoke:
        want = SELFCHECK_COUNT_S if w.case == "selfcheck" else COUNT_S
        if t["count_s"] != want:
            raise ValueError(f"{where}: count_s {t['count_s']}, expected {want}")


def _attach_stamps(w: Window, path: Path) -> None:
    decisions, noops, negative = read_stamps(path, w.test["count_s"])
    s, where = w.sender, w.id
    if len(decisions) != s["counted_decisions"] or len(noops) != s["counted_noops"]:
        raise ValueError(f"{where}: stamps hold {len(decisions)} decisions and {len(noops)} "
                         f"no-ops, the sender counted {s['counted_decisions']} and "
                         f"{s['counted_noops']}")
    if negative and s["negative"] == 0:
        raise ValueError(f"{where}: {negative} rows with a negative stamp difference, "
                         "the sender reported none")
    w.dec, w.noop = kind_stats(decisions), kind_stats(noops)
    if w.dec.unacked + w.noop.unacked and s["lost"] == 0:
        raise ValueError(f"{where}: rows without a reply, the sender reported none lost")
    # The sender's decision p99 is over its counted decisions with a reply, as
    # here; -1 if there are none.
    p99 = w.dec.p99 if w.dec.n else -1
    if p99 != s["dec_p99_ns"]:
        raise ValueError(f"{where}: decision p99 {p99} ns from the stamps, "
                         f"{s['dec_p99_ns']} ns from the sender")


def cross_window_k12(on: Window, off1: Window, off2: Window) -> str:
    """The runner's cross-window K12 (main and self-check cell-rounds): void if
    the on window's lag p99 is over 20 us above the larger of the offs'."""
    worst = max(off1.sender["lag_p99_ns"], off2.sender["lag_p99_ns"])
    return "void" if on.sender["lag_p99_ns"] - worst > K12X_NS else "ok"


def gate_d1(cr: CellRound) -> int:
    """2 dec_p99(p1) - dec_p99(off1) - dec_p99(off2), from the sender's lines:
    twice d_1, the integer the runner compares with 4,000,000 and prints as
    the gate line's d1_ns."""
    off1, off2 = cr.offs
    return 2 * cr.on.sender["dec_p99_ns"] - off1.sender["dec_p99_ns"] - off2.sender["dec_p99_ns"]


def load(run: Path) -> Run:
    """Every file of a run directory, joined by window id and cross-checked.
    ValueError on a missing field, a repeated id, a wrong position or arm, a
    sender n mismatch, stamps that disagree with the sender, or a cell or gate
    line that its windows do not give."""
    run = Path(run)
    meta = read_meta(run / "meta.txt")
    smoke = "smoke" in meta
    lines = read_order(run / "order.txt")
    tests = _read_jsonl(run / "raw-test.jsonl", TEST_FIELDS)
    senders = _read_jsonl(run / "raw-sender.jsonl", SENDER_FIELDS)
    runners = _read_jsonl(run / "raw-runner.jsonl", RUNNER_FIELDS)
    checks = read_checks(run / "checks.txt")
    ids = set(tests)
    for name, other in (("raw-sender.jsonl", senders), ("raw-runner.jsonl", runners)):
        if set(other) != ids:
            diff = sorted(ids ^ set(other))
            raise ValueError(f"raw-test.jsonl and {name} differ in windows: {', '.join(diff)}")
    for ident in sorted(ids):
        if ident not in checks.windows:
            raise ValueError(f"{ident}: no window line in checks.txt")
    stopped = []
    for ident, check in checks.windows.items():
        if ident not in ids:
            if check.result != "stop":
                raise ValueError(f"{ident}: a {check.result} window line without raw lines")
            stopped.append(ident)

    windows: dict[str, Window] = {}
    for ident in sorted(ids):
        m = WINDOW_ID.match(ident)
        windows[ident] = Window(ident, m.group(1), int(m.group(2)), int(m.group(3)),
                                int(m.group(4)), int(m.group(5)), bool(m.group(6)),
                                tests[ident], senders[ident], runners[ident],
                                checks.windows[ident])
    positions = expected_positions(lines, windows, smoke)
    for w in windows.values():
        key = (w.case, w.round, w.cpus, w.pods)
        if key not in positions:
            raise ValueError(f"{w.id}: {key} is not in order.txt")
        _check_window(w, positions[key], smoke)
        _attach_stamps(w, run / "stamps" / f"{w.id}.csv.gz")

    cell_rounds: dict[str, CellRound] = {}
    for w in windows.values():
        cr = cell_rounds.setdefault(w.cell_round, CellRound(
            w.cell_round, w.case, w.round, w.cpus, w.pods, w.rerun, {}))
        cr.windows[w.k] = w
    for ident, line in checks.cells.items():
        cr = cell_rounds.get(ident)
        if cr is None or sorted(cr.windows) != [1, 2, 3]:
            raise ValueError(f"cell {ident}: checks.txt has a cell line, the raw files do not "
                             "hold its three windows")
        cr.line = line
        k12x = "ok" if cr.case == "p1" else cross_window_k12(cr.on, *cr.offs)
        if line.k12x != k12x:
            raise ValueError(f"cell {ident}: K12x={line.k12x}, recomputed {k12x}")
        result = "ok" if k12x == "ok" and all(
            w.check.result == "ok" for w in cr.windows.values()) else "void"
        if line.result != result:
            raise ValueError(f"cell {ident}: result={line.result}, recomputed {result}")
    for cr in cell_rounds.values():
        if cr.rerun and cr.complete:
            original = cell_rounds.get(cr.id[: -len("-rerun")])
            if original is not None and original.complete:
                raise ValueError(f"cell {cr.id}: a re-run of a complete cell-round")
    for gate in checks.gates:
        cr = cell_rounds.get(gate.cell_round)
        if cr is None or cr.case != "p1" or cr.round != 1:
            raise ValueError(f"gate {gate.cell_round}: not a P1 round-1 cell-round of the raw files")
        if gate.result == "void":
            if cr.complete:
                raise ValueError(f"gate {gate.cell_round}: void, but its cell line says ok")
            continue
        if not cr.complete:
            raise ValueError(f"gate {gate.cell_round}: {gate.result}, but the cell-round is not complete")
        d1 = gate_d1(cr)
        if d1 != gate.d1_ns:
            raise ValueError(f"gate {gate.cell_round}: d1_ns={gate.d1_ns}, recomputed {d1}")
        if gate.result != ("pass" if d1 >= GATE_MIN_2D_NS else "fail"):
            raise ValueError(f"gate {gate.cell_round}: result={gate.result} with d1_ns={d1}")
    return Run(run.resolve().name, meta, smoke, windows, cell_rounds, checks, sorted(stopped))


def complete_rounds(run: Run, case: str, cpus: int, pods: int) -> list[CellRound]:
    """The complete cell-rounds of a case, one per round, sorted by round. A
    re-run replaces the original only if the re-run is complete."""
    out = []
    for rnd in sorted({cr.round for cr in run.cell_rounds.values()
                       if (cr.case, cr.cpus, cr.pods) == (case, cpus, pods)}):
        base = f"{case}-r{rnd}-c{cpus}-p{pods}"
        for ident in (base, base + "-rerun"):
            cr = run.cell_rounds.get(ident)
            if cr is not None and cr.complete:
                out.append(cr)
                break
    return out


def main_cells(run: Run) -> list[tuple[int, int]]:
    """The primary cells: the four of 5.18, or in a smoke run the cells it ran."""
    if not run.smoke:
        return list(CELLS)
    return sorted({(w.cpus, w.pods) for w in run.windows.values() if w.case == "main"})


# --- S3-N (b) ---------------------------------------------------------------------

@dataclass
class Verdict:
    quantity: str
    status: str
    reasons: list[str]          # not judged: why; no effect resolved: which condition failed
    rounds: int
    on: list[Fraction]
    off1: list[Fraction]
    off2: list[Fraction]
    base: list[Fraction]
    d: list[Fraction]
    aa: list[Fraction]
    q: list[Fraction | None]
    median_d: Fraction | None
    median_q: Fraction | None
    max_d: Fraction | None
    max_aa: Fraction | None
    # N1: median aa_r, max aa_r, max aa_r/base_r (None where a base is 0)
    median_aa: Fraction | None
    max_ratio: Fraction | None


def judge(quantity: str, values: list[tuple], ns: list[tuple[int, int, int]] | None = None) -> Verdict:
    """S3-N (b) on one case and quantity. values: per complete round
    (on_r, off1_r, off2_r); ns: per round the windows' numbers of decisions
    (needed for a percentile, ignored for a share)."""
    spec = QUANTITIES[quantity]
    rounds = [tuple(Fraction(x) for x in v) for v in values]
    on = [r[0] for r in rounds]
    off1 = [r[1] for r in rounds]
    off2 = [r[2] for r in rounds]
    base = [(a + b) / 2 for a, b in zip(off1, off2)]
    d = [o - b for o, b in zip(on, base)]
    aa = [abs(a - b) for a, b in zip(off1, off2)]
    latency = spec.kind == "latency"
    q = [(o / b if b else None) for o, b in zip(on, base)] if latency else [None] * len(on)
    ratios = [(a / b if b else None) for a, b in zip(aa, base)]
    v = Verdict(
        quantity, NOT_JUDGED, [], len(rounds), on, off1, off2, base, d, aa, q,
        median_d=median(d),
        median_q=median(q) if latency and None not in q else None,
        max_d=max(d) if d else None, max_aa=max(aa) if aa else None,
        median_aa=median(aa), max_ratio=None if not ratios or None in ratios else max(ratios),
    )
    if len(rounds) > ROUNDS:
        raise ValueError(f"{quantity}: {len(rounds)} rounds, at most {ROUNDS}")
    if len(rounds) < ROUNDS:
        v.reasons.append(f"{len(rounds)} of {ROUNDS} complete rounds")
    if spec.level is not None:
        if ns is None or len(ns) != len(rounds):
            raise ValueError(f"{quantity}: the windows' n are needed")
        low = [n for triple in ns for n in triple if n * (1 - spec.level) < MIN_TAIL]
        if low:
            v.reasons.append(f"n(1 - q) < {MIN_TAIL} in {len(low)} windows (lowest n {min(low)})")
    if rounds:
        if latency:
            if any(b == 0 for b in base):
                v.reasons.append("a base of 0")
            elif v.max_ratio > spec.noise:
                v.reasons.append(f"max aa_r/base_r {_beside(v.max_ratio, spec.noise, num(4))} above "
                                 f"{_fixed(spec.noise, 2)}")
        elif v.max_aa > spec.noise:
            v.reasons.append(f"max aa_r {_beside(v.max_aa, spec.noise, pct)} above {pct(spec.noise)}")
    if v.reasons:
        return v
    failed = []
    if not all(o > a and o > b for o, a, b in zip(on, off1, off2)):
        failed.append("on not above both off windows in every round")
    if not v.median_d > v.max_aa:
        failed.append("median d_r not above max aa_r")
    if latency and not v.median_q >= EFFECT_Q:
        failed.append("median q_r under 1.10")
    if not latency and not v.median_d >= EFFECT_SHARE_D:
        failed.append("median d_r under 0.1 percentage points")
    v.status = NO_EFFECT if failed else EFFECT
    v.reasons = failed
    return v


def band(verdict: Verdict, floor_ok: bool) -> str | None:
    """The band of a judged primary verdict, from its median p99 d_r."""
    if verdict.status == NOT_JUDGED:
        return None
    d = verdict.median_d
    if d < NEGLIGIBLE_NS:
        text = "negligible (under 0.1 ms)" if floor_ok else "not resolvable (harness floor)"
    elif d < VISIBLE_NS:
        text = "0.1-1 ms: up to about 5 % of the 19 ms TTFT"
    else:
        text = "visible (1 ms or more)"
    if d < 0:
        text += "; the median d_r is negative"
    return text


def mostly_service(decision_median_d: Fraction | None, service_median_d: Fraction | None) -> bool:
    """D17: the median d_r of service p99 exceeds half the median d_r of
    decision p99 (stated only for a positive decision d_r)."""
    if decision_median_d is None or service_median_d is None or decision_median_d <= 0:
        return False
    return 2 * service_median_d > decision_median_d


def harness_floor(rounds: list[CellRound]) -> int | None:
    """The largest no-op p50 over the off windows of the complete rounds."""
    values = [w.noop.p50 for cr in rounds for w in cr.offs if w.noop.p50 is not None]
    return max(values) if values else None


def loop_label(rounds: list[CellRound]) -> str | None:
    """Keeps up if every on window reaches 99 % of target; does not keep up if
    every one is under 90 %; else partly. None without complete rounds."""
    shares = [Fraction(cr.on.test["of_target"]) for cr in rounds]
    if not shares:
        return None
    if all(s >= KEEPS_UP for s in shares):
        return KEEPS
    if all(s < DOES_NOT_KEEP_UP for s in shares):
        return DOES_NOT
    return PARTLY


def p1_passes(verdict: Verdict) -> bool:
    """P1 passes on an effect at decision p99 with median d_r of at least 2 ms."""
    return verdict.status == EFFECT and verdict.median_d >= P1_MIN_D_NS


def position_check(rounds: list[CellRound]) -> tuple[int, int, int, Fraction]:
    """(n+, n-, ties, p): decision p99 of the first off window against the last,
    over the complete main cell-rounds; a two-sided sign test."""
    plus = minus = ties = 0
    for cr in rounds:
        first, last = cr.offs
        if first.dec.p99 > last.dec.p99:
            plus += 1
        elif first.dec.p99 < last.dec.p99:
            minus += 1
        else:
            ties += 1
    return plus, minus, ties, sign_test(plus, minus)


def _getter(quantity: str) -> Callable[[Window], object]:
    return {"p99": lambda w: w.dec.p99, "p50": lambda w: w.dec.p50,
            "share1": lambda w: w.dec.share1, "share2": lambda w: w.dec.share2,
            "service": lambda w: w.dec.parts["service"][1]}[quantity]


def judge_rounds(quantity: str, rounds: list[CellRound], source: str | None = None) -> Verdict:
    """judge() on a case's complete rounds; source names another per-window
    value judged by quantity's rules ("service": the service part's p99)."""
    get = _getter(source or quantity)
    values = [(get(cr.on), get(cr.offs[0]), get(cr.offs[1])) for cr in rounds]
    ns = [(cr.on.dec.n, cr.offs[0].dec.n, cr.offs[1].dec.n) for cr in rounds]
    return judge(quantity, values, ns)


def select_outcomes(p1_pass: bool, primary: dict, secondary: dict, labels: dict) -> list[tuple[str, object]]:
    """6.5. primary: cell -> Verdict; secondary: (cell, quantity) -> Verdict;
    labels: cell -> loop label. Returns [(outcome, cell or None), ...]."""
    if not p1_pass or all(v.status == NOT_JUDGED for v in primary.values()):
        return [("O5", None)]
    effects = [cell for cell, v in primary.items() if v.status == EFFECT]
    if effects:
        return [("O1" if labels.get(cell) == DOES_NOT else "O2", cell) for cell in effects]
    if any(v.status == EFFECT for v in secondary.values()):
        return [("O4", None)]
    return [("O3", None)]


@dataclass
class Analysis:
    cells: list[tuple[int, int]]
    rounds: dict[tuple[int, int], list[CellRound]]
    primary: dict[tuple[int, int], Verdict]
    secondary: dict[tuple[tuple[int, int], str], Verdict]
    service: dict[tuple[int, int], Verdict]
    floors: dict[tuple[int, int], int | None]
    labels: dict[tuple[int, int], str | None]
    p1_rounds: list[CellRound]
    p1: Verdict
    p1_pass: bool
    position: tuple[int, int, int, Fraction]
    outcomes: list[tuple[str, object]]


def analyse(run: Run) -> Analysis:
    cells = main_cells(run)
    rounds = {cell: complete_rounds(run, "main", *cell) for cell in cells}
    primary = {cell: judge_rounds(PRIMARY, rounds[cell]) for cell in cells}
    secondary = {(cell, q): judge_rounds(q, rounds[cell]) for cell in cells for q in SECONDARY}
    # The service part's p99 d_r for D17 ("mostly service time"); only its
    # median d_r is used, not its verdict.
    service = {cell: judge_rounds(PRIMARY, rounds[cell], "service") for cell in cells}
    floors = {cell: harness_floor(rounds[cell]) for cell in cells}
    labels = {cell: loop_label(rounds[cell]) for cell in cells}
    p1_rounds = complete_rounds(run, "p1", *P1_CELL)
    p1 = judge_rounds(PRIMARY, p1_rounds)
    p1_pass = p1_passes(p1)
    position = position_check([cr for cell in cells for cr in rounds[cell]])
    outcomes = select_outcomes(p1_pass, primary, secondary, labels)
    return Analysis(cells, rounds, primary, secondary, service, floors, labels, p1_rounds, p1,
                    p1_pass, position, outcomes)


def floor_ok(floor: int | None) -> bool:
    return floor is not None and floor < FLOOR_NS


# --- Formatting ---------------------------------------------------------------------

def _fixed(x, places: int) -> str:
    """x rounded half away from zero to `places` decimals, exactly, so that x
    and -x differ only in the sign; a value that rounds to 0 has none."""
    v = Fraction(x)
    scaled = math.floor(abs(v) * 10 ** places + Fraction(1, 2))
    sign = "-" if v < 0 and scaled else ""
    whole, frac = divmod(scaled, 10 ** places)
    return f"{sign}{whole}.{frac:0{places}d}" if places else f"{sign}{whole}"


def _beside(x, threshold, fmt: Callable[[object], str]) -> str:
    """fmt(x), with x's exact value (a fraction; a share as a fraction of 1)
    added where fmt rounds it onto fmt(threshold) although x is not the
    threshold, so that a value on the losing side never prints as equal."""
    text = fmt(x)
    if x is not None and Fraction(x) != Fraction(threshold) and text == fmt(threshold):
        text += f" (exactly {Fraction(x)})"
    return text


def ms(x) -> str:
    """ns as ms with three decimals."""
    return "n/a" if x is None else _fixed(Fraction(x) / MS, 3)


def us(x) -> str:
    """ns as µs with one decimal."""
    return "n/a" if x is None else _fixed(Fraction(x) / 1000, 1)


def pct(x) -> str:
    """A fraction of 1 as a percentage with three decimals."""
    return "n/a" if x is None else _fixed(Fraction(x) * 100, 3) + " %"


def num(places: int) -> Callable[[object], str]:
    return lambda x: "n/a" if x is None else _fixed(Fraction(x), places)


def spread(values, fmt: Callable[[object], str]) -> str:
    """median (lowest to highest), or n/a if a value is missing."""
    values = list(values)
    if not values or any(v is None for v in values):
        return "n/a"
    lo, hi = min(Fraction(v) for v in values), max(Fraction(v) for v in values)
    return f"{fmt(median(values))} ({fmt(lo)} to {fmt(hi)})"


def cell_name(cell: tuple[int, int]) -> str:
    cpus, pods = cell
    return f"{cpus} CPU{'s' if cpus > 1 else ''}, {pods} pods"


def _verdict_text(v: Verdict, fmt) -> str:
    if v.status == NOT_JUDGED:
        return f"not judged: {'; '.join(v.reasons)}"
    if v.status == NO_EFFECT:
        return (f"no effect resolved ({'; '.join(v.reasons)}); largest d_r {fmt(v.max_d)}, "
                f"largest aa_r {fmt(v.max_aa)}")
    return "effect"


# --- The table --------------------------------------------------------------------

def _rows_by_arm(run: Run, analysis: Analysis):
    """(label, arm, windows) per case and arm, over complete rounds: the main
    cells, then P1."""
    out = []
    for cell in analysis.cells:
        rounds = analysis.rounds[cell]
        out.append((cell_name(cell), "on", [cr.on for cr in rounds]))
        out.append((cell_name(cell), "off", [w for cr in rounds for w in cr.offs]))
    out.append(("P1, " + cell_name(P1_CELL), "p1", [cr.on for cr in analysis.p1_rounds]))
    out.append(("P1, " + cell_name(P1_CELL), "off", [w for cr in analysis.p1_rounds for w in cr.offs]))
    return out


def _cpu_cores(w: Window, busy: str) -> Fraction | None:
    r = w.runner
    span = r["b_start_rel_ns"] - r["a_start_rel_ns"]
    if span <= 0 or r["clk_tck"] <= 0:
        return None
    return Fraction(r[busy], r["clk_tck"]) / Fraction(span, 10 ** 9)


def _other_cores(w: Window) -> Fraction | None:
    """CPU time on CPUs 1-3 not used by the test's scope, between the runner's
    blocks A and B, in cores."""
    r = w.runner
    span = r["b_start_rel_ns"] - r["a_start_rel_ns"]
    if span <= 0 or r["clk_tck"] <= 0:
        return None
    other = Fraction(r["cpu123_busy_ticks"], r["clk_tck"]) - Fraction(r["scope_usage_usec"], 10 ** 6)
    return other / Fraction(span, 10 ** 9)


def _ratio(a, b):
    return None if not b else Fraction(a, b)


# (title, getter, formatter) per figure table; getters take a Window.
DECISION_COLUMNS = (
    ("p50 (ms)", lambda w: w.dec.p50, ms),
    ("p99 (ms)", lambda w: w.dec.p99, ms),
    ("share > 1 ms", lambda w: w.dec.share1, pct),
    ("share > 2 ms", lambda w: w.dec.share2, pct),
    ("max (ms)", lambda w: w.dec.max, ms),
    ("n", lambda w: w.dec.n, num(0)),
)
NOOP_COLUMNS = (
    ("p50 (ms)", lambda w: w.noop.p50, ms),
    ("p99 (ms)", lambda w: w.noop.p99, ms),
    ("max (ms)", lambda w: w.noop.max, ms),
    ("n", lambda w: w.noop.n, num(0)),
)
GC_COLUMNS = (
    ("GC cycles", lambda w: w.test["gc_cycles"], num(0)),
    ("GC pauses", lambda w: w.test["gc_pauses"], num(0)),
    ("pause upper bound (ms)", lambda w: w.test["gc_pause_upper_ns"], ms),
    ("pauses in +Inf bucket", lambda w: w.test["gc_pause_inf"], num(0)),
    ("GC CPU (s)", lambda w: w.test["gc_cpu_s"], num(3)),
    ("GC assist CPU (s)", lambda w: w.test["gc_assist_cpu_s"], num(3)),
    ("all CPU classes (s)", lambda w: w.test["cpu_classes_total_s"], num(3)),
    ("allocated (MB)", lambda w: Fraction(w.test["alloc_bytes"], 10 ** 6), num(1)),
    ("allocated objects", lambda w: w.test["alloc_objects"], num(0)),
    ("live heap (MB)", lambda w: Fraction(w.test["live_heap_bytes"], 10 ** 6), num(1)),
    ("of it the harness's, at least (MB)", lambda w: Fraction(w.test["harness_heap_bytes"], 10 ** 6), num(1)),
    ("sched latency p99 bucket (µs)",
     lambda w: None if w.test["sched_latency_p99_upper_ns"] < 0 else w.test["sched_latency_p99_upper_ns"], us),
)
LOOP_COLUMNS = (
    ("scrapes/s", lambda w: w.test["scrapes_per_s"], num(0)),
    ("of target", lambda w: w.test["of_target"], pct),
    ("record age at 4.9 s, median (ms)", lambda w: w.test["k2_age_ms_median"], num(1)),
    ("record age at 4.9 s, max (ms)", lambda w: w.test["k2_age_ms_max"], num(1)),
    ("record age at drain, median (ms)", lambda w: w.test["drain_age_ms_median"], num(1)),
    ("record age at drain, max (ms)", lambda w: w.test["drain_age_ms_max"], num(1)),
)
CPU_COLUMNS = (
    ("cores (getrusage)", lambda w: w.test["cores"], num(3)),
    ("nr_throttled/nr_periods", lambda w: _ratio(w.test["cg_nr_throttled"], w.test["cg_nr_periods"]), num(3)),
    ("throttled (ms)", lambda w: Fraction(w.test["cg_throttled_usec"], 1000), num(1)),
    ("test run delay (ms)", lambda w: w.runner["test_run_delay_ns"], ms),
)
REDIS_COLUMNS = (
    ("Redis run delay (ms)", lambda w: w.runner["redis_run_delay_ns"], ms),
    ("Redis CPU (s)", lambda w: Fraction(w.runner["redis_cpu_user_s"]) + Fraction(w.runner["redis_cpu_sys_s"]), num(3)),
    ("Redis commands", lambda w: w.runner["redis_commands"], num(0)),
)
LOG_COLUMNS = (
    ("stale rejections", lambda w: w.test["rejections_stale"], num(0)),
    ("prefix_cache_route lines per decision",
     lambda w: _ratio(w.runner["prefix_cache_route_lines"], w.sender["n_decisions"]), num(3)),
    ("other stderr lines", lambda w: w.runner["other_stderr_lines"], num(0)),
)
MACHINE_COLUMNS = (
    ("CPU 0 busy (of its ticks)", lambda w: _ratio(w.runner["cpu0_busy_ticks"], w.runner["cpu0_total_ticks"]), num(3)),
    ("other CPU on CPUs 1-3 (cores)", _other_cores, num(3)),
    ("steal on CPUs 1-3 (cores)", lambda w: _cpu_cores(w, "cpu123_steal_ticks"), num(3)),
    ("Dirty at 7.2 s (kB)", lambda w: w.runner["dirty_kb_a"], num(0)),
    ("Dirty at end (kB)", lambda w: w.runner["dirty_kb_b"], num(0)),
    ("Writeback at 7.2 s (kB)", lambda w: w.runner["writeback_kb_a"], num(0)),
    ("Writeback at end (kB)", lambda w: w.runner["writeback_kb_b"], num(0)),
    ("previous drain sync (ms)", lambda w: w.runner["sync_ns"], ms),
    ("warm-up sync (ms)", lambda w: w.runner["warmup_sync_ns"], ms),
)
SENDER_COLUMNS = (
    ("lag p99 (µs)", lambda w: w.sender["lag_p99_ns"], us),
    ("lag p99.9 (µs)", lambda w: w.sender["lag_p999_ns"], us),
    ("lag max (µs)", lambda w: w.sender["lag_max_ns"], us),
    ("max send gap (ms)", lambda w: w.sender["max_send_gap_ns"], ms),
    ("max outstanding", lambda w: w.sender["max_outstanding"], num(0)),
)


def _figure_table(rows, columns, extra: Callable[[list[Window]], list[str]] | None = None,
                  extra_titles: tuple[str, ...] = ()) -> list[str]:
    head = ["case", "arm", "windows"] + [c[0] for c in columns] + list(extra_titles)
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for label, arm, ws in rows:
        cells = [label, arm, str(len(ws))]
        cells += [spread([get(w) for w in ws], fmt) for _, get, fmt in columns]
        if extra:
            cells += extra(ws)
        out.append("| " + " | ".join(cells) + " |")
    return out


def _p999_cell(ws: list[Window], kind: str = "dec") -> list[str]:
    """p99.9 per window where every window of the arm has n >= 20,000."""
    stats = [getattr(w, kind) for w in ws]
    if not stats or any(st.p999 is None for st in stats):
        return ["n/a (a window under 20,000)"]
    return [spread([st.p999 for st in stats], ms)]


def _pooled(ws: list[Window]) -> list[str]:
    values = sorted(v for w in ws for v in w.dec.values)
    if not values:
        return ["0", "n/a", "n/a"]
    return [str(len(values)), ms(nearest_rank(values, 999, 1000)), ms(values[-1])]


def _parts_table(rows, kind: str) -> list[str]:
    names = [p[0] for p in PARTS]
    head = ["case", "arm", "windows"] + [f"{n} p99 (µs)" for n in names]
    if kind == "dec":
        head.append("service > 100 ms")
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for label, arm, ws in rows:
        stats = [getattr(w, kind) for w in ws]
        cells = [label, arm, str(len(ws))]
        cells += [spread([s.parts[n][1] for s in stats], us) for n in names]
        if kind == "dec":
            cells.append(str(sum(s.slow_service for s in stats)))
        out.append("| " + " | ".join(cells) + " |")
    return out


# GC beside each verdict (S3-L): the median over the case's on windows, and
# over its off windows, of the complete rounds.
GC_BESIDE = (
    ("GC cycles", lambda w: w.test["gc_cycles"], num(0)),
    ("GC pause upper bound (ms)", lambda w: w.test["gc_pause_upper_ns"], ms),
    ("GC assist CPU (s)", lambda w: w.test["gc_assist_cpu_s"], num(3)),
)
GC_BESIDE_TITLES = " | ".join(f"{title}, on / off" for title, _, _ in GC_BESIDE)


def _gc_beside(rounds: list[CellRound]) -> str:
    cells = []
    for _, get, fmt in GC_BESIDE:
        on = [get(cr.on) for cr in rounds]
        off = [get(w) for cr in rounds for w in cr.offs]
        cells.append(f"{fmt(median(on)) if on else 'n/a'} / {fmt(median(off)) if off else 'n/a'}")
    return " | ".join(cells)


def _q_text(q: Fraction | None) -> str:
    return _beside(q, EFFECT_Q, num(4))


def _verdict_lines(analysis: Analysis) -> list[str]:
    out = ["## Verdicts (S3-N (b))", "",
           "### Primary: decision p99, send to reply", "",
           "| case | rounds | verdict | median on (ms) | median base (ms) | median d_r (µs) "
           f"| median q_r | max aa_r (µs) | harness floor (µs) | loop | {GC_BESIDE_TITLES} |",
           "|---|---|---|---|---|---|---|---|---|---|" + "---|" * len(GC_BESIDE)]
    for cell in analysis.cells:
        v = analysis.primary[cell]
        out.append(f"| {cell_name(cell)} | {v.rounds} | {_verdict_text(v, us)} | {ms(median(v.on))} "
                   f"| {ms(median(v.base))} | {us(v.median_d)} | {_q_text(v.median_q)} "
                   f"| {us(v.max_aa)} | {us(analysis.floors[cell])} | {analysis.labels[cell] or 'n/a'} "
                   f"| {_gc_beside(analysis.rounds[cell])} |")
    out += ["", "Bands of the judged primary cases (median p99 d_r):", ""]
    any_band = False
    for cell in analysis.cells:
        v = analysis.primary[cell]
        text = band(v, floor_ok(analysis.floors[cell]))
        if text is None:
            continue
        any_band = True
        line = f"- {cell_name(cell)}: {text} (median d_r {us(v.median_d)} µs, exactly {_ns(v.median_d)} ns)"
        if mostly_service(v.median_d, analysis.service[cell].median_d):
            line += "; mostly service time (median service-p99 d_r " \
                    f"{us(analysis.service[cell].median_d)} µs)"
        out += [line, f"  - {LINE_3651}"]
    if not any_band:
        out.append("- none judged")
    out += ["", "### Secondary (judged, labelled secondary)", "",
            "| case | quantity | rounds | verdict | median on | median base | median d_r | median q_r "
            f"| max aa_r | {GC_BESIDE_TITLES} |",
            "|---|---|---|---|---|---|---|---|---|" + "---|" * len(GC_BESIDE)]
    for cell in analysis.cells:
        for quantity in SECONDARY:
            v = analysis.secondary[(cell, quantity)]
            fmt = us if QUANTITIES[quantity].kind == "latency" else pct
            unit = " (µs)" if fmt is us else ""
            d = fmt(v.median_d) if fmt is us else _beside(v.median_d, EFFECT_SHARE_D, pct)
            out.append(f"| {cell_name(cell)} | {QUANTITIES[quantity].title}{unit} | {v.rounds} "
                       f"| {_verdict_text(v, fmt)} | {fmt(median(v.on))} | {fmt(median(v.base))} "
                       f"| {d} | {_q_text(v.median_q)} | {fmt(v.max_aa)} "
                       f"| {_gc_beside(analysis.rounds[cell])} |")
    out += ["", "### N1, A/A: the two off windows of each round", "",
            "| case | quantity | median aa_r | max aa_r | max aa_r/base_r |", "|---|---|---|---|---|"]
    judged = [(cell_name(c), analysis.primary[c]) for c in analysis.cells]
    judged += [(cell_name(c), analysis.secondary[(c, q)]) for c in analysis.cells for q in SECONDARY]
    judged.append(("P1, " + cell_name(P1_CELL), analysis.p1))
    for name, v in judged:
        fmt = us if QUANTITIES[v.quantity].kind == "latency" else pct
        unit = " (µs)" if fmt is us else ""
        out.append(f"| {name} | {QUANTITIES[v.quantity].title}{unit} | {fmt(v.median_aa)} "
                   f"| {fmt(v.max_aa)} | {_beside(v.max_ratio, QUANTITIES[v.quantity].noise, num(4))} |")
    return out


def _ns(x: Fraction | None) -> str:
    if x is None:
        return "n/a"
    return str(x.numerator) if x.denominator == 1 else _fixed(x, 1)


def _p1_lines(run: Run, analysis: Analysis) -> list[str]:
    v = analysis.p1
    out = ["## P1, a known delay (1 CPU, 16 pods, loop off, 5 ms spin every 50 ms)", "",
           f"- verdict at decision p99 over {v.rounds} complete rounds: {_verdict_text(v, us)}",
           f"- median d_r {us(v.median_d)} µs (exactly {_ns(v.median_d)} ns), median q_r "
           f"{_q_text(v.median_q)}; passes with an effect and median d_r of at least 2 ms",
           f"- P1: **{'pass' if analysis.p1_pass else 'fail'}**"]
    out += _spinner_lines(run)
    for gate in run.checks.gates:
        cr = run.cell_rounds[gate.cell_round]
        d1 = gate_d1(cr) if cr.complete else None
        out.append(f"- gate {gate.cell_round}: {gate.result}, d_1 = (2 p1 - off1 - off2)/2 = "
                   f"{us(None if d1 is None else Fraction(d1, 2))} µs (2 d_1 = {gate.d1_ns} ns in "
                   "checks.txt" + (", recomputed equal)" if d1 is not None else ")"))
    return out


SPIN_BUSY_NS, SPIN_PERIOD_NS, SPIN_FIRST_NS = 5 * MS, 50 * MS, 7_000 * MS


def spin_expected(count_s: int) -> int:
    """The spinner's bursts: one every 50 ms from t0+7.0 s while the start is
    before t0+(7.2+C+0.2) s."""
    stop = COUNT_START_NS + count_s * 1_000_000_000 + 200 * MS
    return -(-(stop - SPIN_FIRST_NS) // SPIN_PERIOD_NS)


def _spinner_lines(run: Run) -> list[str]:
    """P1's spinner per p1 window (recorded only): bursts against the expected
    count, the mean spin per burst, the latest wake-up."""
    ws = sorted((w for w in run.windows.values() if w.case == "p1" and w.arm == "p1"), key=lambda w: w.id)
    out = []
    for w in ws:
        t = w.test
        want = spin_expected(t["count_s"])
        if t["spin_bursts"] < 0:
            out.append(f"- spinner {w.id}: not finished by the deadline + 1 s")
            continue
        per = Fraction(t["spin_ns"], t["spin_bursts"]) if t["spin_bursts"] else None
        duty = t["spin_bursts"] == want and t["spin_ns"] >= want * SPIN_BUSY_NS
        out.append(f"- spinner {w.id}: {t['spin_bursts']} bursts (expected {want}), {ms(per)} ms "
                   f"spun per burst, latest wake-up {ms(t['spin_late_max_ns'])} ms after its start; "
                   f"5 ms every 50 ms as specified: {'yes' if duty else 'no'} (recorded only)")
    return out


def _void_lines(run: Run) -> list[str]:
    out = ["## Voids, stops and re-runs", ""]
    bad = [(i, c) for i, c in sorted(run.checks.windows.items())
           if c.result != "ok" and not i.startswith("selfcheck-")]
    for ident, c in bad:
        out.append(f"- window {ident}: {c.result}: {c.reason}")
    for ident, line in sorted(run.checks.cells.items()):
        if line.result != "ok" and not ident.startswith("selfcheck-"):
            out.append(f"- cell-round {ident}: void (K12x={line.k12x}): {line.reason}")
    for cr in sorted(run.cell_rounds.values(), key=lambda c: c.id):
        if cr.rerun and cr.case != "selfcheck":
            state = "complete, replaces the original" if cr.complete else "not complete"
            out.append(f"- re-run {cr.id}: {state}")
    if len(out) == 2:
        out.append("- none")
    return out


def render_table(run: Run, analysis: Analysis) -> str:
    meta = run.meta
    lines = [f"# M3: routing latency while the metric loop runs ({run.name})", "",
             f"Made by `uv run python -m harness.routeloop table results/scrape/{run.name}` from "
             "raw-test.jsonl, raw-sender.jsonl, raw-runner.jsonl, checks.txt, order.txt, "
             "stamps/ and meta.txt. docs/design.md, section 5.18.", ""]
    if run.smoke:
        lines += ["**A smoke run: not a result.**", ""]
    lines += [f"- {key}: {meta[key]}" for key in HEADER_KEYS if key in meta]
    klogs = sorted({w.test["klog"] for w in run.windows.values() if w.case != "selfcheck"})
    lines += [f"- klog of the windows (raw-test.jsonl): {', '.join(klogs) or 'n/a'}", ""]
    lines += _verdict_lines(analysis) + [""]
    lines += _p1_lines(run, analysis) + [""]
    plus, minus, ties, p = analysis.position
    lines += ["## Position check (reported, not a gate)", "",
              f"- decision p99, first off window against the last, over "
              f"{plus + minus + ties} complete main cell-rounds: first higher {plus}, "
              f"last higher {minus}, ties {ties} (dropped); two-sided sign test "
              f"p = {p} = {_fixed(p, 4)}", ""]
    rows = _rows_by_arm(run, analysis)
    lines += ["## Decisions, send to reply, per window: median (lowest to highest) over the "
              "arm's windows in complete rounds", ""]
    lines += _figure_table(rows, DECISION_COLUMNS, _p999_cell, ("p99.9 (ms), n >= 20,000",))
    lines += ["", "## Decisions pooled over the arm's windows in complete rounds (descriptive)", ""]
    lines += _figure_table(rows, (), _pooled, ("n", "p99.9 (ms)", "max (ms)"))
    lines += ["", "## No-op messages (reported, not judged)", ""]
    lines += _figure_table(rows, NOOP_COLUMNS, lambda ws: _p999_cell(ws, "noop"), ("p99.9 (ms), n >= 20,000",))
    lines += ["", "## Parts at p99, decisions (median over windows of each window's p99)", ""]
    lines += _parts_table(rows, "dec")
    lines += ["", "## Parts at p99, no-op messages", ""]
    lines += _parts_table(rows, "noop")
    lines += ["", "## GC by arm (CPU classes are as of the last completed GC before each read)", ""]
    lines += _figure_table(rows, GC_COLUMNS)
    lines += ["", "## The loop (share of target, label) and record ages", ""]
    lines += _figure_table(rows, LOOP_COLUMNS)
    lines += [""]
    for cell in analysis.cells:
        label, m2 = analysis.labels[cell], M2_LABELS.get(cell)
        note = "" if m2 is None or label is None or label == m2 else f"; differs from M2's ({m2})"
        lines.append(f"- {cell_name(cell)}: {label or 'n/a'} (M2: {m2 or 'n/a'}){note}")
    lines += ["", "## CPU and throttling", ""]
    lines += _figure_table(rows, CPU_COLUMNS)
    lines += ["", "## Redis by arm", ""]
    lines += _figure_table(rows, REDIS_COLUMNS)
    lines += ["", "## Rejections and the log", ""]
    lines += _figure_table(rows, LOG_COLUMNS, lambda ws: [", ".join(sorted({w.test["klog"] for w in ws})) or "n/a"],
                           ("klog",))
    lines += ["", "## Machine: CPU 0, other load on CPUs 1-3, page cache", ""]
    lines += _figure_table(rows, MACHINE_COLUMNS)
    lines += ["", "## Sender", ""]
    lines += _figure_table(rows, SENDER_COLUMNS)
    outside = [w for w in run.windows.values() if w.case != "selfcheck"]
    lines += ["", "## Runner read blocks (recorded only)", "",
              f"- block A outside [7.0, 7.2] s: {sum(1 for w in outside if not w.runner['band_a_ok'])} "
              f"of {len(outside)} windows; block B outside its band: "
              f"{sum(1 for w in outside if not w.runner['band_b_ok'])} of {len(outside)}", ""]
    lines += _void_lines(run)
    lines += ["", "Notes:",
              "- L = t_ack - t_send on the sender's clock; nearest-rank percentiles per window; "
              "p99.9 per window only where every window has n >= 20,000.",
              "- Medians over an even number of windows (the off arm: 10) are the mean of the "
              "two middle values; S3-N's medians are over 5 rounds.",
              "- Self-check windows are kept out of every table.",
              "- GC: the harness adds about one small allocation per message (its go statement, as "
              "grpc-go's per stream; RF_GO_ALLOCS of TestRFRouteLoopHelpers), the same in both arms; "
              "its own live bytes (prompt pool, stamps, buffers) are in the GC table."]
    return "\n".join(lines) + "\n"


# --- upstream.md ----------------------------------------------------------------------

def _meta_first(meta: dict[str, str], key: str, default: str = "unknown") -> str:
    value = meta.get(key, "")
    return value.split(",", 1)[0].strip() or default


def preface(run: Run, analysis: Analysis) -> list[str]:
    """5.18's fixed preface, with the run's commit, machine, Go and Redis delay."""
    meta = run.meta
    commit = _meta_first(meta, "aibrix")[:8]
    machine = _meta_first(meta, "gce")
    go = re.search(r"go\d+\.\d+(\.\d+)?", meta.get("go", ""))
    redis = {}
    for arm in ("on", "off"):
        ws = [w for cell in analysis.cells for cr in analysis.rounds[cell]
              for w in ([cr.on] if arm == "on" else list(cr.offs))]
        redis[arm] = median(w.runner["redis_run_delay_ns"] for w in ws)
    return [
        "## Preface", "",
        "- In process: the gateway's `validateModelAvailability` then `selectTargetPod`, wired "
        "as `main` does, with the post-route update; strategy `prefix-cache` (blended to "
        "`prefix-cache:5,load-balance:4`).",
        "- Loop off by closing the pods' ports, so its scrapes fail and back off.",
        "- Redis on loopback, sharing CPU 0 with the fake engines; its run delay per window, "
        f"median: {ms(redis['on'])} ms with the loop on, {ms(redis['off'])} ms off. Nothing "
        "here separates the loop's in-process work from the fake engine's and loopback's extra "
        "work on CPU 0.",
        "- Pod blacklist and load-balance capacity warm-up off.",
        "- klog as shipped, to a file on tmpfs, not a container's pipe.",
        "- Open loop, Poisson, 16 decisions a second per pod, timed from send to reply.",
        "- 5 rounds of 40 s windows, two with the loop off and one with it on, in shuffled order.",
        f"- AIBrix `{commit}`, {machine}, {go.group(0) if go else 'go unknown'}, upstream's "
        "sample metrics payload uncompressed.",
        "- A 1-CPU (2-CPU) quota; GOMAXPROCS from automaxprocs.",
        "- A lower bound: without headers, request counting, Envoy or streaming.",
    ]


def _case_figures(analysis: Analysis, cell) -> dict[str, str]:
    v = analysis.primary[cell]
    rounds = analysis.rounds[cell]
    noop_on = median(cr.on.noop.p99 for cr in rounds)
    noop_off = median((cr.offs[0].noop.p99 + cr.offs[1].noop.p99) / Fraction(2) for cr in rounds)
    shares = [Fraction(cr.on.test["of_target"]) for cr in rounds]
    return {"pods": str(cell[1]), "cpus": str(cell[0]), "on": ms(median(v.on)),
            "off": ms(median(v.base)), "d": ms(v.median_d), "q": num(3)(v.median_q),
            "rounds": str(v.rounds), "noop_on": ms(noop_on), "noop_off": ms(noop_off),
            "target": f"{pct(min(shares))} to {pct(max(shares))}" if shares else "n/a"}


def outcome_text(run: Run, analysis: Analysis) -> list[str]:
    out = []
    not_judged = [cell_name(c) for c in analysis.cells if analysis.primary[c].status == NOT_JUDGED]
    for outcome, cell in analysis.outcomes:
        if outcome == "O5":
            why = []
            if not analysis.p1_pass:
                why.append(f"P1 did not pass ({_verdict_text(analysis.p1, us)}; median d_r "
                           f"{us(analysis.p1.median_d)} µs)")
            if all(v.status == NOT_JUDGED for v in analysis.primary.values()):
                why.append("no primary case was judged")
            out += ["## O5: nothing is posted", "", f"Why: {'; '.join(why)}. WORKLOG.md records it."]
        elif outcome in ("O1", "O2"):
            f = _case_figures(analysis, cell)
            cpu = f"{f['cpus']}-CPU"
            if outcome == "O1":
                out += [f"## O1: effect where the loop does not keep up ({cell_name(cell)})", "",
                        f"With the loop scraping {f['pods']} pods under a {cpu} quota, routing "
                        f"decisions had p99 at least {f['on']} ms against {f['off']} ms with its "
                        f"scrapes failing (the pods' ports closed) ({f['rounds']} rounds, median of "
                        f"the per-round differences {f['d']} ms, median ratio {f['q']}); each "
                        f"ext_proc message waited {f['noop_on']} ms at p99 against {f['noop_off']} "
                        "ms (reported, not judged). The proposed changes in #3818 would raise "
                        "scrapes a second and lower record age in this cell, not this latency: "
                        "here the lever is the CPU limit or the refresh interval (#2569)."]
            else:
                keeps = "keeps up" if analysis.labels[cell] == KEEPS else "partly keeps up"
                out += [f"## O2: effect where the loop {keeps} ({cell_name(cell)})", "",
                        f"With the loop scraping {f['pods']} pods under a {cpu} quota, where it "
                        f"{keeps} "
                        f"(the loop-on windows reached {f['target']} of the target), routing "
                        f"decisions had p99 {f['on']} ms against {f['off']} ms with its scrapes "
                        f"failing (the pods' ports closed) ({f['rounds']} rounds, median of the "
                        f"per-round differences {f['d']} ms, median ratio {f['q']}); each ext_proc "
                        f"message waited {f['noop_on']} ms at p99 against {f['noop_off']} ms "
                        "(reported, not judged)."]
            out.append("")
        elif outcome == "O3":
            judged = [c for c in analysis.cells if analysis.primary[c].status != NOT_JUDGED]
            figures = "; ".join(
                f"{cell_name(c)}: p99 {_case_figures(analysis, c)['on']} ms with the loop on, "
                f"{_case_figures(analysis, c)['off']} ms off" for c in judged)
            max_d = max(analysis.primary[c].max_d for c in judged)
            waits = "; ".join(
                f"{cell_name(c)}: {_case_figures(analysis, c)['noop_on']} ms on, "
                f"{_case_figures(analysis, c)['noop_off']} ms off" for c in judged)
            out += ["## O3: no effect resolved", "",
                    "Within the hops M3 times, we found no difference in routing latency beyond "
                    f"the noise between two loop-off windows: {figures}, at most {ms(max_d)} ms "
                    f"higher in any round. Per-message wait at p99: {waits} (reported, not judged)."]
            # Two cases the sentence above does not fit (5.18, O3, decided on 2026-12-10):
            # the draft is then not used as it stands.
            for c in judged:
                if analysis.primary[c].reasons == ["median q_r under 1.10"]:
                    out += ["", f"Check the wording before use: in {cell_name(c)}, on was above both "
                            "off windows in every round and the median d_r above max aa_r; only the "
                            "median ratio was under 1.10. The sentence above does not describe "
                            "this cell; word it by hand."]
            if max_d <= 0:
                out += ["", f"Check the wording before use: the largest d_r over the judged cells "
                        f"is {ms(max_d)} ms, so \"at most {ms(max_d)} ms higher\" is not a positive "
                        "difference."]
        elif outcome == "O4":
            found = [(c, q) for (c, q), v in analysis.secondary.items() if v.status == EFFECT]
            items = []
            for c, q in found:
                v = analysis.secondary[(c, q)]
                fmt = (lambda x: ms(x) + " ms") if QUANTITIES[q].kind == "latency" else pct
                items.append(f"{cell_name(c)}, {QUANTITIES[q].title}: {fmt(median(v.on))} with the "
                             f"loop on against {fmt(median(v.base))} off (median d_r {fmt(v.median_d)})")
            out += ["## O4: an effect only in a secondary quantity", "",
                    "; ".join(items) + ". Unexplained unless parts, throttling or GC show a cause "
                    "(table.md); the no-op wait is reported, not judged."]
        if outcome in ("O3", "O4") and not_judged:
            out += ["", f"Primary cases not judged: {', '.join(not_judged)}."]
    return out


def render_upstream(run: Run, analysis: Analysis) -> str:
    names = ", ".join(o if c is None else f"{o} ({cell_name(c)})" for o, c in analysis.outcomes)
    lines = [f"# M3: what would go upstream ({run.name})", "",
             f"Made by `uv run python -m harness.routeloop table results/scrape/{run.name}`. "
             "Drafts only; docs/design.md, section 5.18. Numbers are from table.md.", ""]
    if run.smoke:
        lines += ["**A smoke run: not a result.**", ""]
    lines += [f"Outcome: {names}", ""]
    if analysis.outcomes[0][0] != "O5":
        lines += preface(run, analysis) + [""]
    lines += outcome_text(run, analysis)
    return "\n".join(lines) + "\n"


def table(run_dir: Path) -> Path:
    """Writes table.md and upstream.md into run_dir; returns table.md's path."""
    run_dir = Path(run_dir)
    run = load(run_dir)
    analysis = analyse(run)
    out = run_dir / "table.md"
    out.write_text(render_table(run, analysis))
    (run_dir / "upstream.md").write_text(render_upstream(run, analysis))
    return out


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "table":
        print(table(Path(argv[1])).name)
        return 0
    if len(argv) == 3 and argv[0] == "order" and argv[1] == "--seed" and argv[2].isdigit():
        sys.stdout.write(order_text(int(argv[2])))
        return 0
    print("usage:\n" + USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
