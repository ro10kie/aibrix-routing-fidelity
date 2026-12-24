"""Tests of bench/scrape/run-scrape-loop.sh's pull-request mode (docs/design.md
5.24, R4-H): M2 for three commits (base, variant, head), three workloads and
two intervals.

- The runner runs to its end as a smoke (SMOKE=1) against stand-ins on PATH:
  uname (macOS, so nothing is pinned), go (it "builds" by copying a stand-in
  test binary and a stand-in fake engine), git (it answers rev-parse and
  archives a fake tree) and date (a fixed clock), and a stand-in common.sh.
  The stand-in test binary prints a result line from the variables the runner
  gives it; the stand-in engine prints the ready line the runner expects and
  logs its flags. xz is the real one: the runner decompresses the frames.
- Without M2_ROLES the runner must give what it gave before the mode was
  added: both are run against the same stand-ins and their outputs compared.
- Outside a smoke the settings are fixed; that path needs a Linux machine and
  is checked here only by the refusals before any work.
"""

import hashlib
import json
import lzma
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "bench" / "scrape" / "run-scrape-loop.sh"

pytestmark = pytest.mark.skipif(
    any(shutil.which(t) is None for t in ("bash", "git", "tar", "xz", "shasum")),
    reason="needs bash, git, tar, xz and shasum",
)

BASE = "aaaaaaaa11111111111111111111111111111111"
VARIANT = "cccccccc33333333333333333333333333333333"
HEAD = "bbbbbbbb22222222222222222222222222222222"
COMMITS = [BASE, VARIANT, HEAD]
ROLES = ["base", "variant", "head"]
HARNESS = "d" * 40
SOURCE = "fetched from the pull request's fork (head url in bundle/BUNDLE) (depth 1), exported with git archive"
SMOKE_SOURCE = "exported from a local clone with git archive (smoke)"
PAYLOAD_NAME = "bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt"
FRAMES_NAME = "bench/testdata/vllm-0.34-cpu-metrics-2/load.jsonl.xz"
PAYLOAD_TEXT = "# HELP vllm:num_requests_running x\nvllm:num_requests_running 0\n"
FRAMES = [json.dumps({"body": f"vllm:num_requests_running {i}\n"}) for i in range(5)]

# The stand-in test binary: TestRFScrapeLoopHelpers passes; a case logs what
# it was given and prints a result line in the order rfPRResult has, with
# role, commit and workload after the fields of rfResult. FAKE_WRONG names a
# role whose line names another workload.
FAKE_BINARY = r'''#!/bin/bash
case " $* " in *TestRFScrapeLoopHelpers*) echo "helpers $(pwd)" >> "$RF_T/helpers.log"; exit 0 ;; esac
echo "startup log line" >&2
echo "pwd=$(pwd) GOMAXPROCS=$GOMAXPROCS iv=$AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS expect=${AIBRIX_RF_EXPECT_INTERVAL_MS-unset} wl=${AIBRIX_RF_WORKLOAD-unset} role=${AIBRIX_RF_ROLE-unset} commit=${AIBRIX_RF_COMMIT-unset} round=$AIBRIX_RF_ROUND pods=$AIBRIX_RF_PODS seed=$AIBRIX_RF_SAMPLE_SEED enc=$AIBRIX_RF_EXPECT_ENCODING" >> "$RF_T/cases.log"
echo "pods=$AIBRIX_RF_PODS iv=$AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS warmup=${AIBRIX_RF_WARMUP-unset} args=$*" >> "$RF_T/warmups.log"
extra=""
if [ -n "${AIBRIX_RF_ROLE-}" ]; then
  wl="$AIBRIX_RF_WORKLOAD"
  [ "${FAKE_WRONG-}" != "$AIBRIX_RF_ROLE" ] || wl=other
  extra=",\"role\":\"$AIBRIX_RF_ROLE\",\"commit\":\"$AIBRIX_RF_COMMIT\",\"workload\":\"$wl\",\"alloc_bytes\":1"
fi
echo "=== RUN   TestRFScrapeLoop"
echo "RF_SCRAPE_LOOP {\"round\":$AIBRIX_RF_ROUND,\"pods\":$AIBRIX_RF_PODS,\"gomaxprocs\":$GOMAXPROCS,\"interval_ms\":$AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS,\"sample_seed\":$AIBRIX_RF_SAMPLE_SEED$extra}"
echo "RF_AGES round $AIBRIX_RF_ROUND, $AIBRIX_RF_PODS pods: record age p50 1 ms"
'''
# The stand-in fake engine: logs its flags, prints the ready line (six
# fields, then with -workload the workload and its detail) and waits.
FAKE_ENGINE = r'''#!/bin/bash
echo "engine $*" >> "$RF_T/engine.log"
ports=""; payload=""; wl=""; frames=""; enc=""
while [ $# -gt 0 ]; do
  case "$1" in -ports) ports="$2" ;; -payload) payload="$2" ;; -workload) wl="$2" ;; -frames) frames="$2" ;; -encoding) enc="$2" ;; esac
  shift 2
done
sha="$(shasum -a 256 "$payload" | cut -d' ' -f1)"
bytes="$(wc -c < "$payload" | tr -d ' ')"
if [ -z "$wl" ]; then
  echo "ready $ports $bytes 7 $sha $enc"
else
  case "$wl" in
    idle) d=- ;;
    replay) d="frames=$(wc -l < "$frames" | tr -d ' ')${FAKE_FRAMES_OFF-}" ;;
    completing) d="changed=vllm:a,vllm:b" ;;
  esac
  echo "ready $ports $bytes 7 $sha $enc $wl $d"
fi
echo "$$" >> "$RF_T/engine.pids"
exec sleep 300
'''


@pytest.fixture
def ins(tmp_path):
    """The stand-ins, the payload, the frames and a fake AIBrix tree."""
    stub = tmp_path / "stub"
    stub.mkdir()
    tree = tmp_path / "trees" / "default"
    (tree / "pkg/cache").mkdir(parents=True)
    (tree / "pkg/metrics/testdata").mkdir(parents=True)
    (tree / "pkg/cache/cache_init.go").write_text("package cache\nfunc initMetricsCache() {}\n")
    (tree / "pkg/cache/cache_metrics_test.go").write_text("package cache\nfunc newReadyMetricsPod() {}\n")
    (tree / "pkg/metrics/testdata/vllm_metrics.txt").write_text(PAYLOAD_TEXT)
    (tmp_path / "fake-binary").write_text(FAKE_BINARY)
    (tmp_path / "fake-engine").write_text(FAKE_ENGINE)
    stubs = {
        "uname": 'case "$1" in -s) echo Darwin ;; -m) echo arm64 ;; *) echo Darwin ;; esac\n',
        "date": 'case "$*" in *%Y*) echo 2026-12-23T00:00:00Z ;; *) echo 00:00:00Z ;; esac\n',
        "git": ('while [ "$1" = -C ]; do shift 2; done\n'
                'case "$1" in\n'
                '  rev-parse) a="${!#}"; echo "${a%%^*}" ;;\n'
                '  archive) d="$RF_T/trees/$2"; [ -d "$d" ] || d="$RF_T/trees/default"\n'
                '           COPYFILE_DISABLE=1 exec tar -cf - -C "$d" . ;;\n'
                '  *) exit 1 ;;\n'
                'esac\n'),
        "go": ('echo "$(pwd) $*" >> "$RF_T/go.log"\n'
               'case "$1" in\n'
               '  version) if [ $# = 1 ]; then echo "go version go1.22.6 darwin/arm64"; else echo "$2: go1.22.6"; fi ;;\n'
               '  env) echo 0 ;;\n'
               '  test|build) out=""; prev=""\n'
               '    for a in "$@"; do [ "$prev" != -o ] || out="$a"; prev="$a"; done\n'
               '    [ -n "$out" ] || exit 0\n'
               '    case "$out" in *fake-engine) cp "$RF_T/fake-engine" "$out" ;; *) cp "$RF_T/fake-binary" "$out" ;; esac\n'
               '    chmod +x "$out" ;;\n'
               '  *) exit 1 ;;\n'
               'esac\n'),
    }
    for name, body in stubs.items():
        (stub / name).write_text("#!/bin/bash\n" + body)
        (stub / name).chmod(0o755)
    (stub / "xz").symlink_to(shutil.which("xz"))
    (tmp_path / "common.sh").write_text('rf_state() { echo "load 0.00, apt 0"; }\n'
                                        'rf_wait_idle() { echo idle; return 0; }\n')
    (tmp_path / "payload.txt").write_text(PAYLOAD_TEXT)
    (tmp_path / "load.jsonl.xz").write_bytes(lzma.compress("".join(f + "\n" for f in FRAMES).encode()))
    return tmp_path


def run(t: Path, runner: Path = RUNNER, out="out", **change):
    """The runner with the stand-ins, in pull-request mode unless `change`
    removes M2_ROLES (None removes a variable)."""
    env = {"PATH": f"{t}/stub:/usr/bin:/bin", "HOME": str(t), "RF_T": str(t), "SMOKE": "1",
           "AIBRIX": str(t / "aibrix.git"), "COMMITS": " ".join(COMMITS),
           "OUT_PARENT": str(t / out), "WORK": str(t / f"work-{out}"), "HARNESS_COMMIT": HARNESS,
           "RF_COMMON": str(t / "common.sh"), "PAYLOAD": str(t / "payload.txt"), "PAYLOAD_NAME": PAYLOAD_NAME,
           "M2_ROLES": "base variant head", "M2_HEAD_SOURCE": SOURCE,
           "M2_FRAMES": str(t / "load.jsonl.xz"), "M2_FRAMES_NAME": FRAMES_NAME,
           "PODS": "2 3", "ROUNDS": "2"}
    env.update(change)
    env = {k: v for k, v in env.items() if v is not None}
    return subprocess.run(["bash", str(runner)], env=env, capture_output=True, text=True, timeout=300)


def lines(p: Path):
    return p.read_text().splitlines() if p.exists() else []


def sha(b: bytes):
    return hashlib.sha256(b).hexdigest()


def all_stopped(t: Path):
    """Every fake engine the runner started is gone."""
    pids = [int(p) for p in lines(t / "engine.pids")]
    assert pids
    alive = []
    for pid in pids:
        try:
            os.kill(pid, 0)
            alive.append(pid)
        except ProcessLookupError:
            pass
    return alive == []


# ------------------------------------------------------------- a whole run


def expected_cases(rounds=2, intervals=("50", "1000"), workloads=("idle", "replay", "completing"), pods=("2", "3")):
    """(round, interval, workload, pods, role index) in the runner's order."""
    out = []
    for r in range(1, rounds + 1):
        order = [0, 1, 2] if r % 2 == 1 else [2, 1, 0]
        for iv in intervals:
            for wl in workloads:
                for n in pods:
                    out += [(r, iv, wl, n, i) for i in order]
    return out


def test_a_smoke_runs_every_case_for_every_commit_in_order(ins):
    res = run(ins)
    assert res.returncode == 0, res.stderr
    out = ins / "out" / f"m2-scale-{BASE[:8]}"
    assert sorted(p.name for p in (ins / "out").iterdir()) == [out.name]
    assert sorted(p.name for p in out.iterdir()) == ["engine-log.txt", "meta.txt", "raw.jsonl", "startup-log.txt"]
    cases = expected_cases()
    assert len(cases) == 72
    raw = [json.loads(ln) for ln in lines(out / "raw.jsonl")]
    assert [(r["round"], str(r["interval_ms"]), r["workload"], str(r["pods"]), r["role"], r["commit"]) for r in raw] == [
        (r, iv, wl, n, ROLES[i], COMMITS[i]) for r, iv, wl, n, i in cases]
    # Each case ran its own commit's binary in its own tree, with the
    # interval set and asserted alike, GOMAXPROCS 2, and the seed of M2 (the
    # same for the three commits of a case).
    want = [f"pwd={ins}/work-out/m2/src-{COMMITS[i][:8]}/github.com/vllm-project/aibrix/pkg/cache GOMAXPROCS=2 "
            f"iv={iv} expect={iv} wl={wl} role={ROLES[i]} commit={COMMITS[i]} round={r} pods={n} "
            f"seed={r * 10000 + 2000 + int(n)} enc=plain" for r, iv, wl, n, i in cases]
    assert lines(ins / "cases.log") == want
    assert lines(out / "startup-log.txt") == ["startup log line"]


def test_a_smoke_builds_three_trees_and_one_engine(ins):
    res = run(ins)
    assert res.returncode == 0, res.stderr
    w = f"{ins}/work-out/m2"
    src = {c: f"{w}/src-{c[:8]}/github.com/vllm-project/aibrix" for c in COMMITS}
    go = [ln for ln in lines(ins / "go.log") if " version" not in ln and not ln.endswith(" env CGO_ENABLED")]
    ld = "-ldflags=-linkmode=external"
    assert go == [
        *[f"{src[c]} test -c -trimpath {ld} -o {w}/bin/cache-{c[:8]}.test ./pkg/cache/" for c in COMMITS],
        f"{src[BASE]} build -trimpath {ld} -o {w}/bin/fake-engine ./rf-fake-engine/",
        f"{src[BASE]} test -count=1 {ld} ./rf-fake-engine/",
    ]
    # The loop test in every tree, the fake engine in the base's only.
    for c in COMMITS:
        assert (Path(src[c]) / "pkg/cache/zz_rf_scrape_loop_test.go").read_bytes() == \
            (ROOT / "bench/scrape/loop_test.go").read_bytes()
        assert (Path(src[c]) / "rf-fake-engine").exists() == (c == BASE)
    assert lines(ins / "helpers.log") == [f"helpers {src[c]}/pkg/cache" for c in COMMITS]
    # The frames, decompressed on the machine.
    assert Path(w, "frames.jsonl").read_text() == "".join(f + "\n" for f in FRAMES)


def test_the_engine_is_checked_per_workload_then_started_per_block(ins):
    res = run(ins)
    assert res.returncode == 0, res.stderr
    frames = f"{ins}/work-out/m2/frames.jsonl"

    def flags(wl, ports):
        f = (f"engine -payload {ins}/payload.txt -base-port 18000 -ports {ports} -control-port 17999 "
             f"-encoding plain -workload {wl}")
        return f + (f" -frames {frames}" if wl == "replay" else "")
    blocks = [flags(wl, 3) for _ in range(2) for _ in ("50", "1000") for wl in ("idle", "replay", "completing")]
    assert lines(ins / "engine.log") == [flags(wl, 1) for wl in ("idle", "replay", "completing")] + blocks
    assert all_stopped(ins)


def test_the_meta_of_a_smoke(ins):
    res = run(ins)
    assert res.returncode == 0, res.stderr
    meta = lines(ins / "out" / f"m2-scale-{BASE[:8]}" / "meta.txt")
    keys = [ln.split(":", 1)[0] for ln in meta]
    head = ["measurement", "aibrix base", "aibrix variant", "aibrix head", "added", "harness", "payload", "frames",
            "workloads", "go", "binary base", "binary variant", "binary head", "fake engine", "machine",
            "unset variables", "smoke", "served", "engine encoding", "pinning", "settings", "sampling", "cpu",
            "scrapes", "engine cpu", "other load", "clock ticks", "allocations", "heap", "idle"]
    assert keys[:len(head)] == head
    assert meta[0] == "measurement: M2 of a pull request, docs/design.md 5.24 R4-H and 5.17"
    # A smoke's commits all come from the local repository.
    assert meta[1:4] == [f"aibrix base: {BASE}, {SMOKE_SOURCE}", f"aibrix variant: {VARIANT}, {SMOKE_SOURCE}",
                         f"aibrix head: {HEAD}, {SMOKE_SOURCE}"]
    sums = [sha((ROOT / f).read_bytes()) for f in
            ("bench/scrape/loop_test.go", "bench/scrape/fakeengine/main.go", "bench/scrape/fakeengine/main_test.go")]
    assert meta[4] == (f"added: pkg/cache/zz_rf_scrape_loop_test.go (sha256 {sums[0]}), rf-fake-engine/main.go "
                       f"(sha256 {sums[1]}), rf-fake-engine/main_test.go (sha256 {sums[2]})")
    assert meta[6] == (f"payload: {PAYLOAD_NAME}, {len(PAYLOAD_TEXT)} bytes, 2 lines, "
                       f"sha256 {sha(PAYLOAD_TEXT.encode())}")
    xzb = (ins / "load.jsonl.xz").read_bytes()
    plain = "".join(f + "\n" for f in FRAMES).encode()
    assert meta[7] == (f"frames: {FRAMES_NAME}, {len(xzb)} bytes (xz, sha256 {sha(xzb)}), 5 lines decompressed "
                       f"(sha256 {sha(plain)})")
    assert meta[8].startswith("workloads: idle: the payload on every request of every port; replay: ")
    assert "(floor(t / 50 ms) + (i × 743) mod 5) mod 5" in meta[8]
    assert meta[8].endswith("the families changed: vllm:a,vllm:b")
    fake = sha(FAKE_BINARY.encode())
    assert meta[10:14] == [f"binary base: {BASE[:8]} go1.22.6, sha256 {fake}",
                           f"binary variant: {VARIANT[:8]} go1.22.6, sha256 {fake}",
                           f"binary head: {HEAD[:8]} go1.22.6, sha256 {fake}",
                           f"fake engine: go1.22.6, sha256 {sha(FAKE_ENGINE.encode())}"]
    assert "smoke: yes, not a result" in meta
    assert ("settings: intervals 50 1000 ms (AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS, asserted by the test), 10 workers, "
            "queue 100, fetch timeout 5 s (asserted by the test); pods 2 3; GOMAXPROCS 2; warm-up 1s; window 2s; "
            "rounds 2; order: rounds outermost, then interval, then workload, then pods, then the commits, base "
            "variant head in odd rounds and head variant base in even ones") in meta
    assert "engine encoding: plain (M2_ENGINE_ENCODING; amendment E5: quoted numbers use plain)" in meta
    assert meta[len(head) - 1] == "idle: not waited for (smoke)"
    cases = meta[len(head):-1]
    assert cases == [f"round {r} interval {iv} workload {wl} pods {n} {ROLES[i]}: load 0.00, apt 0"
                     for r, iv, wl, n, i in expected_cases()]
    assert meta[-1] == "done: 2026-12-23T00:00:00Z"


def test_outside_a_smoke_the_variant_and_the_head_carry_the_source_text():
    text = RUNNER.read_text()
    assert 'VSOURCE="$M2_HEAD_SOURCE"' in text
    assert 'echo "aibrix variant: ${commit_list[1]}, $VSOURCE"' in text
    assert 'echo "aibrix head: ${commit_list[2]}, $VSOURCE"' in text
    # The settings R4-H fixes, which a smoke alone may override.
    assert ('    PODS="100 500 1000"; INTERVALS="50 1000"; WORKLOADS="idle replay completing"\n'
            '    ROUNDS=5; WARMUP=rule; WINDOW=15s\n') in text
    assert "\n  PROCS=2\n" in text


def test_a_smoke_with_some_workloads_and_one_interval(ins):
    res = run(ins, INTERVALS="1000", WORKLOADS="replay", PODS="4", ROUNDS="1")
    assert res.returncode == 0, res.stderr
    out = ins / "out" / f"m2-scale-{BASE[:8]}"
    assert len(lines(out / "raw.jsonl")) == 3
    meta = (out / "meta.txt").read_text()
    assert "the families changed: (completing not run)" in meta
    assert [ln.split(" -workload ")[1].split(" ")[0] for ln in lines(ins / "engine.log")] == ["replay", "replay"]


# ------------------------------------------------- failures during the run


@pytest.mark.parametrize("change,message", [
    ({"FAKE_WRONG": "variant"}, "the result line names another interval, role, commit or workload"),
    ({"FAKE_FRAMES_OFF": "0"}, "unexpected detail for replay: frames=50"),
], ids=["wrong line", "wrong frames"])
def test_a_wrong_line_or_engine_stops_the_run(ins, change, message):
    res = run(ins, **change)
    assert res.returncode == 1
    assert message in res.stderr
    assert all_stopped(ins)


def test_a_tree_without_the_tests_names_stops_before_any_build(ins):
    t = ins / "trees" / VARIANT
    shutil.copytree(ins / "trees" / "default", t)
    (t / "pkg/cache/cache_metrics_test.go").write_text("package cache\n")
    res = run(ins)
    assert res.returncode == 2
    assert f"no newReadyMetricsPod in {VARIANT}" in res.stderr
    assert not (ins / "go.log").exists() or all(" -o " not in ln for ln in lines(ins / "go.log"))


# ------------------------------------------------- refusals before any work


@pytest.mark.parametrize("change,message", [
    ({"M2_ROLES": "base head"}, "M2_ROLES must be 'base variant head'"),
    ({"M2_ROLES": ""}, "M2_ROLES must be 'base variant head'"),
    ({"M2_ROLES": "base head variant"}, "M2_ROLES must be 'base variant head'"),
    ({"COMMITS": f"{BASE} {HEAD}"}, "COMMITS must name three commits"),
    ({"COMMITS": f"{BASE} {VARIANT} {HEAD} {HEAD}"}, "COMMITS must name three commits"),
    ({"COMMITS": f"{BASE} {VARIANT} {HEAD[:39]}"}, "full 40-character hashes"),
    ({"COMMITS": f"{BASE} {BASE[:8] + '4' * 32} {HEAD}"}, "differ in their first 8 characters"),
    ({"COMMITS": f"{BASE} {VARIANT} {VARIANT[:8] + '5' * 32}"}, "differ in their first 8 characters"),
    ({"M2_ENGINE_ENCODING": "gzip"}, "M2_ENGINE_ENCODING=plain only"),
    ({"PAYLOAD": None}, "needs PAYLOAD and PAYLOAD_NAME"),
    ({"PAYLOAD_NAME": None}, "needs PAYLOAD and PAYLOAD_NAME"),
    ({"M2_FRAMES": None}, "needs M2_FRAMES and M2_FRAMES_NAME"),
    ({"M2_FRAMES_NAME": None}, "needs M2_FRAMES and M2_FRAMES_NAME"),
    ({"M2_FRAMES": "/nonexistent/load.jsonl.xz"}, "the frames file is missing or empty"),
    ({"M2_HEAD_SOURCE": None}, "needs M2_HEAD_SOURCE"),
    ({"PODS": "8 1001"}, "PODS must be numbers from 1 to 1000"),
    ({"PODS": "0"}, "PODS must be numbers from 1 to 1000"),
    ({"PODS": " "}, "must not be empty"),
    ({"WORKLOADS": " "}, "must not be empty"),
    ({"INTERVALS": "50 100"}, "INTERVALS must be 50 or 1000"),
    ({"WORKLOADS": "idle busy"}, "WORKLOADS must be idle, replay or completing"),
    ({"ROUNDS": "0"}, "ROUNDS must be a positive number"),
    ({"SMOKE": "0"}, "linux/amd64 only"),
], ids=lambda x: str(x) if isinstance(x, dict) else None)
def test_the_runner_refuses_bad_pull_request_inputs_before_any_work(ins, change, message):
    res = run(ins, **change)
    assert res.returncode == 2, res.stderr
    assert message in res.stderr
    assert not (ins / "work-out").exists()
    assert not (ins / "go.log").exists()


def test_a_missing_payload_file_is_refused(ins):
    (ins / "payload.txt").unlink()
    res = run(ins)
    assert res.returncode == 2 and "the payload file is missing or empty" in res.stderr


def test_an_existing_run_directory_is_refused(ins):
    (ins / "out" / f"m2-scale-{BASE[:8]}").mkdir(parents=True)
    res = run(ins)
    assert res.returncode == 2 and f"m2-scale-{BASE[:8]} exists already" in res.stderr


# ------------------------------------------------- without M2_ROLES, as before


def runner_before():
    """The runner as committed before the pull-request mode (HEAD's, if the
    mode is not committed yet)."""
    def g(*a):
        return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, check=True).stdout
    added = g("log", "--reverse", "--format=%H", "-SM2_ROLES", "--", "bench/scrape/run-scrape-loop.sh").split()
    text = g("show", f"{added[0]}^:bench/scrape/run-scrape-loop.sh" if added else "HEAD:bench/scrape/run-scrape-loop.sh")
    assert "M2_ROLES" not in text
    return text


def runner_copy(d: Path, text: str) -> Path:
    """A runner beside copies of the loop test and the fake engine, as HERE
    expects them."""
    (d / "fakeengine").mkdir(parents=True)
    shutil.copy(ROOT / "bench/scrape/loop_test.go", d / "loop_test.go")
    for f in ("main.go", "main_test.go"):
        shutil.copy(ROOT / "bench/scrape/fakeengine" / f, d / "fakeengine" / f)
    (d / "run-scrape-loop.sh").write_text(text)
    return d / "run-scrape-loop.sh"


@pytest.mark.parametrize("payload", [True, False], ids=["payload", "sample"])
def test_without_m2_roles_the_runner_gives_what_it_gave_before(ins, payload):
    old = runner_copy(ins / "old-runner", runner_before())
    new = runner_copy(ins / "new-runner", RUNNER.read_text())
    change = {"M2_ROLES": None, "COMMITS": BASE, "PODS": "2 4", "ROUNDS": "2"}
    if not payload:
        change.update(PAYLOAD=None, PAYLOAD_NAME=None)
    res_old = run(ins, runner=old, out="old", **change)
    logs_old = {f: (ins / f).read_text() for f in ("cases.log", "engine.log", "helpers.log")}
    for f in logs_old:
        (ins / f).unlink()
    res_new = run(ins, runner=new, out="new", **change)
    assert res_old.returncode == 0, res_old.stderr
    assert res_new.returncode == 0, res_new.stderr
    # Bash reports the stopped engine with the runner's path, its line and
    # the pid; the rest of the log is the same.
    def log(s):
        return re.sub(r"^.*/run-scrape-loop\.sh: line [0-9]+: +[0-9]+ Terminated", "<stopped>", s, flags=re.M)
    assert log(res_new.stderr) == log(res_old.stderr)
    name = f"m2-{BASE[:8]}" + ("-payload-load" if payload else "")
    d_old, d_new = ins / "old" / name, ins / "new" / name
    assert sorted(p.name for p in d_new.iterdir()) == sorted(p.name for p in d_old.iterdir())
    for p in d_old.iterdir():
        assert (d_new / p.name).read_bytes() == p.read_bytes(), p.name
    for f, text in logs_old.items():
        assert (ins / f).read_text() == text.replace("work-old", "work-new"), f
    # The old run: one engine, no workload, the case without the new variables.
    assert "-workload" not in logs_old["engine.log"]
    assert "expect=unset wl=unset role=unset commit=unset" in logs_old["cases.log"]
    # M2's own case keeps its warm-up and its time limit of 2 minutes (the
    # pull request's cases have 3).
    assert lines(ins / "warmups.log")
    assert all(ln.split(" args=")[0].endswith(" warmup=1s") and " -test.timeout 2m" in ln
               for ln in lines(ins / "warmups.log"))


# --- The warm-up of R4-M (b) ---------------------------------------------------

RULE = "warm-up 5s, but at 1000 ms 30s with 500 pods and 60s with 1000 pods (R4-M (b))"


def test_a_smoke_can_run_the_warm_up_rule(ins):
    # WARMUP=rule in a smoke gives each case the run's rule: 5 s, but at
    # 1000 ms 30 s with 500 pods and 60 s with 1000; every case's time limit is 3 minutes.
    res = run(ins, WARMUP="rule", PODS="100 500 1000", INTERVALS="50 1000", WORKLOADS="idle", ROUNDS="1")
    assert res.returncode == 0, res.stderr
    got = [ln.split(" args=")[0] for ln in lines(ins / "warmups.log")]
    want = [f"pods={n} iv={iv} warmup={w}" for iv, ws in (("50", ("5s", "5s", "5s")), ("1000", ("5s", "30s", "60s")))
            for n, w in zip(("100", "500", "1000"), ws) for _ in ROLES]
    assert got == want
    assert all(" -test.timeout 3m" in ln for ln in lines(ins / "warmups.log"))
    meta = (ins / "out" / f"m2-scale-{BASE[:8]}" / "meta.txt").read_text()
    assert f"; GOMAXPROCS 2; {RULE}; window 2s; rounds 1;" in meta
    # The run's log names each case's warm-up and its end.
    assert ", 1000 pods, head bbbbbbbb, warm-up 60s\n" in res.stderr
    assert "round 1, interval 1000 ms, idle, 1000 pods, head bbbbbbbb: its result line\n" in res.stderr


def test_a_smoke_without_the_rule_gives_every_case_one_warm_up(ins):
    res = run(ins, PODS="500 1000", INTERVALS="1000", WORKLOADS="idle", ROUNDS="1")
    assert res.returncode == 0, res.stderr
    assert {ln.split(" args=")[0].split(" warmup=")[1] for ln in lines(ins / "warmups.log")} == {"1s"}
    meta = (ins / "out" / f"m2-scale-{BASE[:8]}" / "meta.txt").read_text()
    assert "; GOMAXPROCS 2; warm-up 1s; window 2s; rounds 1;" in meta


def test_outside_a_smoke_the_warm_up_is_the_rule():
    text = RUNNER.read_text()
    assert "    ROUNDS=5; WARMUP=rule; WINDOW=15s\n" in text
    assert ('    elif [ "$1" = 1000 ] && [ "$2" = 500 ]; then echo 30s\n'
            '    elif [ "$1" = 1000 ] && [ "$2" = 1000 ]; then echo 60s\n'
            '    else echo 5s; fi\n') in text
    assert f'    WARMUP_TEXT="{RULE}"\n' in text
