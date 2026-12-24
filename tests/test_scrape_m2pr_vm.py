"""Tests of a pull request's M2 on the machine side (docs/design.md 5.24,
R4-H): bench/vm/bootstrap.sh reading an m2 bundle with a variant and frames,
fetching three commits and calling the M2 runner with their roles.

As in tests/test_scrape_pr_vm.py, whose helpers are used here, bootstrap.sh
is sourced into bash and the steps that need a real VM are replaced by shell
functions; git logs its fetch calls and answers rev-parse, so nothing here
reaches the network. The bundle is written by hand, so these tests do not
depend on bench/make-scrape-bundle.sh's m2pr mode. The runner is a stand-in
that logs what it is given.
"""

import hashlib
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from tests.test_scrape_pr_vm import BASE, BOOT, HARNESS, HEAD, HEAD_SOURCE, STAMP, UPSTREAM, UPSTREAM_SOURCE, URL, VM_STANDINS, sh

pytestmark = pytest.mark.skipif(
    any(shutil.which(t) is None for t in ("bash", "sha256sum", "gzip", "tar")),
    reason="needs bash, sha256sum, gzip and tar",
)

VARIANT = "cccccccc33333333333333333333333333333333"
PAYLOAD = "bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt"
FRAMES = "bench/testdata/vllm-0.34-cpu-metrics-2/load.jsonl.xz"
REF = "refs/pull/3993/head"


def bundle_text(ref=None, **change):
    """BUNDLE as the maker's m2pr mode writes it; `change` replaces a line's
    value or (with None) drops it (keys: measurements, payload, frames,
    encoding, name, base, variant, head, url)."""
    values = {"measurements": "m2", "payload": PAYLOAD, "frames": FRAMES, "encoding": "plain", "name": "pr41",
              "base": BASE, "variant": VARIANT, "head": HEAD, "url": URL, **change}
    keys = [("measurements", "measurements"), ("payload", "payload"), ("frames", "frames"),
            ("encoding", "m2 encoding"), ("name", "pull request"), ("base", "base"), ("variant", "variant"),
            ("head", "head"), ("url", "head url")]
    text = f"bundle: rf-scrape\nrepository commit: {HARNESS}\n"
    for k, line in keys:
        if values[k] is not None:
            text += f"{line}: {values[k]}\n"
    return text + (f"head ref: {ref}\n" if ref else "")


def check_pr(tmp_path, text):
    f = tmp_path / "BUNDLE"
    f.write_text(text)
    return sh('rc=0; (check_pull_request "$F"; echo "pr=$PR_NAME base=$PR_BASE variant=$PR_VARIANT head=$PR_HEAD '
              'frames=$PR_FRAMES ref=$PR_HEAD_REF source=$(head_source)") || rc=$?; echo "rc=$rc"', F=f)


# ---------------------------------------------- the pull request's lines


@pytest.mark.parametrize("url,ref,source", [(URL, None, HEAD_SOURCE), (URL, REF, HEAD_SOURCE)])
def test_check_pull_request_reads_the_variant_and_the_frames(tmp_path, url, ref, source):
    res = check_pr(tmp_path, bundle_text(ref=ref, url=url))
    assert res.stdout.splitlines() == [
        f"pr=pr41 base={BASE} variant={VARIANT} head={HEAD} frames={FRAMES} ref={ref or ''} source={source}",
        "rc=0"], res.stderr


def test_an_m1_pull_request_leaves_the_variant_empty(tmp_path):
    text = (f"bundle: rf-scrape\nrepository commit: {HARNESS}\nmeasurements: m1\npayload: none\n"
            f"pull request: pr1\nbase: {BASE}\nhead: {HEAD}\nhead url: {URL}\n")
    res = check_pr(tmp_path, text)
    assert res.stdout.splitlines()[0] == f"pr=pr1 base={BASE} variant= head={HEAD} frames= ref= source={HEAD_SOURCE}"


@pytest.mark.parametrize("change,message", [
    ({"frames": None}, "a 'variant:' line or a 'frames:' line but not both"),
    ({"variant": None}, "a 'variant:' line or a 'frames:' line but not both"),
    ({"variant": VARIANT[:39]}, "variant is not a full 40-character commit"),
    ({"variant": VARIANT.upper()}, "variant is not a full 40-character commit"),
    ({"variant": BASE}, "variant is the base or the head"),
    ({"variant": HEAD}, "variant is the base or the head"),
    ({"variant": BASE[:8] + "4" * 32}, "begins with the base's or the head's first 8 characters"),
    ({"variant": HEAD[:8] + "4" * 32}, "begins with the base's or the head's first 8 characters"),
    ({"frames": "/abs/load.jsonl.xz"}, "frames is not a repository path ending in .jsonl.xz"),
    ({"frames": "bench/../x.jsonl.xz"}, "frames is not a repository path ending in .jsonl.xz"),
    ({"frames": "bench/load.jsonl"}, "frames is not a repository path ending in .jsonl.xz"),
    ({"measurements": "m1"}, "must say 'measurements: m2'"),
    ({"measurements": "session"}, "must say 'measurements: m2'"),
    ({"payload": "none"}, "must say 'payload: bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt'"),
    ({"payload": "bench/testdata/other/payload.txt"}, "must say 'payload: bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt'"),
    ({"frames": "bench/testdata/other/load.jsonl.xz"}, "must say 'frames: bench/testdata/vllm-0.34-cpu-metrics-2/load.jsonl.xz'"),
    ({"url": UPSTREAM}, "takes its head url from a fork, not from upstream"),
    ({"encoding": "gzip"}, "must say 'm2 encoding: plain'"),
    ({"encoding": None}, "must say 'm2 encoding: plain'"),
    ({"head": BASE}, "base and head are the same commit"),
    ({"url": "https://gitlab.com/example/aibrix"}, "head url is not"),
], ids=lambda x: str(x) if isinstance(x, dict) else None)
def test_check_pull_request_refuses_m2_lines_the_maker_would_not_write(tmp_path, change, message):
    res = check_pr(tmp_path, bundle_text(**change))
    assert res.stdout.strip() == "rc=2", res.stderr
    assert message in res.stderr
    assert "example" not in res.stderr


@pytest.mark.parametrize("extra,message", [
    (f"variant: {VARIANT}\n", "BUNDLE has 2 'variant:' lines"),
    (f"frames: {FRAMES}\n", "BUNDLE has 2 'frames:' lines"),
    ("second benchmark: pkg/metrics/x_test.go BenchmarkX\n", "has no second benchmark or head benchmark"),
    ("head benchmark: pkg/metrics/x_test.go BenchmarkX\n", "has no second benchmark or head benchmark"),
])
def test_check_pull_request_refuses_a_repeated_or_foreign_line(tmp_path, extra, message):
    res = check_pr(tmp_path, bundle_text() + extra)
    assert res.stdout.strip() == "rc=2", res.stderr
    assert message in res.stderr


@pytest.mark.parametrize("line,message", [(f"variant: {VARIANT}\n", "a 'variant:' line but no pull request"),
                                          (f"frames: {FRAMES}\n", "a 'frames:' line but no pull request")])
def test_a_variant_or_frames_line_without_a_pull_request_is_refused(tmp_path, line, message):
    text = f"bundle: rf-scrape\nrepository commit: {HARNESS}\nmeasurements: m2\npayload: {PAYLOAD}\n" + line
    res = check_pr(tmp_path, text)
    assert res.stdout.strip() == "rc=2" and message in res.stderr


# ------------------------------------------------------ the child, end to end

# The stand-in M2 runner: logs its inputs and writes its run directory as the
# real runner names it in pull-request mode.
STANDIN_M2 = r'''echo "commits=$COMMITS roles=${M2_ROLES-unset} source=${M2_HEAD_SOURCE-unset} frames=${M2_FRAMES-unset} frames_name=${M2_FRAMES_NAME-unset} encoding=${M2_ENGINE_ENCODING-unset} payload=$PAYLOAD payload_name=$PAYLOAD_NAME" >> "$STEP_LOG"
[ ! -e "$WORK" ] || exit 9
[ -z "${M2_FRAMES-}" ] || [ -f "$M2_FRAMES" ] || exit 8
mkdir -p "$WORK"
d="$OUT_PARENT/m2-${COMMITS:0:8}"
[ -z "${M2_ROLES-}" ] || d="$OUT_PARENT/m2-scale-${COMMITS:0:8}"
mkdir "$d"; echo "measurement: M2" > "$d/meta.txt"
'''

BUNDLE_FILES = {
    "bench/vm/bootstrap.sh": "# the bootstrap's bundle copy (not run here)\n",
    "bench/vm/common.sh": "# common\n",
    "bench/scrape/run-scrape-loop.sh": STANDIN_M2,
    "bench/scrape/loop_test.go": "package cache\n",
    "bench/scrape/fakeengine/main.go": "package main\n",
    "bench/scrape/fakeengine/main_test.go": "package main\n",
    PAYLOAD: "vllm:num_requests_running 0\n",
    FRAMES: "fake frames\n",
}


def write_bundle(d: Path, text: str, files=None):
    files = BUNDLE_FILES if files is None else files
    for name, body in files.items():
        p = d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    (d / "BUNDLE").write_text(text)
    (d / "SHA256SUMS").write_text("".join(
        f"{hashlib.sha256(body.encode()).hexdigest()}  {name}\n" for name, body in sorted(files.items())))


def run_child(tmp_path, text, files=None, fail_url="none", **env):
    """run_child m2 on a bundle with BUNDLE `text`. Returns (result, run dir,
    runner log lines, git fetch log lines)."""
    run = tmp_path / "rf" / "runs" / f"{STAMP}-m2"
    run.mkdir(parents=True)
    write_bundle(run / "bundle", text, files)
    step_log, git_log = tmp_path / "steps.log", tmp_path / "git.log"
    step_log.write_text("")
    git_log.write_text("")
    script = (VM_STANDINS + '\nRF="$T/rf"\n'
              'rc=0; (run_child m2 "$R") > "$R/console.log" 2>&1 || rc=$?\necho "rc=$rc"\n')
    res = sh(script, T=tmp_path, R=run, STEP_LOG=step_log, GIT_LOG=git_log, ID_USER="zqxuser",
             FAIL_URL=fail_url, **env)
    return res, run, step_log.read_text().splitlines(), git_log.read_text().splitlines()


def archive_files(rf: Path):
    (name,) = [p.name for p in (rf / "out").iterdir()]
    with tarfile.open(rf / "out" / name) as t:
        files = {m.name: t.extractfile(m).read().decode() for m in t.getmembers() if m.isfile()}
    return name, files


def fetch(tmp_path, url, what):
    return f"GIT_TERMINAL_PROMPT=0 -C {tmp_path}/rf/aibrix.git fetch --quiet --depth 1 --no-tags {url} {what}"


def test_a_pull_requests_m2_fetches_three_commits_and_labels_them(tmp_path):
    res, run, log, fetches = run_child(tmp_path, bundle_text(), M2_ROLES="head base", M2_HEAD_SOURCE="x",
                                       M2_FRAMES="x", M2_ENGINE_ENCODING="gzip")
    console = (run / "console.log").read_text()
    assert res.stdout.strip() == "rc=0", res.stderr + console
    # The base from upstream, the head and then the variant from the fork.
    assert fetches == [fetch(tmp_path, UPSTREAM, BASE), fetch(tmp_path, URL, HEAD), fetch(tmp_path, URL, VARIANT)]
    b = run / "bundle"
    # One runner call: the commits in the roles' order, everything from BUNDLE
    # (the caller's M2_* are replaced).
    assert log == [f"commits={BASE} {VARIANT} {HEAD} roles=base variant head source={HEAD_SOURCE} "
                   f"frames={b}/{FRAMES} frames_name={FRAMES} encoding=plain payload={b}/{PAYLOAD} "
                   f"payload_name={PAYLOAD}"]
    name, files = archive_files(tmp_path / "rf")
    assert name == f"rf-scrape-m2-payload-load-{STAMP}.tar.gz"
    steps = [ln.split(" ", 1)[1] for ln in files["rf-scrape-result/steps.txt"].splitlines()]
    assert steps == ["lock", "check-bundle", "check-machine", "stop-apt-units", "install-packages", "check-gce",
                     "check-bundle-identity", "install-go", "go-env", "fetch-aibrix", "run-m2", "done"]
    status = files["rf-scrape-result/STATUS"].splitlines()
    i = status.index(f"payload: {PAYLOAD}")
    assert status[i:i + 5] == [f"payload: {PAYLOAD}", "pull request: pr41", f"base: {BASE}", f"variant: {VARIANT}",
                               f"head: {HEAD}"]
    assert "status: ok" in status and "privacy: ok" in status
    assert f"rf-scrape-result/m2-scale-{BASE[:8]}/meta.txt" in files
    assert "example" not in files["rf-scrape-result/STATUS"]
    assert f"pull request pr41: base {BASE}, variant {VARIANT}, head {HEAD}\n" in console
    assert (f"AIBrix: base {BASE} (upstream), variant {VARIANT} (the pull request's fork), "
            f"head {HEAD} (the pull request's fork)\n") in console
    assert (f"M2 of pull request pr41 at 100, 500 and 1,000 pods: base {BASE[:8]}, variant {VARIANT[:8]}, "
            f"head {HEAD[:8]}, into m2-scale-{BASE[:8]}: about 6 min of build and 100 min of cases, plus an idle "
            "wait of up to 10 min\n") in console
    assert "the import places its results under results/scrape/pr41/" in console


def test_with_a_ref_the_head_is_checked_before_the_variant_is_fetched(tmp_path):
    res, run, log, fetches = run_child(tmp_path, bundle_text(ref=REF, url=URL), FETCH_HEAD_IS=HEAD)
    assert res.stdout.strip() == "rc=0", res.stderr + (run / "console.log").read_text()
    assert fetches == [fetch(tmp_path, UPSTREAM, BASE), fetch(tmp_path, URL, REF),
                       fetch(tmp_path, URL, VARIANT)]
    assert log[0].startswith(f"commits={BASE} {VARIANT} {HEAD} roles=base variant head "
                             f"source={HEAD_SOURCE}")


def test_a_ref_at_another_commit_stops_before_the_variant(tmp_path):
    res, _, log, fetches = run_child(tmp_path, bundle_text(ref=REF), FETCH_HEAD_IS=BASE)
    assert res.stdout.strip() == "rc=2", res.stderr
    assert len(fetches) == 2 and log == []


def test_a_failed_variant_fetch_stops_before_the_runner(tmp_path):
    res, _, log, fetches = run_child(tmp_path, bundle_text(), fail_url=VARIANT)
    assert res.stdout.strip() == "rc=1", res.stderr
    assert len(fetches) == 3 and log == []
    _, files = archive_files(tmp_path / "rf")
    status = files["rf-scrape-result/STATUS"]
    assert ("reason: fetching the variant from the pull request's fork failed (is a branch pushed at exactly "
            "this commit?)\n") in status
    assert f"variant: {VARIANT}\n" in status


def test_frames_missing_from_the_bundle_stop_at_check_bundle(tmp_path):
    files = dict(BUNDLE_FILES)
    del files[FRAMES]
    res, _, log, fetches = run_child(tmp_path, bundle_text(), files=files)
    assert res.stdout.strip() == "rc=2", res.stderr
    assert fetches == [] and log == []
    _, out = archive_files(tmp_path / "rf")
    assert "reason: the frames named in BUNDLE are not in the bundle\n" in out["rf-scrape-result/STATUS"]


def test_a_refused_variant_stops_at_check_bundle_and_leaves_status_without_the_lines(tmp_path):
    res, _, log, fetches = run_child(tmp_path, bundle_text(variant=BASE))
    assert res.stdout.strip() == "rc=2", res.stderr
    assert fetches == [] and log == []
    _, files = archive_files(tmp_path / "rf")
    status = files["rf-scrape-result/STATUS"]
    assert "step: check-bundle\n" in status
    assert not re.search(r"^(pull request|base|variant|head):", status, re.M)


@pytest.mark.parametrize("m,variant", [("m2", ""), ("m1", ""), ("m1", VARIANT)])
def test_run_runner_passes_the_m2_roles_to_a_pull_requests_m2_only(tmp_path, m, variant):
    b = tmp_path / "bundle"
    runner = b / ("bench/run-scrape-bench.sh" if m == "m1" else "bench/scrape/run-scrape-loop.sh")
    runner.parent.mkdir(parents=True)
    runner.write_text('echo "roles=${M2_ROLES-unset} source=${M2_HEAD_SOURCE-unset} frames=${M2_FRAMES-unset} '
                      'name=${M2_FRAMES_NAME-unset} encoding=${M2_ENGINE_ENCODING-unset}"\n')
    script = ('M="$MEAS"; B="$BDIR"; RF="$T/rf"; RUN="$RF/run"; STAGE="$RUN/rf-scrape-result"; '
              'HARNESS_COMMIT=abc; PAYLOAD=""; COMMITS="c1"; PR_NAME=pr1; PR_HEAD_URL="$U"; '
              'PR_VARIANT="$V"; PR_FRAMES=f.jsonl.xz; run_measurement')
    res = sh(script, MEAS=m, BDIR=b, T=tmp_path, U=URL, V=variant, M2_ROLES="sneaked in",
             M2_HEAD_SOURCE="sneaked in", M2_FRAMES="sneaked in", M2_FRAMES_NAME="sneaked in")
    assert res.returncode == 0, res.stderr
    if m == "m2" and variant:
        assert res.stdout.strip() == f"roles=base variant head source={HEAD_SOURCE} frames={b}/f.jsonl.xz name=f.jsonl.xz encoding=plain"
    else:
        # The caller's own encoding (none here) reaches a plain M2 run as before.
        assert res.stdout.strip() == "roles=unset source=unset frames=unset name=unset encoding=unset"


def test_run_runner_passes_the_m2_roles_with_a_variant(tmp_path):
    b = tmp_path / "bundle"
    runner = b / "bench/scrape/run-scrape-loop.sh"
    runner.parent.mkdir(parents=True)
    runner.write_text('echo "roles=${M2_ROLES-unset} encoding=${M2_ENGINE_ENCODING-unset}"\n')
    script = ('M=m2; B="$BDIR"; RF="$T/rf"; RUN="$RF/run"; STAGE="$RUN/rf-scrape-result"; '
              'HARNESS_COMMIT=abc; PAYLOAD=""; COMMITS="c1"; PR_NAME=pr1; PR_HEAD_URL="$U"; '
              'PR_VARIANT="$V"; PR_FRAMES=f.jsonl.xz; run_measurement')
    res = sh(script, BDIR=b, T=tmp_path, U=URL, V=VARIANT, M2_ENGINE_ENCODING="gzip")
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "roles=base variant head encoding=plain"


# ------------------------------------------------------------ the machine


def test_install_packages_adds_xz_utils_for_a_pull_requests_m2_only(tmp_path):
    # sudo is a stand-in that logs its arguments and "installs" xz; command
    # -v finds no xz until then.
    script = ('STAGE="$T"; LOG="$T/sudo.log"; : > "$LOG"; PATH="$T/bin:$PATH"\n'
              'mkdir -p "$T/bin"\n'
              'sudo() { echo "$*" >> "$LOG"; printf \'#!/bin/sh\\necho "xz (XZ Utils) 5.4.1"\\necho liblzma\\n\' > "$T/bin/xz"; chmod +x "$T/bin/xz"; }\n'
              'apt_update() { :; }\n'
              'command() { if [ "$*" = "-v xz" ] && [ ! -x "$T/bin/xz" ]; then return 1; fi; builtin command "$@"; }\n'
              'M=m2; PR_VARIANT=v; install_packages > /dev/null; echo "pr: $(tail -n 1 "$LOG")"; tail -n 1 "$T/tools.txt"\n'
              ': > "$LOG"; rm -f "$T/bin/xz"\n'
              'M=m2; PR_VARIANT=""; install_packages > /dev/null; echo "m2: $(tail -n 1 "$LOG")"; tail -n 1 "$T/tools.txt"\n')
    res = sh(script, T=tmp_path)
    assert res.returncode == 0, res.stderr
    pr, tools_pr, m2, tools_m2 = res.stdout.splitlines()
    assert pr.startswith("pr: -n env DEBIAN_FRONTEND=noninteractive apt-get") and pr.endswith(" xz-utils")
    assert tools_pr == "xz (XZ Utils) 5.4.1"
    assert "xz" not in m2 and "XZ" not in tools_m2


def test_mask_own_text_masks_a_pull_requests_m2_binaries(tmp_path):
    from tests.test_scrape_vm import mask
    paths = [f"/opt/scrape-bench/runs/{STAMP}-m2/work/m2/bin/{n}" for n in
             (f"cache-{BASE[:8]}.test", f"cache-{VARIANT[:8]}.test", "fake-engine", "cache.test")]
    binary = b"\x00".join(p.encode() for p in paths)
    assert mask(tmp_path, b"\x00" + binary + b"2S\x00") == b"\x00#\x00#\x00#\x00#2S\x00"
    # Another name in that directory keeps its rest, to be searched.
    other = f"/opt/scrape-bench/runs/{STAMP}-m2/work/m2/bin/cache-zz.test".encode()
    assert mask(tmp_path, b"\x00" + other + b"\x00") == f"\x00#/runs/{STAMP}-m2/work/m2/bin/cache-zz.test\x00".encode()


def test_status_of_an_m2_pull_request_names_it(tmp_path):
    stage = tmp_path / "stage"
    stage.mkdir()
    name = f"rf-scrape-m2-payload-load-{STAMP}.tar.gz"
    (tmp_path / "rf" / "out").mkdir(parents=True)
    (tmp_path / "rf" / "out" / name).write_text("")
    (stage / "STATUS").write_text(f"status: ok\nmeasurement: m2\npayload: {PAYLOAD}\npull request: pr41\n"
                                  f"base: {BASE}\nvariant: {VARIANT}\nhead: {HEAD}\nstep: done\nexit: 0 (done)\n"
                                  f"archive: {name}\n")
    res = subprocess.run(["bash", "-c", 'set -euo pipefail\nsource "$BOOT"\nRF="$T/rf"; print_outcome "$T/stage"'],
                         env={**os.environ, "BOOT": str(BOOT), "T": str(tmp_path)},
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    lines = res.stdout.splitlines()
    assert lines[:2] == [f"finished ok: {tmp_path}/rf/out/{name}", "  pull request: pr41"]
    assert "  (a pull request's archive: the import places its results under results/scrape/pr41/)" in lines
