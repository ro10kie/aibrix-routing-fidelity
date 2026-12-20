"""Tests of bench/make-scrape-bundle.sh's pull-request mode with
--second-bench <file> <benchmark> (docs/design.md 5.23, P3-B (b)): the
machine also runs a benchmark of the head's file at both commits.

As in tests/test_scrape_pr_bundle.py, whose fixtures and helpers are used
here, the maker runs in a temporary repository standing in for this one, and
AIBRIX_REPO points at a temporary repository standing in for the fork clone;
the fork's stand-ins here also hold the second benchmark's file. Nothing
here reads this repository's state beyond the scripts and their history, or
touches ../aibrix.
"""

import os
import shutil
import subprocess

import pytest

from tests.test_scrape_pr_bundle import (  # noqa: F401
    B, BENCH_FILE, BENCH_TEXT, BUNDLE_OUT, H, M1_FILES, PAYLOAD, PREFIX, ROOT, SAMPLE, SAMPLE_TEXT, UPSTREAM, URL,
    env, expected_names, fork, git, make, members, no_bundle, read_member, repo, sha, snapshot,
)

pytestmark = pytest.mark.skipif(
    any(shutil.which(t) is None for t in ("bash", "git", "gzip", "tar")),
    reason="needs bash, git, gzip and tar",
)

SECOND = "pkg/metrics/labels_bench_test.go"
NAME = "BenchmarkBuildMetricLabels"
TEXT = (b'package metrics\n\nimport "testing"\n\n'
        b"func BenchmarkBuildMetricLabels(b *testing.B) {\n\tfor i := 0; i < b.N; i++ {\n\t}\n}\n")
REF = "refs/pull/3818/head"


class Link(str):
    """A symlink to this target, in a fork stand-in's commit."""


class Exec(bytes):
    """A file with the executable bit, in a fork stand-in's commit."""


def put(r, files, message, env):
    """Commits these files over the last commit: None removes a path, Link
    makes a symlink, Exec an executable file. Returns the commit."""
    for f, content in files.items():
        p = r / f
        if p.is_symlink() or p.is_file():
            p.unlink()
        elif p.is_dir():
            shutil.rmtree(p)
        if content is None:
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, Link):
            os.symlink(content, p)
            continue
        p.write_bytes(content if isinstance(content, bytes) else content.encode())
        if isinstance(content, Exec):
            p.chmod(0o755)
    git(r, "add", "-A", env=env)
    git(r, "commit", "-q", "-m", message, env=env)
    return git(r, "rev-parse", "HEAD", env=env)


def second_fork(tmp_path, env, base_files=None, head_files=None, name="aibrix-second"):
    """A fork stand-in whose base holds upstream's two files and base_files,
    and whose head adds head_files over the base. Returns (path, base, head)."""
    r = tmp_path / name
    r.mkdir()
    git(r, "-c", "init.defaultBranch=main", "init", "-q", env=env)
    base = put(r, {BENCH_FILE: BENCH_TEXT, SAMPLE: SAMPLE_TEXT, **(base_files or {})}, "base", env)
    head = put(r, {"x": "y\n", **(head_files or {})}, "head", env)
    assert base[:8] != head[:8]
    return r, base, head


@pytest.fixture
def second(tmp_path, env):
    """The usual case: the head adds the second benchmark's file in a
    directory the base has (upstream's sample is in pkg/metrics)."""
    return second_fork(tmp_path, env, head_files={SECOND: TEXT})


OTHER = "pkg/metrics/other_test.go"
CACHE = "pkg/cache/y_test.go"
NEWPKG = "pkg/newpkg/z_test.go"


@pytest.fixture
def rich(tmp_path, env):
    """A head with one good second file and one for each refusal: a file the
    base has otherwise, one in upstream's benchmark package, one in a
    directory the base lacks."""
    return second_fork(tmp_path, env,
                       base_files={OTHER: b"package metrics\n// the base's\n"},
                       head_files={SECOND: TEXT, OTHER: b"package metrics\nfunc BenchmarkOther(b *testing.B) {\n}\n",
                                   CACHE: TEXT.replace(b"package metrics", b"package cache"),
                                   NEWPKG: TEXT.replace(b"package metrics", b"package newpkg")})


def make2(repo, fk, *rest, file=SECOND, name=NAME, **extra):
    """The maker in pr mode on this fork stand-in, the option last."""
    r, base, head = fk
    return make(repo, "pr", "pr1", base, head, URL, *rest, "--second-bench", file, name,
                AIBRIX_REPO=str(r), **extra)


def bundle_text(repo, out=BUNDLE_OUT):
    return read_member(repo[0] / out, f"{PREFIX}/BUNDLE").decode()


def pr_lines(repo, base, head, url=URL):
    commit = git(repo[0], "rev-parse", "HEAD", env=repo[1])
    return (f"bundle: rf-scrape\nrepository commit: {commit}\nmeasurements: m1\npayload: none\n"
            f"pull request: pr1\nbase: {base}\nhead: {head}\nhead url: {url}\n")


# ------------------------------------------------------------ the bundle


def test_second_bundle_adds_one_line_after_the_pull_request_lines(repo, second):
    _, base, head = second
    res = make2(repo, second)
    assert res.returncode == 0, res.stderr
    assert bundle_text(repo) == pr_lines(repo, base, head) + f"second benchmark: {SECOND} {NAME}\n"


def test_second_line_comes_after_the_head_ref(repo, second):
    _, base, head = second
    res = make2(repo, second, REF)
    assert res.returncode == 0, res.stderr
    assert bundle_text(repo) == (pr_lines(repo, base, head)
                                 + f"head ref: {REF}\nsecond benchmark: {SECOND} {NAME}\n")


def test_second_bundle_has_m1s_members_and_no_extra_file(repo, second):
    # The second benchmark's file comes from the fork at the machine, never
    # from the bundle.
    res = make2(repo, second)
    assert res.returncode == 0, res.stderr
    out = repo[0] / BUNDLE_OUT
    assert sorted(p.name for p in (repo[0] / "runs").iterdir()) == ["rf-scrape-bundle-pr1.tar.gz"]
    assert members(out) == expected_names(M1_FILES)
    sums = read_member(out, f"{PREFIX}/SHA256SUMS").decode()
    assert [ln.split("  ", 1)[1] for ln in sums.splitlines()] == M1_FILES


def test_second_members_are_byte_identical_to_a_bundle_without_the_option(repo, second):
    # Only BUNDLE differs.
    assert make(repo, "pr", "pr1", *second[1:], URL, AIBRIX_REPO=str(second[0]),
                OUT="runs/plain.tar.gz").returncode == 0
    assert make2(repo, second, OUT="runs/second.tar.gz").returncode == 0
    plain, second_out = repo[0] / "runs/plain.tar.gz", repo[0] / "runs/second.tar.gz"
    assert members(second_out) == members(plain)
    for m in sorted(f"{PREFIX}/{f}" for f in M1_FILES + ["SHA256SUMS"]):
        assert read_member(second_out, m) == read_member(plain, m), m
    assert read_member(second_out, f"{PREFIX}/BUNDLE") != read_member(plain, f"{PREFIX}/BUNDLE")


def test_second_printout_lines_follow_the_run_directories(repo, second):
    _, base, head = second
    res = make2(repo, second)
    assert res.returncode == 0, res.stderr
    lines = res.stdout.splitlines()
    i = lines.index(f"run directories: m1-{base[:8]} (base), m1-{head[:8]} (head)")
    assert lines[i - 1] == f"head url: {URL}"
    assert lines[i + 1:i + 5] == [
        f"second benchmark: {NAME} in the head's {SECOND}, at both commits, into raw-{NAME}.txt",
        f"  in each run directory (sha256 {sha(TEXT)})",
        "",
        "Before the run: the base is an upstream commit (the machine fetches it",
    ]
    assert sum("second benchmark" in ln for ln in lines) == 1
    assert res.stderr == ""


def test_second_printout_with_a_ref(repo, second):
    _, base, head = second
    res = make2(repo, second, REF)
    assert res.returncode == 0, res.stderr
    lines = res.stdout.splitlines()
    i = lines.index(f"head ref: {REF}")
    assert lines[i + 1:i + 4] == [
        f"run directories: m1-{base[:8]} (base), m1-{head[:8]} (head)",
        f"second benchmark: {NAME} in the head's {SECOND}, at both commits, into raw-{NAME}.txt",
        f"  in each run directory (sha256 {sha(TEXT)})",
    ]
    assert f"Before the run: {REF} at the head url points at exactly the head" in lines


def test_second_bundle_honours_out(repo, second):
    res = make2(repo, second, OUT="runs/x.tar.gz")
    assert res.returncode == 0, res.stderr
    assert (repo[0] / "runs/x.tar.gz").exists() and not (repo[0] / BUNDLE_OUT).exists()
    assert bundle_text(repo, "runs/x.tar.gz").endswith(f"second benchmark: {SECOND} {NAME}\n")


# ------------------------------------------- without the option, as before


def test_without_the_option_there_is_no_second_line(repo, second):
    # The head has a benchmark file, but nothing asks for it.
    _, base, head = second
    res = make(repo, "pr", "pr1", base, head, URL, AIBRIX_REPO=str(second[0]))
    assert res.returncode == 0, res.stderr
    assert bundle_text(repo) == pr_lines(repo, base, head)
    assert "second benchmark" not in res.stdout and "raw-" not in res.stdout and "in each run directory" not in res.stdout


@pytest.mark.parametrize("ref", [None, REF], ids=["no ref", "ref"])
def test_without_the_option_pr_mode_is_byte_identical_to_the_maker_before_it(repo, fork, ref):
    """The maker as committed before --second-bench (this repository's HEAD,
    if it has not been committed yet) gives the same archive bytes, stdout
    and stderr in pr mode."""
    def g(*a):
        return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, check=True).stdout
    added = g("log", "--reverse", "--format=%H", "-S--second-bench", "--", "bench/make-scrape-bundle.sh").split()
    text = g("show", f"{added[0]}^:bench/make-scrape-bundle.sh" if added else "HEAD:bench/make-scrape-bundle.sh")
    assert "--second-bench" not in text and " pr <name> " in text
    (repo[0] / "bench" / "old-maker.sh").write_text(text)  # untracked: not a bundled file
    _, base, head = fork
    args = ["pr", "pr1", base, head, UPSTREAM if ref else URL] + ([ref] if ref else [])
    res_old = make(repo, *args, script="bench/old-maker.sh", OUT="runs/old.tar.gz")
    res_new = make(repo, *args, OUT="runs/new.tar.gz")
    assert res_old.returncode == 0, res_old.stderr
    assert res_new.returncode == 0, res_new.stderr
    assert res_new.stderr == res_old.stderr
    assert (repo[0] / "runs/new.tar.gz").read_bytes() == (repo[0] / "runs/old.tar.gz").read_bytes()
    assert res_new.stdout == res_old.stdout.replace("runs/old.tar.gz", "runs/new.tar.gz").replace(
        "old.tar.gz", "new.tar.gz")


def test_usage_names_the_option(repo):
    res = make(repo, "pr")
    assert res.returncode == 2
    assert ("pr <name> <base> <head> <head url> [<head ref>] [--second-bench <file> <benchmark>]"
            in res.stderr)


# ------------------------------------------------------------ the arguments


@pytest.mark.parametrize("rest", [
    ["--second-bench", SECOND],
    [REF, "--second-bench"],
    [REF, "--second-bench", SECOND],
    ["--second-bench", SECOND, NAME, REF],
    ["--second-bench", SECOND, NAME, "x"],
    ["--second-bench", SECOND, NAME, "--second-bench", SECOND, NAME],
    [REF, "--second-bench", SECOND, NAME, "--second-bench", SECOND, NAME],
], ids=["file only", "ref, option alone", "ref, file only", "before the ref", "an argument after",
        "twice", "ref, twice"])
def test_option_with_missing_arguments_or_not_last_is_refused(repo, second, rest):
    _, base, head = second
    res = make(repo, "pr", "pr1", base, head, URL, *rest, AIBRIX_REPO=str(second[0]))
    assert res.returncode == 2
    assert "usage" in res.stderr
    assert no_bundle(repo)


def test_option_alone_is_taken_as_a_head_ref_and_refused(repo, second):
    # Five arguments: the fifth is the ref slot, and "--second-bench" is no ref.
    _, base, head = second
    res = make(repo, "pr", "pr1", base, head, URL, "--second-bench", AIBRIX_REPO=str(second[0]))
    assert res.returncode == 2
    assert "the head ref must be refs/<name>" in res.stderr
    assert no_bundle(repo)


def test_option_before_the_head_url_is_refused(repo, second):
    _, base, head = second
    res = make(repo, "pr", "pr1", base, head, "--second-bench", SECOND, NAME, URL, AIBRIX_REPO=str(second[0]))
    assert res.returncode == 2 and "usage" in res.stderr
    assert no_bundle(repo)


@pytest.mark.parametrize("args", [
    ["m1", "--second-bench", SECOND, NAME], ["m3", "--second-bench", SECOND, NAME],
    ["session", PAYLOAD, "--second-bench", SECOND, NAME],
], ids=["m1", "m3", "session"])
def test_the_other_modes_refuse_the_option(repo, args):
    res = make(repo, *args)
    assert res.returncode == 2 and "usage" in res.stderr


@pytest.mark.parametrize("file", [
    "x_test.go", "pkg/x.go", "pkg/x_test.go.bak", "pkg/x_Test.go", "pkg/x_test.GO", "pkg/_test.go",
    "/pkg/x_test.go", "../pkg/x_test.go", "pkg/../x_test.go", "pkg/a..b_test.go", "pkg//x_test.go",
    "./pkg/x_test.go", ".pkg/x_test.go", "-pkg/x_test.go", "pkg/x y_test.go", "pkg/x_test.go\n",
    "pkg/x_test.go/", "pkg/", "pkg\\x_test.go", "pkg/x*_test.go", "pkg/\u00e9_test.go", "",
])
def test_refuses_a_bad_file_form(repo, file):
    # Checked before the fork clone: B and H need not exist there.
    res = make(repo, "pr", "pr1", B, H, URL, "--second-bench", file, NAME)
    assert res.returncode == 2
    assert ("the second benchmark's file must be the repository path of a _test.go file in a package directory"
            in res.stderr)
    assert no_bundle(repo)


@pytest.mark.parametrize("name", [
    "Benchmark", "benchmarkX", "TestX", "BenchmarkX-1", "BenchmarkX/sub", "BenchmarkX(", "Benchmark X",
    "BenchmarkX\n", " BenchmarkX", "Benchmark\u00c4", "BenchmarkX.y", "",
])
def test_refuses_a_bad_name(repo, name):
    res = make(repo, "pr", "pr1", B, H, URL, "--second-bench", SECOND, name)
    assert res.returncode == 2
    assert "the second benchmark's name must be Benchmark<name>" in res.stderr
    assert no_bundle(repo)


def test_the_pull_request_arguments_are_checked_first(repo):
    res = make(repo, "pr", "pr1", B, "g" * 40, URL, "--second-bench", "bad", "bad")
    assert res.returncode == 2
    assert "the head must be a full commit hash" in res.stderr
    assert "second benchmark" not in res.stderr


def test_refuses_an_empty_file_and_name(repo, second):
    # Given, even empty, the option is checked: an empty one is not taken as absent.
    res = make2(repo, second, file="", name="")
    assert res.returncode == 2
    assert "the second benchmark's file must be" in res.stderr
    assert no_bundle(repo)


@pytest.mark.parametrize("file", [
    "pkg/metrics/sub/x_test.go", "pkg/a-b/c.d_test.go", "x_/y_test.go", "pkg/cache/sub/x_test.go",
])
def test_accepts_other_good_forms(repo, tmp_path, env, file):
    # A subdirectory of upstream's benchmark package is another package.
    fk = second_fork(tmp_path, env, base_files={os.path.dirname(file) + "/keep.go": "package x\n"},
                     head_files={file: TEXT})
    res = make2(repo, fk, file=file)
    assert res.returncode == 0, res.stderr
    assert bundle_text(repo).endswith(f"second benchmark: {file} {NAME}\n")


@pytest.mark.parametrize("name", ["BenchmarkX", "Benchmark_1", "BenchmarkA_b9"])
def test_accepts_other_good_names(repo, tmp_path, env, name):
    fk = second_fork(tmp_path, env, head_files={SECOND: TEXT.replace(NAME.encode(), name.encode())})
    res = make2(repo, fk, name=name)
    assert res.returncode == 0, res.stderr
    assert bundle_text(repo).endswith(f"second benchmark: {SECOND} {name}\n")


# ------------------------------------------------------- the fork clone


@pytest.mark.parametrize("case", ["no file", "no func", "base other", "cache", "no dir"])
def test_refuses_in_the_fork_clone(repo, rich, case):
    _, base, head = rich
    file, name, message = {
        "no file": ("pkg/metrics/missing_test.go", NAME,
                    f"the head {head[:8]} has no regular file pkg/metrics/missing_test.go (the second benchmark)"),
        "no func": (SECOND, "BenchmarkNone", f"the head's {SECOND} defines no func BenchmarkNone(b *testing.B)"),
        "base other": (OTHER, "BenchmarkOther",
                       f"the base {base[:8]} has another {OTHER} than the head: the runner would stop, "
                       "since both commits must run the same benchmark"),
        "cache": (CACHE, NAME,
                  "the second benchmark's file is in pkg/cache, the package of upstream's benchmark file: "
                  "the runner's copy into the base would change that benchmark's binary"),
        "no dir": (NEWPKG, NAME, f"the base {base[:8]} has no directory pkg/newpkg for the second benchmark"),
    }[case]
    res = make2(repo, rich, file=file, name=name)
    assert res.returncode == 2
    assert message in res.stderr
    assert no_bundle(repo)


def test_the_rich_fork_accepts_its_good_file(repo, rich):
    # So that each refusal above comes from its own file, not from the fork.
    res = make2(repo, rich)
    assert res.returncode == 0, res.stderr


def test_refuses_a_head_file_that_is_only_in_the_base(repo, tmp_path, env):
    fk = second_fork(tmp_path, env, base_files={SECOND: TEXT}, head_files={SECOND: None})
    res = make2(repo, fk)
    assert res.returncode == 2
    assert f"the head {fk[2][:8]} has no regular file {SECOND}" in res.stderr


@pytest.mark.parametrize("kind", ["symlink", "directory"])
def test_refuses_a_head_path_that_is_not_a_regular_file(repo, tmp_path, env, kind):
    head_files = ({"pkg/metrics/real_test.go": TEXT, SECOND: Link("real_test.go")} if kind == "symlink"
                  else {SECOND + "/inner_test.go": TEXT})
    fk = second_fork(tmp_path, env, head_files=head_files)
    res = make2(repo, fk)
    assert res.returncode == 2
    assert f"the head {fk[2][:8]} has no regular file {SECOND} (the second benchmark)" in res.stderr
    assert no_bundle(repo)


@pytest.mark.parametrize("line", [
    b"func BenchmarkBuildMetricLabelsX(b *testing.B) {",
    b" func BenchmarkBuildMetricLabels(b *testing.B) {",
    b"// func BenchmarkBuildMetricLabels(b *testing.B) {",
    b"func BenchmarkBuildMetricLabels(tb *testing.B) {",
    b"func BenchmarkBuildMetricLabels(b *testing.T) {",
    b"func BenchmarkBuildMetricLabels(b *testing.B){",
    b"func benchmarkBuildMetricLabels(b *testing.B) {",
    b"func BenchmarkBuildMetricLabels(b *testing.B) {"[:-2],
], ids=["longer name", "indented", "comment", "other parameter", "testing.T", "no space", "lowercase",
        "no brace"])
def test_refuses_a_head_file_without_the_func_line(repo, tmp_path, env, line):
    fk = second_fork(tmp_path, env, head_files={SECOND: b"package metrics\n\n" + line + b"\n}\n"})
    res = make2(repo, fk)
    assert res.returncode == 2
    assert f"the head's {SECOND} defines no func {NAME}(b *testing.B)" in res.stderr
    assert no_bundle(repo)


@pytest.mark.parametrize("line", [
    b"func BenchmarkBuildMetricLabels(b *testing.B) {",
    b"func BenchmarkBuildMetricLabels(b *testing.B) { // with a comment",
], ids=["plain", "trailing text"])
def test_accepts_the_func_line_among_others(repo, tmp_path, env, line):
    text = b"package metrics\n\nfunc BenchmarkOther(b *testing.B) {\n}\n\n" + line + b"\n}\n"
    fk = second_fork(tmp_path, env, head_files={SECOND: text})
    res = make2(repo, fk)
    assert res.returncode == 0, res.stderr
    assert f"  in each run directory (sha256 {sha(text)})" in res.stdout.splitlines()


def test_accepts_a_large_file_with_the_func_line_first(repo, tmp_path, env):
    # grep reads the whole blob: with an early exit, cat-file's SIGPIPE would
    # fail the pipe under pipefail and refuse a good file.
    text = TEXT + b"// filler line of a large benchmark file\n" * 100_000
    fk = second_fork(tmp_path, env, head_files={SECOND: text})
    res = make2(repo, fk)
    assert res.returncode == 0, res.stderr
    assert f"  in each run directory (sha256 {sha(text)})" in res.stdout.splitlines()


def test_accepts_an_executable_head_file(repo, tmp_path, env):
    fk = second_fork(tmp_path, env, head_files={SECOND: Exec(TEXT)})
    assert git(fk[0], "ls-tree", fk[2], "--", SECOND, env=env).startswith("100755 ")
    res = make2(repo, fk)
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize("mode", ["100644", "100755"])
def test_the_base_may_have_the_same_file(repo, tmp_path, env, mode):
    base_text = Exec(TEXT) if mode == "100755" else TEXT
    fk = second_fork(tmp_path, env, base_files={SECOND: base_text})
    r, base, head = fk
    assert git(r, "ls-tree", base, "--", SECOND, env=env).startswith(mode + " ")
    assert git(r, "cat-file", "blob", f"{head}:{SECOND}", env=env) == TEXT.decode().strip()
    res = make2(repo, fk)
    assert res.returncode == 0, res.stderr
    assert bundle_text(repo) == pr_lines(repo, base, head) + f"second benchmark: {SECOND} {NAME}\n"
    assert f"  in each run directory (sha256 {sha(TEXT)})" in res.stdout.splitlines()


@pytest.mark.parametrize("base_files", [
    {SECOND: TEXT + b"// the base's own\n"},
    {SECOND: b""},
    {SECOND: Link("labels_bench_test.go.real"), SECOND + ".real": TEXT},
    {SECOND + "/inner_test.go": TEXT},
], ids=["other text", "empty", "symlink", "directory"])
def test_refuses_a_base_with_something_else_at_the_path(repo, tmp_path, env, base_files):
    fk = second_fork(tmp_path, env, base_files=base_files, head_files={SECOND: TEXT})
    r, base, head = fk
    assert git(r, "cat-file", "blob", f"{head}:{SECOND}", env=env) == TEXT.decode().strip()
    res = make2(repo, fk)
    assert res.returncode == 2
    assert (f"the base {base[:8]} has another {SECOND} than the head: the runner would stop, "
            "since both commits must run the same benchmark") in res.stderr
    assert no_bundle(repo)


@pytest.mark.parametrize("case", ["missing", "a file", "a symlink"])
def test_refuses_a_base_without_the_directory(repo, tmp_path, env, case):
    base_files = {"missing": {}, "a file": {"pkg/newpkg": "not a directory\n"},
                  "a symlink": {"pkg/newpkg": Link("metrics")}}[case]
    fk = second_fork(tmp_path, env, base_files=base_files, head_files={"pkg/newpkg": None, NEWPKG: TEXT})
    res = make2(repo, fk, file=NEWPKG)
    assert res.returncode == 2
    assert f"the base {fk[1][:8]} has no directory pkg/newpkg for the second benchmark" in res.stderr
    assert no_bundle(repo)


def test_refuses_upstreams_benchmark_package_even_when_the_file_is_good(repo, tmp_path, env):
    # The base has no such file and has the directory: only the package rule
    # refuses it.
    fk = second_fork(tmp_path, env, head_files={CACHE: TEXT})
    res = make2(repo, fk, file=CACHE)
    assert res.returncode == 2
    assert "the second benchmark's file is in pkg/cache, the package of upstream's benchmark file" in res.stderr
    assert no_bundle(repo)


@pytest.mark.parametrize("file", ["pkg/metrics/./labels_bench_test.go", "pkg/cache/./y_test.go",
                                  "pkg/./cache/y_test.go", "_x/y_test.go", "pkg/_x/y_test.go"])
def test_refuses_a_path_with_a_dot_part(repo, tmp_path, env, file):
    # Every part begins with a letter or a digit: a '.' part would name
    # pkg/cache in another spelling, past the package rule, and a part that
    # begins with '_' is one the go tool ignores. Refused by the form check,
    # before the fork clone is read.
    fk = second_fork(tmp_path, env, head_files={SECOND: TEXT, CACHE: TEXT})
    res = make2(repo, fk, file=file)
    assert res.returncode == 2
    assert "the second benchmark's file must be the repository path of a _test.go file" in res.stderr
    assert no_bundle(repo)


@pytest.mark.parametrize("file", ["pkg/metrics/_labels_test.go", "pkg/metrics/.labels_test.go"])
def test_refuses_a_file_the_go_tool_ignores(repo, tmp_path, env, file):
    # The go tool ignores files whose names begin with '_' or '.': the
    # benchmark would never be built, and the paid run would stop.
    fk = second_fork(tmp_path, env, head_files={file: TEXT})
    res = make2(repo, fk, file=file)
    assert res.returncode == 2
    assert "the second benchmark's file must be the repository path of a _test.go file" in res.stderr
    assert no_bundle(repo)


def test_reads_the_fork_clone_with_cat_file_ls_tree_and_show_only(repo, tmp_path, env):
    # A git on PATH that logs each call and runs the real one. Two files: one
    # the base lacks (its directory is looked up), one it has (its blob is
    # read).
    real = shutil.which("git")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "git.log"
    (bindir / "git").write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\nexec "{real}" "$@"\n')
    (bindir / "git").chmod(0o755)
    same = "pkg/metrics/same_test.go"
    fk = second_fork(tmp_path, env, base_files={same: TEXT}, head_files={SECOND: TEXT})
    before = snapshot(fk[0])
    for file in (SECOND, same):
        res = make2(repo, fk, file=file, PATH=f"{bindir}:{repo[1]['PATH']}")
        assert res.returncode == 0, res.stderr
    calls = [ln for ln in log.read_text().splitlines() if ln.startswith(f"-C {fk[0]} ")]
    ops = {ln.split()[2] for ln in calls}
    assert {"cat-file", "ls-tree"} <= ops <= {"cat-file", "ls-tree", "show"}
    assert f"-C {fk[0]} cat-file -t {fk[1]}:pkg/metrics" in calls
    assert f"-C {fk[0]} cat-file blob {fk[1]}:{same}" in calls
    assert snapshot(fk[0]) == before


# ------------------------------------------------------- remaking a bundle


@pytest.mark.parametrize("case", ["form", "name", "no file", "no func", "base other", "cache", "no dir"])
@pytest.mark.parametrize("out", [None, "runs/mine.tar.gz"])
def test_a_refused_remake_with_the_option_leaves_no_older_bundle(repo, rich, case, out):
    extra = {"OUT": out} if out else {}
    path = repo[0] / (out or BUNDLE_OUT)
    res = make2(repo, rich, **extra)
    assert res.returncode == 0, res.stderr
    assert path.exists()
    file, name = {
        "form": ("pkg/x.go", NAME), "name": (SECOND, "TestX"), "no file": ("pkg/metrics/missing_test.go", NAME),
        "no func": (SECOND, "BenchmarkNone"), "base other": (OTHER, "BenchmarkOther"), "cache": (CACHE, NAME),
        "no dir": (NEWPKG, NAME),
    }[case]
    res = make2(repo, rich, file=file, name=name, **extra)
    assert res.returncode == 2
    assert not path.exists()


def test_a_refused_remake_without_the_option_leaves_no_second_bundle(repo, second):
    _, base, head = second
    assert make2(repo, second).returncode == 0
    res = make(repo, "pr", "pr1", base, "3" * 40, URL, AIBRIX_REPO=str(second[0]))
    assert res.returncode == 2
    assert no_bundle(repo)
