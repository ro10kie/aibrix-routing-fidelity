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
  focus reports, or a report has another focus, or a sample's stack reaches
  the profiler's depth limit (see "Cut stacks" below).
- `table(dirs)` returns the markdown table over exactly the run directories
  it is given.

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

Cut stacks. go1.22.6 keeps at most CPU_STACK_LIMIT frames of a CPU sample's
stack and MEM_STACK_LIMIT frames of a heap sample's stack, and drops the rest:
the frames nearest the goroutine's start. A stack cut that way can lose the
worker's frame, and the sample then falls outside the focus without any sign.
pprof reads the same cut stacks, so the cross-check cannot see it. So
`write_shares` counts each sample's frames (`stack_depth`), writes the
deepest stack of each profile and the limit into shares-check.txt, and fails
with exit status 4 if any sample reaches its limit. `stack_depth` explains
what is counted, and the one kind of cut heap stack the count cannot see.

Usage: uv run python -m harness.scrapebench shares <run directory>
       uv run python -m harness.scrapebench table <run directory>...
"""

from __future__ import annotations

import csv
import gzip
import json
import math
import re
import sys
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import NamedTuple

from harness.fleetbench import Stat, _ci
from harness.pprofscrub import _varint

USAGE = __doc__.strip().splitlines()[-2].strip() + "\n" + __doc__.strip().splitlines()[-1].strip()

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
# A sample whose depth (stack_depth) reaches its limit may have been cut.
CPU_STACK_LIMIT = 64
MEM_STACK_LIMIT = 32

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
      runtime/symtab.go:192). So the test is depth >= limit, not ==.
    - A complete stack of exactly `limit` frames without goexit (possible on a
      system stack) also reaches the limit and fails: it cannot be told apart.

    The gap (heap profile only): pprof drops the leading runtime.* frames of
    each heap stack before writing it (writeHeapProto's hideRuntime,
    runtime/pprof/protomem.go), for example runtime.mapassign under a map
    insert. The runtime counted those frames toward the 32, so a heap stack
    cut with h such frames shows 32 - h lines and passes this check. Nothing in
    the profile says how many were dropped."""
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


def listed_items(cpu: dict, mem: dict) -> list[str]:
    """Items 1, 2 and 4 that reach ITEM_THRESHOLD of the worker's CPU samples
    or of its allocated bytes, given the two results of shares(). An item
    listed by one measure alone is listed (S-F's "or")."""
    return [key for key in ITEMS
            if reaches(group_share(cpu, key), ITEM_THRESHOLD)
            or reaches(group_share(mem, key), ITEM_THRESHOLD)]


def union(profile: Profile, sample_type: str, keys, focus: str = FOCUS, groups=GROUPS) -> dict:
    """The samples in any of the groups named by `keys`: their value and the
    focus's total, as integer counts. A sample in two of the groups counts
    once."""
    chosen = [g for g in groups if g.key in keys]
    under = _under_focus(profile, sample_type, focus)
    focus_total = sum(v for _, v in under)
    value = sum(v for names, v in under if any(in_group(g, names) for g in chosen))
    return {"value": value, "focus_total": focus_total}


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


def depth_check(profile: Profile, sample_type: str, limit: int, heap: bool, focus: str = FOCUS) -> list[str]:
    """Text lines for shares-check.txt on the stack depth of one profile. A
    line starting with "DEPTH" fails the run (exit 4):

    - one line, "ok depth ..." or "DEPTH ...": whether any sample's depth
      (stack_depth) reaches `limit`. Every sample counts, whatever its value
      and whether or not it shows the focus: a cut stack may have lost the
      worker's frame, so "not under the focus" proves nothing.
    - the deepest stack, one indented line per frame, leaf first (the first
      such sample if several are equally deep);
    - for the heap profile (`heap`), a note on the frames pprof hides there
      (see stack_depth).
    """
    if not profile.samples:
        return [f"DEPTH {sample_type}: the profile has no sample"]
    k = profile.index(sample_type)
    # max() returns the first of the deepest samples, so the choice is stable.
    deepest = max(profile.samples, key=lambda s: s.depth)
    at_limit = [s for s in profile.samples if s.depth >= limit]
    if at_limit:
        value = sum(s.values[k] for s in at_limit)
        total = sum(s.values[k] for s in profile.samples)
        under = sum(s.values[k] for s in at_limit if _any((focus,), s.names))
        lines = [f"DEPTH {sample_type}: {len(at_limit)} sample(s) reach the limit of {limit} frames "
                 f"(go1.22.6) and may have been cut; {sample_type} {value:,} of {total:,}, "
                 f"{under:,} of it under the focus"]
    else:
        lines = [f"ok depth {sample_type}: the deepest stack has {deepest.depth} frames, "
                 f"below the limit of {limit} (go1.22.6)"]
    lines.append(f"  deepest {sample_type} stack: {deepest.depth} frames, leaf first")
    lines += [f"    {name}" for name in deepest.stack]
    if heap:
        lines.append("  note: pprof drops the leading runtime.* frames of a heap stack, which the runtime "
                     f"counted toward the {limit}; a heap stack cut with such frames shows fewer than "
                     f"{limit} and is not caught here (harness/scrapebench.py, stack_depth)")
    return lines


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
    # Cut stacks: the cross-check cannot see them (pprof reads the same stacks).
    checks += depth_check(cpu_profile, "samples", CPU_STACK_LIMIT, heap=False)
    checks += depth_check(mem_profile, "alloc_space", MEM_STACK_LIMIT, heap=True)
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


def _reach_cell(key: str, cpu_share: Fraction, mem_share: Fraction) -> str:
    """The last cell of a group's row: which measures list the item."""
    if key in ITEMS:
        which = [w for w, v in (("CPU", cpu_share), ("bytes", mem_share)) if reaches(v, ITEM_THRESHOLD)]
        return "yes (" + ", ".join(which) + ")" if which else "no"
    if key == "parsing":
        return "open until M4"
    return ""


def run_table(run: Path) -> list[str]:
    """The section of one run directory."""
    for name in ("meta.txt", "raw.txt", "benchstat.csv", "shares.json"):
        if not (run / name).exists():
            raise FileNotFoundError(f"{run.name} has no {name}: not a complete, checked M1 run")
    meta = (run / "meta.txt").read_text()
    commit = (_meta(meta, "aibrix") or "").split(",")[0].strip()
    role = _role(commit)
    lines = [f"### {run.name}" + (f" ({role})" if role else ""), ""]
    mode = _meta(meta, "mode")
    if mode:
        lines += [f"- **mode: {mode}**"]
    lines += [f"- {key}: {_meta(meta, key) or '?'}" for key in HEADING_KEYS] + [""]

    # Timing: benchstat's medians, and n counted from raw.txt.
    stats = parse_benchstat((run / "benchstat.csv").read_text())
    counts = count_results((run / "raw.txt").read_text())
    m = re.match(r"(\d+)", _meta(meta, "rounds") or "")
    expected = int(m.group(1)) if m else None
    lines += ["| GOMAXPROCS | n | µs per scrape | KiB per scrape | allocs per scrape |",
              "|---:|---|---:|---:|---:|"]
    for procs in sorted({p for p, _ in stats}):
        t, b, a = (stats[(procs, u)] for u in ("sec/op", "B/op", "allocs/op"))
        n = counts.get(procs, 0)
        n_cell = str(n) if n == expected else f"{n}, expected {expected}"
        lines.append(f"| {procs} | {n_cell} | {t.value * 1e6:,.1f} ± {t.ci} | {b.value / 1024:,.1f} ± {b.ci} | "
                     f"{a.value:,.0f} ± {a.ci} |")
    lines.append("")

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
                     f"{pct_text(b)} | {pct_text(b_all)} | {_reach_cell(key, c, b)} |")
    listed = s["listed"]
    tc = share(s["together"]["cpu"]["value"], cpu["focus_total"])
    tb = share(s["together"]["alloc_space"]["value"], mem["focus_total"])
    which = [w for w, v in (("CPU", tc), ("bytes", tb)) if reaches(v, TOGETHER_THRESHOLD)]
    if which:
        verdict = f"{TOGETHER_THRESHOLD:g} % together: yes (" + ", ".join(which) + ")"
    else:
        verdict = f"{TOGETHER_THRESHOLD:g} % together: not reached by items 1, 2 and 4 alone; item 3 open until M4"
    names = ", ".join(ITEM_NAMES[k] for k in listed) or f"none reaches {ITEM_THRESHOLD:g} %"
    lines += [f"| listed items together ({names}) | {pct_text(tc)} | | {pct_text(tb)} | | {verdict} |", "",
              f"Samples in more than one group: {cpu['overlap']['value']:,} CPU samples "
              f"({pct_text(share(cpu['overlap']['value'], cpu['focus_total']))} %), "
              f"{mem['overlap']['value'] / 2**20:,.1f} MiB allocated "
              f"({pct_text(share(mem['overlap']['value'], mem['focus_total']))} %).", ""]
    both = s["parsing_and_listed"]  # write_shares always writes it
    lines += [f"Under both `parseFamilies` and a listed item: {both['cpu']:,} CPU samples, "
              f"{both['alloc_space']:,} bytes allocated. M4 adds item 3's estimate to the listed items "
              "only if both are 0.", ""]

    # Upstream's numbers were taken on upstream's sample, so they sit beside
    # the pin's run on that sample only.
    if role == "pin" and (_meta(meta, "payload") or "").startswith("upstream sample"):
        lines += ["Upstream's numbers beside ours (no verdict):", ""] + upstream_check(stats, s) + [""]
    return lines


def table(dirs: list[Path]) -> str:
    """The M1 table over exactly the run directories given, in that order."""
    if not dirs:
        raise ValueError("no run directory given")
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
             "- Item 3 is estimated by M4 and stays open here; the parsing share is the input to that "
             "estimate.",
             "- `mergeSGLangDPSeries`, the second merge, is in the rest.", ""]
    if len(dirs) > 1:
        lines += ["The commits are compared with `benchstat` in `m1-compare.txt`.", ""]
    for run in dirs:
        lines += run_table(run)
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str]) -> None:
    if len(argv) == 2 and argv[0] == "shares":
        sys.exit(write_shares(Path(argv[1])))
    if len(argv) >= 2 and argv[0] == "table":
        sys.stdout.write(table([Path(a) for a in argv[1:]]))
        return
    sys.exit(USAGE)


if __name__ == "__main__":
    main(sys.argv[1:])
