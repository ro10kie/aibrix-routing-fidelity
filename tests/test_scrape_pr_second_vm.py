"""Tests of a pull request's second benchmark on the machine side
(docs/design.md 5.23, P3-B (b)): bench/vm/bootstrap.sh reading the BUNDLE's
"second benchmark:" line and passing it to the M1 runner only, and
bench/run-scrape-bench.sh copying, building and running that benchmark.

- bootstrap.sh is sourced into bash with the stand-ins of
  tests/test_scrape_pr_vm.py (sh, run_child, VM_STANDINS); nothing reaches
  the network.
- run-scrape-bench.sh runs against that file's stand-ins (the stand_ins
  fixture, run_m1), with git exporting a tree per commit, a go whose
  `test -c` of the second package writes a fake binary that prints results
  for four sub-benchmarks, and a stand-in identity check that logs its
  arguments.
"""

import hashlib
import re
import shutil
from pathlib import Path

import pytest

import tests.test_scrape_pr_vm as pr_vm
from tests.test_scrape_pr_vm import (BASE, FAKE_BINARY, HEAD, HEAD_SOURCE, MAIN, PIN, STANDIN_M1,  # noqa: F401
                                     archive_files, bundle_text, expected_meta, run_child, run_m1, runner_value,
                                     sh, stand_ins, steps_of, tree_of)

pytestmark = pytest.mark.skipif(
    any(shutil.which(t) is None for t in ("bash", "sha256sum", "gzip", "tar")),
    reason="needs bash, sha256sum, gzip and tar",
)

SECOND_FILE = "pkg/metrics/build_labels_bench_test.go"
SECOND_NAME = "BenchmarkBuildMetricLabels"
SECOND_LINE = f"second benchmark: {SECOND_FILE} {SECOND_NAME}\n"
SECOND_RAW = f"raw-{SECOND_NAME}.txt"
SUBS = ["no_containers", "plain_50_env", "plain_100_env", "roleset_100_env"]
PIN8, MAIN8 = PIN[:8], MAIN[:8]


# ------------------------------------------- bootstrap: the BUNDLE's line


def check_second(tmp_path, text):
    f = tmp_path / "BUNDLE"
    f.write_text(text)
    return sh('rc=0; (check_pull_request "$F"; echo "pr=$PR_NAME file=$PR_SECOND_FILE name=$PR_SECOND_NAME")'
              ' || rc=$?; echo "rc=$rc"', F=f)


@pytest.mark.parametrize("value,file,name", [
    (f"{SECOND_FILE} {SECOND_NAME}", SECOND_FILE, SECOND_NAME),
    ("a/b_test.go BenchmarkX", "a/b_test.go", "BenchmarkX"),
    ("pkg/a-b/c.d/x.y-z_test.go Benchmark_x_1", "pkg/a-b/c.d/x.y-z_test.go", "Benchmark_x_1"),
    ("pkg_/x_test.go Benchmark9", "pkg_/x_test.go", "Benchmark9"),
])
def test_check_pull_request_reads_the_second_benchmark(tmp_path, value, file, name):
    res = check_second(tmp_path, bundle_text() + f"second benchmark: {value}\n")
    assert res.stdout.splitlines() == [f"pr=pr1 file={file} name={name}", "rc=0"], res.stderr


@pytest.mark.parametrize("before_ref", [True, False], ids=["before head ref", "after head ref"])
def test_check_pull_request_reads_the_second_benchmark_beside_a_head_ref(tmp_path, before_ref):
    ref = "head ref: refs/pull/3818/head\n"
    text = bundle_text() + (SECOND_LINE + ref if before_ref else ref + SECOND_LINE)
    f = tmp_path / "BUNDLE"
    f.write_text(text)
    res = sh('check_pull_request "$F"; echo "ref=$PR_HEAD_REF file=$PR_SECOND_FILE name=$PR_SECOND_NAME"', F=f)
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == f"ref=refs/pull/3818/head file={SECOND_FILE} name={SECOND_NAME}"


@pytest.mark.parametrize("pr", [True, False], ids=["pull request", "no pull request"])
def test_check_pull_request_without_the_line_leaves_the_second_benchmark_empty(tmp_path, pr):
    res = check_second(tmp_path, bundle_text(pr=pr))
    assert res.stdout.splitlines() == [f"pr={'pr1' if pr else ''} file= name=", "rc=0"], res.stderr


def test_check_pull_request_refuses_a_repeated_second_line(tmp_path):
    res = check_second(tmp_path, bundle_text() + SECOND_LINE + SECOND_LINE)
    assert res.stdout.strip() == "rc=2", res.stderr
    assert "stop: BUNDLE has 2 'second benchmark:' lines" in res.stderr
    # Two different lines are refused the same way.
    res = check_second(tmp_path, bundle_text() + SECOND_LINE + "second benchmark: a/b_test.go BenchmarkX\n")
    assert res.stdout.strip() == "rc=2" and "BUNDLE has 2 'second benchmark:' lines" in res.stderr


@pytest.mark.parametrize("kw", [{}, {"payload": "bench/x.txt"}, {"measurements": "session"}],
                         ids=["m1", "payload", "session"])
def test_check_pull_request_refuses_a_second_line_without_a_pull_request(tmp_path, kw):
    res = check_second(tmp_path, bundle_text(pr=False, **kw) + SECOND_LINE)
    assert res.stdout.strip() == "rc=2", res.stderr
    assert "stop: BUNDLE has a 'second benchmark:' line but no pull request" in res.stderr


BAD_SECOND = [
    "", SECOND_FILE, SECOND_NAME, f"{SECOND_NAME} {SECOND_FILE}",
    f"x_test.go {SECOND_NAME}",                          # no package directory
    f"/pkg/metrics/x_test.go {SECOND_NAME}", f"./pkg/metrics/x_test.go {SECOND_NAME}",
    f".pkg/x_test.go {SECOND_NAME}", f"-pkg/x_test.go {SECOND_NAME}",
    f"pkg/../metrics/x_test.go {SECOND_NAME}", f"pkg/metrics/..x_test.go {SECOND_NAME}",
    f"pkg//metrics/x_test.go {SECOND_NAME}",
    f"pkg/metrics/x.go {SECOND_NAME}", f"pkg/metrics/x_test.goo {SECOND_NAME}",
    f"pkg/metrics/_test.go {SECOND_NAME}", f"pkg/metrics/ {SECOND_NAME}",
    f"pkg/met rics/x_test.go {SECOND_NAME}", f"pkg/métrics/x_test.go {SECOND_NAME}",
    f"pkg/metrics/x_test.go\t{SECOND_NAME}", f"{SECOND_FILE}  {SECOND_NAME}", f" {SECOND_FILE} {SECOND_NAME}",
    f"{SECOND_FILE} {SECOND_NAME} ", f"{SECOND_FILE} {SECOND_NAME} extra",
    f"{SECOND_FILE} Benchmark", f"{SECOND_FILE} TestBuildMetricLabels", f"{SECOND_FILE} benchmarkX",
    f"{SECOND_FILE} {SECOND_NAME}/no_containers", f"{SECOND_FILE} Benchmark-X", f"{SECOND_FILE} ^{SECOND_NAME}$",
    # Every part begins with a letter or a digit: no '.' part (pkg/cache in
    # another spelling), no part or file name the go tool ignores.
    f"pkg/cache/./x_test.go {SECOND_NAME}", f"pkg/./cache/x_test.go {SECOND_NAME}",
    f"_pkg/x_test.go {SECOND_NAME}", f"pkg/metrics/_x_test.go {SECOND_NAME}", f"pkg/metrics/.x_test.go {SECOND_NAME}",
]


@pytest.mark.parametrize("value", BAD_SECOND)
def test_check_pull_request_refuses_a_bad_second_benchmark(tmp_path, value):
    res = check_second(tmp_path, bundle_text() + f"second benchmark: {value}\n")
    assert res.stdout.strip() == "rc=2", res.stderr
    assert "stop: BUNDLE's second benchmark is not '<path>/<name>_test.go Benchmark<name>'" in res.stderr


def test_check_pull_request_refuses_a_second_line_without_its_space(tmp_path):
    # Counted as a line, but its value is empty for file_value.
    res = check_second(tmp_path, bundle_text() + f"second benchmark:{SECOND_FILE} {SECOND_NAME}\n")
    assert res.stdout.strip() == "rc=2", res.stderr
    assert "BUNDLE's second benchmark is not" in res.stderr


@pytest.mark.parametrize("kw", [{"measurements": "session"}, {"payload": "bench/x.txt"}])
def test_check_pull_request_sets_the_second_benchmark_only_with_the_other_lines(tmp_path, kw):
    # A refusal after the second line was read leaves PR_SECOND_* empty, as
    # the other PR_* (an EXIT trap reads them when stop exits).
    f = tmp_path / "BUNDLE"
    f.write_text(bundle_text(**kw) + SECOND_LINE)
    res = sh('rc=0; (trap \'echo "pr=$PR_NAME file=$PR_SECOND_FILE name=$PR_SECOND_NAME"\' EXIT; '
             'check_pull_request "$F") || rc=$?; echo "rc=$rc"', F=f)
    assert res.stdout.splitlines() == ["pr= file= name=", "rc=2"], res.stderr


# --------------------------------------- bootstrap: the child, end to end

# The stand-in M1 runner logs what it got of the second benchmark first.
STANDIN_SECOND = ('echo "second=${M1_SECOND_BENCH_FILE-unset} name=${M1_SECOND_BENCH-unset}" >> "$STEP_LOG"\n'
                  + STANDIN_M1)


@pytest.fixture
def second_standin(monkeypatch):
    monkeypatch.setitem(pr_vm.BUNDLE_FILES, "bench/run-scrape-bench.sh", STANDIN_SECOND)


def test_a_pull_request_run_with_the_line_passes_it_to_the_runner(tmp_path, second_standin):
    # The caller's own values are replaced by BUNDLE's.
    res, run, log, fetches = run_child(tmp_path, bundle_text() + SECOND_LINE,
                                       M1_SECOND_BENCH_FILE="sneaked/in_test.go", M1_SECOND_BENCH="BenchmarkSneak")
    console = (run / "console.log").read_text()
    assert res.stdout.strip() == "rc=0", res.stderr + console
    assert len(fetches) == 2
    assert log == [f"second={SECOND_FILE} name={SECOND_NAME}",
                   f"commits={BASE} {HEAD} roles=base head source={HEAD_SOURCE} payload="]
    # check_bundle's print, right after the pull request's.
    lines = console.splitlines()
    i = lines.index(f"pull request pr1: base {BASE}, head {HEAD}")
    assert lines[i + 1] == f"second benchmark: {SECOND_NAME} in the head's {SECOND_FILE}, at both commits"
    assert sum(ln.startswith("second benchmark:") for ln in lines) == 1
    _, files = archive_files(tmp_path / "rf")
    assert files["rf-scrape-result/bundle/BUNDLE"] == bundle_text() + SECOND_LINE
    assert "status: ok" in files["rf-scrape-result/STATUS"].splitlines()


@pytest.mark.parametrize("pr", [True, False], ids=["pull request", "no pull request"])
def test_a_run_without_the_line_passes_no_second_benchmark(tmp_path, second_standin, pr):
    # Not even the caller's own values reach the runner.
    res, run, log, _ = run_child(tmp_path, bundle_text(pr=pr), M1_SECOND_BENCH_FILE=SECOND_FILE,
                                 M1_SECOND_BENCH=SECOND_NAME)
    console = (run / "console.log").read_text()
    assert res.stdout.strip() == "rc=0", res.stderr + console
    assert log[0] == "second=unset name=unset" and len(log) == 2
    assert not any(ln.startswith("second benchmark") for ln in console.splitlines())


def test_a_bad_second_line_stops_at_check_bundle_before_any_fetch(tmp_path, second_standin):
    res, _, log, fetches = run_child(tmp_path, bundle_text() + f"second benchmark: pkg//x_test.go {SECOND_NAME}\n")
    assert res.stdout.strip() == "rc=2", res.stderr
    assert fetches == [] and log == []
    _, files = archive_files(tmp_path / "rf")
    assert steps_of(files)[-1] == "check-bundle"
    status = files["rf-scrape-result/STATUS"]
    assert "reason: BUNDLE's second benchmark is not '<path>/<name>_test.go Benchmark<name>'\n" in status
    assert not re.search(r"^(pull request|base|head|second benchmark):", status, re.M)


@pytest.mark.parametrize("m,pr,second,passed", [
    ("m1", "pr1", True, True),
    ("m1", "pr1", False, False),
    ("m1", "", True, False),
    ("m1", "", False, False),
    ("m2", "pr1", True, False),
    ("m2", "", False, False),
])
def test_run_runner_passes_the_second_benchmark_to_m1_of_a_pull_request_only(tmp_path, m, pr, second, passed):
    b = tmp_path / "bundle"
    runner = b / ("bench/run-scrape-bench.sh" if m == "m1" else "bench/scrape/run-scrape-loop.sh")
    runner.parent.mkdir(parents=True)
    runner.write_text('echo "file=${M1_SECOND_BENCH_FILE-unset} name=${M1_SECOND_BENCH-unset}"\n')
    script = ('M="$MEAS"; B="$BDIR"; RF="$T/rf"; RUN="$RF/run"; STAGE="$RUN/rf-scrape-result"; '
              'HARNESS_COMMIT=abc; PAYLOAD=""; COMMITS="c1 c2"; PR_NAME="$PR"; '
              'PR_SECOND_FILE="$SF"; PR_SECOND_NAME="$SN"; run_measurement')
    res = sh(script, MEAS=m, BDIR=b, T=tmp_path, PR=pr, SF=SECOND_FILE if second else "",
             SN=SECOND_NAME if second else "", M1_SECOND_BENCH_FILE="sneaked in", M1_SECOND_BENCH="sneaked in")
    assert res.returncode == 0, res.stderr
    want = f"file={SECOND_FILE} name={SECOND_NAME}" if passed else "file=unset name=unset"
    assert res.stdout.strip() == want


def test_run_runner_passes_no_second_benchmark_to_m3(tmp_path):
    # The caller's M1_SECOND_* do not reach the M3 runner either.
    b = tmp_path / "bundle"
    runner = b / "bench/scrape/run-route-loop.sh"
    runner.parent.mkdir(parents=True)
    runner.write_text('echo "file=${M1_SECOND_BENCH_FILE-unset} name=${M1_SECOND_BENCH-unset}"\n')
    script = ('M=m3; B="$BDIR"; RF="$T/rf"; RUN="$RF/run"; STAGE="$RUN/rf-scrape-result"; '
              'HARNESS_COMMIT=abc; PAYLOAD=""; COMMITS="c1"; PR_NAME=""; run_measurement')
    res = sh(script, BDIR=b, T=tmp_path, M1_SECOND_BENCH_FILE="sneaked in", M1_SECOND_BENCH="sneaked in")
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "file=unset name=unset"


# --------------------------------------------------- the M1 runner

SECOND_TEXT = f"package metrics\n\nimport \"testing\"\n\nfunc {SECOND_NAME}(b *testing.B) {{\n}}\n"
SECOND_SUM = hashlib.sha256(SECOND_TEXT.encode()).hexdigest()
COPIED = f"copied from the head {MAIN8}"
OWN = "the base's own, the same as the head's"
ORDER_TEXT = (f"interleaved (M1_ORDER=interleaved): every round runs every commit, odd rounds {PIN8} {MAIN8}, "
              f"even rounds {MAIN8} {PIN8}")
# What one run of the fake second binary prints on stdout (SECOND_MODE unset).
SECOND_OUT = ("goos: linux\ngoarch: amd64\npkg: github.com/vllm-project/aibrix/pkg/metrics\n"
              + "".join(f"{SECOND_NAME}/{s}  1000000  697.5 ns/op  1104 B/op  12 allocs/op\n" for s in SUBS)
              + "PASS\n")
# The fake second binary: logs "<itself> <cwd> <arguments>", writes a line on
# stderr, and prints SECOND_OUT. SECOND_MODE=<mode>-<n> changes the n-th run
# (counted over both commits): fail exits 1, none prints no result, fewer
# drops the last sub-benchmark, more adds one.
FAKE_SECOND = r'''#!/bin/sh
echo "$0 $PWD $*" >> "@T@/second-runs.log"
n=$(wc -l < "@T@/second-runs.log" | tr -d ' ')
echo "second stderr line" >&2
case "${SECOND_MODE:-}" in
  fail-$n) echo "--- FAIL: BenchmarkBuildMetricLabels"; exit 1 ;;
  none-$n) echo "PASS"; exit 0 ;;
esac
echo "goos: linux"; echo "goarch: amd64"; echo "pkg: github.com/vllm-project/aibrix/pkg/metrics"
for s in no_containers plain_50_env plain_100_env roleset_100_env; do
  [ "${SECOND_MODE:-}" = "fewer-$n" ] && [ "$s" = roleset_100_env ] && continue
  echo "BenchmarkBuildMetricLabels/$s  1000000  697.5 ns/op  1104 B/op  12 allocs/op"
done
[ "${SECOND_MODE:-}" != "more-$n" ] || echo "BenchmarkBuildMetricLabels/extra  1000000  697.5 ns/op  1104 B/op  12 allocs/op"
echo "PASS"
'''


@pytest.fixture
def second_ins(stand_ins):
    """stand_ins, with a tree per commit (tree-<c8>; the head, MAIN, has the
    second file, the base, PIN, not), git exporting each commit's own tree, a
    go that logs its test builds ("<cwd> <arguments>" in go-test.log) and
    writes the fake second binary for any package but pkg/cache
    (FAIL_SECOND_BUILD=1: that build fails; SECOND_GO: the toolchain
    `go version` reports for a second binary), and IDENTITY_CHECK's
    stand-in, which logs its arguments one per line."""
    t = stand_ins
    for c in (PIN, MAIN):
        shutil.copytree(t / "tree", t / f"tree-{c[:8]}", symlinks=True)
    (t / f"tree-{MAIN8}" / SECOND_FILE).write_text(SECOND_TEXT)
    (t / "fake-second-binary").write_text(FAKE_SECOND.replace("@T@", str(t)))
    stub = t / "stub"
    (stub / "git").write_text(
        "#!/bin/bash\n"
        'while [ "$1" = -C ]; do shift 2; done\n'
        'case "$1" in\n'
        '  rev-parse) a="${!#}"; echo "${a%%^*}" ;;\n'
        f'  archive) COPYFILE_DISABLE=1 exec tar -cf - -C "{t}/tree-${{2:0:8}}" pkg ;;\n'
        '  *) exit 1 ;;\n'
        'esac\n')
    (stub / "go").write_text(
        "#!/bin/bash\n"
        'case "$1" in\n'
        '  version) if [ $# = 1 ]; then echo "go version go1.22.6 linux/amd64"\n'
        '           else case "$2" in */second-*) echo "$2: ${SECOND_GO:-go1.22.6}" ;; *) echo "$2: go1.22.6" ;; esac; fi ;;\n'
        '  env) case "$2" in GOFLAGS) echo -modcacherw ;; CGO_ENABLED) echo 0 ;; esac ;;\n'
        f'  test) echo "$PWD $*" >> "{t}/go-test.log"\n'
        '        src=fake-binary\n'
        '        if [ "${!#}" != ./pkg/cache/ ]; then\n'
        '          [ -z "${FAIL_SECOND_BUILD:-}" ] || { echo "second build error"; exit 1; }\n'
        '          src=fake-second-binary\n'
        '        fi\n'
        '        while [ "$1" != -o ]; do shift; done\n'
        f'        cp "{t}/$src" "$2"; chmod +x "$2" ;;\n'
        '  tool) echo "Showing nodes accounting for 2500"; echo "Type: samples"; '
        'echo "Duration: 60s, Total samples = 2500 (100.00%)" ;;\n'
        '  *) exit 1 ;;\n'
        'esac\n')
    (t / "idcheck.sh").write_text(f'printf "%s\\n" "$@" > "{t}/idcheck.args"\n')
    return t


def run_second(t: Path, out: str, **change):
    """The runner for a pull request (base PIN, head MAIN) with the second
    benchmark and the identity check's stand-in; `change` as in run_m1."""
    env = {"M1_ROLES": "base head", "M1_HEAD_SOURCE": HEAD_SOURCE, "M1_SECOND_BENCH_FILE": SECOND_FILE,
           "M1_SECOND_BENCH": SECOND_NAME, "IDENTITY_CHECK": str(t / "idcheck.sh"), **change}
    return run_m1(t, out, **env)


def roles_meta(c, smoke=False):
    """The meta.txt of a pull-request run without the second benchmark: today's,
    with the role line and (outside a smoke) the head's source text."""
    lines = expected_meta(c, MAIN if c == PIN else PIN, smoke).splitlines(keepends=True)
    role = "base" if c == PIN else "head"
    if role == "head" and not smoke:
        lines[1] = f"aibrix: {c}, {HEAD_SOURCE}\n"
    lines.insert(2, f"role: {role}\n")
    return lines


def expected_second_meta(t: Path, c, smoke=False, base_origin=COPIED, file=SECOND_FILE):
    lines = roles_meta(c, smoke)
    origin = base_origin if c == PIN else "the head's own"
    bin_sum = hashlib.sha256((t / "fake-second-binary").read_bytes()).hexdigest()
    benchtime = "-test.benchtime 100x (smoke)" if smoke else "default -test.benchtime (1s)"
    i = next(i for i, ln in enumerate(lines) if ln.startswith("profile: ")) + 1
    lines[i:i] = [
        f"second benchmark: {SECOND_NAME} in {file}, sha256 {SECOND_SUM}, {origin}\n",
        f"second binary: {c[:8]} ./{file.rsplit('/', 1)[0]}/ go1.22.6, sha256 {bin_sum}\n",
        f"second rounds: 10; each: -test.run '^$' -test.bench '^{SECOND_NAME}$' -test.count 1 -test.cpu 1 "
        f"-test.benchmem, {benchtime}; order {ORDER_TEXT}; after the profiles; into {SECOND_RAW}\n",
    ]
    j = next(i for i, ln in enumerate(lines) if ln.startswith("done: "))
    lines[j:j] = [f"second round {r}: load 0.00, apt 0; order "
                  + (f"{PIN8} {MAIN8}" if r % 2 else f"{MAIN8} {PIN8}") + "\n" for r in range(1, 11)]
    return "".join(lines)


def second_runs(t: Path):
    p = t / "second-runs.log"
    return p.read_text().splitlines() if p.exists() else []


RUN_FILES = {"meta.txt", "lscpu.txt", "raw.txt", "startup-log.txt", "bench-profile.txt", "profile-stderr.txt",
             "floor.txt", "cpu.pprof", "mem.pprof"}


@pytest.mark.parametrize("smoke", [False, True], ids=["full", "smoke"])
def test_the_runner_copies_the_heads_file_into_the_base_and_writes_the_meta_lines(second_ins, smoke):
    t = second_ins
    res = run_second(t, "out", SMOKE="1" if smoke else None)
    assert res.returncode == 0, res.stderr
    out = t / "out"
    for c in (PIN, MAIN):
        assert (out / f"m1-{c[:8]}/meta.txt").read_text() == expected_second_meta(t, c, smoke), c
        assert {p.name for p in (out / f"m1-{c[:8]}").iterdir()} == RUN_FILES | {SECOND_RAW}
    # The base's export holds the head's file now.
    assert (t / "work-out" / "src" / PIN8 / SECOND_FILE).read_text() == SECOND_TEXT
    assert not (t / f"tree-{PIN8}" / SECOND_FILE).exists()


def test_a_base_with_the_same_file_runs_its_own(second_ins):
    t = second_ins
    (t / f"tree-{PIN8}" / SECOND_FILE).write_text(SECOND_TEXT)
    res = run_second(t, "out")
    assert res.returncode == 0, res.stderr
    for c in (PIN, MAIN):
        assert (t / "out" / f"m1-{c[:8]}/meta.txt").read_text() == expected_second_meta(t, c, base_origin=OWN), c


def test_a_new_package_of_the_head_is_copied_into_an_existing_base_directory(second_ins):
    # The base has the directory (here pkg/metrics) but not the file; another
    # path of the head, in a directory the base has too.
    t = second_ins
    other = "pkg/metrics/testdata/x_bench_test.go"
    (t / f"tree-{MAIN8}" / other).write_text(SECOND_TEXT)
    res = run_second(t, "out", M1_SECOND_BENCH_FILE=other)
    assert res.returncode == 0, res.stderr
    assert (t / "out" / f"m1-{PIN8}/meta.txt").read_text() == expected_second_meta(t, PIN, file=other)
    assert (t / "work-out" / "src" / PIN8 / other).read_text() == SECOND_TEXT
    assert all(f" {t}/work-out/src/{c[:8]}/pkg/metrics/testdata " in ln
               for ln, c in zip(second_runs(t), [PIN, MAIN, MAIN, PIN]))


def test_the_second_binaries_are_built_like_the_first_and_identity_checked(second_ins):
    t = second_ins
    res = run_second(t, "out")
    assert res.returncode == 0, res.stderr
    w = t / "work-out"
    assert (t / "go-test.log").read_text().splitlines() == [
        f"{w}/src/{PIN8} test -c -trimpath -o {w}/bin/cache-{PIN8}.test ./pkg/cache/",
        f"{w}/src/{MAIN8} test -c -trimpath -o {w}/bin/cache-{MAIN8}.test ./pkg/cache/",
        f"{w}/src/{PIN8} test -c -trimpath -o {w}/bin/second-{PIN8}.test ./pkg/metrics/",
        f"{w}/src/{MAIN8} test -c -trimpath -o {w}/bin/second-{MAIN8}.test ./pkg/metrics/",
    ]
    assert (w / f"build-second-{PIN8}.log").exists() and (w / f"build-second-{MAIN8}.log").exists()
    assert f"building {PIN8}'s ./pkg/metrics/ for {SECOND_NAME} (00:00:00Z)\n" in res.stderr
    sample = runner_value("SAMPLE")
    assert (t / "idcheck.args").read_text().splitlines() == [
        "--identity-check",
        f"{w}/bin/cache-{PIN8}.test", f"{w}/src/{PIN8}/{sample}",
        f"{w}/bin/cache-{MAIN8}.test", f"{w}/src/{MAIN8}/{sample}",
        f"{w}/bin/second-{PIN8}.test", f"{w}/bin/second-{MAIN8}.test",
        str(t / "machine.txt"), str(t / "lscpu.txt"),
    ]


def test_the_second_build_gets_the_smokes_ldflags_on_macos(second_ins):
    t = second_ins
    (t / "stub" / "uname").write_text('#!/bin/bash\ncase "$1" in -m) echo arm64 ;; *) echo Darwin ;; esac\n')
    res = run_second(t, "out", SMOKE="1")
    assert res.returncode == 0, res.stderr
    w = t / "work-out"
    builds = (t / "go-test.log").read_text().splitlines()
    assert builds[2:] == [
        f"{w}/src/{c[:8]} test -c -trimpath -ldflags=-linkmode=external -o {w}/bin/second-{c[:8]}.test ./pkg/metrics/"
        for c in (PIN, MAIN)]


@pytest.mark.parametrize("smoke", [False, True], ids=["full", "smoke"])
def test_the_second_rounds_run_interleaved_after_the_profiles(second_ins, smoke):
    t = second_ins
    res = run_second(t, "out", SMOKE="1" if smoke else None)
    assert res.returncode == 0, res.stderr
    w = t / "work-out"
    # 10 rounds, also in a smoke: odd rounds the base first, even rounds the head.
    order = [c for r in range(1, 11) for c in ((PIN, MAIN) if r % 2 else (MAIN, PIN))]
    args = (f"-test.run ^$ -test.bench ^{SECOND_NAME}$ -test.benchmem -test.count 1 -test.cpu 1 -test.timeout 10m"
            + (" -test.benchtime 100x" if smoke else ""))
    assert second_runs(t) == [f"{w}/bin/second-{c[:8]}.test {w}/src/{c[:8]}/pkg/metrics {args}" for c in order]
    for c in (PIN, MAIN):
        d = t / "out" / f"m1-{c[:8]}"
        assert (d / SECOND_RAW).read_text() == SECOND_OUT * 10
        assert SECOND_NAME not in (d / "raw.txt").read_text()
    assert (w / "second-stderr.log").read_text() == "second stderr line\n" * 20
    # In the progress: every profile, then the ten rounds, then done.
    err = res.stderr.splitlines()
    rounds = [i for i, ln in enumerate(err) if ln.startswith(f"second benchmark {SECOND_NAME}, round ")]
    assert [err[i] for i in rounds] == [f"second benchmark {SECOND_NAME}, round {r} of 10 (00:00:00Z)"
                                        for r in range(1, 11)]
    last_profile = max(i for i, ln in enumerate(err) if ln.startswith("profile "))
    done = next(i for i, ln in enumerate(err) if ln.startswith("done: "))
    assert last_profile < rounds[0] and rounds[-1] < done
    assert err[done] == f"done: m1-{PIN8} m1-{MAIN8}"


def test_the_second_benchmark_leaves_the_first_benchmarks_files_alone(second_ins):
    t = second_ins
    plain = run_m1(t, "plain", M1_ROLES="base head", M1_HEAD_SOURCE=HEAD_SOURCE)
    second = run_second(t, "second")
    assert plain.returncode == 0 and second.returncode == 0, plain.stderr + second.stderr
    a, b = tree_of(t / "plain"), tree_of(t / "second")
    assert set(b) == set(a) | {f"m1-{c[:8]}/{SECOND_RAW}" for c in (PIN, MAIN)}
    for name in a:
        if name.endswith("meta.txt"):
            # Its lines are the pull request's run's, and the second ones besides.
            kept = [ln for ln in b[name].decode().splitlines(keepends=True) if not ln.startswith("second ")]
            assert "".join(kept) == a[name].decode(), name
        else:
            assert a[name] == b[name], name


@pytest.mark.parametrize("change", [
    {},
    {"M1_SECOND_BENCH_FILE": "", "M1_SECOND_BENCH": ""},
], ids=["unset", "empty"])
@pytest.mark.parametrize("roles", [False, True], ids=["no roles", "roles"])
def test_without_the_variables_the_runner_does_todays_run(second_ins, change, roles):
    # The head's tree has the file, but nothing of the second benchmark happens.
    t = second_ins
    env = {"M1_ROLES": "base head", "M1_HEAD_SOURCE": HEAD_SOURCE} if roles else {}
    res = run_m1(t, "out", IDENTITY_CHECK=str(t / "idcheck.sh"), **env, **change)
    assert res.returncode == 0, res.stderr
    out, w = t / "out", t / "work-out"
    for c in (PIN, MAIN):
        want = "".join(roles_meta(c)) if roles else expected_meta(c, MAIN if c == PIN else PIN)
        assert (out / f"m1-{c[:8]}/meta.txt").read_text() == want, c
        assert {p.name for p in (out / f"m1-{c[:8]}").iterdir()} == RUN_FILES
    assert second_runs(t) == []
    assert [ln.rsplit(" ", 1)[1] for ln in (t / "go-test.log").read_text().splitlines()] == ["./pkg/cache/"] * 2
    assert sorted(p.name for p in (w / "bin").iterdir()) == [f"cache-{PIN8}.test", f"cache-{MAIN8}.test"]
    assert not list(w.glob("*second*"))
    assert not (w / "src" / PIN8 / SECOND_FILE).exists()
    assert not any("second" in ln for ln in (t / "idcheck.args").read_text().splitlines())
    assert "second" not in res.stderr


@pytest.mark.parametrize("change,message", [
    ({"M1_SECOND_BENCH": None}, "M1_SECOND_BENCH_FILE and M1_SECOND_BENCH go together"),
    ({"M1_SECOND_BENCH": ""}, "M1_SECOND_BENCH_FILE and M1_SECOND_BENCH go together"),
    ({"M1_SECOND_BENCH_FILE": None}, "M1_SECOND_BENCH_FILE and M1_SECOND_BENCH go together"),
    ({"M1_SECOND_BENCH_FILE": ""}, "M1_SECOND_BENCH_FILE and M1_SECOND_BENCH go together"),
    ({"M1_ROLES": None}, "a second benchmark is for a pull request only (M1_ROLES)"),
    ({"M1_ROLES": "", "M1_HEAD_SOURCE": None}, "a second benchmark is for a pull request only (M1_ROLES)"),
    ({"M1_SECOND_BENCH": None, "M1_ROLES": None}, "M1_SECOND_BENCH_FILE and M1_SECOND_BENCH go together"),
    ({"M1_ORDER": "sequential"}, "a second benchmark runs with M1_ORDER=interleaved only"),
    *[({"M1_SECOND_BENCH_FILE": f}, f"M1_SECOND_BENCH_FILE must be the repository path of a _test.go file in a "
       f"package directory: {f}") for f in [
        "x_test.go", "/pkg/metrics/x_test.go", "./pkg/metrics/x_test.go", ".pkg/x_test.go", "-pkg/x_test.go",
        "pkg/../metrics/x_test.go", "pkg/metrics/..x_test.go", "pkg//metrics/x_test.go", "pkg/metrics/x.go",
        "pkg/metrics/x_test.goo", "pkg/metrics/_test.go", "pkg/metrics/", "pkg/met rics/x_test.go",
        "pkg/métrics/x_test.go", "pkg/metrics/x_test.go ", f"{SECOND_FILE} {SECOND_NAME}"]],
    *[({"M1_SECOND_BENCH": n}, f"M1_SECOND_BENCH must be a benchmark's name, Benchmark<name>: {n}") for n in [
        "Benchmark", "TestBuildMetricLabels", "benchmarkX", f"{SECOND_NAME}/no_containers", "Benchmark-X",
        f"^{SECOND_NAME}$", f"{SECOND_NAME} ", "Benchmark X", "Benchmark.X"]],
    ({"M1_SECOND_BENCH_FILE": "pkg/cache/second_bench_test.go"},
     "the second benchmark's package is pkg/cache, the first's: its copy into the base would change the first "
     "benchmark's binary"),
    ({"M1_SECOND_BENCH_FILE": runner_value("BENCH_FILE")}, "the second benchmark's package is pkg/cache, the first's"),
], ids=lambda x: str(x) if isinstance(x, dict) else None)
def test_the_runner_refuses_a_bad_second_benchmark_before_any_work(second_ins, change, message):
    t = second_ins
    res = run_second(t, "out", **change)
    assert res.returncode == 2, res.stderr
    assert f"run-scrape-bench: {message}" in res.stderr
    assert not (t / "out").exists() and not (t / "work-out").exists()


@pytest.mark.parametrize("file", ["pkg/cache/./second_bench_test.go", "pkg/./cache/second_bench_test.go"])
def test_the_runner_refuses_pkg_cache_by_another_spelling(second_ins, file):
    # A '.' part would name pkg/cache past the package check: the form check
    # refuses it, before any export.
    t = second_ins
    (t / f"tree-{MAIN8}" / "pkg/cache/second_bench_test.go").write_text(SECOND_TEXT)
    res = run_second(t, "out", M1_SECOND_BENCH_FILE=file)
    assert res.returncode == 2, res.stderr
    assert "M1_SECOND_BENCH_FILE must be the repository path of a _test.go file" in res.stderr
    assert not (t / "work-out" / "src" / PIN8 / "pkg/cache/second_bench_test.go").exists()


def _no_head_file(t):
    (t / f"tree-{MAIN8}" / SECOND_FILE).unlink()


def _head_symlink(t):
    f = t / f"tree-{MAIN8}" / SECOND_FILE
    f.rename(f.with_name("real_test.go"))
    f.symlink_to("real_test.go")


def _head_directory(t):
    f = t / f"tree-{MAIN8}" / SECOND_FILE
    f.unlink()
    f.mkdir()
    (f / "x.go").write_text("package x\n")


def _head_text(text):
    def setup(t):
        (t / f"tree-{MAIN8}" / SECOND_FILE).write_text(text)
    return setup


def _base_other(t):
    (t / f"tree-{PIN8}" / SECOND_FILE).write_text(SECOND_TEXT + "// changed\n")


def _base_symlink(t):
    # A link to a file of the same content is still not the same file.
    d = t / f"tree-{PIN8}" / "pkg/metrics"
    (d / "real_test.go").write_text(SECOND_TEXT)
    (d / Path(SECOND_FILE).name).symlink_to("real_test.go")


def _base_dangling(t):
    (t / f"tree-{PIN8}" / SECOND_FILE).symlink_to("nowhere_test.go")


def _base_directory(t):
    (t / f"tree-{PIN8}" / SECOND_FILE).mkdir()
    (t / f"tree-{PIN8}" / SECOND_FILE / "x.go").write_text("package x\n")


NO_HEAD = f"the head {MAIN8} has no file {SECOND_FILE} (the second benchmark)"
NO_FUNC = f"the head's {SECOND_FILE} defines no func {SECOND_NAME}(b *testing.B)"
OTHER_BASE = (f"the base {PIN8} has another file at {SECOND_FILE} than the head: both commits must run the same "
              "benchmark")


@pytest.mark.parametrize("setup,message", [
    (_no_head_file, NO_HEAD),
    (_head_symlink, NO_HEAD),
    (_head_directory, NO_HEAD),
    (_head_text("package metrics\n"), NO_FUNC),
    (_head_text(f"package metrics\n\nfunc {SECOND_NAME}(b *testing.B){{\n}}\n"), NO_FUNC),
    (_head_text(f"package metrics\n\nfunc {SECOND_NAME}(tb testing.TB) {{\n}}\n"), NO_FUNC),
    (_head_text(f"package metrics\n\nfunc {SECOND_NAME}X(b *testing.B) {{\n}}\n"), NO_FUNC),
    (_head_text(f"package metrics\n\n\tfunc {SECOND_NAME}(b *testing.B) {{\n}}\n"), NO_FUNC),
    (_head_text(f"package metrics\n\n// func {SECOND_NAME}(b *testing.B) {{\n"), NO_FUNC),
    (_base_other, OTHER_BASE),
    (_base_symlink, OTHER_BASE),
    (_base_dangling, OTHER_BASE),
    (_base_directory, OTHER_BASE),
], ids=["no head file", "head symlink", "head directory", "no func", "no space", "testing.TB", "longer name",
        "indented", "commented", "base other", "base symlink", "base dangling link", "base directory"])
def test_the_runner_refuses_a_second_file_that_is_not_the_heads_before_any_build(second_ins, setup, message):
    t = second_ins
    setup(t)
    res = run_second(t, "out")
    assert res.returncode == 2, res.stderr
    assert f"run-scrape-bench: {message}\n" in res.stderr
    assert "building" not in res.stderr
    assert not any((t / "work-out" / "bin").iterdir())


def test_the_runner_refuses_a_base_without_the_package(second_ins):
    t = second_ins
    other = "pkg/newpkg/new_bench_test.go"
    (t / f"tree-{MAIN8}" / "pkg/newpkg").mkdir()
    (t / f"tree-{MAIN8}" / other).write_text(SECOND_TEXT)
    res = run_second(t, "out", M1_SECOND_BENCH_FILE=other)
    assert res.returncode == 2, res.stderr
    assert f"run-scrape-bench: the base {PIN8} has no package pkg/newpkg for the second benchmark\n" in res.stderr
    assert "building" not in res.stderr
    assert not (t / "work-out" / "src" / PIN8 / "pkg/newpkg").exists()


def test_the_runner_checks_the_copy_against_the_heads_sum(second_ins):
    # sha256sum answers another sum for the base's copy than for the head's file.
    t = second_ins
    real = shutil.which("sha256sum")
    (t / "stub" / "sha256sum").write_text(
        "#!/bin/bash\n"
        'case "$1" in\n'
        f'  */src/{PIN8}/{SECOND_FILE}) echo "{"0" * 64}  $1" ;;\n'
        f'  */{runner_value("BENCH_FILE")}) echo "{runner_value("BENCH_FILE_SHA256")}  $1" ;;\n'
        f'  */{runner_value("SAMPLE")}) echo "{runner_value("SAMPLE_SHA256")}  $1" ;;\n'
        f'  *) exec "{real}" "$@" ;;\n'
        'esac\n')
    res = run_second(t, "out")
    assert res.returncode == 2, res.stderr
    assert f"run-scrape-bench: the second benchmark's file at {PIN8} is not the head's ({SECOND_FILE})\n" in res.stderr
    assert "building" not in res.stderr


def test_a_failed_second_build_stops_the_run(second_ins):
    t = second_ins
    res = run_second(t, "out", FAIL_SECOND_BUILD="1")
    assert res.returncode == 1, res.stderr
    assert f"run-scrape-bench: the build of {PIN8}'s ./pkg/metrics/ failed\n" in res.stderr
    assert "second build error" in res.stderr
    assert (t / "work-out" / f"build-second-{PIN8}.log").read_text() == "second build error\n"
    assert not (t / "idcheck.args").exists() and second_runs(t) == []


def test_a_second_binary_of_another_toolchain_stops_the_run(second_ins):
    t = second_ins
    res = run_second(t, "out", SECOND_GO="go1.23.0")
    assert res.returncode == 2, res.stderr
    assert f"run-scrape-bench: {PIN8}: the second benchmark's binary was not built by go1.22.6\n" in res.stderr
    assert not (t / "idcheck.args").exists() and second_runs(t) == []


# The n-th run of the second binary, over both commits: run 1 is round 1's
# base, 2 round 1's head, 3 round 2's head, 4 round 2's base.
@pytest.mark.parametrize("mode,message", [
    ("fail-1", f"second benchmark, round 1, {PIN8}: the benchmark failed"),
    ("fail-3", f"second benchmark, round 2, {MAIN8}: the benchmark failed"),
    ("fail-20", f"second benchmark, round 10, {PIN8}: the benchmark failed"),
    ("none-1", f"second benchmark, round 1, {PIN8}: no result"),
    ("none-4", f"second benchmark, round 2, {PIN8}: no result"),
    ("fewer-1", f"second benchmark, round 1, {MAIN8}: expected 3 results, got 4"),
    ("fewer-3", f"second benchmark, round 2, {MAIN8}: expected 4 results, got 3"),
    ("more-2", f"second benchmark, round 1, {MAIN8}: expected 4 results, got 5"),
    ("more-19", f"second benchmark, round 10, {MAIN8}: expected 4 results, got 5"),
])
def test_a_failed_or_odd_second_run_stops_the_run_before_done(second_ins, mode, message):
    t = second_ins
    res = run_second(t, "out", SECOND_MODE=mode)
    assert res.returncode == 1, res.stderr
    assert f"run-scrape-bench: {message}\n" in res.stderr
    n = int(mode.split("-")[1])
    # fewer-1 is found at the run after it.
    assert len(second_runs(t)) == (n + 1 if mode == "fewer-1" else n)
    if mode.startswith("fail"):
        assert "--- FAIL: BenchmarkBuildMetricLabels" in res.stderr
    for c in (PIN, MAIN):
        assert "done: " not in (t / "out" / f"m1-{c[:8]}/meta.txt").read_text()
    assert not any(ln.startswith("done: ") for ln in res.stderr.splitlines())
