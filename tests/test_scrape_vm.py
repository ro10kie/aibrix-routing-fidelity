"""Tests of the rented machine's scripts (docs/design.md 5.17, amendment E1).

- bench/make-scrape-bundle.sh runs in a temporary git repository holding fake
  files at the bundle's paths, so the tests do not depend on this repository's
  state.
- bench/vm/bootstrap.sh and bench/vm/common.sh are sourced into bash, and
  single functions are called. Commands that would reach the network, sudo,
  or the GCE metadata server are replaced by shell functions (`md`, `flock`,
  `pgrep`, `uname`, `sudo`, `systemctl`), so nothing here leaves the machine
  or changes it.
- The steps that need a real VM (install-*, fetch-aibrix, check-gce, start)
  are not tested here; the first real run is their test.
"""

import gzip
import hashlib
import os
import re
import shutil
import subprocess
import tarfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MAKER = ROOT / "bench" / "make-scrape-bundle.sh"
BOOT = ROOT / "bench" / "vm" / "bootstrap.sh"
COMMON = ROOT / "bench" / "vm" / "common.sh"

pytestmark = pytest.mark.skipif(
    any(shutil.which(t) is None for t in ("bash", "git", "sha256sum", "gzip", "tar")),
    reason="needs bash, git, sha256sum, gzip and tar",
)

M1_FILES = ["bench/vm/bootstrap.sh", "bench/vm/common.sh", "bench/run-scrape-bench.sh"]
M2_FILES = [
    "bench/vm/bootstrap.sh",
    "bench/vm/common.sh",
    "bench/scrape/run-scrape-loop.sh",
    "bench/scrape/loop_test.go",
    "bench/scrape/fakeengine/main.go",
    "bench/scrape/fakeengine/main_test.go",
]
PAYLOAD = "bench/testdata/metrics/payload-load.txt"
PREFIX = "rf-scrape-bundle"
# A made-up identity string. It is planted in files and must never be printed.
SECRET = "zqxuser"
STAMP = "20261209T000000Z"


def varint(n):
    """n as a protocol-buffer varint: 7 bits a byte, low bits first."""
    out = b""
    while n >= 0x80:
        out += bytes([n & 0x7F | 0x80])
        n >>= 7
    return out + bytes([n])


def pprof_strings(*strings):
    """A gzipped profile holding only a string table (field 6), each string
    behind its key byte and length, as in a real profile: no separator after
    a string."""
    body = b""
    for x in strings:
        b = x.encode()
        body += bytes([6 << 3 | 2]) + varint(len(b)) + b
    return gzip.compress(body)


# ------------------------------------------------------------ bundle maker


def git(repo, *args, env):
    return subprocess.run(["git", "-C", str(repo), *args], env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """A git repository with fake files at every path the maker may bundle."""
    home = tmp_path / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("OUT", "GIT_DIR", "GIT_WORK_TREE")}
    env.update(HOME=str(home), GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "-c", "init.defaultBranch=main", "init", "-q", env=env)
    git(r, "config", "user.email", "t@example.invalid", env=env)
    for f in sorted(set(M1_FILES + M2_FILES + [PAYLOAD])):
        p = r / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"# fake content of {f}\n")
    (r / "bench" / "make-scrape-bundle.sh").write_text(MAKER.read_text())
    git(r, "add", "-A", env=env)
    git(r, "commit", "-q", "-m", "fake files", env=env)
    return r, env


def make(repo, *args):
    r, env = repo
    return subprocess.run(["bash", str(r / "bench" / "make-scrape-bundle.sh"), *args],
                          cwd=r, env=env, capture_output=True, text=True)


def bundle_path(repo):
    return repo[0] / "runs" / "rf-scrape-bundle.tar.gz"


def members(path):
    with tarfile.open(path) as t:
        return {m.name: m for m in t.getmembers()}


def read_member(path, name):
    with tarfile.open(path) as t:
        return t.extractfile(name).read()


def expected_names(files):
    names = {PREFIX, f"{PREFIX}/BUNDLE", f"{PREFIX}/SHA256SUMS"}
    for f in files:
        names.add(f"{PREFIX}/{f}")
        d = Path(f).parent
        while str(d) != ".":
            names.add(f"{PREFIX}/{d}")
            d = d.parent
    return names


def test_maker_m1_has_exactly_the_files_and_true_checksums(repo):
    res = make(repo, "m1")
    assert res.returncode == 0, res.stderr
    out = bundle_path(repo)
    got = members(out)
    assert set(got) == expected_names(M1_FILES)
    assert all(m.uid == 0 and m.gid == 0 for m in got.values())

    sums = read_member(out, f"{PREFIX}/SHA256SUMS").decode()
    lines = sums.splitlines()
    assert [ln.split("  ", 1)[1] for ln in lines] == M1_FILES
    for ln in lines:
        digest, path = ln.split("  ", 1)
        content = read_member(out, f"{PREFIX}/{path}")
        assert hashlib.sha256(content).hexdigest() == digest
        assert content == (repo[0] / path).read_bytes()

    commit = git(repo[0], "rev-parse", "HEAD", env=repo[1])
    bundle = read_member(out, f"{PREFIX}/BUNDLE").decode()
    assert bundle == (f"bundle: rf-scrape\nrepository commit: {commit}\n"
                      "measurements: m1\npayload: none\n")
    assert f"repository commit: {commit}" in res.stdout
    assert "bootstrap.sh m1" in res.stdout
    # The printed commands name the VM that exists, scrape-bench, and say that
    # it is stopped between runs and deleted after the last one.
    assert "gcloud compute ssh scrape-bench --zone=us-central1-a --command=" in res.stdout
    assert "INSTANCE" not in res.stdout and "default instance name" not in res.stdout
    assert "gcloud compute instances start scrape-bench --zone=us-central1-a" in res.stdout
    assert "gcloud compute instances stop scrape-bench --zone=us-central1-a" in res.stdout
    assert "gcloud compute instances delete scrape-bench --zone=us-central1-a" in res.stdout


def test_maker_m2_with_a_payload(repo):
    res = make(repo, "m2", PAYLOAD)
    assert res.returncode == 0, res.stderr
    out = bundle_path(repo)
    assert set(members(out)) == expected_names(M2_FILES + [PAYLOAD])
    bundle = read_member(out, f"{PREFIX}/BUNDLE").decode()
    assert "measurements: m2\n" in bundle
    assert f"payload: {PAYLOAD}\n" in bundle


def test_maker_refuses_an_uncommitted_change(repo):
    (repo[0] / "bench/vm/common.sh").write_text("# changed\n")
    res = make(repo, "m1")
    assert res.returncode == 2
    assert "commit these files first" in res.stderr
    assert not bundle_path(repo).exists()


def test_maker_refuses_an_untracked_listed_file(repo):
    git(repo[0], "rm", "--cached", "-q", "bench/scrape/loop_test.go", env=repo[1])
    git(repo[0], "commit", "-q", "-m", "untrack", env=repo[1])
    res = make(repo, "m2")
    assert res.returncode == 2
    assert "bench/scrape/loop_test.go is not a tracked file" in res.stderr
    assert not bundle_path(repo).exists()


def test_maker_refuses_an_unknown_measurement(repo):
    res = make(repo, "m4")
    assert res.returncode == 2
    assert "usage" in res.stderr


@pytest.mark.parametrize("payload", ["bench/testdata/metrics/untracked.txt", "ABSOLUTE", "./" + PAYLOAD])
def test_maker_refuses_a_payload_that_is_not_a_tracked_path(repo, payload):
    (repo[0] / "bench/testdata/metrics/untracked.txt").write_text("x\n")
    if payload == "ABSOLUTE":
        payload = str(repo[0] / PAYLOAD)
    res = make(repo, "m1", payload)
    assert res.returncode == 2
    assert "is not a tracked file" in res.stderr
    assert not bundle_path(repo).exists()


def test_maker_accepts_a_generic_home_prefix(repo):
    # Scripts may name /home/ (for example in a privacy pattern); only the
    # laptop's own values are personal.
    (repo[0] / "bench/run-scrape-bench.sh").write_text("case $p in /home/*) exit 2 ;; esac\n")
    git(repo[0], "commit", "-q", "-a", "-m", "home prefix", env=repo[1])
    res = make(repo, "m1")
    assert res.returncode == 0, res.stderr


def test_maker_refuses_the_laptops_home_and_does_not_print_it(repo):
    home = repo[1]["HOME"]
    (repo[0] / "bench/run-scrape-bench.sh").write_text(f"cd {home}/work\n")
    git(repo[0], "commit", "-q", "-a", "-m", "home", env=repo[1])
    res = make(repo, "m1")
    assert res.returncode == 2
    assert "personal value (home)" in res.stderr
    assert home not in res.stderr + res.stdout
    assert not bundle_path(repo).exists()


# ------------------------------------------------------- session bundles

SESSION_BUNDLE = "runs/rf-scrape-bundle-session.tar.gz"
SESSION_FILES = M2_FILES[:2] + ["bench/run-scrape-bench.sh"] + M2_FILES[2:] + [PAYLOAD]


def test_maker_session_lists_its_steps_and_holds_every_file_they_need(repo):
    res = make(repo, "session", PAYLOAD, "--m2-encoding", "plain")
    assert res.returncode == 0, res.stderr
    out = repo[0] / SESSION_BUNDLE
    assert set(members(out)) == expected_names(SESSION_FILES)
    assert not bundle_path(repo).exists()  # its own name, next to a single bundle's
    sums = read_member(out, f"{PREFIX}/SHA256SUMS").decode()
    assert [ln.split("  ", 1)[1] for ln in sums.splitlines()] == SESSION_FILES
    commit = git(repo[0], "rev-parse", "HEAD", env=repo[1])
    assert read_member(out, f"{PREFIX}/BUNDLE").decode() == (
        f"bundle: rf-scrape\nrepository commit: {commit}\nmeasurements: session\npayload: {PAYLOAD}\n"
        f"m2 encoding: plain\nstep: m1 {PAYLOAD}\nstep: m2 none\nstep: m2 {PAYLOAD}\n")
    # The printed plan: each step, its run directory, its rough time, the
    # whole session; then the owner's commands with the session's file name.
    lines = res.stdout.splitlines()
    assert "  setup: machine checks, packages, Go 1.22.6, AIBrix fetched once for all steps: about 5 min on a bare image" in lines
    assert any(ln.startswith("  step 1: M1 on the captured payload payload-load, at main 20865462 only, "
                             "into m1-20865462-payload-load: about 3 min, plus an idle wait of up to 10 min") for ln in lines)
    assert any(ln.startswith("  step 2: M2 on upstream's sample, engine encoding plain, into m2-20865462: "
                             "about 2 min of build and 22 min of cases") for ln in lines)
    assert any(ln.startswith("  step 3: M2 on the captured payload payload-load, engine encoding plain, "
                             "into m2-20865462-payload-load:") for ln in lines)
    assert "  whole session: about 55 min, plus the idle wait in each step (about 65 min in all if each wait " \
           "takes about 3 min as last time; at most about 85 min)" in lines
    assert f"gcloud compute scp {SESSION_BUNDLE} scrape-bench:~/ --zone=us-central1-a" in lines
    assert ("gcloud compute ssh scrape-bench --zone=us-central1-a --command='rm -rf rf-scrape-bundle && "
            "tar -xzf rf-scrape-bundle-session.tar.gz && bash rf-scrape-bundle/bench/vm/bootstrap.sh session'") in lines
    for cmd in ("instances start", "instances stop", "instances delete"):
        assert f"gcloud compute {cmd} scrape-bench --zone=us-central1-a" in lines
    assert "gcloud compute ssh scrape-bench --zone=us-central1-a --command='bash rf-scrape-bundle/bench/vm/bootstrap.sh status'" in lines


def test_maker_session_with_some_steps_only(repo):
    # Only the M1 step: no M2 files, and no encoding (none is needed).
    res = make(repo, "session", PAYLOAD, "--steps", "m1-payload")
    assert res.returncode == 0, res.stderr
    out = repo[0] / SESSION_BUNDLE
    assert set(members(out)) == expected_names(M1_FILES + [PAYLOAD])
    bundle = read_member(out, f"{PREFIX}/BUNDLE").decode()
    assert bundle.endswith(f"m2 encoding: none\nstep: m1 {PAYLOAD}\n")
    # M2 on the payload, then on the sample: the order given is kept.
    res = make(repo, "session", PAYLOAD, "--m2-encoding", "plain", "--steps", "m2-payload m2-sample")
    assert res.returncode == 0, res.stderr
    bundle = read_member(repo[0] / SESSION_BUNDLE, f"{PREFIX}/BUNDLE").decode()
    assert bundle.endswith(f"m2 encoding: plain\nstep: m2 {PAYLOAD}\nstep: m2 none\n")
    assert set(members(repo[0] / SESSION_BUNDLE)) == expected_names(M2_FILES + [PAYLOAD])


@pytest.mark.parametrize("args,message", [
    (["--m2-encoding", "br"], "--m2-encoding must be plain"),
    (["--m2-encoding", "plain", "--steps", "m1-payload"], "no step is an m2 step"),
    # Amendment E5: quoted M2 numbers use plain, and the import refuses gzip.
    (["--m2-encoding", "gzip"], "--m2-encoding gzip is refused: amendment E5"),
], ids=["unknown encoding", "encoding without an m2 step", "gzip"])
def test_maker_session_needs_the_encoding_exactly_with_an_m2_step(repo, args, message):
    res = make(repo, "session", PAYLOAD, *args)
    assert res.returncode == 2
    assert message in res.stderr
    assert not (repo[0] / SESSION_BUNDLE).exists()


@pytest.mark.parametrize("steps,message", [
    ("m1-payload m4-sample", "unknown step: m4-sample"),
    ("m1-sample", "unknown step: m1-sample"),   # M1 on the sample is the single m1 bundle
    ("m2-sample m2-sample", "step m2-sample is listed twice"),
    ("", "a session needs at least one step"),
])
def test_maker_session_refuses_an_unknown_or_repeated_step(repo, steps, message):
    res = make(repo, "session", PAYLOAD, "--m2-encoding", "plain", "--steps", steps)
    assert res.returncode == 2
    assert message in res.stderr
    assert not (repo[0] / SESSION_BUNDLE).exists()


@pytest.mark.parametrize("args", [["session"], ["session", PAYLOAD, "--bogus"], ["m1", PAYLOAD, "extra"]])
def test_maker_refuses_wrong_arguments(repo, args):
    res = make(repo, *args)
    assert res.returncode == 2
    assert "usage" in res.stderr


# ---------------------------------------------------- bootstrap, sourced


def sh(script, **env):
    """Runs a bash script with bootstrap.sh sourced. `md` (the metadata server)
    always fails, so no test can reach the network."""
    prelude = 'set -euo pipefail\nsource "$BOOT"\nmd() { return 1; }\n'
    full_env = {**os.environ, "BOOT": str(BOOT), **{k: str(v) for k, v in env.items()}}
    return subprocess.run(["bash", "-c", prelude + script], env=full_env,
                          capture_output=True, text=True, timeout=60)


@pytest.fixture
def bundle_dir(repo, tmp_path):
    assert make(repo, "m1").returncode == 0
    with tarfile.open(bundle_path(repo)) as t:
        t.extractall(tmp_path / "up", filter="data")
    return tmp_path / "up" / PREFIX


def verify(d, m="m1"):
    return sh('rc=0; verify_bundle "$D" "$MEAS" || rc=$?; echo "rc=$rc"', D=d, MEAS=m)


def test_verify_bundle_accepts_a_good_bundle(bundle_dir):
    res = verify(bundle_dir)
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip().endswith("rc=0")


def test_verify_bundle_rejects_a_changed_file(bundle_dir):
    (bundle_dir / "bench/vm/common.sh").write_text("# changed\n")
    res = verify(bundle_dir)
    assert "rc=1" in res.stdout
    assert "differs from SHA256SUMS" in res.stdout


def test_verify_bundle_rejects_an_extra_file(bundle_dir):
    (bundle_dir / "bench/extra.sh").write_text("echo\n")
    res = verify(bundle_dir)
    assert "rc=1" in res.stdout
    assert "does not list" in res.stdout


def test_verify_bundle_rejects_a_missing_measurement(bundle_dir):
    res = verify(bundle_dir, "m2")
    assert "rc=1" in res.stdout
    assert "not made for m2" in res.stdout


def test_helpers():
    res = sh(
        'last_part projects/123456/machineTypes/n2-standard-8\n'
        'last_part projects/123456/zones/us-central1-a\n'
        'image_label projects/debian-cloud/global/images/debian-12-bookworm-v20261111\n'
        'image_label projects/my-project/global/images/custom-1\n'
        'image_label ""\n'
        'payload_base bench/testdata/vllm-0.34-cpu-metrics/payload-load.txt\n'
        'exit_meaning 2\nexit_meaning 3\nexit_meaning 4\nexit_meaning 143\n'
    )
    assert res.returncode == 0, res.stderr
    assert res.stdout.splitlines() == [
        "n2-standard-8",
        "us-central1-a",
        "debian-cloud/debian-12-bookworm-v20261111",
        "(not a public debian-cloud image; name omitted)",
        "(not a public debian-cloud image; name omitted)",
        "payload-load",
        "a precondition or input check failed",
        "fewer than 2,000 CPU samples under the focus",
        # No runner on the machine exits 4; a 4 there is some tool's own status.
        "other failure",
        "other failure",
    ]


def test_privacy_scan_finds_a_planted_user_and_reports_only_the_kind(tmp_path):
    (tmp_path / "a.txt").write_text(f"one {SECRET} two\n")
    (tmp_path / "cpu.pprof").write_bytes(pprof_strings("", f"/opt/{SECRET}/bin", "x"))
    (tmp_path / "clean.txt").write_text("nothing here\n")
    (tmp_path / "empty.pprof").write_bytes(b"")
    res = sh(
        f'add_identity user word {SECRET}\n'
        'add_identity host word ab\n'
        'SCAN_DIR="$T/scan"\ncd "$T"\n'
        'rc=0; privacy_scan a.txt cpu.pprof clean.txt empty.pprof || rc=$?\n'
        'echo "rc=$rc"; echo "skipped: $(skipped_kinds)"\n',
        T=tmp_path,
    )
    assert res.returncode == 0, res.stderr
    assert res.stdout.splitlines() == [
        "FOUND user in a.txt",
        "FOUND user in cpu.pprof",
        "rc=1",
        "skipped: host",
    ]
    assert SECRET not in res.stdout + res.stderr


def test_privacy_scan_matches_names_as_whole_words(tmp_path):
    (tmp_path / "raw.txt").write_text("BenchmarkPodMetricsScrape scrape_benchmark scrapes\n")
    res = sh('add_identity user word scrape\nSCAN_DIR="$T/scan"\nrc=0; privacy_scan "$T/raw.txt" || rc=$?; echo "rc=$rc"',
             T=tmp_path)
    assert res.stdout.strip() == "rc=0"


def test_privacy_scan_matches_the_home_as_a_fixed_string(tmp_path):
    (tmp_path / "f.txt").write_text(f"x/home/{SECRET}/go/y\n")
    res = sh(f'add_identity home fixed /home/{SECRET}\nSCAN_DIR="$T/scan"\nrc=0; privacy_scan "$T/f.txt" || rc=$?; echo "rc=$rc"',
             T=tmp_path)
    assert "FOUND home in" in res.stdout and "rc=1" in res.stdout


def test_identity_check_stops_before_timed_work(tmp_path):
    (tmp_path / "cache.test").write_bytes(b"\x7fELF\x00 " + SECRET.encode() + b" \x00")
    (tmp_path / "payload.txt").write_text("vllm:num_requests_running 0\n")
    script = (f'load_identity() {{ ID_KIND=(user); ID_MODE=(word); ID_VALUE=({SECRET}); IDS_LOADED=1; }}\n'
              'rc=0; (identity_check "$T/payload.txt") || rc=$?; echo "clean rc=$rc"\n'
              'rc=0; (identity_check "$T/cache.test" "$T/payload.txt") || rc=$?; echo "hit rc=$rc"\n')
    res = sh(script, T=tmp_path)
    assert "clean rc=0" in res.stdout
    assert "hit rc=2" in res.stdout
    assert "identity check: FOUND user in" in res.stderr
    assert "Keep the VM" in res.stderr
    assert SECRET not in res.stdout + res.stderr


# ------------------------------------------------------- finish and pack


def run_finish(tmp_path, setup, code, step, payload="", rf_rel="rf", ids=None):
    """Calls finish on a fabricated run directory and returns (result, RF).
    RF is $T/<rf_rel>; `ids` are bash lines that add the identity strings
    (default: the user SECRET)."""
    rf = tmp_path / rf_rel
    run = rf / "runs" / f"{STAMP}-m1"
    script = (
        f'RF="$T/{rf_rel}"; RUN="$RF/runs/' + STAMP + '-m1"; M=m1; STAGE="$RUN/rf-scrape-result"\n'
        'mkdir -p "$STAGE"; STARTED=2026-12-09T00:00:00Z; HARNESS_COMMIT=' + "a" * 40 + '\n'
        f'STEP={step}; PAYLOAD="{payload}"\n'
        'echo "console line" > "$RUN/console.log"\n'
        'echo "2026-12-09T00:00:00Z lock" > "$STAGE/steps.txt"\n'
        + (ids if ids is not None else f'add_identity user word {SECRET}') + '; IDS_LOADED=1\n'
        + setup +
        f'\nfinish {code}\n'
    )
    return sh(script, T=tmp_path), rf, run


def archives(rf):
    return sorted(p.name for p in (rf / "out").iterdir())


def check_sums(path):
    """Every SHA256SUMS line matches its member, and every file is listed."""
    with tarfile.open(path) as t:
        files = {m.name: t.extractfile(m).read() for m in t.getmembers() if m.isfile()}
    sums = files["rf-scrape-result/SHA256SUMS"].decode().splitlines()
    listed = {}
    for ln in sums:
        digest, name = ln.split("  ", 1)
        listed["rf-scrape-result/" + name] = digest
    assert set(listed) == set(files) - {"rf-scrape-result/SHA256SUMS"}
    for name, digest in listed.items():
        assert hashlib.sha256(files[name]).hexdigest() == digest
    return files


def test_finish_after_a_failure_packs_a_failed_archive(tmp_path):
    res, rf, _ = run_finish(tmp_path, "", 2, "lock")
    assert res.returncode == 0, res.stderr
    name = f"rf-scrape-m1-{STAMP}-FAILED.tar.gz"
    assert archives(rf) == [name]  # no .partial- file is left
    path = rf / "out" / name
    with tarfile.open(path) as t:
        ms = t.getmembers()
    assert all(m.name == "rf-scrape-result" or m.name.startswith("rf-scrape-result/") for m in ms)
    # No user name or id of this machine in the headers: ids 0, and no names
    # (bsdtar here; GNU tar's --numeric-owner on the VM, where "root" would
    # also be acceptable, since it names no person).
    assert all(m.uid == 0 and m.gid == 0 for m in ms)
    assert all(m.uname in ("", "root") and m.gname in ("", "root") for m in ms)
    files = check_sums(path)
    status = files["rf-scrape-result/STATUS"].decode()
    assert "status: failed\n" in status
    assert "step: lock\n" in status
    assert "exit: 2 (a precondition or input check failed)\n" in status
    assert "privacy: ok\n" in status
    assert f"archive: {name}\n" in status
    assert "FAILED at lock (exit 2, a precondition or input check failed)" in res.stdout


def test_finish_with_code_0_before_the_last_step_is_a_failure(tmp_path):
    # A fatal signal (SIGTERM) ends bash with no exit code of its own, so the
    # EXIT trap sees the status of the last command, usually 0. A run that
    # stopped before its last step must still be recorded as failed.
    res, rf, _ = run_finish(tmp_path, "", 0, "run-m1")
    assert res.returncode == 0, res.stderr
    name = f"rf-scrape-m1-{STAMP}-FAILED.tar.gz"
    assert archives(rf) == [name]
    status = check_sums(rf / "out" / name)["rf-scrape-result/STATUS"].decode()
    assert "status: failed\n" in status
    assert "step: run-m1\n" in status
    assert "exit: 1 (other failure)\n" in status
    assert "without an exit code" in status


def test_the_earliest_failure_of_the_child_still_writes_status_and_an_archive(tmp_path):
    # The whole child, stopped at its first step: the lock is "held" (flock is
    # replaced), and the metadata server does not answer, so the identity
    # strings cannot be read and the privacy line says so.
    script = (
        'RF="$T/rf"; mkdir -p "$RF/runs/' + STAMP + '-m1"\n'
        'flock() { return 1; }\n'
        'rc=0; (run_child m1 "$RF/runs/' + STAMP + '-m1") > "$RF/runs/' + STAMP + '-m1/console.log" 2>&1 || rc=$?\n'
        'echo "rc=$rc"\n'
    )
    res = sh(script, T=tmp_path)
    assert res.stdout.strip() == "rc=2", res.stderr
    rf = tmp_path / "rf"
    name = f"rf-scrape-m1-{STAMP}-FAILED.tar.gz"
    assert archives(rf) == [name]
    files = check_sums(rf / "out" / name)
    status = files["rf-scrape-result/STATUS"].decode()
    assert "step: lock\n" in status
    assert "reason: another run is active\n" in status
    assert "privacy: not checked" in status
    assert files["rf-scrape-result/steps.txt"].decode().endswith(" lock\n")


def test_the_child_checks_its_bundle_copy_then_stops_on_this_machine(bundle_dir, tmp_path, repo):
    # A real bundle copy passes check-bundle; the run then stops at
    # check-machine (macOS, or a CI runner that is not 4 x 1 thread), or at the
    # latest at check-gce, where the metadata server (md) does not answer.
    run = tmp_path / "rf" / "runs" / f"{STAMP}-m1"
    run.mkdir(parents=True)
    shutil.copytree(bundle_dir, run / "bundle")
    script = ('flock() { return 0; }\nRF="$T/rf"\n'
              'rc=0; (run_child m1 "$R") > "$R/console.log" 2>&1 || rc=$?\necho "rc=$rc"\n')
    res = sh(script, T=tmp_path, R=run)
    assert res.stdout.strip() == "rc=2", res.stderr
    name = f"rf-scrape-m1-{STAMP}-FAILED.tar.gz"
    files = check_sums(tmp_path / "rf" / "out" / name)
    status = files["rf-scrape-result/STATUS"].decode()
    commit = git(repo[0], "rev-parse", "HEAD", env=repo[1])
    assert f"bundle commit: {commit}\n" in status
    assert re.search(r"^step: (check-machine|check-gce)$", status, re.M)
    assert files["rf-scrape-result/bundle/BUNDLE"] == (bundle_dir / "BUNDLE").read_bytes()
    assert files["rf-scrape-result/bundle/SHA256SUMS"] == (bundle_dir / "SHA256SUMS").read_bytes()


def test_finish_ok_with_a_console_only_hit_is_not_a_failure(tmp_path):
    setup = ('mkdir -p "$STAGE/m1-20865462"; echo "aibrix: x" > "$STAGE/m1-20865462/meta.txt"\n'
             f'echo "sudo: unable to resolve host {SECRET}" >> "$RUN/console.log"\n')
    res, rf, _ = run_finish(tmp_path, setup, 0, "done")
    assert res.returncode == 0, res.stderr
    name = f"rf-scrape-m1-{STAMP}.tar.gz"
    assert archives(rf) == [name]
    status = check_sums(rf / "out" / name)["rf-scrape-result/STATUS"].decode()
    assert "status: ok\n" in status
    assert "privacy: ok\n" in status
    assert "console privacy: FOUND user in console.log\n" in status
    assert SECRET not in status
    assert f"finished ok: {rf}/out/{name}" in res.stdout
    assert "uv run python -m harness.scrapeimport" in res.stdout


def test_finish_ok_with_a_hit_in_a_result_file_fails(tmp_path):
    setup = ('mkdir -p "$STAGE/m1-20865462"\n'
             'cp "$T/cpu.pprof" "$STAGE/m1-20865462/cpu.pprof"\n')
    (tmp_path / "cpu.pprof").write_bytes(pprof_strings("x", f"/home/{SECRET}/y"))
    res, rf, _ = run_finish(tmp_path, setup, 0, "done", payload="bench/testdata/metrics/payload-load.txt")
    assert res.returncode == 0, res.stderr
    name = f"rf-scrape-m1-payload-load-{STAMP}-FAILED.tar.gz"
    assert archives(rf) == [name]
    status = check_sums(rf / "out" / name)["rf-scrape-result/STATUS"].decode()
    assert "status: ok\n" in status
    assert "privacy: FOUND user in m1-20865462/cpu.pprof\n" in status
    assert SECRET not in status + res.stdout + res.stderr
    assert "FAILED in the privacy scan" in res.stdout


# ----------------------------------- masking this run's own names (scrape-bench)

# The VM is named scrape-bench: its host name and instance name are both
# "scrape-bench", a whole word inside /opt/scrape-bench/... and
# run-scrape-bench.sh. The scan masks those (our own names) in a copy first.
VM_IDS = "add_identity host word scrape-bench; add_identity instance-name word scrape-bench"
# A binary path as Go writes it into a profile's mapping, under the default RF.
BIN_PATH = f"/opt/scrape-bench/runs/{STAMP}-m1/work/bin/cache-1d3b1b00.test"




def scan_files(tmp_path, names, ids=VM_IDS):
    """privacy_scan over files in tmp_path, with RF at its default
    (/opt/scrape-bench). Returns (stdout lines, rc)."""
    res = sh(ids + '\nSCAN_DIR="$T/scan"; cd "$T"\nrc=0; privacy_scan ' + " ".join(names)
             + ' || rc=$?; echo "rc=$rc"', T=tmp_path)
    assert res.returncode == 0, res.stderr
    lines = res.stdout.splitlines()
    return lines[:-1], lines[-1]


def write_own_names(tmp_path):
    """Files that name only our own paths and names, as a real run writes them."""
    (tmp_path / "SHA256SUMS").write_text(
        "a" * 64 + "  bench/vm/bootstrap.sh\n" + "b" * 64 + "  bench/run-scrape-bench.sh\n")
    (tmp_path / "console.log").write_text(
        "== 12:00:00Z lock\n"
        f"stop: only 3 GB free in /opt/scrape-bench; the run needs at least 5 GB\n"
        f"Look at /opt/scrape-bench/runs/latest/console.log\n"
        f"open {BIN_PATH}: no such file\n"
        "bash rf-scrape-bundle/bench/vm/bootstrap.sh status\n"
        f"finished ok: /opt/scrape-bench/out/rf-scrape-m1-{STAMP}.tar.gz\n"
        f"  gcloud compute scp scrape-bench:/opt/scrape-bench/out/rf-scrape-m1-payload-load-{STAMP}-FAILED.tar.gz\n")
    (tmp_path / "cpu.pprof").write_bytes(pprof_strings("samples", "count", BIN_PATH, "abc123/def456",
                                                       "pkg/cache.(*Store).worker"))


def test_own_paths_and_names_do_not_match_a_vm_named_scrape_bench(tmp_path):
    # Without the masking each of these files would be a hit for host and
    # instance-name. The scrape-bench in "scp scrape-bench:" is masked too: it
    # is a printed command of bootstrap.sh (INSTANCE_HINT), which only reaches
    # console.log.
    write_own_names(tmp_path)
    (tmp_path / "console.log").write_text(
        (tmp_path / "console.log").read_text().replace("scp scrape-bench:", "scp "))
    found, rc = scan_files(tmp_path, ["SHA256SUMS", "console.log", "cpu.pprof"])
    assert (found, rc) == ([], "rc=0")


def test_another_name_next_to_own_names_is_still_found(tmp_path):
    # A personal instance name (alice-vm) planted in a result file and in a
    # profile, right next to masked paths, is found; the masked paths around
    # it hide nothing.
    write_own_names(tmp_path)
    (tmp_path / "meta.txt").write_text(f"binary: {BIN_PATH} built on alice-vm\n")
    (tmp_path / "mem.pprof").write_bytes(pprof_strings(BIN_PATH, "alice-vm", "/opt/scrape-bench/go/x.go"))
    found, rc = scan_files(tmp_path, ["meta.txt", "mem.pprof", "SHA256SUMS"],
                           ids=VM_IDS + "; add_identity user word alice-vm")
    assert rc == "rc=1"
    assert found == ["FOUND user in meta.txt", "FOUND user in mem.pprof"]


def test_scrape_bench_written_by_the_machine_is_still_found(tmp_path):
    # The machine's own text naming its host: not one of our literals, so it
    # is searched and found, in text and in a profile.
    (tmp_path / "meta.txt").write_text("machine: x\nhostname scrape-bench\n")
    (tmp_path / "log.txt").write_text("sudo: unable to resolve host scrape-bench: Name or service not known\n")
    (tmp_path / "cpu.pprof").write_bytes(pprof_strings(BIN_PATH, "scrape-bench"))
    found, rc = scan_files(tmp_path, ["meta.txt", "log.txt", "cpu.pprof"])
    assert rc == "rc=1"
    assert found == ["FOUND host in meta.txt", "FOUND instance-name in meta.txt",
                     "FOUND host in log.txt", "FOUND instance-name in log.txt",
                     "FOUND host in cpu.pprof", "FOUND instance-name in cpu.pprof"]


def mask(tmp_path, data: bytes, kind="") -> bytes:
    """mask_own_text on `data`, with RF at its default (/opt/scrape-bench)."""
    f = tmp_path / "in"
    f.write_bytes(data)
    res = subprocess.run(["bash", "-c", 'source "$BOOT"; mask_own_text "$F" $KIND'],
                         env={**os.environ, "BOOT": str(BOOT), "F": str(f), "KIND": kind}, capture_output=True)
    assert res.returncode == 0, res.stderr
    return res.stdout


def test_mask_own_text_masks_only_our_literals(tmp_path):
    text = (f"a {BIN_PATH}: b\n"
            "in /opt/scrape-bench.\n"                  # a sentence's dot is not part of the name
            "/opt/scrape-bench-alice /opt/scrape-bench.us x/opt/scrape-benchy\n"  # not our names
            "bench/run-scrape-bench.sh rf-scrape-bundle/bench/vm/bootstrap.sh bootstrap.sh2 xcommon.sh\n"
            f"rf-scrape-bundle.tar.gz .partial-rf-scrape-m2-{STAMP}.tar.gz rf-scrape-m4-{STAMP}.tar.gz\n")
    assert mask(tmp_path, text.encode()).decode() == (
        "a #: b\n"
        "in #.\n"
        "/opt/scrape-bench-alice /opt/scrape-bench.us x/opt/scrape-benchy\n"
        "# #/# bootstrap.sh2 xcommon.sh\n"
        f"# .partial-# rf-scrape-m4-{STAMP}.tar.gz\n")


def test_mask_own_text_stops_a_path_before_a_part_that_leaves_rf(tmp_path):
    # "/opt/scrape-bench/x/../home/alice" is not under RF: only the part
    # before ".." is masked, so the home directory stays to be found.
    text = "a /opt/scrape-bench/x/../home/alice b /opt/scrape-bench/..x/y.. c\n"
    assert mask(tmp_path, text.encode()).decode() == "a #/../home/alice b # c\n"


def test_mask_own_text_fails_without_a_work_directory(tmp_path):
    # An empty RF would mask every absolute path; it is an error instead.
    (tmp_path / "in").write_text("/home/alice\n")
    res = sh('RF=""; rc=0; mask_own_text "$T/in" > /dev/null 2>&1 || rc=$?; echo "rc=$rc"', T=tmp_path)
    assert res.stdout.strip() != "rc=0"


def test_mask_own_text_in_binary_data_does_not_run_into_the_next_string(tmp_path):
    # In binary data (a NUL byte: a test binary) a path may be followed
    # directly by other text. Only the binary's own path (a fixed pattern) is
    # masked whole; another path under RF keeps all but /opt/scrape-bench, so
    # a home directory right behind it is still there to be found.
    data = (b"\x00" + BIN_PATH.encode() + b"2Sabc/def"
            + b"\x00/opt/scrape-bench/go/src/x.go2\x0b/home/alice\x00")
    assert mask(tmp_path, data) == b"\x00#2Sabc/def\x00#/go/src/x.go2\x0b/home/alice\x00"


def test_a_profile_is_read_as_its_string_table_one_string_per_line(tmp_path):
    # Field 6 strings, one per line, masked; other fields (here a number in
    # field 9 and a submessage in field 3) are left out: they hold no text.
    body = (bytes([9 << 3 | 0, 0x96, 0x01]) + bytes([3 << 3 | 2, 2, 8, 1])
            + gzip.decompress(pprof_strings("", BIN_PATH, "alice-vm", "x")))
    assert mask(tmp_path, body, "profile") == b"\n#\nalice-vm\nx\n"


@pytest.mark.parametrize("body", [bytes([6 << 3 | 2, 9]) + b"abc",       # a field longer than the file
                                  bytes([6 << 3 | 2, 0x80]),               # a number cut off
                                  bytes([6 << 3 | 3])])                    # a wire type a profile has not
def test_a_profile_that_cannot_be_parsed_is_an_error(tmp_path, body):
    (tmp_path / "cpu.pprof").write_bytes(gzip.compress(body))
    res = sh('add_identity user word abcd; SCAN_DIR="$T/scan"; rc=0; privacy_scan "$T/cpu.pprof" || rc=$?; echo "rc=$rc"',
             T=tmp_path)
    assert res.stdout.splitlines() == [f"ERROR reading {tmp_path}/cpu.pprof", "rc=2"]


def test_mask_own_text_fails_on_a_missing_file(tmp_path):
    res = sh('rc=0; mask_own_text "$T/nosuch" > /dev/null 2>&1 || rc=$?; echo "rc=$rc"', T=tmp_path)
    assert res.stdout.strip() != "rc=0"
    found = sh('add_identity user word abcd; SCAN_DIR="$T/scan"; rc=0; privacy_scan "$T/nosuch" || rc=$?; echo "rc=$rc"',
               T=tmp_path)
    assert found.stdout.splitlines() == [f"ERROR reading {tmp_path}/nosuch", "rc=2"]


def test_identity_check_passes_on_own_paths_with_a_vm_named_scrape_bench(tmp_path):
    # A test binary (NUL bytes) and machine files; the binary names its own
    # path, as an unstripped binary may.
    (tmp_path / "cache.test").write_bytes(b"\x7fELF\x00" + BIN_PATH.encode() + b"\x00go1.22.6\x00")
    (tmp_path / "machine.txt").write_text("machine: Intel(R) Xeon(R) CPU @ 2.60GHz\n")
    script = ('load_identity() { ID_KIND=(host instance-name); ID_MODE=(word word); '
              'ID_VALUE=(scrape-bench scrape-bench); IDS_LOADED=1; }\n'
              'rc=0; (identity_check "$T/cache.test" "$T/machine.txt") || rc=$?; echo "rc=$rc"\n')
    res = sh(script, T=tmp_path)
    assert res.stdout.splitlines()[-1] == "rc=0", res.stderr
    assert "identity check: ok (2 files; skipped: none; masked first: /opt/scrape-bench and every path under it;" \
        in res.stdout


def test_finish_with_a_vm_named_scrape_bench_is_ok_and_packs_the_files_unchanged(tmp_path):
    # The whole finish step, with RF ending in /opt/scrape-bench (a temporary
    # copy of the real layout): result files and a profile name the run's own
    # paths, bundle/SHA256SUMS names run-scrape-bench.sh. The run is ok, and
    # the archive holds the files exactly as written: the masking works on a
    # copy only.
    rf_rel = "opt/scrape-bench"
    run = tmp_path / rf_rel / "runs" / f"{STAMP}-m1"
    bin_path = f"{run}/work/bin/cache-1d3b1b00.test"
    cpu = pprof_strings("samples", bin_path, "abc/def")
    meta = f"measurement: M1\nlog: {run}/work/build-1d3b1b00.log\n".encode()
    sums = ("c" * 64 + "  bench/run-scrape-bench.sh\n").encode()
    setup = ('mkdir -p "$STAGE/m1-1d3b1b00" "$STAGE/bundle"\n'
             'cp "$T/cpu.pprof" "$T/meta.txt" "$STAGE/m1-1d3b1b00/"\n'
             'cp "$T/SHA256SUMS" "$STAGE/bundle/SHA256SUMS"\n'
             'echo "Look at $RF/runs/latest/console.log" >> "$RUN/console.log"\n')
    (tmp_path / "cpu.pprof").write_bytes(cpu)
    (tmp_path / "meta.txt").write_bytes(meta)
    (tmp_path / "SHA256SUMS").write_bytes(sums)
    res, rf, _ = run_finish(tmp_path, setup, 0, "done", rf_rel=rf_rel, ids=VM_IDS)
    assert res.returncode == 0, res.stderr
    name = f"rf-scrape-m1-{STAMP}.tar.gz"
    assert archives(rf) == [name]
    files = check_sums(rf / "out" / name)
    status = files["rf-scrape-result/STATUS"].decode()
    assert "status: ok\n" in status
    assert "privacy: ok\n" in status
    assert "console privacy: ok\n" in status
    assert f"privacy masked before the search (this run's own names): {rf} and every path under it; " \
           "bench/run-scrape-bench.sh " in status
    assert files["rf-scrape-result/m1-1d3b1b00/cpu.pprof"] == cpu
    assert files["rf-scrape-result/m1-1d3b1b00/meta.txt"] == meta
    assert files["rf-scrape-result/bundle/SHA256SUMS"] == sums
    assert not (run / "scan").exists()


def test_finish_with_a_vm_named_scrape_bench_still_fails_on_its_name_in_a_result(tmp_path):
    setup = ('mkdir -p "$STAGE/m1-1d3b1b00"\n'
             'echo "hostname scrape-bench" > "$STAGE/m1-1d3b1b00/meta.txt"\n')
    res, rf, _ = run_finish(tmp_path, setup, 0, "done", rf_rel="opt/scrape-bench", ids=VM_IDS)
    assert res.returncode == 0, res.stderr
    name = f"rf-scrape-m1-{STAMP}-FAILED.tar.gz"
    assert archives(rf) == [name]
    status = check_sums(rf / "out" / name)["rf-scrape-result/STATUS"].decode()
    assert "privacy: FOUND host in m1-1d3b1b00/meta.txt\nprivacy: FOUND instance-name in m1-1d3b1b00/meta.txt\n" \
        in status


# ------------------------------------------------------------- status


def status_of(tmp_path, setup=""):
    script = 'RF="$T/rf"\n' + setup + '\nstatus\n'
    return sh(script, T=tmp_path)


def fake_run(tmp_path, pid, status_text=None, archive=None, kind="m1"):
    rf = tmp_path / "rf"
    run = rf / "runs" / f"{STAMP}-{kind}"
    stage = run / "rf-scrape-result"
    stage.mkdir(parents=True)
    (rf / "out").mkdir()
    (rf / "runs" / "latest").symlink_to(run)
    (run / "pid").write_text(f"{pid}\n")
    (stage / "steps.txt").write_text("2026-12-09T00:00:00Z lock\n2026-12-09T00:01:00Z install-go\n")
    if status_text is not None:
        (stage / "STATUS").write_text(status_text)
    if archive is not None:
        (rf / "out" / archive).write_bytes(b"")
    return rf


def dead_pid():
    p = subprocess.Popen(["true"])
    p.wait()
    return p.pid


def test_status_with_no_run(tmp_path):
    assert status_of(tmp_path).stdout.strip() == "no run yet"


def test_status_running(tmp_path):
    fake = tmp_path / "fake" / "bootstrap.sh"
    fake.parent.mkdir()
    fake.write_text("sleep 30\n")
    proc = subprocess.Popen(["bash", str(fake)])
    try:
        time.sleep(0.2)
        fake_run(tmp_path, proc.pid)
        res = status_of(tmp_path)
        assert res.stdout.strip() == f"running: step install-go, started {STAMP}-m1", res.stderr
    finally:
        proc.kill()
        proc.wait()


def test_status_finished_ok(tmp_path):
    name = f"rf-scrape-m1-{STAMP}.tar.gz"
    rf = fake_run(tmp_path, dead_pid(),
                  f"status: ok\nstep: done\nexit: 0 (done)\nprivacy: ok\narchive: {name}\n", name)
    out = status_of(tmp_path).stdout
    assert out.startswith(f"finished ok: {rf}/out/{name}\n")
    assert f"gcloud compute scp scrape-bench:{rf}/out/{name} runs/ --zone=us-central1-a" in out
    assert "  gcloud compute instances stop scrape-bench --zone=us-central1-a" in out
    assert "  gcloud compute instances delete scrape-bench --zone=us-central1-a" in out


def test_status_failed(tmp_path):
    name = f"rf-scrape-m1-{STAMP}-FAILED.tar.gz"
    rf = fake_run(tmp_path, dead_pid(),
                  "status: failed\nstep: check-machine\nexit: 2 (a precondition or input check failed)\n"
                  f"reason: 8 CPUs online, not 4\nprivacy: ok\narchive: {name}\n", name)
    out = status_of(tmp_path).stdout
    assert out.startswith(
        f"FAILED at check-machine (exit 2, a precondition or input check failed): {rf}/out/{name}\n")
    assert "reason: 8 CPUs online, not 4" in out
    assert "scrapeimport" not in out


@pytest.mark.parametrize("pid", ["dead", "not ours"])
def test_status_died(tmp_path, pid):
    # A live pid that is not a bootstrap.sh process (a reused pid) is "died" too.
    fake_run(tmp_path, dead_pid() if pid == "dead" else os.getpid())
    out = status_of(tmp_path).stdout
    assert out.startswith("DIED: the process is gone and no STATUS was written")
    assert "Last step: install-go." in out


def test_main_rejects_an_unknown_argument():
    res = subprocess.run(["bash", str(BOOT), "bogus"], capture_output=True, text=True)
    assert res.returncode == 2
    assert "usage" in res.stderr


# ------------------------------------------------------------- common.sh


def fake_pgrep(counts=None, log=None):
    """The body of a pgrep stand-in that behaves like procps-ng 4.0.2's
    `pgrep -c` (src/pgrep.c): it prints the count and exits 1 when the count
    is 0 (main), and, like the real one (end of select_procs), prints a
    warning on stderr when a name search (no -f) found nothing and its
    pattern is longer than 15 characters. `counts` maps a pattern to its
    count; other patterns count 0. If `log` is given, each call's arguments
    are appended to it, one line per call."""
    cases = "".join(f"    '{p}') n={n} ;;\n" for p, n in (counts or {}).items())
    return ("local full=0 pat n=0\n"
            + (f'echo "$*" >> "{log}"\n' if log else "")
            + 'if [ "$1" = -c ]; then shift; fi\n'
            + 'if [ "$1" = -f ]; then full=1; fi\n'
            + 'pat="${!#}"\n'
            + 'case "$pat" in\n' + cases + "esac\n"
            + 'if [ "$n" = 0 ] && [ "$full" = 0 ] && [ "${#pat}" -gt 15 ]; then\n'
            + "  echo 'pgrep: pattern that searches for process name longer than 15"
            + " characters will result in zero matches' >&2\n"
            + "fi\n"
            + 'echo "$n"\n'
            + '[ "$n" != 0 ]')


def common(script, loadavg, tmp_path, pgrep=None, os_name="Linux"):
    f = tmp_path / "loadavg"
    if loadavg is not None:
        f.write_text(loadavg)
    if pgrep is None:
        pgrep = fake_pgrep()
    prelude = ('set -euo pipefail\nsource "$COMMON"\n'
               f'uname() {{ echo {os_name}; }}\npgrep() {{ {pgrep}; }}\n')
    env = {**os.environ, "COMMON": str(COMMON), "RF_LOADAVG": str(f), "RF_POLL_S": "0"}
    start = time.monotonic()
    res = subprocess.run(["bash", "-c", prelude + script], env=env,
                         capture_output=True, text=True, timeout=30)
    return res, time.monotonic() - start


WAIT = 'rc=0; out="$(rf_wait_idle 1)" || rc=$?; echo "rc=$rc"; echo "$out"'

# The patterns that rf_apt_count passes to pgrep, in order.
NAME_PATTERNS = ["apt", "apt-get", "dpkg", "apt.systemd.dai"]
CMDLINE_PATTERN = "/unattended-upgrade( |$)"


def test_fake_pgrep_warns_like_the_real_one_on_a_long_name_pattern(tmp_path):
    # The stand-in must catch the old one-call pattern (34 characters).
    res, _ = common(r"pgrep -c -x 'apt|apt-get|dpkg|apt\.systemd\.dai' || true", None, tmp_path)
    assert res.stdout == "0\n"
    assert "longer than 15 characters" in res.stderr
    res, _ = common(f"pgrep -c -f '{CMDLINE_PATTERN}' || true", None, tmp_path)
    assert res.stdout == "0\n" and res.stderr == ""


def test_rf_state_line(tmp_path):
    pgrep = fake_pgrep({"apt": 1, "dpkg": 1, CMDLINE_PATTERN: 1})
    res, _ = common("rf_state", "0.10 0.20 0.30 1/100 1234\n", tmp_path, pgrep=pgrep)
    assert res.returncode == 0, res.stderr
    assert res.stderr == ""
    assert re.fullmatch(
        r"\d\d:\d\d:\d\dZ, load 0.10 0.20 0.30, steal_ticks (\d+|n/a), apt/dpkg processes 3\n",
        res.stdout)


def test_rf_apt_count_adds_the_five_counts_and_passes_the_patterns(tmp_path):
    # Powers of two, so that the sum shows that each count was added once.
    log = tmp_path / "pgrep.log"
    counts = {"apt": 1, "apt-get": 2, "dpkg": 4, "apt.systemd.dai": 8, CMDLINE_PATTERN: 16}
    res, _ = common("rf_apt_count", None, tmp_path, pgrep=fake_pgrep(counts, log))
    assert res.stdout == "31\n", res.stderr
    assert res.stderr == ""
    assert log.read_text().splitlines() == (
        [f"-c -x {p}" for p in NAME_PATTERNS] + [f"-c -f {CMDLINE_PATTERN}"])


def test_rf_apt_count_prints_no_pgrep_warning_when_nothing_runs(tmp_path):
    # The case of every check on an idle machine. With one alternation of the
    # four names, pgrep printed its 15-character warning here.
    res, _ = common("rf_apt_count", None, tmp_path)
    assert res.stdout == "0\n"
    assert res.stderr == ""


@pytest.mark.parametrize("failing", ["apt", "apt.systemd.dai", CMDLINE_PATTERN])
def test_rf_apt_count_fails_if_any_pgrep_fails(tmp_path, failing):
    pgrep = f'if [ "${{!#}}" = \'{failing}\' ]; then return 3; fi; echo 0; return 1'
    res, _ = common('rc=0; rf_apt_count || rc=$?; echo "rc=$rc"', None, tmp_path, pgrep=pgrep)
    assert res.stdout.splitlines()[-1] == "rc=1"
    assert "pgrep failed (exit 3)" in res.stderr


def matches(regex, lines, whole):
    """The lines that grep -E (the same POSIX extended regular expressions
    that pgrep uses) matches, as a whole line if `whole`."""
    r = subprocess.run(["grep", "-E", *(["-x"] if whole else []), "-e", regex],
                       input="\n".join(lines) + "\n", capture_output=True, text=True)
    return r.stdout.splitlines()


def test_rf_apt_count_patterns_count_package_work_but_not_the_idle_shutdown_helper():
    # pgrep warns about a name pattern longer than 15 characters.
    assert all(len(p) <= 15 for p in NAME_PATTERNS)
    # Process names as the kernel keeps them (at most 15 characters).
    names = ["apt", "apt-get", "dpkg", "apt.systemd.dai", "unattended-upgr", "aptd", "apt-config",
             "http", "bash"]
    assert [matches(p, names, whole=True) for p in NAME_PATTERNS] == [
        ["apt"], ["apt-get"], ["dpkg"], ["apt.systemd.dai"]]
    # Command lines as pgrep -f sees them (arguments joined by spaces).
    cmdlines = [
        "/usr/bin/python3 /usr/bin/unattended-upgrade",
        "/usr/bin/python3 /usr/bin/unattended-upgrade -d",
        "/usr/bin/python3 /usr/share/unattended-upgrades/unattended-upgrade-shutdown --wait-for-signal",
        "bash bench/run-scrape-bench.sh",
    ]
    assert matches(CMDLINE_PATTERN, cmdlines, whole=False) == cmdlines[:2]


def procps_pgrep():
    """True if this machine has Linux and procps-ng's pgrep (not on macOS)."""
    if not os.uname().sysname == "Linux" or shutil.which("pgrep") is None:
        return False
    r = subprocess.run(["pgrep", "-V"], capture_output=True, text=True)
    return "procps" in r.stdout


# Started in a new session; counts only the processes of that session (pgrep
# -s 0), so that package work elsewhere on the test machine changes nothing.
# Copies of bash stand in for the programs: the kernel names a process after
# the file it runs, cut to 15 characters. Not copies of sleep: on Ubuntu 26.04
# sleep is one name of a multi-call program, which exits at once under a name
# it does not know. Each copy reads, with no child process, from a pipe that
# only the driver can write to, so it ends when the driver ends, however that
# happens.
REAL_PGREP_DRIVER = r"""
set -euo pipefail
source "$COMMON"
pgrep() { command pgrep -s 0 "$@"; }
PIDS=() NAMES=()
mkfifo "$D/hold"
exec 3<>"$D/hold"
trap 'exec 3>&-; wait' EXIT
start() { "$D/$1" -c 'read -r _' <"$D/hold" 3>&- & PIDS+=("$!"); NAMES+=("${1##*/}"); }
# Waits until each started process runs its program, not the forked shell;
# stops the driver if one does not run under its name.
running() {
  local i comm
  for i in "${!PIDS[@]}"; do
    while comm="$(cat "/proc/${PIDS[i]}/comm")" && [ "$comm" = bash ]; do sleep 0.05; done
    [ "$comm" = "${NAMES[i]:0:15}" ] || { echo "stand-in ${NAMES[i]} is not running" >&2; exit 1; }
  done
}
# Checked before and after: a count of 0 must not come from stand-ins that are gone.
count() { running; echo "$1 $(rf_apt_count)"; running; }
count none
start bin/aptd; start bin/apt-config; start share/unattended-upgrade-shutdown
count decoys
start bin/unattended-upgrade
count unattended-upgrade
start bin/apt; start bin/apt-get; start bin/dpkg; start bin/apt.systemd.daily
count all
"""


@pytest.mark.skipif(not procps_pgrep(), reason="needs Linux and procps-ng's pgrep")
def test_rf_apt_count_with_the_real_pgrep(tmp_path):
    d = tmp_path / "fake"
    bash = shutil.which("bash")
    for rel in ["bin/aptd", "bin/apt-config", "share/unattended-upgrade-shutdown",
                "bin/unattended-upgrade", "bin/apt", "bin/apt-get", "bin/dpkg",
                "bin/apt.systemd.daily"]:
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(bash, d / rel)
    driver = tmp_path / "driver.sh"
    driver.write_text(REAL_PGREP_DRIVER)
    env = {**os.environ, "COMMON": str(COMMON), "D": str(d)}
    res = subprocess.run(["bash", str(driver)], env=env, capture_output=True, text=True,
                         timeout=60, start_new_session=True)
    assert res.returncode == 0, res.stderr
    assert res.stdout.splitlines() == ["none 0", "decoys 0", "unattended-upgrade 1", "all 5"]
    assert res.stderr == ""


def test_rf_state_on_macos_and_without_a_trailing_newline(tmp_path):
    res, _ = common("rf_state", None, tmp_path, os_name="Darwin")
    # The load file is missing; /proc/stat exists on Linux CI, so steal may be a number.
    assert ", load n/a, steal_ticks " in res.stdout
    assert res.stdout.endswith(", apt/dpkg processes n/a\n")
    res, _ = common("rf_load", "1.5 2.5 3.5 1/1 1", tmp_path)
    assert res.stdout == "1.5 2.5 3.5\n"


def test_rf_wait_idle_returns_at_once_when_idle(tmp_path):
    res, took = common(WAIT, "0.50 0.20 0.30 1/100 1234\n", tmp_path)
    assert res.stdout.splitlines()[0] == "rc=0", res.stderr
    assert res.stderr == ""
    assert took < 5


@pytest.mark.parametrize("load,pgrep", [("3.00 2.00 1.00 1/1 1\n", None),
                                        ("0.10 0.10 0.10 1/1 1\n", fake_pgrep({"dpkg": 1}))])
def test_rf_wait_idle_gives_up_when_not_idle(tmp_path, load, pgrep):
    res, took = common(WAIT, load, tmp_path, pgrep=pgrep)
    lines = res.stdout.splitlines()
    assert lines[0] == "rc=1", res.stderr
    assert lines[1].startswith("not idle: ") and ", load " in lines[1]
    assert took < 10


def test_rf_wait_idle_treats_a_failing_pgrep_as_an_error(tmp_path):
    res, _ = common(WAIT, "0.10 0.10 0.10 1/1 1\n", tmp_path, pgrep="return 3")
    assert res.stdout.splitlines()[0] == "rc=2"
    assert "not idle" not in res.stdout
    assert "pgrep failed" in res.stderr


def test_rf_wait_idle_never_calls_an_unreadable_load_idle(tmp_path):
    res, _ = common(WAIT, None, tmp_path)
    assert res.stdout.splitlines()[0] == "rc=1"


# ------------------------------------------------- apt units (stop_apt_units)


# A systemctl stand-in. Units named in $MISSING are not installed, units in
# $STUCK stay active after a stop, units in $FAILSTOP make "stop" exit 1.
# Every call is logged in $SCTL_LOG.
SYSTEMCTL = r'''
systemctl() {
  echo "systemctl $*" >> "$SCTL_LOG"
  local u="${!#}"
  case "$1" in
    show)
      case " $MISSING " in *" $u "*) echo not-found ;; *) echo loaded ;; esac ;;
    stop)
      case " $FAILSTOP " in *" $u "*) return 1 ;; esac ;;
    is-active)
      case " $STUCK " in *" $u "*) echo active; return 0 ;; esac
      echo inactive; return 3 ;;
  esac
}
sudo() { [ "$1" = -n ] && shift; "$@"; }
'''

UNITS = ["apt-daily.timer", "apt-daily-upgrade.timer", "apt-daily.service",
         "apt-daily-upgrade.service", "unattended-upgrades.service"]


def apt_units(tmp_path, setup="", missing="", stuck="", failstop=""):
    log = tmp_path / "systemctl.log"
    log.write_text("")
    script = SYSTEMCTL + setup + '\nstop_apt_units\necho "APT_STOP=$APT_STOP"\n'
    res = sh(script, SCTL_LOG=log, MISSING=missing, STUCK=stuck, FAILSTOP=failstop)
    return res, log.read_text().splitlines()


def test_stop_apt_units_stops_each_unit_in_order_and_records_it(tmp_path):
    res, calls = apt_units(tmp_path)
    assert res.returncode == 0, res.stderr
    assert [c for c in calls if c.startswith("systemctl stop ")] == [f"systemctl stop {u}" for u in UNITS]
    parts = "; ".join(f"{u} stop exit 0, now inactive" for u in UNITS)
    assert res.stdout.splitlines()[-1] == f"APT_STOP=stopped for this boot ({parts})"
    assert f"apt units: stopped for this boot ({parts})" in res.stdout


def test_stop_apt_units_skips_a_unit_that_is_not_installed(tmp_path):
    res, calls = apt_units(tmp_path, missing="unattended-upgrades.service apt-daily.service")
    assert res.returncode == 0, res.stderr
    assert "systemctl stop unattended-upgrades.service" not in calls
    assert "systemctl stop apt-daily.service" not in calls
    last = res.stdout.splitlines()[-1]
    assert last.startswith("APT_STOP=stopped for this boot (apt-daily.timer stop exit 0, now inactive; ")
    assert "; apt-daily.service not installed; " in last
    assert last.endswith("; unattended-upgrades.service not installed)")


def test_stop_apt_units_records_a_unit_that_is_still_running(tmp_path):
    res, _ = apt_units(tmp_path, stuck="apt-daily-upgrade.service", failstop="apt-daily-upgrade.service")
    assert res.returncode == 0, res.stderr  # recorded, not fatal
    last = res.stdout.splitlines()[-1]
    assert last.startswith("APT_STOP=NOT all stopped (")
    assert "apt-daily-upgrade.service stop exit 1, now active" in last


def test_stop_apt_units_without_passwordless_sudo_stops_nothing(tmp_path):
    res, calls = apt_units(tmp_path, setup="sudo() { return 1; }")
    assert res.returncode == 0, res.stderr
    assert not any(c.startswith("systemctl stop") for c in calls)
    assert res.stdout.splitlines()[-1] == "APT_STOP=not stopped (no passwordless sudo)"


# Everything check_gce reads is replaced: the metadata server, lscpu, the
# OS release and the memory (awk reads /proc/meminfo). Each test adds its own
# load_identity.
CHECK_GCE_STANDINS = r'''
md() {
  case "$1" in
    instance/machine-type) echo projects/1/machineTypes/n2-standard-8 ;;
    instance/zone) echo projects/1/zones/us-central1-a ;;
    instance/cpu-platform) echo "Intel Ice Lake" ;;
    instance/image) echo projects/debian-cloud/global/images/debian-12-x ;;
  esac
}
lscpu() { printf 'Model name: X
CPU family: 6
Model: 106
Stepping: 6
Thread(s) per core: 1
'; }
os_value() { echo "Debian GNU/Linux 12 (bookworm)"; }
nproc() { echo 4; }
awk() { echo 31.4; }
STAGE="$T/stage"; mkdir -p "$STAGE"
'''


def test_check_gce_writes_the_apt_line_into_machine_txt(tmp_path):
    script = CHECK_GCE_STANDINS + r'''
load_identity() { IDS_LOADED=1; }
APT_STOP="stopped for this boot (apt-daily.timer stop exit 0, now inactive)"
check_gce > /dev/null
cat "$STAGE/machine.txt"
'''
    res = sh(script, T=tmp_path)
    assert res.returncode == 0, res.stderr
    lines = res.stdout.splitlines()
    assert [ln.split(": ", 1)[0] for ln in lines] == ["machine", "os", "kernel", "gce", "apt units"]
    assert lines[-1] == "apt units: stopped for this boot (apt-daily.timer stop exit 0, now inactive)"


def test_the_child_stops_the_apt_units_right_after_check_machine(tmp_path, bundle_dir):
    # check_machine passes (replaced), the units are stopped with the
    # stand-ins, and install_packages stops the run, so the steps are known.
    run = tmp_path / "rf" / "runs" / f"{STAMP}-m1"
    run.mkdir(parents=True)
    shutil.copytree(bundle_dir, run / "bundle")
    log = tmp_path / "systemctl.log"
    script = (SYSTEMCTL + 'flock() { return 0; }\ncheck_machine() { :; }\n'
              'install_packages() { stop 2 "stopped here by the test"; }\nRF="$T/rf"\n'
              'rc=0; (run_child m1 "$R") > "$R/console.log" 2>&1 || rc=$?\necho "rc=$rc"\n')
    res = sh(script, T=tmp_path, R=run, SCTL_LOG=log, MISSING="", STUCK="", FAILSTOP="")
    assert res.stdout.strip() == "rc=2", res.stderr
    files = check_sums(tmp_path / "rf" / "out" / f"rf-scrape-m1-{STAMP}-FAILED.tar.gz")
    steps = [ln.split(" ", 1)[1] for ln in files["rf-scrape-result/steps.txt"].decode().splitlines()]
    assert steps == ["lock", "check-bundle", "check-machine", "stop-apt-units", "install-packages"]
    assert "apt units: stopped for this boot (" in files["rf-scrape-result/console.log"].decode()


# ------------------------------------- the run step's contract with the runners

RUNNERS = {"m1": ROOT / "bench" / "run-scrape-bench.sh", "m2": ROOT / "bench" / "scrape" / "run-scrape-loop.sh"}


def required_by(runner: Path) -> set[str]:
    """The variables a runner stops without: its `for v in ...; do [ -n
    "${!v:-}" ] ...` line, plus MACHINE_FILE and LSCPU_FILE, which both
    runners need outside a smoke."""
    line = next(l for l in runner.read_text().splitlines() if l.startswith("for v in AIBRIX "))
    names = set(line.split(" in ", 1)[1].split(";", 1)[0].split())
    return names | {"MACHINE_FILE", "LSCPU_FILE"}


@pytest.mark.parametrize("m,payload", [("m1", ""), ("m1", PAYLOAD), ("m2", "")])
def test_the_run_step_passes_every_input_the_runner_needs(tmp_path, m, payload):
    # A stand-in runner at the runner's bundle path prints its environment.
    b = tmp_path / "bundle"
    fake = b / RUNNERS[m].relative_to(ROOT)
    fake.parent.mkdir(parents=True)
    fake.write_text("env | sort\n")
    script = ('M="$MEAS"; B="$BDIR"; RF="$RFDIR"; RUN="$RF/run"; STAGE="$RUN/rf-scrape-result"; '
              'HARNESS_COMMIT=abc; PAYLOAD="$PL"; COMMITS="c1 c2"; run_measurement')
    r = sh(script, MEAS=m, BDIR=b, RFDIR=tmp_path / "rf", PL=payload)
    assert r.returncode == 0, r.stderr
    env = dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)
    for name in required_by(RUNNERS[m]) | {"PAYLOAD", "PAYLOAD_NAME", "RF_COMMON", "IDENTITY_CHECK"}:
        assert name in env, name
    for name in required_by(RUNNERS[m]) - {"PAYLOAD", "PAYLOAD_NAME"}:
        assert env[name], name
    assert env["COMMITS"] == "c1 c2" and env["HARNESS_COMMIT"] == "abc"
    assert env["OUT_PARENT"] == str(tmp_path / "rf" / "run" / "rf-scrape-result")
    assert env["WORK"] == str(tmp_path / "rf" / "run" / "work")
    assert env["RF_COMMON"] == f"{b}/bench/vm/common.sh"
    assert env["IDENTITY_CHECK"] == f"{b}/bench/vm/bootstrap.sh"
    # The payload reaches the runner as a file in the bundle and by its repository path.
    assert env["PAYLOAD_NAME"] == payload
    assert env["PAYLOAD"] == (f"{b}/{payload}" if payload else "")


# ------------------------------------------------ the session on the machine

# Stand-ins for the two runners, committed in the test repository and bundled
# by the real maker. Each logs one line (its step, its inputs) into $STEP_LOG,
# creates its work directory and its run directory as the real runner does,
# and exits 1 if $FAIL_AT names its step.
STANDIN_M1 = r'''label="m1-$(basename "$PAYLOAD_NAME" .txt)"
echo "$label commits=$COMMITS payload=$PAYLOAD_NAME work=$WORK encoding=${M2_ENGINE_ENCODING:-unset}" >> "$STEP_LOG"
[ "$FAIL_AT" != "$label" ] || exit 1
[ -f "$PAYLOAD" ] && [ ! -e "$WORK" ] || exit 9
mkdir -p "$WORK" "$OUT_PARENT/m1-${COMMITS:0:8}-$(basename "$PAYLOAD_NAME" .txt)"
echo "measurement: M1" > "$OUT_PARENT/m1-${COMMITS:0:8}-$(basename "$PAYLOAD_NAME" .txt)/meta.txt"
'''
STANDIN_M2 = r'''label=m2-sample; suffix=""
if [ -n "$PAYLOAD_NAME" ]; then label="m2-$(basename "$PAYLOAD_NAME" .txt)"; suffix="-$(basename "$PAYLOAD_NAME" .txt)"; fi
echo "$label commits=$COMMITS payload=$PAYLOAD_NAME work=$WORK encoding=${M2_ENGINE_ENCODING:-unset}" >> "$STEP_LOG"
[ "$FAIL_AT" != "$label" ] || exit 1
[ -z "$PAYLOAD" ] || [ -f "$PAYLOAD" ] || exit 9
mkdir -p "$WORK/m2" "$OUT_PARENT/m2-${COMMITS:0:8}$suffix"
echo "measurement: M2" > "$OUT_PARENT/m2-${COMMITS:0:8}$suffix/meta.txt"
'''
MAIN = "20865462417ca930ba112fea19ce46ed590b743e"
SESSION_STEPS = ["lock", "check-bundle", "check-machine", "stop-apt-units", "install-packages", "check-gce",
                 "install-go", "go-env", "fetch-aibrix"]
SESSION_RUN = f"{STAMP}-session"
SESSION_ARCHIVE = f"rf-scrape-session-payload-load-{STAMP}"

# The machine's steps that need a real VM, replaced: the checks pass, nothing
# is installed, the identity strings are a made-up user, and git (the fetch)
# only answers rev-parse with the commit it was asked for.
VM_STANDINS = r'''
flock() { return 0; }
check_machine() { :; }
stop_apt_units() { :; }
install_packages() { :; }
load_identity() { ID_KIND=(user); ID_MODE=(word); ID_VALUE=(zqxuser); IDS_LOADED=1; }
check_gce() { load_identity; }
install_go() { :; }
go_env() { :; }
git() { case "$*" in *rev-parse*) local a="${!#}"; echo "${a%%^*}" ;; esac; }
'''


@pytest.fixture
def session_bundle(repo, tmp_path):
    """A session bundle with the stand-in runners, made by the real maker
    and extracted, as the machine sees the upload."""
    r, env = repo
    (r / "bench/run-scrape-bench.sh").write_text(STANDIN_M1)
    (r / "bench/scrape/run-scrape-loop.sh").write_text(STANDIN_M2)
    git(r, "commit", "-q", "-a", "-m", "stand-in runners", env=env)
    res = make(repo, "session", PAYLOAD, "--m2-encoding", "plain")
    assert res.returncode == 0, res.stderr
    with tarfile.open(r / SESSION_BUNDLE) as t:
        t.extractall(tmp_path / "up", filter="data")
    return tmp_path / "up" / PREFIX


def run_session(tmp_path, bundle, setup="", **env):
    """run_child session on a copy of the bundle, as `start` leaves it.
    Returns (result, run dir, step log lines)."""
    run = tmp_path / "rf" / "runs" / SESSION_RUN
    run.mkdir(parents=True)
    shutil.copytree(bundle, run / "bundle")
    log = tmp_path / "steps.log"
    log.write_text("")
    script = (VM_STANDINS + setup + '\nRF="$T/rf"\n'
              'rc=0; (run_child session "$R") > "$R/console.log" 2>&1 || rc=$?\necho "rc=$rc"\n')
    res = sh(script, T=tmp_path, R=run, STEP_LOG=log, **{"FAIL_AT": "", **env})
    return res, run, log.read_text().splitlines()


def test_the_session_runs_its_steps_in_order_and_packs_one_archive(tmp_path, session_bundle):
    res, run, log = run_session(tmp_path, session_bundle)
    assert res.stdout.strip() == "rc=0", res.stderr + (run / "console.log").read_text()
    # One runner call per step, in BUNDLE's order, each with its own work
    # directory; the commits once for all; the encoding for the M2 steps only.
    assert log == [
        f"m1-payload-load commits={MAIN} payload={PAYLOAD} work={run}/work-1 encoding=unset",
        f"m2-sample commits={MAIN} payload= work={run}/work-2 encoding=plain",
        f"m2-payload-load commits={MAIN} payload={PAYLOAD} work={run}/work-3 encoding=plain",
    ]
    name = f"{SESSION_ARCHIVE}.tar.gz"
    assert archives(tmp_path / "rf") == [name]
    files = check_sums(tmp_path / "rf" / "out" / name)
    steps = [ln.split(" ", 1)[1] for ln in files["rf-scrape-result/steps.txt"].decode().splitlines()]
    assert steps == SESSION_STEPS + ["run-1-m1-payload-load", "run-2-m2-sample", "run-3-m2-payload-load", "done"]
    # Each step's run directory, side by side in the one archive.
    for d in ("m1-20865462-payload-load", "m2-20865462", "m2-20865462-payload-load"):
        assert f"rf-scrape-result/{d}/meta.txt" in files
    status = files["rf-scrape-result/STATUS"].decode()
    for line in ("status: ok", "measurement: session", f"payload: {PAYLOAD}", "step: done", "exit: 0 (done)",
                 "m2 encoding: plain", "step 1: m1-payload-load ok", "step 2: m2-sample ok",
                 "step 3: m2-payload-load ok", "failed step: none", "not run: none", "privacy: ok"):
        assert line in status.splitlines(), line
    console = (run / "console.log").read_text()
    assert "session of 3 steps, one after another" in console
    assert "step 2 of 3: M2 on upstream's sample, engine encoding plain, into m2-20865462:" in console
    assert f"finished ok: {tmp_path}/rf/out/{name}" in console
    assert "  step 3: m2-payload-load ok" in console


def test_a_failed_session_step_stops_the_steps_after_it(tmp_path, session_bundle):
    res, run, log = run_session(tmp_path, session_bundle, FAIL_AT="m2-sample")
    assert res.stdout.strip() == "rc=1", res.stderr
    assert [ln.split(" ", 1)[0] for ln in log] == ["m1-payload-load", "m2-sample"]  # step 3 never started
    name = f"{SESSION_ARCHIVE}-FAILED.tar.gz"
    assert archives(tmp_path / "rf") == [name]
    files = check_sums(tmp_path / "rf" / "out" / name)
    steps = files["rf-scrape-result/steps.txt"].decode()
    assert steps.splitlines()[-1].endswith(" run-2-m2-sample") and "run-3" not in steps
    status = files["rf-scrape-result/STATUS"].decode().splitlines()
    for line in ("status: failed", "step: run-2-m2-sample", "exit: 1 (other failure)",
                 "reason: step 2 of 3 (m2-sample) failed with exit 1; the steps after it did not run",
                 "step 1: m1-payload-load ok", "step 2: m2-sample FAILED", "step 3: m2-payload-load not run",
                 "failed step: 2 m2-sample", "not run: 3 m2-payload-load"):
        assert line in status, line
    console = (run / "console.log").read_text()
    assert f"FAILED at run-2-m2-sample (exit 1, other failure): {tmp_path}/rf/out/{name}" in console
    assert "  failed step: 2 m2-sample\n  not run: 3 m2-payload-load\n" in console
    assert "scrapeimport" not in console


def test_a_session_that_fails_in_the_setup_runs_no_step(tmp_path, session_bundle):
    res, _, log = run_session(tmp_path, session_bundle, setup='check_machine() { stop 2 "5 CPUs online, not 4"; }')
    assert res.stdout.strip() == "rc=2", res.stderr
    assert log == []
    files = check_sums(tmp_path / "rf" / "out" / f"{SESSION_ARCHIVE}-FAILED.tar.gz")
    status = files["rf-scrape-result/STATUS"].decode().splitlines()
    for line in ("step: check-machine", "step 1: m1-payload-load not run", "step 3: m2-payload-load not run",
                 "failed step: setup (check-machine)",
                 "not run: 1 m1-payload-load, 2 m2-sample, 3 m2-payload-load"):
        assert line in status, line


@pytest.mark.parametrize("steps,encoding,message", [
    (["m1 none"], "gzip", "unknown step: m1 none"),
    (["m3 none"], "gzip", "unknown step: m3 none"),
    ([f"m2 {PAYLOAD}x"], "gzip", f"unknown step: m2 {PAYLOAD}x"),
    (["m2 none", "m2 none"], "gzip", "a step twice: m2 none"),
    (["m2 none"], "", "no 'm2 encoding: gzip' or 'm2 encoding: plain' line"),
    ([], "gzip", "lists no steps"),
], ids=["m1 on the sample", "unknown measurement", "another payload", "twice", "no encoding", "no steps"])
def test_check_session_steps_refuses_a_list_it_cannot_run(tmp_path, steps, encoding, message):
    b = tmp_path / "b"
    b.mkdir()
    (b / "BUNDLE").write_text("".join(f"step: {s}\n" for s in steps))
    res = sh(f'B="$T/b"; PAYLOAD={PAYLOAD}; M2_ENCODING="{encoding}"\n'
             'rc=0; (check_session_steps) || rc=$?; echo "rc=$rc"', T=tmp_path)
    assert res.stdout.strip() == "rc=2"
    assert message in res.stderr


def test_check_session_steps_accepts_the_known_steps(tmp_path):
    b = tmp_path / "b"
    b.mkdir()
    (b / "BUNDLE").write_text(f"step: m1 {PAYLOAD}\nstep: m2 none\nstep: m2 {PAYLOAD}\n")
    res = sh(f'B="$T/b"; PAYLOAD={PAYLOAD}; M2_ENCODING=plain\ncheck_session_steps\n'
             'printf "%s\\n" "${STEPS[@]}"', T=tmp_path)
    assert res.returncode == 0, res.stderr
    assert res.stdout.splitlines() == [f"m1 {PAYLOAD}", "m2 none", f"m2 {PAYLOAD}"]


def test_status_of_a_running_session_shows_the_step_that_runs(tmp_path):
    fake = tmp_path / "fake" / "bootstrap.sh"
    fake.parent.mkdir()
    fake.write_text("sleep 30\n")
    proc = subprocess.Popen(["bash", str(fake)])
    try:
        time.sleep(0.2)
        rf = fake_run(tmp_path, proc.pid, kind="session")
        run = rf / "runs" / SESSION_RUN
        (run / "bundle").mkdir()
        (run / "bundle" / "BUNDLE").write_text(
            f"bundle: rf-scrape\nmeasurements: session\npayload: {PAYLOAD}\nm2 encoding: gzip\n"
            f"step: m1 {PAYLOAD}\nstep: m2 none\nstep: m2 {PAYLOAD}\n")
        with open(run / "rf-scrape-result" / "steps.txt", "a") as f:
            f.write("2026-12-09T00:10:00Z run-1-m1-payload-load\n2026-12-09T00:16:00Z run-2-m2-sample\n")
        lines = status_of(tmp_path).stdout.splitlines()
        assert lines[0] == f"running: step run-2-m2-sample, started {SESSION_RUN}"
        assert lines[1].startswith("  setup (done): machine checks")
        assert lines[2].startswith("  step 1 of 3 (done): M1 on the captured payload payload-load")
        assert lines[3].startswith("  step 2 of 3 (RUNNING NOW): M2 on upstream's sample, engine encoding gzip, "
                                   "into m2-20865462: about 2 min of build and 22 min of cases")
        assert lines[4].startswith("  step 3 of 3 (not started): M2 on the captured payload payload-load")
        assert lines[5].startswith("  whole session: about 55 min")
        # Before the first step, the setup is what runs.
        with open(run / "rf-scrape-result" / "steps.txt", "w") as f:
            f.write("2026-12-09T00:00:00Z install-go\n")
        lines = status_of(tmp_path).stdout.splitlines()
        assert lines[0] == f"running: step install-go, started {SESSION_RUN}"
        assert lines[1].startswith("  setup (running now):")
        assert lines[2].startswith("  step 1 of 3 (not started):")
    finally:
        proc.kill()
        proc.wait()


def test_mask_own_text_masks_a_sessions_own_names(tmp_path):
    binary = f"/opt/scrape-bench/runs/{SESSION_RUN}/work-2/m2/bin/cache.test"
    data = b"\x00" + binary.encode() + b"2S\x00/opt/scrape-bench/runs/x/work-2/m2/bin/cache.test\x00"
    assert mask(tmp_path, data) == b"\x00#2S\x00#/runs/x/work-2/m2/bin/cache.test\x00"
    text = (f"{SESSION_ARCHIVE}.tar.gz {SESSION_ARCHIVE}-FAILED.tar.gz rf-scrape-bundle-session.tar.gz "
            f"rf-scrape-sessions-{STAMP}.tar.gz\n")
    assert mask(tmp_path, text.encode()).decode() == f"# # # rf-scrape-sessions-{STAMP}.tar.gz\n"


def test_session_encoding_defaults_to_plain(repo):
    # Amendment E5: a session's M2 steps use plain unless told otherwise.
    res = make(repo, "session", PAYLOAD)
    assert res.returncode == 0, res.stderr
    assert "m2 encoding: plain" in res.stdout


# ------------------------------------------------------------------- M3 (5.18)
#
# bench/scrape/run-route-loop.sh is sourced for its helpers (its main runs only
# when it is executed), and run on fabricated inputs that it must refuse
# before it makes anything. Nothing here starts systemd, sudo, Redis or Go:
# those run only on the VM and in the laptop container's smoke.

RUNNER_M3 = ROOT / "bench" / "scrape" / "run-route-loop.sh"
M3_FILES = [
    "bench/vm/bootstrap.sh",
    "bench/vm/common.sh",
    "bench/scrape/run-route-loop.sh",
    "bench/scrape/routeloop_test.go",
    "bench/scrape/routesender/main.go",
    "bench/scrape/routesender/clock_linux.go",
    "bench/scrape/routesender/clock_other.go",
    "bench/scrape/routesender/main_test.go",
    "bench/scrape/routeengine/main.go",
    "bench/scrape/routeengine/main_test.go",
    "bench/scrape/route-order.txt",
]
VERDICT = "harness/routeloop.py"
# I10 of the code design: raw-runner.jsonl's keys, in order.
I10_RUNNER_FIELDS = [
    "window", "arm", "t0_real_ns", "k1_done_rel_ns",
    "a_start_rel_ns", "a_end_rel_ns", "b_start_rel_ns", "b_end_rel_ns",
    "band_a_ok", "band_b_ok",
    "mem_a_rel_ns", "dirty_kb_a", "writeback_kb_a",
    "mem_b_rel_ns", "dirty_kb_b", "writeback_kb_b",
    "scope_usage_usec", "scope_nr_periods", "scope_nr_throttled", "scope_throttled_usec",
    "test_run_delay_ns", "clk_tck",
    "cpu0_busy_ticks", "cpu0_total_ticks", "cpu123_busy_ticks", "cpu123_steal_ticks",
    "redis_cpu_user_s", "redis_cpu_sys_s", "redis_commands", "redis_run_delay_ns",
    "closed_at_rel_ns", "prefix_cache_route_lines", "other_stderr_lines", "sync_ns", "warmup_sync_ns",
]
# I8: K1's start-up texts for 1 CPU, on and off arms.
I8_TEXTS = [
    "maxprocs: Updating GOMAXPROCS=1: determined from CPU quota",
    "KV routing freshness threshold=5.05s source=default refresh=50ms fetch_timeout=5s",
    "set AIBRIX_POD_METRICS_WORKER_COUNT: 10, using default value",
    "set AIBRIX_POD_METRICS_JOB_QUEUE_SIZE: 100, using default value",
    "set AIBRIX_LOAD_BALANCE_CAPACITY_WARMUP: 0, load-balance capacity warm-up disabled",
    "Connected to Redis: PONG",
    "Initializing running-requests liveness heartbeat",
    '"pod blacklist disabled; set AIBRIX_POD_BLACKLIST_ENABLED=true to enable" env="AIBRIX_POD_BLACKLIST_ENABLED"',
]
I8_FRESH_OFF = "KV routing freshness threshold=10m0s source=env refresh=50ms fetch_timeout=5s"
# I8: the keys of RF_SETUP, in order.
I8_SETUP_KEYS = ("window case round cpus pods arm position seed hello_seed count_s cgroup cpu_max cpu_max_burst "
                 "gomaxprocs num_cpu cpus_allowed uid euid aibrix_env strategy stale_threshold_ms payload_sha256 "
                 "payload_encoding payload_model prompt_pool_sha256 prompts redis blacklist_enabled klog "
                 "stderr_path clock_pair_gap_ns go listen").split()
# I2: the session order's lines, without their positions.
ORDER_KEYS = (["selfcheck 1 1 4", "p1 1 1 16"]
              + [f"main {r} {c} {p}" for r in range(1, 6) for c, p in ((1, 16), (1, 32), (2, 32), (2, 64))]
              + [f"p1 {r} 1 16" for r in range(2, 6)])


def order_text(positions=None):
    """A route-order.txt as harness/routeloop.py writes it, with made-up positions."""
    positions = positions or [i % 3 + 1 for i in range(len(ORDER_KEYS))]
    return "# order seed 20261209\n" + "".join(f"{k} {p}\n" for k, p in zip(ORDER_KEYS, positions))


def runner(script, **env):
    """A bash script with run-route-loop.sh sourced (its main does not run)."""
    full_env = {**os.environ, "RUNNER": str(RUNNER_M3), **{k: str(v) for k, v in env.items()}}
    return subprocess.run(["bash", "-c", 'source "$RUNNER"\n' + script], env=full_env,
                          capture_output=True, text=True, timeout=60)


def runner_list(name):
    res = runner(f'printf "%s\\n" "${{{name}[@]}}"')
    assert res.returncode == 0, res.stderr
    return res.stdout.splitlines()


def test_the_three_scripts_parse():
    for script in (RUNNER_M3, BOOT, MAKER):
        res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert res.returncode == 0, f"{script.name}: {res.stderr}"


# --- the bundle maker -----------------------------------------------------------

@pytest.fixture
def repo_m3(repo):
    """The repo fixture plus M3's files and the verdict script, committed."""
    r, env = repo
    for f in M3_FILES[2:] + [VERDICT]:
        p = r / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"# fake content of {f}\n")
    git(r, "add", "-A", env=env)
    git(r, "commit", "-q", "-m", "m3 files", env=env)
    return r, env


def test_maker_m3_has_exactly_its_files_and_records_the_verdict_script(repo_m3):
    res = make(repo_m3, "m3")
    assert res.returncode == 0, res.stderr
    out = bundle_path(repo_m3)
    assert set(members(out)) == expected_names(M3_FILES)  # the verdict script is not bundled
    sums = read_member(out, f"{PREFIX}/SHA256SUMS").decode()
    assert [ln.split("  ", 1)[1] for ln in sums.splitlines()] == M3_FILES
    commit = git(repo_m3[0], "rev-parse", "HEAD", env=repo_m3[1])
    verdict_sha = hashlib.sha256((repo_m3[0] / VERDICT).read_bytes()).hexdigest()
    assert read_member(out, f"{PREFIX}/BUNDLE").decode() == (
        f"bundle: rf-scrape\nrepository commit: {commit}\nmeasurements: m3\npayload: none\n"
        f"verdict script: {VERDICT} {verdict_sha}\n")
    lines = res.stdout.splitlines()
    assert ("gcloud compute ssh scrape-bench --zone=us-central1-a --command='rm -rf rf-scrape-bundle && "
            "tar -xzf rf-scrape-bundle.tar.gz && bash rf-scrape-bundle/bench/vm/bootstrap.sh m3'") in lines
    assert any(ln.startswith("M3, into m3-20865462") for ln in lines)


def test_maker_m3_refuses_a_payload(repo_m3):
    res = make(repo_m3, "m3", PAYLOAD)
    assert res.returncode == 2
    assert "m3 takes no payload" in res.stderr and "usage" in res.stderr
    assert not bundle_path(repo_m3).exists()


def test_maker_m3_refuses_a_changed_or_untracked_verdict_script(repo_m3):
    (repo_m3[0] / VERDICT).write_text("# changed\n")
    res = make(repo_m3, "m3")
    assert res.returncode == 2
    assert f"{VERDICT} is not tracked or has uncommitted changes" in res.stderr
    git(repo_m3[0], "rm", "-q", "--cached", VERDICT, env=repo_m3[1])
    git(repo_m3[0], "commit", "-q", "-m", "untrack", env=repo_m3[1])
    res = make(repo_m3, "m3")
    assert res.returncode == 2
    assert f"{VERDICT} is not tracked" in res.stderr
    assert not bundle_path(repo_m3).exists()


def test_maker_m3_refuses_an_uncommitted_runner(repo_m3):
    (repo_m3[0] / "bench/scrape/route-order.txt").write_text("changed\n")
    res = make(repo_m3, "m3")
    assert res.returncode == 2
    assert "uncommitted changes" in res.stderr


def test_a_session_cannot_hold_m3(repo_m3):
    # D21: M3 runs alone, in the maker and on the machine.
    res = make(repo_m3, "session", PAYLOAD, "--steps", "m1-payload m3")
    assert res.returncode == 2
    assert "M3 is not a session step" in res.stderr
    b = repo_m3[0] / "b"
    b.mkdir()
    (b / "BUNDLE").write_text("step: m3 none\n")
    res = sh(f'B="{b}"; PAYLOAD={PAYLOAD}; M2_ENCODING=plain\nrc=0; (check_session_steps) || rc=$?; echo "rc=$rc"')
    assert res.stdout.strip() == "rc=2"
    assert "unknown step: m3 none" in res.stderr


# --- bootstrap ------------------------------------------------------------------

def test_the_m3_run_step_passes_every_input_and_no_payload(tmp_path):
    b = tmp_path / "bundle"
    fake = b / "bench" / "scrape" / "run-route-loop.sh"
    fake.parent.mkdir(parents=True)
    fake.write_text("env | sort\n")
    script = ('M=m3; B="$BDIR"; RF="$RFDIR"; RUN="$RF/run"; STAGE="$RUN/rf-scrape-result"; '
              'HARNESS_COMMIT=abc; PAYLOAD=""; COMMITS="c1"; run_measurement')
    r = sh(script, BDIR=b, RFDIR=tmp_path / "rf")
    assert r.returncode == 0, r.stderr
    env = dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)
    line = next(ln.strip() for ln in RUNNER_M3.read_text().splitlines() if ln.strip().startswith("for v in AIBRIX "))
    required = set(line.split(" in ", 1)[1].split(";", 1)[0].split())
    for name in required | {"MACHINE_FILE", "LSCPU_FILE", "IDENTITY_CHECK"}:
        assert env.get(name), name
    assert "PAYLOAD" not in env and "PAYLOAD_NAME" not in env
    assert env["COMMITS"] == "c1" and env["HARNESS_COMMIT"] == "abc"
    assert env["OUT_PARENT"] == str(tmp_path / "rf" / "run" / "rf-scrape-result")
    assert env["WORK"] == str(tmp_path / "rf" / "run" / "work")
    assert env["IDENTITY_CHECK"] == f"{b}/bench/vm/bootstrap.sh"


def test_the_m3_run_step_passes_the_runners_exit_code(tmp_path):
    b = tmp_path / "bundle"
    fake = b / "bench" / "scrape" / "run-route-loop.sh"
    fake.parent.mkdir(parents=True)
    fake.write_text("exit 2\n")
    r = sh('B="$BDIR"; RF="$T"; STAGE="$T"; rc=0; run_runner m3 "" c1 "$T/work" "" || rc=$?; echo "rc=$rc"',
           BDIR=b, T=tmp_path)
    assert r.stdout.strip() == "rc=2"


@pytest.mark.skipif(shutil.which("redis-server") is not None, reason="redis-server is installed here")
def test_install_packages_adds_redis_server_for_m3_only(tmp_path):
    # sudo is a stand-in that logs its arguments and "installs" redis-server.
    script = ('STAGE="$T"; LOG="$T/sudo.log"; : > "$LOG"\n'
              'sudo() { echo "$*" >> "$LOG"; redis-server() { echo "Redis server v=7.0.15 sha=00000000:0"; }; }\n'
              'apt_update() { :; }\n'
              'M=m3; install_packages > /dev/null; echo "m3: $(tail -n 1 "$LOG")"; tail -n 1 "$T/tools.txt"\n'
              ': > "$LOG"; unset -f redis-server\n'
              'M=m2; install_packages > /dev/null; echo "m2: $(tail -n 1 "$LOG")"; tail -n 1 "$T/tools.txt"\n')
    res = sh(script, T=tmp_path)
    assert res.returncode == 0, res.stderr
    m3, tools3, m2, tools2 = res.stdout.splitlines()
    assert m3.startswith("m3: -n env DEBIAN_FRONTEND=noninteractive apt-get") and m3.endswith(" redis-server")
    assert tools3 == "Redis server v=7.0.15 sha=00000000:0"
    assert "redis-server" not in m2 and "Redis" not in tools2


def test_mask_own_text_masks_m3s_names_paths_and_archives(tmp_path):
    names = ("bench/scrape/run-route-loop.sh run-route-loop.sh bench/scrape/routeloop_test.go routeloop_test.go "
             "bench/scrape/route-order.txt route-order.txt bench/scrape/routesender/clock_linux.go clock_other.go "
             "bench/scrape/routeengine/main_test.go\n")
    assert mask(tmp_path, names.encode()).decode() == "# # # # # # # # #\n"
    text = (f"rf-scrape-m3-{STAMP}.tar.gz rf-scrape-m3-{STAMP}-FAILED.tar.gz rf-scrape-m4-{STAMP}.tar.gz "
            f"/opt/scrape-bench/runs/{STAMP}-m3/work/m3/bin/gateway.test\n")
    assert mask(tmp_path, text.encode()).decode() == f"# # rf-scrape-m4-{STAMP}.tar.gz #\n"
    binary = b"\x00".join(f"/opt/scrape-bench/runs/{STAMP}-m3/work/m3/bin/{n}".encode()
                          for n in ("gateway.test", "route-sender", "route-engine"))
    assert mask(tmp_path, b"\x00" + binary + b"2S\x00/opt/scrape-bench/x\x00") == b"\x00#\x00#\x00#2S\x00#/x\x00"
    res = sh("masked_list")
    assert "rf-scrape-m1|m2|m3|session" in res.stdout and "run-route-loop.sh" in res.stdout


def test_privacy_scan_reads_stamps_decompressed(tmp_path):
    (tmp_path / "stamps").mkdir()
    (tmp_path / "stamps" / "a.csv.gz").write_bytes(gzip.compress(f"id,kind\n0,{SECRET}\n".encode()))
    (tmp_path / "stamps" / "b.csv.gz").write_bytes(gzip.compress(b"id,kind\n0,1\n"))
    (tmp_path / "stamps" / "bad.csv.gz").write_bytes(b"not gzip")
    res = sh(f'add_identity user word {SECRET}\nSCAN_DIR="$T/scan"; cd "$T"\n'
             'rc=0; privacy_scan stamps/a.csv.gz stamps/b.csv.gz || rc=$?; echo "rc=$rc"\n'
             'rc=0; privacy_scan stamps/b.csv.gz || rc=$?; echo "rc=$rc"\n'
             'rc=0; privacy_scan stamps/bad.csv.gz 2> /dev/null || rc=$?; echo "rc=$rc"\n', T=tmp_path)
    assert res.returncode == 0, res.stderr
    assert res.stdout.splitlines() == ["FOUND user in stamps/a.csv.gz", "rc=1", "rc=0",
                                       "ERROR reading stamps/bad.csv.gz", "rc=2"]


# --- the runner: inputs ------------------------------------------------------------

@pytest.fixture
def runner_copy(tmp_path):
    """The runner in a bundle-shaped directory, with an order file and BUNDLE."""
    b = tmp_path / "b"
    (b / "bench" / "scrape").mkdir(parents=True)
    shutil.copy(RUNNER_M3, b / "bench" / "scrape" / "run-route-loop.sh")
    (b / "bench" / "scrape" / "route-order.txt").write_text(order_text())
    (b / "BUNDLE").write_text(f"bundle: rf-scrape\nmeasurements: m3\nverdict script: {VERDICT} {'a' * 64}\n")
    return b


GOOD_INPUTS = {"AIBRIX": "/nonexistent/aibrix.git", "COMMITS": "20865462417ca930ba112fea19ce46ed590b743e",
               "HARNESS_COMMIT": "b" * 40, "RF_COMMON": "/nonexistent/common.sh",
               "MACHINE_FILE": "/nonexistent/machine.txt", "LSCPU_FILE": "/nonexistent/lscpu.txt"}


def run_runner(tmp_path, b, **change):
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), **GOOD_INPUTS,
           "OUT_PARENT": str(tmp_path / "out"), "WORK": str(tmp_path / "work")}
    env.update(change)
    env = {k: v for k, v in env.items() if v is not None}
    return subprocess.run(["bash", str(b / "bench" / "scrape" / "run-route-loop.sh")], env=env,
                          capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("change,message", [
    ({"AIBRIX": None}, "AIBRIX is not set"),
    ({"WORK": ""}, "WORK is not set"),
    ({"MACHINE_FILE": None}, "MACHINE_FILE and LSCPU_FILE are not set"),
    ({"COMMITS": "a" * 40 + " " + "b" * 40}, "COMMITS must name one commit for M3"),
    ({"COMMITS": "2086546"}, "COMMITS must be a full 40-character hash"),
    ({"COMMITS": "c" * 40}, "M3 runs at main"),
    ({"SMOKE": "2"}, "SMOKE must be 0 or 1"),
    ({"SMOKE": "1", "CELLS": "3:4"}, "CELLS: '3:4' is not"),
    ({"SMOKE": "1", "CELLS": "1:65"}, "CELLS: '1:65' is not"),
    ({"SMOKE": "1", "CELLS": "1:4 1:4 1:4 1:4 1:4"}, "CELLS must name 1 to 4 cells"),
    ({"SMOKE": "1", "ROUNDS": "6"}, "ROUNDS must be 1-5"),
    ({"SMOKE": "1", "P1_ROUNDS": "0"}, "P1_ROUNDS must be 1-5"),
    ({"SMOKE": "1", "COUNT_S": "41"}, "COUNT_S must be 1-40"),
], ids=lambda x: x if isinstance(x, str) else None)
def test_the_runner_refuses_bad_inputs_before_any_work(tmp_path, runner_copy, change, message):
    res = run_runner(tmp_path, runner_copy, **change)
    assert res.returncode == 2, res.stderr
    assert message in res.stderr
    assert not (tmp_path / "out").exists() and not (tmp_path / "work").exists()


@pytest.mark.parametrize("edit,message", [
    (lambda b: (b / "BUNDLE").write_text("bundle: rf-scrape\n"), "BUNDLE has no 'verdict script"),
    (lambda b: (b / "bench/scrape/route-order.txt").unlink(), "the order file route-order.txt is missing"),
    (lambda b: (b / "bench/scrape/route-order.txt").write_text(order_text().replace("# order seed 20261209", "# x")),
     "does not start with '# order seed 20261209'"),
    # Line 15 of the file is the 14th order line, "main 3 2 64 <position>".
    (lambda b: (b / "bench/scrape/route-order.txt").write_text(order_text().replace("main 3 2 64 ", "main 3 2 32 ")),
     "order file line 15 is 'main 3 2 32 2', expected 'main 3 2 64 <1-3>'"),
    (lambda b: (b / "bench/scrape/route-order.txt").write_text(order_text([1] * 25 + [4])),
     "order file line 27 is 'p1 5 1 16 4'"),
    (lambda b: (b / "bench/scrape/route-order.txt").write_text(order_text() + "main 6 1 16 1\n"),
     "the order file has 27 lines, expected 26"),
])
def test_the_runner_refuses_a_bad_order_file_or_bundle(tmp_path, runner_copy, edit, message):
    edit(runner_copy)
    res = run_runner(tmp_path, runner_copy)
    assert res.returncode == 2, res.stderr
    assert message in res.stderr
    assert not (tmp_path / "out").exists()


@pytest.mark.skipif(os.uname().sysname != "Darwin", reason="past the inputs the runner checks the machine")
@pytest.mark.parametrize("smoke,message", [("0", "outside a smoke this runs on linux/amd64 only"),
                                           ("1", "a smoke runs on Linux only")])
def test_the_runner_with_good_inputs_stops_on_macos_before_any_work(tmp_path, runner_copy, smoke, message):
    res = run_runner(tmp_path, runner_copy, SMOKE=smoke)
    assert res.returncode == 2
    assert message in res.stderr
    assert not (tmp_path / "out").exists() and not (tmp_path / "work").exists()


# --- the runner: its plan and its integer rules --------------------------------

def plan(tmp_path, **env):
    (tmp_path / "order.txt").write_text(order_text())
    res = runner('SMOKE="${SMOKE:-0}"; COUNT_S="${COUNT_S:-40}"\nread_order "$T/order.txt"\nmake_plan\n'
                 'printf "%s\\n" "${PLAN[@]}"', T=tmp_path, **env)
    assert res.returncode == 0, res.stderr
    return res.stdout.splitlines()


def test_the_plan_follows_the_order_file(tmp_path):
    lines = plan(tmp_path)
    positions = [i % 3 + 1 for i in range(len(ORDER_KEYS))]
    count = [5] + [40] * (len(ORDER_KEYS) - 1)
    assert lines == [f"{k} {p} {c}" for k, p, c in zip(ORDER_KEYS, positions, count)]


def test_a_smokes_plan_takes_the_main_lines_positions(tmp_path):
    lines = plan(tmp_path, SMOKE=1, CELLS="1:4 2:8", ROUNDS=2, P1_ROUNDS=2, COUNT_S=5)
    pos = {k: i % 3 + 1 for i, k in enumerate(ORDER_KEYS)}
    assert lines == [
        f"selfcheck 1 1 4 {pos['selfcheck 1 1 4']} 5",
        f"p1 1 1 16 {pos['p1 1 1 16']} 5",
        # The j-th smoke cell of round r takes the j-th main line's position.
        f"main 1 1 4 {pos['main 1 1 16']} 5", f"main 1 2 8 {pos['main 1 1 32']} 5",
        f"main 2 1 4 {pos['main 2 1 16']} 5", f"main 2 2 8 {pos['main 2 1 32']} 5",
        f"p1 2 1 16 {pos['p1 2 1 16']} 5",
    ]


def test_seeds_arms_and_ids():
    res = runner('cell_seed selfcheck 1 1 4; cell_seed p1 1 1 16; cell_seed p1 3 1 16; cell_seed main 5 2 64\n'
                 'for k in 1 2 3; do window_arm main 2 "$k"; window_arm p1 3 "$k"; done')
    assert res.stdout.split() == ["211004", "111016", "131016", "52064",
                                  "off", "off", "on", "off", "off", "p1"]


@pytest.mark.parametrize("call,ok", [
    ("k6_stops 81 100", True), ("k6_stops 80 100", False), ("k6_stops 0 100", False),
    # The cross-window K12: on minus the larger off, more than 20 µs.
    ("k12x_voids 30001 10000 5000", True), ("k12x_voids 30000 10000 5000", False),
    ("k12x_voids 30001 5000 10000", True), ("k12x_voids 100 5000 10000", False),
    # P1's gate: 2·p1 − off1 − off2 ≥ 4000000.
    ("gate_passes 3000000 1000000 1000000", True), ("gate_passes 2999999 1000000 1000000", False),
    ("gate_passes 2000000 0 0", True), ("gate_passes 100 3000000 3000000", False),
    # V4's bounds, in ten-thousandths of a core, and its throttled share.
    ("cores_within 0.9500 9500 10500", True), ("cores_within 1.0500 9500 10500", True),
    ("cores_within 0.9499 9500 10500", False), ("cores_within 2.0501 19500 20500", False),
    ("throttled_enough 30 27", True), ("throttled_enough 30 26", False), ("throttled_enough 0 0", False),
])
def test_the_runners_integer_rules(call, ok):
    res = runner(f'if {call}; then echo yes; else echo no; fi')
    assert res.stdout.strip() == ("yes" if ok else "no"), res.stderr


def test_the_gates_d1_and_the_band_flags():
    res = runner('gate_2d1 3000000 1000000 1000001; gate_2d1 1000000 1000000 1000001; gate_2d1 0 0 0\n'
                 'band_ok 7000000000 7200000000 7000 7200; band_ok 6999999999 7100000000 7000 7200\n'
                 'band_ok 7050000000 7200000001 7000 7200; band_ok 47200000000 47400000000 47200 47400')
    # The gate line's d1_ns is 2 d_1 = 2·p1 − off1 − off2, an exact integer.
    assert res.stdout.split() == ["3999999", "-1", "0", "true", "false", "false", "true"]


def test_c6_takes_no_cpu_max_as_no_quota(tmp_path):
    # Without the cpu controller a cgroup has no cpu.max, so no quota applies.
    for name, text in (("none", None), ("max", "max 100000\n"), ("quota", "100000 100000\n")):
        (tmp_path / name).mkdir()
        if text is not None:
            (tmp_path / name / "cpu.max").write_text(text)
    res = runner(f'for d in none max quota; do if no_quota "{tmp_path}/$d"; then echo yes; else echo no; fi; done')
    assert res.stdout.split() == ["yes", "yes", "no"], res.stderr


def test_redis_cpu_seconds_and_deltas():
    res = runner('micros_of 0.123456 a; micros_of 12.5 b; micros_of 3 c; echo "$a $b $c"\n'
                 'fmt_micros 1500000; fmt_micros 7; fmt_micros -1; delta 10 4; delta -1 4; delta 10 -1')
    assert res.stdout.split() == ["123456", "12500000", "3000000", "1.500000", "0.000007", "-1.0",
                                  "6", "-1", "-1"]


# --- the runner: I8, I10 and I13 --------------------------------------------------

def test_the_runners_k1_texts_are_i8s():
    res = runner("k1_texts 1 on; k1_texts 2 p1")
    lines = res.stdout.splitlines()
    assert lines[:8] == I8_TEXTS
    assert lines[8:] == [I8_TEXTS[0].replace("=1:", "=2:"), I8_FRESH_OFF] + I8_TEXTS[2:]


def test_the_runners_setup_keys_and_runner_fields_are_i8s_and_i10s():
    assert runner_list("SETUP_KEYS") == I8_SETUP_KEYS
    assert runner_list("RUNNER_FIELDS") == I10_RUNNER_FIELDS


def test_runner_fields_equal_harness_routeloops():
    # I13: green only once harness/routeloop.py (work package D) is in place.
    try:
        from harness import routeloop
    except ImportError:
        pytest.skip("harness/routeloop.py is not there yet (I13 holds after integration)")
    fields = [f if isinstance(f, str) else f[0] for f in routeloop.RUNNER_FIELDS]
    assert runner_list("RUNNER_FIELDS") == fields


def test_the_runner_json_has_every_field_in_order():
    import json
    setters = "".join(f"R_{f}={i}; " for i, f in enumerate(I10_RUNNER_FIELDS))
    res = runner(setters + 'R_window=main-r1-c1-p16-w2; R_arm=on; R_band_a_ok=true; R_redis_cpu_user_s=0.000100\n'
                 'runner_json')
    assert res.returncode == 0, res.stderr
    obj = json.loads(res.stdout)
    assert list(obj) == I10_RUNNER_FIELDS
    assert obj["window"] == "main-r1-c1-p16-w2" and obj["arm"] == "on" and obj["band_a_ok"] is True
    assert obj["redis_cpu_user_s"] == 0.0001 and obj["warmup_sync_ns"] == len(I10_RUNNER_FIELDS) - 1


def klog(text):
    return f"I1209 21:25:48.740298   87905 file.go:70] {text}"


def test_k1_finds_each_start_up_text_before_rf_setup_only(tmp_path):
    good = ["2026/12/09 21:25:48 " + I8_TEXTS[0]] + [klog(t) for t in I8_TEXTS[1:]]
    f = tmp_path / "startup.txt"
    f.write_text("\n".join(["W1209 21:25:48.694460   87905 util.go:102] noise"] + good + ["RF_SETUP window=x"]) + "\n")
    res = runner('k1_missing "$F" 1 on && echo none-missing', F=f)
    assert res.stdout.strip() == "none-missing", res.stdout + res.stderr
    # The off arm's freshness text and 2 CPUs' automaxprocs line are missing
    # here; a text after RF_SETUP does not count; a text without its header
    # does not count either.
    f.write_text("\n".join(good[:5] + ["RF_SETUP window=x", klog(I8_TEXTS[5])] + [I8_TEXTS[6]]) + "\n")
    res = runner('k1_missing "$F" 2 off || echo "rc=1"', F=f)
    assert res.stdout.splitlines() == [I8_TEXTS[0].replace("=1:", "=2:"), I8_FRESH_OFF] + I8_TEXTS[5:] + ["rc=1"]


def test_parse_kv_needs_the_exact_keys_in_order():
    res = runner('parse_kv X k2 k4 <<< "k2=ok k4=stop"; echo "$X_k2 $X_k4"\n'
                 'parse_kv X k2 k4 <<< "k4=ok k2=ok" || true\n'
                 'parse_kv X k2 k4 <<< "k2=ok" || true\n'
                 'parse_kv X aibrix_env <<< "aibrix_env=A=1,B=2"; echo "$X_aibrix_env"')
    assert res.stdout.splitlines() == ["ok stop", "field 1 is 'k4', expected 'k2'", "1 fields, expected 2", "A=1,B=2"]


def test_the_window_line_has_i10s_form(tmp_path):
    res = runner('OUT="$T"; ID=main-r1-c2-p64-w3; W_ARM=off; W_REASONS=""\n'
                 'for k in "${K_NAMES[@]}"; do printf -v "W$k" "%s" ok; done\n'
                 'wvoid K9 "test: x"; wvoid K11 "sender: k11 void"; window_line "$(window_result)"\n'
                 'W_REASONS=""; WK9=ok; WK11=ok; window_line "$(window_result)"', T=tmp_path)
    assert res.returncode == 0, res.stderr
    assert (tmp_path / "checks.txt").read_text().splitlines() == [
        "window main-r1-c2-p64-w3 arm=off K1=ok K2=ok K3=ok K4=ok K5=ok K6=ok K7=ok K9=void K10=ok K11=void "
        "K12=ok result=void reason=K9: test: x; K11: sender: k11 void",
        "window main-r1-c2-p64-w3 arm=off K1=ok K2=ok K3=ok K4=ok K5=ok K6=ok K7=ok K9=ok K10=ok K11=ok "
        "K12=ok result=ok reason=none",
    ]
    # A stop: the checks it left unevaluated are written -.
    res = runner('OUT="$T"; ID=p1-r1-c1-p16-w1-rerun; W_ARM=p1; W_REASONS=""\n'
                 'for k in "${K_NAMES[@]}"; do printf -v "W$k" "%s" -; done; WK1=ok; WK3=ok\n'
                 '(wstop K2 "test: {}") 2> /dev/null || echo "rc=$?"', T=tmp_path)
    assert res.stdout.strip() == "rc=1"
    assert (tmp_path / "checks.txt").read_text().splitlines()[-1] == (
        "window p1-r1-c1-p16-w1-rerun arm=p1 K1=ok K2=stop K3=ok K4=- K5=- K6=- K7=- K9=- K10=- K11=- "
        "K12=- result=stop reason=K2: test: {}")
    pattern = re.compile(r"window (main|p1|selfcheck)-r[1-9]-c[12]-p[0-9]+-w[123](-rerun)? arm=(on|off|p1)"
                         r"( K(1|2|3|4|5|6|7|9|10|11|12)=(ok|void|stop|-)){11} result=(ok|void|stop) reason=.*")
    assert all(pattern.fullmatch(ln) for ln in (tmp_path / "checks.txt").read_text().splitlines())


def test_a_stop_reason_goes_into_the_progress_log_and_a_probe_keeps_its_tail(tmp_path):
    res = runner('SHM="$T"; OUT="$T"; SHM_MADE=1; : > "$T/runner.log"\n'
                 'printf "line %s\\n" 1 2 > "$T/v1.out"; echo "FAIL" > "$T/v1.err"; probe_tail v1\n'
                 '(stop 2 "V1: TestRFRouteProbe exited 1") 2> "$T/stderr" || echo "rc=$?"', T=tmp_path)
    assert res.stdout.strip() == "rc=2", res.stderr
    assert (tmp_path / "runner.log").read_text() == "== stop: V1: TestRFRouteProbe exited 1\n"
    assert (tmp_path / "stderr").read_text() == "run-route-loop: stop: V1: TestRFRouteProbe exited 1\n"
    assert (tmp_path / "probes.txt").read_text().splitlines() == [
        "== v1: the last 30 lines of its stdout", "line 1", "line 2",
        "== v1: the last 30 lines of its stderr", "FAIL"]


def test_a_second_term_does_not_cut_the_traps_clean_up_short():
    res = runner('cleanup() { echo "cleanup start"; sleep 0.6; echo "cleanup end"; }\n'
                 "trap 'on_exit $?' EXIT; trap 'exit 143' TERM; trap 'exit 130' INT\n"
                 '( sleep 0.3; kill -TERM $$; sleep 0.3; kill -TERM $$ ) &\n'
                 'sleep 5 & wait $!')
    assert res.returncode == 143
    assert res.stdout.splitlines() == ["cleanup start", "cleanup end"]


def test_the_runners_background_children_close_the_run_lock():
    # Redis, the fake engine and the sender do not inherit bootstrap's fd 9.
    text = RUNNER_M3.read_text()
    for start in ('--dir "$SHM/redis" --logfile \'\' 9>&- >', '-encoding plain 9>&- >',
                  '-out "$SHM/$ID.stamps.csv" 9>&- >'):
        assert text.count(start) == 1, start


# --- harness/scrapeimport.py's M3 parts ----------------------------------------
# (Function-level; an archive-level M3 import needs harness/routeloop.py.)

def m3_stage(tmp_path):
    from harness import scrapeimport as si
    stage = tmp_path / "stage"
    (stage / "bundle").mkdir(parents=True)
    for f in si.TOP_FILES:
        (stage / f).write_text("x\n")
    run = stage / "m3-20865462"
    run.mkdir()
    for f in si.RUN_FILES_M3:
        if f.endswith("/"):
            (run / f[:-1]).mkdir()
        else:
            (run / f).write_text("x\n")
    (run / "startup" / "main-r1-c1-p16-w1.txt").write_text("x\n")
    (run / "startup" / "main-r1-c1-p16-w1.tail.txt").write_text("x\n")
    (run / "stamps" / "main-r1-c1-p16-w1.csv.gz").write_bytes(gzip.compress(b"id\n"))
    return si, stage, run


def test_scrapeimport_knows_m3s_run_and_layout(tmp_path):
    si, stage, run = m3_stage(tmp_path)
    assert si.expected_runs("", "m3") == {"m3-20865462": si.MAIN}
    runs = {"m3-20865462": si.MAIN}
    si.check_layout(stage, runs, {"m3-20865462": si.RUN_FILES_M3})
    (run / "stamps" / "x.txt").write_text("x\n")
    with pytest.raises(si.Stop, match="stamps/x.txt: not a file of stamps/"):
        si.check_layout(stage, runs, {"m3-20865462": si.RUN_FILES_M3})
    (run / "stamps" / "x.txt").unlink()
    (run / "startup" / "sub").mkdir()
    with pytest.raises(si.Stop, match="startup/sub: not a file of startup/"):
        si.check_layout(stage, runs, {"m3-20865462": si.RUN_FILES_M3})
    (run / "startup" / "sub").rmdir()
    shutil.rmtree(run / "stamps")
    (run / "stamps").write_text("a file, not a directory\n")
    with pytest.raises(si.Stop, match=r"missing \['stamps/'\], extra \['stamps'\]"):
        si.check_layout(stage, runs, {"m3-20865462": si.RUN_FILES_M3})


def test_scrapeimport_needs_m3s_meta_keys(tmp_path):
    si, _, run = m3_stage(tmp_path)
    meta = [f"{k}: v" for k in si.META_KEYS_M3]
    meta[si.META_KEYS_M3.index("measurement")] = "measurement: M3, docs/design.md 5.18"
    meta[si.META_KEYS_M3.index("aibrix")] = f"aibrix: {si.MAIN}, fetched"
    meta[si.META_KEYS_M3.index("harness")] = "harness: " + "b" * 40
    meta[si.META_KEYS_M3.index("go")] = f"go: {si.GO_LINE}; GOTOOLCHAIN=go1.22.6"
    (run / "meta.txt").write_text("\n".join(meta) + "\n")
    si.check_meta(run, si.MAIN, "b" * 40, "m3")
    (run / "meta.txt").write_text("\n".join(m for m in meta if not m.startswith("kv critical free")) + "\n")
    with pytest.raises(si.Stop, match="'kv critical free' appears 0 times"):
        si.check_meta(run, si.MAIN, "b" * 40, "m3")


def test_scrapeimport_scans_m3s_stamps_decompressed(tmp_path):
    from harness import scrapeimport as si
    f = tmp_path / "w.csv.gz"
    f.write_bytes(gzip.compress(b"id,kind\n0,/tmp/x\n"))
    assert si.scan([f], si.GENERIC_PATTERNS, tmp_path) == ["w.csv.gz:2: path /tmp/"]


def test_scrapeimport_checks_the_verdict_script(tmp_path, repo):
    from harness import scrapeimport as si
    r, env = repo
    (r / VERDICT).parent.mkdir(parents=True, exist_ok=True)
    (r / VERDICT).write_text("# the verdict script\n")
    git(r, "add", "-A", env=env)
    git(r, "commit", "-q", "-m", "verdict script", env=env)
    commit = git(r, "rev-parse", "HEAD", env=env)
    line = f"{VERDICT} {hashlib.sha256((r / VERDICT).read_bytes()).hexdigest()}"
    run = tmp_path / "run"
    run.mkdir()
    (run / "meta.txt").write_text(f"verdict script: {line}\n")
    with pytest.raises(si.Stop, match="meta.txt: verdict script"):  # no commit
        si.check_verdict_script(run, {"verdict script": [line]}, commit, r)
    (run / "meta.txt").write_text(f"verdict script: {line} at {commit}\n")
    si.check_verdict_script(run, {"verdict script": [line]}, commit, r)
    with pytest.raises(si.Stop, match="BUNDLE: verdict script"):
        si.check_verdict_script(run, {}, commit, r)
    with pytest.raises(si.Stop, match="is not harness/routeloop.py at"):
        si.check_verdict_script(run, {"verdict script": [f"{VERDICT} {'0' * 64}"]}, commit, r)
    (run / "meta.txt").write_text(f"verdict script: {VERDICT} {'0' * 64} at {commit}\n")
    with pytest.raises(si.Stop, match="meta.txt: verdict script"):
        si.check_verdict_script(run, {"verdict script": [line]}, commit, r)
    (run / "meta.txt").write_text(f"verdict script: {line} at {commit}\n")
    (r / VERDICT).write_text("# changed on the laptop\n")
    with pytest.raises(si.Stop, match="differs from the verdict script the session was fixed with"):
        si.check_verdict_script(run, {"verdict script": [line]}, commit, r)
