"""Shares and tables for M1, one scrape of the gateway's metric worker
(docs/design.md, section 5.17).

The run directories come from bench/run-scrape-bench.sh on the rented machine
(raw.txt, floor.txt, cpu.pprof, mem.pprof, meta.txt, ...). On the laptop,
harness/scrapeimport.py adds pprof's own reports (cpu.focus.txt,
mem.focus.txt, ...) and benchstat's output, and then calls the two functions
here:

- `write_shares(run)` reads the run's two profiles and writes `shares.json`:
  for each function group that section 5.17 fixes, its share of the CPU
  samples and of the allocated bytes that lie under the focus
  `cache.(*Store).worker`. It writes `shares.json` only when every check
  passed; `shares-check.txt` is always written. Exit status 3: fewer than
  MIN_FOCUS_SAMPLES CPU samples under the focus, or our count differs from
  pprof's in `floor.txt`. Exit status 4: our shares disagree with pprof's
  focus reports, or a report has another focus, or the samples that may have
  lost the worker's frame to the profiler's depth limit weigh more than one
  thousandth of the focus (see "Cut stacks" below).
- `table(dirs, roles=None)` returns the markdown table over exactly the run
  directories it is given. Each heading names the run's role: by default the
  `role:` line of its meta.txt (`base` or `head`, which the runner writes for
  a pull request, docs/design.md 5.19), else `pin` or `main` from its commit.
- `pr_table(dirs)` returns a pull request's table (docs/design.md 5.19,
  P1-D): for each run its heading with its role, its meta.txt lines and its
  table of medians, printed by the same code as in `table`, and nothing of
  the shares. A pull request's import makes no shares.json: its head need not
  call the functions the groups name. A run with a second benchmark
  (docs/design.md 5.23, P3-B (b); `raw-<name>.txt` in both run directories)
  adds a second part (`second_part`): each sub-benchmark's base against its
  head from `m1-compare-<name>.csv` beside the run directories, each further
  metric it reports (a `b.ReportMetric` unit beside time, bytes and
  allocations: compared as these if its unit ends in `/op`, else its one
  value, which must be the same in every result at both commits), and, for a
  benchmark that SECOND_BENCHMARKS describes, each sub-benchmark's time at
  the head less its reference's, also times the builds of a scrape. A run
  with a benchmark at the head only (docs/design.md 5.24, P4-E; its
  `head benchmark:` line in the head's meta.txt and `raw-<name>.txt` in the
  head's run directory) adds a third part (`head_part`): each metric it
  reports, its median, lowest and highest over the head's results.

How a share is counted. A Go profile is a gzipped protocol buffer
(`perftools.profiles.Profile`). Each sample holds a stack of locations, leaf
first, and one value per sample type: for a CPU profile `samples` (a count)
and `cpu` (nanoseconds); for a heap profile `alloc_objects`, `alloc_space`
(bytes), `inuse_objects` and `inuse_space`. A location holds one line per
function: more than one when functions were inlined into it. So the functions
on a sample's stack are the functions of every line of every location.

- A sample lies under the focus if any function on its stack matches FOCUS,
  as `go tool pprof -focus` decides.
- A sample belongs to a group if a function on its stack matches one of the
  group's patterns and none matches the group's exclusions. A sample counts
  once per group however often the group's functions appear in its stack: the
  same rule as pprof's cumulative column.
- A group's share is the sum of the values of its samples under the focus,
  divided by the sum over all samples under the focus (pprof's
  `-relative_percentages`). The table's "all" columns divide by every
  sample instead.
- "rest" is every sample under the focus that is in no other group. A sample
  in two groups is counted in both; their value is reported as the overlap.
- Under each run's group table, the table also gives single functions
  (FUNCTIONS) by the same rule, a sample counting once per function, and the
  union of the five the proposed changes act on (PROPOSED), a sample counting
  once however many of them it lies under (`function_counts`). No threshold
  is judged on these rows.

The rules of amendment E2, item 4 (docs/design.md 5.17), confirmed 2026-12-09:

- Exact arithmetic. Every share that is printed or judged is computed from
  integer counts (CPU samples, allocated bytes) as a `fractions.Fraction`,
  never as a float. `share(k, n)` makes it; `pct_text` prints it; `reaches`
  judges it. All three go through one function, `tenths`, so a verdict can
  never disagree with the one-decimal figure printed beside it. The tie rule
  (half up) is written in `tenths`' docstring. M4 (harness/scrapechange.py)
  imports the same functions.
- An item (1, 2 or 4) is listed when it reaches ITEM_THRESHOLD on the CPU
  samples or on the allocated bytes. "Together" is the share of the samples
  that lie under any listed item (the union; a sample counts once), counted
  separately in the CPU profile and in the bytes profile; it reaches
  TOGETHER_THRESHOLD when either does.
- Item 3's estimate is not a set of samples, so M4 adds it to "together"
  only if no sample lies both under parseFamilies and under a listed item's
  functions. `write_shares` counts such samples (`parsing_and_listed` in
  shares.json) and M4 stops if the count is not zero.
- The upstream check prints upstream's numbers beside ours, with no verdict.

shares.json holds only the integer counts (`value`, `focus_total`, `total`),
no percentages: every share is computed from them by `share`, in one way.

Cut stacks (amendment E3, docs/design.md 5.17). go1.22.6 keeps at most
CPU_STACK_LIMIT frames of a CPU sample's stack and MEM_STACK_LIMIT frames of a
heap sample's stack, and drops the rest: the frames nearest the goroutine's
start. A stack cut that way can lose the worker's frame, and the sample then
falls outside the focus without any sign. pprof reads the same cut stacks, so
the cross-check cannot see it. So `write_shares`:

- counts each sample's frames (`stack_depth`) and calls a sample "possibly
  cut" if its depth is at least CPU_CUT_DEPTH (CPU) or MEM_CUT_DEPTH (heap);
- counts only the possibly cut samples that do not show the worker's frame
  (`cut_stacks`). A sample that shows it kept every frame between the worker
  and the leaf, so its groups are complete. c is their value, n the focus's
  total, per profile;
- fails with exit status 4 if 1000 * c > n in either profile; otherwise it
  records the count, c, n and the bound c/n in shares-check.txt and
  shares.json, with the deepest stack of each profile;
- re-judges every verdict with the cut samples added (`case_share`, `robust`,
  `together_if_cut`); the table marks a verdict that changes "not robust to
  cut stacks". The run does not fail for that.

Usage: uv run python -m harness.scrapebench shares <run directory>
       uv run python -m harness.scrapebench table <run directory>...
       uv run python -m harness.scrapebench pr-table <run directory>...
"""

from __future__ import annotations

import csv
import gzip
import json
import math
import re
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import NamedTuple

from harness.fleetbench import Stat, _ci
from harness.pprofscrub import _varint

USAGE = "\n".join(line.strip() for line in __doc__.strip().splitlines()[-3:])

# The two AIBrix commits of S-A (c): the pin and upstream main of 2026-12-09.
PIN = "1d3b1b005a06f3c548f672aee8a400a1054dbc0d"
MAIN = "20865462417ca930ba112fea19ce46ed590b743e"

# The worker's own goroutine (section 5.17, M1; section 5.16, C1). The same
# literal is in bench/run-scrape-bench.sh, which counts the floor with it.
FOCUS = r"/pkg/cache\.\(\*Store\)\.worker$"
# The run stops below this many CPU samples under the focus, so that 5 % of
# them is at least 100 samples.
MIN_FOCUS_SAMPLES = 2000
# S-F (b): 5 % for an item, 20 % for the listed items together. Whole
# percents, so that a threshold is a whole number of tenths of a percent.
ITEM_THRESHOLD = 5
TOGETHER_THRESHOLD = 20

# The most frames go1.22.6 keeps of a sample's stack (read in the go1.22.6
# source, 2026-12-09):
# - CPU profile: maxCPUProfStack = 64 (runtime/cpuprof.go:22), the size of
#   the buffer sigprof fills (runtime/proc.go:5345).
# - Heap profile: maxStack = 32 (runtime/mprof.go:46), the buffer mProf_Malloc
#   fills (runtime/mprof.go:426) and MemProfileRecord.Stack0's size.
CPU_STACK_LIMIT = 64
MEM_STACK_LIMIT = 32
# The depth (stack_depth) from which a sample counts as possibly cut
# (amendment E3).
# - CPU: the limit itself.
# - Heap: the limit less a margin of HEAP_HIDDEN_FRAMES. pprof drops the
#   leading runtime.* frames of a heap stack after the runtime counted them
#   toward the 32 (see stack_depth), so a cut heap stack can show fewer than
#   32 frames. The margin of 5 is an allowance for those hidden frames, not a
#   proof: a cut stack that lost more than 5 hidden frames shows fewer than 27
#   and is not counted.
HEAP_HIDDEN_FRAMES = 5
CPU_CUT_DEPTH = CPU_STACK_LIMIT
MEM_CUT_DEPTH = MEM_STACK_LIMIT - HEAP_HIDDEN_FRAMES
# The tolerance: the run stops (exit 4) if the possibly cut samples outside
# the focus weigh more than 1 / CUT_TOLERANCE of the focus's total, that is if
# CUT_TOLERANCE * c > n. One thousandth is a tenth of a percentage point, the
# table's resolution.
CUT_TOLERANCE = 1000

# The two ways of re-judging a verdict with the possibly cut samples (value c)
# added (amendment E3). A share k/n of the focus becomes:
# - ITEM_AND_FOCUS: (k + c) / (n + c), if the cut samples were the worker's
#   and lay under the group;
# - FOCUS_ONLY: k / (n + c), if they were the worker's and lay under no group.
# Any other split (a part d <= c of them the worker's, a part of that under
# the group) gives a share between these two, so a verdict that comes out the
# same in both cases (and plain) comes out the same in every case.
PLAIN = "plain"
ITEM_AND_FOCUS = "item_and_focus"
FOCUS_ONLY = "focus_only"
CUT_CASES = (ITEM_AND_FOCUS, FOCUS_ONLY)
NOT_ROBUST = "not robust to cut stacks"

_M = r"/pkg/metrics\."


# --- Exact shares and the threshold rule (amendment E2, item 4) -------------

def share(k: int, n: int) -> Fraction:
    """k out of n as an exact fraction of 1 (not of 100): for example the CPU
    samples of a group out of the CPU samples under the focus. Both must be
    integers, the counts a profile holds. n == 0 gives 0 (an empty profile has
    no share to report)."""
    # bool is a subclass of int in Python; it is not a count.
    for x in (k, n):
        if not isinstance(x, int) or isinstance(x, bool):
            raise TypeError(f"share() needs integer counts, got {x!r}")
    if k < 0 or n < 0:
        raise ValueError(f"share() needs counts of zero or more, got {k} and {n}")
    return Fraction(k, n) if n else Fraction(0)


def tenths(x: Fraction) -> int:
    """The share x (an exact fraction of 1) in percent, rounded to one
    decimal, as a whole number of tenths of a percent:

        tenths = floor(1000 * x + 1/2)

    Tie rule: half up. A share exactly halfway between two printed values is
    printed as the higher one: 4.95 % is printed 5.0, 4.85 % is printed 4.9.
    Below halfway goes down (4.9499... % is printed 4.9).

    This is the only place a share is rounded. pct_text prints its result and
    reaches compares its result, so the verdict and the printed figure always
    agree. A float is refused: a float like 0.0495 is not exactly 0.0495, and
    the rounding of a tie would then depend on its binary error."""
    if isinstance(x, bool) or not isinstance(x, (Fraction, int)):
        raise TypeError(f"tenths() needs an exact Fraction, got {x!r}")
    if x < 0:
        raise ValueError(f"a share cannot be negative: {x}")
    return math.floor(1000 * Fraction(x) + Fraction(1, 2))


def pct_text(x: Fraction) -> str:
    """A share as the tables print it: percent with one decimal, without the
    % sign. 0.0495 (exactly) -> "5.0"."""
    t = tenths(x)
    return f"{t // 10}.{t % 10}"


def reaches(x: Fraction, threshold: int) -> bool:
    """Whether the share x reaches a threshold given in percent: true if and
    only if the printed figure, pct_text(x), is at least the threshold.
    reaches(share(495, 10000), 5) is true (printed 5.0);
    reaches(share(4949, 100000), 5) is false (printed 4.9)."""
    return tenths(x) >= 10 * threshold


def exceeds(x: Fraction, limit: int) -> bool:
    """Whether the share x is more than a limit given in percent, judged on
    the printed figure as reaches() is: true if and only if pct_text(x) is
    greater than the limit. 10.04 % is printed 10.0 and does not exceed 10."""
    return tenths(x) > 10 * limit


@dataclass(frozen=True)
class Group:
    key: str
    label: str
    patterns: tuple[str, ...]
    excludes: tuple[str, ...] = ()


# The function groups of section 5.17, fixed before the run. Patterns are
# regular expressions searched in pprof's full function names, for example
# `github.com/vllm-project/aibrix/pkg/metrics.(*HistogramMetricValue).GetPercentile`.
GROUPS = (
    Group("item1", "item 1: bucket bounds as text (GetHistogramValue, GetPercentile, histogramCollector.Set)",
          (_M + r"GetHistogramValue$",
           _M + r"\(\*HistogramMetricValue\)\.GetPercentile$",
           _M + r"\(\*histogramCollector\)\.Set$")),
    Group("item2", "item 2: label sets (buildMetricLabels, orderedGaugeLabelValues)",
          (_M + r"buildMetricLabels$",
           _M + r"orderedGaugeLabelValues$")),
    Group("parsing", "parsing, item 3 (parseFamilies)",
          (_M + r"parseFamilies$",)),
    Group("item4", "item 4: engine merge (mergeEngineSeries)",
          (_M + r"mergeEngineSeries$",)),
    Group("fetch", "the fetch (fetchMetricsFromURL less parseFamilies and the two merges)",
          (_M + r"\(\*EngineMetricsFetcher\)\.fetchMetricsFromURL$",),
          (_M + r"parseFamilies$", _M + r"mergeEngineSeries$", _M + r"mergeSGLangDPSeries$")),
)
REST = "rest"
REST_LABEL = "the rest of the worker"
# The items that can be listed from M1 alone; item 3 waits for M4.
ITEMS = ("item1", "item2", "item4")
ITEM_NAMES = {"item1": "item 1", "item2": "item 2", "item4": "item 4"}

# The eight functions the groups name. pprof's focus reports must list each.
GROUP_FUNCTIONS = tuple(p for g in GROUPS for p in g.patterns)
# Single functions whose share is checked against pprof's own cumulative
# column: the eight, and the second merge, which is in the rest.
CROSS_CHECK = GROUP_FUNCTIONS + (_M + r"mergeSGLangDPSeries$",)

# Single functions with a row of their own under each run's group table:
# (name as the table prints it, pattern). The patterns are the groups' own,
# so each row is the same count that cross_check compares with pprof's cum%.
FUNCTIONS = (
    ("GetPercentile", _M + r"\(\*HistogramMetricValue\)\.GetPercentile$"),
    ("histogramCollector.Set", _M + r"\(\*histogramCollector\)\.Set$"),
    ("buildMetricLabels", _M + r"buildMetricLabels$"),
    ("orderedGaugeLabelValues", _M + r"orderedGaugeLabelValues$"),
    ("mergeEngineSeries", _M + r"mergeEngineSeries$"),
    ("GetHistogramValue", _M + r"GetHistogramValue$"),
)
# The five functions the proposed changes act on. GetHistogramValue has a row
# but is not one of them. Their union is the samples under any of the five.
PROPOSED = ("GetPercentile", "histogramCollector.Set", "buildMetricLabels",
            "orderedGaugeLabelValues", "mergeEngineSeries")


# --- Reading a profile ------------------------------------------------------

def _fields(buf: bytes):
    """(field number, wire type, value) for each field of a protobuf message:
    an int for varints and fixed-width fields, bytes for length-delimited ones."""
    i = 0
    while i < len(buf):
        key, i = _varint(buf, i)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, i = _varint(buf, i)
        elif wire == 1:
            value, i = int.from_bytes(buf[i:i + 8], "little"), i + 8
        elif wire == 5:
            value, i = int.from_bytes(buf[i:i + 4], "little"), i + 4
        elif wire == 2:
            n, i = _varint(buf, i)
            value, i = buf[i:i + n], i + n
        else:
            raise ValueError(f"unsupported wire type {wire}")
        yield number, wire, value


def _ints(wire: int, value) -> list[int]:
    """A repeated integer field, packed (wire type 2) or not (wire type 0)."""
    if wire == 0:
        return [value]
    out, i = [], 0
    while i < len(value):
        v, i = _varint(value, i)
        out.append(v)
    return out


class Sample(NamedTuple):
    """One sample of a profile."""
    names: frozenset[str]       # the functions on its stack (each once)
    values: tuple[int, ...]     # one value per sample type
    depth: int                  # its number of frames, as the runtime counts them (stack_depth)
    stack: tuple[str, ...]      # the function of each frame, leaf first (for shares-check.txt)


@dataclass
class Profile:
    sample_types: list[str]                                    # e.g. ["samples", "cpu"]
    samples: list[Sample] = field(default_factory=list)

    def index(self, sample_type: str) -> int:
        return self.sample_types.index(sample_type)


def stack_depth(lines_per_location: list[int]) -> int:
    """A sample's depth: its number of frames as go1.22.6 counts them against
    CPU_STACK_LIMIT and MEM_STACK_LIMIT, given the number of lines of each of
    its locations.

    The runtime counts frames with inlined calls expanded, not locations. Its
    traceback (tracebackPCs, runtime/traceback.go:619) writes one PC for every
    frame, an inlined call included, and stops when the buffer is full.
    runtime/pprof then puts the PCs of one real call and the calls inlined
    into it into one location, with one line per PC (appendLocsForStack and
    emitLocation, runtime/pprof/proto.go:403 and 582). So the PCs the runtime
    kept are the lines, summed over the locations: a location with three lines
    took three of the 64 or 32 places.

    - A location without lines (Go's profiles have none) is counted as 1: it
      stood for at least one PC.
    - runtime.goexit, the last PC of a complete goroutine stack, gets no
      location (allFrames, runtime/pprof/proto.go:216). A complete stack of
      exactly limit - 1 frames plus goexit therefore shows limit - 1.
    - A cut stack can show more lines than the limit: pprof re-adds the inlined
      callers of the last PC kept (runtime_expandFinalInlineFrame,
      runtime/symtab.go:192). So the test is depth >= a cut depth, not ==.
    - A complete stack of exactly `limit` frames without goexit (possible on a
      system stack) also reaches the limit and counts as possibly cut: it
      cannot be told apart.

    The gap (heap profile only): pprof drops the leading runtime.* frames of
    each heap stack before writing it (writeHeapProto's hideRuntime,
    runtime/pprof/protomem.go), for example runtime.mapassign under a map
    insert. The runtime counted those frames toward the 32, so a heap stack
    cut with h such frames shows 32 - h lines. Nothing in the profile says how
    many were dropped. MEM_CUT_DEPTH (27) allows for h up to
    HEAP_HIDDEN_FRAMES (5); a cut heap stack with more hidden frames is not
    seen."""
    return sum(max(1, n) for n in lines_per_location)


def parse_profile(data: bytes) -> Profile:
    """The sample types, and for each sample its set of function names, its
    values, its depth and its stack."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    strings: list[str] = []
    type_refs: list[int] = []
    raw_samples: list[tuple[list[int], list[int]]] = []
    # location id -> the function id of each of its lines, innermost first;
    # 0 for a line that names no function.
    locations: dict[int, list[int]] = {}
    functions: dict[int, int] = {}         # function id -> name's string index
    for number, wire, value in _fields(data):
        if number == 1:  # sample_type
            type_refs.append(next(v for n, _, v in _fields(value) if n == 1))
        elif number == 2:  # sample
            locs, vals = [], []
            for n, w, v in _fields(value):
                if n == 1:
                    locs += _ints(w, v)
                elif n == 2:
                    vals += _ints(w, v)
            raw_samples.append((locs, vals))
        elif number == 4:  # location
            loc_id, funcs = 0, []
            for n, _, v in _fields(value):
                if n == 1:
                    loc_id = v
                elif n == 4:  # line: one per frame, so its count is the depth
                    funcs.append(next((fv for fn, _, fv in _fields(v) if fn == 1), 0))
            locations[loc_id] = funcs
        elif number == 5:  # function
            fn_id = name = 0
            for n, _, v in _fields(value):
                if n == 1:
                    fn_id = v
                elif n == 2:
                    name = v
            functions[fn_id] = name
        elif number == 6:  # string_table
            strings.append(value.decode("utf-8"))
    profile = Profile([strings[i] for i in type_refs])
    for locs, vals in raw_samples:
        # The function of every line of every location, leaf first.
        stack = tuple(strings[functions[f]] for loc in locs for f in locations[loc] if f)
        depth = stack_depth([len(locations[loc]) for loc in locs])
        profile.samples.append(Sample(frozenset(stack), tuple(vals), depth, stack))
    return profile


# --- Shares -----------------------------------------------------------------

def _any(patterns, names: frozenset[str]) -> bool:
    return any(re.search(p, n) for p in patterns for n in names)


def in_group(group: Group, names: frozenset[str]) -> bool:
    return _any(group.patterns, names) and not _any(group.excludes, names)


def _pct(value: float, of: float) -> float:
    """value / of in percent, as a float: only for function_pct, whose result
    is compared with pprof's two-decimal cum% (cross_check). No share that is
    printed or judged comes from here."""
    return 100.0 * value / of if of else 0.0


def _under_focus(profile: Profile, sample_type: str, focus: str = FOCUS) -> list[tuple[frozenset[str], int]]:
    """(function names, value) of each sample under the focus."""
    k = profile.index(sample_type)
    return [(s.names, s.values[k]) for s in profile.samples if _any((focus,), s.names)]


def shares(profile: Profile, sample_type: str, focus: str = FOCUS, groups=GROUPS) -> dict:
    """For one sample type, as integer counts: the profile's total, the
    focus's total, each group's value under the focus, and the overlap (the
    value of the samples in more than one group). A share is made from these
    by share(), for example share(groups[key]["value"], focus_total)."""
    k = profile.index(sample_type)
    total = sum(s.values[k] for s in profile.samples)
    under = _under_focus(profile, sample_type, focus)
    focus_total = sum(v for _, v in under)
    values = {g.key: 0 for g in groups}
    values[REST] = 0
    overlap = 0
    for names, v in under:
        member = [g.key for g in groups if in_group(g, names)]
        for key in member:
            values[key] += v
        if not member:
            values[REST] += v
        if len(member) > 1:
            overlap += v
    return {
        "sample_type": sample_type,
        "total": total,
        "focus_total": focus_total,
        "groups": {key: {"value": v} for key, v in values.items()},
        "overlap": {"value": overlap},
    }


def group_share(result: dict, key: str) -> Fraction:
    """A group's exact share of the focus, from one result of shares(): the
    group's integer value over the focus's integer total."""
    return share(result["groups"][key]["value"], result["focus_total"])


def case_share(k: int, n: int, c: int, case: str) -> Fraction:
    """A share k/n of the focus as it would be if the c possibly cut samples
    outside the focus had been the worker's (amendment E3):

    - PLAIN: k / n, as measured (c is not used);
    - ITEM_AND_FOCUS: (k + c) / (n + c), the cut samples under this group too;
    - FOCUS_ONLY: k / (n + c), the cut samples under no group.

    These are the highest and the lowest the share can be (see CUT_CASES).
    Neither moves k/n by more than c/n: the first by (n - k)c / (n(n + c)),
    the second by kc / (n(n + c)), and both k and n - k are at most n."""
    if case == PLAIN:
        return share(k, n)
    if case == ITEM_AND_FOCUS:
        return share(k + c, n + c)
    if case == FOCUS_ONLY:
        return share(k, n + c)
    raise ValueError(f"unknown case {case!r}")


def robust(k: int, n: int, c: int, threshold: int) -> bool:
    """Whether the verdict "k/n reaches the threshold" is the same in both
    cut cases as it is plain. reaches() is monotone in the share and every
    possible share lies between the two cases' shares, so if both agree with
    the plain verdict, no split of the cut samples could change it."""
    plain = reaches(share(k, n), threshold)
    return all(reaches(case_share(k, n, c, case), threshold) == plain for case in CUT_CASES)


def _cut_value(cut: dict | None, measure: str) -> int:
    """c for one measure ("cpu" or "alloc_space") from a cut dict of
    write_shares (each measure's cut_stacks() result), or 0 without one."""
    return cut[measure]["value"] if cut else 0


def listed_items(cpu: dict, mem: dict, cut: dict | None = None, case: str = PLAIN) -> list[str]:
    """Items 1, 2 and 4 that reach ITEM_THRESHOLD of the worker's CPU samples
    or of its allocated bytes, given the two results of shares(). An item
    listed by one measure alone is listed (S-F's "or").

    With `cut` ({"cpu": ..., "alloc_space": ...}, each a cut_stacks() result)
    and a case of CUT_CASES, the items that would be listed in that case
    (amendment E3): every item's share is moved as case_share says, in both
    profiles. Under ITEM_AND_FOCUS the list can only grow, under FOCUS_ONLY it
    can only shrink."""
    c_cpu, c_mem = _cut_value(cut, "cpu"), _cut_value(cut, "alloc_space")
    out = []
    for key in ITEMS:
        on_cpu = case_share(cpu["groups"][key]["value"], cpu["focus_total"], c_cpu, case)
        on_mem = case_share(mem["groups"][key]["value"], mem["focus_total"], c_mem, case)
        if reaches(on_cpu, ITEM_THRESHOLD) or reaches(on_mem, ITEM_THRESHOLD):
            out.append(key)
    return out


def union(profile: Profile, sample_type: str, keys, focus: str = FOCUS, groups=GROUPS) -> dict:
    """The samples in any of the groups named by `keys`: their value and the
    focus's total, as integer counts. A sample in two of the groups counts
    once."""
    chosen = [g for g in groups if g.key in keys]
    under = _under_focus(profile, sample_type, focus)
    focus_total = sum(v for _, v in under)
    value = sum(v for names, v in under if any(in_group(g, names) for g in chosen))
    return {"value": value, "focus_total": focus_total}


def together_if_cut(cpu_profile: Profile, mem_profile: Profile, cpu: dict, mem: dict, cut: dict) -> dict:
    """The share of the listed items together (their union) in each cut
    case, as integer counts (amendment E3). For each case of CUT_CASES:

        {"listed": the items listed in that case,
         "cpu": {"value": ..., "focus_total": ...},
         "alloc_space": {"value": ..., "focus_total": ...}}

    Two things move, not one:
    - the listing rule itself: an item near ITEM_THRESHOLD may be listed in
      one case and not in the other (listed_items with the case), and the
      union is taken over the items listed in that case, from the profile;
    - the cut samples: under ITEM_AND_FOCUS they may lie under a listed item,
      so they join the union, once (a union counts a sample once, however
      many items it lies under), but only if some item is listed; under
      FOCUS_ONLY they join the focus only.
    The focus's total grows by c in both cases.

    So ITEM_AND_FOCUS gives the highest "together" any split of the cut
    samples could give (the most items, the most value), FOCUS_ONLY the
    lowest, and the verdict is robust if both agree with the plain one."""
    out = {}
    for case in CUT_CASES:
        listed = listed_items(cpu, mem, cut, case)
        entry: dict = {"listed": listed}
        for measure, profile, sample_type in (("cpu", cpu_profile, "samples"),
                                              ("alloc_space", mem_profile, "alloc_space")):
            u = union(profile, sample_type, listed)
            c = _cut_value(cut, measure)
            added = c if (case == ITEM_AND_FOCUS and listed) else 0
            entry[measure] = {"value": u["value"] + added, "focus_total": u["focus_total"] + c}
        out[case] = entry
    return out


def parsing_and_listed(profile: Profile, sample_type: str, keys, focus: str = FOCUS, groups=GROUPS) -> int:
    """The value of the samples under the focus that lie both under
    parseFamilies (the "parsing" group) and under one of the listed items'
    groups named by `keys`. M4 adds item 3's estimate to the listed items'
    union only when this is 0 in both profiles: otherwise those samples would
    be counted twice."""
    parsing = next(g for g in groups if g.key == "parsing")
    chosen = [g for g in groups if g.key in keys]
    return sum(v for names, v in _under_focus(profile, sample_type, focus)
               if in_group(parsing, names) and any(in_group(g, names) for g in chosen))


def function_counts(profile: Profile, sample_type: str, focus: str = FOCUS) -> dict:
    """For one sample type, as integer counts: the profile's total, the
    focus's total, the value under the focus of each function of FUNCTIONS,
    and of the union of the PROPOSED functions:

        {"total": ..., "focus_total": ...,
         "functions": {name: value, ...}, "proposed": value}

    A sample counts once for a function however often the function is on its
    stack (recursion, or inlined into more than one frame), as pprof's cum
    column counts it: a sample's functions are a set (Sample.names). A sample
    counts once in "proposed" however many of the five lie on its stack.
    Shares are made from these by share(), as for the groups."""
    k = profile.index(sample_type)
    total = sum(s.values[k] for s in profile.samples)
    under = _under_focus(profile, sample_type, focus)
    patterns = dict(FUNCTIONS)
    values = {name: 0 for name in patterns}
    proposed = 0
    for names, v in under:
        on_stack = [name for name, p in patterns.items() if _any((p,), names)]
        for name in on_stack:
            values[name] += v
        if any(name in PROPOSED for name in on_stack):
            proposed += v
    return {"total": total, "focus_total": sum(v for _, v in under),
            "functions": values, "proposed": proposed}


def function_pct(profile: Profile, sample_type: str, pattern: str, focus: str = FOCUS) -> float | None:
    """One function's cumulative share of the focus, as pprof's cum% under
    -focus with -relative_percentages; None if no sample with a non-zero value
    has it on its stack (pprof skips samples whose value is zero)."""
    under = _under_focus(profile, sample_type, focus)
    focus_total = sum(v for _, v in under)
    hit = [v for names, v in under if v and _any((pattern,), names)]
    if not hit or not focus_total:
        return None
    return _pct(sum(hit), focus_total)


# A row of `pprof -top -cum`: flat, flat%, sum%, cum, cum%, name.
_TOP_ROW = re.compile(r"^\s*\S+\s+[\d.]+%\s+[\d.]+%\s+\S+\s+([\d.]+)%\s+(.+?)\s*$")


def pprof_cum_pct(text: str) -> dict[str, float]:
    """Function name -> cum% from `go tool pprof -top -cum` output. The suffixes
    pprof adds for inlined frames, ` (inline)` and ` (partial-inline)`, are
    dropped."""
    out = {}
    for line in text.splitlines():
        m = _TOP_ROW.match(line)
        if m:
            name = re.sub(r" \((partial-)?inline\)$", "", m.group(2))
            out[name] = float(m.group(1))
    return out


def pprof_focus(text: str) -> str | None:
    """The focus pattern a pprof report was made with (its `focus=` line)."""
    m = re.search(r"^\s*focus=(.*?)\s*$", text, re.M)
    return m.group(1) if m else None


def cross_check(profile: Profile, sample_type: str, pprof_text: str, tolerance: float = 0.011) -> list[str]:
    """Our share of each CROSS_CHECK function against pprof's cum% in its focus
    report, as text lines. A line starting with "MISMATCH" fails the run:

    - the report's focus is not FOCUS, or it lists no function at all;
    - a function is on one side only, or two of pprof's names match a pattern;
    - one of the eight group functions is listed by neither side;
    - the two shares differ by more than the tolerance (pprof prints two
      decimals).

    The report must be made with -nodefraction=0, so that pprof lists every
    function with any sample (otherwise small functions would be "absent")."""
    lines = []
    focus = pprof_focus(pprof_text)
    if focus != FOCUS:
        lines.append(f"MISMATCH {sample_type}: the report's focus is {focus!r}, not {FOCUS!r}")
    theirs = pprof_cum_pct(pprof_text)
    if not theirs:
        lines.append(f"MISMATCH {sample_type}: pprof's report lists no function")
        return lines
    for pattern in CROSS_CHECK:
        names = [n for n in theirs if re.search(pattern, n)]
        ours = function_pct(profile, sample_type, pattern)
        if len(names) > 1:
            lines.append(f"MISMATCH {sample_type} {pattern}: pprof lists {len(names)} matching names")
        elif not names and ours is None:
            if pattern in GROUP_FUNCTIONS:
                lines.append(f"MISMATCH {sample_type} {pattern}: a group function, on no sample's stack")
            else:
                lines.append(f"ok {sample_type} {pattern}: absent from both")
        elif not names:
            lines.append(f"MISMATCH {sample_type} {pattern}: ours {ours:.3f} %, absent from pprof's report")
        elif ours is None:
            lines.append(f"MISMATCH {sample_type} {names[0]}: absent from ours, pprof {theirs[names[0]]:.2f} %")
        else:
            flag = "MISMATCH" if abs(ours - theirs[names[0]]) > tolerance else "ok"
            lines.append(f"{flag} {sample_type} {names[0]}: ours {ours:.3f} %, pprof {theirs[names[0]]:.2f} %")
    return lines


def floor_total(text: str) -> int | None:
    """The `Total samples = N` of floor.txt: go1.22.6's pprof count of the CPU
    samples under the focus (-sample_index=samples -relative_percentages)."""
    m = re.search(r"Total samples = (\d+)\b", text)
    return int(m.group(1)) if m else None


def cut_stacks(profile: Profile, sample_type: str, cut_depth: int, focus: str = FOCUS) -> dict:
    """The possibly cut samples of one profile (amendment E3), as integer
    counts:

    - "count": how many samples have a depth of at least `cut_depth` and do
      not show the focus. Their stacks may have lost the worker's frame.
    - "value": c, the sum of their values (a sample of value 0 is counted in
      "count" but adds nothing).
    - "focus_total": n, the sum of the values of the samples under the focus.
    - "complete_under_focus": how many samples have a depth of at least
      `cut_depth` but show the focus. They are not counted: a stack that shows
      the worker's frame kept every frame between the worker and the leaf (the
      profiler drops the frames nearest the goroutine's start), so the groups
      it lies under are all on it.
    - "cut_depth": the depth used.

    No share of the focus can be off by more than c / n (see case_share)."""
    k = profile.index(sample_type)
    deep = [s for s in profile.samples if s.depth >= cut_depth]
    outside = [s for s in deep if not _any((focus,), s.names)]
    return {
        "cut_depth": cut_depth,
        "count": len(outside),
        "value": sum(s.values[k] for s in outside),
        "focus_total": sum(s.values[k] for s in profile.samples if _any((focus,), s.names)),
        "complete_under_focus": len(deep) - len(outside),
    }


def within_tolerance(cut: dict) -> bool:
    """Whether the cut samples weigh at most one thousandth of the focus:
    CUT_TOLERANCE * c <= n, in integers. 1000 * c == n passes."""
    return CUT_TOLERANCE * cut["value"] <= cut["focus_total"]


def bound_text(c: int, n: int) -> str:
    """The bound c / n in percentage points, to the table's resolution (one
    decimal), rounded UP: ceil(1000 * c / n) tenths. A bound printed lower
    than it is would understate it, so it is not rounded half up as shares
    are (tenths). Within the tolerance it prints 0.0 (c == 0) or 0.1. With no
    focus (n == 0) there is no share to bound: "-" (or "0.0" if c == 0)."""
    if n == 0:
        return "0.0" if c == 0 else "-"
    t = math.ceil(1000 * share(c, n))
    return f"{t // 10}.{t % 10}"


def depth_check(profile: Profile, sample_type: str, cut_depth: int, limit: int, heap: bool,
                focus: str = FOCUS) -> tuple[list[str], dict]:
    """Text lines for shares-check.txt on the cut stacks of one profile, and
    its cut_stacks() result. A line starting with "DEPTH" fails the run
    (exit 4):

    - one line, "ok cut stacks ..." or "DEPTH ...": the possibly cut samples
      outside the focus, their value c, the focus's total n and the bound
      c/n; DEPTH if CUT_TOLERANCE * c > n (within_tolerance), or if the
      profile has no sample;
    - the deep samples that show the worker (not counted), one indented line;
    - the deepest stack, one indented line per frame, leaf first (the first
      such sample if several are equally deep);
    - for the heap profile (`heap`), a note on the frames pprof hides there
      (see stack_depth) and the margin for them.

    `limit` is the runtime's limit (64 or 32), named in the text; `cut_depth`
    is the depth from which a sample counts (64 or 27)."""
    cut = cut_stacks(profile, sample_type, cut_depth, focus)
    if not profile.samples:
        return [f"DEPTH {sample_type}: the profile has no sample"], cut
    c, n = cut["value"], cut["focus_total"]
    what = (f"{sample_type}: {cut['count']:,} sample(s) outside the focus at {cut_depth} frames or more "
            f"(possibly cut; go1.22.6 keeps {limit}); c = {c:,} of the focus's n = {n:,}; "
            f"bound c/n = {c}/{n}, at most {bound_text(c, n)} percentage points")
    if within_tolerance(cut):
        lines = [f"ok cut stacks {what}"]
    else:
        lines = [f"DEPTH {what}: more than one thousandth of the focus ({CUT_TOLERANCE} * c > n)"]
    lines.append(f"  {cut['complete_under_focus']:,} sample(s) at {cut_depth} frames or more show the "
                 "worker's frame: complete under it, not counted")
    # max() returns the first of the deepest samples, so the choice is stable.
    deepest = max(profile.samples, key=lambda s: s.depth)
    lines.append(f"  deepest {sample_type} stack: {deepest.depth} frames, leaf first")
    lines += [f"    {name}" for name in deepest.stack]
    if heap:
        lines.append("  note: pprof drops the leading runtime.* frames of a heap stack, which the runtime "
                     f"counted toward the {limit}; a heap sample counts as possibly cut from {cut_depth} "
                     f"frames, a margin of {limit - cut_depth} for them, which is an allowance, not a proof "
                     "(harness/scrapebench.py, stack_depth)")
    return lines, cut


def _read(path: Path) -> str:
    """A file's text, or "" if it is missing: a missing report then fails its
    check instead of raising."""
    return path.read_text() if path.exists() else ""


def write_shares(run: Path) -> int:
    """Check the run, write run/shares-check.txt always and run/shares.json only
    if every check passed; return the exit status (0, 3 or 4)."""
    out = run / "shares.json"
    out.unlink(missing_ok=True)  # a file from an earlier call must not outlive a failed check
    cpu_profile = parse_profile((run / "cpu.pprof").read_bytes())
    mem_profile = parse_profile((run / "mem.pprof").read_bytes())
    cpu = shares(cpu_profile, "samples")
    mem = shares(mem_profile, "alloc_space")

    status = 0
    checks = []
    n = cpu["focus_total"]
    theirs = floor_total(_read(run / "floor.txt"))
    if n < MIN_FOCUS_SAMPLES:
        checks.append(f"FLOOR: {n} CPU samples under the focus, fewer than {MIN_FOCUS_SAMPLES}")
        status = 3
    if theirs != n:
        checks.append(f"FLOOR: ours {n} CPU samples under the focus, floor.txt (pprof) {theirs}")
        status = 3
    if status == 0:
        checks.append(f"ok floor: {n} CPU samples under the focus (floor {MIN_FOCUS_SAMPLES}); floor.txt agrees")
    checks += cross_check(cpu_profile, "samples", _read(run / "cpu.focus.txt"))
    checks += cross_check(mem_profile, "alloc_space", _read(run / "mem.focus.txt"))
    # Cut stacks (amendment E3): the cross-check cannot see them (pprof reads
    # the same stacks). A DEPTH line (more than one thousandth of the focus,
    # or an empty profile) fails the run; otherwise c is carried on.
    cpu_lines, cpu_cut = depth_check(cpu_profile, "samples", CPU_CUT_DEPTH, CPU_STACK_LIMIT, heap=False)
    mem_lines, mem_cut = depth_check(mem_profile, "alloc_space", MEM_CUT_DEPTH, MEM_STACK_LIMIT, heap=True)
    checks += cpu_lines + mem_lines
    if status == 0 and any(c.startswith(("MISMATCH", "DEPTH")) for c in checks):
        status = 4
    checks.append(f"result: exit {status}")
    (run / "shares-check.txt").write_text("\n".join(checks) + "\n")
    if status:
        # The failures only; the "ok" lines and the indented stack listings
        # stay in shares-check.txt.
        print("\n".join(c for c in checks if not c.startswith(("ok ", "  "))), file=sys.stderr)
        return status

    listed = listed_items(cpu, mem)
    cut = {"cpu": cpu_cut, "alloc_space": mem_cut}
    result = {
        "focus": FOCUS,
        "min_focus_samples": MIN_FOCUS_SAMPLES,
        "item_threshold": ITEM_THRESHOLD,
        "together_threshold": TOGETHER_THRESHOLD,
        "rule": "shares are exact fractions of the integer counts, printed in percent to one decimal "
                "rounded half up (floor(1000*k/n + 1/2)/10), and a share reaches a threshold if the "
                "printed figure is at least the threshold; an item is listed if it reaches the item "
                "threshold on CPU or bytes; together is the union of the listed items, per measure, and "
                "reaches its threshold if either measure does (docs/design.md 5.17, amendment E2, item 4). "
                "Cut stacks (amendment E3): c is the value of the samples outside the focus whose depth is "
                "at least cut_depth; no share can be off by more than c/focus_total (bound); each verdict "
                "is judged again with c added to the item and the focus (item_and_focus) and to the focus "
                "only (focus_only), and is not robust to cut stacks if either differs. "
                "The file holds only the integer counts the shares are made from",
        "groups": {g.key: {"label": g.label, "patterns": list(g.patterns), "excludes": list(g.excludes)}
                   for g in GROUPS} | {REST: {"label": REST_LABEL, "patterns": [], "excludes": []}},
        "cpu": cpu,
        "alloc_space": mem,
        "listed": listed,
        "together": {"cpu": union(cpu_profile, "samples", listed),
                     "alloc_space": union(mem_profile, "alloc_space", listed)},
        # Samples under both parseFamilies and a listed item: M4 adds item 3's
        # estimate to "together" only if both are 0.
        "parsing_and_listed": {"cpu": parsing_and_listed(cpu_profile, "samples", listed),
                               "alloc_space": parsing_and_listed(mem_profile, "alloc_space", listed)},
        # Cut stacks (amendment E3): per profile the count, c ("value"), n
        # ("focus_total") and the bound c/n, exact; and "together" in each
        # cut case, for the table's robustness marks. Item verdicts need no
        # more than c and the counts above (case_share).
        "cut_stacks": {
            measure: cut[measure] | {"bound": f"{cut[measure]['value']}/{cut[measure]['focus_total']}"}
            for measure in ("cpu", "alloc_space")
        } | {"together": together_if_cut(cpu_profile, mem_profile, cpu, mem, cut)},
        # Single functions and the union of the five the proposed changes act
        # on (FUNCTIONS, PROPOSED), as integer counts per measure; for the
        # table's per-function rows. No verdict is judged on them.
        "functions": {
            "patterns": dict(FUNCTIONS),
            "proposed": list(PROPOSED),
            "cpu": function_counts(cpu_profile, "samples"),
            "alloc_space": function_counts(mem_profile, "alloc_space"),
        },
    }
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(f"wrote {out}: {n} CPU samples under the focus; the cross-checks agree")
    return 0


# --- The table --------------------------------------------------------------

def parse_benchstat(text: str) -> dict[tuple[int, str], Stat]:
    """(GOMAXPROCS, unit) -> Stat for PodMetricsScrape, from benchstat's CSV
    (see harness/fleetbench.py for its shape). `go test` names the case
    `PodMetricsScrape` at GOMAXPROCS 1 and `PodMetricsScrape-N` above."""
    out: dict[tuple[int, str], Stat] = {}
    unit = None
    for row in csv.reader(text.splitlines()):
        if not row or not any(c.strip() for c in row):
            unit = None
            continue
        if len(row) == 1:
            continue
        if row[0] == "" and len(row) >= 3 and row[2] == "CI":
            unit = row[1]
            continue
        if row[0] == "" or unit is None or row[0] == "geomean":
            continue
        m = re.fullmatch(r"PodMetricsScrape(?:-(\d+))?", row[0])
        if not m:
            raise ValueError(f"unexpected benchmark {row[0]!r}")
        key = (int(m.group(1) or 1), unit)
        if key in out:
            raise ValueError(f"{key} appears twice")
        if len(row) < 3:
            raise ValueError(f"no CI for {key}")
        out[key] = Stat(float(row[1]), _ci(row[2]))
    return out


def count_results(raw: str) -> dict[int, int]:
    """GOMAXPROCS -> how many results raw.txt holds for it."""
    out: dict[int, int] = {}
    for line in raw.splitlines():
        m = re.match(r"BenchmarkPodMetricsScrape(?:-(\d+))?\s", line)
        if m:
            procs = int(m.group(1) or 1)
            out[procs] = out.get(procs, 0) + 1
    return out


def _meta(text: str, key: str) -> str | None:
    m = re.search(rf"^{re.escape(key)}: (.*)$", text, re.M)
    return m.group(1) if m else None


def _role(commit: str) -> str:
    return {PIN: "pin", MAIN: "main"}.get(commit, "")


# The meta lines each commit's heading copies (P7).
HEADING_KEYS = ("aibrix", "payload", "profile", "go", "machine", "os", "kernel", "gce", "rounds")

# Upstream's numbers (#3455, its author's machine: Intel Xeon Platinum 8352Y,
# Go 1.22.6), for one scrape of the same sample at GOMAXPROCS 1 after #3455.
UPSTREAM_ALLOCS = 11720
UPSTREAM_BYTES = (("535 KiB", 535 * 1024), ("535 kB", 535_000))  # #3455 says only "535 KB"
UPSTREAM_SEC = 2.10e-3
UPSTREAM_PARSE = "64 % (arithmetic on 2.10 and 3.03 ms, not a profile); 75 % (a worker profile before #3455)"


def upstream_check(stats: dict[tuple[int, str], Stat], shares_json: dict) -> list[str]:
    """Upstream's numbers beside ours, with no verdict (A5): allocations and
    bytes per scrape, with the difference in %; time per scrape and the
    parser's share of all CPU samples, which are not comparable (another
    machine; other denominators)."""
    allocs, nbytes, sec = (stats[(1, u)].value for u in ("allocs/op", "B/op", "sec/op"))
    cpu = shares_json["cpu"]
    parse_all = share(cpu["groups"]["parsing"]["value"], cpu["total"])

    def diff(ours: float, theirs: float) -> str:
        return f"{100.0 * (ours - theirs) / theirs:+.2f} %"

    lines = ["| GOMAXPROCS 1 | ours | upstream (#3455) | difference |",
             "|---|---:|---:|---|",
             f"| allocations per scrape | {allocs:,.0f} | {UPSTREAM_ALLOCS:,} | {diff(allocs, UPSTREAM_ALLOCS)} |"]
    for label, value in UPSTREAM_BYTES:
        lines.append(f"| bytes per scrape, against {label} | {nbytes:,.0f} | {value:,} | {diff(nbytes, value)} |")
    lines += [f"| µs per scrape | {sec * 1e6:,.1f} | {UPSTREAM_SEC * 1e6:,.1f} | other machine; not compared |",
              f"| parseFamilies, % of all CPU samples | {pct_text(parse_all)} % | {UPSTREAM_PARSE} | "
              "other denominators; not compared |"]
    return lines


def _not_robust_note(measures: list[str]) -> str:
    """The mark a verdict cell gets when a cut case changes it, naming the
    measures whose verdict changes; "" when none does."""
    return f"; {NOT_ROBUST} ({', '.join(measures)})" if measures else ""


def _reach_cell(key: str, cpu: dict, mem: dict, cut: dict) -> str:
    """The last cell of a group's row: which measures list the item, and
    which of those verdicts a cut case could change (amendment E3). `cpu`
    and `mem` are shares.json's results of shares(), `cut` its cut_stacks."""
    if key in ITEMS:
        which, fragile = [], []
        for label, result, measure in (("CPU", cpu, "cpu"), ("bytes", mem, "alloc_space")):
            k, n, c = result["groups"][key]["value"], result["focus_total"], cut[measure]["value"]
            if reaches(share(k, n), ITEM_THRESHOLD):
                which.append(label)
            if not robust(k, n, c, ITEM_THRESHOLD):
                fragile.append(label)
        return ("yes (" + ", ".join(which) + ")" if which else "no") + _not_robust_note(fragile)
    if key == "parsing":
        return "open until M4"
    return ""


def _together_cell(s: dict) -> str:
    """The verdict cell of the "listed items together" row: which measures
    reach TOGETHER_THRESHOLD, and which of those verdicts a cut case could
    change. The cut cases move both the union's value and the list of items
    it is taken over (together_if_cut), so their counts come from
    shares.json's cut_stacks.together, not from c alone."""
    cpu, mem = s["cpu"], s["alloc_space"]
    cases = s["cut_stacks"]["together"]
    which, fragile = [], []
    for label, measure, n in (("CPU", "cpu", cpu["focus_total"]), ("bytes", "alloc_space", mem["focus_total"])):
        plain = reaches(share(s["together"][measure]["value"], n), TOGETHER_THRESHOLD)
        if plain:
            which.append(label)
        if any(reaches(share(cases[case][measure]["value"], cases[case][measure]["focus_total"]),
                       TOGETHER_THRESHOLD) != plain for case in CUT_CASES):
            fragile.append(label)
    if which:
        verdict = f"{TOGETHER_THRESHOLD:g} % together: yes (" + ", ".join(which) + ")"
    else:
        verdict = f"{TOGETHER_THRESHOLD:g} % together: not reached by items 1, 2 and 4 alone; item 3 open until M4"
    return verdict + _not_robust_note(fragile)


def _cut_line(cut: dict) -> str:
    """The line under the shares on cut stacks (amendment E3)."""
    c_cpu, n_cpu = cut["cpu"]["value"], cut["cpu"]["focus_total"]
    c_mem, n_mem = cut["alloc_space"]["value"], cut["alloc_space"]["focus_total"]
    return (f"Cut stacks (go1.22.6 keeps {CPU_STACK_LIMIT} frames of a CPU sample, {MEM_STACK_LIMIT} of an "
            f"allocation): outside the focus, {cut['cpu']['count']:,} CPU sample(s) at "
            f"{cut['cpu']['cut_depth']} frames or more, c = {c_cpu:,} of the focus's {n_cpu:,} samples; "
            f"{cut['alloc_space']['count']:,} heap sample(s) at {cut['alloc_space']['cut_depth']} frames or "
            f"more, c = {c_mem:,} of the focus's {n_mem:,} bytes. No share above can be off by more than c/n: "
            f"{bound_text(c_cpu, n_cpu)} percentage points on CPU ({c_cpu}/{n_cpu}), "
            f"{bound_text(c_mem, n_mem)} on bytes ({c_mem}/{n_mem}), rounded up. A verdict that comes out "
            f"differently with c added to the item and the focus, or to the focus only, is marked "
            f"\"{NOT_ROBUST}\".")


def function_rows(s: dict) -> list[str]:
    """The per-function table under a run's group table, from shares.json's
    "functions": one row per function of FUNCTIONS, then the union of the
    PROPOSED five. The same four columns as the group table, each an exact
    share of integer counts printed by pct_text (half up). No verdict.

    A shares.json written before these rows existed has no "functions";
    re-run `shares` on its run directory."""
    if "functions" not in s:
        raise ValueError("shares.json predates the per-function rows (no \"functions\"); "
                         "re-run `uv run python -m harness.scrapebench shares <run directory>`")
    f = s["functions"]
    cpu, mem = f["cpu"], f["alloc_space"]

    def row(label: str, c: int, b: int) -> str:
        return (f"| {label} | {pct_text(share(c, cpu['focus_total']))} | {pct_text(share(c, cpu['total']))} | "
                f"{pct_text(share(b, mem['focus_total']))} | {pct_text(share(b, mem['total']))} |")

    lines = ["Single functions, under the same focus. A sample counts once for a function however often "
             "the function is on its stack. The last row is the union of the five functions the proposed "
             "changes act on (" + ", ".join(f"`{n}`" for n in f["proposed"]) + "): a sample under more "
             "than one of them counts once. No threshold is judged on these rows.", "",
             "| Function | worker CPU % | all CPU % | worker bytes % | all bytes % |",
             "|---|---:|---:|---:|---:|"]
    for name in f["patterns"]:
        lines.append(row(f"`{name}`", cpu["functions"][name], mem["functions"][name]))
    lines.append(row(f"the {len(f['proposed'])} functions the proposed changes act on, together",
                     cpu["proposed"], mem["proposed"]))
    return lines


def _check_run_files(run: Path, names: tuple[str, ...]) -> None:
    for name in names:
        if not (run / name).exists():
            raise FileNotFoundError(f"{run.name} has no {name}: not a complete, checked M1 run")


def run_heading(run: Path, meta: str, role: str | None = None) -> tuple[list[str], str]:
    """A run's heading and its meta.txt lines (HEADING_KEYS), and the role
    the heading names. `role` names it; by default meta.txt's `role:` line,
    else the pin's or main's from its commit, none for another. M1's table
    (run_table) and a pull request's (pr_table) print it alike."""
    commit = (_meta(meta, "aibrix") or "").split(",")[0].strip()
    # meta.txt's role comes first so that the `pr-table` command (pr_table)
    # its preamble names gives a pull request's table byte for byte from its
    # run directories alone; the pin's and main's runs have no `role:` line.
    if role is None:
        role = _meta(meta, "role") or _role(commit)
    lines = [f"### {run.name}" + (f" ({role})" if role else ""), ""]
    mode = _meta(meta, "mode")
    if mode:
        lines += [f"- **mode: {mode}**"]
    lines += [f"- {key}: {_meta(meta, key) or '?'}" for key in HEADING_KEYS] + [""]
    return lines, role


def run_medians(run: Path, meta: str) -> tuple[list[str], dict[tuple[int, str], Stat]]:
    """A run's table of medians (time, bytes and allocations per scrape at
    each GOMAXPROCS, with n and the interval), and benchstat's figures it
    was made from. M1's table and a pull request's print it alike."""
    # Timing: benchstat's medians, and n counted from raw.txt.
    stats = parse_benchstat((run / "benchstat.csv").read_text())
    counts = count_results((run / "raw.txt").read_text())
    m = re.match(r"(\d+)", _meta(meta, "rounds") or "")
    expected = int(m.group(1)) if m else None
    lines = ["| GOMAXPROCS | n | µs per scrape | KiB per scrape | allocs per scrape |",
             "|---:|---|---:|---:|---:|"]
    for procs in sorted({p for p, _ in stats}):
        t, b, a = (stats[(procs, u)] for u in ("sec/op", "B/op", "allocs/op"))
        n = counts.get(procs, 0)
        n_cell = str(n) if n == expected else f"{n}, expected {expected}"
        lines.append(f"| {procs} | {n_cell} | {t.value * 1e6:,.1f} ± {t.ci} | {b.value / 1024:,.1f} ± {b.ci} | "
                     f"{a.value:,.0f} ± {a.ci} |")
    lines.append("")
    return lines, stats


def run_table(run: Path, role: str | None = None) -> list[str]:
    """The section of one run directory. `role` names it in the heading; by
    default meta.txt's `role:` line, else the pin's or main's from its
    commit, none for another."""
    _check_run_files(run, ("meta.txt", "raw.txt", "benchstat.csv", "shares.json"))
    meta = (run / "meta.txt").read_text()
    lines, role = run_heading(run, meta, role)
    medians, stats = run_medians(run, meta)
    lines += medians

    # Shares.
    s = json.loads((run / "shares.json").read_text())
    cpu, mem = s["cpu"], s["alloc_space"]
    # Every figure below is an exact share of integer counts (share()),
    # printed and judged by the same rule (tenths()).
    lines += [f"Profile at GOMAXPROCS 1, under the focus `{s['focus']}`: {cpu['focus_total']:,} CPU samples, "
              f"{pct_text(share(cpu['focus_total'], cpu['total']))} % of all CPU samples; "
              f"{mem['focus_total'] / 2**20:,.1f} MiB allocated, "
              f"{pct_text(share(mem['focus_total'], mem['total']))} % of all allocated bytes.", "",
              f"| Group | worker CPU % | all CPU % | worker bytes % | all bytes % | reaches {ITEM_THRESHOLD:g} % |",
              "|---|---:|---:|---:|---:|---|"]
    for key, g in s["groups"].items():
        c, b = group_share(cpu, key), group_share(mem, key)
        c_all = share(cpu["groups"][key]["value"], cpu["total"])
        b_all = share(mem["groups"][key]["value"], mem["total"])
        lines.append(f"| {g['label']} | {pct_text(c)} | {pct_text(c_all)} | "
                     f"{pct_text(b)} | {pct_text(b_all)} | {_reach_cell(key, cpu, mem, s['cut_stacks'])} |")
    listed = s["listed"]
    tc = share(s["together"]["cpu"]["value"], cpu["focus_total"])
    tb = share(s["together"]["alloc_space"]["value"], mem["focus_total"])
    names = ", ".join(ITEM_NAMES[k] for k in listed) or f"none reaches {ITEM_THRESHOLD:g} %"
    lines += [f"| listed items together ({names}) | {pct_text(tc)} | | {pct_text(tb)} | | {_together_cell(s)} |",
              ""]
    # The per-function rows (write_shares writes "functions"; an older
    # shares.json is refused with a message by function_rows).
    lines += function_rows(s) + [""]
    lines += [_cut_line(s["cut_stacks"]), "",
              f"Samples in more than one group: {cpu['overlap']['value']:,} CPU samples "
              f"({pct_text(share(cpu['overlap']['value'], cpu['focus_total']))} %), "
              f"{mem['overlap']['value'] / 2**20:,.1f} MiB allocated "
              f"({pct_text(share(mem['overlap']['value'], mem['focus_total']))} %).", ""]
    both = s["parsing_and_listed"]  # write_shares always writes it
    lines += [f"Under both `parseFamilies` and a listed item: {both['cpu']:,} CPU samples, "
              f"{both['alloc_space']:,} bytes allocated. M4 adds item 3's estimate to the listed items "
              "only if both are 0.", ""]

    # Upstream's numbers were taken on upstream's sample, so they sit beside
    # the pin's run on that sample only (not beside a pull request's base,
    # which is another commit).
    if role == "pin" and (_meta(meta, "payload") or "").startswith("upstream sample"):
        lines += ["Upstream's numbers beside ours (no verdict):", ""] + upstream_check(stats, s) + [""]
    return lines


def table(dirs: list[Path], roles: list[str] | None = None) -> str:
    """The M1 table over exactly the run directories given, in that order.
    `roles`, one per directory, names each in its heading instead of the
    default (see run_table)."""
    if not dirs:
        raise ValueError("no run directory given")
    if roles is not None and len(roles) != len(dirs):
        raise ValueError(f"{len(roles)} roles for {len(dirs)} run directories")
    lines = ["# M1: one scrape of the metric worker", "",
             "Generated by `uv run python -m harness.scrapebench table <run directories>` (which "
             "`harness/scrapeimport.py` calls) from "
             + ", ".join(f"`{d.name}`" for d in dirs)
             + ": each run's `meta.txt`, `raw.txt`, `benchstat.csv` and `shares.json` (docs/design.md, "
             "section 5.17).", "",
             "- Time, bytes and allocations: `benchstat`'s medians; after ± its 95 % confidence interval "
             "of the median, the larger one-sided width in % of the median, rounded to a whole percent. "
             "n is the number of results in `raw.txt`.",
             "- Shares are of the samples under the worker's focus (`-relative_percentages`), not of the "
             "time per scrape: the time per scrape also holds the benchmark's HTTP server, the client's "
             "connection goroutines and background GC. \"all\" columns are of every sample.",
             f"- S-F (b): an item is listed at {ITEM_THRESHOLD:g} % of the worker's CPU samples or of its "
             f"allocated bytes; the listed items need {TOGETHER_THRESHOLD:g} % together, counted as the "
             "union of their samples in either measure. Shares are exact fractions of the integer "
             "counts, printed to one decimal rounded half up, and judged on the figure as printed.",
             "- Cut stacks (amendment E3): samples outside the focus whose stacks may have been cut by the "
             "profiler's depth limit, and so may have lost the worker's frame, are counted under each run's "
             "shares; a verdict they could change is marked \"" + NOT_ROBUST + "\".",
             "- Item 3 is estimated by M4 and stays open here; the parsing share is the input to that "
             "estimate.",
             "- `mergeSGLangDPSeries`, the second merge, is in the rest.", ""]
    if len(dirs) > 1:
        lines += ["The commits are compared with `benchstat` in `m1-compare.txt`.", ""]
    for run, role in zip(dirs, roles or [None] * len(dirs)):
        lines += run_table(run, role)
    return "\n".join(lines).rstrip() + "\n"


# --- A pull request's second benchmark (docs/design.md 5.23, P3-B (b)) --------

class SecondSpec(NamedTuple):
    """What the table knows of a second benchmark beyond its results."""
    subs: tuple[str, ...]  # its sub-benchmarks, in the table's order
    reference: str         # the sub-benchmark the others' extra time is measured against
    per_scrape: int        # how many times one scrape of upstream's sample runs it
    what: str              # what the difference is, for the table's text


# The second benchmarks the table describes, by name. One not named here is
# measured, checked and compared all the same; its table has no part of
# differences. BenchmarkBuildMetricLabels: 5.23, "How (b) is run": the time
# of the lookups in the pod is a pod's time less that of the pod without
# containers, and times the 23 builds of a scrape of upstream's sample (the
# 28 builds of a scrape at f4472fdc less the 5 that export nothing) their
# time per scrape.
SECOND_BENCHMARKS = {
    "BenchmarkBuildMetricLabels": SecondSpec(
        subs=("no_containers", "plain_50_env", "plain_100_env", "roleset_100_env"),
        reference="no_containers", per_scrape=23, what="the time of the lookups in the pod"),
}


def second_raw_name(name: str) -> str:
    """The raw file the runner writes a second benchmark's rounds into."""
    return f"raw-{name}.txt"


def second_compare_name(name: str, suffix: str) -> str:
    """The comparison of a second benchmark's base and head, next to the run
    directories: `.txt` (benchstat's text) or `.csv`."""
    return f"m1-compare-{name}.{suffix}"


# Go's units of time, bytes and allocations; any other unit a result line
# carries is a metric the benchmark reports itself (b.ReportMetric), which Go
# prints between the time and the bytes.
BENCHMEM_UNITS = ("ns/op", "B/op", "allocs/op")


# A value of Go's own three units, as the old result pattern took it; a
# metric of the benchmark's own may carry a sign, but must be a number.
_GO_VALUE = re.compile(r"[\d.]+")
_OWN_VALUE = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)")


def result_metrics(text: str, name: str, benchmem: bool = True) -> dict[str, list[list[tuple[str, str]]]]:
    """Sub-benchmark -> its results in a raw file, each a list of (unit,
    value as printed) in the line's order ("" for a benchmark without
    sub-benchmarks). Every line that begins with `Benchmark` must be a result
    of `name` at GOMAXPROCS 1: its time first, then any metrics of its own,
    then bytes and allocations: required with `benchmem` (-benchmem), else
    both or neither (b.ReportAllocs); no unit twice."""
    line_re = re.compile(rf"{re.escape(name)}(?:/(\S+))?\s+\d+((?:\s+[-+]?[\d.]+ \S+)+)\s*")
    what = "with -benchmem" if benchmem else "with its time first"
    out: dict[str, list[list[tuple[str, str]]]] = {}
    for line in text.splitlines():
        if not line.startswith("Benchmark"):
            continue
        m = line_re.fullmatch(line)
        pairs = [tuple(p.split(" ")[::-1]) for p in re.findall(r"[-+]?[\d.]+ \S+", m.group(2))] if m else []
        units = [u for u, _ in pairs]
        mem = units[-2:] == ["B/op", "allocs/op"]
        if (not m or units[:1] != ["ns/op"] or len(set(units)) != len(units)
                or ((benchmem or mem) and (not mem or "B/op" in units[:-2]))
                or (not benchmem and not mem and ("B/op" in units or "allocs/op" in units))
                or not all((_GO_VALUE if u in BENCHMEM_UNITS else _OWN_VALUE).fullmatch(v) for u, v in pairs)):
            raise ValueError(f"not a result of {name} at GOMAXPROCS 1 {what}: {line[:80]!r}")
        out.setdefault(m.group(1) or "", []).append(pairs)
    return out


def second_results(text: str, name: str) -> dict[str, int]:
    """Sub-benchmark -> how many results a second benchmark's raw file holds
    for it ("" for a benchmark without sub-benchmarks). Every line that
    begins with `Benchmark` must be a result of `name` at GOMAXPROCS 1 with
    -benchmem's three units, and may carry metrics of its own between the
    time and the bytes (result_metrics)."""
    return {sub: len(results) for sub, results in result_metrics(text, name).items()}


def further_values(texts: list[str], name: str) -> dict[str, dict[str, list[str]]]:
    """Sub-benchmark -> unit -> every value, as printed, of each metric a
    second benchmark reports itself, over these raw files. Every result of a
    sub-benchmark must report the same such units."""
    out: dict[str, dict[str, list[str]]] = {}
    for text in texts:
        for sub, results in result_metrics(text, name).items():
            for pairs in results:
                units = [u for u, _ in pairs if u not in BENCHMEM_UNITS]
                got = out.setdefault(sub, {u: [] for u in units})
                if list(got) != units:
                    raise ValueError(f"{sub or name}: metrics {units} in one result, {list(got)} in another")
                for u, v in pairs:
                    if u not in BENCHMEM_UNITS:
                        got[u].append(v)
    return out


class Compared(NamedTuple):
    base: Stat
    head: Stat
    change: str  # benchstat's "vs base": "-78.32%" or "~"
    p: str       # benchstat's "p=0.000 n=10"


def parse_compare(text: str, name: str) -> dict[tuple[str, str], Compared]:
    """(sub-benchmark, unit) -> Compared, from benchstat's CSV of a second
    benchmark's base against its head. Each block must name its columns
    base, then head, before its unit row."""
    prefix = name.removeprefix("Benchmark")
    out: dict[tuple[str, str], Compared] = {}
    unit = None
    columns = False  # this block's column row was read
    for row in csv.reader(text.splitlines()):
        if not row or not any(c.strip() for c in row):
            unit, columns = None, False
            continue
        if len(row) == 1:
            continue
        if row[0] == "" and not columns:
            if [c for c in row[1:] if c] != ["base", "head"]:
                raise ValueError(f"columns {row[1:]}: expected base, then head")
            columns = True
            continue
        if row[0] == "" and len(row) >= 3 and row[2] == "CI":
            unit = row[1]
            continue
        if row[0] == "" or unit is None or row[0] == "geomean":
            continue
        if row[0] == prefix:
            sub = ""
        elif row[0].startswith(prefix + "/"):
            sub = row[0][len(prefix) + 1:]
        else:
            raise ValueError(f"unexpected benchmark {row[0]!r}")
        if len(row) < 7:
            raise ValueError(f"{row[0]} ({unit}): expected base, head, change and p")
        if (sub, unit) in out:
            raise ValueError(f"{(sub, unit)} appears twice")
        out[(sub, unit)] = Compared(Stat(float(row[1]), _ci(row[2])), Stat(float(row[3]), _ci(row[4])),
                                    row[5].strip(), row[6].strip())
    return out


SECOND_UNITS = (("sec/op", "ns per op"), ("B/op", "bytes per op"), ("allocs/op", "allocs per op"))
# The same labels by the units of a raw file.
SECOND_UNITS_GO = (("ns/op", "ns per op"), ("B/op", "bytes per op"), ("allocs/op", "allocs per op"))


def _second_value(unit: str, s: Stat) -> str:
    if unit == "sec/op":
        return f"{s.value * 1e9:,.1f} ± {s.ci}"
    return f"{s.value:,.0f} ± {s.ci}"


def second_part(dirs: list[Path], name: str) -> list[str]:
    """The second part of a pull request's table: its second benchmark,
    from `m1-compare-<name>.csv` next to the run directories (base, then head)
    and their meta.txt and raw files."""
    compare = dirs[0].parent / second_compare_name(name, "csv")
    if not compare.exists():
        raise FileNotFoundError(f"no {compare.name} beside {dirs[0].name}: not a checked run")
    stats = parse_compare(compare.read_text(), name)
    metas = [(d / "meta.txt").read_text() for d in dirs]
    counts = [second_results((d / second_raw_name(name)).read_text(), name) for d in dirs]
    subs = list(dict.fromkeys(sub for sub, _ in stats))
    spec = SECOND_BENCHMARKS.get(name)
    if spec and sorted(subs) != sorted(spec.subs):
        raise ValueError(f"{compare.name}: sub-benchmarks {subs}, expected {list(spec.subs)}")
    if spec:
        subs = list(spec.subs)
    lines = [f"## The second benchmark: `{name}`", "",
             f"From `{compare.name}`, `benchstat` of the base's `{second_raw_name(name)}` against the head's, "
             "and each run's `meta.txt` (docs/design.md 5.23, P3-B (b)).", ""]
    for d, meta in zip(dirs, metas):
        lines.append(f"- {d.name}: {_meta(meta, 'second benchmark') or '?'}")
    lines += [f"- rounds: {_meta(metas[0], 'second rounds') or '?'}", "",
              "| Sub-benchmark | n | | base | head | head against base |",
              "|---|---|---|---:|---:|---|"]
    further = further_values([(d / second_raw_name(name)).read_text() for d in dirs], name)
    for sub in subs:
        n = "/".join(str(c.get(sub, 0)) for c in counts)
        for i, (unit, label) in enumerate(SECOND_UNITS):
            if (sub, unit) not in stats:
                raise ValueError(f"{compare.name} has no {unit} of {sub or name}")
            c = stats[(sub, unit)]
            lines.append(f"| {sub if i == 0 else ''} | {n if i == 0 else ''} | {label} | {_second_value(unit, c.base)} | "
                         f"{_second_value(unit, c.head)} | {c.change} ({c.p}) |")
        for unit, values in further.get(sub, {}).items():
            if unit.endswith("/op"):
                if (sub, unit) not in stats:
                    raise ValueError(f"{compare.name} has no {unit} of {sub or name}")
                c = stats[(sub, unit)]
                lines.append(f"|  |  | {unit} | {c.base.value:,.15g} ± {c.base.ci} | {c.head.value:,.15g} ± {c.head.ci} | "
                             f"{c.change} ({c.p}) |")
            else:
                if len(set(float(v) for v in values)) != 1:
                    raise ValueError(f"{sub or name}: {unit} is not the same in every result at both commits: "
                                     f"{sorted(set(values))}")
                lines.append(f"|  |  | {unit} | {values[0]} | {values[0]} | the same in every result |")
    lines += ["", "n: results in the base's and the head's raw file. After ± `benchstat`'s 95 % confidence "
              "interval of the median; the change and p are `benchstat`'s."]
    if any(not u.endswith("/op") for units in further.values() for u in units):
        lines.append("A metric of the benchmark's own whose unit does not end in `/op` describes its input: "
                     "it is printed once, as its raw files give it, and must be the same in every result.")
    lines.append("")
    if spec:
        ref = stats[(spec.reference, "sec/op")].head.value
        lines += [f"At the head, {spec.what}: each sub-benchmark's median time less that of `{spec.reference}`, "
                  f"and that times the {spec.per_scrape} builds of a scrape (docs/design.md 5.23). A difference "
                  "of two medians has no interval of its own.", "",
                  f"| Sub-benchmark | ns per op, head | less `{spec.reference}`, ns | "
                  f"times {spec.per_scrape}, µs per scrape |",
                  "|---|---:|---:|---:|"]
        for sub in subs:
            t = stats[(sub, "sec/op")].head.value
            lines.append(f"| {sub} | {t * 1e9:,.1f} | {(t - ref) * 1e9:,.1f} | {(t - ref) * spec.per_scrape * 1e6:,.2f} |")
        lines.append("")
    return lines


def head_name_of(dirs: list[Path]) -> str | None:
    """The benchmark at the head only that the head's meta.txt names (its
    `head benchmark:` line; the head's run directory is the last), or None;
    a directory without meta.txt names none. No other run directory's
    meta.txt may name one."""
    names = [(_meta((d / "meta.txt").read_text(), "head benchmark") or "").split(" ")[0]
             if (d / "meta.txt").exists() else "" for d in dirs]
    if any(names[:-1]):
        raise ValueError(f"meta.txt of {[d.name for d in dirs[:-1]]} names a benchmark at the head only")
    return names[-1] or None


def second_name_of(dirs: list[Path]) -> str | None:
    """The second benchmark both run directories hold (`raw-<name>.txt`, but
    for the head's benchmark at the head only), or None if neither holds one."""
    head = head_name_of(dirs)
    found = [sorted(p.name for p in d.glob("raw-*.txt") if not (d == dirs[-1] and head and p.name == second_raw_name(head)))
             for d in dirs]
    if not any(found):
        return None
    if len(found[0]) != 1 or any(f != found[0] for f in found):
        raise ValueError(f"raw files {found} of {[d.name for d in dirs]}: a second benchmark needs one "
                         "raw-<name>.txt, the same in every run directory")
    return found[0][0].removeprefix("raw-").removesuffix(".txt")


def pr_table(dirs: list[Path]) -> str:
    """A pull request's table over its base's and head's run directories, in
    that order (docs/design.md 5.19, P1-D): for each run its heading with the
    role of meta.txt's `role:` line, which each must have, its meta.txt lines
    and its table of medians, as M1's table prints them (run_heading,
    run_medians). The roles must be exactly base, then head, so that the
    command its preamble names gives these bytes only with the directories
    in that order. It reads each run's meta.txt, raw.txt and benchstat.csv
    only: a pull request's import makes no shares.json."""
    if not dirs:
        raise ValueError("no run directory given")
    sections, roles = [], []
    for run in dirs:
        _check_run_files(run, ("meta.txt", "raw.txt", "benchstat.csv"))
        meta = (run / "meta.txt").read_text()
        if not _meta(meta, "role"):
            raise ValueError(f"{run.name}/meta.txt has no role line: not a pull request's run")
        heading, role = run_heading(run, meta)
        roles.append(role)
        medians, _ = run_medians(run, meta)
        sections += heading + medians
    if roles != ["base", "head"]:
        raise ValueError(f"roles {roles} of {[d.name for d in dirs]}: a pull request's table needs "
                         "the base's run directory, then the head's")
    lines = ["# M1 of a pull request: one scrape of the metric worker at its base and head", "",
             "Generated by `uv run python -m harness.scrapebench pr-table <run directories>` (which "
             "`harness/scrapeimport.py` calls) from "
             + ", ".join(f"`{d.name}`" for d in dirs)
             + ": each run's `meta.txt`, `raw.txt` and `benchstat.csv` (docs/design.md, sections 5.17 "
             "and 5.19).", "",
             "- Time, bytes and allocations: `benchstat`'s medians; after ± its 95 % confidence interval "
             "of the median, the larger one-sided width in % of the median, rounded to a whole percent. "
             "n is the number of results in `raw.txt`.",
             "- Each run directory holds `benchstat`'s output and the pprof reports of its profiles.", "",
             "The commits are compared with `benchstat` in `m1-compare.txt`.", ""]
    second = second_name_of(dirs)
    if second:
        sections += second_part(dirs, second)
    head = head_name_of(dirs)
    if head:
        sections += head_part(dirs[-1], head)
    return "\n".join(lines + sections).rstrip() + "\n"


def has_modes(subs) -> bool:
    """Whether every sub-benchmark's name has a `mode=` part, as the
    comparison of bounds has (docs/design.md 5.24, R4-L): then
    `benchstat -col /mode` compares the modes. A benchmark without
    sub-benchmarks ("") has none."""
    subs = list(subs)
    return bool(subs) and all(any(p.startswith("mode=") for p in sub.split("/")) for sub in subs)


def modes_compare_name(name: str) -> str:
    """The comparison of the modes of a benchmark at the head only, next to
    the run directories (harness/scrapeimport.py, compare_modes)."""
    return f"m1-compare-{name}-modes.txt"


def _decimals(text: str) -> int:
    return len(text.split(".")[1]) if "." in text else 0


def head_part(run: Path, name: str) -> list[str]:
    """The third part of a pull request's table: its benchmark at the head
    only, from the head's `raw-<name>.txt` and meta.txt. For each metric it
    reports, in the order of its result lines, the median of its results
    (of an even number, the mean of the middle two), the lowest and the
    highest, with the decimals of the most precise value printed (one more
    for a median between two values that needs it), computed exactly in
    decimal."""
    raw = second_raw_name(name)
    if not (run / raw).exists():
        raise FileNotFoundError(f"no {raw} in {run.name}: its meta.txt names {name}")
    meta = (run / "meta.txt").read_text()
    results = result_metrics((run / raw).read_text(), name, benchmem=False)
    if not results:
        raise ValueError(f"{run.name}/{raw} holds no result of {name}")
    lines = [f"## The benchmark at the head only: `{name}`", "",
             f"From the head's `{raw}` and `meta.txt` (docs/design.md 5.24, P4-E): it uses names the base "
             "does not have.", "",
             f"- {run.name}: {_meta(meta, 'head benchmark') or '?'}",
             f"- rounds: {_meta(meta, 'head rounds') or '?'}"]
    if has_modes(results):
        # The import writes it (compare_modes); only its name is read from the raw file here.
        lines.append(f"- the comparison of the modes: `{modes_compare_name(name)}` beside the run directories, "
                     f"`benchstat -col /mode {raw}` in {run.name}: the modes as columns, the rest of each name "
                     "as rows")
    lines += ["",
             "| Sub-benchmark | n | | median | lowest | highest |",
             "|---|---|---|---:|---:|---:|"]
    for sub, rows in results.items():
        units = [u for u, _ in rows[0]]
        if any([u for u, _ in r] != units for r in rows):
            raise ValueError(f"{raw}: the results of {sub or name} report different metrics")
        for i, unit in enumerate(units):
            texts = [dict(r)[unit] for r in rows]
            values = sorted(Decimal(t) for t in texts)
            k = len(values)
            median = values[k // 2] if k % 2 else (values[k // 2 - 1] + values[k // 2]) / 2
            d = max(_decimals(t) for t in texts)
            md = d if median == round(median, d) else d + 1
            label = dict(SECOND_UNITS_GO).get(unit, unit)
            lines.append(f"| {sub if i == 0 else ''} | {k if i == 0 else ''} | {label} | {median:,.{md}f} | "
                         f"{values[0]:,.{d}f} | {values[-1]:,.{d}f} |")
    lines += ["", "n: results in the head's raw file. Medians, lowest and highest of these results; there is "
              "no base to compare with.", ""]
    return lines


def main(argv: list[str]) -> None:
    if len(argv) == 2 and argv[0] == "shares":
        sys.exit(write_shares(Path(argv[1])))
    if len(argv) >= 2 and argv[0] == "table":
        sys.stdout.write(table([Path(a) for a in argv[1:]]))
        return
    if len(argv) >= 2 and argv[0] == "pr-table":
        sys.stdout.write(pr_table([Path(a) for a in argv[1:]]))
        return
    sys.exit(USAGE)


if __name__ == "__main__":
    main(sys.argv[1:])
