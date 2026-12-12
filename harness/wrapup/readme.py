"""The README's results table (docs/design.md, section 5.21, RD-A (a)).

One row for each part of the measured answer of section 5.5, in this order:
restart, eviction, lost events, the cost of a wrong route, the validation on
GPU engines, routing cost against fleet size, and the optimisation (#3818's
first change).

It reads committed files only, never runs/:

- rows 1-5: results/<experiment>/summary.json, written by
  `uv run python -m harness.wrapup summary <experiment>`;
- row 6: the cells of results/fleet-bench/table.md, and the commit and the
  machine from results/fleet-bench/meta.txt;
- row 7: the files named in OPTIMISATION (benchstat's comparison, the M1
  table with the commits and the machine, and the gateway-export table).
  The scrape and the export may be of two commits with the same tree, if
  SAME_TREE names the pair.

Each row prints one or two headline numbers and a one-sentence finding
(docs/design.md 5.21, "Decided on 2026-12-11"); the rest stays in the
summary or table that the row's last column names. The script only chooses
which numbers to print: every number is read from those files. A short
finding written here is guarded by the texts that the summary's own finding
must hold, as the hardware labels are. FINDING_MAX and HEADLINE_MAX are the
limits a row's finding and headline cell keep (tests/test_wrapup_readme.py).

`write_readme(path)` puts the table between the two markers of README.md;
`check_readme(path)` is true when the README's block is what `table()`
gives. Markers that are not there exactly once each, in order, or a
committed file that no longer reads as expected, is Stop(2).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import NamedTuple

from harness.wrapup import common
from harness.wrapup.common import Stop

START = "<!-- results-table:start -->"
END = "<!-- results-table:end -->"

FLEET_TABLE = "results/fleet-bench/table.md"
FLEET_META = "results/fleet-bench/meta.txt"


class OptimisationSources(NamedTuple):
    """The committed files row 7 reads, and nothing else."""
    compare: str  # benchstat's comparison of base and head
    table: str  # the M1 table: the commits and the machine
    export: str  # the gateway's export of engine histograms on a cluster


# Row 7's source, in one place: a new measurement of the pull request
# replaces it here. The switch also needs, or the row or the tests stop
# loudly: a gateway-export table whose base image is the new m1-table's base
# commit and whose head image is its head commit or the commit SAME_TREE
# gives for it (else Stop(2)); the expected values in the tests that pin
# pr12's text (tests/test_wrapup_readme.py:
# test_optimisation_row_reads_the_committed_tables, and the replace() strings
# of the tests that edit a copy); and the README's block regenerated. The
# finding's text says what the change is: check it too. A range of p or n in
# the comparison lengthens the headline cell, which
# test_every_row_keeps_to_the_limits checks.
OPTIMISATION = OptimisationSources(
    compare="results/scrape/pr12/m1-compare.txt",
    table="results/scrape/pr12/m1-table.md",
    export="results/gateway-export/pr12/table.md",
)


class SameTree(NamedTuple):
    """A commit the export was read at, and the WORKLOG.md entry (its heading)
    that records that it has the tree of the commit the scrape was measured at."""
    export_head: str
    date: str
    entry: str


# The scrape's head -> the export's head, where they are two commits with the
# same tree (docs/design.md 5.19, P1-J (a) and P1-K (a)). No file under
# results/ records a tree, so the pair is stated here with its source;
# test_same_tree_is_what_the_worklog_says reads that entry.
SAME_TREE = {
    "4d8f5a26424912b752e869f05745511afaef440c": SameTree(
        export_head="f93b23110d03f2b8586793c7b5279025b2214fb0",
        date="2026-12-12",
        entry="#3828: the cluster check at the new head passed"),
}

# A row's finding, and its headline cell, as rendered, stay within these
# many characters (tests/test_wrapup_readme.py checks every row).
FINDING_MAX = 150
HEADLINE_MAX = 250

HEADER = ("Part", "Finding", "Headline numbers (runs)", "AIBrix", "Hardware", "Table or summary")

# The AIBrix cell of a summary that lists no commit: why it lists none.
NO_AIBRIX = {"wrong-route": "none: no gateway in the path"}

# The hardware cell of each summary row: a short label, and the texts the
# summary's `hardware` must hold for the label to stay true (else Stop(2)).
# The full hardware is in the summary the row links to.
HARDWARE_LABEL = {
    "restart": ("local kind cluster, two vLLM 0.34.0 CPU engines, no GPU",
                ("kind cluster", "two vLLM 0.34.0 CPU engines", "no GPU")),
    "eviction": ("local kind cluster, two vLLM 0.34.0 CPU engines, no GPU",
                 ("kind", "cluster", "two vLLM 0.34.0 CPU engines", "no GPU")),
    "lost-events": ("local kind cluster, two vLLM 0.34.0 CPU engines, no GPU",
                    ("kind cluster", "two vLLM 0.34.0 CPU engines", "no GPU")),
    "wrong-route": ("one vLLM 0.34.0 engine on a Modal NVIDIA L4, one on an NVIDIA A100 80GB; no gateway",
                    ("NVIDIA L4", "NVIDIA A100 80GB", "Modal", "vllm-openai:v0.34.0", "no gateway")),
    "gpu-validation": ("two vLLM engines on Modal NVIDIA L4 GPUs; the gateway on the local kind cluster",
                       ("2 vLLM engines on Modal", "NVIDIA L4", "local kind cluster")),
}


# --- small helpers -----------------------------------------------------------

def _repo(repo: Path | None) -> Path:
    return common.REPO if repo is None else Path(repo)


def _read(repo: Path, name: str) -> str:
    p = repo / name
    if not p.is_file():
        raise Stop(2, f"{name} is not there; the README's results table reads it")
    return p.read_text(encoding="utf-8")


def _cell(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def _short(commit: str) -> str:
    return f"`{commit[:12]}`"


def _runs(n: int) -> str:
    return f"{n} run" if n == 1 else f"{n} runs"


def _item(value, text: str, runs: str) -> str:
    return f"**{value}**: {text} ({runs})"


def _link(name: str) -> str:
    return f"[`{name}`]({name})"


def _number(s: str) -> float:
    return float(s.replace(",", ""))


# --- rows 1-5: the summaries -------------------------------------------------

def load_summary(experiment: str, repo: Path | None = None) -> dict:
    """results/<experiment>/summary.json, checked against the summary's shape."""
    name = f"results/{experiment}/summary.json"
    data = json.loads(_read(_repo(repo), name))
    if problems := common.shape_problems(experiment, data):
        raise Stop(2, f"{name} does not have the summary's shape:\n" + "\n".join(problems))
    return data


def _pick(experiment: str, data: dict, index: int, *needs: str) -> dict:
    """The summary's headline item `index`, if its text still holds `needs`."""
    items = data["headline"]
    if index >= len(items):
        raise Stop(2, f"results/{experiment}/summary.json: no headline item {index + 1}; "
                      "update HEADLINES in harness/wrapup/readme.py")
    h = items[index]
    if missing := [t for t in needs if t not in h["text"]]:
        raise Stop(2, f"results/{experiment}/summary.json: headline item {index + 1} no longer holds {missing}; "
                      "update HEADLINES in harness/wrapup/readme.py")
    return h


def _group(experiment: str, pattern: str, text: str) -> tuple[str, ...]:
    m = re.search(pattern, text)
    if not m:
        raise Stop(2, f"results/{experiment}/summary.json: no {pattern!r} in {text!r}; "
                      "update HEADLINES in harness/wrapup/readme.py")
    return m.groups()


def _restart(data: dict) -> list[str]:
    a = _pick("restart", data, 0, "over-estimate after each in-place restart", "in every run")
    b = _pick("restart", data, 2, "runs that restart an engine with a request routed on stale entries",
              "against the fix", "so their 0 is 0 of 0")
    none, of = _group("restart", r"Under the fix, no request reached a restarted pod in (\d+) of the (\d+) runs",
                      b["text"])
    return [f"**{a['value']}**: over-estimate after each in-place restart, in {a['runs']} of {a['runs']} runs",
            _item(b["value"], f"runs with a request routed on stale entries after a restart, base against the fix; "
                              f"in {none} of the fix's {of}, no request reached a restarted pod", _runs(b["runs"]))]


def _eviction(data: dict) -> list[str]:
    a = _pick("eviction", data, 0, "eviction probes where the gateway's score on the routed pod equalled "
                                   "the engine's hit")
    b = _pick("eviction", data, 1, "runs where a reset of an awake, idle engine's prefix cache left exactly")
    (n,) = _group("eviction", r"left exactly (\d+) over-estimate", b["text"])
    return [_item(a["value"], "eviction probes where the gateway's score equalled the engine's hit", _runs(a["runs"])),
            _item(b["value"], f"runs where a reset of an awake, idle engine's cache left exactly {n} over-estimate",
                  _runs(b["runs"]))]


def _lost(data: dict) -> list[str]:
    a = _pick("lost-events", data, 0, "blackouts the connection notices (a reset) after which the gateway's "
                                      "connection to the engine was open again on a new local port",
              "at the harness's first or second poll", "an upper bound, not a reconnect time")
    _pick("lost-events", data, 0, f"in {a['runs']} of {a['runs']} runs")
    (bound,) = _group("lost-events", r"at most ([\d.]+) s after polling began", a["text"])
    (poll,) = _group("lost-events", r"polls every ([\d.]+) s", a["text"])
    b = _pick("lost-events", data, 1, "probes over-estimated under a half-open subscription",
              "which the gateway never noticed")
    # "by the second poll": at the first or second, as the summary says; "reopened": on a new local port.
    return [_item(a["value"], f"noticed blackouts, connection reopened by the second {poll} s poll, ≤ {bound} s "
                              "after polling began, not a reconnect time", _runs(a["runs"])),
            _item(b["value"], "probes over-estimated under a half-open subscription, which the gateway never "
                              "noticed", _runs(b["runs"]))]


def _wrong_route(data: dict) -> list[str]:
    out, first = [], None
    for i in (0, 1):
        h = _pick("wrong-route", data, i, "median of the per-pair differences in TTFT, a cold request (prefix not "
                                          "cached) minus a warm one")
        (gpu,) = _group("wrong-route", r"^([^:]+): ", h["text"])
        lengths = _group("wrong-route", r"at ([\d,]+) and ([\d,]+) tokens of prefix", h["text"])
        if first is None or lengths != first:
            text = (f"{gpu}: median of per-pair cold-minus-warm TTFT differences at {lengths[0]} and {lengths[1]} "
                    "tokens of prefix")
        else:
            text = f"{gpu}: likewise"
        first = first or lengths
        out.append(_item(h["value"], text, _runs(h["runs"])))
    return out


def _gpu(data: dict) -> list[str]:
    # One item: the outcomes that repeat the laptop's (items 2-4 of the summary:
    # stale requests after a restart, eviction probes matched, over-estimate per
    # reset) would add three numbers to a row of one or two (5.21, "Decided on
    # 2026-12-11"). The row's finding says they hold, guarded by SHORT_FINDING;
    # their numbers are in the summary the row links to.
    a = _pick("gpu-validation", data, 0, "runs valid on two vLLM engines on Modal NVIDIA L4 GPUs")
    return [_item(a["value"], a["text"], _runs(a["runs"]))]


# The headline items each summary row prints (docs/design.md 5.21,
# "Decided on 2026-12-11"); the summary holds them all.
HEADLINES = {
    "restart": _restart,
    "eviction": _eviction,
    "lost-events": _lost,
    "wrong-route": _wrong_route,
    "gpu-validation": _gpu,
}

# The finding of a summary row whose summary's own finding is longer than
# FINDING_MAX: a shorter sentence, with no number, and the texts the
# summary's finding must hold for it to stay true (else Stop(2)).
SHORT_FINDING = {
    "restart": ("A restarted engine's old index entries stay until its first event batch, and the gateway "
                "routes on them; the fix (#3774) removes the window",
                ("keeps its old index entries until its first event batch", "the gateway routes on them",
                 "the fix (#3774) removes the window")),
    "lost-events": ("Blackouts the connection notices are repaired from the engine's buffer or end in a cleared "
                    "view; a half-open subscription is never noticed",
                    ("Blackouts that the gateway's connection notices are repaired from the engine's buffer",
                     "or end in a cleared view", "a half-open KV-event subscription is never noticed")),
    "wrong-route": ("On an idle engine, a request routed to a pod without its prefix waits for its prefill; the "
                    "extra wait grows a little faster than linearly with length",
                    ("On an idle engine, a request routed to a pod without its prefix waits for the prefix's "
                     "prefill", "grows a little faster than linearly with the prefix length")),
    "gpu-validation": ("The laptop's restart, eviction and reset results hold on L4 GPUs; only the fixed gateway "
                       "ran, the restart was a stand-in's, async scheduling not read",
                       ("The laptop's restart, eviction and reset results hold on two vLLM engines on NVIDIA "
                        "L4 GPUs", "with the gateway at the pin, which contains the fix",
                        "only that gateway ran, not the base", "the restart was a stand-in's",
                        "whether async scheduling was on was not read")),
}


def finding(experiment: str, text: str) -> str:
    """The summary's finding, or its short version if the summary's still holds what that says."""
    if experiment not in SHORT_FINDING:
        return text
    short, needs = SHORT_FINDING[experiment]
    if missing := [t for t in needs if t not in text]:
        raise Stop(2, f"results/{experiment}/summary.json: its finding no longer holds {missing}; "
                      "update SHORT_FINDING in harness/wrapup/readme.py")
    return short


def summary_row(part: str, experiment: str, repo: Path | None = None) -> dict:
    data = load_summary(experiment, repo)
    return {
        "part": part,
        "finding": finding(experiment, data["finding"]),
        "headline": HEADLINES[experiment](data),
        "aibrix": (", ".join(_short(c) for c in data["aibrix"])
                   or NO_AIBRIX.get(experiment, "none recorded (see the summary)")),
        "hardware": hardware_label(experiment, data["hardware"]),
        "files": [f"results/{experiment}/summary.md"],
    }


def hardware_label(experiment: str, hardware: str) -> str:
    """The row's short hardware label, if the summary's hardware still holds what it says."""
    label, needs = HARDWARE_LABEL[experiment]
    if missing := [t for t in needs if t not in hardware]:
        raise Stop(2, f"results/{experiment}/summary.json: its hardware no longer holds {missing}; "
                      "update HARDWARE_LABEL in harness/wrapup/readme.py")
    return label + " (details in the summary)"


# --- row 6: routing cost against fleet size ----------------------------------

def table_section(text: str, heading: str) -> dict[int, list[str]]:
    """The rows of the Markdown table under the bold `heading` of
    results/fleet-bench/table.md: N -> the cells after N."""
    lines = text.split("\n")
    try:
        i = lines.index(f"**{heading}**")
    except ValueError:
        raise Stop(2, f"{FLEET_TABLE}: no section '{heading}'") from None
    rows: dict[int, list[str]] = {}
    for line in lines[i + 1:]:
        if line.startswith("**"):
            break
        if not line.startswith("|") or line.startswith("|---") or line.startswith("| N |"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows[int(cells[0])] = cells[1:]
    if not rows:
        raise Stop(2, f"{FLEET_TABLE}: section '{heading}' has no rows")
    return rows


def _median(cell: str) -> str:
    """'4,251.9 ± 1%' -> '4,251.9'."""
    m = re.fullmatch(r"([\d,]+(?:\.\d+)?) ± \d+%", cell)
    if not m:
        raise Stop(2, f"{FLEET_TABLE}: cell {cell!r} is not '<median> ± <n>%'")
    return m.group(1)


def fleet_row(part: str, repo: Path | None = None) -> dict:
    repo = _repo(repo)
    text = _read(repo, FLEET_TABLE)
    meta = _read(repo, FLEET_META)
    m = re.search(r"Medians, n = (\d+)\.", text)
    if not m:
        raise Stop(2, f"{FLEET_TABLE}: no 'Medians, n = <n>.' line")
    n = int(m.group(1))
    full = table_section(text, "full, least-request")
    balance = table_section(text, "full, load-balance")
    default = table_section(text, "default (K=64), least-request")
    lo, hi = min(full), max(full)
    try:
        full_lo, full_hi = _median(full[lo][0]), _median(full[hi][0])
        default_hi = _median(default[hi][0])
        growth = {name: rows[hi][1] for name, rows in (("least-request", full), ("load-balance", balance))}
        default_by_n = {size: _number(_median(cells[0])) for size, cells in default.items()}
    except (KeyError, IndexError) as e:
        raise Stop(2, f"{FLEET_TABLE}: no row or growth cell for N = {e.args[0]}") from None
    if not all(re.fullmatch(r"[\d,]+\.\d+×", g) for g in growth.values()):
        raise Stop(2, f"{FLEET_TABLE}: a growth cell at {hi:,} pods is not '<n>×': {growth}")
    # The time's growth from the smallest to the largest size, as a multiple of the pods' growth:
    # printed as measured (1.00× would be in proportion to the pods).
    if hi % lo:
        raise Stop(2, f"{FLEET_TABLE}: {hi:,} pods is not a whole multiple of {lo}")
    relative = {name: _number(g.rstrip("×")) / (hi // lo) for name, g in growth.items()}
    if not _number(default_hi) < _number(full_hi):
        raise Stop(2, f"{FLEET_TABLE}: the default path is not below the full path at {hi:,} pods")
    # "nearly flat above <peak> pods": the default path's slowest size, and within 20% above it
    peak = max(default_by_n, key=default_by_n.get)
    above = [v for size, v in default_by_n.items() if size > peak]
    if not above or max(above) > 1.2 * min(above):
        raise Stop(2, f"{FLEET_TABLE}: the default path is not nearly flat above its slowest size {peak}")
    ratio = _number(full_hi) / _number(default_hi)
    pods = f"{hi // lo:,}"  # the growth of the pods, from the table's N column
    a = re.search(r"^aibrix: ([0-9a-f]{40}), with (\S+)", meta, re.M)
    machine = re.search(r"^machine: (.+)$", meta, re.M)
    os_ = re.search(r"^os: (.+?)(?: \(.*\))?$", meta, re.M)
    if not (a and machine and os_):
        raise Stop(2, f"{FLEET_META}: no aibrix, machine or os line")
    return {
        "part": part,
        "finding": f"Scoring all pods: time grew {relative['least-request']:.2f}× and "
                   f"{relative['load-balance']:.2f}× the pods' growth (least-request, load-balance); the default "
                   f"least-request path is nearly flat above {peak}",
        "headline": [
            _item(f"{full_lo} → {full_hi} µs", f"per decision at {lo} and {hi:,} ready pods ({pods}× the pods), "
                  "every pod scored (least-request)", f"n = {n} per size"),
            _item(f"{default_hi} µs", f"at {hi:,} ready pods on the default path (K=64), "
                  f"{ratio:.1f}× less than every pod scored", f"n = {n}"),
        ],
        "aibrix": f"{_short(a.group(1))} with `{a.group(2)}`",
        "hardware": f"{machine.group(1)}, {os_.group(1)}; upstream's in-process Go benchmarks: no cluster, no "
                    "running gateway, no KV-event sync in the end-to-end cases",
        "files": [FLEET_TABLE],
    }


# --- row 7: the optimisation -------------------------------------------------

# A benchstat row: the change and its p and n, or "~" where benchstat found
# no significant difference (it prints "~ (p=0.143 n=10)" then), with or
# without a footnote mark after it ("~ (p=1.000 n=10) ¹").
COMPARE_LINE = re.compile(
    r"^PodMetricsScrape(?:-(\d+))?\s+.*?\s([+-]\d+\.\d+%|~) \(p=(\d\.\d+) n=(\d+)\)(?: [¹²³⁴⁵⁶⁷⁸⁹⁰]+)?$")
UNITS = ("sec/op", "B/op", "allocs/op")


def compare_changes(text: str, name: str | None = None) -> dict[str, list[tuple[int, str, str, str]]]:
    """benchstat's comparison (OPTIMISATION.compare): unit -> [(GOMAXPROCS, change, p, n)],
    the change being '~' for a row without a significant difference. A benchmark
    row that does not read as such, a unit without rows, or a GOMAXPROCS that one
    unit has and another lacks is Stop(2)."""
    name = name or OPTIMISATION.compare
    out: dict[str, list[tuple[int, str, str, str]]] = {}
    unit = None
    for line in text.split("\n"):
        u = re.search(r"│\s+(sec/op|B/op|allocs/op)\s+│", line)
        if u:
            unit = u.group(1)
            continue
        if not line.startswith("PodMetricsScrape"):
            continue
        m = COMPARE_LINE.match(line)
        if not (m and unit):
            raise Stop(2, f"{name}: a benchmark row that does not read as '<change> (p=… n=…)' or "
                          f"'~ (p=… n=…)': {line!r}")
        out.setdefault(unit, []).append((int(m.group(1) or 1), m.group(2), m.group(3), m.group(4)))
    for unit in UNITS:
        if not out.get(unit):
            raise Stop(2, f"{name}: no comparison lines for {unit}")
    procs = {unit: sorted(r[0] for r in out[unit]) for unit in UNITS}
    if len({tuple(v) for v in procs.values()}) != 1 or any(len(v) != len(set(v)) for v in procs.values()):
        raise Stop(2, f"{name}: the units are not compared at the same GOMAXPROCS, once each: {procs}")
    return out


def _significant(rows: list[tuple[int, str, str, str]]) -> list[tuple[int, str, str, str]]:
    return [r for r in rows if r[1] != "~"]


def _span(rows: list[tuple[int, str, str, str]]) -> str:
    """The changes of one unit as a range, lowest first: '-5.71% to -5.46%'."""
    changes = sorted((r[1] for r in rows), key=lambda c: float(c.rstrip("%")))
    return changes[0] if changes[0] == changes[-1] else f"{changes[0]} to {changes[-1]}"


def _procs(rows: list[tuple[int, str, str, str]]) -> str:
    return ", ".join(str(x) for x in sorted({r[0] for r in rows}))


def _one_or_range(values: list[str]) -> str:
    vals = sorted(set(values), key=float)
    return vals[0] if len(vals) == 1 else f"{vals[0]} to {vals[-1]}"


def _unit_text(rows: list[tuple[int, str, str, str]], what: str) -> str:
    """One unit's significant decreases as a range at their GOMAXPROCS, and the
    GOMAXPROCS where benchstat found no significant change."""
    changed, same = _significant(rows), [r for r in rows if r[1] == "~"]
    if not changed:
        return f"no significant change in {what} at GOMAXPROCS {_procs(same)}"
    text = f"**{_span(changed)}** {what} at GOMAXPROCS {_procs(changed)}"
    return text + (f", no significant change at {_procs(same)}" if same else "")


def changes_item(time: list[tuple[int, str, str, str]], size: list[tuple[int, str, str, str]]) -> str:
    """Time and bytes per scrape, each a range over GOMAXPROCS, with p and n (a range if they differ).
    A row without a significant change ('~') is named as such, never counted in a range."""
    procs = sorted({r[0] for r in time})
    if procs != sorted({r[0] for r in size}):
        raise Stop(2, f"{OPTIMISATION.compare}: time and bytes are not compared at the same GOMAXPROCS")
    p = _one_or_range([r[2] for r in time + size])
    n = _one_or_range([r[3] for r in time + size])
    if all(r[1] != "~" for r in time + size):
        return (f"**{_span(time)}** time, **{_span(size)}** bytes per scrape at GOMAXPROCS "
                f"{', '.join(str(x) for x in procs)} (p = {p}, n = {n} each)")
    # Longer than the row's usual item: test_every_row_keeps_to_the_limits says when it no longer fits.
    return f"{_unit_text(time, 'time')}; {_unit_text(size, 'bytes')} (per scrape; p = {p}, n = {n} each)"


def export_states(text: str, name: str | None = None) -> list[tuple[str, str, str]]:
    """(state, valid, differences) from the validity table of the gateway-export table.md."""
    rows = re.findall(r"^\| (S\d+) \| (yes|no) \| (\d+) \| [^|]* \|$", text, re.M)
    if not rows:
        raise Stop(2, f"{name or OPTIMISATION.export}: no state rows")
    return rows


WORDS = {1: "one", 2: "two", 3: "three", 4: "four"}


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def export_pods(text: str, name: str | None = None) -> int:
    """The number of engine pods in the readings of the gateway-export table.md:
    the pods named in each reading's 'histogram lines per engine pod' cell, the
    same in every reading."""
    cells = re.findall(r"^\| S\d+ \| (?:base|head) \| [^|]+ \| sha256:[0-9a-f]+ \| ([^|]+) \|", text, re.M)
    pods = {frozenset(re.findall(r"(\S+) \d+(?:,|$)", c.strip())) for c in cells}
    if len(pods) != 1 or not next(iter(pods)):
        raise Stop(2, f"{name or OPTIMISATION.export}: the readings do not name the same engine pods")
    return len(next(iter(pods)))


def export_sessions(text: str, name: str | None = None) -> int:
    """The number of sessions the gateway-export table.md was made from (its --session arguments)."""
    sessions = re.findall(r"--session (\S+)", text)
    if not sessions:
        raise Stop(2, f"{name or OPTIMISATION.export}: no --session in its 'Made by' line")
    return len(set(sessions))


def optimisation_commits(scrape: dict[str, str], export: dict[str, str]) -> str:
    """Row 7's AIBrix cell, from the base and head commits of the scrape and of
    the export: one base; one head, or the two heads that SAME_TREE pairs."""
    base, head = _short(scrape["base"]), _short(scrape["head"])
    if export == scrape:
        return f"{base} (base) against {head} (head)"
    same = SAME_TREE.get(scrape["head"])
    if export.get("base") != scrape["base"] or same is None or export.get("head") != same.export_head:
        raise Stop(2, f"{OPTIMISATION.export}: its images are not the commits of {OPTIMISATION.table}, nor is its "
                      "head the commit that SAME_TREE gives for that table's head")
    return (f"{base} (base) against the head: {head} (scrape) and {_short(same.export_head)} (export), two commits "
            f"with the same tree (`WORKLOG.md`, {same.date})")


def optimisation_row(part: str, repo: Path | None = None) -> dict:
    repo = _repo(repo)
    src = OPTIMISATION
    compare = compare_changes(_read(repo, src.compare), src.compare)
    m1 = _read(repo, src.table)
    export = _read(repo, src.export)
    for unit, rows in compare.items():
        if not all(r[1].startswith("-") for r in _significant(rows)):
            raise Stop(2, f"{src.compare}: not every significant {unit} change is a decrease")
    # The finding says a scrape is cheaper: every time row must be a significant decrease.
    if same := [r[0] for r in compare["sec/op"] if r[1] == "~"]:
        raise Stop(2, f"{src.compare}: no significant change in sec/op at GOMAXPROCS {same}; "
                      "the finding 'makes a scrape cheaper' does not hold there")
    commits = dict(re.findall(r"^### m1-[0-9a-f]+ \((base|head)\)\n\n- aibrix: ([0-9a-f]{40})", m1, re.M))
    if set(commits) != {"base", "head"}:
        raise Stop(2, f"{src.table}: no aibrix line for the base and the head")
    images = dict(re.findall(r"^- (base|head): `aibrix/gateway-plugins:([0-9a-f]{40})`", export, re.M))
    aibrix = optimisation_commits(commits, images)
    states = export_states(export, src.export)
    valid = sum(1 for s in states if s[1] == "yes")
    diffs = sum(int(s[2]) for s in states)
    if "**Evidence passes**: both states valid and no difference in either: yes." not in export:
        raise Stop(2, f"{src.export}: the evidence does not pass")
    gce = re.search(r"^- gce: ([^,]+), [^,]+, cpu platform ([^,]+),", m1, re.M)
    machine = re.search(r"^- machine: .*?, (\d+ CPUs online), (\d+) thread\(s\) per core, ([\d.]+ GiB)$", m1, re.M)
    node = re.search(r"node: kubelet (v[\d.]+), .*?, (arm64|amd64); engines: .*?image (\S+)$", export, re.M)
    if not (gce and machine and node):
        raise Stop(2, f"{src.table} or {src.export}: no machine or cluster line")
    if machine.group(2) != "1":
        raise Stop(2, f"{src.table}: {machine.group(2)} threads per core; the row's 'SMT off' needs 1")
    pods, sessions = export_pods(export, src.export), export_sessions(export, src.export)
    return {
        "part": part,
        "finding": "#3818's first change (#3828: parse bucket bounds twice per export, not four times) makes a "
                   "scrape cheaper and leaves the gateway's export unchanged",
        "headline": [
            changes_item(compare["sec/op"], compare["B/op"]),
            _item(f"{valid} of {len(states)} states valid, {diffs} differences",
                  "the gateway's export of engine histograms, base vs head", _count(sessions, "session")),
        ],
        "aibrix": aibrix,
        "hardware": f"GCP {gce.group(1)} ({gce.group(2)}, {machine.group(1)}, {machine.group(2)} thread per core: "
                    f"SMT off, {machine.group(3)}) for the "
                    f"scrape; local kind cluster ({node.group(2)}, Kubernetes {node.group(1)}) with "
                    f"{WORDS.get(pods, str(pods))} vLLM CPU engine{'' if pods == 1 else 's'} ({node.group(3)}) for the export",
        "files": list(src),
    }


# --- the table ---------------------------------------------------------------

# (part, how the row is made, its argument), in the order of 5.21 RD-A (a).
ROWS = (
    ("Restart inside the same pod (#3728) and its fix (#3774)", "summary", "restart"),
    ("Cache eviction, and a reset of an awake, idle engine's cache", "summary", "eviction"),
    ("Lost KV events", "summary", "lost-events"),
    ("The cost of a wrong route", "summary", "wrong-route"),
    ("Validation on GPU engines", "summary", "gpu-validation"),
    ("Routing cost against fleet size", "fleet", None),
    ("Optimisation: #3818's first change", "optimisation", None),
)


def rows(repo: Path | None = None) -> list[dict]:
    out = []
    for part, kind, arg in ROWS:
        if kind == "summary":
            out.append(summary_row(part, arg, repo))
        elif kind == "fleet":
            out.append(fleet_row(part, repo))
        else:
            out.append(optimisation_row(part, repo))
    return out


def render_row(row: dict) -> str:
    cells = (row["part"], row["finding"], "<br>".join(row["headline"]), row["aibrix"],
             row["hardware"], "<br>".join(_link(f) for f in row["files"]))
    return "| " + " | ".join(_cell(c) for c in cells) + " |"


def row_lengths(row: dict) -> dict[str, int]:
    """Characters of the rendered row, of its finding cell and of its headline cell."""
    return {"row": len(render_row(row)), "finding": len(_cell(row["finding"])),
            "headline": len(_cell("<br>".join(row["headline"])))}


def table(repo: Path | None = None) -> str:
    """The README's block between the markers (without them), ending in a newline."""
    lines = [
        "<!-- Made by `uv run python -m harness.wrapup readme`; checked by "
        "tests/test_wrapup_readme.py. Do not edit by hand. -->",
        "",
        "One row for each part of the measured answer (`docs/design.md`, section 5.5). The first five rows "
        "read each experiment's `summary.json`, which `uv run python -m harness.wrapup summary <experiment>` "
        "wrote from the run files under `runs/` (not committed; the summary lists their names and sha256). "
        "The last two read the committed tables named in the last column. Each row prints one or two "
        "headline numbers; the rest are in that summary or table. AIBrix commits are shortened to "
        "12 characters; the summaries and tables give them in full.",
        "",
        "| " + " | ".join(HEADER) + " |",
        "|" + "---|" * len(HEADER),
    ]
    lines += [render_row(r) for r in rows(repo)]
    return "\n".join(lines) + "\n"


# --- the README --------------------------------------------------------------

def _split(text: str, name: str = "README.md") -> tuple[str, str, str]:
    """(before and START, the block, END and after)."""
    if text.count(START) != 1 or text.count(END) != 1 or text.index(START) > text.index(END):
        raise Stop(2, f"{name}: the results-table markers are not there exactly once each, start before end")
    a = text.index(START) + len(START)
    b = text.index(END)
    return text[:a], text[a:b], text[b:]


def block(repo: Path | None = None) -> str:
    """What goes between the markers: the table, with an empty line after it
    so that the end marker cannot be read as part of the table."""
    return "\n" + table(repo) + "\n"


def write_readme(path: Path | str, repo: Path | None = None) -> None:
    path = Path(path)
    head, _, tail = _split(path.read_text(encoding="utf-8"), path.name)
    path.write_text(head + block(repo) + tail, encoding="utf-8")


def check_readme(path: Path | str, repo: Path | None = None) -> bool:
    path = Path(path)
    _, current, _ = _split(path.read_text(encoding="utf-8"), path.name)
    return current == block(repo)
