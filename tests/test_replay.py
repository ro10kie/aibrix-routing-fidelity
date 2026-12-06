"""What a run row records about the harness itself (harness/replay.py)."""

import re
import subprocess

import pytest

from harness.replay import REPO, harness_commit


def test_a_run_names_the_harness_commit_that_wrote_it():
    if not (REPO / ".git").exists():
        pytest.skip("not a git checkout")
    h = harness_commit()
    assert re.fullmatch(r"[0-9a-f]{40}", h["commit"])
    assert isinstance(h["changed"], bool)


def test_only_changes_to_the_harness_and_cluster_files_count(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)

    for d in ("harness", "cluster", "docs"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "f.txt").write_text("a\n")
    git("init", "-q")
    git("add", ".")
    git("commit", "-q", "-m", "x")
    assert harness_commit(tmp_path)["changed"] is False
    (tmp_path / "docs" / "f.txt").write_text("b\n")      # for example WORKLOG.md during an arm
    assert harness_commit(tmp_path)["changed"] is False
    (tmp_path / "harness" / "new.py").write_text("")      # a new module counts
    assert harness_commit(tmp_path)["changed"] is True
    (tmp_path / "harness" / "new.py").unlink()
    (tmp_path / "cluster" / "f.txt").write_text("b\n")
    assert harness_commit(tmp_path)["changed"] is True
    assert harness_commit(tmp_path / "docs" / "missing") == {"commit": None, "changed": None}
