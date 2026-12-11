"""Tests of harness/wrapup/common.py and the command line of harness.wrapup.

None of them needs runs/: the summaries are hand-made, the run files are
written into tmp_path, and the experiment modules are replaced by fakes."""

import getpass
import json
import socket
import subprocess
import sys
import types
from pathlib import Path

import pytest

from harness.scrapeimport import whole_word
from harness.wrapup import common
from harness.wrapup import __main__ as cli
from harness.wrapup.common import Stop, Worklog

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def fixed_identity(monkeypatch):
    """The privacy check refuses the machine's user name as a whole word, case
    ignored. On GitHub's runners the user is `runner`, a whole word in harness
    names such as harness.lost.Runner, so the tests fix the user and host."""
    monkeypatch.setattr(getpass, "getuser", lambda: "zz-test-user")
    monkeypatch.setattr(socket, "gethostname", lambda: "zz-test-host")


def sample(experiment="restart", **over) -> dict:
    data = {
        "experiment": experiment,
        "finding": "the gateway routes on stale entries until the first event batch",
        "headline": [{"text": "1 over-estimate per restart in 3 of 3 runs", "value": 1, "runs": 3,
                      "source": "harness.summarize.sequential_row(rows)", "worklog": "WORKLOG.md@abc1234:2906"}],
        "runs": 3,
        "aibrix": ["5eb34877ee6330bd781ac02773ae0f1341e25cad"],
        "harness": [],
        "hardware": "CPU engines on a laptop VM, no GPU",
        "hardware_source": "WORKLOG.md@abc1234:2911",
        "run_files": [{"name": "runs/a.jsonl", "sha256": "0" * 64, "bytes": 12}],
        "command": common.command(experiment),
        "differences": [],
        "derived": [{"text": "a window of 1.9 s", "method": "t1 - t0 of the stored stamps",
                     "worklog": "WORKLOG.md@abc1234:2022"}],
    }
    data.update(over)
    return data


def git_user_name() -> str:
    out = subprocess.run(["git", "-C", str(REPO), "config", "user.name"], capture_output=True, text=True)
    return out.stdout.strip()


# --- privacy -----------------------------------------------------------------

def test_privacy_clean_text_passes():
    assert common.privacy_problems(common.summary_json(sample())) == []
    assert common.privacy_problems(common.summary_markdown(sample())) == []


def test_privacy_refuses_ipv4_without_printing_it():
    planted = "gateway at " + ".".join(["10", "244", "0", "17"])
    problems = common.privacy_problems("ok\n" + planted)
    assert problems == ["line 2: IPv4 address"]
    assert "244" not in " ".join(problems)


def test_privacy_refuses_users_path():
    problems = common.privacy_problems("log in /" + "Users/someone/run.log")
    assert any("/Users/" in p and p.startswith("line 1:") for p in problems)


def test_privacy_refuses_git_user_name():
    name = git_user_name()
    if len(name) < 3:
        pytest.skip("git user.name is not set or shorter than 3 characters")
    problems = common.privacy_problems(f"pushed by {name} today")
    assert "line 1: git user.name" in problems
    assert name not in " ".join(problems)


def test_privacy_version_numbers_are_not_addresses():
    assert common.privacy_problems("vLLM 0.34.0, image v0.34.0-arm64, 0.04 to 0.62 s") == []


# --- run files ---------------------------------------------------------------

def test_run_file_entry_and_sha256(tmp_path):
    (tmp_path / "runs").mkdir()
    f = tmp_path / "runs" / "x.jsonl"
    f.write_bytes(b"abc")
    entry = common.run_file_entry(f, repo=tmp_path)
    assert entry == {"name": "runs/x.jsonl", "bytes": 3,
                     "sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"}
    assert common.run_file_entry("runs/x.jsonl", repo=tmp_path) == entry


def test_run_file_entry_outside_repository(tmp_path):
    (tmp_path / "repo").mkdir()
    f = tmp_path / "x.jsonl"
    f.write_bytes(b"")
    with pytest.raises(Stop) as e:
        common.run_file_entry(f, repo=tmp_path / "repo")
    assert e.value.code == 2


def test_resolve_run_files_globs_sorted_and_missing(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    for n in ("b.jsonl", "a.jsonl", "c.txt"):
        (runs / n).write_text("{}\n")
    got = common.resolve_run_files(["runs/*.jsonl", "runs/c.txt", "runs/a.jsonl"], repo=tmp_path)
    assert [p.name for p in got] == ["a.jsonl", "b.jsonl", "c.txt"]
    with pytest.raises(Stop) as e:
        common.resolve_run_files(["runs/a.jsonl", "runs/gone.jsonl", "runs/none-*.jsonl"], repo=tmp_path)
    assert e.value.code == 2
    assert "runs/gone.jsonl" in str(e.value) and "runs/none-*.jsonl (no match)" in str(e.value)


# --- write_summary -----------------------------------------------------------

def test_write_summary_writes_both_files(tmp_path):
    out = tmp_path / "results" / "restart"
    written = common.write_summary("restart", sample(), out, repo=tmp_path)
    assert sorted(p.name for p in written) == ["summary.json", "summary.md"]
    assert json.loads((out / "summary.json").read_text()) == sample()
    md = (out / "summary.md").read_text()
    for part in ("# Summary: restart", "1 over-estimate per restart", "WORKLOG.md@abc1234:2906", "runs/a.jsonl",
                 "0" * 64, common.command("restart"), "WORKLOG.md@abc1234:2911", "a window of 1.9 s",
                 "`git show <commit>:WORKLOG.md`"):
        assert part in md


def test_summary_json_is_stable(tmp_path):
    a, b = sample(), dict(reversed(list(sample().items())))
    text = common.summary_json(a)
    assert text == common.summary_json(b)
    assert text.endswith("}\n") and not text.endswith("\n\n")
    assert text == json.dumps(a, sort_keys=True, indent=2) + "\n"
    out = tmp_path / "s"
    common.write_summary("restart", a, out, repo=tmp_path)
    first = (out / "summary.json").read_bytes(), (out / "summary.md").read_bytes()
    common.write_summary("restart", b, out, force=True, repo=tmp_path)
    assert ((out / "summary.json").read_bytes(), (out / "summary.md").read_bytes()) == first


def test_write_summary_refuses_existing_directory(tmp_path):
    out = tmp_path / "restart"
    out.mkdir()
    with pytest.raises(Stop) as e:
        common.write_summary("restart", sample(), out, repo=tmp_path)
    assert e.value.code == 2
    assert list(out.iterdir()) == []
    common.write_summary("restart", sample(), out, force=True, repo=tmp_path)
    assert (out / "summary.json").exists()


def test_write_summary_privacy_refusal_writes_nothing(tmp_path):
    out = tmp_path / "restart"
    bad = sample(hardware="node at " + ".".join(["192", "168", "1", "5"]))
    with pytest.raises(Stop) as e:
        common.write_summary("restart", bad, out, repo=tmp_path)
    assert e.value.code == 2
    assert "IPv4 address" in str(e.value) and "168" not in str(e.value)
    assert not out.exists()


def test_write_summary_refuses_bad_shape(tmp_path):
    out = tmp_path / "restart"
    for bad in (sample(experiment="eviction"),
                sample(command="other"),
                sample(runs="3"),
                sample(headline=[{"text": "x", "value": 1}]),
                sample(headline=[]),
                sample(headline=[dict(sample()["headline"][0], worklog="WORKLOG.md:2906")]),
                sample(headline=[dict(sample()["headline"][0], worklog="WORKLOG.md@abc1234:x")]),
                sample(derived=[dict(sample()["derived"][0], worklog="WORKLOG.md@ABC1234:1")]),
                sample(run_files=[{"name": "runs/a", "sha256": "xyz", "bytes": 1}]),
                {k: v for k, v in sample().items() if k != "derived"},
                sample(extra=1)):
        with pytest.raises(Stop) as e:
            common.write_summary("restart", bad, out, repo=tmp_path)
        assert e.value.code == 2
    assert not out.exists()


def test_write_summary_checks_the_markdown_too(tmp_path, monkeypatch):
    """A name right after a newline inside a string: summary.json writes the
    newline as backslash-n, so the whole-word pattern misses it there; only
    the check of summary.md finds it."""
    monkeypatch.setattr(common, "privacy_patterns", lambda repo=common.REPO: [("planted name", whole_word("plantedname"))])
    data = sample(differences=["first line\nplantedname second"])
    assert common.privacy_problems(common.summary_json(data)) == []
    with pytest.raises(Stop) as e:
        common.write_summary("restart", data, tmp_path / "out", repo=tmp_path)
    assert e.value.code == 2 and "summary.md:line" in str(e.value) and "planted name" in str(e.value)
    assert "plantedname" not in str(e.value) and not (tmp_path / "out").exists()


def test_empty_aibrix_is_rendered_as_none_listed():
    md = common.summary_markdown(sample(aibrix=[]))
    assert "- AIBrix (the gateway that ran): none listed (see the differences above)" in md


# --- WORKLOG.md citations -------------------------------------------------------

WL = "\n".join(["# Worklog", "", "## 2026-12-10 — Newer", "", "- the anchor, quoted again", "",
                 "## 2026-12-08 — Older", "", "- the anchor", "- other", "", "## 2026-12-01 — Oldest", ""])


def test_worklog_finds_lines_by_text_inside_an_entry():
    wl = Worklog(WL, "abc1234")
    assert wl.entry("## 2026-12-08 — Older") == (7, 11)
    assert wl.line("the anchor", "## 2026-12-08 — Older") == 9
    assert wl.cite("the anchor", "- other", entry="## 2026-12-08 — Older") == "WORKLOG.md@abc1234:9-10"
    assert wl.ref(10) == "WORKLOG.md@abc1234:10"
    with pytest.raises(Stop) as e:
        wl.line("the anchor")  # twice in the whole file
    assert e.value.code == 2 and "2 lines" in str(e.value)
    with pytest.raises(Stop):
        wl.line("missing", "## 2026-12-08 — Older")
    with pytest.raises(Stop):
        wl.entry("## 2026-12-09 — None")
    assert wl.block("- the anchor\n- other") == "WORKLOG.md@abc1234:9-10"
    assert wl.block("anchor\n- other") is None  # not whole lines


def test_worklog_citation_survives_an_entry_added_on_top():
    """A new entry moves the lines of the working tree, but the anchors are still
    found, and the citation names the commit whose lines it gives."""
    old, new = Worklog(WL, "abc1234"), Worklog(WL.replace("# Worklog\n", "# Worklog\n\n## 2026-12-11 — X\n\n- y\n"),
                                              "def5678")
    entry = "## 2026-12-08 — Older"
    assert old.cite("the anchor", entry=entry) == "WORKLOG.md@abc1234:9"
    assert new.cite("the anchor", entry=entry) == "WORKLOG.md@def5678:13"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def test_worklog_commit_is_the_last_commit_of_an_unchanged_worklog(tmp_path):
    _git(tmp_path, "init", "-q")
    (tmp_path / "WORKLOG.md").write_text(WL)
    _git(tmp_path, "add", "WORKLOG.md")
    _git(tmp_path, "commit", "-q", "-m", "log")
    commit = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True,
                            text=True).stdout.strip()
    assert common.worklog_commit(tmp_path) == commit[:7]
    assert Worklog.read(tmp_path).commit == commit[:7]
    (tmp_path / "WORKLOG.md").write_text(WL + "more\n")
    with pytest.raises(Stop) as e:
        common.worklog_commit(tmp_path)
    assert e.value.code == 2 and "commit it first" in str(e.value)


def test_worklog_commit_needs_a_commit(tmp_path):
    (tmp_path / "WORKLOG.md").write_text(WL)
    with pytest.raises(Stop) as e:
        common.worklog_commit(tmp_path)
    assert e.value.code == 2


def test_worklog_uncommitted_in_a_temporary_repository(tmp_path):
    """The skip condition of the tests that recompute from the real run files:
    true exactly when worklog_commit refuses. A temporary repository, so the
    real WORKLOG.md is not touched."""
    _git(tmp_path, "init", "-q")
    (tmp_path / "WORKLOG.md").write_text(WL)
    assert common.worklog_uncommitted(tmp_path)  # no commit yet
    _git(tmp_path, "add", "WORKLOG.md")
    _git(tmp_path, "commit", "-q", "-m", "log")
    assert not common.worklog_uncommitted(tmp_path)
    common.worklog_commit(tmp_path)  # does not refuse
    (tmp_path / "OTHER.md").write_text("another file changed\n")
    assert not common.worklog_uncommitted(tmp_path)  # only WORKLOG.md counts
    (tmp_path / "WORKLOG.md").write_text(WL + "a new entry, not committed\n")
    assert common.worklog_uncommitted(tmp_path)
    with pytest.raises(Stop):
        common.worklog_commit(tmp_path)
    _git(tmp_path, "add", "WORKLOG.md")  # staged, not committed: still uncommitted
    assert common.worklog_uncommitted(tmp_path)
    _git(tmp_path, "commit", "-q", "-m", "entry")
    assert not common.worklog_uncommitted(tmp_path)


def test_a_git_failure_is_not_read_as_an_uncommitted_worklog(tmp_path, monkeypatch):
    """git exits 1 for a difference and 128 for an error: an error (not a
    repository, a broken GIT_DIR) is Stop(2) with git's message, not 'WORKLOG.md
    uncommitted', so the real-run tests do not skip with a reason that blames
    WORKLOG.md. A repository with no commit yet is still 'uncommitted'."""
    outside = tmp_path / "not-a-repo"
    outside.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))  # git does not find a parent repository
    (outside / "WORKLOG.md").write_text(WL)
    for call in (common.worklog_uncommitted, common.worklog_commit):
        with pytest.raises(Stop) as e:
            call(outside)
        assert e.value.code == 2 and "git log failed" in str(e.value) and "not a git repository" in str(e.value)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "WORKLOG.md").write_text(WL)
    assert common.worklog_uncommitted(repo)  # no commit yet: uncommitted, not an error
    _git(repo, "add", "WORKLOG.md")
    _git(repo, "commit", "-q", "-m", "log")
    assert not common.worklog_uncommitted(repo)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "nonexistent"))
    with pytest.raises(Stop) as e:
        common.worklog_uncommitted(repo)
    assert e.value.code == 2 and "failed (exit 128)" in str(e.value)
    monkeypatch.delenv("GIT_DIR")
    # a commit that git cannot diff against is an error too, not a difference
    with pytest.raises(Stop) as e:
        common._worklog_differs(repo, "0" * 40)
    assert "git diff failed" in str(e.value)


def test_summary_command_refuses_while_worklog_is_uncommitted(tmp_path, monkeypatch, capsys):
    """`summary` keeps refusing (exit 2, nothing written) while WORKLOG.md has
    uncommitted changes; the tests skip, the command does not."""
    _git(tmp_path, "init", "-q")
    (tmp_path / "WORKLOG.md").write_text(WL)
    _git(tmp_path, "add", "WORKLOG.md")
    _git(tmp_path, "commit", "-q", "-m", "log")
    (tmp_path / "WORKLOG.md").write_text(WL + "a new entry, not committed\n")
    fake = types.ModuleType("harness.wrapup.lost")

    def summarize():
        Worklog.read(tmp_path)  # as each experiment's summarize() reads WORKLOG.md
        return sample("lost-events")

    fake.summarize = summarize
    monkeypatch.setitem(sys.modules, "harness.wrapup.lost", fake)
    monkeypatch.setattr(common, "RESULTS", tmp_path / "results")
    assert cli.main(["summary", "lost-events", "--force"]) == 2
    assert "commit it first" in capsys.readouterr().err
    assert not (tmp_path / "results").exists()


# --- command line ------------------------------------------------------------

def test_cli_summary_dispatches_to_module(tmp_path, monkeypatch, capsys):
    fake = types.ModuleType("harness.wrapup.lost")
    fake.summarize = lambda: sample("lost-events")
    monkeypatch.setitem(sys.modules, "harness.wrapup.lost", fake)
    monkeypatch.setattr(common, "RESULTS", tmp_path / "results")
    assert cli.main(["summary", "lost-events"]) == 0
    assert json.loads((tmp_path / "results" / "lost-events" / "summary.json").read_text())["experiment"] == "lost-events"
    assert cli.main(["summary", "lost-events"]) == 2  # exists
    assert cli.main(["summary", "lost-events", "--force"]) == 0


def test_cli_missing_module_stops_only_that_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "harness.wrapup.gpu", None)  # import fails as if absent
    fake = types.ModuleType("harness.wrapup.eviction")
    fake.summarize = lambda: sample("eviction")
    monkeypatch.setitem(sys.modules, "harness.wrapup.eviction", fake)
    monkeypatch.setattr(common, "RESULTS", tmp_path / "results")
    assert cli.main(["summary", "gpu-validation"]) == 1
    assert "harness/wrapup/gpu.py is not there" in capsys.readouterr().err
    assert cli.main(["summary", "eviction"]) == 0


def test_cli_readme_check_exit_codes(monkeypatch):
    fake = types.ModuleType("harness.wrapup.readme")
    state = {"ok": True, "written": []}
    fake.check_readme = lambda path: state["ok"]
    fake.write_readme = lambda path: state["written"].append(path)
    monkeypatch.setitem(sys.modules, "harness.wrapup.readme", fake)
    assert cli.main(["readme", "--check"]) == 0
    state["ok"] = False
    assert cli.main(["readme", "--check"]) == 1
    assert cli.main(["readme"]) == 0
    assert state["written"] == [common.REPO / "README.md"]


def test_cli_readme_stop_gives_its_code(monkeypatch):
    fake = types.ModuleType("harness.wrapup.readme")

    def write_readme(path):
        raise Stop(2, "README.md: the results-table markers are not there exactly once")

    fake.write_readme = write_readme
    monkeypatch.setitem(sys.modules, "harness.wrapup.readme", fake)
    assert cli.main(["readme"]) == 2


def test_cli_unknown_experiment():
    with pytest.raises(SystemExit) as e:
        cli.main(["summary", "nope"])
    assert e.value.code == 2
