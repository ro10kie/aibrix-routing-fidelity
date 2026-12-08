"""The table and the figure of routing cost against fleet size (docs/design.md,
section 5.15), from the CSV that benchstat writes for bench/run-fleet-bench.sh.

benchstat's CSV holds one block per package and unit: a `pkg:` line before a
package's blocks, then for each unit a line `,<file>,`, a line `,<unit>,CI`, and
one line per benchmark, `<name>,<median>,<CI>`, ended by a `geomean` line and a
blank line. Names lose the `Benchmark` prefix and keep the `-<GOMAXPROCS>` suffix.
The CI column is what benchstat prints after `±`: the larger of the two
one-sided widths of the 95 % confidence interval of the median, as a percentage
of the median rounded to a whole percent (`2%`; `0%` means under 0.5 %), `∞`
with fewer than 6 samples, or `?` when a bound's sign differs from the median's
(`PctRangeString`, `benchmath/sample.go` in golang.org/x/perf).

The default path is what the gateway runs at the shipped AIBRIX_ROUTING_CANDIDATE_K
of 64: every ready pod scored up to 64 pods (FleetRouting_Full), the candidate
stage above (CandidateSelection_ByK, e2e, K=64). Load-balance takes the stage too
above 64 pods, but ByK has no load-balance case, so its default path above 64 is
not measured here.

Usage: uv run python -m harness.fleetbench results/fleet-bench
"""

from __future__ import annotations

import csv
import re
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_K = 64
STRATEGIES = ("least-request", "load-balance", "prefix-cache")
DEFAULT_PATH_STRATEGIES = ("least-request", "prefix-cache")
PREFIX_MODES = ("estimate", "estimate-and-score", "full-score")

FULL = re.compile(r"^FleetRouting_Full/N=(\d+)/([\w-]+)$")
BYK = re.compile(r"^CandidateSelection_ByK/e2e/K=(\d+)/N=(\d+)/([\w-]+)$")
PREFIX = re.compile(r"^PrefixCandidateScores/kvSync=(true|false)/N=(\d+)/([\w-]+)$")


@dataclass(frozen=True)
class Stat:
    value: float  # the median, in the unit
    ci: str       # benchstat's ± as printed: "2%", "∞" or "?"


def _strip_procs(name: str) -> str:
    return re.sub(r"-\d+$", "", name)


def _ci(cell: str) -> str:
    cell = cell.strip()
    if cell in ("∞", "?") or re.fullmatch(r"\d+(\.\d+)?%", cell):
        return cell
    raise ValueError(f"unexpected CI {cell!r}")


def parse(text: str) -> dict[tuple[str, str], Stat]:
    """(benchmark name, unit) -> Stat, from benchstat's CSV. A name that appears
    twice for one unit is an error: the names here are unique across packages."""
    out: dict[tuple[str, str], Stat] = {}
    unit = None
    for row in csv.reader(text.splitlines()):
        if not row or not any(c.strip() for c in row):
            unit = None
            continue
        if len(row) == 1:  # goos:, pkg:, ... lines
            continue
        if row[0] == "" and len(row) >= 3 and row[2] == "CI":
            unit = row[1]
            continue
        if row[0] == "" or unit is None or row[0] == "geomean":
            continue
        key = (_strip_procs(row[0]), unit)
        if key in out:
            raise ValueError(f"{key} appears twice")
        if len(row) < 3:
            raise ValueError(f"no CI for {key}")
        out[key] = Stat(float(row[1]), _ci(row[2]))
    return out


def full_series(stats, strategy: str, unit: str = "sec/op") -> dict[int, Stat]:
    """N -> Stat for FleetRouting_Full of one strategy."""
    out = {}
    for (name, u), s in stats.items():
        m = FULL.match(name)
        if m and u == unit and m.group(2) == strategy:
            out[int(m.group(1))] = s
    return dict(sorted(out.items()))


def byk_series(stats, strategy: str, k: int = DEFAULT_K, unit: str = "sec/op") -> dict[int, Stat]:
    """N -> Stat for CandidateSelection_ByK e2e at K of one strategy."""
    out = {}
    for (name, u), s in stats.items():
        m = BYK.match(name)
        if m and u == unit and int(m.group(1)) == k and m.group(3) == strategy:
            out[int(m.group(2))] = s
    return dict(sorted(out.items()))


def default_series(stats, strategy: str, unit: str = "sec/op") -> dict[int, Stat]:
    """N -> Stat on the gateway's default path: full up to DEFAULT_K pods, the
    candidate stage at K = DEFAULT_K above."""
    full = {n: s for n, s in full_series(stats, strategy, unit).items() if n <= DEFAULT_K}
    stage = {n: s for n, s in byk_series(stats, strategy, DEFAULT_K, unit).items() if n > DEFAULT_K}
    return dict(sorted({**full, **stage}.items()))


def prefix_series(stats, kv_sync: bool, mode: str, unit: str = "sec/op") -> dict[int, Stat]:
    out = {}
    for (name, u), s in stats.items():
        m = PREFIX.match(name)
        if m and u == unit and m.group(1) == str(kv_sync).lower() and m.group(3) == mode:
            out[int(m.group(2))] = s
    return dict(sorted(out.items()))


def _us(s: Stat | None) -> str:
    return "–" if s is None else f"{s.value * 1e6:,.1f} ± {s.ci}"


def _count(s: Stat | None) -> str:
    return "–" if s is None else f"{s.value:,.0f}"


def _kib(s: Stat | None) -> str:
    return "–" if s is None else f"{s.value / 1024:,.1f}"


def _ratio(t: dict[int, Stat], n: int) -> str:
    """Time at n over time at the series' smallest N."""
    if n not in t or not t:
        return "–"
    return f"{t[n].value / t[min(t)].value:,.2f}×"


def table(stats, samples: int | None = None) -> str:
    """The Markdown tables: routing time, memory and allocations per decision
    against N, the ratio of time to the smallest N, and the prefix-cache scorer
    with KV-event sync off and on. `samples` is the number of rounds."""
    def route(label, fn, *args):
        return (label, fn(stats, *args), fn(stats, *args, "B/op"), fn(stats, *args, "allocs/op"))

    routes = [route(f"full, {st}", full_series, st) for st in STRATEGIES]
    routes += [route(f"default (K={DEFAULT_K}), {st}", default_series, st) for st in DEFAULT_PATH_STRATEGIES]
    sizes = sorted({n for _, t, _, _ in routes for n in t})
    n_text = f"n = {samples}" if samples else "n as in benchstat.txt"
    ci_text = (f"Medians, {n_text}. After ± is benchstat's 95 % confidence interval of the median: the larger "
               "one-sided width, in % of the median, rounded to a whole percent.")
    lines = [ci_text, ""]
    for label, t, b, a in routes:
        lines += [f"**{label}**", "", "| N | µs per decision | × N=" + str(min(t) if t else "–")
                  + " | KiB per decision | allocs per decision |", "|---:|---:|---:|---:|---:|"]
        for n in sizes:
            if n in t:
                lines.append(f"| {n} | {_us(t.get(n))} | {_ratio(t, n)} | {_kib(b.get(n))} | {_count(a.get(n))} |")
        lines.append("")
    lines += [f"The default path is every pod scored up to {DEFAULT_K} pods and the candidate stage "
              f"(`e2e`, K={DEFAULT_K}) above. Load-balance takes the stage too, but has no candidate-stage "
              "benchmark, so its default path above 64 is not measured.", ""]
    cols = [(kv, mode) for kv in (False, True) for mode in PREFIX_MODES]
    series = {c: prefix_series(stats, *c) for c in cols}
    psizes = sorted({n for s in series.values() for n in s})
    lines += ["**The prefix-cache scorer alone** (`PrefixCandidateScores`), µs per call. "
              "Its memory and allocations are in `benchstat.txt`.", "",
              "| N | " + " | ".join(f"kvSync={str(kv).lower()} {mode}" for kv, mode in cols) + " |",
              "|---:|" + "---:|" * len(cols)]
    for n in psizes:
        lines.append(f"| {n} | " + " | ".join(_us(series[c].get(n)) for c in cols) + " |")
    return "\n".join(lines) + "\n"


def figure(stats, path: Path) -> None:
    """Time per decision against N, log-log: the routing step (left), the
    prefix-cache scorer (right)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (left, right) = plt.subplots(1, 2, figsize=(11, 4.2))
    colors = {"least-request": "C0", "load-balance": "C1", "prefix-cache": "C2"}
    for st in STRATEGIES:
        s = full_series(stats, st)
        left.plot(list(s), [v.value * 1e6 for v in s.values()], "o-", color=colors[st], label=f"full, {st}")
    for st in DEFAULT_PATH_STRATEGIES:
        s = default_series(stats, st)
        left.plot(list(s), [v.value * 1e6 for v in s.values()], "s--", color=colors[st],
                  label=f"default (K={DEFAULT_K}), {st}")
    left.axvline(DEFAULT_K, color="0.6", lw=0.8, ls=":")
    left.set(xscale="log", yscale="log", xlabel="ready pods (N)", ylabel="µs per routing decision",
             title="Routing step, in process")
    left.legend(fontsize=8)
    for kv, ls in ((False, "-"), (True, "--")):
        for mode, mk in (("estimate", "o"), ("full-score", "s")):
            s = prefix_series(stats, kv, mode)
            right.plot(list(s), [v.value * 1e6 for v in s.values()], mk + ls,
                       label=f"kvSync={str(kv).lower()}, {mode}")
    right.set(xscale="log", yscale="log", xlabel="ready pods (N)", ylabel="µs per call",
              title="Prefix-cache scorer")
    right.legend(fontsize=8)
    for ax in (left, right):
        ax.grid(True, which="both", lw=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main(argv: list[str]) -> None:
    if len(argv) != 1:
        sys.exit("usage: python -m harness.fleetbench <results directory>")
    out = Path(argv[0])
    stats = parse((out / "benchstat.csv").read_text())
    meta = (out / "meta.txt").read_text() if (out / "meta.txt").exists() else ""
    m = re.search(r"^rounds: (\d+)$", meta, re.M)
    header = (f"Generated by `uv run python -m harness.fleetbench {out}` from `benchstat.csv`; "
              "the run's machine, toolchain and rounds are in `meta.txt`.\n\n")
    (out / "table.md").write_text(header + table(stats, int(m.group(1)) if m else None))
    figure(stats, out / "fleet-routing.png")
    print(f"wrote {out / 'table.md'} and {out / 'fleet-routing.png'}")


if __name__ == "__main__":
    main(sys.argv[1:])
