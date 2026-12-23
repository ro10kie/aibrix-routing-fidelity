"""Tests of a pull request's benchmark at the head only in the import
(harness/scrapeimport.py: read_pull_request's `head benchmark:` line,
head_run_files, check_head_bench) and in the table (harness/scrapebench.py:
result_metrics, head_name_of, head_part, pr_table's third part); of a second
benchmark whose results carry metrics of their own (further_values,
check_second, second_part); and of the committed pull requests' tables,
which the changed table code gives byte for byte (docs/design.md 5.23, 5.24,
P4-E).

The archives are tests/test_scrape_pr_second_import.py's pull-request stage
with the head's BUNDLE line, meta.txt lines and raw file added as
bench/run-scrape-bench.sh writes them; Go is faked as there."""

import re
from pathlib import Path

import pytest

from harness import scrapebench as sb
from harness import scrapeimport as si
from tests.test_scrape_pr_import import (BASE, BASE_RUN, HEAD, HEAD_RUN, NAME, PR_RUN_FILES, ROOT,  # noqa: F401
                                         CommittedBenchstat, _bundle, _committed_raw, _pr_runs, do_import,
                                         make_pr_archive, table_fake, tree)
from tests.test_scrape_pr_second_import import (CSV, RAW, SECOND, ORDER, SecondBenchstat, _and, _lines,  # noqa: F401
                                                benchstat_calls, round_lines, second_lines, with_second)
from tests.test_scrapeimport import FakeTools, laptop_identity, repo  # noqa: F401

HB = "BenchmarkScrapeCacheMemory"
HB_FILE = "pkg/metrics/scrape_cache_memory_benchmark_test.go"
HB_RAW = f"raw-{HB}.txt"
HB_SUM = "12" * 32
HB_BIN = "34" * 32
COMMITTED = ROOT / "results" / "scrape"


def head_raw_text(counts=None, name=HB, line=None) -> str:
    """The head's raw file of its benchmark at the head only, as the runner
    appends it: per round the binary's stdout (header, one result per
    sub-benchmark, PASS). `counts`: results of each sub-benchmark ("" for
    none); `line(full, r)` makes a result line in place of the usual one."""
    counts = counts if counts is not None else {"": 10}
    out = []
    for r in range(max(counts.values(), default=1)):
        out += ["goos: linux", "goarch: amd64", "pkg: github.com/vllm-project/aibrix/pkg/metrics",
                "cpu: Intel(R) Xeon(R) CPU @ 2.60GHz"]
        for i, (sub, n) in enumerate(counts.items()):
            if r < n:
                full = f"{name}/{sub}" if sub else name
                out.append(line(full, r) if line else
                           f"{full:<40}\t{7 + i:>8d}\t{144392937 + 1000 * r:>12d} ns/op\t"
                           f"{102091 + r:>12d} heap-alloc-B/cache\t{180542 - 10 * r:>12d} heap-inuse-B/cache")
        out.append("PASS")
    return "\n".join(out) + "\n"


def head_lines(after="the profiles", name=HB, file=HB_FILE, benchtime="default -test.benchtime (1s)") -> list[str]:
    """The three meta.txt lines the runner writes for the head after `profile:`
    (and after the second benchmark's lines)."""
    return [f"head benchmark: {name} in {file}, sha256 {HB_SUM}",
            f"head binary: {HEAD[:8]} ./{Path(file).parent.as_posix()}/ go1.22.6, sha256 {HB_BIN}",
            f"head rounds: 10; each: -test.run '^$' -test.bench '^{name}$' -test.count 1 -test.cpu 1, "
            f"{benchtime}; at the head only, {'after ' + after}; into raw-{name}.txt"]


def head_round_lines() -> list[str]:
    return [f"head round {r}: 12:50:00Z, load 0.10 0.20 0.30, steal_ticks 5, apt/dpkg processes 0"
            for r in range(1, 11)]


def with_head(name=HB, file=HB_FILE, after=None, counts=None, bundle=True, meta=True, raw=True):
    """The stage as the machine packs a run with a benchmark at the head only:
    BUNDLE's last line, the head's meta.txt lines (after the second
    benchmark's, if any; the rounds before `done:`) and its raw file."""
    def mutate(stage):
        if bundle:
            p = stage / "bundle" / "BUNDLE"
            p.write_text(p.read_text() + f"head benchmark: {file} {name}\n")
        if meta:
            p = stage / HEAD_RUN / "meta.txt"
            lines = p.read_text().splitlines()
            second = "second benchmark" in (stage / "bundle" / "BUNDLE").read_text()
            anchor = "second rounds: " if second else "profile: "
            i = max(k for k, x in enumerate(lines) if x.startswith(anchor)) + 1
            text = after or ("the second benchmark's rounds" if second else "the profiles")
            lines[i:i] = head_lines(text, name, file)
            j = next(k for k, x in enumerate(lines) if x.startswith("done: "))
            lines[j:j] = head_round_lines()
            p.write_text("\n".join(lines) + "\n")
        if raw:
            (stage / HEAD_RUN / f"raw-{name}.txt").write_text(head_raw_text(counts, name))
    return mutate


def placed_tree(base_extra=(), head_extra=(), top_extra=()) -> list[str]:
    """What tree() lists after a pull request's import, with extra files in
    the base's and the head's run directories and beside them."""
    out = [NAME]
    for run, extra in ((BASE_RUN, base_extra), (HEAD_RUN, head_extra)):
        out += [f"{NAME}/{run}"] + [f"{NAME}/{run}/{f}" for f in PR_RUN_FILES | set(extra)]
    return sorted(out + [f"{NAME}/{f}" for f in ("m1-compare.txt", "m1-table.md", *top_extra)])


HEAD_PART = [
    f"## The benchmark at the head only: `{HB}`",
    "",
    f"From the head's `{HB_RAW}` and `meta.txt` (docs/design.md 5.24, P4-E): it uses names the base does not have.",
    "",
    f"- {HEAD_RUN}: {HB} in {HB_FILE}, sha256 {HB_SUM}",
    f"- rounds: 10; each: -test.run '^$' -test.bench '^{HB}$' -test.count 1 -test.cpu 1, default -test.benchtime "
    f"(1s); at the head only, after the profiles; into {HB_RAW}",
    "",
    "| Sub-benchmark | n | | median | lowest | highest |",
    "|---|---|---|---:|---:|---:|",
    "|  | 10 | ns per op | 144,397,437 | 144,392,937 | 144,401,937 |",
    "|  |  | heap-alloc-B/cache | 102,095.5 | 102,091 | 102,100 |",
    "|  |  | heap-inuse-B/cache | 180,497 | 180,452 | 180,542 |",
    "",
    "n: results in the head's raw file. Medians, lowest and highest of these results; there is no base to "
    "compare with.",
]


# --- A complete archive with a benchmark at the head only -----------------------

def test_a_pull_request_with_a_benchmark_at_the_head_only_is_imported_and_placed(tmp_path, repo, capsys):
    """The raw file in the head's run directory only, no benchstat call on
    it, and the table's third part, the same bytes as `pr-table` on the
    placed directories."""
    tools = CommittedBenchstat()
    do_import(repo, make_pr_archive(tmp_path, repo, _and(_committed_raw, with_head())), tools)
    placed = repo[0] / "results" / "scrape" / NAME
    assert tree(repo) == placed_tree(head_extra={HB_RAW})
    assert (placed / HEAD_RUN / HB_RAW).read_text() == head_raw_text()
    assert len(benchstat_calls(tools)) == 5
    assert not any(HB in a for c, _, _ in benchstat_calls(tools) for a in c)
    text = (placed / "m1-table.md").read_text()
    assert [x for x in text.splitlines() if x.startswith("#")][1:] == [
        f"### {BASE_RUN} (base)", f"### {HEAD_RUN} (head)", f"## The benchmark at the head only: `{HB}`"]
    assert text.endswith("\n".join(HEAD_PART) + "\n")
    capsys.readouterr()
    sb.main(["pr-table", str(placed / BASE_RUN), str(placed / HEAD_RUN)])
    assert capsys.readouterr().out == text
    # Without the head's raw file and meta lines the table is the one before.
    (placed / HEAD_RUN / HB_RAW).unlink()
    meta = placed / HEAD_RUN / "meta.txt"
    meta.write_text("".join(x for x in meta.read_text().splitlines(keepends=True) if not x.startswith("head ")))
    assert text.startswith(sb.pr_table([placed / BASE_RUN, placed / HEAD_RUN]).rstrip("\n"))


# The second benchmark of #3818's fourth change: in pkg/cache, four
# sub-benchmarks, and a metric of its own that describes its bodies.
CHANGING = "BenchmarkPodMetricsScrapeChanging"
CHANGING_FILE = "pkg/cache/pod_metrics_scrape_changing_benchmark_test.go"
CHANGING_SUBS = {"unchanged": "0", "generating": "13.02", "request_end": "83.12", "all": "100.0"}
CHANGING_RAW = f"raw-{CHANGING}.txt"


def changing_raw_text(commit: str, changed=None) -> str:
    """The raw file of the changing benchmark at one commit: `changed`
    overrides a sub-benchmark's %changed value."""
    out = []
    for r in range(10):
        out += ["goos: linux", "goarch: amd64", "pkg: github.com/vllm-project/aibrix/pkg/cache"]
        for i, (sub, share) in enumerate(CHANGING_SUBS.items()):
            share = (changed or {}).get(sub, share)
            ns = (700000 if commit == BASE else 300000 + 100000 * i) + r
            out.append(f"{CHANGING}/{sub}\t{1700:>8d}\t{ns:>10d} ns/op\t{share:>14} %changed\t"
                       f"{505000 + i if commit == BASE else 150000 + 100000 * i:>8d} B/op\t"
                       f"{12300 if commit == BASE else 2500 + 3000 * i:>8d} allocs/op")
        out.append("PASS")
    return "\n".join(out) + "\n"


def _changing_csv() -> str:
    """benchstat -format csv of the two raw files above, written out in its
    shape: one block per unit, %changed among them."""
    blocks = []
    for unit, base, head in (
            ("sec/op", lambda i: "0.0007", lambda i: f"{0.0003 + 0.0001 * i:.4g}"),
            ("%changed", lambda i: list(CHANGING_SUBS.values())[i], lambda i: list(CHANGING_SUBS.values())[i]),
            ("B/op", lambda i: str(505000 + i), lambda i: str(150000 + 100000 * i)),
            ("allocs/op", lambda i: "12300", lambda i: str(2500 + 3000 * i))):
        rows = [",base,,head,,,", f",{unit},CI,{unit},CI,vs base,P"]
        for i, sub in enumerate(CHANGING_SUBS):
            change = "~" if unit == "%changed" else "-50.00%"
            p = "p=1.000 n=10" if unit == "%changed" else "p=0.000 n=10"
            rows.append(f"PodMetricsScrapeChanging/{sub},{base(i)},0%,{head(i)},0%,{change},{p}")
        blocks.append("\n".join(rows))
    return "goos: linux\n" + "\n\n".join(blocks) + "\n"


CHANGING_CSV = _changing_csv()


def with_changing(base_changed=None, head_changed=None):
    """with_second for the changing benchmark, with its own raw files."""
    def mutate(stage):
        with_second(CHANGING, CHANGING_FILE, tuple(CHANGING_SUBS))(stage)
        (stage / BASE_RUN / CHANGING_RAW).write_text(changing_raw_text(BASE, base_changed))
        (stage / HEAD_RUN / CHANGING_RAW).write_text(changing_raw_text(HEAD, head_changed))
    return mutate


def test_the_fourth_changes_run_is_imported_and_placed(tmp_path, repo, capsys):
    """A second benchmark in pkg/cache with a metric of its own, and a
    benchmark at the head only: both raw files placed, both parts in the
    table, %changed printed once per sub-benchmark."""
    tools = SecondBenchstat(CHANGING_CSV)
    do_import(repo, make_pr_archive(tmp_path, repo, _and(_committed_raw, with_changing(), with_head())), tools)
    placed = repo[0] / "results" / "scrape" / NAME
    assert tree(repo) == placed_tree({CHANGING_RAW}, {CHANGING_RAW, HB_RAW},
                                     (f"m1-compare-{CHANGING}.txt", f"m1-compare-{CHANGING}.csv"))
    text = (placed / "m1-table.md").read_text()
    assert [x for x in text.splitlines() if x.startswith("#")][1:] == [
        f"### {BASE_RUN} (base)", f"### {HEAD_RUN} (head)", f"## The second benchmark: `{CHANGING}`",
        f"## The benchmark at the head only: `{HB}`"]
    second = text[text.index("## The second benchmark"):text.index("## The benchmark at the head only")]
    rows = [x for x in second.splitlines() if x.startswith("| ")]
    assert rows[1:6] == [
        "| unchanged | 10/10 | ns per op | 700,000.0 ± 0% | 300,000.0 ± 0% | -50.00% (p=0.000 n=10) |",
        "|  |  | bytes per op | 505,000 ± 0% | 150,000 ± 0% | -50.00% (p=0.000 n=10) |",
        "|  |  | allocs per op | 12,300 ± 0% | 2,500 ± 0% | -50.00% (p=0.000 n=10) |",
        "|  |  | %changed | 0 | 0 | the same in every result |",
        "| generating | 10/10 | ns per op | 700,000.0 ± 0% | 400,000.0 ± 0% | -50.00% (p=0.000 n=10) |",
    ]
    assert "|  |  | %changed | 83.12 | 83.12 | the same in every result |" in rows
    assert ("A metric of the benchmark's own whose unit does not end in `/op` describes its input: it is printed "
            "once, as its raw files give it, and must be the same in every result.") in second
    assert text.endswith("\n".join(HEAD_PART).replace("after the profiles", "after the second benchmark's rounds")
                         + "\n")
    capsys.readouterr()
    sb.main(["pr-table", str(placed / BASE_RUN), str(placed / HEAD_RUN)])
    assert capsys.readouterr().out == text


@pytest.mark.parametrize("side", ["base", "head"])
def test_a_metric_that_differs_between_commits_stops_the_import(tmp_path, repo, table_fake, side):
    changed = {"generating": "13.03"}
    mutate = with_changing(**{f"{side}_changed": changed})
    with pytest.raises(si.Stop, match=re.escape(f"{CHANGING_RAW}: generating reports %changed ['13.02', '13.03']: a "
                                                "metric whose unit does not end in /op must be the same")) as e:
        do_import(repo, make_pr_archive(tmp_path, repo, mutate))
    assert e.value.code == 2
    assert tree(repo) == []


def test_a_metric_ending_in_per_op_may_differ_and_is_compared(tmp_path):
    """A metric of the benchmark's own in a unit per op: compared from
    benchstat's CSV like time, bytes and allocations."""
    dirs = _pr_runs(tmp_path)
    name = "BenchmarkX"
    for d, ns, keys in zip(dirs, ("100", "50"), ("10", "20")):
        (d / f"raw-{name}.txt").write_text("".join(
            f"{name}\t1000\t{ns} ns/op\t{keys} keys/op\t8 B/op\t1 allocs/op\n" for _ in range(10)))
    (tmp_path / f"m1-compare-{name}.csv").write_text(
        ",base,,head,,,\n,sec/op,CI,sec/op,CI,vs base,P\nX,1e-07,0%,5e-08,0%,-50.00%,p=0.000 n=10\n\n"
        ",base,,head,,,\n,keys/op,CI,keys/op,CI,vs base,P\nX,10,0%,20,0%,+100.00%,p=0.000 n=10\n\n"
        ",base,,head,,,\n,B/op,CI,B/op,CI,vs base,P\nX,8,0%,8,0%,~,p=1.000 n=10\n\n"
        ",base,,head,,,\n,allocs/op,CI,allocs/op,CI,vs base,P\nX,1,0%,1,0%,~,p=1.000 n=10\n")
    part = sb.second_part(dirs, name)
    assert "|  |  | keys/op | 10 ± 0% | 20 ± 0% | +100.00% (p=0.000 n=10) |" in part
    (tmp_path / f"m1-compare-{name}.csv").write_text(
        (tmp_path / f"m1-compare-{name}.csv").read_text().replace("X,10,0%,20,0%", "X,1234567,0%,20,0%"))
    assert "|  |  | keys/op | 1,234,567 ± 0% | 20 ± 0% | +100.00% (p=0.000 n=10) |" in sb.second_part(dirs, name)
    assert not any("describes its input" in x for x in part)


def test_the_table_refuses_a_metric_that_differs(tmp_path):
    dirs = _pr_runs(tmp_path)
    for d, commit in zip(dirs, (BASE, HEAD)):
        (d / CHANGING_RAW).write_text(changing_raw_text(BASE if commit == BASE else HEAD,
                                                        {"all": "99.9"} if commit == HEAD else None))
    (tmp_path / f"m1-compare-{CHANGING}.csv").write_text(CHANGING_CSV)
    with pytest.raises(ValueError, match=re.escape("all: %changed is not the same in every result at both commits: "
                                                   "['100.0', '99.9']")):
        sb.second_part(dirs, CHANGING)


# --- read_pull_request -------------------------------------------------------------

_PR_BUNDLE = {"pull request": [NAME], "base": [BASE], "head": [HEAD], "head url": ["https://github.com/example/aibrix.git"],
              "measurements": ["m1"], "payload": ["none"]}
_PR_STATUS = {"pull request": [NAME], "base": [BASE], "head": [HEAD]}


def test_read_pull_request_reads_the_head_benchmark_only_with_its_line():
    pr = si.read_pull_request({**_PR_BUNDLE, "head benchmark": [f"{HB_FILE} {HB}"]}, _PR_STATUS)
    assert (pr["head_bench_file"], pr["head_bench_name"]) == (HB_FILE, HB)
    assert "head_bench_name" not in si.read_pull_request(_PR_BUNDLE, _PR_STATUS)
    pr = si.read_pull_request({**_PR_BUNDLE, "second benchmark": [f"{CHANGING_FILE} {CHANGING}"],
                               "head benchmark": [f"{HB_FILE} {HB}"]}, _PR_STATUS)
    assert (pr["second_name"], pr["head_bench_name"]) == (CHANGING, HB)


@pytest.mark.parametrize("bundle,match", [
    ({"head benchmark": [f"{HB_FILE} {HB}", f"{HB_FILE} {HB}"]}, "BUNDLE: 2 head benchmark lines"),
    ({"head benchmark": [f"{HB_FILE}"]}, "is not '<path>/<name>_test.go Benchmark<name>'"),
    ({"head benchmark": [f"pkg/../x_test.go {HB}"]}, "is not '<path>/<name>_test.go Benchmark<name>'"),
    ({"head benchmark": [f"pkg/metrics/x.go {HB}"]}, "is not '<path>/<name>_test.go Benchmark<name>'"),
    ({"head benchmark": [f"{HB_FILE} Test{HB}"]}, "is not '<path>/<name>_test.go Benchmark<name>'"),
    ({"second benchmark": [f"{CHANGING_FILE} {HB}"], "head benchmark": [f"{HB_FILE} {HB}"]},
     f"BUNDLE: head benchmark {HB} is the second benchmark too"),
])
def test_read_pull_request_refuses_a_bad_head_benchmark(bundle, match):
    with pytest.raises(si.Stop, match=re.escape(match)) as e:
        si.read_pull_request({**_PR_BUNDLE, **bundle}, _PR_STATUS)
    assert e.value.code == 2


def test_a_head_benchmark_without_a_pull_request_is_refused():
    with pytest.raises(si.Stop, match="BUNDLE: a head benchmark without a pull request") as e:
        si.read_pull_request({"measurements": ["m1"], "head benchmark": [f"{HB_FILE} {HB}"]}, {})
    assert e.value.code == 2


def test_head_run_files_are_the_heads_raw_file_or_none():
    pr = {"base": BASE, "head": HEAD, "head_bench_name": HB}
    assert si.head_run_files(pr, HEAD_RUN) == {HB_RAW}
    assert si.head_run_files(pr, BASE_RUN) == set()
    assert si.head_run_files({"base": BASE, "head": HEAD}, HEAD_RUN) == set()
    assert si.head_run_files(None, HEAD_RUN) == set()


# --- check_head_bench and the layout -----------------------------------------------

def _head_line(old, new):
    return _lines(HEAD_RUN, lambda lines: [x.replace(old, new) if x.startswith("head ") else x for x in lines])


@pytest.mark.parametrize("mutate,match", [
    (_lines(HEAD_RUN, lambda ls: [x for x in ls if not x.startswith("head binary: ")]),
     f"{HEAD_RUN}/meta.txt: 'head binary' appears 0 times, expected once"),
    (_lines(HEAD_RUN, lambda ls: [y for x in ls for y in ([x, x] if x.startswith("head rounds: ") else [x])]),
     f"{HEAD_RUN}/meta.txt: 'head rounds' appears 2 times, expected once"),
    (_head_line(f"sha256 {HB_SUM}", "sha256 x"), f"{HEAD_RUN}/meta.txt: head benchmark"),
    (_head_line(f"{HB} in", "BenchmarkOther in"), f"{HEAD_RUN}/meta.txt: head benchmark"),
    (_head_line(f"{HEAD[:8]} ./pkg/metrics/", f"{BASE[:8]} ./pkg/metrics/"), f"{HEAD_RUN}/meta.txt: head binary"),
    (_head_line("./pkg/metrics/ go1.22.6", "./pkg/metrics/ go1.23.0"), f"{HEAD_RUN}/meta.txt: head binary"),
    (_head_line("-test.count 1 -test.cpu 1,", "-test.count 1 -test.cpu 1,2,"), f"{HEAD_RUN}/meta.txt: head rounds"),
    (_head_line("after the profiles", "after the rounds"), f"{HEAD_RUN}/meta.txt: head rounds"),
    (_head_line(f"into {HB_RAW}", "into raw.txt"), f"{HEAD_RUN}/meta.txt: head rounds"),
    (_lines(HEAD_RUN, lambda ls: [x for x in ls if not x.startswith("head round 7: ")]),
     f"{HEAD_RUN}/meta.txt: head rounds {[1, 2, 3, 4, 5, 6, 8, 9, 10]}, expected each of 1 to 10 once"),
    (_lines(HEAD_RUN, lambda ls: ls[:-1] + ["head round 11: x", ls[-1]]),
     f"{HEAD_RUN}/meta.txt: head rounds {list(range(1, 12))}, expected each of 1 to 10 once"),
    (_lines(HEAD_RUN, lambda ls: ls[:-1] + ["head round 01: x", ls[-1]]),
     f"{HEAD_RUN}/meta.txt: 'head round 01' is not a line the runner writes"),
    (_lines(HEAD_RUN, lambda ls: ls[:-1] + ["head extra: x", ls[-1]]),
     f"{HEAD_RUN}/meta.txt: 'head extra' is not a line the runner writes"),
    (_lines(BASE_RUN, lambda ls: ls[:-1] + [f"head benchmark: {HB} in {HB_FILE}, sha256 {HB_SUM}", ls[-1]]),
     f"{BASE_RUN}/meta.txt: 'head benchmark' at the base: the benchmark runs at the head only"),
])
def test_a_wrong_head_benchmark_meta_is_refused(tmp_path, repo, table_fake, mutate, match):
    with pytest.raises(si.Stop, match=re.escape(match)) as e:
        do_import(repo, make_pr_archive(tmp_path, repo, _and(with_head(), mutate)))
    assert e.value.code == 2
    assert tree(repo) == []


def _head_raw(text):
    def mutate(stage):
        (stage / HEAD_RUN / HB_RAW).write_text(text)
    return mutate


@pytest.mark.parametrize("mutate,match", [
    (_head_raw(head_raw_text({"": 9})), f"{HEAD_RUN}/{HB_RAW}: results per sub-benchmark {{'': 9}}, expected 10"),
    (_head_raw(head_raw_text({"": 11})), f"{HEAD_RUN}/{HB_RAW}: results per sub-benchmark {{'': 11}}, expected 10"),
    (_head_raw(head_raw_text({"a": 10, "b": 9})), "results per sub-benchmark {'a': 10, 'b': 9}, expected 10"),
    (_head_raw("goos: linux\nPASS\n"), f"{HEAD_RUN}/{HB_RAW}: results per sub-benchmark {{}}, expected 10"),
    (_head_raw(head_raw_text(line=lambda full, r: f"{full}\t7\t144392937 ns/op\t8 B/op")),
     f"not a result of {HB} at GOMAXPROCS 1 with its time first"),
    (_head_raw(head_raw_text(line=lambda full, r: f"{full}\t7\t1 ns/op\t{'5 other' if r == 3 else '5 heap'}")),
     f"{HEAD_RUN}/{HB_RAW}: the results of {HB} report different metrics"),
    (_head_raw(head_raw_text(line=lambda full, r: f"{full}-2\t7\t144392937 ns/op")),
     f"not a result of {HB} at GOMAXPROCS 1 with its time first"),
    (_head_raw(head_raw_text(line=lambda full, r: f"BenchmarkOther\t7\t144392937 ns/op")),
     f"not a result of {HB} at GOMAXPROCS 1 with its time first"),
])
def test_a_wrong_head_raw_file_is_refused(tmp_path, repo, table_fake, mutate, match):
    with pytest.raises(si.Stop, match=re.escape(match)) as e:
        do_import(repo, make_pr_archive(tmp_path, repo, _and(with_head(), mutate)))
    assert e.value.code == 2
    assert tree(repo) == []


@pytest.mark.parametrize("mutate,match", [
    (with_head(bundle=False), f"{HEAD_RUN}: missing [], extra ['{HB_RAW}']"),
    (with_head(bundle=False, raw=False), f"{HEAD_RUN}/meta.txt: 'head benchmark' without BUNDLE's head benchmark line"),
    (with_head(raw=False), f"{HEAD_RUN}: missing ['{HB_RAW}'], extra []"),
    (with_head(meta=False), f"{HEAD_RUN}/meta.txt: 'head benchmark' appears 0 times, expected once"),
    (_and(with_head(), lambda stage: (stage / BASE_RUN / HB_RAW).write_text(head_raw_text())),
     f"{BASE_RUN}: missing [], extra ['{HB_RAW}']"),
])
def test_the_layout_and_the_lines_follow_the_bundles_head_line(tmp_path, repo, table_fake, mutate, match):
    with pytest.raises(si.Stop, match=re.escape(match)) as e:
        do_import(repo, make_pr_archive(tmp_path, repo, mutate))
    assert e.value.code == 2
    assert tree(repo) == []


def test_a_benchmark_at_the_head_only_with_sub_benchmarks_is_accepted(tmp_path, repo, table_fake):
    do_import(repo, make_pr_archive(tmp_path, repo, with_head(counts={"small": 10, "large": 10})))
    assert tree(repo) == placed_tree(head_extra={HB_RAW})


def test_check_pr_run_files_takes_the_heads_raw_file(tmp_path):
    pr = {"base": BASE, "head": HEAD, "head_bench_name": HB}
    run = tmp_path / HEAD_RUN
    run.mkdir()
    for f in si.RUN_FILES | si.REPORT_FILES | {HB_RAW}:
        (run / f).write_text("x\n")
    si.check_pr_run_files(run, si.second_run_files(pr) | si.head_run_files(pr, HEAD_RUN))
    with pytest.raises(si.Stop, match=re.escape(f"extra ['{HB_RAW}']")):
        si.check_pr_run_files(run, si.second_run_files(pr))


# --- result_metrics, further_values, head_name_of, head_part ------------------------

def test_result_metrics_reads_every_metric_in_its_order():
    text = ("goos: linux\nBenchmarkX/a\t10\t5.5 ns/op\t13.02 %changed\t0 z-metric\t8 B/op\t1 allocs/op\n"
            "BenchmarkX/a     10      6 ns/op 13.02 %changed 0 z-metric 8 B/op 1 allocs/op\nPASS\n")
    assert sb.result_metrics(text, "BenchmarkX") == {"a": [
        [("ns/op", "5.5"), ("%changed", "13.02"), ("z-metric", "0"), ("B/op", "8"), ("allocs/op", "1")],
        [("ns/op", "6"), ("%changed", "13.02"), ("z-metric", "0"), ("B/op", "8"), ("allocs/op", "1")]]}
    assert sb.second_results(text, "BenchmarkX") == {"a": 2}
    assert sb.result_metrics("BenchmarkX\t2\t5 ns/op\t102091 heap-alloc-B/cache\n", "BenchmarkX", benchmem=False) == \
        {"": [[("ns/op", "5"), ("heap-alloc-B/cache", "102091")]]}
    # A benchmark at the head only may call b.ReportAllocs; a metric of its
    # own may carry a sign.
    assert sb.result_metrics("BenchmarkX\t2\t5 ns/op\t-1.5 u\t8 B/op\t1 allocs/op\n", "BenchmarkX", benchmem=False) == \
        {"": [[("ns/op", "5"), ("u", "-1.5"), ("B/op", "8"), ("allocs/op", "1")]]}


@pytest.mark.parametrize("line,benchmem", [
    ("BenchmarkX\t10\t8 B/op\t5 ns/op\t1 allocs/op", True),
    ("BenchmarkX\t10\t5 ns/op\t8 B/op", True),
    ("BenchmarkX\t10\t5 ns/op\t8 B/op\t1 allocs/op\t2 %changed", True),
    ("BenchmarkX\t10\t5 ns/op\t8 B/op\t2 %changed\t1 allocs/op", True),
    ("BenchmarkX\t10\t5 ns/op\t2 %changed\t2 %changed\t8 B/op\t1 allocs/op", True),
    ("BenchmarkX\t10\t5 ns/op\t8 B/op", False),
    ("BenchmarkX\t10\t5 ns/op\t1 allocs/op", False),
    ("BenchmarkX\t10\t5 ns/op\t8 B/op\t1 allocs/op\t2 u", False),
    ("BenchmarkX\t10\t-5 ns/op\t8 B/op\t1 allocs/op", True),
    ("BenchmarkX\t10\t5 ns/op\t+8 B/op\t1 allocs/op", True),
    ("BenchmarkX\t10\t5 ns/op\t1.2.3 %changed\t8 B/op\t1 allocs/op", True),
    ("BenchmarkX\t10\t5 ns/op\t. %changed\t8 B/op\t1 allocs/op", True),
    ("BenchmarkX\t10\t5 ns/op\t1.2.3 u", False),
    ("BenchmarkX\t10\t5 ns/op\tx %changed\t8 B/op\t1 allocs/op", True),
    ("BenchmarkX-4\t10\t5 ns/op\t8 B/op\t1 allocs/op", True),
    ("BenchmarkXY\t10\t5 ns/op\t8 B/op\t1 allocs/op", True),
])
def test_result_metrics_refuses_another_shape(line, benchmem):
    with pytest.raises(ValueError, match="not a result of BenchmarkX at GOMAXPROCS 1"):
        sb.result_metrics(line + "\n", "BenchmarkX", benchmem=benchmem)


def test_further_values_collects_each_metric_over_the_files_and_refuses_a_missing_one():
    a = "BenchmarkX/s\t1\t5 ns/op\t1.5 %changed\t8 B/op\t1 allocs/op\n"
    b = "BenchmarkX/s\t1\t6 ns/op\t1.50 %changed\t8 B/op\t1 allocs/op\n"
    assert sb.further_values([a, b], "BenchmarkX") == {"s": {"%changed": ["1.5", "1.50"]}}
    assert sb.further_values(["BenchmarkX\t1\t5 ns/op\t8 B/op\t1 allocs/op\n"], "BenchmarkX") == {"": {}}
    with pytest.raises(ValueError, match=re.escape("s: metrics [] in one result, ['%changed'] in another")):
        sb.further_values([a, "BenchmarkX/s\t1\t6 ns/op\t8 B/op\t1 allocs/op\n"], "BenchmarkX")


def _head_dirs(tmp_path, base_meta="", head_meta=None):
    dirs = []
    for run, meta in ((BASE_RUN, base_meta), (HEAD_RUN, head_meta)):
        d = tmp_path / run
        d.mkdir(parents=True)
        (d / "meta.txt").write_text(meta if meta is not None else "\n".join(head_lines()) + "\n")
        dirs.append(d)
    return dirs


def test_head_name_of_reads_the_heads_meta_only(tmp_path):
    assert sb.head_name_of(_head_dirs(tmp_path / "a")) == HB
    assert sb.head_name_of(_head_dirs(tmp_path / "b", head_meta="role: head\n")) is None
    with pytest.raises(ValueError, match="names a benchmark at the head only"):
        sb.head_name_of(_head_dirs(tmp_path / "c", base_meta=head_lines()[0] + "\n"))


def test_second_name_of_leaves_out_the_heads_raw_file(tmp_path):
    dirs = _head_dirs(tmp_path)
    (dirs[1] / HB_RAW).write_text("x\n")
    assert sb.second_name_of(dirs) is None
    for d in dirs:
        (d / RAW).write_text("x\n")
    assert sb.second_name_of(dirs) == SECOND
    (dirs[0] / HB_RAW).write_text("x\n")
    with pytest.raises(ValueError, match="a second benchmark needs one raw-<name>.txt"):
        sb.second_name_of(dirs)


def test_head_part_takes_the_medians_decimals_from_the_values(tmp_path):
    run = _head_dirs(tmp_path)[1]
    values = ("13.02", "1.5", "2", "1000.25")
    (run / HB_RAW).write_text("".join(f"{HB}/x\t2\t{v} ns/op\t{v} u\n" for v in values)
                              + "".join(f"{HB}/y\t2\t{v} ns/op\n" for v in ("3", "1", "2")))
    rows = [x for x in sb.head_part(run, HB) if x.startswith("| ") and "Sub-benchmark" not in x]
    # Of x, four values: the median is the mean of 2 and 13.02, at their most
    # precise decimals, 7.51; of y, three: the middle one, 2.
    assert rows == ["| x | 4 | ns per op | 7.51 | 1.50 | 1,000.25 |",
                    "|  |  | u | 7.51 | 1.50 | 1,000.25 |",
                    "| y | 3 | ns per op | 2 | 1 | 3 |"]
    (run / HB_RAW).write_text(f"{HB}\t2\t1 ns/op\n{HB}\t2\t2 ns/op\n")
    assert "|  | 2 | ns per op | 1.5 | 1 | 2 |" in sb.head_part(run, HB)
    # Exact in decimal: no binary rounding adds a digit.
    (run / HB_RAW).write_text(f"{HB}\t2\t2.675 ns/op\t3 B/op\t1 allocs/op\n{HB}\t2\t2.685 ns/op\t5 B/op\t1 allocs/op\n")
    rows = [x for x in sb.head_part(run, HB) if x.startswith("| ") and "Sub-benchmark" not in x]
    assert rows == ["|  | 2 | ns per op | 2.680 | 2.675 | 2.685 |", "|  |  | bytes per op | 4 | 3 | 5 |",
                    "|  |  | allocs per op | 1 | 1 | 1 |"]


def test_head_part_needs_its_raw_file_and_one_set_of_metrics(tmp_path):
    run = _head_dirs(tmp_path)[1]
    with pytest.raises(FileNotFoundError, match=f"no {HB_RAW} in {HEAD_RUN}"):
        sb.head_part(run, HB)
    (run / HB_RAW).write_text(f"{HB}\t2\t1 ns/op\t3 u\n{HB}\t2\t2 ns/op\n")
    with pytest.raises(ValueError, match="report different metrics"):
        sb.head_part(run, HB)
    (run / HB_RAW).write_text("PASS\n")
    with pytest.raises(ValueError, match="holds no result"):
        sb.head_part(run, HB)


def test_a_head_raw_file_the_table_cannot_read_stops_the_import_before_placing(tmp_path, repo, monkeypatch):
    # A raw file the import's check passes but the table refuses: its refusal
    # stops the import (exit 2), and nothing is placed.
    def refuse(run, name):
        raise ValueError("refused")
    monkeypatch.setattr(sb, "head_part", refuse)
    with pytest.raises(si.Stop, match="m1-table.md: no table: refused") as e:
        do_import(repo, make_pr_archive(tmp_path, repo, _and(_committed_raw, with_head())), CommittedBenchstat())
    assert e.value.code == 2
    assert tree(repo) == []


# --- The texts are the machine's ------------------------------------------------------

def test_the_head_benchmarks_texts_are_the_machines():
    runner = (ROOT / "bench" / "run-scrape-bench.sh").read_text()
    maker = (ROOT / "bench" / "make-scrape-bundle.sh").read_text()
    boot = (ROOT / "bench" / "vm" / "bootstrap.sh").read_text()
    assert f"\nHEAD_ROUNDS={si.HEAD_ROUNDS}\n" in runner
    assert ('echo "head rounds: $HEAD_ROUNDS; each: -test.run \'^\\$\' -test.bench \'^$HEAD_NAME\\$\' -test.count 1 '
            '-test.cpu 1, $HEAD_BENCHTIME_TEXT; at the head only, $HEAD_AFTER; into $HEAD_RAW"') in runner
    assert 'HEAD_AFTER="after the second benchmark\'s rounds"; else HEAD_AFTER="after the profiles"' in runner
    assert 'echo "head benchmark: $HEAD_NAME in $HEAD_FILE, sha256 $HEAD_SUM"' in runner
    assert 'HEAD_RAW="raw-$HEAD_NAME.txt"' in runner
    assert 'BUNDLE="${BUNDLE}head benchmark: $HB_FILE $HB_NAME' in maker
    assert 'headb="$(file_value "head benchmark" "$f")"' in boot


# --- Point 4: the committed tables, byte for byte --------------------------------------

@pytest.mark.parametrize("pr,base,head", [("pr3", "m1-f4472fdc", "m1-aa91798f"), ("pr31", "m1-f4472fdc", "m1-e40889ef")])
def test_the_committed_pull_request_tables_regenerate_byte_for_byte(pr, base, head):
    dirs = [COMMITTED / pr / base, COMMITTED / pr / head]
    assert sb.pr_table(dirs) == (COMMITTED / pr / "m1-table.md").read_text()
    assert sb.head_name_of(dirs) is None and sb.second_name_of(dirs) == SECOND
    for d in dirs:
        text = (d / RAW).read_text()
        assert sb.second_results(text, SECOND) == {s: 10 for s in sb.SECOND_BENCHMARKS[SECOND].subs}
        assert sb.further_values([text], SECOND) == {s: {} for s in sb.SECOND_BENCHMARKS[SECOND].subs}
