"""Tests of harness/wrapup/eviction.py.

Most tests build the summary from hand-made per-run facts and need no run
files; the tests that recompute from runs/evict/ are skipped where it is not
there (CI), or while WORKLOG.md has uncommitted changes."""

import getpass
import socket
from pathlib import Path

import pytest

from harness.wrapup import common, eviction
from harness.wrapup.common import Stop, Worklog

REPO = Path(__file__).resolve().parent.parent
HAVE_RUNS = all((REPO / f).is_file() for f in eviction.RUN_FILES)
COMMIT = "1d3b1b005a06f3c548f672aee8a400a1054dbc0d"
HARNESS = "040a76f79b49a95fa2828f93554864a761f28bba"


def facts(kind: str, seed: int, **over) -> dict:
    f = {"file": f"run{seed}-{kind}.jsonl", "kind": kind, "seed": seed, "valid_stored": True,
         "problems_stored": 0, "problems_now": 0, "result_equal": True, "n_probes": 8,
         "oracle_mismatches": 0, "pinned_commit": COMMIT, "aibrix_commit": COMMIT, "harness_commit": HARNESS,
         "image": "aibrix/gateway-plugins:nightly", "image_digest": "1e0e4450bb2a", "gateway_problems": 0}
    if kind == "evict":
        f["counts"] = {"type": {"match": 8}, "misroute": 0, "lag": 0}
    else:
        f["counts"] = {"type": {"match": 7, "over": 1}, "misroute": 0, "lag": 0}
        f.update(diverging=[{"kind": "over", "index": 16, "to_victim": True, "E": 0, "other_G": 0, "other_H": 0}],
                 first_probe_to_victim=16, stale_s=10.0 + seed * 0.8, victim_requests_between=0)
    f.update(over)
    return f


def six(**reset_over) -> list[dict]:
    return [facts("evict", s) for s in range(3)] + [facts("evict-reset", s, **reset_over) for s in range(3)]


RUN_FILE = [{"name": "runs/evict/a.jsonl", "sha256": "0" * 64, "bytes": 1}]


@pytest.fixture(autouse=True)
def fixed_identity(monkeypatch):
    """The privacy check refuses the machine's user as a whole word; on GitHub's
    runners that is `runner`, also a word in harness names (harness.evict.Runner)."""
    monkeypatch.setattr(getpass, "getuser", lambda: "zz-test-user")
    monkeypatch.setattr(socket, "gethostname", lambda: "zz-test-host")


def worklog_text() -> str:
    """A WORKLOG.md whose eviction entry holds every cited text, under a newer entry that quotes one."""
    return "\n".join(["# Worklog", "", "## 2026-12-11 — Newer", "", f"- quoting {eviction.A_EVICT}", "",
                      eviction.ENTRY, ""] + [f"- {a} and more" for a in eviction.WORKLOG_ANCHORS] + [""])


WL = Worklog(worklog_text(), "abc1234")


def cite(anchor: str) -> str:
    return WL.cite(anchor, entry=eviction.ENTRY)


def build(runs, run_files=RUN_FILE, table=True, other=()):
    return eviction.build(runs, run_files, table, list(other), WL)


def test_build_matches_worklog_values_and_has_the_shape():
    data = build(six())
    assert common.shape_problems("eviction", data) == []
    assert [h["value"] for h in data["headline"]] == ["24 of 24", "3 of 3", "21 of 24"]
    assert "0 mis-routes, 0 probes routed before the gateway had the engines' events" in data["headline"][0]["text"]
    assert [h["worklog"] for h in data["headline"]] == [cite(eviction.A_EVICT)] + [cite(eviction.A_RESET)] * 2
    assert cite(eviction.A_EVICT) == "WORKLOG.md@abc1234:12"  # in the entry, not the newer one's quote
    assert data["hardware_source"] == "WORKLOG.md@abc1234:10-11"
    assert data["aibrix"] == [COMMIT] and data["harness"] == [HARNESS] and data["runs"] == 6
    assert "10.00, 10.80, 11.60 s (10.0 to 11.6 s)" in data["derived"][0]["text"]
    # 10.0 is not WORKLOG's 10.1: a difference, as are the image tag and the hardware.
    assert any(d.startswith("stale time after the reset") for d in data["differences"])
    assert any("pinned_commit" in d for d in data["differences"])
    assert any("hardware" in d for d in data["differences"])


def test_a_number_that_differs_from_worklog_leaves_the_headline():
    runs = six()
    runs[0]["counts"]["type"] = {"match": 7, "over": 1}
    runs[3]["diverging"][0]["to_victim"] = False  # the over-estimate was not on the reset pod
    data = build(runs)
    values = [h["value"] for h in data["headline"]]
    assert "24 of 24" not in values and "3 of 3" not in values
    assert values[0] == "0 mis-routes, 0 lag"  # the other eviction number still holds
    assert any("'23 of 24'" in d and cite(eviction.A_EVICT) in d for d in data["differences"])
    assert any("'2 of 3'" in d and cite(eviction.A_RESET) in d for d in data["differences"])


@pytest.mark.parametrize("invalid", [{"valid_stored": False}, {"problems_stored": 1}, {"problems_now": 3}])
def test_an_invalid_run_is_left_out_of_every_count_and_named(invalid):
    """An invalid evict run and an invalid evict-reset run do not count: the counts are
    over the valid runs (16 of 16, 2 of 2, 14 of 16), which are not what WORKLOG reports,
    so they leave the headline; the runs are named."""
    runs = six()
    runs[0].update(invalid)
    runs[3].update(invalid)
    data = build(runs)
    # only the mis-route and lag counts, over the 2 valid evict runs, still equal WORKLOG's
    assert [(h["value"], h["runs"]) for h in data["headline"]] == [("0 mis-routes, 0 lag", 2)]
    text = "\n".join(data["differences"])
    for want in ("'16 of 16'", "'2 of 2'", "'14 of 16'",
                 "run0-evict.jsonl: not valid", "run0-evict-reset.jsonl: not valid", "left out of every count"):
        assert want in text, want
    assert "10.80, 11.60 s" in data["derived"][0]["text"] and "10.00" not in data["derived"][0]["text"]


def test_lag_is_counted_as_lag_not_as_misroutes():
    runs = six()
    runs[1]["counts"]["lag"] = 1
    data = build(runs)
    assert any("'0 mis-routes, 1 lag'" in d for d in data["differences"])
    assert data["headline"][0]["value"] == "24 of 24" and "mis-routes" not in data["headline"][0]["text"]


def test_aibrix_is_the_pinned_commit_not_the_checkout_head():
    data = build(six(aibrix_commit="c0aa8a82577beba12ca0d7031c883a85d8244ccf"))
    assert data["aibrix"] == [COMMIT]


def test_failed_checks_become_differences():
    runs = six()
    runs[1].update(result_equal=False, problems_now=2, oracle_mismatches=1)
    runs[4]["diverging"][0]["other_H"] = 50
    runs[5]["victim_requests_between"] = 1
    data = build(runs, table=False, other=["index problem"])
    text = "\n".join(data["differences"])
    table_ref = WL.cite(eviction.A_TABLE_FIRST, eviction.A_TABLE_LAST, entry=eviction.ENTRY)
    for want in ("run1-evict.jsonl: not valid", "differs from the stored evict_result row",
                 cite(eviction.A_ORACLE), cite(eviction.A_OTHER), f"{cite(eviction.A_STALE)} says none did",
                 table_ref, "index problem"):
        assert want in text
    assert "in between" not in data["derived"][0]["text"]


def test_a_failed_image_check_falls_back_to_the_worklog_commit():
    runs = six()
    runs[2]["gateway_problems"] = 1
    data = build(runs)
    assert data["aibrix"] == ["1d3b1b00"]
    assert any(f"{cite(eviction.A_SETUP)} names" in d for d in data["differences"])


def test_worklog_anchor_check():
    assert eviction.worklog_problems(WL) == []
    moved = Worklog("\n".join(["## 2026-12-12 — On top", "", "x"]) + "\n" + worklog_text(), "def5678")
    assert eviction.worklog_problems(moved) == []  # an entry added on top moves nothing that is cited
    gone = Worklog(worklog_text().replace(eviction.A_STALE, "rewritten"), "abc1234")
    assert len(eviction.worklog_problems(gone)) == 1
    assert len(eviction.worklog_problems(Worklog("", "abc1234"))) == len(eviction.WORKLOG_ANCHORS)


def test_the_real_worklog_holds_every_cited_text():
    """Runs in CI: the cited texts are found in WORKLOG.md as it is, wherever its lines have moved."""
    assert eviction.worklog_problems(Worklog((REPO / "WORKLOG.md").read_text(encoding="utf-8"), "0000000")) == []


def test_index_problems(tmp_path):
    names = ["a.jsonl", "b.jsonl"]
    idx = tmp_path / "runs.jsonl"
    idx.write_text('{"file":"a.jsonl","valid":"True"}\n{"file":"b.jsonl","valid":"True"}\n')
    assert eviction.index_problems(idx, names) == []
    idx.write_text('{"file":"a.jsonl","valid":"False"}\n')
    assert len(eviction.index_problems(idx, names)) == 2


def test_missing_run_files_stop_with_their_names(tmp_path):
    with pytest.raises(Stop) as e:
        eviction.summarize(repo=tmp_path)
    assert e.value.code == 2
    assert "runs/evict/20261207T214922Z-evict.jsonl" in str(e.value)
    assert "runs/evict/runs.jsonl" in str(e.value)


def test_privacy_check_refuses_a_planted_address_in_the_eviction_summary(tmp_path):
    address = ".".join(["10", "244", "0", "17"])
    data = build(six(), other=[f"pod at {address}"])
    with pytest.raises(Stop) as e:
        common.write_summary("eviction", data, tmp_path / "out")
    assert e.value.code == 2 and "IPv4 address" in str(e.value) and address not in str(e.value)
    assert not (tmp_path / "out").exists()


def test_write_summary_refuses_an_existing_directory(tmp_path):
    data = build(six())
    out = tmp_path / "eviction"
    out.mkdir()
    with pytest.raises(Stop) as e:
        common.write_summary("eviction", data, out)
    assert e.value.code == 2 and "exists" in str(e.value) and list(out.iterdir()) == []


def test_summarize_reports_the_index_problems(tmp_path, monkeypatch):
    """summarize passes the problems of runs/evict/runs.jsonl on to the summary."""
    for name in eviction.RUN_FILES:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("{}\n")
    (tmp_path / "runs/evict/runs.jsonl").write_text('{"file": "other.jsonl", "valid": "True"}\n')
    (tmp_path / "WORKLOG.md").write_text(worklog_text())
    monkeypatch.setattr(common, "worklog_commit", lambda repo: "abc1234")
    facts_by_name = {f"{r}.jsonl": f for r, f in zip(eviction._RUNS, six())}
    monkeypatch.setattr(eviction, "run_facts", lambda p: dict(facts_by_name[p.name], file=p.name))
    monkeypatch.setattr(eviction.evict, "table", lambda paths: "the table")
    data = eviction.summarize(repo=tmp_path)
    assert "runs/evict/runs.jsonl does not list exactly the six run files" in data["differences"]


@pytest.mark.skipif(not HAVE_RUNS, reason="runs/evict/ is not here")
def test_summary_from_the_run_files_equals_worklog():
    if common.worklog_uncommitted():
        pytest.skip(common.WORKLOG_UNCOMMITTED)
    data = eviction.summarize()
    assert common.shape_problems("eviction", data) == []
    wl = Worklog.read(REPO)
    real = [wl.cite(a, entry=eviction.ENTRY) for a in (eviction.A_EVICT, eviction.A_RESET, eviction.A_RESET)]
    assert [(h["value"], h["runs"], h["worklog"]) for h in data["headline"]] == [
        ("24 of 24", 3, real[0]), ("3 of 3", 3, real[1]), ("21 of 24", 3, real[2])]
    assert data["runs"] == 6 and data["aibrix"] == [COMMIT] and data["harness"] == [HARNESS]
    assert data["derived"][0]["text"].startswith(
        "After the reset the view stayed stale for 11.62, 10.14, 10.23 s (10.1 to 11.6 s)")
    assert len(data["differences"]) == 2  # the image tag and the hardware, nothing else
    assert [f["name"] for f in data["run_files"]] == eviction.RUN_FILES
    for text in (common.summary_json(data), common.summary_markdown(data)):
        assert common.privacy_problems(text) == []


def test_the_real_run_files_test_skips_while_worklog_is_uncommitted(monkeypatch):
    """With WORKLOG.md uncommitted, the recomputation from the real run files skips
    (with or without runs/), and says why; the real WORKLOG.md is not touched."""
    monkeypatch.setattr(common, "worklog_uncommitted", lambda repo=common.REPO: True)
    with pytest.raises(pytest.skip.Exception, match="WORKLOG.md has uncommitted changes"):
        test_summary_from_the_run_files_equals_worklog()
