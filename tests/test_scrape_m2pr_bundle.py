"""Tests of bench/make-scrape-bundle.sh's `m2pr` mode (docs/design.md 5.24,
R4-H): M2 at 100, 500 and 1,000 pods for a pull request's base, a variant and
its head, on the capture's payload and load phase.

As in tests/test_scrape_pr_bundle.py, whose helpers are used here, the maker
runs in a temporary repository standing in for this one (fake files at the
bundle's paths, the real maker), and AIBRIX_REPO points at a temporary
repository standing in for the fork clone. Nothing here reads this
repository's state beyond the scripts and their history, or touches
../aibrix.
"""

import shutil
import subprocess

import pytest

from tests.test_scrape_pr_bundle import (  # noqa: F401
    BENCH_FILE, BENCH_TEXT, M1_FILES, M2_FILES, M3_FILES, MAKER, PAYLOAD, PREFIX, ROOT, SAMPLE, SAMPLE_TEXT,
    UPSTREAM, URL, commit_files, env, expected_names, git, make, members, no_bundle, read_member, runner_text, sha,
)

pytestmark = pytest.mark.skipif(
    any(shutil.which(t) is None for t in ("bash", "git", "gzip", "tar")),
    reason="needs bash, git, gzip and tar",
)

M2PR_PAYLOAD = "bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt"
M2PR_FRAMES = "bench/testdata/vllm-0.34-cpu-metrics-2/load.jsonl.xz"
VM_FILES = ["bench/vm/bootstrap.sh", "bench/vm/common.sh"]
BUNDLED = VM_FILES + M2_FILES + [M2PR_PAYLOAD, M2PR_FRAMES]
INIT = "pkg/cache/cache_init.go"
METRICS_TEST = "pkg/cache/cache_metrics_test.go"
INIT_TEXT = "package cache\n\nfunc initMetricsCache(store *Store) {\n}\n"
METRICS_TEST_TEXT = "package cache\n\nfunc newReadyMetricsPod(name string) *Pod {\n\treturn nil\n}\n"
REF = "refs/pull/3993/head"
OUT = "runs/rf-scrape-bundle-pr41-m2.tar.gz"


@pytest.fixture
def fork3(tmp_path, env):
    """The fork clone's stand-in: a base with the two functions the loop
    test relies on, a variant and a head that change another file. Returns
    (path, base, variant, head)."""
    r = tmp_path / "aibrix"
    r.mkdir()
    git(r, "-c", "init.defaultBranch=main", "init", "-q", env=env)
    base = commit_files(r, {BENCH_FILE: BENCH_TEXT, SAMPLE: SAMPLE_TEXT, INIT: INIT_TEXT,
                            METRICS_TEST: METRICS_TEST_TEXT, "pkg/cache/types.go": "package cache\n"}, "base", env)
    variant = commit_files(r, {"pkg/cache/types.go": "package cache\n// the variant\n"}, "variant", env)
    head = commit_files(r, {"pkg/cache/types.go": "package cache\n// the head\n"}, "head", env)
    assert len({base[:8], variant[:8], head[:8]}) == 3
    return r, base, variant, head


@pytest.fixture
def repo3(tmp_path, env, fork3):
    """This repository's stand-in, with the fixed payload and frames."""
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "-c", "init.defaultBranch=main", "init", "-q", env=env)
    git(r, "config", "user.email", "t@example.invalid", env=env)
    files = {f: f"# fake content of {f}\n" for f in M1_FILES + M2_FILES + M3_FILES + [PAYLOAD, M2PR_PAYLOAD]}
    files[M2PR_FRAMES] = b"\xfd7zXZ\x00fake frames"
    files["bench/run-scrape-bench.sh"] = runner_text()
    files["bench/make-scrape-bundle.sh"] = MAKER.read_text()
    commit_files(r, files, "fake files", env)
    return r, {**env, "AIBRIX_REPO": str(fork3[0])}


def m2pr(repo, fk, *rest, **extra):
    _, base, variant, head = fk
    return make(repo, "m2pr", "pr41", base, variant, head, URL, *rest, **extra)


def bundle_of(repo, out=OUT):
    return read_member(repo[0] / out, f"{PREFIX}/BUNDLE").decode()


def bundle_lines(repo, base, variant, head, url=URL):
    commit = git(repo[0], "rev-parse", "HEAD", env=repo[1])
    return (f"bundle: rf-scrape\nrepository commit: {commit}\nmeasurements: m2\npayload: {M2PR_PAYLOAD}\n"
            f"frames: {M2PR_FRAMES}\nm2 encoding: plain\npull request: pr41\nbase: {base}\nvariant: {variant}\n"
            f"head: {head}\nhead url: {url}\n")


# ------------------------------------------------------------ the bundle


def test_m2pr_bundle_holds_m2s_files_the_payload_and_the_frames(repo3, fork3):
    _, base, variant, head = fork3
    res = m2pr(repo3, fork3)
    assert res.returncode == 0, res.stderr
    out = repo3[0] / OUT
    assert sorted(p.name for p in (repo3[0] / "runs").iterdir()) == ["rf-scrape-bundle-pr41-m2.tar.gz"]
    assert members(out) == expected_names(BUNDLED)
    sums = read_member(out, f"{PREFIX}/SHA256SUMS").decode()
    assert [ln.split("  ", 1)[1] for ln in sums.splitlines()] == BUNDLED
    for ln in sums.splitlines():
        digest, path = ln.split("  ", 1)
        assert sha(read_member(out, f"{PREFIX}/{path}")) == digest
    assert bundle_of(repo3) == bundle_lines(repo3, base, variant, head)


def test_m2pr_with_a_ref_adds_the_head_ref_line_last(repo3, fork3):
    _, base, variant, head = fork3
    res = m2pr(repo3, fork3, REF)
    assert res.returncode == 0, res.stderr
    assert bundle_of(repo3) == bundle_lines(repo3, base, variant, head) + f"head ref: {REF}\n"
    lines = res.stdout.splitlines()
    assert lines[lines.index(f"head url: {URL}") + 1] == f"head ref: {REF}"
    assert f"git ls-remote {URL} {REF}" in lines and f"git ls-remote {URL}" in lines


def test_m2pr_honours_out(repo3, fork3):
    res = m2pr(repo3, fork3, OUT="runs/x.tar.gz")
    assert res.returncode == 0, res.stderr
    assert (repo3[0] / "runs/x.tar.gz").exists() and not (repo3[0] / OUT).exists()


def test_m2pr_printout(repo3, fork3):
    _, base, variant, head = fork3
    res = m2pr(repo3, fork3)
    assert res.returncode == 0, res.stderr
    assert res.stderr == ""
    lines = res.stdout.splitlines()
    i = lines.index("measurement: m2 (pull request pr41), payload: " + M2PR_PAYLOAD)
    assert lines[i + 1:i + 12] == [
        f"frames: {M2PR_FRAMES}",
        "m2 encoding: plain",
        f"base: {base}",
        f"variant: {variant}",
        f"head: {head}",
        f"head url: {URL}",
        f"run directory: m2-scale-{base[:8]}",
        "M2 of the pull request at 100, 500 and 1,000 pods, base, variant and head (rough times on the",
        "n2-standard-8 machine): about 5 min of setup, 6 min of build and 160 min of cases,",
        "plus an idle wait of up to 10 min: about 175 min in all if the wait takes about 3 min as last time.",
        "",
    ]
    assert f"at the head ({head}) and one at the variant ({variant}):" in lines
    assert f"A second run under the same name needs results/scrape/pr41/m2-scale-{base[:8]}/ moved away" in lines
    assert ("gcloud compute ssh scrape-bench --zone=us-central1-a --command='rm -rf rf-scrape-bundle && "
            "tar -xzf rf-scrape-bundle-pr41-m2.tar.gz && bash rf-scrape-bundle/bench/vm/bootstrap.sh m2'") in lines
    assert "The import places the pull request's runs under results/scrape/pr41/." in lines


# ------------------------------------------------------------ the checks


@pytest.mark.parametrize("args", [
    ["m2pr"], ["m2pr", "pr41", "1" * 40, "3" * 40, "2" * 40],
    ["m2pr", "pr41", "1" * 40, "3" * 40, "2" * 40, URL, REF, "x"],
], ids=["none", "four", "seven"])
def test_m2pr_refuses_a_wrong_number_of_arguments(repo3, args):
    res = make(repo3, *args)
    assert res.returncode == 2
    assert "m2pr <name> <base> <variant> <head> <head url> [<head ref>]" in res.stderr
    assert no_bundle(repo3)


@pytest.mark.parametrize("variant,message", [
    ("3" * 39, "the variant must be a full commit hash"),
    ("G" * 40, "the variant must be a full commit hash"),
    ("1" * 40, "the variant is the base or the head"),
    ("2" * 40, "the variant is the base or the head"),
    ("1" * 8 + "3" * 32, "shares its first 8 characters"),
    ("2" * 8 + "3" * 32, "shares its first 8 characters"),
])
def test_m2pr_refuses_a_bad_variant(repo3, variant, message):
    res = make(repo3, "m2pr", "pr41", "1" * 40, variant, "2" * 40, URL)
    assert res.returncode == 2
    assert message in res.stderr
    assert no_bundle(repo3)


@pytest.mark.parametrize("args,message", [
    (["pr4x", "1" * 40, "3" * 40, "2" * 40, URL], "the name must be pr<number>"),
    (["pr41", "1" * 40, "3" * 40, "1" * 40, URL], "the base and the head are the same commit"),
    (["pr41", "1" * 40, "3" * 40, "2" * 40, "https://gitlab.com/x/y"], "the head url must be"),
    (["pr41", "1" * 40, "3" * 40, "2" * 40, URL, "refs/x..y"], "the head ref must be"),
    # Unlike pr: the variant and the head come from the pull request's fork.
    (["pr41", "1" * 40, "3" * 40, "2" * 40, UPSTREAM], "the head url must not be upstream's"),
    (["pr41", "1" * 40, "3" * 40, "2" * 40, UPSTREAM, "refs/pull/3993/head"], "the head url must not be upstream's"),
])
def test_m2pr_checks_the_other_arguments_as_pr_does(repo3, args, message):
    res = make(repo3, "m2pr", *args)
    assert res.returncode == 2
    assert message in res.stderr
    assert no_bundle(repo3)


@pytest.mark.parametrize("which", ["base", "variant", "head"])
def test_m2pr_refuses_a_commit_missing_in_the_fork(repo3, fork3, which):
    _, base, variant, head = fork3
    c = {"base": base, "variant": variant, "head": head}
    c[which] = "9" * 40
    res = make(repo3, "m2pr", "pr41", c["base"], c["variant"], c["head"], URL)
    assert res.returncode == 2
    assert f"the {which} {'9' * 40} is not a commit in" in res.stderr
    assert no_bundle(repo3)


@pytest.mark.parametrize("which", ["variant", "head"])
@pytest.mark.parametrize("path,fn", [(INIT, "initMetricsCache"), (METRICS_TEST, "newReadyMetricsPod")])
def test_m2pr_refuses_a_commit_without_the_loop_tests_functions(repo3, fork3, env, which, path, fn):
    r, base, variant, head = fork3
    # A further commit that renames the function, used as the variant or the head.
    renamed = commit_files(r, {path: (INIT_TEXT if path == INIT else METRICS_TEST_TEXT).replace(fn, fn + "2")},
                           "rename", env)
    c = {"variant": variant, "head": head}
    c[which] = renamed
    res = make(repo3, "m2pr", "pr41", base, c["variant"], c["head"], URL)
    assert res.returncode == 2
    assert f"the {which} {renamed[:8]} has no func {fn} in {path}" in res.stderr
    assert no_bundle(repo3)


def test_m2pr_refuses_an_uncommitted_frames_file(repo3, fork3):
    (repo3[0] / M2PR_FRAMES).write_bytes(b"changed")
    res = m2pr(repo3, fork3)
    assert res.returncode == 2
    assert "uncommitted changes" in res.stderr
    assert no_bundle(repo3)


def test_m2pr_refuses_a_frames_file_that_is_not_tracked(repo3, fork3):
    git(repo3[0], "rm", "-q", "--cached", M2PR_FRAMES, env=repo3[1])
    git(repo3[0], "commit", "-q", "-m", "untrack", env=repo3[1])
    res = m2pr(repo3, fork3)
    assert res.returncode == 2
    assert f"{M2PR_FRAMES} is not a tracked file" in res.stderr


# ------------------------------------------- the other modes, as before


def maker_before():
    """The maker as committed before m2pr (HEAD's, if m2pr is not committed
    yet)."""
    def g(*a):
        return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, check=True).stdout
    added = g("log", "--reverse", "--format=%H", "-Sm2pr", "--", "bench/make-scrape-bundle.sh").split()
    text = g("show", f"{added[0]}^:bench/make-scrape-bundle.sh" if added else "HEAD:bench/make-scrape-bundle.sh")
    assert "m2pr" not in text
    return text


@pytest.mark.parametrize("kind", ["pr", "pr ref", "m2", "m2 payload", "m1 payload", "session", "m3"])
def test_the_other_modes_are_byte_identical_to_the_maker_before_m2pr(repo3, fork3, kind):
    _, base, _, head = fork3
    args = {"pr": ["pr", "pr1", base, head, URL], "pr ref": ["pr", "pr1", base, head, UPSTREAM, REF],
            "m2": ["m2"], "m2 payload": ["m2", PAYLOAD], "m1 payload": ["m1", PAYLOAD],
            "session": ["session", PAYLOAD], "m3": ["m3"]}[kind]
    (repo3[0] / "bench" / "old-maker.sh").write_text(maker_before())  # untracked: not a bundled file
    res_old = make(repo3, *args, script="bench/old-maker.sh", OUT="runs/old.tar.gz")
    res_new = make(repo3, *args, OUT="runs/new.tar.gz")
    assert (res_new.returncode, res_new.stderr) == (res_old.returncode, res_old.stderr)
    assert res_old.returncode == 0, res_old.stderr
    assert (repo3[0] / "runs/new.tar.gz").read_bytes() == (repo3[0] / "runs/old.tar.gz").read_bytes()
    assert res_new.stdout == res_old.stdout.replace("old.tar.gz", "new.tar.gz")
