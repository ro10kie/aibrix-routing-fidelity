"""Tests of harness/wrapup/restart.py.

Most need no runs/: the run files are written into tmp_path, or the parts of
the summary are replaced and only its checks against WORKLOG.md are run. One
test recomputes the summary from the real run files and is skipped where
runs/ is not there (CI), or while WORKLOG.md has uncommitted changes."""

import getpass
import json
import socket
from pathlib import Path

import pytest

from harness import summarize as hsum
from harness.wrapup import common, restart
from harness.wrapup.common import Stop, Worklog

REPO = Path(__file__).resolve().parent.parent
B_TAG, H_TAG = restart.ARMS["B"][1], restart.ARMS["H"][1]
EARLY = "5eb34877ee6330bd781ac02773ae0f1341e25cad"
HARNESS = {"commit": "6528736eb91d15102cd202de6e895dcd73427d32", "changed": False}
TABLE = "| run file | x |\n|---|---|\n| a.jsonl | 1 |"


@pytest.fixture(autouse=True)
def fixed_identity(monkeypatch):
    """The privacy check refuses the machine's user as a whole word; on GitHub's
    runners that is `runner`, also a word in harness names (harness.lost.Runner)."""
    monkeypatch.setattr(getpass, "getuser", lambda: "zz-test-user")
    monkeypatch.setattr(socket, "gethostname", lambda: "zz-test-host")


def write_run(path: Path, rows: list[dict]) -> Path:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


def request(index, phase, pod, matched, cached, prefix_id=0, sent="2026-12-01T22:35:50+00:00"):
    return {"type": "request", "index": index, "phase": phase, "status": 200, "target_pod": pod,
            "prompt_tokens": 256, "e_source": "cached_tokens", "cached_tokens": cached, "prefix_id": prefix_id,
            "gateway": [{"matched_pods": matched}], "sent_utc": sent}


# --- WORKLOG.md lookups --------------------------------------------------------

def test_worklog_line_needs_exactly_one_match():
    wl = Worklog("a\nthe anchor here\nb\nrepeat\nrepeat", "abc1234")
    assert wl.line("the anchor") == 2
    assert wl.cite("the anchor") == "WORKLOG.md@abc1234:2"
    assert wl.cite("b", "the anchor") == "WORKLOG.md@abc1234:2-3"
    for anchor in ("missing", "repeat"):
        with pytest.raises(Stop) as e:
            wl.line(anchor)
        assert e.value.code == 2


def test_worklog_block_finds_whole_lines_only():
    wl = Worklog("x\n" + TABLE + "\ny", "abc1234")
    assert wl.block(TABLE) == "WORKLOG.md@abc1234:2-4"
    assert Worklog("x " + TABLE, "abc1234").block(TABLE) is None
    assert wl.block("| not | there |") is None


# --- the parts, on run files written here ---------------------------------------

def test_sequential_counts_from_summarize(tmp_path):
    rows = [{"type": "run", "block_size": 128, "args": {"fault": "restart_container", "seed": 0}},
            {"type": "fault", "fault": "restart_container", "pod": "pod-v"},
            request(0, "warm", "pod-v", {"default/pod-v": 0}, 0),
            request(1, "warm", "pod-v", {"default/pod-v": 100}, 256),
            request(2, "after", "pod-v", {"default/pod-v": 100}, 0)]
    d = hsum.load(write_run(tmp_path / "seq.jsonl", rows))
    assert restart.sequential_counts([d]) == ["match=2 over=1 under=0 skip=0"]


def test_burst_numbers_count_victim_overs_and_reset_delay(tmp_path):
    reset = "W1201 22:35:52.400000       1 zmq_client.go:539] KV event publisher default/pod-v restarted; resetting"
    earlier = "W1201 22:30:00.000000       1 zmq_client.go:539] KV event publisher default/pod-v restarted; resetting"
    rows = [{"type": "run", "block_size": 128, "started_utc": "2026-12-01T22:34:15+00:00",
             "args": {"fault": "burst", "seed": 1}},
            {"type": "fault", "pod": "pod-v", "victim_prefixes": [1, 2], "injected_utc": "2026-12-01T22:35:00+00:00",
             "gateway_log": [earlier, reset]},
            {"type": "checks", "ok": True},
            request(0, "warm", "pod-v", {"default/pod-v": 0}, 0, prefix_id=1),
            request(1, "burst", "pod-v", {"default/pod-v": 100}, 0, prefix_id=1),
            request(2, "burst", "pod-v", {"default/pod-v": 100}, 0, prefix_id=2,
                    sent="2026-12-01T22:35:51+00:00"),
            request(3, "burst", "pod-o", {}, 0, prefix_id=3)]
    b = restart.burst_numbers(hsum.load(write_run(tmp_path / "burst.jsonl", rows)))
    assert b["seed"] == 1 and b["checks_ok"] is True and b["has_summary_row"] is False
    # victim held, match, over, over on the victim
    assert b["numbers"] == (2, 1, 2, 2)
    # the reset before the injection is not counted; earliest send 22:35:50
    assert b["reset_after_sent_s"] == pytest.approx(2.4)
    assert b["summarize_cell"] == "failed checks: ok=True"


def test_summarize_stops_on_missing_run_files(tmp_path):
    (tmp_path / "WORKLOG.md").write_text("")
    with pytest.raises(Stop) as e:
        restart.summarize(tmp_path)
    assert e.value.code == 2
    assert restart.SEQUENTIAL[0] in str(e.value)
    assert "runs/arm-h2/2026*.jsonl (no match)" in str(e.value)


# --- the checks against WORKLOG.md, with the parts replaced ------------------------

def fake_worklog() -> Worklog:
    lines = [restart.WL_SEQUENTIAL, *restart.WL_BURST.values(), restart.WL_VALID, restart.WL_H_VERDICT,
             restart.WL_B_VERDICT, restart.WL_ZERO_SCORES, restart.WL_HARDWARE_1201, restart.WL_HARDWARE_ARMS,
             restart.WL_ROUTED_1201, TABLE, restart.WL_NO_REQUEST]
    return Worklog("\n".join(lines) + "\n", "abc1234")


def arm(tag, stale_runs, zero=83, readings=83, valid=24, no_request=None):
    return {"runs": 24, "valid": valid, "arm_rows_valid": 24, "arm_rows_match_files": True, "repeated": 0,
            "images": [tag], "aibrix_commit_not_image": 24 if tag == B_TAG else 0,
            "aibrix_commits": [H_TAG], "harness": [json.dumps(HARNESS, sort_keys=True)],
            "restarted_runs": 18, "stale_runs": stale_runs, "scored_runs": 18,
            "score_readings": readings, "zero_scores": zero,
            "no_request_runs": (0 if tag == B_TAG else 9) if no_request is None else no_request}


@pytest.fixture
def parts(monkeypatch):
    """The parts as the real run files give them; a test changes one."""
    state = {
        "seq": [restart.EXPECTED_SEQUENTIAL] * 3,
        "burst": [{"seed": s, "checks_ok": True, "has_summary_row": False, "summarize_cell": "failed checks: ok=True",
                   "numbers": n, "reset_after_sent_s": t + 0.01} for s, (n, t) in restart.EXPECTED_BURST.items()],
        "arms": {"B": arm(B_TAG, 18), "H": arm(H_TAG, 0)},
    }
    monkeypatch.setattr(restart, "sequential_counts", lambda runs: state["seq"])
    monkeypatch.setattr(restart, "burst_numbers", lambda d: state["burst"][d["i"]])
    monkeypatch.setattr(restart, "arm_numbers", lambda runs, rows: state["arms"][rows])
    monkeypatch.setattr(restart, "verify_table", lambda runs: TABLE)
    return state


def run_build():
    seq = [{"run": {"aibrix_commit": EARLY}, "rows": [request(0, "warm", "p", {}, 0)]} for _ in range(3)]
    bursts = [{"run": {"aibrix_commit": EARLY}, "i": i} for i in range(3)]
    arms = {"B": ([], "B"), "H": ([], "H")}
    files = [{"name": "runs/a.jsonl", "sha256": "0" * 64, "bytes": 1}]
    return restart.build(seq, bursts, arms, fake_worklog(), files)


def test_build_matching_values_give_four_headlines(parts, tmp_path):
    data = run_build()
    assert common.shape_problems("restart", data) == []
    assert [h["value"] for h in data["headline"]] == [1, "6 of 6", "18 of 18 vs 0 of 18", "83 of 83"]
    assert data["headline"][2]["source"].endswith("the table equals WORKLOG.md@abc1234:12-14")
    # the window's headlines name the AIBrix they ran at
    assert all("AIBrix `5eb34877ee63`" in h["text"] for h in data["headline"][:2])
    # the fix's runs without a request to the restarted pod are named, with their line
    assert "in 9 of the fix's runs a restarted pod got no request" in data["headline"][2]["text"]
    assert data["headline"][2]["worklog"] == "WORKLOG.md@abc1234:6-15"
    assert data["aibrix"] == [EARLY, B_TAG, H_TAG]
    assert data["harness"] == [HARNESS["commit"]]
    assert data["runs"] == 54
    assert [d["worklog"] for d in data["derived"]] == ["WORKLOG.md@abc1234:2-4"]
    assert "does not restate the VM's size" in data["hardware_source"]
    assert not any("Left out" in d for d in data["differences"])
    assert any("24 of 24 run rows record aibrix_commit" in d for d in data["differences"])
    written = common.write_summary("restart", data, tmp_path / "restart")
    assert [p.name for p in written] == ["summary.json", "summary.md"]


@pytest.mark.parametrize("change, dropped", [
    (lambda s: s.__setitem__("seq", ["match=14 over=2 under=0 skip=0"] * 3), 1),
    (lambda s: s["burst"][1].__setitem__("numbers", (6, 7, 5, 5)), "6 of 6"),
    (lambda s: s["burst"][0].__setitem__("checks_ok", False), "6 of 6"),
    (lambda s: s["arms"]["B"].__setitem__("stale_runs", 17), "18 of 18 vs 0 of 18"),
    (lambda s: s["arms"]["H"].__setitem__("zero_scores", 82), "83 of 83"),
])
def test_build_value_unlike_worklog_moves_to_differences(parts, change, dropped):
    change(parts)
    data = run_build()
    assert dropped not in [h["value"] for h in data["headline"]]
    assert len(data["headline"]) == 3
    assert sum("Left out" in d for d in data["differences"]) == 1


def test_build_no_request_count_unlike_worklog_drops_only_the_caveat(parts):
    parts["arms"]["H"]["no_request_runs"] = 8
    data = run_build()
    assert [h["value"] for h in data["headline"]] == [1, "6 of 6", "18 of 18 vs 0 of 18", "83 of 83"]
    assert "got no request" not in data["headline"][2]["text"]
    assert data["headline"][2]["worklog"] == "WORKLOG.md@abc1234:6-7"
    assert any("restarted pod got no request" in d and "marks 8" in d for d in data["differences"])


def test_build_invalid_run_drops_the_arms(parts):
    parts["arms"]["H"]["valid"] = 23
    data = run_build()
    assert [h["value"] for h in data["headline"]] == [1, "6 of 6"]
    assert any(d.startswith("Validity of the arms") for d in data["differences"])


def test_build_reset_delay_unlike_worklog_is_not_derived(parts):
    parts["burst"][2]["reset_after_sent_s"] = 3.0
    data = run_build()
    assert data["derived"] == []
    assert any(d.startswith("Burst reset delays") for d in data["differences"])


def test_build_refuses_privacy_hit(parts, tmp_path):
    data = run_build()
    data["differences"].append("pod at " + ".".join(["10", "244", "0", "9"]))
    with pytest.raises(Stop) as e:
        common.write_summary("restart", data, tmp_path / "restart")
    assert e.value.code == 2
    assert not (tmp_path / "restart").exists()


# --- the real run files ------------------------------------------------------------

@pytest.mark.skipif(not (REPO / "runs" / "arm-h2").exists(), reason="needs the run files under runs/")
def test_summary_from_the_run_files_matches_worklog(tmp_path):
    if common.worklog_uncommitted():
        pytest.skip(common.WORKLOG_UNCOMMITTED)
    data = restart.summarize()
    assert common.shape_problems("restart", data) == []
    assert [h["value"] for h in data["headline"]] == [1, "6 of 6", "18 of 18 vs 0 of 18", "83 of 83"]
    assert not any("Left out" in d or "not in WORKLOG.md" in d for d in data["differences"])
    assert "the table equals WORKLOG.md@" in data["headline"][2]["source"]
    assert "in 9 of the fix's runs a restarted pod got no request" in data["headline"][2]["text"]
    assert data["aibrix"] == [EARLY, B_TAG, H_TAG]
    assert data["harness"] == [HARNESS["commit"]]
    assert data["runs"] == 54 and len(data["run_files"]) == 56
    assert common.privacy_problems(common.summary_json(data)) == []
    assert common.privacy_problems(common.summary_markdown(data)) == []


def test_the_real_run_files_test_skips_while_worklog_is_uncommitted(monkeypatch):
    """With WORKLOG.md uncommitted, the recomputation from the real run files skips
    (with or without runs/), and says why; the real WORKLOG.md is not touched."""
    monkeypatch.setattr(common, "worklog_uncommitted", lambda repo=common.REPO: True)
    with pytest.raises(pytest.skip.Exception, match="WORKLOG.md has uncommitted changes"):
        test_summary_from_the_run_files_matches_worklog(None)
