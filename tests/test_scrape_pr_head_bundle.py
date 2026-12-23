"""Tests of bench/make-scrape-bundle.sh's pull-request mode with
--head-bench <file> <benchmark> (docs/design.md 5.24, P4-E): the machine
also runs a benchmark of the head's file at the head only; and of
--second-bench with a file in pkg/cache, the package of upstream's
benchmark file, which the maker accepts now.

As in tests/test_scrape_pr_second_bundle.py, whose fixtures and helpers are
used here, the maker runs in a temporary repository standing in for this
one, and AIBRIX_REPO points at a temporary repository standing in for the
fork clone. Nothing here reads this repository's state beyond the scripts
and their history, or touches ../aibrix.
"""

import os
import shutil
import subprocess

import pytest

from tests.test_scrape_pr_bundle import (  # noqa: F401
    B, BUNDLE_OUT, H, M1_FILES, PAYLOAD, PREFIX, ROOT, UPSTREAM, URL, env, fork, git, make, members, no_bundle,
    read_member, repo, sha,
)
from tests.test_scrape_pr_second_bundle import (CACHE, NAME, REF, SECOND, TEXT, Link, bundle_text,  # noqa: F401
                                                 pr_lines, second_fork)

pytestmark = pytest.mark.skipif(
    any(shutil.which(t) is None for t in ("bash", "git", "gzip", "tar")),
    reason="needs bash, git, gzip and tar",
)

HB_FILE = "pkg/metrics/scrape_cache_memory_benchmark_test.go"
HB_NAME = "BenchmarkScrapeCacheMemory"
HB_TEXT = (b'package metrics\n\nimport "testing"\n\n'
           b"func BenchmarkScrapeCacheMemory(b *testing.B) {\n\tfor i := 0; i < b.N; i++ {\n\t}\n}\n")
CACHE_TEXT = TEXT.replace(b"package metrics", b"package cache")


@pytest.fixture
def both(tmp_path, env):
    """A head with a second benchmark's file in pkg/cache and a file of a
    benchmark at the head only."""
    return second_fork(tmp_path, env, head_files={CACHE: CACHE_TEXT, HB_FILE: HB_TEXT})


def make_head(repo, fk, *rest, second=True, file=HB_FILE, name=HB_NAME, **extra):
    """The maker in pr mode on this fork stand-in: the ref if any, then
    --second-bench (CACHE) unless second is False, then --head-bench."""
    r, base, head = fk
    sec = ["--second-bench", CACHE, NAME] if second else []
    return make(repo, "pr", "pr1", base, head, URL, *rest, *sec, "--head-bench", file, name,
                AIBRIX_REPO=str(r), **extra)


# ------------------------------------------------------------ the bundle


def test_the_head_line_comes_last_after_the_second_line(repo, both):
    _, base, head = both
    res = make_head(repo, both)
    assert res.returncode == 0, res.stderr
    assert bundle_text(repo) == (pr_lines(repo, base, head) + f"second benchmark: {CACHE} {NAME}\n"
                                 + f"head benchmark: {HB_FILE} {HB_NAME}\n")


def test_the_head_line_alone_and_after_a_ref(repo, both):
    _, base, head = both
    assert make_head(repo, both, second=False).returncode == 0
    assert bundle_text(repo) == pr_lines(repo, base, head) + f"head benchmark: {HB_FILE} {HB_NAME}\n"
    assert make_head(repo, both, REF).returncode == 0
    assert bundle_text(repo) == (pr_lines(repo, base, head) + f"head ref: {REF}\nsecond benchmark: {CACHE} {NAME}\n"
                                 + f"head benchmark: {HB_FILE} {HB_NAME}\n")


def test_the_members_are_byte_identical_to_a_bundle_without_the_options(repo, both):
    _, base, head = both
    assert make(repo, "pr", "pr1", base, head, URL, AIBRIX_REPO=str(both[0]), OUT="runs/plain.tar.gz").returncode == 0
    assert make_head(repo, both, OUT="runs/head.tar.gz").returncode == 0
    plain, out = repo[0] / "runs/plain.tar.gz", repo[0] / "runs/head.tar.gz"
    assert members(out) == members(plain)
    for m in sorted(f"{PREFIX}/{f}" for f in M1_FILES + ["SHA256SUMS"]):
        assert read_member(out, m) == read_member(plain, m), m


def test_the_printout_names_the_head_benchmark_after_the_second(repo, both):
    _, base, head = both
    res = make_head(repo, both)
    assert res.returncode == 0, res.stderr
    lines = res.stdout.splitlines()
    i = lines.index(f"run directories: m1-{base[:8]} (base), m1-{head[:8]} (head)")
    assert lines[i + 1:i + 6] == [
        f"second benchmark: {NAME} in the head's {CACHE}, at both commits, into raw-{NAME}.txt",
        f"  in each run directory (sha256 {sha(CACHE_TEXT)})",
        f"head benchmark: {HB_NAME} in the head's {HB_FILE}, at the head only, into raw-{HB_NAME}.txt",
        f"  in m1-{head[:8]} (sha256 {sha(HB_TEXT)})",
        "",
    ]
    assert res.stderr == ""


def test_the_usage_names_both_options(repo):
    res = make(repo, "pr")
    assert res.returncode == 2
    assert ("pr <name> <base> <head> <head url> [<head ref>] [--second-bench <file> <benchmark>] "
            "[--head-bench <file> <benchmark>]") in res.stderr


# ------------------------------------------- without the option, as before


@pytest.mark.parametrize("rest", [[], [REF], ["--second-bench", SECOND, NAME], [REF, "--second-bench", SECOND, NAME]],
                         ids=["plain", "ref", "second", "ref and second"])
def test_without_the_option_pr_mode_is_byte_identical_to_the_maker_before_it(repo, tmp_path, env, rest):
    """The maker as committed before --head-bench (this repository's HEAD,
    if it has not been committed yet) gives the same archive bytes, stdout
    and stderr in pr mode, with a second benchmark outside pkg/cache or
    none."""
    def g(*a):
        return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, check=True).stdout
    added = g("log", "--reverse", "--format=%H", "-S--head-bench", "--", "bench/make-scrape-bundle.sh").split()
    text = g("show", f"{added[0]}^:bench/make-scrape-bundle.sh" if added else "HEAD:bench/make-scrape-bundle.sh")
    assert "--head-bench" not in text and "--second-bench" in text
    (repo[0] / "bench" / "old-maker.sh").write_text(text)  # untracked: not a bundled file
    r, base, head = second_fork(tmp_path, env, head_files={SECOND: TEXT, HB_FILE: HB_TEXT})
    args = ["pr", "pr1", base, head, UPSTREAM if REF in rest else URL, *rest]
    res_old = make(repo, *args, script="bench/old-maker.sh", OUT="runs/old.tar.gz", AIBRIX_REPO=str(r))
    res_new = make(repo, *args, OUT="runs/new.tar.gz", AIBRIX_REPO=str(r))
    assert res_old.returncode == 0, res_old.stderr
    assert res_new.returncode == 0, res_new.stderr
    assert res_new.stderr == res_old.stderr
    assert (repo[0] / "runs/new.tar.gz").read_bytes() == (repo[0] / "runs/old.tar.gz").read_bytes()
    assert res_new.stdout == res_old.stdout.replace("old.tar.gz", "new.tar.gz")


def test_a_second_benchmark_in_pkg_cache_needs_no_head_benchmark(repo, both):
    _, base, head = both
    res = make(repo, "pr", "pr1", base, head, URL, "--second-bench", CACHE, NAME, AIBRIX_REPO=str(both[0]))
    assert res.returncode == 0, res.stderr
    assert bundle_text(repo) == pr_lines(repo, base, head) + f"second benchmark: {CACHE} {NAME}\n"
    assert "head benchmark" not in res.stdout


# ------------------------------------------------------------ the arguments


@pytest.mark.parametrize("rest", [
    ["--head-bench", HB_FILE, HB_NAME, "--second-bench", CACHE, NAME],
    ["--head-bench", HB_FILE],
    ["--head-bench", HB_FILE, HB_NAME, REF],
    ["--head-bench", HB_FILE, HB_NAME, "x"],
    ["--head-bench", HB_FILE, HB_NAME, "--head-bench", HB_FILE, HB_NAME],
    [REF, "--head-bench", HB_FILE, HB_NAME, "--second-bench", CACHE, NAME],
], ids=["before the second", "file only", "before the ref", "an argument after", "twice", "ref, before the second"])
def test_the_option_out_of_place_or_short_is_refused(repo, both, rest):
    _, base, head = both
    res = make(repo, "pr", "pr1", base, head, URL, *rest, AIBRIX_REPO=str(both[0]))
    assert res.returncode == 2
    assert "usage" in res.stderr or "the head ref must be" in res.stderr
    assert no_bundle(repo)


@pytest.mark.parametrize("args", [
    ["m1", "--head-bench", HB_FILE, HB_NAME], ["m3", "--head-bench", HB_FILE, HB_NAME],
    ["session", PAYLOAD, "--head-bench", HB_FILE, HB_NAME],
], ids=["m1", "m3", "session"])
def test_the_other_modes_refuse_the_option(repo, args):
    res = make(repo, *args)
    assert res.returncode == 2 and "usage" in res.stderr


@pytest.mark.parametrize("file", ["x_test.go", "pkg/x.go", "pkg//x_test.go", "pkg/../x_test.go", "./pkg/x_test.go",
                                  "pkg/./x_test.go", "_x/y_test.go", "pkg/x y_test.go", ""])
def test_refuses_a_bad_file_form(repo, file):
    res = make(repo, "pr", "pr1", B, H, URL, "--head-bench", file, HB_NAME)
    assert res.returncode == 2
    assert ("the head benchmark's file must be the repository path of a _test.go file in a package directory"
            in res.stderr)
    assert no_bundle(repo)


@pytest.mark.parametrize("name", ["Benchmark", "TestX", "BenchmarkX/sub", "BenchmarkX-1", " BenchmarkX", ""])
def test_refuses_a_bad_name(repo, name):
    res = make(repo, "pr", "pr1", B, H, URL, "--head-bench", HB_FILE, name)
    assert res.returncode == 2
    assert "the head benchmark's name must be Benchmark<name>" in res.stderr
    assert no_bundle(repo)


def test_refuses_the_second_benchmarks_name(repo, both):
    res = make_head(repo, both, name=NAME)
    assert res.returncode == 2
    assert "the head benchmark's name is the second benchmark's: their raw files would be the same" in res.stderr
    assert no_bundle(repo)


@pytest.mark.parametrize("case", ["no file", "no func", "symlink"])
def test_refuses_in_the_fork_clone(repo, tmp_path, env, case):
    head_files = {"no file": {}, "no func": {HB_FILE: b"package metrics\n"},
                  "symlink": {HB_FILE: Link("other_test.go")}}[case]
    fk = second_fork(tmp_path, env, head_files=head_files)
    _, _, head = fk
    res = make_head(repo, fk, second=False)
    assert res.returncode == 2
    message = (f"the head's {HB_FILE} defines no func {HB_NAME}(b *testing.B)" if case == "no func" else
               f"the head {head[:8]} has no regular file {HB_FILE} (the benchmark at the head only)")
    assert message in res.stderr
    assert no_bundle(repo)


def test_accepts_a_head_benchmark_in_pkg_cache_and_one_the_base_has(repo, tmp_path, env):
    # The base need not lack the file: the benchmark runs at the head only.
    fk = second_fork(tmp_path, env, base_files={HB_FILE: HB_TEXT}, head_files={CACHE: CACHE_TEXT})
    assert make_head(repo, fk, second=False).returncode == 0
    fk2 = second_fork(tmp_path, env, head_files={"pkg/cache/memory_test.go": HB_TEXT.replace(b"metrics", b"cache")},
                      name="aibrix-cache")
    res = make_head(repo, fk2, second=False, file="pkg/cache/memory_test.go")
    assert res.returncode == 0, res.stderr
    assert bundle_text(repo).endswith(f"head benchmark: pkg/cache/memory_test.go {HB_NAME}\n")


@pytest.mark.parametrize("out", [None, "runs/mine.tar.gz"])
def test_a_refused_remake_with_the_option_leaves_no_older_bundle(repo, both, out):
    extra = {"OUT": out} if out else {}
    path = repo[0] / (out or BUNDLE_OUT)
    assert make_head(repo, both, **extra).returncode == 0
    assert path.exists()
    res = make_head(repo, both, name="BenchmarkNone", **extra)
    assert res.returncode == 2
    assert not path.exists()


def test_reads_the_fork_clone_with_cat_file_ls_tree_and_show_only(repo, both, tmp_path):
    # A git wrapper on PATH logs the subcommands the maker runs in the fork clone.
    log = tmp_path / "git.log"
    real = shutil.which("git")
    wrap = tmp_path / "wrap"
    wrap.mkdir()
    (wrap / "git").write_text("#!/bin/bash\n"
                              f'if [ "$1" = -C ] && [ "$2" = "{both[0]}" ]; then echo "$3" >> "{log}"; fi\n'
                              f'exec "{real}" "$@"\n')
    (wrap / "git").chmod(0o755)
    res = make_head(repo, both, PATH=f"{wrap}:{os.environ['PATH']}")
    assert res.returncode == 0, res.stderr
    assert set(log.read_text().split()) <= {"cat-file", "ls-tree", "show"}
