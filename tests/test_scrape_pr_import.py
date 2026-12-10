"""Tests of the import of a pull request's M1 archive (harness/scrapeimport.py,
docs/design.md 5.19), and of the table's roles (harness/scrapebench.py).

A pull request's archive is an M1 archive on upstream's sample whose BUNDLE
ends with `pull request`, `base`, `head` and `head url` lines (and
optionally `head ref`), and whose STATUS repeats the first three. The synthetic archives are built from
tests/test_scrapeimport.py's valid M1 stage; Go is faked as there."""

import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from harness import scrapebench as sb
from harness import scrapeimport as si
# The M1 import's fixtures and fakes (the autouse laptop_identity among them).
from tests.test_scrapeimport import (FakeTools, STAMP, _edit, build_stage, laptop_identity, pack,  # noqa: F401
                                     repo, write_sums)

ROOT = Path(__file__).resolve().parents[1]
COMMITTED = ROOT / "results" / "scrape"
BASE = "0a1b2c3d" + "4" * 32
HEAD = "9f8e7d6c" + "5" * 32
URL = "https://github.com/example/aibrix.git"
NAME = "pr1"
BASE_RUN, HEAD_RUN = f"m1-{BASE[:8]}", f"m1-{HEAD[:8]}"
ARCHIVE = f"rf-scrape-m1-{STAMP}.tar.gz"


def pr_meta(text: str, commit: str, role: str) -> str:
    """An M1 meta.txt of tests/test_scrapeimport.py as the runner writes it
    with M1_ROLES set: the commit's source, then its `role:` line."""
    source = si.HEAD_SOURCE if role == "head" else si.UPSTREAM_SOURCE
    lines = []
    for line in text.splitlines():
        if line.startswith("aibrix: "):
            lines += [f"aibrix: {commit}, {source}", f"role: {role}"]
        else:
            lines.append(line.replace("order 1d3b1b00 20865462", f"order {BASE[:8]} {HEAD[:8]}"))
    return "\n".join(lines) + "\n"


def build_pr_stage(root: Path, bundle_commit: str, repo_path: Path) -> Path:
    """A complete, valid pull-request `rf-scrape-result/`: the M1 stage of
    the pin and main, its runs moved to the base's and the head's."""
    stage = build_stage(root, bundle_commit, repo_path)
    for (old, commit), (new, role) in zip(si.expected_runs("").items(),
                                          ((BASE_RUN, "base"), (HEAD_RUN, "head"))):
        (stage / old).rename(stage / new)
        meta = stage / new / "meta.txt"
        meta.write_text(pr_meta(meta.read_text().replace(commit, BASE if role == "base" else HEAD),
                                BASE if role == "base" else HEAD, role))
    bundle = stage / "bundle" / "BUNDLE"
    bundle.write_text(bundle.read_text() + f"pull request: {NAME}\nbase: {BASE}\nhead: {HEAD}\nhead url: {URL}\n")
    _edit("STATUS", "payload: none\n", f"payload: none\npull request: {NAME}\nbase: {BASE}\nhead: {HEAD}\n")(stage)
    write_sums(stage)
    return stage


def make_pr_archive(tmp_path, repo, mutate=None) -> Path:
    path, commit = repo
    stage = build_pr_stage(tmp_path / "machine", commit, path)
    if mutate:
        mutate(stage)
        write_sums(stage)
    return pack(stage, tmp_path / ARCHIVE)


def do_import(repo, archive, tools=None):
    path, _ = repo
    si.import_archive(archive, path, path / "results" / "scrape", path.parent / "aibrix", run=tools or FakeTools())


def tree(repo) -> list[str]:
    """Every path under results/scrape/, relative to it."""
    results = repo[0] / "results" / "scrape"
    return sorted(p.relative_to(results).as_posix() for p in results.rglob("*")) if results.exists() else []


@pytest.fixture
def table_fake(monkeypatch):
    """write_shares and table replaced as in tests/test_scrapeimport.py, but
    the table records its roles too."""
    calls = []

    def write_shares(run: Path) -> int:
        (run / "shares-check.txt").write_text("ok cpu fake\n")
        (run / "shares.json").write_text(json.dumps({"cpu": {"focus_total": 3549}}))
        return 0

    def table(dirs, roles=None) -> str:
        calls.append(([Path(d).name for d in dirs], roles))
        return "# M1 table (fake)\n"

    monkeypatch.setattr(si.scrapebench, "write_shares", write_shares)
    monkeypatch.setattr(si.scrapebench, "table", table)
    return calls


# --- A pull request's archive ---------------------------------------------------

def test_a_pull_request_archive_is_placed_under_its_name(tmp_path, repo, table_fake, capsys):
    tools = FakeTools()
    do_import(repo, make_pr_archive(tmp_path, repo), tools)

    results = repo[0] / "results" / "scrape"
    assert sorted(p.name for p in results.iterdir()) == [NAME]
    assert sorted(p.name for p in (results / NAME).iterdir()) == [BASE_RUN, HEAD_RUN, "m1-compare.txt",
                                                                  "m1-table.md"]
    # benchstat's columns are base and head, base first.
    assert (results / NAME / "m1-compare.txt").read_text() == \
        f"benchstat (fake) base={BASE_RUN}/raw.txt head={HEAD_RUN}/raw.txt\n"
    # No roles passed: the table reads them from meta.txt, as the CLI does.
    assert table_fake == [([BASE_RUN, HEAD_RUN], None)]
    # Both commits are looked up and exported, base first; the pin and main never.
    exported = [c[-1] for c, _, _ in tools.calls if c[:2] == ["git", "-C"] and c[3] == "archive"]
    assert exported == [BASE, HEAD]
    for run, commit in ((BASE_RUN, BASE), (HEAD_RUN, HEAD)):
        assert f"aibrix: {commit}, exported with git archive" in (results / NAME / run / "list-meta.txt").read_text()
    # The fork's URL stays in bundle/BUNDLE: in no placed file, nor in the output.
    for p in (results / NAME).rglob("*"):
        if p.is_file():
            assert b"github.com/example" not in p.read_bytes(), p
    out = capsys.readouterr().out
    assert "github.com/example" not in out
    assert f"pull request {NAME}: base {BASE}, head {HEAD}" in out


def test_the_real_table_of_a_pull_request_names_base_and_head_without_upstream(tmp_path, repo, monkeypatch,
                                                                                capsys):
    """The import with the real table, on the committed runs' raw.txt,
    benchstat.csv and shares.json: headings (base) and (head), and no #3455
    numbers (they sit beside the pin only)."""
    sources = {BASE_RUN: COMMITTED / "m1-1d3b1b00", HEAD_RUN: COMMITTED / "m1-20865462"}

    def mutate(stage):
        for run, src in sources.items():
            shutil.copy(src / "raw.txt", stage / run / "raw.txt")

    def write_shares(run: Path) -> int:
        shutil.copy(sources[run.name] / "shares.json", run / "shares.json")
        return 0

    class Tools(FakeTools):
        def __call__(self, cmd, cwd=None, env=None):
            if cmd[:4] == ["go", "run", si.BENCHSTAT, "-format"]:
                self.calls.append((cmd, cwd, env or {}))
                return subprocess.CompletedProcess(cmd, 0, (sources[cwd.name] / "benchstat.csv").read_bytes(), b"")
            return super().__call__(cmd, cwd, env)

    monkeypatch.setattr(si.scrapebench, "write_shares", write_shares)
    do_import(repo, make_pr_archive(tmp_path, repo, mutate), Tools())
    text = (repo[0] / "results" / "scrape" / NAME / "m1-table.md").read_text()
    headings = [line for line in text.splitlines() if line.startswith("### ")]
    assert headings == [f"### {BASE_RUN} (base)", f"### {HEAD_RUN} (head)"]
    assert "Upstream's numbers" not in text
    assert f"- aibrix: {HEAD}, {si.HEAD_SOURCE}" in text
    # The command the preamble names, run on the placed run directories,
    # gives the placed table byte for byte.
    placed = repo[0] / "results" / "scrape" / NAME
    capsys.readouterr()
    sb.main(["table", str(placed / BASE_RUN), str(placed / HEAD_RUN)])
    assert capsys.readouterr().out == text


def test_expected_runs_of_a_pull_request_are_base_then_head():
    pr = {"name": NAME, "base": BASE, "head": HEAD}
    assert list(si.expected_runs("", "m1", pr).items()) == [(BASE_RUN, BASE), (HEAD_RUN, HEAD)]
    assert si.runs_of_steps([("m1", "")], pr) == {BASE_RUN: ("m1", BASE), HEAD_RUN: ("m1", HEAD)}
    # Without a pull request: the pin and main, as before.
    assert list(si.expected_runs("").items()) == [(f"m1-{si.PIN[:8]}", si.PIN), (f"m1-{si.MAIN[:8]}", si.MAIN)]


# --- Refused pull-request archives: nothing placed ------------------------------

def _bundle(old, new):
    return _edit("bundle/BUNDLE", old, new)


def _status(old, new):
    return _edit("STATUS", old, new)


def _both(old, new):
    """The same change in BUNDLE and STATUS, so that only the value's own
    check can refuse it."""
    def mutate(stage):
        _bundle(old, new)(stage)
        _status(old, new)(stage)
    return mutate


def _head_meta(old, new):
    return _edit(f"{HEAD_RUN}/meta.txt", old, new)


def _base_meta(old, new):
    return _edit(f"{BASE_RUN}/meta.txt", old, new)


OTHER = "7" * 40


@pytest.mark.parametrize("mutate,match", [
    # STATUS against BUNDLE.
    (_status(f"base: {BASE}", f"base: {OTHER}"), "STATUS: base"),
    (_status(f"head: {HEAD}", f"head: {OTHER}"), "STATUS: head"),
    (_status(f"pull request: {NAME}", "pull request: pr2"), "STATUS: pull request"),
    (_status(f"pull request: {NAME}\nbase: {BASE}\nhead: {HEAD}\n", ""), "STATUS: pull request"),
    (_bundle(f"pull request: {NAME}\nbase: {BASE}\nhead: {HEAD}\nhead url: {URL}\n", ""),
     "STATUS names a pull request"),
    # All four lines, each once.
    (_bundle(f"head url: {URL}\n", ""), "needs each of"),
    (_bundle(f"base: {BASE}\n", f"base: {BASE}\nbase: {BASE}\n"), "needs each of"),
    # The name.
    (_both(f"pull request: {NAME}", "pull request: PR1"), "expected pr<number>"),
    (_both(f"pull request: {NAME}", "pull request: pr"), "expected pr<number>"),
    (_both(f"pull request: {NAME}", "pull request: pr1/x"), "expected pr<number>"),
    # The commits.
    (_both(f"base: {BASE}", f"base: {BASE.upper()}"), "base .* is not a 40-character"),
    (_both(f"head: {HEAD}", f"head: {HEAD[:39]}"), "head .* is not a 40-character"),
    (_both(f"head: {HEAD}", f"head: {BASE}"), "share their first 8 characters"),
    (_both(f"head: {HEAD}", f"head: {BASE[:8]}{'6' * 32}"), "share their first 8 characters"),
    # The fork's URL.
    (_bundle(URL, "http://github.com/example/aibrix.git"), "head url"),
    (_bundle(URL, "https://gitlab.com/example/aibrix.git"), "head url"),
    (_bundle(URL, URL + "?ref=x"), "head url"),
    (_bundle(URL, "https://user:token@github.com/example/aibrix.git"), "head url"),
    (_bundle(URL, "https://github.com/example/aibrix/extra"), "head url"),
    (_bundle(URL, "https://github.com/example/.."), "head url"),
    (_bundle(URL, "https://github.com/-example/aibrix.git"), "head url"),
    # The run's meta.txt: the head's source names only the fork, the base's upstream.
    (_head_meta(si.HEAD_SOURCE, si.UPSTREAM_SOURCE), "aibrix .*, expected"),
    (_head_meta(si.HEAD_SOURCE, f"fetched from {URL} (depth 1), exported with git archive"), "aibrix .*, expected"),
    (_base_meta(si.UPSTREAM_SOURCE, si.HEAD_SOURCE), "aibrix .*, expected"),
    (_head_meta(f"aibrix: {HEAD}", f"aibrix: {BASE}"), "is not " + HEAD),
    # The role.
    (_head_meta("role: head", "role: base"), "role \\['base'\\], expected \\['head'\\]"),
    (_base_meta("role: base\n", ""), "role None, expected \\['base'\\]"),
    (_base_meta("role: base\n", "role: base\nrole: base\n"), "role \\['base', 'base'\\]"),
])
def test_a_wrong_pull_request_archive_is_refused(tmp_path, repo, table_fake, mutate, match):
    with pytest.raises(si.Stop, match=match) as e:
        do_import(repo, make_pr_archive(tmp_path, repo, mutate))
    assert e.value.code == 2
    assert tree(repo) == []


def test_a_refused_url_is_not_printed(tmp_path, repo, table_fake):
    bad = "https://user:token@github.com/example/aibrix.git"
    with pytest.raises(si.Stop) as e:
        do_import(repo, make_pr_archive(tmp_path, repo, _bundle(URL, bad)))
    assert "token" not in str(e.value) and "example" not in str(e.value)


@pytest.mark.parametrize("measurement,payload", [("session", "none"), ("m2", "none"),
                                                 ("m1", "bench/testdata/vllm-0.34-cpu-metrics/payload-load.txt")])
def test_pull_request_lines_need_m1_on_upstreams_sample(tmp_path, repo, table_fake, measurement, payload):
    """BUNDLE and STATUS agree on the measurement and the payload, so that only
    the pull request's own check refuses them."""
    def mutate(stage):
        for f, key in (("bundle/BUNDLE", "measurements"), ("STATUS", "measurement")):
            _edit(f, f"{key}: m1\n", f"{key}: {measurement}\n")(stage)
            _edit(f, "payload: none\n", f"payload: {payload}\n")(stage)
    with pytest.raises(si.Stop, match="M1 on upstream's sample only") as e:
        do_import(repo, make_pr_archive(tmp_path, repo, mutate))
    assert e.value.code == 2
    assert tree(repo) == []


def test_an_archive_without_pull_request_lines_still_holds_the_pin_and_main(tmp_path, repo, table_fake):
    """The old M1 archive: placed directly under results/scrape/, compared as
    pin and main, and its table called without roles (the default)."""
    path, commit = repo
    stage = build_stage(tmp_path / "machine", commit, path)
    do_import(repo, pack(stage, tmp_path / ARCHIVE))
    assert sorted(p.name for p in (path / "results" / "scrape").iterdir()) == \
        ["m1-1d3b1b00", "m1-20865462", "m1-compare.txt", "m1-table.md"]
    assert table_fake == [(["m1-1d3b1b00", "m1-20865462"], None)]


# --- The head's ref, and upstream as the head url ---------------------------------

REF = "refs/pull/3653/head"
REF_SOURCE = f"fetched from {si.UPSTREAM_URL} as {REF} (depth 1), exported with git archive"


def _head_from(url, ref, source):
    """BUNDLE's head url (and ref) changed, and the head's meta.txt as the
    machine writes it for them."""
    def mutate(stage):
        _bundle(f"head url: {URL}\n", f"head url: {url}\n" + (f"head ref: {ref}\n" if ref else ""))(stage)
        _head_meta(si.HEAD_SOURCE, source)(stage)
    return mutate


@pytest.mark.parametrize("url,ref,source", [
    (si.UPSTREAM_URL, REF, REF_SOURCE),
    (si.UPSTREAM_URL, None, si.UPSTREAM_SOURCE),
    (URL, "refs/heads/example-branch", si.HEAD_SOURCE),
])
def test_the_heads_source_follows_the_url_and_the_ref(tmp_path, repo, table_fake, url, ref, source):
    do_import(repo, make_pr_archive(tmp_path, repo, _head_from(url, ref, source)))
    meta = (repo[0] / "results" / "scrape" / NAME / HEAD_RUN / "meta.txt").read_text()
    assert f"aibrix: {HEAD}, {source}\nrole: head\n" in meta
    # A fork's branch is in no placed file.
    for p in (repo[0] / "results" / "scrape").rglob("*"):
        if p.is_file():
            assert b"example" not in p.read_bytes(), p


@pytest.mark.parametrize("mutate,match", [
    # The head's text must follow the url and the ref.
    (_head_from(si.UPSTREAM_URL, REF, si.HEAD_SOURCE), "aibrix .*, expected"),
    (_head_from(si.UPSTREAM_URL, REF, si.UPSTREAM_SOURCE), "aibrix .*, expected"),
    (_head_from(si.UPSTREAM_URL, None, REF_SOURCE), "aibrix .*, expected"),
    (_head_from(URL, REF, REF_SOURCE), "aibrix .*, expected"),
    # The ref's own form.
    (_head_from(URL, "pull/1/head", si.HEAD_SOURCE), "head ref is not"),
    (_head_from(URL, "refs/pull/../head", si.HEAD_SOURCE), "head ref is not"),
    (_head_from(URL, "refs//x", si.HEAD_SOURCE), "head ref is not"),
    (_head_from(URL, "refs/heads/x/", si.HEAD_SOURCE), "head ref is not"),
    (_head_from(URL, "refs/heads/x.", si.HEAD_SOURCE), "head ref is not"),
    (_head_from(URL, "refs/heads/x.lock", si.HEAD_SOURCE), "head ref is not"),
    (_head_from(URL, "refs/heads/a~1", si.HEAD_SOURCE), "head ref is not"),
    (_bundle(f"head url: {URL}\n", f"head url: {URL}\nhead ref: {REF}\nhead ref: {REF}\n"), "2 head ref lines"),
])
def test_a_wrong_head_ref_is_refused(tmp_path, repo, table_fake, mutate, match):
    with pytest.raises(si.Stop, match=match) as e:
        do_import(repo, make_pr_archive(tmp_path, repo, mutate))
    assert e.value.code == 2
    assert tree(repo) == []


def test_a_head_ref_without_a_pull_request_is_refused(tmp_path, repo, table_fake):
    path, commit = repo
    stage = build_stage(tmp_path / "machine", commit, path)
    _edit("bundle/BUNDLE", "payload: none\n", f"payload: none\nhead ref: {REF}\n")(stage)
    write_sums(stage)
    with pytest.raises(si.Stop, match="a head ref without a pull request") as e:
        do_import(repo, pack(stage, tmp_path / ARCHIVE))
    assert e.value.code == 2
    assert tree(repo) == []


# --- The table's roles, on the committed runs ------------------------------------

def test_the_committed_tables_are_reproduced_byte_for_byte():
    """The default (no roles) gives the committed tables exactly."""
    assert sb.table([COMMITTED / "m1-1d3b1b00", COMMITTED / "m1-20865462"]) == \
        (COMMITTED / "m1-table.md").read_text()
    assert sb.table([COMMITTED / "m1-20865462-payload-load"]) == \
        (COMMITTED / "m1-payload-load-table.md").read_text()
    # The pin's and main's roles given explicitly change nothing.
    assert sb.table([COMMITTED / "m1-1d3b1b00", COMMITTED / "m1-20865462"], roles=["pin", "main"]) == \
        (COMMITTED / "m1-table.md").read_text()


def test_explicit_roles_name_the_headings_and_drop_the_upstream_block():
    text = sb.table([COMMITTED / "m1-1d3b1b00", COMMITTED / "m1-20865462"], roles=["base", "head"])
    assert [line for line in text.splitlines() if line.startswith("### ")] == \
        ["### m1-1d3b1b00 (base)", "### m1-20865462 (head)"]
    assert "Upstream's numbers" not in text
    assert "Upstream's numbers" in (COMMITTED / "m1-table.md").read_text()  # the pin's run has them


def test_role_lines_in_meta_name_the_headings_of_the_cli_table(tmp_path, capsys):
    """A pull request whose base is the pin and head is main: with the
    runner's `role:` lines, the CLI's table names base and head, not pin and
    main, and has no #3455 block; it equals the table with explicit roles."""
    dirs = []
    for name, role in (("m1-1d3b1b00", "base"), ("m1-20865462", "head")):
        shutil.copytree(COMMITTED / name, tmp_path / name)
        meta = tmp_path / name / "meta.txt"
        meta.write_text("".join(line + (f"role: {role}\n" if line.startswith("aibrix: ") else "")
                                for line in meta.read_text().splitlines(keepends=True)))
        dirs.append(tmp_path / name)
    sb.main(["table"] + [str(d) for d in dirs])
    text = capsys.readouterr().out
    assert [line for line in text.splitlines() if line.startswith("### ")] == \
        ["### m1-1d3b1b00 (base)", "### m1-20865462 (head)"]
    assert "(pin)" not in text and "(main)" not in text
    assert "Upstream's numbers" not in text
    assert text == sb.table(dirs) == sb.table(dirs, roles=["base", "head"])


def test_roles_must_match_the_directories():
    with pytest.raises(ValueError, match="1 roles for 2 run directories"):
        sb.table([COMMITTED / "m1-1d3b1b00", COMMITTED / "m1-20865462"], roles=["base"])


def test_the_source_texts_are_the_machines():
    """The importer checks meta.txt against the texts the machine writes:
    the head's from bench/vm/bootstrap.sh, upstream's from the runner."""
    bootstrap = (ROOT / "bench" / "vm" / "bootstrap.sh").read_text()
    runner = (ROOT / "bench" / "run-scrape-bench.sh").read_text()
    assert f'\nHEAD_SOURCE="{si.HEAD_SOURCE}"\n' in bootstrap
    assert f'\nAIBRIX_URL={si.UPSTREAM_URL}\n' in bootstrap
    # head_source's upstream-with-a-ref text, as bootstrap.sh writes it.
    assert 'echo "fetched from $AIBRIX_URL as $PR_HEAD_REF (depth 1), exported with git archive"' in bootstrap
    assert f'  SOURCE_TEXT="{si.UPSTREAM_SOURCE}"\n' in runner


# --- End to end on the laptop: maker, the machine's two scripts, import -----------

@pytest.mark.skipif(any(shutil.which(t) is None for t in ("bash", "git", "sha256sum", "perl")),
                    reason="needs bash, git, sha256sum and perl")
@pytest.mark.parametrize("url,ref", [(URL, None), (si.UPSTREAM_URL, REF)], ids=["fork", "upstream-ref"])
def test_a_pull_request_from_the_maker_through_the_runner_is_imported(tmp_path, table_fake, url, ref):
    """The real maker (`pr` mode) against stand-ins of this repository and of
    the fork clone; bootstrap.sh's own check_pull_request and head_source on
    the bundle's BUNDLE; the bundled M1 runner, run to its end with the base
    and head against the fork stand-in (real git and sha256sum; uname, go
    and date stood in); then the import of the stage, with Go faked. STATUS,
    steps.txt, console.log and machine.txt are written here, as the
    machine's finish() would (tests/test_scrape_pr_vm.py checks those)."""
    from tests import test_scrape_pr_bundle as pb
    from tests import test_scrape_pr_vm as pv

    env = {k: v for k, v in os.environ.items()
           if k not in ("OUT", "GIT_DIR", "GIT_WORK_TREE", "AIBRIX_REPO")}
    (tmp_path / "home").mkdir()
    env.update(HOME=str(tmp_path / "home"), GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="Test Person", GIT_AUTHOR_EMAIL="person@example.invalid",
               GIT_COMMITTER_NAME="Test Person", GIT_COMMITTER_EMAIL="person@example.invalid")

    # The fork clone's stand-in: upstream's two files at the base, a change elsewhere at the head.
    fork = tmp_path / "aibrix"
    fork.mkdir()
    pb.git(fork, "-c", "init.defaultBranch=main", "init", "-q", env=env)
    base = pb.commit_files(fork, {pb.BENCH_FILE: pb.BENCH_TEXT, pb.SAMPLE: pb.SAMPLE_TEXT,
                                  "pkg/cache/types.go": "package cache\n"}, "base", env)
    head = pb.commit_files(fork, {"pkg/cache/types.go": "package cache\n// the fix\n"}, "head", env)
    assert base[:8] != head[:8]

    # This repository's stand-in, with the real maker and the runner pinned to the fake files.
    repo_path = tmp_path / "repo"
    repo_path.mkdir()
    pb.git(repo_path, "-c", "init.defaultBranch=main", "init", "-q", env=env)
    pb.git(repo_path, "config", "user.name", "Test Person", env=env)
    pb.git(repo_path, "config", "user.email", "person@example.invalid", env=env)
    files = {f: f"# fake content of {f}\n" for f in pb.M1_FILES + pb.M2_FILES + pb.M3_FILES + [pb.PAYLOAD]}
    files["bench/run-scrape-bench.sh"] = pb.runner_text()
    files["bench/make-scrape-bundle.sh"] = pb.MAKER.read_text()
    files["bench/vm/bootstrap.sh"] = pv.BOOT.read_text()
    bundle_commit = pb.commit_files(repo_path, files, "fake files", env)

    # 1. The maker.
    made = subprocess.run(["bash", "bench/make-scrape-bundle.sh", "pr", NAME, base, head, url]
                          + ([ref] if ref else []),
                          cwd=repo_path, env={**env, "AIBRIX_REPO": str(fork)}, capture_output=True, text=True)
    assert made.returncode == 0, made.stderr
    assert f"The import places the pull request's runs under results/scrape/{NAME}/." in made.stdout
    upload = tmp_path / "upload"
    with tarfile.open(repo_path / "runs" / f"rf-scrape-bundle-{NAME}.tar.gz") as t:
        t.extractall(upload, filter="data")
    bundle_dir = upload / "rf-scrape-bundle"
    bundle_text = (bundle_dir / "BUNDLE").read_text()
    assert bundle_text.endswith(f"pull request: {NAME}\nbase: {base}\nhead: {head}\nhead url: {url}\n"
                                + (f"head ref: {ref}\n" if ref else ""))

    # 2. bootstrap.sh reads BUNDLE and names the head's source, as run_runner passes it.
    res = pv.sh('check_pull_request "$F"; echo "$PR_NAME $PR_BASE $PR_HEAD"; head_source',
                F=bundle_dir / "BUNDLE")
    assert res.returncode == 0, res.stderr
    pr_line, source = res.stdout.splitlines()
    assert pr_line == f"{NAME} {base} {head}"
    assert source == (si.HEAD_SOURCE if url == URL else REF_SOURCE)

    # 3. The bundled M1 runner, base first, with the roles.
    stub = tmp_path / "stub"
    stub.mkdir()
    (tmp_path / "cpu.src").write_bytes(build_profile())
    binary = pv.FAKE_BINARY.replace('echo profile > "$cpu"; echo profile > "$mem"',
                                    f'cp "{tmp_path}/cpu.src" "$cpu"; cp "{tmp_path}/cpu.src" "$mem"')
    (tmp_path / "fake-binary").write_text(binary)
    stubs = {
        "uname": 'case "$1" in -s) echo Linux ;; -m) echo x86_64 ;; *) echo Linux ;; esac\n',
        "date": 'case "$*" in *%Y*) echo 2026-12-10T00:00:00Z ;; *) echo 00:00:00Z ;; esac\n',
        "go": ('case "$1" in\n'
               '  version) if [ $# = 1 ]; then echo "go version go1.22.6 linux/amd64"; '
               'else echo "$2: go1.22.6"; fi ;;\n'
               '  env) case "$2" in GOFLAGS) echo -modcacherw ;; CGO_ENABLED) echo 0 ;; esac ;;\n'
               '  test) while [ "$1" != -o ]; do shift; done\n'
               f'        cp "{tmp_path}/fake-binary" "$2"; chmod +x "$2" ;;\n'
               '  tool) echo "Showing nodes accounting for 2500"; echo "Type: samples"; '
               'echo "Duration: 60s, Total samples = 2500 (100.00%)" ;;\n'
               '  *) exit 1 ;;\n'
               'esac\n'),
    }
    for name, body in stubs.items():
        (stub / name).write_text("#!/bin/bash\n" + body)
        (stub / name).chmod(0o755)
    real = ":".join(str(Path(shutil.which(t)).parent) for t in ("git", "sha256sum"))
    (tmp_path / "common.sh").write_text('rf_state() { echo "load 0.00, apt 0"; }\n'
                                        'rf_wait_idle() { echo idle; return 0; }\n')
    (tmp_path / "machine.txt").write_text(pv.MACHINE)
    (tmp_path / "lscpu.txt").write_text("Architecture: x86_64\n")
    stage = tmp_path / "machine" / "rf-scrape-result"
    stage.mkdir(parents=True)
    ran = subprocess.run(
        ["bash", str(bundle_dir / "bench" / "run-scrape-bench.sh")],
        env={"PATH": f"{stub}:{real}:/usr/bin:/bin", "HOME": str(tmp_path / "home"), "AIBRIX": str(fork),
             "COMMITS": f"{base} {head}", "OUT_PARENT": str(stage), "WORK": str(tmp_path / "work"),
             "HARNESS_COMMIT": bundle_commit, "MACHINE_FILE": str(tmp_path / "machine.txt"),
             "LSCPU_FILE": str(tmp_path / "lscpu.txt"), "RF_COMMON": str(tmp_path / "common.sh"),
             "M1_ROLES": "base head", "M1_HEAD_SOURCE": source},
        capture_output=True, text=True, timeout=120)
    assert ran.returncode == 0, ran.stderr
    base_run, head_run = f"m1-{base[:8]}", f"m1-{head[:8]}"
    assert sorted(p.name for p in stage.iterdir()) == sorted([base_run, head_run])
    for run, c, role, src in ((base_run, base, "base", si.UPSTREAM_SOURCE), (head_run, head, "head", source)):
        lines = (stage / run / "meta.txt").read_text().splitlines()
        assert lines[1:3] == [f"aibrix: {c}, {src}", f"role: {role}"]

    # The rest of the archive, as finish() packs it.
    (stage / "STATUS").write_text("\n".join([
        "status: ok", "measurement: m1", "payload: none", f"pull request: {NAME}", f"base: {base}",
        f"head: {head}", "step: done", "exit: 0 (done)", f"bundle commit: {bundle_commit}",
        "started: 2026-12-10T00:00:00Z  ended: 2026-12-10T00:30:00Z", "privacy: ok",
        "console privacy: ok"]) + "\n")
    for name in ("steps.txt", "console.log"):
        (stage / name).write_text(f"{name} of the run\n")
    shutil.copy(tmp_path / "machine.txt", stage / "machine.txt")
    shutil.copy(tmp_path / "lscpu.txt", stage / "lscpu.txt")
    (stage / "bundle").mkdir()
    for name in ("BUNDLE", "SHA256SUMS"):
        shutil.copy(bundle_dir / name, stage / "bundle" / name)
    write_sums(stage)
    archive = pack(stage, tmp_path / ARCHIVE)

    # 4. The import, against the maker's repository.
    tools = FakeTools()
    si.import_archive(archive, repo_path, repo_path / "results" / "scrape", fork, run=tools)
    results = repo_path / "results" / "scrape"
    assert sorted(p.name for p in results.iterdir()) == [NAME]
    assert sorted(p.name for p in (results / NAME).iterdir()) == sorted([base_run, head_run, "m1-compare.txt",
                                                                         "m1-table.md"])
    assert (results / NAME / "m1-compare.txt").read_text() == \
        f"benchstat (fake) base={base_run}/raw.txt head={head_run}/raw.txt\n"
    assert table_fake == [([base_run, head_run], None)]
    assert (results / NAME / head_run / "meta.txt").read_text().splitlines()[1:3] == \
        [f"aibrix: {head}, {source}", "role: head"]
    # The fork owner's login, not only the URL: in no placed file.
    owner = b"example" if url == URL else b"github.com/example"
    for p in results.rglob("*"):
        if p.is_file():
            assert owner not in p.read_bytes(), p


def build_profile() -> bytes:
    """A profile whose string table holds the worker, as the scrub reads it."""
    from tests.test_scrapeimport import BINARY_PATH, profile_with
    return profile_with(BINARY_PATH, "github.com/vllm-project/aibrix/pkg/cache.(*Store).worker")
