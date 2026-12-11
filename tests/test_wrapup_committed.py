"""The committed summaries against a recomputation from the run files.

Each results/<experiment>/summary.json must equal what its module computes now
from runs/, except for the WORKLOG.md citations (WORKLOG.md@<commit>:<line>):
those name the commit the summary was written at, and its lines. The
summary.md beside it must be the rendering of that summary.json.

The recomputation needs the run files, which are not committed, and a
committed WORKLOG.md (a summary cites its lines at a commit), so each test
skips without runs/ or while WORKLOG.md has uncommitted changes."""

import importlib
import json
import re

import pytest

from harness.wrapup import common
from harness.wrapup.common import EXPERIMENTS, MODULES, Stop

CITATION = re.compile(r"WORKLOG\.md@[0-9a-f]{7}:\d+(?:-\d+)?")


def without_citations(data):
    """`data` with every WORKLOG.md@<commit>:<line> citation replaced by the same placeholder."""
    if isinstance(data, dict):
        return {k: without_citations(v) for k, v in data.items()}
    if isinstance(data, list):
        return [without_citations(v) for v in data]
    if isinstance(data, str):
        return CITATION.sub("WORKLOG.md@<commit>:<line>", data)
    return data


def recompute(experiment: str) -> dict:
    """The summary computed now from the run files; skips where they or a committed WORKLOG.md are missing."""
    module = importlib.import_module(f"harness.wrapup.{MODULES[experiment]}")
    try:
        common.resolve_run_files(module.RUN_FILES)
    except Stop as e:
        pytest.skip(f"needs the run files under runs/: {e}")
    if common.worklog_uncommitted():
        pytest.skip(common.WORKLOG_UNCOMMITTED)
    return module.summarize()


@pytest.mark.parametrize("experiment", EXPERIMENTS)
def test_committed_summary_equals_a_recomputation(experiment):
    """If this fails: `uv run python -m harness.wrapup summary <experiment> --force`, and check the diff."""
    data = recompute(experiment)
    committed = json.loads((common.results_dir(experiment) / "summary.json").read_text(encoding="utf-8"))
    assert without_citations(committed) == without_citations(data)
    assert (common.results_dir(experiment) / "summary.md").read_text(encoding="utf-8") == \
        common.summary_markdown(committed)


def test_only_the_citations_are_ignored():
    a = {"headline": [{"text": "1 of 2", "worklog": "WORKLOG.md@abc1234:10-12"}],
         "differences": ["as WORKLOG.md@abc1234:5 says"]}
    b = {"headline": [{"text": "1 of 2", "worklog": "WORKLOG.md@def5678:20"}],
         "differences": ["as WORKLOG.md@def5678:9 says"]}
    assert without_citations(a) == without_citations(b)
    assert without_citations(a) != without_citations(dict(b, headline=[{"text": "2 of 2",
                                                                          "worklog": "WORKLOG.md@def5678:20"}]))
    assert without_citations({"n": 3}) != without_citations({"n": 4})


def test_the_recomputation_skips_without_run_files(monkeypatch):
    def missing(patterns, repo=common.REPO):
        raise Stop(2, "run files missing, nothing written:\nruns/x.jsonl")
    monkeypatch.setattr(common, "resolve_run_files", missing)
    with pytest.raises(pytest.skip.Exception, match="needs the run files"):
        test_committed_summary_equals_a_recomputation("eviction")


def test_the_recomputation_skips_while_worklog_is_uncommitted(monkeypatch):
    monkeypatch.setattr(common, "resolve_run_files", lambda patterns, repo=common.REPO: [])
    monkeypatch.setattr(common, "worklog_uncommitted", lambda repo=common.REPO: True)
    with pytest.raises(pytest.skip.Exception, match="WORKLOG.md has uncommitted changes"):
        test_committed_summary_equals_a_recomputation("eviction")
