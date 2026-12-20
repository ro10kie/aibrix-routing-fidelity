"""Tests of a pull request's second benchmark in the import
(harness/scrapeimport.py: read_pull_request's `second benchmark:` line, the
run directories' file sets, check_second, compare_second) and in the table
(harness/scrapebench.py: second_results, parse_compare, second_part,
second_name_of, pr_table's second part); docs/design.md 5.23, P3-B (b).

The archives are tests/test_scrape_pr_import.py's pull-request stage with
the second benchmark's BUNDLE line, meta.txt lines and raw files added as
bench/run-scrape-bench.sh writes them; Go is faked as there."""

import hashlib
import re
import subprocess
from pathlib import Path

import pytest

from harness import scrapebench as sb
from harness import scrapeimport as si
# The pull-request import's fixtures, fakes and mutators (the autouse
# laptop_identity among them).
from tests.test_scrape_pr_import import (BASE, BASE_RUN, HEAD, HEAD_RUN, NAME, PR_RUN_FILES, ROOT, URL,  # noqa: F401
                                         CommittedBenchstat, _bundle, _committed_raw, _pr_runs, do_import,
                                         make_pr_archive, table_fake, tree)
from tests.test_scrapeimport import (STAMP, FakeTools, _edit, build_stage, laptop_identity, pack, repo,  # noqa: F401
                                     write_sums)

SECOND = "BenchmarkBuildMetricLabels"
FILE = "pkg/metrics/metrics_labels_benchmark_test.go"
PKG = "pkg/metrics"
SUBS = ("no_containers", "plain_50_env", "plain_100_env", "roleset_100_env")
RAW = f"raw-{SECOND}.txt"
FILE_SUM = hashlib.sha256(b"package metrics\n\nfunc BenchmarkBuildMetricLabels(b *testing.B) {\n").hexdigest()
OTHER_SUM = "ab" * 32
BIN_SUM = "ef" * 32
ARCHIVE = f"rf-scrape-m1-{STAMP}.tar.gz"
COPIED = f"copied from the head {HEAD[:8]}"
OWN = "the base's own, the same as the head's"
ORDER = (f"interleaved (M1_ORDER=interleaved): every round runs every commit, odd rounds {BASE[:8]} {HEAD[:8]}, "
         f"even rounds {HEAD[:8]} {BASE[:8]}")
# An unknown second benchmark: measured, checked and compared, no differences.
UNKNOWN = "BenchmarkParseFamilies"
UNKNOWN_FILE = "pkg/metrics/parse_benchmark_test.go"


def raw_text(name: str, counts: dict[str, int]) -> str:
    """A second benchmark's raw file as the runner appends it: per round the
    binary's stdout (header, one result per sub-benchmark, PASS); `counts`
    gives the number of results of each sub-benchmark ("" for none)."""
    lines = []
    for r in range(max(counts.values(), default=1)):
        lines += ["goos: linux", "goarch: amd64", f"pkg: github.com/vllm-project/aibrix/{PKG}",
                  "cpu: Intel(R) Xeon(R) CPU @ 2.60GHz"]
        for i, (sub, n) in enumerate(counts.items()):
            if r < n:
                full = f"{name}/{sub}" if sub else name
                lines.append(f"{full:<44}\t{1000000 + r:>8d}\t{697.5 + 100 * i + r / 10:>12.1f} ns/op\t"
                             f"{1104 + 100 * i:>8d} B/op\t{12 + i:>8d} allocs/op")
        lines.append("PASS")
    return "\n".join(lines) + "\n"


def second_lines(commit: str, role: str, name=SECOND, file=FILE, origin=None, digest=FILE_SUM) -> list[str]:
    """The three meta.txt lines the runner writes after `profile:`."""
    origin = origin or ("the head's own" if role == "head" else COPIED)
    return [f"second benchmark: {name} in {file}, sha256 {digest}, {origin}",
            f"second binary: {commit[:8]} ./{Path(file).parent.as_posix()}/ go1.22.6, sha256 {BIN_SUM}",
            f"second rounds: 10; each: -test.run '^$' -test.bench '^{name}$' -test.count 1 -test.cpu 1 "
            f"-test.benchmem, default -test.benchtime (1s); order {ORDER}; after the profiles; into raw-{name}.txt"]


def round_lines() -> list[str]:
    """`second round <r>:` for each of the 10 rounds, odd rounds base first."""
    return [f"second round {r}: 12:40:00Z, load 0.10 0.20 0.30, steal_ticks 5, apt/dpkg processes 0; order "
            + (f"{BASE[:8]} {HEAD[:8]}" if r % 2 else f"{HEAD[:8]} {BASE[:8]}") for r in range(1, 11)]


def add_meta(meta: Path, extra: list[str], rounds: list[str]) -> None:
    lines = []
    for line in meta.read_text().splitlines():
        if line.startswith("done: "):
            lines += rounds
        lines.append(line)
        if line.startswith("profile: "):
            lines += extra
    meta.write_text("\n".join(lines) + "\n")


def with_second(name=SECOND, file=FILE, subs=SUBS, base_origin=None, base_sum=FILE_SUM, head_sum=FILE_SUM,
                base_counts=None, head_counts=None, bundle=True, meta=True, raw=True):
    """The stage as the machine packs a run with a second benchmark: BUNDLE's
    line, each run's meta.txt lines and raw file (10 results of each
    sub-benchmark unless `*_counts` say otherwise)."""
    def mutate(stage):
        if bundle:
            _bundle(f"head url: {URL}\n", f"head url: {URL}\nsecond benchmark: {file} {name}\n")(stage)
        for run, commit, role, origin, digest, counts in (
                (BASE_RUN, BASE, "base", base_origin, base_sum, base_counts),
                (HEAD_RUN, HEAD, "head", None, head_sum, head_counts)):
            if meta:
                add_meta(stage / run / "meta.txt", second_lines(commit, role, name, file, origin, digest),
                         round_lines())
            if raw:
                (stage / run / f"raw-{name}.txt").write_text(
                    raw_text(name, counts if counts is not None else {s: 10 for s in subs}))
    return mutate


def _and(*mutators):
    def mutate(stage):
        for m in mutators:
            m(stage)
    return mutate


def _lines(run_name, change):
    """meta.txt of one run, its lines changed by `change(lines) -> lines`."""
    def mutate(stage):
        p = stage / run_name / "meta.txt"
        p.write_text("\n".join(change(p.read_text().splitlines())) + "\n")
    return mutate


def _drop(run_name, key):
    return _lines(run_name, lambda lines: [x for x in lines if not x.startswith(f"{key}: ")])


def _twice(run_name, key):
    return _lines(run_name, lambda lines: [y for x in lines for y in ([x, x] if x.startswith(f"{key}: ") else [x])])


def _raw(run_name, text):
    def mutate(stage):
        (stage / run_name / RAW).write_text(text)
    return mutate


class SecondBenchstat(CommittedBenchstat):
    """CommittedBenchstat, but benchstat's CSV of the second benchmark (run
    in the stage, on the two raw files) is `csv_text`."""

    def __init__(self, csv_text, **kw):
        super().__init__(**kw)
        self.csv_text = csv_text

    def __call__(self, cmd, cwd=None, env=None):
        if cmd[:4] == ["go", "run", si.BENCHSTAT, "-format"] and cwd.name == "rf-scrape-result":
            self.calls.append((cmd, cwd, env or {}))
            return subprocess.CompletedProcess(cmd, 0, self.csv_text.encode(), b"")
        return super().__call__(cmd, cwd, env)


# benchstat -format csv of the base's raw file against the head's, 10 results
# of each sub-benchmark each (benchstat's two-column shape).
CSV = """goos: linux
goarch: amd64
pkg: github.com/vllm-project/aibrix/pkg/metrics
cpu: Intel(R) Xeon(R) CPU @ 2.60GHz
,base,,head,,,
,sec/op,CI,sec/op,CI,vs base,P
BuildMetricLabels/no_containers,6.975e-07,1%,1.512e-07,2%,-78.32%,p=0.000 n=10
BuildMetricLabels/plain_50_env,8.208e-07,1%,2.546e-07,1%,-68.98%,p=0.000 n=10
BuildMetricLabels/plain_100_env,9.731e-07,2%,3.512e-07,1%,-63.91%,p=0.000 n=10
BuildMetricLabels/roleset_100_env,1.2034e-06,1%,4.012e-07,3%,-66.66%,p=0.000 n=10
geomean,8.986e-07,,2.687e-07,,-70.10%,

,base,,head,,,
,B/op,CI,B/op,CI,vs base,P
BuildMetricLabels/no_containers,1104,0%,336,0%,-69.57%,p=0.000 n=10
BuildMetricLabels/plain_50_env,1204,0%,436,0%,-63.79%,p=0.000 n=10
BuildMetricLabels/plain_100_env,1304,0%,536,0%,-58.90%,p=0.000 n=10
BuildMetricLabels/roleset_100_env,1404,0%,636,0%,-54.70%,p=0.000 n=10
geomean,1251,,469.3,,-62.49%,

,base,,head,,,
,allocs/op,CI,allocs/op,CI,vs base,P
BuildMetricLabels/no_containers,12,0%,4,0%,-66.67%,p=0.000 n=10
BuildMetricLabels/plain_50_env,13,0%,4,0%,-69.23%,p=0.000 n=10
BuildMetricLabels/plain_100_env,14,0%,4,0%,-71.43%,p=0.000 n=10
BuildMetricLabels/roleset_100_env,15,0%,5,0%,-66.67%,p=0.000 n=10
geomean,13.45,,4.229,,-68.56%,
"""

UNKNOWN_CSV = """goos: linux
,base,,head,,,
,sec/op,CI,sec/op,CI,vs base,P
ParseFamilies/small,6.975e-07,1%,6.981e-07,1%,~,p=0.912 n=10
ParseFamilies/large,1.5e-05,2%,1.4e-05,1%,-6.67%,p=0.000 n=10
geomean,3.234e-06,,3.126e-06,,-3.34%,

,base,,head,,,
,B/op,CI,B/op,CI,vs base,P
ParseFamilies/small,1104,0%,1104,0%,~,p=1.000 n=10 ¹
ParseFamilies/large,20480,0%,20480,0%,~,p=1.000 n=10 ¹
geomean,4755,,4755,,+0.00%,

,base,,head,,,
,allocs/op,CI,allocs/op,CI,vs base,P
ParseFamilies/small,12,0%,12,0%,~,p=1.000 n=10 ¹
ParseFamilies/large,200,0%,200,0%,~,p=1.000 n=10 ¹
geomean,48.99,,48.99,,+0.00%,
"""


def benchstat_calls(tools) -> list[tuple[list[str], str, dict]]:
    return [(c, cwd.name, env) for c, cwd, env in tools.calls if c[:3] == ["go", "run", si.BENCHSTAT]]


def pr_tree(run_extra=(), top_extra=()) -> list[str]:
    """What tree() lists after a pull request's import, written out."""
    runs = [f"{NAME}/{run}" for run in (BASE_RUN, HEAD_RUN)]
    files = [f"{r}/{f}" for r in runs for f in PR_RUN_FILES | set(run_extra)]
    return sorted([NAME] + runs + files + [f"{NAME}/{f}" for f in ("m1-compare.txt", "m1-table.md", *top_extra)])


# --- A complete archive with a second benchmark --------------------------------

def test_a_pull_request_with_a_second_benchmark_is_imported_and_placed(tmp_path, repo, capsys):
    """The real pull-request table: the raw files in both run directories,
    the comparison's text and CSV beside m1-compare.txt, the two extra
    benchstat calls in the stage, and the table's second part, the same
    bytes as `pr-table` on the placed directories."""
    tools = SecondBenchstat(CSV)
    archive = make_pr_archive(tmp_path, repo, _and(_committed_raw, with_second()))
    do_import(repo, archive, tools)

    placed = repo[0] / "results" / "scrape" / NAME
    assert tree(repo) == pr_tree({RAW}, (f"m1-compare-{SECOND}.txt", f"m1-compare-{SECOND}.csv"))
    for run in (BASE_RUN, HEAD_RUN):
        assert (placed / run / RAW).read_text() == raw_text(SECOND, {s: 10 for s in SUBS})
    # benchstat: each run's raw.txt twice, the comparison, then the second
    # benchmark's text and CSV, in the stage, on the relative names.
    stage_name = "rf-scrape-result"
    local = {"GOTOOLCHAIN": "local"}
    assert benchstat_calls(tools) == [
        (["go", "run", si.BENCHSTAT, "raw.txt"], BASE_RUN, local),
        (["go", "run", si.BENCHSTAT, "-format", "csv", "raw.txt"], BASE_RUN, local),
        (["go", "run", si.BENCHSTAT, "raw.txt"], HEAD_RUN, local),
        (["go", "run", si.BENCHSTAT, "-format", "csv", "raw.txt"], HEAD_RUN, local),
        (["go", "run", si.BENCHSTAT, f"base={BASE_RUN}/raw.txt", f"head={HEAD_RUN}/raw.txt"], stage_name, local),
        (["go", "run", si.BENCHSTAT, f"base={BASE_RUN}/{RAW}", f"head={HEAD_RUN}/{RAW}"], stage_name, local),
        (["go", "run", si.BENCHSTAT, "-format", "csv", f"base={BASE_RUN}/{RAW}", f"head={HEAD_RUN}/{RAW}"],
         stage_name, local),
    ]
    staged = next((repo[0] / "runs").glob("scrape-import-*/rf-scrape-result"))
    assert [cwd for c, cwd, _ in tools.calls if any(RAW in a for a in c)] == [staged, staged]
    assert (placed / f"m1-compare-{SECOND}.txt").read_text() == \
        f"benchstat (fake) base={BASE_RUN}/{RAW} head={HEAD_RUN}/{RAW}\n"
    assert (placed / f"m1-compare-{SECOND}.csv").read_text() == CSV
    # The table: both runs' headings, then the second part with its differences.
    text = (placed / "m1-table.md").read_text()
    assert [x for x in text.splitlines() if x.startswith("#")][1:] == [
        f"### {BASE_RUN} (base)", f"### {HEAD_RUN} (head)", f"## The second benchmark: `{SECOND}`"]
    assert f"- {BASE_RUN}: {SECOND} in {FILE}, sha256 {FILE_SUM}, {COPIED}\n" in text
    assert "| plain_50_env | 254.6 | 103.4 | 2.27 |\n" in text
    assert text.endswith("| roleset_100_env | 401.2 | 250.0 | 5.50 |\n")
    capsys.readouterr()
    sb.main(["pr-table", str(placed / BASE_RUN), str(placed / HEAD_RUN)])
    assert capsys.readouterr().out == text


def test_a_base_that_has_the_same_file_is_imported(tmp_path, repo, table_fake):
    """The runner's other origin of the base's copy: the base's own file."""
    do_import(repo, make_pr_archive(tmp_path, repo, with_second(base_origin=OWN)))
    assert tree(repo) == pr_tree({RAW}, (f"m1-compare-{SECOND}.txt", f"m1-compare-{SECOND}.csv"))
    meta = (repo[0] / "results" / "scrape" / NAME / BASE_RUN / "meta.txt").read_text()
    assert f"sha256 {FILE_SUM}, {OWN}\n" in meta
    assert table_fake == [("pr-table", [BASE_RUN, HEAD_RUN])] and table_fake.shares == []


def test_an_unknown_second_benchmark_is_imported_and_its_table_has_no_differences(tmp_path, repo):
    """A benchmark SECOND_BENCHMARKS does not describe, with the same
    sub-benchmarks at both commits: checked, compared and tabled, without
    the part of differences."""
    assert UNKNOWN not in sb.SECOND_BENCHMARKS
    raw = f"raw-{UNKNOWN}.txt"
    do_import(repo, make_pr_archive(tmp_path, repo, _and(_committed_raw, with_second(
        UNKNOWN, UNKNOWN_FILE, ("small", "large")))), SecondBenchstat(UNKNOWN_CSV))
    assert tree(repo) == pr_tree({raw}, (f"m1-compare-{UNKNOWN}.txt", f"m1-compare-{UNKNOWN}.csv"))
    text = (repo[0] / "results" / "scrape" / NAME / "m1-table.md").read_text()
    part = text[text.index(f"## The second benchmark: `{UNKNOWN}`"):]
    assert "| small | 10/10 | ns per op | 697.5 ± 1% | 698.1 ± 1% | ~ (p=0.912 n=10) |" in part
    assert "| large | 10/10 | ns per op | 15,000.0 ± 2% | 14,000.0 ± 1% | -6.67% (p=0.000 n=10) |" in part
    assert "less `" not in part and "builds of a scrape" not in part and "µs per scrape" not in part
    assert text.endswith("the change and p are `benchstat`'s.\n")


# --- Without the line: the import as before -------------------------------------

def test_a_pull_request_without_the_line_is_imported_as_before(tmp_path, repo, table_fake):
    """No `second benchmark:` line: five benchstat calls, none on a raw-*
    file, and the placed files of a pull request's import before the
    change."""
    tools = FakeTools()
    do_import(repo, make_pr_archive(tmp_path, repo), tools)
    calls = benchstat_calls(tools)
    assert len(calls) == 5
    assert not any("raw-" in a for c, _, _ in calls for a in c)
    assert tree(repo) == pr_tree()
    assert table_fake == [("pr-table", [BASE_RUN, HEAD_RUN])]


def test_read_pull_request_adds_the_second_benchmark_only_with_its_line():
    bundle = {"pull request": [NAME], "base": [BASE], "head": [HEAD], "head url": [URL],
              "measurements": ["m1"], "payload": ["none"]}
    status = {"pull request": [NAME], "base": [BASE], "head": [HEAD]}
    assert si.read_pull_request(bundle, status) == \
        {"name": NAME, "base": BASE, "head": HEAD, "head_source": si.HEAD_SOURCE}
    assert si.read_pull_request({**bundle, "second benchmark": [f"{FILE} {SECOND}"]}, status) == \
        {"name": NAME, "base": BASE, "head": HEAD, "head_source": si.HEAD_SOURCE,
         "second_file": FILE, "second_name": SECOND}


def test_second_run_files_are_the_raw_file_or_none():
    pr = {"name": NAME, "base": BASE, "head": HEAD}
    assert si.second_run_files(None) == set()
    assert si.second_run_files(pr) == set()
    assert si.second_run_files({**pr, "second_file": FILE, "second_name": SECOND}) == {RAW}
    assert sb.second_raw_name(SECOND) == RAW
    assert sb.second_compare_name(SECOND, "csv") == f"m1-compare-{SECOND}.csv"


def test_the_table_of_runs_without_a_raw_file_has_no_second_part(tmp_path):
    dirs = _pr_runs(tmp_path)
    assert sb.second_name_of(dirs) is None
    assert "second benchmark" not in sb.pr_table(dirs).lower()


# --- read_pull_request's line ------------------------------------------------------

_PR_BUNDLE = {"pull request": [NAME], "base": [BASE], "head": [HEAD], "head url": [URL],
              "measurements": ["m1"], "payload": ["none"]}
_PR_STATUS = {"pull request": [NAME], "base": [BASE], "head": [HEAD]}


@pytest.mark.parametrize("value", [
    f"{FILE}",                                    # no benchmark
    f"{SECOND}",                                  # no file
    f"{FILE} {SECOND} extra",                     # a third word
    f"{FILE}  {SECOND}",                          # two spaces
    f"{SECOND} {FILE}",                           # the other order
    f"{FILE} TestBuildMetricLabels",              # not a benchmark
    f"{FILE} Benchmark",                          # no name after Benchmark
    f"{FILE} BenchmarkBuild-Labels",              # not a Go name
    f"{FILE} BenchmarkBuild/plain_50_env",        # a sub-benchmark
    "metrics_labels_benchmark_test.go " + SECOND,  # in no directory
    "pkg/metrics/labels.go " + SECOND,            # not a _test.go file
    "pkg/metrics/_test.go " + SECOND,             # no name before _test.go
    "/pkg/metrics/x_test.go " + SECOND,           # absolute
    "./pkg/metrics/x_test.go " + SECOND,          # leading .
    "pkg/../metrics/x_test.go " + SECOND,         # ..
    "pkg/metrics/..x_test.go " + SECOND,          # .. in the name
    "pkg//metrics/x_test.go " + SECOND,           # //
    "pkg/metrics/x y_test.go " + SECOND,          # a space in the path
    "pkg/metrics/x_test.go\t" + SECOND,           # a tab
    "pkg/cache/./x_test.go " + SECOND,            # a '.' part: pkg/cache in another spelling
    "pkg/./cache/x_test.go " + SECOND,
    "_pkg/x_test.go " + SECOND,                   # parts and names the go tool ignores
    "pkg/metrics/_x_test.go " + SECOND,
    "pkg/metrics/.x_test.go " + SECOND,
])
def test_read_pull_request_refuses_a_second_benchmark_of_another_form(value):
    with pytest.raises(si.Stop, match="BUNDLE: second benchmark .* is not '<path>/<name>_test.go "
                                      "Benchmark<name>'") as e:
        si.read_pull_request({**_PR_BUNDLE, "second benchmark": [value]}, _PR_STATUS)
    assert e.value.code == 2


@pytest.mark.parametrize("value", [f"{FILE} {SECOND}", "a/b_test.go BenchmarkX", "pkg/x.y/a-b.c_test.go Benchmark_1",
                                   "pkg/metrics/x_y_test.go BenchmarkX", "pkg/cache/sub/x_test.go BenchmarkX"])
def test_read_pull_request_accepts_the_makers_form(value):
    pr = si.read_pull_request({**_PR_BUNDLE, "second benchmark": [value]}, _PR_STATUS)
    assert (pr["second_file"], pr["second_name"]) == tuple(value.split(" "))


def test_read_pull_request_refuses_a_second_benchmark_in_upstreams_benchmark_package():
    # The maker and the runner refuse it: its copy into the base would change
    # the first benchmark's binary.
    with pytest.raises(si.Stop, match="second benchmark in pkg/cache") as e:
        si.read_pull_request({**_PR_BUNDLE, "second benchmark": [f"pkg/cache/x_test.go {SECOND}"]}, _PR_STATUS)
    assert e.value.code == 2


def test_the_first_benchmarks_package_is_the_runners():
    runner = (ROOT / "bench" / "run-scrape-bench.sh").read_text()
    bench_file = re.search(r"^BENCH_FILE=(\S+)$", runner, re.M).group(1)
    assert str(Path(bench_file).parent) == si.FIRST_BENCH_PACKAGE


@pytest.mark.parametrize("key", ["second benchmark", "second binary", "second rounds", "second round 1"])
def test_second_meta_lines_without_the_bundles_line_are_refused(tmp_path, repo, table_fake, key):
    # A pull request's run that says it ran a second benchmark BUNDLE does not name.
    mutate = _and(_committed_raw, lambda stage: (stage / BASE_RUN / "meta.txt").write_text(
        (stage / BASE_RUN / "meta.txt").read_text() + f"{key}: x\n"))
    with pytest.raises(si.Stop, match=f"{BASE_RUN}/meta.txt: '{key}' without BUNDLE's second benchmark line") as e:
        do_import(repo, make_pr_archive(tmp_path, repo, mutate), CommittedBenchstat())
    assert e.value.code == 2
    assert tree(repo) == []


def test_two_second_benchmark_lines_are_refused(tmp_path, repo, table_fake):
    mutate = _and(with_second(), _bundle(f"second benchmark: {FILE} {SECOND}\n",
                                         f"second benchmark: {FILE} {SECOND}\nsecond benchmark: {FILE} {SECOND}\n"))
    with pytest.raises(si.Stop, match="BUNDLE: 2 second benchmark lines") as e:
        do_import(repo, make_pr_archive(tmp_path, repo, mutate))
    assert e.value.code == 2
    assert tree(repo) == []


def test_a_wrong_second_benchmark_line_stops_the_import(tmp_path, repo, table_fake):
    mutate = _and(with_second(), _bundle(f"second benchmark: {FILE} {SECOND}\n",
                                         f"second benchmark: pkg/../x_test.go {SECOND}\n"))
    with pytest.raises(si.Stop, match="BUNDLE: second benchmark 'pkg/../x_test.go ") as e:
        do_import(repo, make_pr_archive(tmp_path, repo, mutate))
    assert e.value.code == 2
    assert tree(repo) == []


def test_a_second_benchmark_without_a_pull_request_is_refused(tmp_path, repo, table_fake):
    path, commit = repo
    stage = build_stage(tmp_path / "machine", commit, path)
    _edit("bundle/BUNDLE", "payload: none\n", f"payload: none\nsecond benchmark: {FILE} {SECOND}\n")(stage)
    write_sums(stage)
    with pytest.raises(si.Stop, match="a second benchmark without a pull request") as e:
        do_import(repo, pack(stage, tmp_path / ARCHIVE))
    assert e.value.code == 2
    assert tree(repo) == []


# --- The run directories' file sets ----------------------------------------------

@pytest.mark.parametrize("mutate,match", [
    # A raw file without BUNDLE's line: an extra file, as before the change.
    (with_second(bundle=False), f"{BASE_RUN}: missing [], extra ['{RAW}']"),
    (with_second(bundle=False, meta=False), f"{BASE_RUN}: missing [], extra ['{RAW}']"),
    (_raw(HEAD_RUN, raw_text(SECOND, {s: 10 for s in SUBS})), f"{HEAD_RUN}: missing [], extra ['{RAW}']"),
    # BUNDLE's line without the raw file, or with another benchmark's.
    (with_second(raw=False), f"{BASE_RUN}: missing ['{RAW}'], extra []"),
    (_and(with_second(), lambda stage: (stage / HEAD_RUN / RAW).unlink()), f"{HEAD_RUN}: missing ['{RAW}'], extra []"),
    (_and(with_second(), lambda stage: (stage / BASE_RUN / RAW).rename(stage / BASE_RUN / f"raw-{UNKNOWN}.txt")),
     f"{BASE_RUN}: missing ['{RAW}'], extra ['raw-{UNKNOWN}.txt']"),
], ids=["raw files, no line", "raw files only", "the head's raw file only", "no raw file", "no head raw file",
        "another raw file"])
def test_the_layout_follows_the_bundles_line(tmp_path, repo, table_fake, mutate, match):
    with pytest.raises(si.Stop, match=re.escape(match)) as e:
        do_import(repo, make_pr_archive(tmp_path, repo, mutate))
    assert e.value.code == 2
    assert tree(repo) == []


def _pr_run_dir(tmp_path, extra=()) -> Path:
    run = tmp_path / HEAD_RUN
    run.mkdir()
    for name in PR_RUN_FILES | set(extra):
        (run / name).write_text(f"{name}\n")
    return run


def test_the_file_set_check_takes_the_second_benchmarks_raw_file(tmp_path):
    si.check_pr_run_files(_pr_run_dir(tmp_path, {RAW}), {RAW})


@pytest.mark.parametrize("extra,second,match", [
    ({RAW}, set(), f"missing [], extra ['{RAW}']"),
    ((), {RAW}, f"missing ['{RAW}'], extra []"),
    ({f"raw-{UNKNOWN}.txt"}, {RAW}, f"missing ['{RAW}'], extra ['raw-{UNKNOWN}.txt']"),
], ids=["raw file, no second", "second, no raw file", "another raw file"])
def test_the_file_set_check_stops_on_the_raw_file_it_does_not_expect(tmp_path, extra, second, match):
    with pytest.raises(si.Stop, match=re.escape(f"{HEAD_RUN}: {match}")) as e:
        si.check_pr_run_files(_pr_run_dir(tmp_path, extra), second)
    assert e.value.code == 1


# --- check_second's refusals: nothing placed ---------------------------------------

def _second(run_name, old, new):
    """A change to one run's meta.txt, on top of a valid second benchmark."""
    return _and(with_second(), _edit(f"{run_name}/meta.txt", old, new))


def _dup_round(run_name, r):
    return _and(with_second(), _lines(run_name, lambda lines: [
        y for x in lines for y in ([x, x] if x.startswith(f"second round {r}: ") else [x])]))


def _add_round(run_name, r):
    return _and(with_second(), _lines(run_name, lambda lines: [
        y for x in lines for y in ([x, f"second round {r}: 12:59:00Z, load 0.10; order {BASE[:8]} {HEAD[:8]}"]
                                   if x.startswith("second round 10: ") else [x])]))


_COUNTS = {s: 10 for s in SUBS}
_NOT = f"second benchmark .* is not {SECOND} in {re.escape(FILE)} with its sha256"


@pytest.mark.parametrize("mutate,match", [
    # Each meta line once, at the base and at the head.
    *[(_and(with_second(), f(run, key)), f"{run}/meta.txt: '{key}' appears {n} times, expected once")
      for key in si.SECOND_META_KEYS for run in (BASE_RUN, HEAD_RUN) for f, n in ((_drop, 0), (_twice, 2))],
    # The `second benchmark` line: BUNDLE's name and file, with a sha256.
    (_second(HEAD_RUN, f"{SECOND} in {FILE}", f"BenchmarkOther in {FILE}"), f"{HEAD_RUN}/meta.txt: {_NOT}"),
    (_second(BASE_RUN, f"{SECOND} in {FILE}", f"{SECOND} in pkg/metrics/other_test.go"),
     f"{BASE_RUN}/meta.txt: {_NOT}"),
    (_second(HEAD_RUN, f"sha256 {FILE_SUM}", f"sha256 {FILE_SUM[:63]}"), f"{HEAD_RUN}/meta.txt: {_NOT}"),
    (_second(HEAD_RUN, f"sha256 {FILE_SUM}", f"sha256 {FILE_SUM.upper()}"), f"{HEAD_RUN}/meta.txt: {_NOT}"),
    (_second(HEAD_RUN, f"{FILE_SUM}, the head's own", FILE_SUM), f"{HEAD_RUN}/meta.txt: {_NOT}"),
    # Its origin: the head's own at the head; copied from the head or the base's own at the base.
    (_second(HEAD_RUN, "the head's own", COPIED), "expected one of \\[\"the head's own\"\\]"),
    (_second(HEAD_RUN, "the head's own", OWN), "expected one of \\[\"the head's own\"\\]"),
    (_second(BASE_RUN, COPIED, "the head's own"), "the second benchmark's file is \"the head's own\""),
    (_second(BASE_RUN, COPIED, f"copied from the head {BASE[:8]}"), "the second benchmark's file is"),
    (_second(BASE_RUN, COPIED, f"copied from the head {HEAD[:7]}"), "the second benchmark's file is"),
    (_second(BASE_RUN, COPIED, f"copied from the head {HEAD}"), "the second benchmark's file is"),
    (_second(BASE_RUN, COPIED, "the base's own"), "the second benchmark's file is"),
    # The `second binary` line: this commit's, the file's package, go1.22.6, a sha256.
    (_second(BASE_RUN, f"second binary: {BASE[:8]}", f"second binary: {HEAD[:8]}"),
     f"{BASE_RUN}/meta.txt: second binary"),
    (_second(HEAD_RUN, f"./{PKG}/ go1.22.6", "./pkg/cache/ go1.22.6"), f"{HEAD_RUN}/meta.txt: second binary"),
    (_second(HEAD_RUN, f"./{PKG}/ go1.22.6", f"./{PKG} go1.22.6"), f"{HEAD_RUN}/meta.txt: second binary"),
    (_second(HEAD_RUN, f"./{PKG}/ go1.22.6", f"./{PKG}/ go1.22.5"), f"{HEAD_RUN}/meta.txt: second binary"),
    (_second(HEAD_RUN, f"go1.22.6, sha256 {BIN_SUM}", "go1.22.6"), f"{HEAD_RUN}/meta.txt: second binary"),
    (_second(HEAD_RUN, f"sha256 {BIN_SUM}", f"sha256 {BIN_SUM[:60]}"), f"{HEAD_RUN}/meta.txt: second binary"),
    # The `second rounds` line: its start and its end.
    (_second(HEAD_RUN, "second rounds: 10;", "second rounds: 9;"), f"{HEAD_RUN}/meta.txt: second rounds .9;"),
    (_second(BASE_RUN, f"-test.bench '^{SECOND}$'", "-test.bench '^BenchmarkOther$'"),
     f"{BASE_RUN}/meta.txt: second rounds"),
    (_second(HEAD_RUN, "-test.cpu 1 -test.benchmem,", "-test.cpu 1,"), f"{HEAD_RUN}/meta.txt: second rounds"),
    (_second(HEAD_RUN, "-test.cpu 1 -test.benchmem,", "-test.cpu 1,2,4 -test.benchmem,"),
     f"{HEAD_RUN}/meta.txt: second rounds"),
    (_second(HEAD_RUN, f"; into {RAW}", "; into raw.txt"), f"{HEAD_RUN}/meta.txt: second rounds"),
    (_second(HEAD_RUN, "; after the profiles; into", "; into"), f"{HEAD_RUN}/meta.txt: second rounds"),
    # One `second round <r>` line for each of 1 to 10, and no other.
    (_and(with_second(), _drop(HEAD_RUN, "second round 10")),
     re.escape(f"{HEAD_RUN}/meta.txt: second rounds {list(range(1, 10))}, expected each of 1 to 10 once")),
    (_and(with_second(), _drop(BASE_RUN, "second round 1")), f"{BASE_RUN}/meta.txt: second rounds \\[2, "),
    (_add_round(HEAD_RUN, 11), re.escape(f"second rounds {list(range(1, 12))}, expected")),
    (_add_round(BASE_RUN, 0), re.escape(f"second rounds {list(range(0, 11))}, expected")),
    (_dup_round(HEAD_RUN, 3), re.escape(f"{HEAD_RUN}/meta.txt: second rounds {list(range(1, 11))}, expected")),
    # The same file at both commits.
    (with_second(head_sum=OTHER_SUM),
     re.escape(f"the base ran {FILE} with sha256 {FILE_SUM}, the head with {OTHER_SUM}: not the same benchmark")),
    (with_second(base_sum=OTHER_SUM, base_origin=OWN), "not the same benchmark"),
    # The raw files: 10 results of each sub-benchmark, nothing else.
    (with_second(base_counts={**_COUNTS, "plain_50_env": 9}),
     re.escape(f"{BASE_RUN}/{RAW}: results per sub-benchmark {({**_COUNTS, 'plain_50_env': 9})}, "
               "expected 10 of each")),
    (with_second(head_counts={**_COUNTS, "roleset_100_env": 11}),
     re.escape(f"{HEAD_RUN}/{RAW}: results per sub-benchmark {({**_COUNTS, 'roleset_100_env': 11})}, "
               "expected 10 of each")),
    (_and(with_second(), _raw(HEAD_RUN, "goos: linux\nPASS\n")),
     re.escape(f"{HEAD_RUN}/{RAW}: results per sub-benchmark {{}}, expected 10 of each")),
    (_and(with_second(), _raw(HEAD_RUN, raw_text(SECOND, _COUNTS) + "BenchmarkOther \t 100\t 1.0 ns/op\t 0 B/op\t"
                                                                   " 0 allocs/op\n")),
     re.escape(f"{HEAD_RUN}/{RAW}: not a result of {SECOND} at GOMAXPROCS 1 with -benchmem: 'BenchmarkOther ")),
    (_and(with_second(), _raw(BASE_RUN, raw_text(SECOND, _COUNTS) + f"{SECOND}X/no_containers \t 100\t 1.0 ns/op\t"
                                                                   " 0 B/op\t 0 allocs/op\n")),
     f"{BASE_RUN}/{RAW}: not a result of {SECOND}"),
    (_and(with_second(), _raw(BASE_RUN, raw_text(SECOND, _COUNTS).replace(" B/op", " MB/op", 1))),
     f"{BASE_RUN}/{RAW}: not a result of {SECOND}"),
    (_and(with_second(), _raw(BASE_RUN, "\n".join(re.sub(r"\t\s*\d+ B/op\t\s*\d+ allocs/op$", "", x)
                                                  for x in raw_text(SECOND, _COUNTS).splitlines()) + "\n")),
     f"{BASE_RUN}/{RAW}: not a result of {SECOND} at GOMAXPROCS 1 with -benchmem"),
    (_and(with_second(), _raw(HEAD_RUN, raw_text(SECOND, _COUNTS).replace(
        f"{SECOND}/no_containers ", f"{SECOND}/no_containers-2"))),
     re.escape(f"{RAW}: sub-benchmarks {sorted(SUBS)} at the base, "
               f"{sorted(['no_containers-2', *SUBS[1:]])} at the head")),
    # The same sub-benchmarks at both commits, and BuildMetricLabels' own.
    (with_second(head_counts={s: 10 for s in SUBS[:3]}),
     re.escape(f"{RAW}: sub-benchmarks {sorted(SUBS)} at the base, {sorted(SUBS[:3])} at the head")),
    (with_second(base_counts={**_COUNTS, "plain_10_env": 10}),
     re.escape(f"{RAW}: sub-benchmarks {sorted([*SUBS, 'plain_10_env'])} at the base, {sorted(SUBS)} at the head")),
    (with_second(UNKNOWN, UNKNOWN_FILE, base_counts={"small": 10, "large": 10}, head_counts={"small": 10, "huge": 10}),
     re.escape(f"raw-{UNKNOWN}.txt: sub-benchmarks ['large', 'small'] at the base, ['huge', 'small'] at the head")),
    (with_second(subs=SUBS[:3]),
     re.escape(f"{RAW}: sub-benchmarks {sorted(SUBS[:3])}, expected {sorted(SUBS)}")),
    (with_second(subs=(*SUBS, "plain_10_env")),
     re.escape(f"{RAW}: sub-benchmarks {sorted([*SUBS, 'plain_10_env'])}, expected {sorted(SUBS)}")),
    (with_second(subs=("",)), re.escape(f"{RAW}: sub-benchmarks [''], expected {sorted(SUBS)}")),
])
def test_a_wrong_second_benchmark_is_refused(tmp_path, repo, table_fake, mutate, match):
    with pytest.raises(si.Stop, match=match) as e:
        do_import(repo, make_pr_archive(tmp_path, repo, mutate))
    assert e.value.code == 2
    assert tree(repo) == []
    assert table_fake == []


def test_an_unknown_benchmark_without_sub_benchmarks_is_accepted(tmp_path, repo, table_fake):
    do_import(repo, make_pr_archive(tmp_path, repo, with_second(UNKNOWN, UNKNOWN_FILE, ("",))))
    raw = f"raw-{UNKNOWN}.txt"
    assert tree(repo) == pr_tree({raw}, (f"m1-compare-{UNKNOWN}.txt", f"m1-compare-{UNKNOWN}.csv"))


@pytest.mark.parametrize("old,new", [("second round 1:", "second round 01:"),
                                     ("second round 1:", "second round  1:"),
                                     ("second rounds:", "second benchmarks: x\nsecond rounds:")])
def test_check_second_refuses_keys_the_runner_does_not_write(tmp_path, repo, table_fake, old, new):
    # A round key in another spelling, or another `second ` key: Stop(2), not a traceback.
    mutate = _and(_committed_raw, with_second(), _edit(f"{BASE_RUN}/meta.txt", old, new))
    with pytest.raises(si.Stop) as e:
        do_import(repo, make_pr_archive(tmp_path, repo, mutate), SecondBenchstat(CSV))
    assert e.value.code == 2
    assert tree(repo) == []


def test_check_second_reads_both_runs_base_then_head(tmp_path, repo):
    """check_second on a stage: passes; a wrong head stops it even when the
    base is right."""
    path, commit = repo
    from tests.test_scrape_pr_import import build_pr_stage
    stage = build_pr_stage(tmp_path / "machine", commit, path)
    with_second()(stage)
    pr = {"name": NAME, "base": BASE, "head": HEAD, "second_file": FILE, "second_name": SECOND}
    si.check_second(stage, pr)
    _raw(HEAD_RUN, raw_text(SECOND, {**_COUNTS, "no_containers": 9}))(stage)
    with pytest.raises(si.Stop, match=f"^{HEAD_RUN}/{RAW}: ") as e:
        si.check_second(stage, pr)
    assert e.value.code == 2


# --- compare_second ------------------------------------------------------------------

def test_compare_second_writes_text_and_csv_beside_the_runs(tmp_path):
    tools = FakeTools()
    pr = {"name": NAME, "base": BASE, "head": HEAD, "second_file": FILE, "second_name": SECOND}
    assert si.compare_second(tmp_path, pr, tools) == [f"m1-compare-{SECOND}.txt", f"m1-compare-{SECOND}.csv"]
    assert tools.calls == [
        (["go", "run", si.BENCHSTAT, f"base={BASE_RUN}/{RAW}", f"head={HEAD_RUN}/{RAW}"], tmp_path,
         {"GOTOOLCHAIN": "local"}),
        (["go", "run", si.BENCHSTAT, "-format", "csv", f"base={BASE_RUN}/{RAW}", f"head={HEAD_RUN}/{RAW}"], tmp_path,
         {"GOTOOLCHAIN": "local"}),
    ]
    assert (tmp_path / f"m1-compare-{SECOND}.txt").read_text() == \
        f"benchstat (fake) base={BASE_RUN}/{RAW} head={HEAD_RUN}/{RAW}\n"
    assert (tmp_path / f"m1-compare-{SECOND}.csv").read_text() == \
        f"benchstat (fake) -format csv base={BASE_RUN}/{RAW} head={HEAD_RUN}/{RAW}\n"


# --- second_results ------------------------------------------------------------------

def test_second_results_counts_each_sub_benchmark_and_skips_other_lines():
    text = raw_text(SECOND, {"no_containers": 10, "plain_50_env": 3}) + "ok  \tgithub.com/x\t1.2s\n"
    assert sb.second_results(text, SECOND) == {"no_containers": 10, "plain_50_env": 3}
    assert sb.second_results(raw_text(UNKNOWN, {"": 10}), UNKNOWN) == {"": 10}
    assert sb.second_results("goos: linux\nPASS\n", SECOND) == {}


@pytest.mark.parametrize("line", [
    "BenchmarkOther/no_containers \t 100\t 697.5 ns/op\t 1104 B/op\t 12 allocs/op",
    f"{SECOND}X/no_containers \t 100\t 697.5 ns/op\t 1104 B/op\t 12 allocs/op",
    f"{SECOND}/no_containers \t 100\t 697.5 ns/op",
    f"{SECOND}/no_containers \t 100\t 697.5 ns/op\t 1104 B/op\t 12 allocs/op\t 3.0 builds/op",
    f"{SECOND}/no_containers \t 100\t 697.5 ns/op\t 1104 MB/op\t 12 allocs/op",
    f"{SECOND}/no_containers",
    f"{UNKNOWN}-2 \t 100\t 697.5 ns/op\t 1104 B/op\t 12 allocs/op",
], ids=["another benchmark", "a longer name", "no -benchmem", "a custom metric", "another unit", "no result",
        "GOMAXPROCS 2 without sub-benchmarks"])
def test_second_results_refuses_a_line_of_another_benchmark_or_shape(line):
    name = UNKNOWN if line.startswith(UNKNOWN) else SECOND
    with pytest.raises(ValueError, match=f"not a result of {name} at GOMAXPROCS 1 with -benchmem"):
        sb.second_results(raw_text(name, {"no_containers": 1}) + line + "\n", name)


# --- parse_compare and the table's second part ------------------------------------

def test_parse_compare_reads_benchstats_two_column_csv():
    stats = sb.parse_compare(CSV, SECOND)
    assert sorted(stats) == sorted((s, u) for s in SUBS for u in ("sec/op", "B/op", "allocs/op"))
    c = stats[("no_containers", "sec/op")]
    assert c == sb.Compared(sb.Stat(6.975e-07, "1%"), sb.Stat(1.512e-07, "2%"), "-78.32%", "p=0.000 n=10")
    assert stats[("roleset_100_env", "allocs/op")] == \
        sb.Compared(sb.Stat(15.0, "0%"), sb.Stat(5.0, "0%"), "-66.67%", "p=0.000 n=10")
    # benchstat's footnote mark after p is kept as part of p.
    assert sb.parse_compare(UNKNOWN_CSV, UNKNOWN)[("small", "B/op")].p == "p=1.000 n=10 ¹"


@pytest.mark.parametrize("old,new,match", [
    (",base,,head,,,", ",base,,main,,,", "expected base, then head"),
    (",base,,head,,,", ",base,,,,,", "expected base, then head"),
    ("BuildMetricLabels/plain_50_env,8.208e-07,1%,2.546e-07,1%,-68.98%,p=0.000 n=10",
     "BuildMetricLabels/plain_50_env,8.208e-07,1%,2.546e-07,1%,-68.98%", "expected base, head, change and p"),
    ("BuildMetricLabels/plain_50_env,8.208e-07,1%,2.546e-07,1%,-68.98%,p=0.000 n=10",
     "BuildMetricLabels/plain_50_env,8.208e-07,1%", "expected base, head, change and p"),
    ("BuildMetricLabels/plain_50_env,8.208e-07,1%,2.546e-07,1%,-68.98%,p=0.000 n=10",
     "BuildMetricLabels/plain_50_env,8.208e-07,1%,,,,", "could not convert"),
    ("BuildMetricLabels/plain_50_env,8.208e-07,1%,2.546e-07,1%,-68.98%,p=0.000 n=10",
     "BuildMetricLabels/plain_50_env,8.208e-07,1 %,2.546e-07,1%,-68.98%,p=0.000 n=10", "unexpected CI"),
    ("BuildMetricLabels/plain_50_env,8.208e-07", "ParseFamilies/plain_50_env,8.208e-07", "unexpected benchmark"),
    ("BuildMetricLabels/plain_50_env,8.208e-07", "BuildMetricLabels/no_containers,8.208e-07", "appears twice"),
], ids=["other column", "one column", "no p", "no head", "an empty cell", "a CI of another form",
        "another benchmark", "a row twice"])
def test_parse_compare_refuses_other_columns_or_a_missing_cell(old, new, match):
    assert old in CSV
    with pytest.raises(ValueError, match=match):
        sb.parse_compare(CSV.replace(old, new, 1), SECOND)


@pytest.mark.parametrize("columns", [",head,,base,,,", ",pin,,main,,,"])
def test_parse_compare_refuses_columns_that_are_not_base_then_head(columns):
    with pytest.raises(ValueError):
        sb.parse_compare(CSV.replace(",base,,head,,,", columns), SECOND)


def _second_runs(tmp_path, name=SECOND, file=FILE, subs=SUBS, csv_text=CSV) -> list[Path]:
    """tests/test_scrape_pr_import.py's committed runs as base and head, with
    a second benchmark's meta lines and raw files, and benchstat's CSV
    beside them."""
    dirs = _pr_runs(tmp_path)
    for d, commit, role in zip(dirs, (BASE, HEAD), ("base", "head")):
        add_meta(d / "meta.txt", second_lines(commit, role, name, file), round_lines())
        (d / f"raw-{name}.txt").write_text(raw_text(name, {s: 10 for s in subs}))
    if csv_text is not None:
        (tmp_path / f"m1-compare-{name}.csv").write_text(csv_text)
    return dirs


def test_the_second_part_of_the_table_with_its_differences(tmp_path):
    """The whole second part, on benchstat's CSV: base, head, change and p
    per unit, then each head time less no_containers' in ns and times 22 in
    µs per scrape."""
    dirs = _second_runs(tmp_path)
    text = sb.pr_table(dirs)
    part = text[text.index("## The second benchmark"):]
    rounds = second_lines(BASE, "base")[2].removeprefix("second rounds: ")
    assert part.splitlines() == [
        f"## The second benchmark: `{SECOND}`",
        "",
        f"From `m1-compare-{SECOND}.csv`, `benchstat` of the base's `{RAW}` against the head's, "
        "and each run's `meta.txt` (docs/design.md 5.23, P3-B (b)).",
        "",
        f"- m1-1d3b1b00: {SECOND} in {FILE}, sha256 {FILE_SUM}, {COPIED}",
        f"- m1-20865462: {SECOND} in {FILE}, sha256 {FILE_SUM}, the head's own",
        f"- rounds: {rounds}",
        "",
        "| Sub-benchmark | n | | base | head | head against base |",
        "|---|---|---|---:|---:|---|",
        "| no_containers | 10/10 | ns per op | 697.5 ± 1% | 151.2 ± 2% | -78.32% (p=0.000 n=10) |",
        "|  |  | bytes per op | 1,104 ± 0% | 336 ± 0% | -69.57% (p=0.000 n=10) |",
        "|  |  | allocs per op | 12 ± 0% | 4 ± 0% | -66.67% (p=0.000 n=10) |",
        "| plain_50_env | 10/10 | ns per op | 820.8 ± 1% | 254.6 ± 1% | -68.98% (p=0.000 n=10) |",
        "|  |  | bytes per op | 1,204 ± 0% | 436 ± 0% | -63.79% (p=0.000 n=10) |",
        "|  |  | allocs per op | 13 ± 0% | 4 ± 0% | -69.23% (p=0.000 n=10) |",
        "| plain_100_env | 10/10 | ns per op | 973.1 ± 2% | 351.2 ± 1% | -63.91% (p=0.000 n=10) |",
        "|  |  | bytes per op | 1,304 ± 0% | 536 ± 0% | -58.90% (p=0.000 n=10) |",
        "|  |  | allocs per op | 14 ± 0% | 4 ± 0% | -71.43% (p=0.000 n=10) |",
        "| roleset_100_env | 10/10 | ns per op | 1,203.4 ± 1% | 401.2 ± 3% | -66.66% (p=0.000 n=10) |",
        "|  |  | bytes per op | 1,404 ± 0% | 636 ± 0% | -54.70% (p=0.000 n=10) |",
        "|  |  | allocs per op | 15 ± 0% | 5 ± 0% | -66.67% (p=0.000 n=10) |",
        "",
        "n: results in the base's and the head's raw file. After ± `benchstat`'s 95 % confidence interval of the "
        "median; the change and p are `benchstat`'s.",
        "",
        "At the head, the time of the lookups in the pod: each sub-benchmark's median time less that of "
        "`no_containers`, and that times the 22 builds of a scrape (docs/design.md 5.23). A difference of two "
        "medians has no interval of its own.",
        "",
        "| Sub-benchmark | ns per op, head | less `no_containers`, ns | times 22, µs per scrape |",
        "|---|---:|---:|---:|",
        "| no_containers | 151.2 | 0.0 | 0.00 |",
        "| plain_50_env | 254.6 | 103.4 | 2.27 |",
        "| plain_100_env | 351.2 | 200.0 | 4.40 |",
        "| roleset_100_env | 401.2 | 250.0 | 5.50 |",
    ]
    assert text.endswith("| roleset_100_env | 401.2 | 250.0 | 5.50 |\n")
    # The first part is the table without the second benchmark's files.
    for d in dirs:
        (d / RAW).unlink()
    assert text.startswith(sb.pr_table(dirs).rstrip("\n"))


def test_second_benchmarks_describes_build_metric_labels_only():
    assert sb.SECOND_BENCHMARKS == {SECOND: sb.SecondSpec(
        subs=SUBS, reference="no_containers", per_scrape=22, what="the time of the lookups in the pod")}


def test_the_second_part_keeps_second_benchmarks_order_whatever_the_csvs(tmp_path):
    """SECOND_BENCHMARKS' order of the sub-benchmarks, not the CSV's: the
    rows of each unit reversed give the same table."""
    blocks = CSV.split("\n\n")
    reordered = []
    for block in blocks:
        lines = block.splitlines()
        rows = [x for x in lines if x.startswith("BuildMetricLabels/")]
        head = [x for x in lines if x not in rows and not x.startswith("geomean")]
        reordered.append("\n".join(head + rows[::-1] + [x for x in lines if x.startswith("geomean")]))
    text = "\n\n".join(reordered)
    assert text != CSV
    assert sb.pr_table(_second_runs(tmp_path / "a", csv_text=text)) == sb.pr_table(_second_runs(tmp_path / "b"))


def test_the_second_part_in_the_csvs_order_for_an_unknown_benchmark(tmp_path):
    text = sb.pr_table(_second_runs(tmp_path, UNKNOWN, UNKNOWN_FILE, ("small", "large"), UNKNOWN_CSV))
    part = text[text.index("## The second benchmark"):]
    rows = [x.split(" | ")[0] for x in part.splitlines() if x.startswith("| ") and "ns per op" in x]
    assert rows == ["| small", "| large"]
    assert "less `" not in part


def test_the_second_part_needs_its_csv_and_the_benchmarks_sub_benchmarks(tmp_path):
    with pytest.raises(FileNotFoundError, match=f"no m1-compare-{SECOND}.csv beside m1-1d3b1b00"):
        sb.pr_table(_second_runs(tmp_path / "a", csv_text=None))
    short = "\n".join(x for x in CSV.splitlines() if "roleset_100_env" not in x) + "\n"
    with pytest.raises(ValueError, match=re.escape(f"m1-compare-{SECOND}.csv: sub-benchmarks {list(SUBS[:3])}, "
                                                   f"expected {list(SUBS)}")):
        sb.pr_table(_second_runs(tmp_path / "b", csv_text=short))


def _mkdirs(tmp_path, raws) -> list[Path]:
    dirs = []
    for name, files in zip(("m1-0a1b2c3d", "m1-9f8e7d6c"), raws):
        (tmp_path / name).mkdir(parents=True)
        for f in ("raw.txt", *files):
            (tmp_path / name / f).write_text("x\n")
        dirs.append(tmp_path / name)
    return dirs


@pytest.mark.parametrize("raws", [
    ([RAW], []),
    ([], [RAW]),
    ([RAW], [f"raw-{UNKNOWN}.txt"]),
    ([RAW, f"raw-{UNKNOWN}.txt"], [RAW, f"raw-{UNKNOWN}.txt"]),
    ([RAW, f"raw-{UNKNOWN}.txt"], [RAW]),
], ids=["base only", "head only", "two names", "two in each", "two at the base"])
def test_second_name_of_refuses_raw_files_that_differ(tmp_path, raws):
    with pytest.raises(ValueError, match="a second benchmark needs one raw-<name>.txt, the same in every run"):
        sb.second_name_of(_mkdirs(tmp_path, raws))


def test_second_name_of_reads_the_name_or_none(tmp_path):
    assert sb.second_name_of(_mkdirs(tmp_path / "a", ([RAW], [RAW]))) == SECOND
    # raw.txt itself is not a second benchmark's file.
    assert sb.second_name_of(_mkdirs(tmp_path / "b", ([], []))) is None


def test_a_comparison_the_table_cannot_read_stops_the_import_before_placing(tmp_path, repo):
    """benchstat's CSV without the head column: the table's refusal stops
    the import (exit 2), and nothing is placed."""
    bad = CSV.replace(",base,,head,,,", ",base,,other,,,")
    with pytest.raises(si.Stop, match="m1-table.md: no table: .*expected base, then head") as e:
        do_import(repo, make_pr_archive(tmp_path, repo, _and(_committed_raw, with_second())), SecondBenchstat(bad))
    assert e.value.code == 2
    assert tree(repo) == []


# --- The import's texts are the runner's and the maker's ---------------------------

def test_the_second_benchmarks_texts_are_the_machines():
    """The forms and texts check_second expects, as the scripts write them."""
    runner = (ROOT / "bench" / "run-scrape-bench.sh").read_text()
    maker = (ROOT / "bench" / "make-scrape-bundle.sh").read_text()
    boot = (ROOT / "bench" / "vm" / "bootstrap.sh").read_text()
    file_re, name_re = (part[1:-1] for part in si.SECOND_LINE.pattern.split(" "))
    # The shell's patterns are ERE: a plain group where Python's is non-capturing.
    file_sh = file_re.replace("(?:", "(")
    for text in (runner, maker):
        assert f"'^{file_sh}$'" in text and f"'^{name_re}$'" in text
    assert f"second_re='^({file_sh}) ({name_re})$'" in boot
    assert f"\nSECOND_ROUNDS={si.SECOND_ROUNDS}\n" in runner
    assert 'SECOND_BASE_ORIGIN="the base\'s own, the same as the head\'s"' in runner
    assert 'SECOND_BASE_ORIGIN="copied from the head ${head_c:0:8}"' in runner
    assert 'origin="the head\'s own"' in runner
    assert ('echo "second rounds: $SECOND_ROUNDS; each: -test.run \'^\\$\' -test.bench \'^$SECOND_NAME\\$\' '
            '-test.count 1 -test.cpu 1 -test.benchmem, $SECOND_BENCHTIME_TEXT; order $ORDER_TEXT; after the '
            'profiles; into $SECOND_RAW"') in runner
    assert 'SECOND_RAW="raw-$SECOND_NAME.txt"' in runner
    assert 'BUNDLE="${BUNDLE}second benchmark: $SECOND_FILE $SECOND_NAME' in maker
