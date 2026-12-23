"""Tests of a pull request's benchmark at the head only on the machine side
(docs/design.md 5.24, P4-E): bench/vm/bootstrap.sh reading the BUNDLE's
"head benchmark:" line and passing it to the M1 runner only, and
bench/run-scrape-bench.sh building it from the head's export and running it
at the head only; and of a second benchmark in pkg/cache, whose copy into
the base comes after every commit's pkg/cache build (the first benchmark's
binary is then the one it is without a second benchmark).

The stand-ins are tests/test_scrape_pr_second_vm.py's (second_ins), with a
go whose `test -c` writes, by its -o path, the first benchmark's fake binary
followed by a line naming the files its package held at the build, the fake
second binary, or a fake binary of the benchmark at the head only.
"""

import hashlib
import shutil

import pytest

import tests.test_scrape_pr_vm as pr_vm
from tests.test_scrape_pr_second_vm import (COPIED, MAIN8, ORDER_TEXT, PIN8, RUN_FILES, SECOND_FILE,  # noqa: F401
                                            SECOND_NAME, SECOND_RAW, SECOND_SUM, SECOND_TEXT, STANDIN_SECOND,
                                            expected_second_meta, roles_meta, run_second, second_ins, second_runs)
from tests.test_scrape_pr_vm import (BASE, HEAD, HEAD_SOURCE, MAIN, PIN, STANDIN_M1, archive_files,  # noqa: F401
                                     bundle_text, run_child, run_m1, runner_value, sh, stand_ins, steps_of)

pytestmark = pytest.mark.skipif(
    any(shutil.which(t) is None for t in ("bash", "sha256sum", "gzip", "tar")),
    reason="needs bash, sha256sum, gzip and tar",
)

HB_FILE = "pkg/metrics/scrape_cache_memory_benchmark_test.go"
HB_NAME = "BenchmarkScrapeCacheMemory"
HB_LINE = f"head benchmark: {HB_FILE} {HB_NAME}\n"
HB_RAW = f"raw-{HB_NAME}.txt"
HB_TEXT = f"package metrics\n\nimport \"testing\"\n\nfunc {HB_NAME}(b *testing.B) {{\n}}\n"
HB_SUM = hashlib.sha256(HB_TEXT.encode()).hexdigest()
CACHE_SECOND = "pkg/cache/pod_metrics_scrape_changing_benchmark_test.go"


# ------------------------------------------- bootstrap: the BUNDLE's line


def check_head(tmp_path, text):
    f = tmp_path / "BUNDLE"
    f.write_text(text)
    return sh('rc=0; (check_pull_request "$F"; echo "pr=$PR_NAME second=$PR_SECOND_NAME '
              'file=$PR_HEAD_BENCH_FILE name=$PR_HEAD_BENCH_NAME") || rc=$?; echo "rc=$rc"', F=f)


@pytest.mark.parametrize("extra", ["", f"second benchmark: {SECOND_FILE} {SECOND_NAME}\n",
                                   "head ref: refs/pull/3818/head\n"], ids=["alone", "after the second", "after a ref"])
def test_check_pull_request_reads_the_head_benchmark(tmp_path, extra):
    res = check_head(tmp_path, bundle_text() + extra + HB_LINE)
    second = SECOND_NAME if "second" in extra else ""
    assert res.stdout.splitlines() == [f"pr=pr1 second={second} file={HB_FILE} name={HB_NAME}", "rc=0"], res.stderr


@pytest.mark.parametrize("pr", [True, False], ids=["pull request", "no pull request"])
def test_check_pull_request_without_the_line_leaves_the_head_benchmark_empty(tmp_path, pr):
    res = check_head(tmp_path, bundle_text(pr=pr))
    assert res.stdout.splitlines() == [f"pr={'pr1' if pr else ''} second= file= name=", "rc=0"], res.stderr


@pytest.mark.parametrize("text,message", [
    (bundle_text() + HB_LINE + HB_LINE, "BUNDLE has 2 'head benchmark:' lines"),
    (bundle_text(pr=False) + HB_LINE, "BUNDLE has a 'head benchmark:' line but no pull request"),
    (bundle_text() + f"second benchmark: {SECOND_FILE} {HB_NAME}\n" + HB_LINE,
     "BUNDLE's head benchmark has the second benchmark's name"),
    *[(bundle_text() + f"head benchmark: {v}\n", "BUNDLE's head benchmark is not '<path>/<name>_test.go Benchmark<name>'")
      for v in ("", HB_FILE, f"{HB_NAME} {HB_FILE}", f"x_test.go {HB_NAME}", f"pkg//metrics/x_test.go {HB_NAME}",
                f"pkg/../metrics/x_test.go {HB_NAME}", f"pkg/metrics/x.go {HB_NAME}", f"{HB_FILE} Test{HB_NAME}",
                f"{HB_FILE} {HB_NAME} extra", f"pkg/./metrics/x_test.go {HB_NAME}")],
])
def test_check_pull_request_refuses_a_bad_head_benchmark(tmp_path, text, message):
    res = check_head(tmp_path, text)
    assert res.stdout.strip() == "rc=2", res.stderr
    assert f"stop: {message}" in res.stderr


# --------------------------------------- bootstrap: the child, end to end

STANDIN_HEAD = ('echo "head=${M1_HEAD_BENCH_FILE-unset} name=${M1_HEAD_BENCH-unset}" >> "$STEP_LOG"\n'
                + STANDIN_SECOND)


@pytest.fixture
def head_standin(monkeypatch):
    monkeypatch.setitem(pr_vm.BUNDLE_FILES, "bench/run-scrape-bench.sh", STANDIN_HEAD)


def test_a_pull_request_run_with_the_line_passes_it_to_the_runner(tmp_path, head_standin):
    res, run, log, fetches = run_child(tmp_path, bundle_text() + HB_LINE,
                                       M1_HEAD_BENCH_FILE="sneaked/in_test.go", M1_HEAD_BENCH="BenchmarkSneak")
    console = (run / "console.log").read_text()
    assert res.stdout.strip() == "rc=0", res.stderr + console
    assert len(fetches) == 2
    assert log[:2] == [f"head={HB_FILE} name={HB_NAME}", "second=unset name=unset"]
    lines = console.splitlines()
    i = lines.index(f"pull request pr1: base {BASE}, head {HEAD}")
    assert lines[i + 1] == f"head benchmark: {HB_NAME} in the head's {HB_FILE}, at the head only"
    _, files = archive_files(tmp_path / "rf")
    assert files["rf-scrape-result/bundle/BUNDLE"] == bundle_text() + HB_LINE


@pytest.mark.parametrize("pr", [True, False], ids=["pull request", "no pull request"])
def test_a_run_without_the_line_passes_no_head_benchmark(tmp_path, head_standin, pr):
    res, run, log, _ = run_child(tmp_path, bundle_text(pr=pr), M1_HEAD_BENCH_FILE=HB_FILE, M1_HEAD_BENCH=HB_NAME)
    assert res.stdout.strip() == "rc=0", res.stderr + (run / "console.log").read_text()
    assert log[0] == "head=unset name=unset"
    assert not any(ln.startswith("head benchmark") for ln in (run / "console.log").read_text().splitlines())


def test_a_bad_head_line_stops_at_check_bundle_before_any_fetch(tmp_path, head_standin):
    res, _, log, fetches = run_child(tmp_path, bundle_text() + f"head benchmark: pkg//x_test.go {HB_NAME}\n")
    assert res.stdout.strip() == "rc=2", res.stderr
    assert fetches == [] and log == []
    _, files = archive_files(tmp_path / "rf")
    assert steps_of(files)[-1] == "check-bundle"


@pytest.mark.parametrize("m,pr,hb,passed", [
    ("m1", "pr1", True, True), ("m1", "pr1", False, False), ("m1", "", True, False), ("m2", "pr1", True, False),
])
def test_run_runner_passes_the_head_benchmark_to_m1_of_a_pull_request_only(tmp_path, m, pr, hb, passed):
    b = tmp_path / "bundle"
    runner = b / ("bench/run-scrape-bench.sh" if m == "m1" else "bench/scrape/run-scrape-loop.sh")
    runner.parent.mkdir(parents=True)
    runner.write_text('echo "file=${M1_HEAD_BENCH_FILE-unset} name=${M1_HEAD_BENCH-unset}"\n')
    script = ('M="$MEAS"; B="$BDIR"; RF="$T/rf"; RUN="$RF/run"; STAGE="$RUN/rf-scrape-result"; '
              'HARNESS_COMMIT=abc; PAYLOAD=""; COMMITS="c1 c2"; PR_NAME="$PR"; PR_SECOND_NAME=""; '
              'PR_HEAD_BENCH_FILE="$HF"; PR_HEAD_BENCH_NAME="$HN"; run_measurement')
    res = sh(script, MEAS=m, BDIR=b, T=tmp_path, PR=pr, HF=HB_FILE if hb else "", HN=HB_NAME if hb else "",
             M1_HEAD_BENCH_FILE="sneaked in", M1_HEAD_BENCH="sneaked in")
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == (f"file={HB_FILE} name={HB_NAME}" if passed else "file=unset name=unset")


def test_run_runner_passes_no_head_benchmark_to_m3(tmp_path):
    b = tmp_path / "bundle"
    runner = b / "bench/scrape/run-route-loop.sh"
    runner.parent.mkdir(parents=True)
    runner.write_text('echo "file=${M1_HEAD_BENCH_FILE-unset} name=${M1_HEAD_BENCH-unset}"\n')
    script = ('M=m3; B="$BDIR"; RF="$T/rf"; RUN="$RF/run"; STAGE="$RUN/rf-scrape-result"; '
              'HARNESS_COMMIT=abc; PAYLOAD=""; COMMITS="c1"; PR_NAME=""; run_measurement')
    res = sh(script, BDIR=b, T=tmp_path, M1_HEAD_BENCH_FILE="sneaked in", M1_HEAD_BENCH="sneaked in")
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "file=unset name=unset"


# --------------------------------------------------- the M1 runner

# What one run of the fake binary of the benchmark at the head only prints.
HB_OUT = ("goos: linux\ngoarch: amd64\npkg: github.com/vllm-project/aibrix/pkg/metrics\n"
          f"{HB_NAME}  2  144392937 ns/op  102091 heap-alloc-B/cache  180542 heap-inuse-B/cache\nPASS\n")
# HEAD_MODE=<mode>-<n> changes its n-th run: fail exits 1, none prints no
# result, more prints a second one.
FAKE_HEAD = r'''#!/bin/sh
echo "$0 $PWD $*" >> "@T@/head-runs.log"
n=$(wc -l < "@T@/head-runs.log" | tr -d ' ')
echo "head stderr line" >&2
case "${HEAD_MODE:-}" in
  fail-$n) echo "--- FAIL: BenchmarkScrapeCacheMemory"; exit 1 ;;
  none-$n) echo "PASS"; exit 0 ;;
esac
echo "goos: linux"; echo "goarch: amd64"; echo "pkg: github.com/vllm-project/aibrix/pkg/metrics"
echo "BenchmarkScrapeCacheMemory  2  144392937 ns/op  102091 heap-alloc-B/cache  180542 heap-inuse-B/cache"
[ "${HEAD_MODE:-}" != "more-$n" ] || echo "BenchmarkScrapeCacheMemory  2  144392937 ns/op  102091 heap-alloc-B/cache  180542 heap-inuse-B/cache"
echo "PASS"
'''


@pytest.fixture
def head_ins(second_ins):
    """second_ins, with the head's file of the benchmark at the head only, and
    a go whose `test -c` writes by its -o path: for cache-*, the first
    benchmark's fake binary and a line with the sorted names and sha256 of
    the files the package held at the build; for second-*, the fake second
    binary; for headonly-*, FAKE_HEAD (FAIL_HEAD_BUILD=1: that build fails;
    HEAD_GO: the toolchain `go version` reports for it)."""
    t = second_ins
    (t / f"tree-{MAIN8}" / HB_FILE).write_text(HB_TEXT)
    (t / "fake-head-binary").write_text(FAKE_HEAD.replace("@T@", str(t)))
    (t / "stub" / "go").write_text(
        "#!/bin/bash\n"
        'case "$1" in\n'
        '  version) if [ $# = 1 ]; then echo "go version go1.22.6 linux/amd64"\n'
        '           else case "$2" in */second-*) echo "$2: ${SECOND_GO:-go1.22.6}" ;;\n'
        '                             */headonly-*) echo "$2: ${HEAD_GO:-go1.22.6}" ;; *) echo "$2: go1.22.6" ;; esac; fi ;;\n'
        '  env) case "$2" in GOFLAGS) echo -modcacherw ;; CGO_ENABLED) echo 0 ;; esac ;;\n'
        f'  test) echo "$PWD $*" >> "{t}/go-test.log"\n'
        '        pkg="${!#}"\n'
        '        while [ "$1" != -o ]; do shift; done\n'
        '        case "$2" in\n'
        f'          */cache-*) cp "{t}/fake-binary" "$2"\n'
        '                     echo "# built from: $(cd "$pkg" && for f in $(ls | LC_ALL=C sort); do '
        'echo "$f=$(sha256sum < "$f" | cut -c1-16)"; done | tr \'\\n\' \' \')" >> "$2" ;;\n'
        f'          */second-*) cp "{t}/fake-second-binary" "$2" ;;\n'
        '          */headonly-*) [ -z "${FAIL_HEAD_BUILD:-}" ] || { echo "head build error"; exit 1; }\n'
        f'                        cp "{t}/fake-head-binary" "$2" ;;\n'
        '        esac\n'
        '        chmod +x "$2" ;;\n'
        '  tool) echo "Showing nodes accounting for 2500"; echo "Type: samples"; '
        'echo "Duration: 60s, Total samples = 2500 (100.00%)" ;;\n'
        '  *) exit 1 ;;\n'
        'esac\n')
    return t


def run_head(t, out, second=True, **change):
    """The runner for a pull request with the benchmark at the head only (and
    by default the second benchmark); `change` as in run_m1."""
    env = {"M1_HEAD_BENCH_FILE": HB_FILE, "M1_HEAD_BENCH": HB_NAME, **change}
    if not second:
        env.update({"M1_SECOND_BENCH_FILE": None, "M1_SECOND_BENCH": None})
    return run_second(t, out, **env)


def head_runs(t):
    p = t / "head-runs.log"
    return p.read_text().splitlines() if p.exists() else []


def binary_sum(t, out, c):
    return hashlib.sha256((t / f"work-{out}" / "bin" / f"cache-{c[:8]}.test").read_bytes()).hexdigest()


def head_meta(t, smoke=False, after="the second benchmark's rounds"):
    """The head's three lines and its rounds, as the runner writes them."""
    bin_sum = hashlib.sha256((t / "fake-head-binary").read_bytes()).hexdigest()
    benchtime = "-test.benchtime 2x (smoke)" if smoke else "default -test.benchtime (1s)"
    return ([f"head benchmark: {HB_NAME} in {HB_FILE}, sha256 {HB_SUM}\n",
             f"head binary: {MAIN8} ./pkg/metrics/ go1.22.6, sha256 {bin_sum}\n",
             f"head rounds: 10; each: -test.run '^$' -test.bench '^{HB_NAME}$' -test.count 1 -test.cpu 1, "
             f"{benchtime}; at the head only, after {after}; into {HB_RAW}\n"],
            [f"head round {r}: load 0.00, apt 0\n" for r in range(1, 11)])


def with_head_meta(text, lines, rounds, after_key):
    out = text.splitlines(keepends=True)
    i = max(k for k, x in enumerate(out) if x.startswith(after_key)) + 1
    out[i:i] = lines
    j = next(k for k, x in enumerate(out) if x.startswith("done: "))
    out[j:j] = rounds
    return "".join(out)


@pytest.mark.parametrize("smoke", [False, True], ids=["full", "smoke"])
def test_the_head_benchmark_runs_at_the_head_only_after_the_second_rounds(head_ins, smoke):
    t = head_ins
    res = run_head(t, "out", SMOKE="1" if smoke else None)
    assert res.returncode == 0, res.stderr
    out, w = t / "out", t / "work-out"
    # The base's meta.txt and files are the second benchmark's run's.
    base_meta = (out / f"m1-{PIN8}/meta.txt").read_text()
    assert base_meta.replace(binary_line(t, "out", PIN), "") == \
        expected_second_meta(t, PIN, smoke).replace(binary_line(t, None, PIN), "")
    assert {p.name for p in (out / f"m1-{PIN8}").iterdir()} == RUN_FILES | {SECOND_RAW}
    # The head's has the three lines after the second benchmark's, its rounds
    # after the second rounds, and the raw file.
    lines, rounds = head_meta(t, smoke)
    head_text = (out / f"m1-{MAIN8}/meta.txt").read_text()
    expected = expected_second_meta(t, MAIN, smoke).splitlines(keepends=True)
    i = next(k for k, x in enumerate(expected) if x.startswith("second rounds: ")) + 1
    expected[i:i] = lines
    j = next(k for k, x in enumerate(expected) if x.startswith("done: "))
    expected[j:j] = rounds
    assert head_text.replace(binary_line(t, "out", MAIN), "") == \
        "".join(expected).replace(binary_line(t, None, MAIN), "")
    assert {p.name for p in (out / f"m1-{MAIN8}").iterdir()} == RUN_FILES | {SECOND_RAW, HB_RAW}
    assert (out / f"m1-{MAIN8}" / HB_RAW).read_text() == HB_OUT * 10
    # 10 runs, of the head's binary, in the head's export's package.
    args = (f"-test.run ^$ -test.bench ^{HB_NAME}$ -test.count 1 -test.cpu 1 -test.timeout 10m"
            + (" -test.benchtime 2x" if smoke else ""))
    assert head_runs(t) == [f"{w}/bin/headonly-{MAIN8}.test {w}/src/{MAIN8}/pkg/metrics {args}"] * 10
    assert (w / "headonly-stderr.log").read_text() == "head stderr line\n" * 10
    err = res.stderr.splitlines()
    rounds_at = [i for i, ln in enumerate(err) if ln.startswith(f"benchmark at the head only {HB_NAME}, round ")]
    assert [err[i] for i in rounds_at] == [f"benchmark at the head only {HB_NAME}, round {r} of 10 (00:00:00Z)"
                                           for r in range(1, 11)]
    last_second = max(i for i, ln in enumerate(err) if ln.startswith(f"second benchmark {SECOND_NAME}, round "))
    done = next(i for i, ln in enumerate(err) if ln.startswith("done: "))
    assert last_second < rounds_at[0] and rounds_at[-1] < done


def binary_line(t, out, c):
    """The `binary:` line of commit c's meta.txt: the fake binary of this go
    (cache-* with its line of files) in run `out`, or the plain fake binary
    of tests/test_scrape_pr_vm.py (None)."""
    if out is None:
        digest = hashlib.sha256(pr_vm.FAKE_BINARY.encode()).hexdigest()
    else:
        digest = binary_sum(t, out, c)
    return f"binary: {c[:8]} go1.22.6, sha256 {digest}\n"


def test_without_the_second_benchmark_the_head_rounds_follow_the_profiles(head_ins):
    t = head_ins
    res = run_head(t, "out", second=False)
    assert res.returncode == 0, res.stderr
    out = t / "out"
    assert {p.name for p in (out / f"m1-{PIN8}").iterdir()} == RUN_FILES
    assert {p.name for p in (out / f"m1-{MAIN8}").iterdir()} == RUN_FILES | {HB_RAW}
    lines, rounds = head_meta(t, after="the profiles")
    base = "".join(roles_meta(PIN)).replace(binary_line(t, None, PIN), binary_line(t, "out", PIN))
    assert (out / f"m1-{PIN8}/meta.txt").read_text() == base
    head = "".join(roles_meta(MAIN)).replace(binary_line(t, None, MAIN), binary_line(t, "out", MAIN))
    assert (out / f"m1-{MAIN8}/meta.txt").read_text() == with_head_meta(head, lines, rounds, "profile: ")
    assert second_runs(t) == [] and len(head_runs(t)) == 10


def test_the_head_binary_is_built_from_the_heads_export_and_identity_checked(head_ins):
    t = head_ins
    res = run_head(t, "out")
    assert res.returncode == 0, res.stderr
    w = t / "work-out"
    builds = (t / "go-test.log").read_text().splitlines()
    assert builds[-1] == f"{w}/src/{MAIN8} test -c -trimpath -o {w}/bin/headonly-{MAIN8}.test ./pkg/metrics/"
    assert len(builds) == 5 and not any(f"headonly-{PIN8}" in b for b in builds)
    assert (w / f"build-headonly-{MAIN8}.log").exists()
    assert f"building {MAIN8}'s ./pkg/metrics/ for {HB_NAME} (00:00:00Z)\n" in res.stderr
    args = (t / "idcheck.args").read_text().splitlines()
    assert args[-3:] == [f"{w}/bin/headonly-{MAIN8}.test", str(t / "machine.txt"), str(t / "lscpu.txt")]
    # The base's export never gets the file.
    assert not (w / "src" / PIN8 / HB_FILE).exists()


@pytest.mark.parametrize("change,message", [
    ({"M1_HEAD_BENCH": None}, "M1_HEAD_BENCH_FILE and M1_HEAD_BENCH go together"),
    ({"M1_HEAD_BENCH_FILE": ""}, "M1_HEAD_BENCH_FILE and M1_HEAD_BENCH go together"),
    ({"M1_ROLES": None, "M1_SECOND_BENCH_FILE": None, "M1_SECOND_BENCH": None},
     "a benchmark at the head only is for a pull request only (M1_ROLES)"),
    ({"M1_HEAD_BENCH_FILE": "pkg/metrics/x.go"},
     "M1_HEAD_BENCH_FILE must be the repository path of a _test.go file in a package directory: pkg/metrics/x.go"),
    ({"M1_HEAD_BENCH_FILE": "pkg/./metrics/x_test.go"},
     "M1_HEAD_BENCH_FILE must be the repository path of a _test.go file in a package directory"),
    ({"M1_HEAD_BENCH": f"Test{HB_NAME}"}, f"M1_HEAD_BENCH must be a benchmark's name, Benchmark<name>: Test{HB_NAME}"),
    ({"M1_HEAD_BENCH": SECOND_NAME}, f"M1_HEAD_BENCH is the second benchmark's name too: {SECOND_NAME}"),
], ids=lambda x: str(x) if isinstance(x, dict) else None)
def test_the_runner_refuses_a_bad_head_benchmark_before_any_work(head_ins, change, message):
    t = head_ins
    res = run_head(t, "out", **change)
    assert res.returncode == 2, res.stderr
    assert f"run-scrape-bench: {message}" in res.stderr
    assert not (t / "out").exists() and not (t / "work-out").exists()


@pytest.mark.parametrize("setup,message", [
    (lambda t: (t / f"tree-{MAIN8}" / HB_FILE).unlink(),
     f"the head {MAIN8} has no file {HB_FILE} (the benchmark at the head only)"),
    (lambda t: (t / f"tree-{MAIN8}" / HB_FILE).write_text("package metrics\n"),
     f"the head's {HB_FILE} defines no func {HB_NAME}(b *testing.B)"),
], ids=["no file", "no func"])
def test_the_runner_refuses_a_head_file_before_any_build(head_ins, setup, message):
    t = head_ins
    setup(t)
    res = run_head(t, "out")
    assert res.returncode == 2, res.stderr
    assert f"run-scrape-bench: {message}\n" in res.stderr
    assert "building" not in res.stderr


def test_a_failed_head_build_or_another_toolchain_stops_the_run(head_ins):
    t = head_ins
    res = run_head(t, "a", FAIL_HEAD_BUILD="1")
    assert res.returncode == 1, res.stderr
    assert f"run-scrape-bench: the build of {MAIN8}'s ./pkg/metrics/ failed\n" in res.stderr
    assert not (t / "idcheck.args").exists() and head_runs(t) == []
    res = run_head(t, "b", HEAD_GO="go1.23.0")
    assert res.returncode == 2, res.stderr
    assert f"run-scrape-bench: {MAIN8}: the binary of the benchmark at the head only was not built by go1.22.6\n" \
        in res.stderr


@pytest.mark.parametrize("mode,message", [
    ("fail-1", f"benchmark at the head only, round 1, {MAIN8}: the benchmark failed"),
    ("fail-10", f"benchmark at the head only, round 10, {MAIN8}: the benchmark failed"),
    ("none-4", f"benchmark at the head only, round 4, {MAIN8}: no result"),
    ("more-7", f"benchmark at the head only, round 7, {MAIN8}: expected 1 results, got 2"),
])
def test_a_failed_or_odd_head_run_stops_the_run_before_done(head_ins, mode, message):
    t = head_ins
    res = run_head(t, "out", HEAD_MODE=mode)
    assert res.returncode == 1, res.stderr
    assert f"run-scrape-bench: {message}\n" in res.stderr
    assert len(head_runs(t)) == int(mode.split("-")[1])
    for c in (PIN, MAIN):
        assert "done: " not in (t / "out" / f"m1-{c[:8]}/meta.txt").read_text()


@pytest.mark.parametrize("change", [{}, {"M1_HEAD_BENCH_FILE": "", "M1_HEAD_BENCH": ""}], ids=["unset", "empty"])
def test_without_the_variables_nothing_runs_at_the_head_only(head_ins, change):
    t = head_ins
    res = run_second(t, "out", **change)
    assert res.returncode == 0, res.stderr
    assert head_runs(t) == []
    assert not list((t / "work-out").glob("*headonly*")) and not list((t / "work-out" / "bin").glob("headonly-*"))
    for c in (PIN, MAIN):
        meta = (t / "out" / f"m1-{c[:8]}/meta.txt").read_text()
        assert not any(ln.startswith("head ") for ln in meta.splitlines())
        assert {p.name for p in (t / "out" / f"m1-{c[:8]}").iterdir()} == RUN_FILES | {SECOND_RAW}
    assert "head only" not in res.stderr


# ------------------------ a second benchmark in the first benchmark's package


def test_a_second_benchmark_in_pkg_cache_is_copied_after_the_pkg_cache_builds(head_ins):
    t = head_ins
    (t / f"tree-{MAIN8}" / CACHE_SECOND).write_text(SECOND_TEXT.replace("package metrics", "package cache"))
    res = run_second(t, "out", M1_SECOND_BENCH_FILE=CACHE_SECOND)
    assert res.returncode == 0, res.stderr
    w = t / "work-out"
    assert (t / "go-test.log").read_text().splitlines() == [
        f"{w}/src/{PIN8} test -c -trimpath -o {w}/bin/cache-{PIN8}.test ./pkg/cache/",
        f"{w}/src/{MAIN8} test -c -trimpath -o {w}/bin/cache-{MAIN8}.test ./pkg/cache/",
        f"{w}/src/{PIN8} test -c -trimpath -o {w}/bin/second-{PIN8}.test ./pkg/cache/",
        f"{w}/src/{MAIN8} test -c -trimpath -o {w}/bin/second-{MAIN8}.test ./pkg/cache/",
    ]
    # The base's pkg/cache binary was built from its export as it is: its
    # package did not hold the head's file then; the export holds it now.
    built = (w / "bin" / f"cache-{PIN8}.test").read_text().splitlines()[-1]
    assert built.startswith("# built from: ") and "pod_metrics_scrape_changing" not in built
    assert "pod_metrics_scrape_changing" in (w / "bin" / f"cache-{MAIN8}.test").read_text().splitlines()[-1]
    assert (w / "src" / PIN8 / CACHE_SECOND).exists()
    meta = (t / "out" / f"m1-{PIN8}/meta.txt").read_text()
    assert f"second benchmark: {SECOND_NAME} in {CACHE_SECOND}, sha256 " in meta and f", {COPIED}\n" in meta
    assert f"second binary: {PIN8} ./pkg/cache/ go1.22.6, sha256 " in meta
    assert all(f" {w}/src/{c[:8]}/pkg/cache " in ln for ln, c in zip(second_runs(t), [PIN, MAIN, MAIN, PIN]))


def test_the_bases_first_binary_is_the_same_file_with_and_without_a_second_benchmark_in_its_package(head_ins):
    t = head_ins
    (t / f"tree-{MAIN8}" / CACHE_SECOND).write_text(SECOND_TEXT.replace("package metrics", "package cache"))
    plain = run_m1(t, "plain", M1_ROLES="base head", M1_HEAD_SOURCE=HEAD_SOURCE)
    second = run_second(t, "second", M1_SECOND_BENCH_FILE=CACHE_SECOND)
    both = run_head(t, "both", M1_SECOND_BENCH_FILE=CACHE_SECOND)
    assert plain.returncode == 0 and second.returncode == 0 and both.returncode == 0, plain.stderr + second.stderr
    for c in (PIN, MAIN):
        sums = {binary_sum(t, out, c) for out in ("plain", "second", "both")}
        assert len(sums) == 1, c
        line = binary_line(t, "plain", c)
        for out in ("plain", "second", "both"):
            assert line in (t / out / f"m1-{c[:8]}/meta.txt").read_text()
    # A binary built after the copy would not be the same file: this go's
    # binary names the package's files.
    copied = (t / "work-second" / "bin" / f"cache-{PIN8}.test").read_text()
    assert "pod_metrics_scrape_changing" not in copied


def test_the_second_benchmark_in_pkg_cache_leaves_the_first_benchmarks_files_alone(head_ins):
    t = head_ins
    (t / f"tree-{MAIN8}" / CACHE_SECOND).write_text(SECOND_TEXT.replace("package metrics", "package cache"))
    plain = run_m1(t, "plain", M1_ROLES="base head", M1_HEAD_SOURCE=HEAD_SOURCE)
    second = run_second(t, "second", M1_SECOND_BENCH_FILE=CACHE_SECOND)
    assert plain.returncode == 0 and second.returncode == 0, plain.stderr + second.stderr
    a, b = pr_vm.tree_of(t / "plain"), pr_vm.tree_of(t / "second")
    assert set(b) == set(a) | {f"m1-{c[:8]}/{SECOND_RAW}" for c in (PIN, MAIN)}
    for name in a:
        if name.endswith("meta.txt"):
            kept = [ln for ln in b[name].decode().splitlines(keepends=True) if not ln.startswith("second ")]
            assert "".join(kept) == a[name].decode(), name
        else:
            assert a[name] == b[name], name
