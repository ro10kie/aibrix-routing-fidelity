"""Tests of bench/make-scrape-bundle.sh's pull-request mode (docs/design.md
5.19, P1-D (a)): M1 at a pull request's base and head.

The maker runs in a temporary git repository holding fake files at M1's
paths and the real runner's pinned-checksum lines (with the checksums of
fake upstream files), and AIBRIX_REPO points at a second temporary
repository standing in for the fork clone. Nothing here reads this
repository's state beyond the scripts themselves, or touches ../aibrix.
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
MAKER = ROOT / "bench" / "make-scrape-bundle.sh"
RUNNER = ROOT / "bench" / "run-scrape-bench.sh"

pytestmark = pytest.mark.skipif(
    any(shutil.which(t) is None for t in ("bash", "git", "gzip", "tar")),
    reason="needs bash, git, gzip and tar",
)

PREFIX = "rf-scrape-bundle"
M1_FILES = ["bench/vm/bootstrap.sh", "bench/vm/common.sh", "bench/run-scrape-bench.sh"]
M2_FILES = ["bench/scrape/run-scrape-loop.sh", "bench/scrape/loop_test.go",
            "bench/scrape/fakeengine/main.go", "bench/scrape/fakeengine/main_test.go"]
M3_FILES = ["bench/scrape/run-route-loop.sh", "bench/scrape/routeloop_test.go",
            "bench/scrape/routesender/main.go", "bench/scrape/routesender/clock_linux.go",
            "bench/scrape/routesender/clock_other.go", "bench/scrape/routesender/main_test.go",
            "bench/scrape/routeengine/main.go", "bench/scrape/routeengine/main_test.go",
            "bench/scrape/route-order.txt", "harness/routeloop.py"]
PAYLOAD = "bench/testdata/metrics/payload-load.txt"
BENCH_FILE = "pkg/cache/pod_metrics_scrape_benchmark_test.go"
SAMPLE = "pkg/metrics/testdata/vllm_metrics.txt"
BENCH_TEXT = b"package cache\n// fake benchmark\n"
# The benchmark file as upstream's #3832 left it: a second benchmark added.
BENCH_TEXT_3832 = b"package cache\n// fake benchmark\n// fake second benchmark\n"
SAMPLE_TEXT = b"# fake sample\nvllm:num_requests_running 1\n"
URL = "https://github.com/example/aibrix.git"
UPSTREAM = "https://github.com/vllm-project/aibrix.git"
BUNDLE_OUT = "runs/rf-scrape-bundle-pr1.tar.gz"


def git(repo, *args, env):
    return subprocess.run(["git", "-C", str(repo), *args], env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def runner_text(bench_sum=None, sample_sum=None, bench_sum_3832=None):
    """The real runner, with the pinned checksums of the fake upstream files.
    Only the three checksum lines change, so the maker reads the real form."""
    text = RUNNER.read_text()
    for name, value in (("BENCH_FILE_SHA256", bench_sum or sha(BENCH_TEXT)),
                        ("BENCH_FILE_SHA256_3832", bench_sum_3832 or sha(BENCH_TEXT_3832)),
                        ("SAMPLE_SHA256", sample_sum or sha(SAMPLE_TEXT))):
        text, n = re.subn(rf"^{name}=[0-9a-f]{{64}}$", f"{name}={value}", text, flags=re.M)
        assert n == 1, name
    return text


@pytest.fixture
def env(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    e = {k: v for k, v in os.environ.items() if k not in ("OUT", "GIT_DIR", "GIT_WORK_TREE", "AIBRIX_REPO")}
    e.update(HOME=str(home), GIT_CONFIG_NOSYSTEM="1",
             GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
             GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    return e


def commit_files(r, files, message, env):
    for f, content in files.items():
        p = r / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content if isinstance(content, bytes) else content.encode())
    git(r, "add", "-A", env=env)
    git(r, "commit", "-q", "-m", message, env=env)
    return git(r, "rev-parse", "HEAD", env=env)


@pytest.fixture
def fork(tmp_path, env):
    """The fork clone's stand-in: a base with upstream's two files, and a head
    that changes another file only. Returns (path, base, head)."""
    r = tmp_path / "aibrix"
    r.mkdir()
    git(r, "-c", "init.defaultBranch=main", "init", "-q", env=env)
    base = commit_files(r, {BENCH_FILE: BENCH_TEXT, SAMPLE: SAMPLE_TEXT,
                            "pkg/cache/types.go": "package cache\n"}, "base", env)
    head = commit_files(r, {"pkg/cache/types.go": "package cache\n// the fix\n"}, "head", env)
    assert base[:8] != head[:8]
    return r, base, head


@pytest.fixture
def repo(tmp_path, env, fork):
    """This repository's stand-in, with the real maker and the runner's
    pinned lines; env has AIBRIX_REPO set to the fork's stand-in."""
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "-c", "init.defaultBranch=main", "init", "-q", env=env)
    git(r, "config", "user.email", "t@example.invalid", env=env)
    files = {f: f"# fake content of {f}\n" for f in M1_FILES + M2_FILES + M3_FILES + [PAYLOAD]}
    files["bench/run-scrape-bench.sh"] = runner_text()
    files["bench/make-scrape-bundle.sh"] = MAKER.read_text()
    commit_files(r, files, "fake files", env)
    return r, {**env, "AIBRIX_REPO": str(fork[0])}


def make(repo, *args, script="bench/make-scrape-bundle.sh", **extra):
    r, env = repo
    return subprocess.run(["bash", str(r / script), *args], cwd=r, env={**env, **extra},
                          capture_output=True, text=True)


def members(path):
    with tarfile.open(path) as t:
        return {m.name for m in t.getmembers()}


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


def no_bundle(repo):
    return not any((repo[0] / "runs").glob("*.tar.gz")) if (repo[0] / "runs").exists() else True


# ------------------------------------------------------------ the bundle


def test_pr_bundle_is_m1s_files_with_the_pull_request_lines(repo, fork):
    _, base, head = fork
    res = make(repo, "pr", "pr1", base, head, URL)
    assert res.returncode == 0, res.stderr
    out = repo[0] / BUNDLE_OUT
    assert sorted(p.name for p in (repo[0] / "runs").iterdir()) == ["rf-scrape-bundle-pr1.tar.gz"]
    assert members(out) == expected_names(M1_FILES)
    sums = read_member(out, f"{PREFIX}/SHA256SUMS").decode()
    assert [ln.split("  ", 1)[1] for ln in sums.splitlines()] == M1_FILES
    for ln in sums.splitlines():
        digest, path = ln.split("  ", 1)
        assert sha(read_member(out, f"{PREFIX}/{path}")) == digest
    commit = git(repo[0], "rev-parse", "HEAD", env=repo[1])
    assert read_member(out, f"{PREFIX}/BUNDLE").decode() == (
        f"bundle: rf-scrape\nrepository commit: {commit}\nmeasurements: m1\npayload: none\n"
        f"pull request: pr1\nbase: {base}\nhead: {head}\nhead url: {URL}\n")


def test_pr_bundle_with_a_ref_adds_the_head_ref_line(repo, fork):
    _, base, head = fork
    res = make(repo, "pr", "pr12", base, head, UPSTREAM, "refs/pull/3653/head")
    assert res.returncode == 0, res.stderr
    out = repo[0] / "runs/rf-scrape-bundle-pr12.tar.gz"
    assert read_member(out, f"{PREFIX}/BUNDLE").decode().endswith(
        f"pull request: pr12\nbase: {base}\nhead: {head}\nhead url: {UPSTREAM}\nhead ref: refs/pull/3653/head\n")
    lines = res.stdout.splitlines()
    i = lines.index(f"head url: {UPSTREAM}")
    assert lines[i + 1] == "head ref: refs/pull/3653/head"
    assert "Before the run: refs/pull/3653/head at the head url points at exactly the head" in lines


def test_pr_bundle_honours_out(repo, fork):
    _, base, head = fork
    res = make(repo, "pr", "pr1", base, head, URL, OUT="runs/x.tar.gz")
    assert res.returncode == 0, res.stderr
    assert (repo[0] / "runs/x.tar.gz").exists() and not (repo[0] / BUNDLE_OUT).exists()
    assert "gcloud compute scp runs/x.tar.gz scrape-bench:~/ --zone=us-central1-a" in res.stdout.splitlines()


def test_pr_printout(repo, fork):
    _, base, head = fork
    res = make(repo, "pr", "pr1", base, head, URL)
    assert res.returncode == 0, res.stderr
    lines = res.stdout.splitlines()
    commit = git(repo[0], "rev-parse", "HEAD", env=repo[1])
    size = (repo[0] / BUNDLE_OUT).stat().st_size
    digest = sha((repo[0] / BUNDLE_OUT).read_bytes())
    assert lines[:24] == [
        f"Bundle: {BUNDLE_OUT} ({size} bytes)",
        f"sha256: {digest}",
        f"repository commit: {commit}",
        "measurement: m1 (pull request pr1), payload: none",
        f"base: {base}",
        f"head: {head}",
        f"head url: {URL}",
        f"run directories: m1-{base[:8]} (base), m1-{head[:8]} (head)",
        "",
        "Before the run: the base is an upstream commit (the machine fetches it",
        f"by its hash from {UPSTREAM}).",
        "Before the run: the pull request's branch is pushed to the head url at",
        "exactly the head (the machine fetches the head by its hash).",
        "Check it on the laptop before starting the VM; this must list the branch",
        f"at the head ({head}):",
        "",
        f"git ls-remote {URL}",
        "",
        "After a new push, make a new bundle.",
        "A second run under the same name needs results/scrape/pr1/ moved away",
        "before its import (the import refuses an existing destination).",
        f"For the import, both commits stay in the fork clone ({fork[0]} here;",
        "the import's --aibrix, default ../aibrix).",
        "",
    ]
    assert "head ref:" not in res.stdout
    assert ("gcloud compute ssh scrape-bench --zone=us-central1-a --command='rm -rf rf-scrape-bundle && "
            "tar -xzf rf-scrape-bundle-pr1.tar.gz && bash rf-scrape-bundle/bench/vm/bootstrap.sh m1'") in lines
    i = lines.index("uv run python -m harness.scrapeimport runs/<name>")
    assert lines[i + 1:i + 4] == ["", "The import places the pull request's runs under results/scrape/pr1/.", ""]
    for cmd in ("instances start", "instances stop", "instances delete"):
        assert f"gcloud compute {cmd} scrape-bench --zone=us-central1-a" in lines
    assert f"gcloud compute scp {BUNDLE_OUT} scrape-bench:~/ --zone=us-central1-a" in lines
    # No time estimate for a pull request (none fits; 5.19 gives none).
    assert " min" not in res.stdout


# ------------------------------------------------------------ the arguments

B = "1" * 40
H = "2" * 40


@pytest.mark.parametrize("args", [
    ["pr"], ["pr", "pr1", B, H], ["pr", "pr1", B, H, URL, "refs/pull/1/head", "x"],
], ids=["none", "three", "six"])
def test_pr_refuses_a_wrong_number_of_arguments(repo, args):
    res = make(repo, *args)
    assert res.returncode == 2
    assert "usage" in res.stderr and "pr <name> <base> <head> <head url> [<head ref>]" in res.stderr
    assert no_bundle(repo)


@pytest.mark.parametrize("name", ["pr", "PR1", "pr1a", "x1", "pr 1", "pr-1", "pr1\n", ""])
def test_pr_refuses_a_bad_name(repo, name):
    res = make(repo, "pr", name, B, H, URL)
    assert res.returncode == 2
    assert "the name must be pr<number>" in res.stderr
    assert no_bundle(repo)


@pytest.mark.parametrize("which", ["base", "head"])
@pytest.mark.parametrize("bad", ["1" * 39, "1" * 41, "A" * 40, "g" * 40, "1" * 39 + "\n", "HEAD", ""])
def test_pr_refuses_a_bad_hash(repo, which, bad):
    args = [bad, H] if which == "base" else [B, bad]
    res = make(repo, "pr", "pr1", *args, URL)
    assert res.returncode == 2
    assert f"the {which} must be a full commit hash" in res.stderr
    assert no_bundle(repo)


def test_pr_refuses_the_same_commit_twice(repo):
    res = make(repo, "pr", "pr1", B, B, URL)
    assert res.returncode == 2
    assert "the base and the head are the same commit" in res.stderr


def test_pr_refuses_a_shared_8_character_prefix(repo):
    res = make(repo, "pr", "pr1", B, "1" * 8 + "2" * 32, URL)
    assert res.returncode == 2
    assert "share their first 8 characters" in res.stderr


@pytest.mark.parametrize("url", [
    "http://github.com/example/aibrix.git",
    "https://gitlab.com/example/aibrix.git",
    "https://github.com/example/aibrix.git?x=1",
    "https://user:pw@github.com/example/aibrix.git",
    "https://github.com/example/aibrix.git#x",
    "https://github.com/example/aibrix/",
    "https://github.com/example/aibrix/x",
    "https://github.com/example",
    "https://github.com/-example/aibrix",
    "https://github.com/example/..",
    "https://github.com/example/a..b",
    "https://github.com/example/aibrix\nhttps://github.com/x/y",
    "git@github.com:example/aibrix.git",
    "",
])
def test_pr_refuses_a_bad_head_url_without_printing_it(repo, url):
    res = make(repo, "pr", "pr1", B, H, url)
    assert res.returncode == 2
    assert "the head url must be https://github.com/<owner>/<repository>" in res.stderr
    if url:
        assert url not in res.stderr + res.stdout
    assert no_bundle(repo)


@pytest.mark.parametrize("ref", [
    "", "pull/1/head", "refs/", "refs/pull/../head", "refs/pull//1", "refs/pull/1/",
    "refs/pull/1/head.", "refs/heads/x.lock", "refs/heads/a b", "refs/heads/x\n", "refs/heads/~x",
])
def test_pr_refuses_a_bad_head_ref(repo, ref):
    res = make(repo, "pr", "pr1", B, H, URL, ref)
    assert res.returncode == 2
    assert "the head ref must be refs/<name>" in res.stderr
    assert no_bundle(repo)


def test_pr_accepts_the_upstream_url_and_names_without_git(repo, fork):
    _, base, head = fork
    for url in (UPSTREAM, "https://github.com/example/aibrix", "https://github.com/ex-1/ai.brix_2"):
        res = make(repo, "pr", "pr1", base, head, url, OUT=f"runs/{len(url)}.tar.gz")
        assert res.returncode == 0, (url, res.stderr)


def test_pr_is_only_a_new_mode_m1_keeps_its_arity(repo, fork):
    _, base, head = fork
    res = make(repo, "m1", "pr1", base)
    assert res.returncode == 2 and "usage" in res.stderr


# ------------------------------------------------------- the fork clone


def test_pr_refuses_a_base_missing_from_the_fork_clone(repo, fork):
    _, _, head = fork
    res = make(repo, "pr", "pr1", "3" * 40, head, URL)
    assert res.returncode == 2
    assert f"the base {'3' * 40} is not a commit in {fork[0]} (AIBRIX_REPO)" in res.stderr
    assert no_bundle(repo)


def test_pr_refuses_a_head_missing_from_the_fork_clone(repo, fork):
    _, base, _ = fork
    res = make(repo, "pr", "pr1", base, "3" * 40, URL)
    assert res.returncode == 2
    assert f"the head must be committed in {fork[0]} and pushed to the fork" in res.stderr
    assert no_bundle(repo)


def test_pr_refuses_an_object_that_is_not_a_commit(repo, fork, env):
    r, base, _ = fork
    tree = git(r, "rev-parse", "HEAD^{tree}", env=env)
    res = make(repo, "pr", "pr1", base, tree, URL)
    assert res.returncode == 2
    assert "is not a commit in" in res.stderr


def test_pr_refuses_a_missing_fork_clone(repo, fork, tmp_path):
    _, base, head = fork
    res = make(repo, "pr", "pr1", base, head, URL, AIBRIX_REPO=str(tmp_path / "nothing"))
    assert res.returncode == 2
    assert "(AIBRIX_REPO) is not a directory" in res.stderr


def test_pr_default_fork_clone_is_the_sibling_aibrix(repo, fork):
    # The repository stand-in and the fork's stand-in are siblings, as this
    # repository and ../aibrix are.
    _, base, head = fork
    env = {k: v for k, v in repo[1].items() if k != "AIBRIX_REPO"}
    res = subprocess.run(["bash", "bench/make-scrape-bundle.sh", "pr", "pr1", base, head, URL],
                         cwd=repo[0], env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert "For the import, both commits stay in the fork clone (../aibrix here;" in res.stdout.splitlines()


@pytest.mark.parametrize("role", ["base", "head"])
@pytest.mark.parametrize("path,kind", [(BENCH_FILE, "benchmark file"), (SAMPLE, "sample")])
def test_pr_refuses_a_commit_whose_pinned_file_differs(repo, env, tmp_path, role, path, kind):
    # A fresh fork stand-in where one of the two commits changes the file.
    r = tmp_path / "aibrix2"
    r.mkdir()
    git(r, "-c", "init.defaultBranch=main", "init", "-q", env=env)
    files = {BENCH_FILE: BENCH_TEXT, SAMPLE: SAMPLE_TEXT}
    if role == "base":
        files[path] = b"changed\n"
    c1 = commit_files(r, files, "one", env)
    files = {BENCH_FILE: BENCH_TEXT, SAMPLE: SAMPLE_TEXT}
    if role == "head":
        files[path] = b"changed\n"
    c2 = commit_files(r, {**files, "x": "y\n"}, "two", env)
    res = make(repo, "pr", "pr1", c1, c2, URL, AIBRIX_REPO=str(r))
    assert res.returncode == 2
    c = c1 if role == "base" else c2
    assert (f"the {role} {c[:8]} changes upstream's {kind} {path}: its sha256 is not one that "
            "bench/run-scrape-bench.sh pins") in res.stderr
    assert no_bundle(repo)


def test_pr_refuses_a_pinned_path_that_is_not_a_file(repo, env, tmp_path):
    """A tree where the benchmark file should be: refused with exit 2 and the
    maker's own message, not git's."""
    r = tmp_path / "aibrix2"
    r.mkdir()
    git(r, "-c", "init.defaultBranch=main", "init", "-q", env=env)
    c1 = commit_files(r, {BENCH_FILE + "/inner": "x\n", SAMPLE: SAMPLE_TEXT}, "one", env)
    c2 = commit_files(r, {"x": "y\n"}, "two", env)
    res = make(repo, "pr", "pr1", c1, c2, URL, AIBRIX_REPO=str(r))
    assert res.returncode == 2, res.stderr
    assert f"the base {c1[:8]} changes upstream's benchmark file {BENCH_FILE}" in res.stderr
    assert no_bundle(repo)


def fork_with_bench_texts(tmp_path, env, base_text, head_text):
    """A fresh fork stand-in whose base and head hold the given benchmark
    files and upstream's sample. Returns (path, base, head)."""
    r = tmp_path / "aibrix-bench"
    r.mkdir()
    git(r, "-c", "init.defaultBranch=main", "init", "-q", env=env)
    base = commit_files(r, {BENCH_FILE: base_text, SAMPLE: SAMPLE_TEXT}, "base", env)
    head = commit_files(r, {BENCH_FILE: head_text, "x": "y\n"}, "head", env)
    return r, base, head


@pytest.mark.parametrize("text", [BENCH_TEXT, BENCH_TEXT_3832], ids=["pin", "3832"])
def test_pr_accepts_either_pinned_benchmark_file_at_both_commits(repo, env, tmp_path, text):
    r, base, head = fork_with_bench_texts(tmp_path, env, text, text)
    res = make(repo, "pr", "pr1", base, head, URL, AIBRIX_REPO=str(r))
    assert res.returncode == 0, res.stderr
    assert (repo[0] / BUNDLE_OUT).exists()


@pytest.mark.parametrize("base_text,head_text", [(BENCH_TEXT, BENCH_TEXT_3832), (BENCH_TEXT_3832, BENCH_TEXT)],
                         ids=["pin-3832", "3832-pin"])
def test_pr_refuses_a_base_and_head_with_different_pinned_benchmark_files(repo, env, tmp_path,
                                                                         base_text, head_text):
    r, base, head = fork_with_bench_texts(tmp_path, env, base_text, head_text)
    res = make(repo, "pr", "pr1", base, head, URL, AIBRIX_REPO=str(r))
    assert res.returncode == 2
    assert (f"the base {base[:8]} and the head {head[:8]} have different pinned forms of upstream's "
            f"benchmark file {BENCH_FILE}: the runner needs the same one at both") in res.stderr
    assert no_bundle(repo)


def test_pr_refuses_a_commit_without_the_sample(repo, fork, env):
    r, base, _ = fork
    git(r, "rm", "-q", SAMPLE, env=env)
    git(r, "commit", "-q", "-m", "drop", env=env)
    head = git(r, "rev-parse", "HEAD", env=env)
    res = make(repo, "pr", "pr1", base, head, URL)
    assert res.returncode == 2
    assert f"the head {head[:8]} has no upstream sample {SAMPLE}" in res.stderr


def test_pr_reads_the_checksums_from_the_committed_runner(repo, fork):
    # The runner at HEAD pins another checksum: the same fork now fails.
    r, env = repo
    _, base, head = fork
    (r / "bench/run-scrape-bench.sh").write_text(runner_text(bench_sum="0" * 64))
    git(r, "commit", "-q", "-a", "-m", "other pin", env=env)
    res = make(repo, "pr", "pr1", base, head, URL)
    assert res.returncode == 2
    assert f"the base {base[:8]} changes upstream's benchmark file" in res.stderr
    # The maker holds no copy of the hex itself.
    text = MAKER.read_text()
    for name in ("BENCH_FILE_SHA256", "BENCH_FILE_SHA256_3832", "SAMPLE_SHA256"):
        value = re.search(rf"^{name}=([0-9a-f]{{64}})$", RUNNER.read_text(), re.M).group(1)
        assert value not in text


def test_pr_refuses_a_runner_without_a_single_pinned_line(repo, fork):
    r, env = repo
    _, base, head = fork
    text = runner_text()
    (r / "bench/run-scrape-bench.sh").write_text(text.replace("SAMPLE_SHA256=", "XSAMPLE_SHA256=", 1))
    git(r, "commit", "-q", "-a", "-m", "no pin", env=env)
    res = make(repo, "pr", "pr1", base, head, URL)
    assert res.returncode == 2
    assert "bench/run-scrape-bench.sh at HEAD has no single SAMPLE_SHA256= line" in res.stderr
    (r / "bench/run-scrape-bench.sh").write_text(text + "BENCH_FILE=other\n")
    git(r, "commit", "-q", "-a", "-m", "two", env=env)
    res = make(repo, "pr", "pr1", base, head, URL)
    assert res.returncode == 2
    assert "no single BENCH_FILE= line" in res.stderr
    bad = text.replace("BENCH_FILE_SHA256_3832=", "BENCH_FILE_SHA256_3832=X", 1)
    (r / "bench/run-scrape-bench.sh").write_text(bad)
    git(r, "commit", "-q", "-a", "-m", "bad form", env=env)
    res = make(repo, "pr", "pr1", base, head, URL)
    assert res.returncode == 2
    assert "no single BENCH_FILE_SHA256_3832= line in the expected form" in res.stderr


def snapshot(path):
    return {p.relative_to(path): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
            for p in sorted(path.rglob("*"))}


def test_pr_reads_the_fork_clone_with_cat_file_only(repo, fork, tmp_path):
    # A git on PATH that logs each call and runs the real one.
    real = shutil.which("git")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "git.log"
    (bindir / "git").write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\nexec "{real}" "$@"\n')
    (bindir / "git").chmod(0o755)
    before = snapshot(fork[0])
    _, base, head = fork
    res = make(repo, "pr", "pr1", base, head, URL, PATH=f"{bindir}:{repo[1]['PATH']}")
    assert res.returncode == 0, res.stderr
    calls = [ln for ln in log.read_text().splitlines() if ln.startswith(f"-C {fork[0]} ")]
    assert calls
    assert {ln.split()[2] for ln in calls} <= {"cat-file", "ls-tree", "show"}
    assert snapshot(fork[0]) == before


# ------------------------- stricter than the machine: refused on the laptop
#
# bootstrap.sh and the importer keep their own (looser) rules: a shape
# refused here would only fail at the machine's fetch, after the paid set-up.


@pytest.mark.parametrize("ref", [
    "refs/heads/.x", "refs/heads/x.lock/y", "refs/heads/./x", "refs/pull/1/.head",
])
def test_pr_refuses_a_ref_that_git_refuses(repo, ref):
    # Each passes the BUNDLE pattern, which bootstrap and the import share.
    assert re.fullmatch(r"refs/[A-Za-z0-9._/-]+", ref)
    assert subprocess.run(["git", "check-ref-format", ref]).returncode != 0
    res = make(repo, "pr", "pr1", B, H, URL, ref)
    assert res.returncode == 2
    assert "the head ref is not a valid ref name (git check-ref-format refuses it)" in res.stderr
    assert no_bundle(repo)


def test_pr_runs_check_ref_format_outside_the_fork_clone(repo, fork, tmp_path):
    real = shutil.which("git")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "git.log"
    (bindir / "git").write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\nexec "{real}" "$@"\n')
    (bindir / "git").chmod(0o755)
    _, base, head = fork
    res = make(repo, "pr", "pr1", base, head, URL, "refs/heads/fix-1",
               PATH=f"{bindir}:{repo[1]['PATH']}")
    assert res.returncode == 0, res.stderr
    assert "check-ref-format refs/heads/fix-1" in log.read_text().splitlines()


@pytest.mark.parametrize("url", [
    "https://github.com/example/.", "https://github.com/example/.git",
    "https://github.com/example/.aibrix",
])
def test_pr_refuses_a_repository_name_beginning_with_a_dot(repo, url):
    res = make(repo, "pr", "pr1", B, H, url)
    assert res.returncode == 2
    assert "the head url's repository name must not begin with '.'" in res.stderr
    assert url not in res.stderr + res.stdout
    assert no_bundle(repo)


@pytest.mark.parametrize("url", [
    "https://github.com/vllm-project/aibrix",
    "https://github.com/vLLM-project/AIBrix.git",
    "https://github.com/VLLM-PROJECT/aibrix",
])
def test_pr_refuses_upstream_spelt_otherwise(repo, url):
    # bootstrap and the import compare the exact text: this one would label
    # an upstream head as the pull request's fork.
    res = make(repo, "pr", "pr1", B, H, url)
    assert res.returncode == 2
    assert f"the head url names upstream: give it exactly as {UPSTREAM}" in res.stderr
    assert no_bundle(repo)


def test_the_makers_upstream_is_bootstraps(repo):
    boot = re.search(r"^AIBRIX_URL=(\S+)$", (ROOT / "bench/vm/bootstrap.sh").read_text(), re.M).group(1)
    maker = re.search(r"^UPSTREAM_URL=(\S+)$", MAKER.read_text(), re.M).group(1)
    assert boot == maker == UPSTREAM


# ------------------------------------------------------- remaking a bundle


@pytest.mark.parametrize("change", ["url", "head missing", "ref", "dot url", "upstream"])
@pytest.mark.parametrize("out", [None, "runs/mine.tar.gz"])
def test_a_refused_remake_leaves_no_older_bundle(repo, fork, change, out):
    _, base, head = fork
    extra = {"OUT": out} if out else {}
    path = repo[0] / (out or BUNDLE_OUT)
    res = make(repo, "pr", "pr1", base, head, URL, **extra)
    assert res.returncode == 0, res.stderr
    assert path.exists()
    args = {
        "url": [base, head, "http://bad"],
        "head missing": [base, "3" * 40, URL],
        "ref": [base, head, URL, "refs/heads/.x"],
        "dot url": [base, head, "https://github.com/example/.x"],
        "upstream": [base, head, "https://github.com/vllm-project/aibrix"],
    }[change]
    res = make(repo, "pr", "pr1", *args, **extra)
    assert res.returncode == 2
    assert not path.exists()


def test_a_remake_under_another_name_leaves_the_first(repo, fork):
    _, base, head = fork
    assert make(repo, "pr", "pr1", base, head, URL).returncode == 0
    assert make(repo, "pr", "pr2", base, "3" * 40, URL).returncode == 2
    assert (repo[0] / BUNDLE_OUT).exists()


def test_a_refused_name_deletes_nothing(repo, fork):
    _, base, head = fork
    assert make(repo, "pr", "pr1", base, head, URL).returncode == 0
    res = make(repo, "pr", "../../x", base, head, URL)
    assert res.returncode == 2 and "the name must be pr<number>" in res.stderr
    assert (repo[0] / BUNDLE_OUT).exists()


def test_a_refused_m1_bundle_still_leaves_the_older_one(repo):
    # Only the pull-request mode deletes first; m1 keeps its behaviour.
    assert make(repo, "m1").returncode == 0
    res = make(repo, "m1", "bench/not-tracked.txt")
    assert res.returncode == 2
    assert (repo[0] / "runs/rf-scrape-bundle.tar.gz").exists()


# --------------------------------------------- the printout's owner steps


def test_pr_printout_with_a_ref_gives_the_ls_remote_check(repo, fork):
    _, base, head = fork
    res = make(repo, "pr", "pr12", base, head, UPSTREAM, "refs/pull/3653/head")
    assert res.returncode == 0, res.stderr
    lines = res.stdout.splitlines()
    i = lines.index("Before the run: refs/pull/3653/head at the head url points at exactly the head")
    assert lines[i - 2:i] == [
        "Before the run: the base is an upstream commit (the machine fetches it",
        f"by its hash from {UPSTREAM}).",
    ]
    assert lines[i + 1:i + 12] == [
        "(the machine fetches the ref and stops if it is another commit).",
        "Check it on the laptop before starting the VM; this must print the head",
        f"({head}):",
        "",
        f"git ls-remote {UPSTREAM} refs/pull/3653/head",
        "",
        "After a new push, make a new bundle.",
        "A second run under the same name needs results/scrape/pr12/ moved away",
        "before its import (the import refuses an existing destination).",
        f"For the import, both commits stay in the fork clone ({fork[0]} here;",
        "the import's --aibrix, default ../aibrix).",
    ]
    assert "git ls-remote" not in res.stderr


# --------------------------------------------- the other modes, unchanged


@pytest.mark.parametrize("args", [
    ["m1"], ["m1", PAYLOAD], ["m2"], ["m2", PAYLOAD], ["m3"],
    ["session", PAYLOAD], ["session", PAYLOAD, "--steps", "m1-payload"],
], ids=lambda a: " ".join(a))
def test_the_other_modes_are_byte_identical_to_the_committed_maker(repo, args):
    """The maker as committed before the pull-request mode (this repository's
    HEAD, if it has not been committed yet) gives the same archive bytes and
    the same printout."""
    def g(*a):
        return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, check=True).stdout
    added = g("log", "--reverse", "--format=%H", "-S", " pr <name> ", "--", "bench/make-scrape-bundle.sh").split()
    text = g("show", f"{added[0]}^:bench/make-scrape-bundle.sh" if added else "HEAD:bench/make-scrape-bundle.sh")
    assert " pr <name> " not in text
    (repo[0] / "bench" / "old-maker.sh").write_text(text)  # untracked: not a bundled file
    res_old = make(repo, *args, script="bench/old-maker.sh", OUT="runs/old.tar.gz")
    res_new = make(repo, *args, OUT="runs/new.tar.gz")
    assert res_old.returncode == 0, res_old.stderr
    assert res_new.returncode == 0, res_new.stderr
    assert res_new.stderr == res_old.stderr
    old_bytes = (repo[0] / "runs/old.tar.gz").read_bytes()
    new_bytes = (repo[0] / "runs/new.tar.gz").read_bytes()
    assert new_bytes == old_bytes
    assert res_new.stdout == res_old.stdout.replace("runs/old.tar.gz", "runs/new.tar.gz").replace(
        "old.tar.gz", "new.tar.gz")
