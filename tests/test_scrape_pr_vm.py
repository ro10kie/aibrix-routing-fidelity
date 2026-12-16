"""Tests of M1 for a pull request's base and head on the machine side
(docs/design.md 5.19, P1-D (a)): bench/vm/bootstrap.sh reading a
pull-request bundle, and bench/run-scrape-bench.sh labelling the two commits.

- bootstrap.sh is sourced into bash, as in tests/test_scrape_vm.py, and the
  steps that need a real VM are replaced by shell functions. git is a shell
  function that logs its fetch calls and answers rev-parse, so nothing here
  reaches the network.
- The bundle is written by hand (BUNDLE, SHA256SUMS and the files), so these
  tests do not depend on bench/make-scrape-bundle.sh's `pr` mode.
- run-scrape-bench.sh runs to its end against stand-ins on PATH (uname, go,
  git, sha256sum, date) and a stand-in common.sh. Its outputs are then
  compared with and without M1_ROLES. Its check of upstream's benchmark file
  runs against a sha256sum that answers per commit.
"""

import hashlib
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOOT = ROOT / "bench" / "vm" / "bootstrap.sh"
RUNNER = ROOT / "bench" / "run-scrape-bench.sh"

pytestmark = pytest.mark.skipif(
    any(shutil.which(t) is None for t in ("bash", "sha256sum", "gzip", "tar")),
    reason="needs bash, sha256sum, gzip and tar",
)

PIN = "1d3b1b005a06f3c548f672aee8a400a1054dbc0d"
MAIN = "20865462417ca930ba112fea19ce46ed590b743e"
BASE = "aaaaaaaa11111111111111111111111111111111"
HEAD = "bbbbbbbb22222222222222222222222222222222"
URL = "https://github.com/example/aibrix.git"
UPSTREAM = "https://github.com/vllm-project/aibrix.git"
HEAD_SOURCE = ("fetched from the pull request's fork (head url in bundle/BUNDLE) (depth 1), "
               "exported with git archive")
UPSTREAM_SOURCE = "fetched from https://github.com/vllm-project/aibrix.git (depth 1), exported with git archive"
STAMP = "20261210T000000Z"
HARNESS = "c" * 40


def sh(script, **env):
    """Runs a bash script with bootstrap.sh sourced; the metadata server
    (md) never answers."""
    prelude = 'set -euo pipefail\nsource "$BOOT"\nmd() { return 1; }\n'
    full_env = {**os.environ, "BOOT": str(BOOT), **{k: str(v) for k, v in env.items()}}
    return subprocess.run(["bash", "-c", prelude + script], env=full_env,
                          capture_output=True, text=True, timeout=60)


def bundle_text(pr=True, measurements="m1", payload="none", **lines):
    """BUNDLE as the maker writes it; `lines` replaces or (with None) drops
    one of the four pull-request lines (keys: name, base, head, url)."""
    text = (f"bundle: rf-scrape\nrepository commit: {HARNESS}\n"
            f"measurements: {measurements}\npayload: {payload}\n")
    if pr:
        values = {"name": "pr1", "base": BASE, "head": HEAD, "url": URL, **lines}
        keys = {"name": "pull request", "base": "base", "head": "head", "url": "head url"}
        for k in ("name", "base", "head", "url"):
            if values[k] is not None:
                text += f"{keys[k]}: {values[k]}\n"
    return text


def check_pr(tmp_path, text):
    f = tmp_path / "BUNDLE"
    f.write_text(text)
    return sh('rc=0; (check_pull_request "$F"; echo "pr=$PR_NAME base=$PR_BASE head=$PR_HEAD url=$PR_HEAD_URL")'
              ' || rc=$?; echo "rc=$rc"', F=f)


# ---------------------------------------------- the pull request's lines


@pytest.mark.parametrize("url", [URL, "https://github.com/example/aibrix",
                                 "https://github.com/ex-ample9/ai_brix.fork-1.git"])
def test_check_pull_request_accepts_the_four_lines(tmp_path, url):
    res = check_pr(tmp_path, bundle_text(url=url))
    assert res.stdout.splitlines() == [f"pr=pr1 base={BASE} head={HEAD} url={url}", "rc=0"], res.stderr


@pytest.mark.parametrize("text", [bundle_text(pr=False), bundle_text(pr=False, payload="bench/x.txt"),
                                  bundle_text(pr=False, measurements="session")],
                         ids=["m1", "payload", "session"])
def test_check_pull_request_without_the_lines_sets_nothing(tmp_path, text):
    res = check_pr(tmp_path, text)
    assert res.stdout.splitlines() == ["pr= base= head= url=", "rc=0"], res.stderr


@pytest.mark.parametrize("change,message", [
    ({"url": None}, "has 3 of the 4 pull-request lines"),
    ({"head": None, "url": None}, "has 2 of the 4"),
    ({"name": None, "base": None, "head": None}, "has 1 of the 4"),
    ({"name": None}, "has 3 of the 4"),
    ({"name": "pr"}, "not pr<number>"),
    ({"name": "PR1"}, "not pr<number>"),
    ({"name": "pr1x"}, "not pr<number>"),
    ({"name": "1"}, "not pr<number>"),
    ({"base": BASE[:39]}, "base is not a full 40-character commit"),
    ({"base": BASE.upper()}, "base is not a full 40-character commit"),
    ({"head": HEAD + "0"}, "head is not a full 40-character commit"),
    ({"head": "g" * 40}, "head is not a full 40-character commit"),
    ({"head": BASE}, "base and head are the same commit"),
    ({"head": BASE[:8] + "3" * 32}, "both begin with aaaaaaaa"),
    ({"url": "http://github.com/example/aibrix.git"}, "head url is not"),
    ({"url": "https://user:token@github.com/example/aibrix.git"}, "head url is not"),
    ({"url": "https://github.com/example/aibrix.git?ref=x"}, "head url is not"),
    ({"url": "https://github.com/example/aibrix/tree/x"}, "head url is not"),
    ({"url": "https://github.com/example/.."}, "head url is not"),
    ({"url": "https://github.com/example/a..b"}, "head url is not"),
    ({"url": "https://github.com/-example/aibrix"}, "head url is not"),
    ({"url": "https://github.com/example/"}, "head url is not"),
    ({"url": "https://gitlab.com/example/aibrix"}, "head url is not"),
    ({"url": "https://github.com.evil/example/aibrix"}, "head url is not"),
    ({"measurements": "session"}, "must say 'measurements: m1'"),
    ({"measurements": "m2"}, "must say 'measurements: m1'"),
    ({"measurements": "m3"}, "must say 'measurements: m1'"),
    ({"payload": "bench/testdata/metrics/payload-load.txt"}, "must say 'payload: none'"),
], ids=lambda x: str(x) if isinstance(x, dict) else None)
def test_check_pull_request_refuses_lines_the_maker_would_not_write(tmp_path, change, message):
    kw = {k: v for k, v in change.items() if k in ("measurements", "payload")}
    lines = {k: v for k, v in change.items() if k not in kw}
    res = check_pr(tmp_path, bundle_text(**kw, **lines))
    assert res.stdout.strip() == "rc=2", res.stderr
    assert message in res.stderr
    # The URL is never part of a reason: reasons go into STATUS.
    assert "example" not in res.stderr


def test_check_pull_request_refuses_a_repeated_line(tmp_path):
    res = check_pr(tmp_path, bundle_text() + f"head: {HEAD}\n")
    assert res.stdout.strip() == "rc=2"
    assert "BUNDLE has 2 'head:' lines" in res.stderr


# ------------------------------------------------------ the child, end to end

# The stand-in M1 runner: logs its inputs and writes a run directory per
# commit, as the real runner names them.
STANDIN_M1 = r'''echo "commits=$COMMITS roles=${M1_ROLES-unset} source=${M1_HEAD_SOURCE-unset} payload=$PAYLOAD_NAME" >> "$STEP_LOG"
[ ! -e "$WORK" ] || exit 9
mkdir -p "$WORK"
for c in $COMMITS; do mkdir "$OUT_PARENT/m1-${c:0:8}"; echo "measurement: M1" > "$OUT_PARENT/m1-${c:0:8}/meta.txt"; done
'''

# The machine's steps that need a real VM, replaced. git logs every fetch
# (the terminal-prompt setting, then its arguments) and fails one whose URL
# is $FAIL_URL; rev-parse answers with the commit it was asked for, and for
# FETCH_HEAD with $FETCH_HEAD_IS.
VM_STANDINS = r'''
flock() { return 0; }
check_machine() { :; }
stop_apt_units() { :; }
install_packages() { :; }
load_identity() { ID_KIND=(user); ID_MODE=(word); ID_VALUE=("$ID_USER"); IDS_LOADED=1; }
check_gce() { load_identity; }
install_go() { echo ran >> "$T/install-go.log"; }
go_env() { :; }
git() {
  case "$*" in
    *" fetch "*)
      echo "GIT_TERMINAL_PROMPT=${GIT_TERMINAL_PROMPT:-unset} $*" >> "$GIT_LOG"
      case " $* " in *" $FAIL_URL "*) return 1 ;; esac ;;
    *"rev-parse FETCH_HEAD"*) echo "${FETCH_HEAD_IS-}" ;;
    *rev-parse*) local a="${!#}"; echo "${a%%^*}" ;;
  esac
}
'''

BUNDLE_FILES = {
    "bench/vm/bootstrap.sh": "# the bootstrap's bundle copy (not run here)\n",
    "bench/vm/common.sh": "# common\n",
    "bench/run-scrape-bench.sh": STANDIN_M1,
}


def write_bundle(d: Path, text: str):
    """A bundle directory as the machine sees the upload: the files, BUNDLE,
    and SHA256SUMS over the files."""
    for name, body in BUNDLE_FILES.items():
        p = d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    (d / "BUNDLE").write_text(text)
    (d / "SHA256SUMS").write_text("".join(
        f"{hashlib.sha256(body.encode()).hexdigest()}  {name}\n" for name, body in sorted(BUNDLE_FILES.items())))


def run_child(tmp_path, text, id_user="zqxuser", fail_url="none", **env):
    """run_child m1 on a bundle with BUNDLE `text`. Returns (result, run dir,
    runner log lines, git fetch log lines)."""
    run = tmp_path / "rf" / "runs" / f"{STAMP}-m1"
    run.mkdir(parents=True)
    write_bundle(run / "bundle", text)
    step_log, git_log = tmp_path / "steps.log", tmp_path / "git.log"
    step_log.write_text("")
    git_log.write_text("")
    script = (VM_STANDINS + '\nRF="$T/rf"\n'
              'rc=0; (run_child m1 "$R") > "$R/console.log" 2>&1 || rc=$?\necho "rc=$rc"\n')
    res = sh(script, T=tmp_path, R=run, STEP_LOG=step_log, GIT_LOG=git_log, ID_USER=id_user,
             FAIL_URL=fail_url, **env)
    return res, run, step_log.read_text().splitlines(), git_log.read_text().splitlines()


def archive_files(rf: Path):
    (name,) = [p.name for p in (rf / "out").iterdir()]
    with tarfile.open(rf / "out" / name) as t:
        files = {m.name: t.extractfile(m).read().decode() for m in t.getmembers() if m.isfile()}
    return name, files


def steps_of(files):
    return [ln.split(" ", 1)[1] for ln in files["rf-scrape-result/steps.txt"].splitlines()]


def test_a_pull_request_run_fetches_base_and_head_and_labels_them(tmp_path):
    res, run, log, fetches = run_child(tmp_path, bundle_text(), M1_ROLES="head base", M1_HEAD_SOURCE="x")
    console = (run / "console.log").read_text()
    assert res.stdout.strip() == "rc=0", res.stderr + console
    # Two fetches, the base from upstream and the head from the fork, each
    # without a terminal prompt.
    assert fetches == [
        f"GIT_TERMINAL_PROMPT=0 -C {tmp_path}/rf/aibrix.git fetch --quiet --depth 1 --no-tags {UPSTREAM} {BASE}",
        f"GIT_TERMINAL_PROMPT=0 -C {tmp_path}/rf/aibrix.git fetch --quiet --depth 1 --no-tags {URL} {HEAD}",
    ]
    # One runner call: base first, the roles and the head's text from the
    # bootstrap (the caller's M1_ROLES and M1_HEAD_SOURCE are replaced).
    assert log == [f"commits={BASE} {HEAD} roles=base head source={HEAD_SOURCE} payload="]
    name, files = archive_files(tmp_path / "rf")
    assert name == f"rf-scrape-m1-{STAMP}.tar.gz"
    assert steps_of(files) == ["lock", "check-bundle", "check-machine", "stop-apt-units", "install-packages",
                               "check-gce", "check-bundle-identity", "install-go", "go-env", "fetch-aibrix",
                               "run-m1", "done"]
    status = files["rf-scrape-result/STATUS"].splitlines()
    i = status.index("payload: none")
    assert status[i:i + 4] == ["payload: none", "pull request: pr1", f"base: {BASE}", f"head: {HEAD}"]
    assert "status: ok" in status and "privacy: ok" in status
    assert f"rf-scrape-result/m1-{BASE[:8]}/meta.txt" in files and f"rf-scrape-result/m1-{HEAD[:8]}/meta.txt" in files
    # The URL stays in BUNDLE and on the console; STATUS does not carry it.
    assert files["rf-scrape-result/bundle/BUNDLE"] == bundle_text()
    assert "example" not in files["rf-scrape-result/STATUS"]
    assert f"AIBrix: base {BASE} (upstream), head {HEAD} (the pull request's fork)\n" in console
    assert f"  uv run python -m harness.scrapeimport runs/{name}\n" in console
    assert "the import places its results under results/scrape/pr1/" in console


def test_a_run_without_the_lines_is_unchanged(tmp_path):
    # The caller's M1_ROLES does not reach the runner without the lines.
    res, run, log, fetches = run_child(tmp_path, bundle_text(pr=False), M1_ROLES="base head", M1_HEAD_SOURCE="x")
    console = (run / "console.log").read_text()
    assert res.stdout.strip() == "rc=0", res.stderr + console
    assert fetches == [
        f"GIT_TERMINAL_PROMPT=0 -C {tmp_path}/rf/aibrix.git fetch --quiet --depth 1 --no-tags {UPSTREAM} {PIN} {MAIN}"]
    assert log == [f"commits={PIN} {MAIN} roles=unset source=unset payload="]
    _, files = archive_files(tmp_path / "rf")
    assert "check-bundle-identity" not in steps_of(files)
    status = files["rf-scrape-result/STATUS"]
    for key in ("pull request:", "base:", "head:"):
        assert not re.search(rf"^{key}", status, re.M), key
    assert f"AIBrix: {PIN} {MAIN}\n" in console
    assert "results/scrape/" not in console


def test_an_identity_string_in_bundle_stops_the_run_before_the_fetch(tmp_path):
    # The machine's user name equals the fork's account.
    res, run, log, fetches = run_child(tmp_path, bundle_text(), id_user="example")
    assert res.stdout.strip() == "rc=2", res.stderr
    assert fetches == [] and log == []
    name, files = archive_files(tmp_path / "rf")
    assert name.endswith("-FAILED.tar.gz")
    assert steps_of(files)[-1] == "check-bundle-identity"
    assert "install-go" not in steps_of(files)
    status = files["rf-scrape-result/STATUS"]
    assert ("reason: an identity string of this machine occurs in BUNDLE (the pull request's lines); "
            "nothing was fetched or timed\n") in status
    console = (run / "console.log").read_text()
    assert "FOUND user in" in console and "/bundle/BUNDLE" in console
    assert not (tmp_path / "install-go.log").exists()
    # The early scan cleans up after itself.
    assert not (run / "scan-bundle").exists()


def test_a_failed_head_fetch_stops_before_the_runner(tmp_path):
    res, run, log, fetches = run_child(tmp_path, bundle_text(), fail_url=URL)
    assert res.stdout.strip() == "rc=1", res.stderr
    assert len(fetches) == 2 and log == []
    _, files = archive_files(tmp_path / "rf")
    status = files["rf-scrape-result/STATUS"]
    assert "step: fetch-aibrix\n" in status
    assert "reason: fetching the head from the pull request's fork failed" in status
    assert "example" not in status


def test_a_failed_base_fetch_does_not_try_the_head(tmp_path):
    res, _, log, fetches = run_child(tmp_path, bundle_text(), fail_url=UPSTREAM)
    assert res.stdout.strip() == "rc=1", res.stderr
    assert [f.rsplit(" ", 2)[1] for f in fetches] == [UPSTREAM] and log == []
    _, files = archive_files(tmp_path / "rf")
    assert "reason: fetching the base from upstream failed\n" in files["rf-scrape-result/STATUS"]


def test_refused_lines_stop_at_check_bundle_and_leave_status_without_them(tmp_path):
    res, _, log, fetches = run_child(tmp_path, bundle_text(head=BASE))
    assert res.stdout.strip() == "rc=2", res.stderr
    assert fetches == [] and log == []
    _, files = archive_files(tmp_path / "rf")
    status = files["rf-scrape-result/STATUS"]
    assert "step: check-bundle\n" in status
    assert "reason: BUNDLE's base and head are the same commit\n" in status
    assert not re.search(r"^(pull request|base|head):", status, re.M)


@pytest.mark.parametrize("m,pr,roles", [("m1", "pr1", "base head"), ("m1", "", "unset"),
                                        ("m2", "pr1", "unset")])
def test_run_runner_passes_the_roles_to_m1_of_a_pull_request_only(tmp_path, m, pr, roles):
    b = tmp_path / "bundle"
    runner = b / ("bench/run-scrape-bench.sh" if m == "m1" else "bench/scrape/run-scrape-loop.sh")
    runner.parent.mkdir(parents=True)
    runner.write_text('echo "roles=${M1_ROLES-unset} source=${M1_HEAD_SOURCE-unset}"\n')
    script = ('M="$MEAS"; B="$BDIR"; RF="$T/rf"; RUN="$RF/run"; STAGE="$RUN/rf-scrape-result"; '
              'HARNESS_COMMIT=abc; PAYLOAD=""; COMMITS="c1 c2"; PR_NAME="$PR"; run_measurement')
    res = sh(script, MEAS=m, BDIR=b, T=tmp_path, PR=pr, M1_ROLES="sneaked in", M1_HEAD_SOURCE="sneaked in")
    assert res.returncode == 0, res.stderr
    source = HEAD_SOURCE if roles != "unset" else "unset"
    assert res.stdout.strip() == f"roles={roles} source={source}"


def test_print_outcome_reads_the_pull_request_from_status(tmp_path):
    # `bootstrap.sh status` runs in a new process: PR_NAME is not set there.
    stage = tmp_path / "stage"
    stage.mkdir()
    name = f"rf-scrape-m1-{STAMP}.tar.gz"
    (tmp_path / "rf" / "out").mkdir(parents=True)
    (tmp_path / "rf" / "out" / name).write_text("")
    (stage / "STATUS").write_text(f"status: ok\nmeasurement: m1\npayload: none\npull request: pr12\n"
                                  f"base: {BASE}\nhead: {HEAD}\nstep: done\nexit: 0 (done)\narchive: {name}\n")
    res = sh('RF="$T/rf"; print_outcome "$T/stage"', T=tmp_path)
    assert res.returncode == 0, res.stderr
    lines = res.stdout.splitlines()
    i = lines.index(f"  uv run python -m harness.scrapeimport runs/{name}")
    assert lines[i + 1] == "  (a pull request's archive: the import places its results under results/scrape/pr12/)"
    assert lines[i + 2] == "Stop the VM when the download is done:"


def outcome(tmp_path, status, archive=True, boot=BOOT):
    """print_outcome's output for a STATUS; `archive` says whether the
    archive it names exists."""
    stage = tmp_path / "stage"
    stage.mkdir(exist_ok=True)
    out = tmp_path / "rf" / "out"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.iterdir():
        f.unlink()
    name = re.search(r"^archive: (.*)$", status, re.M).group(1)
    if archive:
        (out / name).write_text("")
    (stage / "STATUS").write_text(status)
    res = subprocess.run(["bash", "-c", 'set -euo pipefail\nsource "$BOOT"\nRF="$T/rf"; print_outcome "$T/stage"'],
                         env={**os.environ, "BOOT": str(boot), "T": str(tmp_path)},
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    return res.stdout.splitlines()


PR_STATUS_LINES = f"pull request: pr12\nbase: {BASE}\nhead: {HEAD}\n"
FAILED_STATUS = (f"status: FAILED\nmeasurement: m1\npayload: none\n{PR_STATUS_LINES}step: fetch-aibrix\n"
                 f"exit: 1 (failed)\nreason: fetching the head failed\n"
                 f"archive: rf-scrape-m1-{STAMP}-FAILED.tar.gz\n")
PRIVACY_STATUS = (f"status: ok\nmeasurement: m1\npayload: none\n{PR_STATUS_LINES}step: done\n"
                  f"exit: 0 (done)\nprivacy: a hit (user) in console.log\n"
                  f"archive: rf-scrape-m1-{STAMP}-FAILED.tar.gz\n")
OK_STATUS = (f"status: ok\nmeasurement: m1\npayload: none\n{PR_STATUS_LINES}step: done\n"
             f"exit: 0 (done)\narchive: rf-scrape-m1-{STAMP}.tar.gz\n")


def test_print_outcome_names_the_pull_request_of_a_failed_run(tmp_path):
    lines = outcome(tmp_path, FAILED_STATUS)
    assert lines[:3] == [
        f"FAILED at fetch-aibrix (exit 1, failed): {tmp_path}/rf/out/rf-scrape-m1-{STAMP}-FAILED.tar.gz",
        "  reason: fetching the head failed",
        "  pull request: pr12",
    ]
    # No import line for a FAILED archive, so no placement line either.
    assert not any("scrapeimport" in ln or "results/scrape" in ln for ln in lines)


def test_print_outcome_names_the_pull_request_of_a_privacy_failure(tmp_path):
    lines = outcome(tmp_path, PRIVACY_STATUS)
    assert lines[:3] == [
        f"FAILED in the privacy scan: {tmp_path}/rf/out/rf-scrape-m1-{STAMP}-FAILED.tar.gz",
        "  privacy: a hit (user) in console.log",
        "  pull request: pr12",
    ]
    assert not any("scrapeimport" in ln for ln in lines)


def test_print_outcome_names_the_pull_request_when_no_archive_was_written(tmp_path):
    assert outcome(tmp_path, FAILED_STATUS, archive=False) == [
        "FAILED at fetch-aibrix (exit 1, failed), but no archive was written (packing failed).",
        "  pull request: pr12",
        f"Look at {tmp_path}/rf/runs/latest/console.log",
    ]


def test_print_outcome_of_an_ok_run_names_it_and_keeps_the_placement_line(tmp_path):
    lines = outcome(tmp_path, OK_STATUS)
    assert lines[:2] == [f"finished ok: {tmp_path}/rf/out/rf-scrape-m1-{STAMP}.tar.gz", "  pull request: pr12"]
    i = lines.index(f"  uv run python -m harness.scrapeimport runs/rf-scrape-m1-{STAMP}.tar.gz")
    assert lines[i + 1] == "  (a pull request's archive: the import places its results under results/scrape/pr12/)"


@pytest.mark.parametrize("status,archive", [
    (OK_STATUS, True), (FAILED_STATUS, True), (PRIVACY_STATUS, True), (FAILED_STATUS, False),
    (OK_STATUS.replace("measurement: m1", "measurement: session") + "step 1: m1-payload ok\n", True),
], ids=["ok", "failed", "privacy", "no archive", "session"])
def test_print_outcome_without_a_pull_request_is_the_committed_ones(tmp_path, status, archive):
    """Without the pull-request lines, the output is that of bootstrap.sh as
    committed before the pull-request bundle (this repository's HEAD, if it
    has not been committed yet)."""
    def g(*a):
        return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, check=True).stdout
    added = g("log", "--reverse", "--format=%H", "-S", "PR_HEAD_URL", "--", "bench/vm/bootstrap.sh").split()
    text = g("show", f"{added[0]}^:bench/vm/bootstrap.sh" if added else "HEAD:bench/vm/bootstrap.sh")
    assert "PR_HEAD_URL" not in text
    old = tmp_path / "old-bootstrap.sh"
    old.write_text(text)
    status = status.replace(PR_STATUS_LINES, "")
    assert "pull request" not in status
    assert outcome(tmp_path, status, archive) == outcome(tmp_path, status, archive, boot=old)


def test_the_head_text_is_the_one_constant():
    text = BOOT.read_text()
    assert text.count(HEAD_SOURCE) == 1
    assert re.search(r'^HEAD_SOURCE="' + re.escape(HEAD_SOURCE) + '"$', text, re.M)


# ------------------------------- the head's ref and upstream as the head url

REF = "refs/pull/3653/head"
REF_SOURCE = f"fetched from {UPSTREAM} as {REF} (depth 1), exported with git archive"


def check_pr_ref(tmp_path, text):
    f = tmp_path / "BUNDLE"
    f.write_text(text)
    return sh('rc=0; (check_pull_request "$F"; echo "pr=$PR_NAME ref=$PR_HEAD_REF source=$(head_source)")'
              ' || rc=$?; echo "rc=$rc"', F=f)


@pytest.mark.parametrize("url,ref,source", [
    (URL, REF, HEAD_SOURCE),
    (URL, "refs/heads/example-branch", HEAD_SOURCE),  # a fork's branch is not written
    (URL, None, HEAD_SOURCE),
    (UPSTREAM, REF, REF_SOURCE),
    (UPSTREAM, None, UPSTREAM_SOURCE),
    ("https://github.com/vllm-project/aibrix", REF, HEAD_SOURCE),  # not upstream's text exactly
])
def test_the_heads_source_follows_the_url_and_the_ref(tmp_path, url, ref, source):
    text = bundle_text(url=url) + (f"head ref: {ref}\n" if ref else "")
    res = check_pr_ref(tmp_path, text)
    assert res.stdout.splitlines() == [f"pr=pr1 ref={ref or ''} source={source}", "rc=0"], res.stderr


@pytest.mark.parametrize("ref", ["pull/1/head", "refs/pull/../head", "refs//pull", "refs/pull/1/",
                                 "refs/pull/1.", "refs/heads/x.lock", "refs/heads/a b", "refs/heads/a~1",
                                 "refs/heads/é", ""])
def test_check_pull_request_refuses_a_bad_head_ref_without_printing_it(tmp_path, ref):
    res = check_pr_ref(tmp_path, bundle_text() + f"head ref: {ref}\n")
    assert res.stdout.strip() == "rc=2", res.stderr
    assert "head ref is not refs/<name>" in res.stderr
    if ref:
        assert ref not in res.stderr


def test_check_pull_request_refuses_a_repeated_or_lone_head_ref(tmp_path):
    res = check_pr_ref(tmp_path, bundle_text() + f"head ref: {REF}\nhead ref: {REF}\n")
    assert res.stdout.strip() == "rc=2" and "BUNDLE has 2 'head ref:' lines" in res.stderr
    res = check_pr_ref(tmp_path, bundle_text(pr=False) + f"head ref: {REF}\n")
    assert res.stdout.strip() == "rc=2" and "a 'head ref:' line but no pull request" in res.stderr


def test_a_head_ref_is_fetched_and_must_point_at_the_head(tmp_path):
    text = bundle_text(url=UPSTREAM) + f"head ref: {REF}\n"
    res, run, log, fetches = run_child(tmp_path, text, FETCH_HEAD_IS=HEAD)
    console = (run / "console.log").read_text()
    assert res.stdout.strip() == "rc=0", res.stderr + console
    assert fetches == [
        f"GIT_TERMINAL_PROMPT=0 -C {tmp_path}/rf/aibrix.git fetch --quiet --depth 1 --no-tags {UPSTREAM} {BASE}",
        f"GIT_TERMINAL_PROMPT=0 -C {tmp_path}/rf/aibrix.git fetch --quiet --depth 1 --no-tags {UPSTREAM} {REF}",
    ]
    assert log == [f"commits={BASE} {HEAD} roles=base head source={REF_SOURCE} payload="]
    assert f"AIBrix: base {BASE} (upstream), head {HEAD} (upstream)\n" in console


def test_a_head_ref_at_another_commit_stops_before_the_runner(tmp_path):
    text = bundle_text() + "head ref: refs/heads/example-branch\n"
    res, run, log, fetches = run_child(tmp_path, text, FETCH_HEAD_IS=BASE)
    assert res.stdout.strip() == "rc=2", res.stderr
    assert len(fetches) == 2 and log == []
    _, files = archive_files(tmp_path / "rf")
    status = files["rf-scrape-result/STATUS"]
    assert "step: fetch-aibrix\n" in status
    assert f"reason: the head ref at the head url (BUNDLE) is {BASE}, not the head {HEAD}" in status
    assert "example" not in status


def test_upstream_as_the_head_url_without_a_ref_fetches_the_head_by_hash(tmp_path):
    res, run, log, fetches = run_child(tmp_path, bundle_text(url=UPSTREAM))
    assert res.stdout.strip() == "rc=0", res.stderr
    assert [f.rsplit(" ", 2)[1:] for f in fetches] == [[UPSTREAM, BASE], [UPSTREAM, HEAD]]
    assert log == [f"commits={BASE} {HEAD} roles=base head source={UPSTREAM_SOURCE} payload="]


# --------------------------------------------------------- the M1 runner


def runner_value(name: str) -> str:
    m = re.search(rf"^{name}='?([^'\n]*)'?$", RUNNER.read_text(), re.M)
    assert m, name
    return m.group(1)


SAMPLE_TEXT = "vllm:num_requests_running 0\nvllm:num_requests_waiting 0\n"
MACHINE = ("machine: Test CPU (family 6, model 85, stepping 7), 4 CPUs online, 1 thread(s) per core, 31.3 GiB\n"
           "os: Debian GNU/Linux 12 (bookworm)\nkernel: Linux 6.1.0 x86_64\n"
           "gce: n2-standard-8, us-central1-a, cpu platform Intel Cascade Lake, image debian-cloud/debian-12\n"
           "apt units: stopped for this boot (test)\n")
# The stand-in test binary: three results for a timing run, one and the two
# profiles for a profile run.
FAKE_BINARY = r'''#!/bin/sh
echo "startup log line" >&2
cpu=""; mem=""
while [ $# -gt 0 ]; do
  case "$1" in -test.cpuprofile) cpu="$2" ;; -test.memprofile) mem="$2" ;; esac
  shift
done
if [ -n "$cpu" ]; then
  echo "BenchmarkPodMetricsScrape  1000  760 ns/op  549805 B/op  11725 allocs/op"
  echo profile > "$cpu"; echo profile > "$mem"
else
  for p in "" -2 -4; do echo "BenchmarkPodMetricsScrape$p  1000  760 ns/op  549805 B/op  11725 allocs/op"; done
fi
'''


@pytest.fixture
def stand_ins(tmp_path):
    """Stand-ins on PATH for the runner: a Linux x86_64 machine with go1.22.6,
    an AIBrix repository whose every commit exports upstream's benchmark file
    and sample (sha256sum answers the pinned checksums for those two), a fixed
    clock, and an idle machine (common.sh)."""
    bin_dir = tmp_path / "stub"
    bin_dir.mkdir()
    tree = tmp_path / "tree"
    (tree / "pkg/cache").mkdir(parents=True)
    (tree / "pkg/metrics/testdata").mkdir(parents=True)
    (tree / runner_value("BENCH_FILE")).write_text("package cache\n")
    (tree / runner_value("SAMPLE")).write_text(SAMPLE_TEXT)
    (tmp_path / "fake-binary").write_text(FAKE_BINARY)
    real = shutil.which("sha256sum")
    stubs = {
        "uname": 'case "$1" in -s) echo Linux ;; -m) echo x86_64 ;; *) echo Linux ;; esac\n',
        "date": 'case "$*" in *%Y*) echo 2026-12-10T00:00:00Z ;; *) echo 00:00:00Z ;; esac\n',
        "git": ('while [ "$1" = -C ]; do shift 2; done\n'
                'case "$1" in\n'
                '  rev-parse) a="${!#}"; echo "${a%%^*}" ;;\n'
                f'  archive) COPYFILE_DISABLE=1 exec tar -cf - -C "{tree}" pkg ;;\n'
                '  *) exit 1 ;;\n'
                'esac\n'),
        "sha256sum": ('case "$1" in\n'
                      f'  */{runner_value("BENCH_FILE")}) echo "{runner_value("BENCH_FILE_SHA256")}  $1" ;;\n'
                      f'  */{runner_value("SAMPLE")}) echo "{runner_value("SAMPLE_SHA256")}  $1" ;;\n'
                      f'  *) exec "{real}" "$@" ;;\n'
                      'esac\n'),
        "go": ('case "$1" in\n'
               '  version) if [ $# = 1 ]; then echo "go version go1.22.6 linux/amd64"; else echo "$2: go1.22.6"; fi ;;\n'
               '  env) case "$2" in GOFLAGS) echo -modcacherw ;; CGO_ENABLED) echo 0 ;; esac ;;\n'
               '  test) while [ "$1" != -o ]; do shift; done\n'
               f'        cp "{tmp_path}/fake-binary" "$2"; chmod +x "$2" ;;\n'
               '  tool) echo "Showing nodes accounting for 2500"; echo "Type: samples"; '
               'echo "Duration: 60s, Total samples = 2500 (100.00%)" ;;\n'
               '  *) exit 1 ;;\n'
               'esac\n'),
    }
    for name, body in stubs.items():
        (bin_dir / name).write_text("#!/bin/bash\n" + body)
        (bin_dir / name).chmod(0o755)
    (tmp_path / "common.sh").write_text('rf_state() { echo "load 0.00, apt 0"; }\n'
                                        'rf_wait_idle() { echo idle; return 0; }\n')
    (tmp_path / "machine.txt").write_text(MACHINE)
    (tmp_path / "lscpu.txt").write_text("Architecture: x86_64\n")
    return tmp_path


def run_m1(base: Path, out: str, runner: Path = RUNNER, **change):
    """The runner with the stand-ins, into $base/<out>; `change` adds or (with
    None) removes variables."""
    env = {"PATH": f"{base}/stub:/usr/bin:/bin", "HOME": str(base), "AIBRIX": str(base / "aibrix.git"),
           "COMMITS": f"{PIN} {MAIN}", "OUT_PARENT": str(base / out), "WORK": str(base / f"work-{out}"),
           "HARNESS_COMMIT": HARNESS, "MACHINE_FILE": str(base / "machine.txt"),
           "LSCPU_FILE": str(base / "lscpu.txt"), "RF_COMMON": str(base / "common.sh")}
    env.update(change)
    env = {k: v for k, v in env.items() if v is not None}
    return subprocess.run(["bash", str(runner)], env=env, capture_output=True, text=True, timeout=120)


def tree_of(d: Path):
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}


def expected_meta(c, other, smoke=False):
    """The meta.txt the runner writes today for commit c of COMMITS "<PIN>
    <MAIN>" (c is PIN or MAIN, other the other one), with the stand-ins."""
    c8, pin8, main8 = c[:8], PIN[:8], MAIN[:8]
    sha = hashlib.sha256(FAKE_BINARY.encode()).hexdigest()
    rounds = 1 if smoke else 10
    lines = [
        "measurement: M1, docs/design.md 5.17",
        f"aibrix: {c}, " + ("from a local repository (smoke), exported with git archive" if smoke else UPSTREAM_SOURCE),
        f"harness: {HARNESS}",
        f"payload: upstream sample pkg/metrics/testdata/vllm_metrics.txt, {len(SAMPLE_TEXT)} bytes, 2 lines, "
        f"sha256 {runner_value('SAMPLE_SHA256')}",
        "go: go version go1.22.6 linux/amd64; GOTOOLCHAIN=go1.22.6, GOFLAGS=-modcacherw, CGO_ENABLED=0, -trimpath",
        f"binary: {c8} go1.22.6, sha256 {sha}",
        *MACHINE.splitlines(),
        "unset variables: none",
        *(["mode: smoke (SMOKE=1); not a result"] if smoke else []),
        f"rounds: {rounds}; each: -test.count 1 -test.cpu 1,2,4 -test.benchmem, "
        + ("-test.benchtime 100x (smoke)" if smoke else "default -test.benchtime (1s)")
        + f"; order interleaved (M1_ORDER=interleaved): every round runs every commit, odd rounds {pin8} {main8}, "
        f"even rounds {main8} {pin8}",
        f"profile: -test.cpu 1 -test.benchtime {'2s' if smoke else '60s'}, -test.cpuprofile, -test.memprofile at the "
        f"default rate (524288 B), after all rounds, in the order {pin8} {main8}; focus "
        r"/pkg/cache\.\(\*Store\)\.worker$, -relative_percentages; "
        + ("floor 2000, recorded and not enforced (smoke)" if smoke else "floor 2000"),
        "idle: " + ("skipped (smoke)" if smoke else "ok"),
    ]
    for r in range(1, rounds + 1):
        order = f"{pin8} {main8}" if r % 2 else f"{main8} {pin8}"
        lines.append(f"round {r}: load 0.00, apt 0; order {order}")
    lines += [f"profile {c8}: load 0.00, apt 0", "profile focus samples (pprof): 2500", "done: 2026-12-10T00:00:00Z"]
    return "\n".join(lines) + "\n"


@pytest.mark.parametrize("smoke", [False, True], ids=["full", "smoke"])
def test_the_runner_without_roles_writes_todays_meta(stand_ins, smoke):
    res = run_m1(stand_ins, "out", SMOKE="1" if smoke else None)
    assert res.returncode == 0, res.stderr
    out = stand_ins / "out"
    assert sorted(p.name for p in out.iterdir()) == [f"m1-{PIN[:8]}", f"m1-{MAIN[:8]}"]
    assert (out / f"m1-{PIN[:8]}/meta.txt").read_text() == expected_meta(PIN, MAIN, smoke)
    assert (out / f"m1-{MAIN[:8]}/meta.txt").read_text() == expected_meta(MAIN, PIN, smoke)
    # An empty M1_ROLES is the same as none.
    again = run_m1(stand_ins, "out-empty", SMOKE="1" if smoke else None, M1_ROLES="", M1_HEAD_SOURCE="x")
    assert again.returncode == 0, again.stderr
    assert tree_of(stand_ins / "out-empty") == tree_of(out)
    assert again.stderr == res.stderr


@pytest.mark.parametrize("smoke", [False, True], ids=["full", "smoke"])
def test_the_runner_with_roles_adds_a_role_line_and_the_heads_text(stand_ins, smoke):
    s = "1" if smoke else None
    plain = run_m1(stand_ins, "plain", SMOKE=s)
    roles = run_m1(stand_ins, "roles", SMOKE=s, M1_ROLES="base head", M1_HEAD_SOURCE=HEAD_SOURCE)
    assert plain.returncode == 0 and roles.returncode == 0, plain.stderr + roles.stderr
    a, b = tree_of(stand_ins / "plain"), tree_of(stand_ins / "roles")
    assert a.keys() == b.keys()
    # Every file but meta.txt is the same; the order of rounds and profiles
    # follows COMMITS (the base, here at the pin's place, first).
    for name in a:
        if not name.endswith("meta.txt"):
            assert a[name] == b[name], name
    for c, role in ((PIN, "base"), (MAIN, "head")):
        want = a[f"m1-{c[:8]}/meta.txt"].decode().splitlines(keepends=True)
        assert want[1].startswith(f"aibrix: {c}, ")
        if role == "head" and not smoke:
            want[1] = f"aibrix: {c}, {HEAD_SOURCE}\n"
        want.insert(2, f"role: {role}\n")
        assert b[f"m1-{c[:8]}/meta.txt"].decode() == "".join(want)
    assert roles.stderr == plain.stderr


@pytest.mark.parametrize("change,message", [
    ({"M1_ROLES": "head base"}, "M1_ROLES must be 'base head'"),
    ({"M1_ROLES": "base"}, "M1_ROLES must be 'base head'"),
    ({"M1_ROLES": "base head x"}, "M1_ROLES must be 'base head'"),
    ({"M1_ROLES": "base head", "COMMITS": PIN}, "exactly 2 commits"),
    ({"M1_ROLES": "base head", "COMMITS": f"{PIN} {MAIN} {BASE}"}, "exactly 2 commits"),
    ({"M1_ROLES": "base head", "M1_HEAD_SOURCE": None}, "M1_ROLES needs M1_HEAD_SOURCE"),
    ({"M1_ROLES": "base head", "M1_HEAD_SOURCE": ""}, "M1_ROLES needs M1_HEAD_SOURCE"),
    ({"COMMITS": f"{PIN} {PIN}"}, f"COMMITS names {PIN} twice"),
    ({"COMMITS": f"{PIN} {MAIN} {PIN}"}, f"COMMITS names {PIN} twice"),
    ({"COMMITS": f"{PIN} {PIN[:8]}{'0' * 32}"}, "two commits that begin with 1d3b1b00"),
    ({"M1_ROLES": "base head", "COMMITS": f"{BASE} {BASE}"}, "twice"),
], ids=lambda x: str(x) if isinstance(x, dict) else None)
def test_the_runner_refuses_bad_roles_and_repeated_commits_before_any_work(stand_ins, change, message):
    res = run_m1(stand_ins, "out", **{"M1_HEAD_SOURCE": HEAD_SOURCE, **change})
    assert res.returncode == 2, res.stderr
    assert message in res.stderr
    assert not (stand_ins / "out").exists() and not (stand_ins / "work-out").exists()


# The benchmark file's two pinned forms (docs/design.md 5.22, P2-B): either
# is accepted, but every commit of a run must have the same one.

def answer_bench_sums(base: Path, pin_sum: str, main_sum: str):
    """sha256sum answers pin_sum for PIN's benchmark file and main_sum for
    MAIN's (the runner exports commit c to $WORK/src/<c[:8]>)."""
    real = shutil.which("sha256sum")
    bench = runner_value("BENCH_FILE")
    (base / "stub" / "sha256sum").write_text(
        "#!/bin/bash\n"
        'case "$1" in\n'
        f'  */src/{PIN[:8]}/{bench}) echo "{pin_sum}  $1" ;;\n'
        f'  */src/{MAIN[:8]}/{bench}) echo "{main_sum}  $1" ;;\n'
        f'  */{runner_value("SAMPLE")}) echo "{runner_value("SAMPLE_SHA256")}  $1" ;;\n'
        f'  *) exec "{real}" "$@" ;;\n'
        'esac\n')


@pytest.mark.parametrize("name", ["BENCH_FILE_SHA256", "BENCH_FILE_SHA256_3832"])
def test_the_runner_accepts_either_benchmark_file_at_every_commit(stand_ins, name):
    answer_bench_sums(stand_ins, runner_value(name), runner_value(name))
    res = run_m1(stand_ins, "out")
    assert res.returncode == 0, res.stderr
    # Nothing else changes: meta.txt is today's.
    out = stand_ins / "out"
    assert (out / f"m1-{PIN[:8]}/meta.txt").read_text() == expected_meta(PIN, MAIN)
    assert (out / f"m1-{MAIN[:8]}/meta.txt").read_text() == expected_meta(MAIN, PIN)


@pytest.mark.parametrize("first,second", [("BENCH_FILE_SHA256", "BENCH_FILE_SHA256_3832"),
                                          ("BENCH_FILE_SHA256_3832", "BENCH_FILE_SHA256")])
def test_the_runner_refuses_commits_with_different_benchmark_files_before_any_build(stand_ins, first, second):
    answer_bench_sums(stand_ins, runner_value(first), runner_value(second))
    res = run_m1(stand_ins, "out")
    assert res.returncode == 2, res.stderr
    assert (f"run-scrape-bench: upstream's benchmark file at {MAIN[:8]} is not the one at {PIN[:8]}; "
            "every commit of a run must have the same one") in res.stderr
    assert "building" not in res.stderr
    assert not any((stand_ins / "work-out" / "bin").iterdir())


@pytest.mark.parametrize("which", ["first", "second"])
def test_the_runner_refuses_an_unknown_benchmark_file_before_any_build(stand_ins, which):
    known = runner_value("BENCH_FILE_SHA256")
    if which == "first":
        answer_bench_sums(stand_ins, "0" * 64, known)
    else:
        answer_bench_sums(stand_ins, known, "0" * 64)
    res = run_m1(stand_ins, "out")
    assert res.returncode == 2, res.stderr
    c = PIN if which == "first" else MAIN
    assert f"run-scrape-bench: upstream's benchmark changed at {c[:8]} ({runner_value('BENCH_FILE')})" in res.stderr
    assert "building" not in res.stderr
    assert not any((stand_ins / "work-out" / "bin").iterdir())


def test_the_runner_refuses_a_commit_without_the_benchmark_file(stand_ins):
    """sha256sum fails on the missing file; the runner refuses with exit 2, as
    before, not with the failed command's status."""
    (stand_ins / "tree" / runner_value("BENCH_FILE")).unlink()
    real = shutil.which("sha256sum")
    (stand_ins / "stub" / "sha256sum").write_text(
        "#!/bin/bash\n"
        'case "$1" in\n'
        f'  */{runner_value("SAMPLE")}) echo "{runner_value("SAMPLE_SHA256")}  $1" ;;\n'
        f'  *) exec "{real}" "$@" ;;\n'
        'esac\n')
    res = run_m1(stand_ins, "out")
    assert res.returncode == 2, res.stderr
    assert f"run-scrape-bench: upstream's benchmark changed at {PIN[:8]} ({runner_value('BENCH_FILE')})" in res.stderr
    assert "building" not in res.stderr
