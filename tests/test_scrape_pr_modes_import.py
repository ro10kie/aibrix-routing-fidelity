"""Tests of the comparison of modes of a pull request's benchmark at the head
only (docs/design.md 5.24, R4-L; harness/scrapeimport.py compare_modes,
harness/scrapebench.py has_modes, modes_compare_name and head_part): when
every sub-benchmark names a mode, the import runs `benchstat -col /mode` on
the head's raw file and places its output beside the run directories, and
the table's third part names it; without such names nothing changes, which
the committed pull requests' tables show byte for byte.

The archives are tests/test_scrape_pr_head_import.py's, with the bound
benchmark's raw lines (one round of `BenchmarkPodMetricsScrapeBound` at the
variant of task 6, part B, on the laptop, the payload of one engine; no
result) repeated for ten rounds; Go is faked as there."""

import re

import pytest

from harness import scrapebench as sb
from harness import scrapeimport as si
from tests.test_scrape_pr_head_import import (COMMITTED, HB, HB_RAW, head_round_lines, placed_tree,  # noqa: F401
                                              with_head)
from tests.test_scrape_pr_import import (BASE_RUN, HEAD_RUN, NAME, CommittedBenchstat, _committed_raw,  # noqa: F401
                                         do_import, make_pr_archive, table_fake, tree)
from tests.test_scrape_pr_second_import import _and, benchstat_calls
from tests.test_scrapeimport import FakeTools, laptop_identity, repo  # noqa: F401

BOUND = "BenchmarkPodMetricsScrapeBound"
BOUND_FILE = "pkg/cache/pod_metrics_scrape_bound_benchmark_test.go"
BOUND_RAW = f"raw-{BOUND}.txt"
MODES = f"m1-compare-{BOUND}-modes.txt"

# One round's result lines of one engine's payload, as the benchmark prints
# them (runs/pr3818-4/tmp-6/round1.txt, its first 11 lines).
BOUND_LINES = """\
BenchmarkPodMetricsScrapeBound/engines=1/mode=closed/pattern=unchanged         	    1537	    794548 ns/op	         0 kept	     36190 read-B	  496259 B/op	   12295 allocs/op
BenchmarkPodMetricsScrapeBound/engines=1/mode=closed/pattern=request_end       	    1503	    791935 ns/op	         0 kept	     36190 read-B	  496412 B/op	   12297 allocs/op
BenchmarkPodMetricsScrapeBound/engines=1/mode=64KiB/pattern=unchanged          	    3696	    305055 ns/op	         1.000 kept	     36190 read-B	  142775 B/op	    2380 allocs/op
BenchmarkPodMetricsScrapeBound/engines=1/mode=64KiB/pattern=request_end        	    1684	    725518 ns/op	         1.000 kept	     36190 read-B	  483009 B/op	   10828 allocs/op
BenchmarkPodMetricsScrapeBound/engines=1/mode=128KiB/pattern=unchanged         	    3663	    307150 ns/op	         1.000 kept	     36190 read-B	  143733 B/op	    2392 allocs/op
BenchmarkPodMetricsScrapeBound/engines=1/mode=128KiB/pattern=request_end       	    1686	    740847 ns/op	         1.000 kept	     36190 read-B	  483830 B/op	   10839 allocs/op
BenchmarkPodMetricsScrapeBound/engines=1/mode=256KiB/pattern=unchanged         	    3674	    305560 ns/op	         1.000 kept	     36190 read-B	  143739 B/op	    2392 allocs/op
BenchmarkPodMetricsScrapeBound/engines=1/mode=256KiB/pattern=request_end       	    1695	    729584 ns/op	         1.000 kept	     36190 read-B	  484036 B/op	   10840 allocs/op
BenchmarkPodMetricsScrapeBound/engines=1/mode=64KiB/pattern=heap               	       7	 165448869 ns/op	     97031 heap-alloc-B/cache	    210265 heap-inuse-B/cache	     36190 read-B
BenchmarkPodMetricsScrapeBound/engines=1/mode=128KiB/pattern=heap              	       7	 164661482 ns/op	     97035 heap-alloc-B/cache	    205514 heap-inuse-B/cache	     36190 read-B
BenchmarkPodMetricsScrapeBound/engines=1/mode=256KiB/pattern=heap              	       7	 165203351 ns/op	     97016 heap-alloc-B/cache	    211611 heap-inuse-B/cache	     36190 read-B
"""


def bound_raw_text(lines=BOUND_LINES) -> str:
    """The head's raw file as the runner appends ten rounds: per round the
    binary's header, the result lines and PASS."""
    head = "goos: linux\ngoarch: amd64\npkg: github.com/vllm-project/aibrix/pkg/cache\ncpu: Intel(R) Xeon(R) CPU @ 2.60GHz\n"
    return "".join(head + lines + "PASS\n" for _ in range(10))


def with_bound(lines=BOUND_LINES):
    """with_head for the bound benchmark in pkg/cache, its raw file the lines above."""
    def mutate(stage):
        with_head(BOUND, BOUND_FILE, raw=False)(stage)
        (stage / HEAD_RUN / BOUND_RAW).write_text(bound_raw_text(lines))
    return mutate


# --- has_modes, modes_compare_name ---------------------------------------------

def test_has_modes_needs_a_mode_part_in_every_sub_benchmark():
    assert sb.has_modes(["engines=1/mode=closed/pattern=unchanged", "engines=8/mode=256KiB/pattern=heap"])
    assert sb.has_modes(["mode=x"])
    assert not sb.has_modes(["engines=1/mode=closed/pattern=unchanged", "engines=1/pattern=unchanged"])
    assert not sb.has_modes([""])  # a benchmark without sub-benchmarks
    assert not sb.has_modes([])
    assert not sb.has_modes(["engines=1/xmode=closed", "modes=a"])
    assert not sb.has_modes(["unchanged", "generating", "request_end", "all"])
    assert sb.modes_compare_name(BOUND) == MODES


# --- The import ---------------------------------------------------------------------

def test_a_benchmark_with_modes_gets_its_comparison_placed_and_named_in_the_table(tmp_path, repo, capsys):
    tools = CommittedBenchstat()
    do_import(repo, make_pr_archive(tmp_path, repo, _and(_committed_raw, with_bound())), tools)
    placed = repo[0] / "results" / "scrape" / NAME
    assert tree(repo) == placed_tree(head_extra={BOUND_RAW}, top_extra=(MODES,))
    calls = benchstat_calls(tools)
    # The five calls of a pull request (two runs' text and CSV, the
    # comparison of the commits), and the modes in the head's run directory.
    assert len(calls) == 6
    assert calls[-1] == (["go", "run", si.BENCHSTAT, "-col", "/mode", BOUND_RAW], HEAD_RUN, {"GOTOOLCHAIN": "local"})
    assert (placed / MODES).read_text() == f"benchstat (fake) -col /mode {BOUND_RAW}\n"
    text = (placed / "m1-table.md").read_text()
    part = text[text.index(f"## The benchmark at the head only: `{BOUND}`"):]
    assert (f"- the comparison of the modes: `{MODES}` beside the run directories, `benchstat -col /mode "
            f"{BOUND_RAW}` in {HEAD_RUN}: the modes as columns, the rest of each name as rows\n") in part
    # Every sub-benchmark and its own metrics are in the third part as before.
    assert "| engines=1/mode=closed/pattern=unchanged | 10 | ns per op | 794,548 | 794,548 | 794,548 |" in part
    assert "|  |  | kept | 0 | 0 | 0 |" in part
    assert "|  |  | heap-alloc-B/cache | 97,031 | 97,031 | 97,031 |" in part
    capsys.readouterr()
    sb.main(["pr-table", str(placed / BASE_RUN), str(placed / HEAD_RUN)])
    assert capsys.readouterr().out == text


def test_a_benchmark_without_modes_gets_no_comparison_and_the_table_it_had(tmp_path, repo):
    tools = CommittedBenchstat()
    do_import(repo, make_pr_archive(tmp_path, repo, _and(_committed_raw, with_head())), tools)
    assert tree(repo) == placed_tree(head_extra={HB_RAW})
    assert not any("-col" in c for c, _, _ in benchstat_calls(tools))
    assert "comparison of the modes" not in (repo[0] / "results" / "scrape" / NAME / "m1-table.md").read_text()


def test_a_benchmark_with_modes_in_some_names_only_gets_no_comparison(tmp_path, repo, table_fake):
    lines = BOUND_LINES.replace("engines=1/mode=64KiB/pattern=heap", "engines=1/pattern=heap")
    tools = FakeTools()
    do_import(repo, make_pr_archive(tmp_path, repo, with_bound(lines)), tools)
    assert tree(repo) == placed_tree(head_extra={BOUND_RAW})
    assert not any("-col" in c for c, _, _ in benchstat_calls(tools))


def test_the_comparison_of_the_modes_is_scanned_before_anything_is_placed(tmp_path, repo, table_fake):
    class LeaksAPath(FakeTools):
        def __call__(self, cmd, cwd=None, env=None):
            out = super().__call__(cmd, cwd, env)
            if "-col" in cmd:
                out.stdout = b"benchstat of /Users/someone/raw.txt\n"
            return out

    with pytest.raises(si.Stop, match=re.escape(f"{MODES}:1: path /Users/")) as e:
        do_import(repo, make_pr_archive(tmp_path, repo, with_bound()), LeaksAPath())
    assert e.value.code == 2
    assert tree(repo) == []


def test_a_failing_comparison_of_the_modes_stops_the_import(tmp_path, repo, table_fake):
    class Fails(FakeTools):
        def __call__(self, cmd, cwd=None, env=None):
            if "-col" in cmd:
                return si.run_command(["sh", "-c", "echo benchstat failed >&2; exit 1"])
            return super().__call__(cmd, cwd, env)

    with pytest.raises(si.Stop, match="benchstat failed") as e:
        do_import(repo, make_pr_archive(tmp_path, repo, with_bound()), Fails())
    assert e.value.code == 1
    assert tree(repo) == []


# --- The table ----------------------------------------------------------------------

def test_head_part_names_the_comparison_only_for_modes(tmp_path):
    run = tmp_path / HEAD_RUN
    run.mkdir()
    (run / "meta.txt").write_text(f"head benchmark: {BOUND} in {BOUND_FILE}, sha256 {'1' * 64}\n")
    (run / BOUND_RAW).write_text(bound_raw_text())
    part = sb.head_part(run, BOUND)
    assert part[6].startswith(f"- the comparison of the modes: `{MODES}`")
    assert part[5].startswith("- rounds: ")
    assert part[7] == ""
    (run / BOUND_RAW).write_text(bound_raw_text(BOUND_LINES.replace("/mode=", "/bound=")))
    assert not any("comparison of the modes" in x for x in sb.head_part(run, BOUND))


# --- Item 11: a bundle without modes gives the committed table, byte for byte ------------

@pytest.mark.parametrize("pr,base,head", [("pr4", "m1-09b0f620", "m1-457177cf")])
def test_the_committed_table_of_pr4_regenerates_byte_for_byte(pr, base, head):
    dirs = [COMMITTED / pr / base, COMMITTED / pr / head]
    assert sb.pr_table(dirs) == (COMMITTED / pr / "m1-table.md").read_text()
    name = sb.head_name_of(dirs)
    assert name == "BenchmarkScrapeCacheMemory"
    subs = sb.result_metrics((dirs[1] / sb.second_raw_name(name)).read_text(), name, benchmem=False)
    assert not sb.has_modes(subs)
    assert not (COMMITTED / pr / sb.modes_compare_name(name)).exists()
