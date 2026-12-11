"""Tests of harness/wrapup/lost.py, the lost-events summary.

All but one test run without runs/: the facts of the run files are
hand-made and the repro.sh outputs are written as text here. That one
computes the summary from the real run files and is skipped without them,
or while WORKLOG.md has uncommitted changes."""

import getpass
import glob
import inspect
import socket
from pathlib import Path

import pytest

from harness import lost as harness_lost
from harness.wrapup import common, lost
from harness.wrapup.common import Stop, Worklog

REPO = Path(__file__).resolve().parent.parent
IMAGE = "ab" * 32


@pytest.fixture(autouse=True)
def fixed_identity(monkeypatch):
    """The privacy check refuses the machine's user as a whole word; on GitHub's
    runners that is `runner`, also a word in this summary's sources
    (harness.lost.Runner.wait_connection)."""
    monkeypatch.setattr(getpass, "getuser", lambda: "zz-test-user")
    monkeypatch.setattr(socket, "gethostname", lambda: "zz-test-host")


def worklog_text() -> str:
    """A WORKLOG.md whose three entries hold every text lost.WORKLOG cites, in the
    order of the dict, under a newer entry that quotes one of them."""
    lines = ["# Worklog", "", "## 2026-12-11 — Newer", "", "- quoting All twelve runs were valid", ""]
    for entry in (lost.E_LOST, lost.E_REJECT, lost.E_PART):
        lines += [entry, ""]
        lines += [f"- {a} ..." for e, anchors, _ in lost.WORKLOG.values() if e == entry for a in anchors]
        lines.append("")
    return "\n".join(lines)


WL = Worklog(worklog_text(), "abc1234")


def cite(*keys: str) -> str:
    return lost.cite(WL, *keys)


def repro_text(mode: str, scores: tuple, processed: int, result: str, lift: str | None = None,
               restarts: str = "restarts 0") -> str:
    """A repro.sh output of the shape the script prints, with made-up names and no addresses."""
    s1, s3, s4 = scores
    lines = [f"0. Gateway gw-pod (gw-addr): gateway-plugins:nightly import@sha256:{IMAGE}, {restarts}; "
             f"engine A pod-a (a-addr); mode {mode}",
             "1. KV-event sync works (00:00:00Z)",
             f"   prompt 1 ... then through the gateway: pod-a scored {s1:.2f}; went to pod-a, cached_tokens 896"]
    if lift is not None:
        lines.append(f"   at the lift, 60 s in: connections to A:5557: gateway: ESTAB gw:1  | engine: {lift}")
    lines += [f"   prompt 3 ... then through the gateway: pod-a scored {s3:.2f}; went to pod-a, cached_tokens 896",
              f"   prompt 4 ... then through the gateway: pod-a scored {s4:.2f}; went to pod-b, cached_tokens 0",
              f"   event batches from A that the gateway processed after the rule went in: {processed}",
              f"RESULT: {result}. A scored {s3:g} in steps 3 and 4."]
    return "\n".join(lines) + "\n"


def test_parse_repro_reads_the_fields():
    r = lost.parse_repro(repro_text("partition", (100, 0, 0), 0, "no events received", lift="none"))
    assert r == {"mode": "partition", "image_id": IMAGE, "restarts": [0], "scores": [100.0, 0.0, 0.0],
                 "processed": 0, "engine_at_lift": "none", "result": "no events received"}
    c = lost.parse_repro(repro_text("control", (100, 100, 100), 3, "events received"))
    assert (c["mode"], c["scores"], c["processed"], c["engine_at_lift"], c["result"]) == \
        ("control", [100.0, 100.0, 100.0], 3, None, "events received")


def test_repro_holds_only_for_the_reported_outcome():
    half = lost.parse_repro(repro_text("halfopen", (100, 0, 0), 0, "no events received"))
    assert lost.repro_holds(half, "halfopen")
    assert not lost.repro_holds(half, "control")
    assert not lost.repro_holds(lost.parse_repro(repro_text("halfopen", (100, 100, 0), 0, "mixed")), "halfopen")
    assert not lost.repro_holds(lost.parse_repro(repro_text("halfopen", (100, 0, 0), 0, "no events received",
                                                            restarts="restarts 1")), "halfopen")
    part = lost.parse_repro(repro_text("partition", (100, 0, 0), 0, "no events received", lift="ESTAB"))
    assert not lost.repro_holds(part, "partition")  # A's end must be gone at the lift
    ctl = lost.parse_repro(repro_text("partition-control", (100, 100, 100), 3, "events received", lift="ESTAB"))
    assert lost.repro_holds(ctl, "partition-control")


# --- hand-made facts, as lost_run and parse_repro give them -------------------

def fake_run(kind: str, seed: int, **over) -> dict:
    r = {"name": f"{kind}-{seed}.jsonl", "kind": kind, "seed": seed, "valid": True, "stored_valid": True,
         "same_as_stored": True, "reconnect_s": None, "new_local_port": False, "wait_s": 30.0, "probes": 8,
         "over": [], "over_after_lift_s": [], "after_last_over": [], "pinned_commit": "1d3b1b00" + "0" * 32, "aibrix_commit": "1d3b1b00" + "0" * 32,
         "image_id": f"img@sha256:{IMAGE}", "gateway_problems": [],
         "harness": {"commit": "4e7a0e86" + "0" * 32, "changed": False},
         "result": {"probes": [{"index": i, "kind": "match"} for i in range(8)],
                    "stream_lines": [{"kind": "replayed", "text": "Replayed 0 event batches from seq 0 for x"}]}}
    r.update(over)
    return r


def fake_halfopen(seed: int, n_over: int, held: list[int], last_s: float, after: list[str]) -> dict:
    over = list(range(30, 30 + n_over - len(held))) + held
    probes = [{"index": i, "kind": "over"} for i in over]
    probes += [{"index": 100 + i, "kind": "match"} for i in range(8 - n_over)]
    return fake_run("halfopen", seed, over=over, over_after_lift_s=[last_s], after_last_over=after,
                    reconnect_s=[0.04, 0.05, 0.04][seed],
                    result={"probes": probes, "stream_lines": [
                        {"kind": "replayed", "text": "Replayed 0 event batches from seq 0 for x"}]},
                    cascade={"lost_by_lift": over[:n_over - len(held)], "held_full": held, "held_full_b": held[1:]})


def fake_reset(kind: str, seed: int, secs: float) -> dict:
    """A reset run as WORKLOG reports it: idle and reveal replayed the gap (idle with 0, 1, 1
    over-estimates first); noreplay cleared the view (1, 2, 3 under; 2, 2, 3 mis-routes)."""
    if kind == "blackout-noreplay":
        kinds, bad, misroute = ["replayed", "missed", "replay_failed", "gap_unreplayable"], ["under"] * (seed + 1), \
            [2, 2, 3][seed]
    else:
        kinds, bad, misroute = ["replayed", "missed", "replayed"], (["over"] if kind == "blackout-idle" and seed
                                                                    else []), 0
    probes = [{"index": i, "kind": k} for i, k in enumerate(bad + ["match"] * (8 - len(bad)))]
    return fake_run(kind, seed, reconnect_s=secs, new_local_port=True, result={
        "probes": probes, "counts": {"misroute": misroute},
        "stream_lines": [{"kind": k, "text": f"{k} line"} for k in kinds]})


def fake_facts():
    runs = []
    secs = iter([0.05, 0.04, 0.6, 0.04, 0.04, 0.04, 0.05, 0.61, 0.62])
    for kind in ("blackout-idle", "blackout-reveal", "blackout-noreplay"):
        runs += [fake_reset(kind, s, next(secs)) for s in range(3)]
    runs += [fake_halfopen(0, 2, [], 48.6, ["match"] * 3), fake_halfopen(1, 5, [37, 40, 42], 55.5, []),
             fake_halfopen(2, 5, [39, 40, 41], 54.9, [])]
    half = {"mode": "halfopen", "image_id": IMAGE, "restarts": [0], "scores": [100.0, 0.0, 0.0], "processed": 0,
            "engine_at_lift": None, "result": "no events received"}
    ctl = dict(half, mode="control", scores=[100.0, 100.0, 100.0], processed=3, result="events received")
    part = dict(half, mode="partition", engine_at_lift="none", restarts=[0, 0])
    pctl = dict(ctl, mode="partition-control", engine_at_lift="ESTAB", restarts=[0, 0])
    files = [{"name": "runs/lost/x.jsonl", "sha256": "0" * 64, "bytes": 1}]
    return runs, [half, ctl] * 3, [part, pctl] * 3, files


def test_assemble_gives_the_worklog_headline_from_matching_facts():
    runs, reject, partition, files = fake_facts()
    data = lost.assemble(runs, reject, partition, files, True, WL)
    assert common.shape_problems("lost-events", data) == []
    assert [(h["value"], h["runs"], h["worklog"]) for h in data["headline"]] == [
        ("9 of 9", 9, cite("reconnect", "idle_repaired", "idle_over", "reveal_repaired", "noreplay_cleared",
                           "noreplay_under", "noreplay_misroute")),
        ("12 of 24", 3, cite("halfopen_quiet", "halfopen_over")),
        ("3 of 3", 6, cite("reject_halfopen", "reject_control")),
        ("3 of 3", 6, cite("partition", "partition_control"))]
    first = data["headline"][0]["text"]
    assert "9 of 9 runs" in first and "replayed" in first and "(6 runs; 0, 1, 1 over-estimates" in first
    # the poll readings are an upper bound, not a reconnect time
    assert "on a new local port" in first and "at the harness's first or second poll" in first
    assert "at most 0.62 s after polling began" in first and "polls every 0.5 s" in first
    assert "0.62 s is an upper bound, not a reconnect time" in first and "to reconnect" not in first
    assert any(d.startswith(f"{cite('reconnect')} says the gateway 'connected again within 0.04 to 0.62 s'")
               and "0.04 to 0.05 s in 6 runs (the first poll" in d and "0.6 to 0.62 s in 3" in d
               and "they do not measure it" in d for d in data["differences"])
    # the halfopen runs' reconnect_s is not presented as a reconnect
    assert any(d.startswith("The halfopen runs also record run.blackout.reconnect_s (0.04, 0.05, 0.04 s). "
                            "It is not a reconnect") and "at the end of its 30 s wait" in d
               and cite("halfopen_same_port") in d for d in data["differences"])
    assert "(3 runs: under-estimates 1, 2, 3, mis-routes 2, 2, 3, no over-estimate)" in first
    assert "repaired" not in first  # the reconnection alone repairs nothing
    assert data["runs"] == 24
    assert [d["worklog"] for d in data["derived"]] == [cite("cascade_lost", "cascade_held"), cite("last_over_s")]
    assert "48.6, 55.5, 54.9 s" in data["derived"][1]["text"]
    assert any("it is 8 and 4" in d for d in data["differences"])
    assert not any("differs" in d or "NOT" in d for d in data["differences"])
    assert data["aibrix"] == ["1d3b1b00" + "0" * 32]
    assert data["harness"] == ["4e7a0e86" + "0" * 32]
    assert data["command"] == "uv run python -m harness.wrapup summary lost-events"
    for text in (common.summary_json(data), common.summary_markdown(data)):
        assert common.privacy_problems(text) == []


def test_assemble_moves_a_number_that_differs_out_of_the_headline():
    runs, reject, partition, files = fake_facts()
    runs[9]["result"]["probes"][0]["kind"] = "match"  # seed 0: 1 over-estimate, not 2
    reject[0] = dict(reject[0], scores=[100.0, 100.0, 0.0])
    runs[0]["valid"] = False
    data = lost.assemble(runs, reject, partition, files, False, WL)
    values = [h["worklog"] for h in data["headline"]]
    assert cite("halfopen_quiet", "halfopen_over") not in values and cite("reject_halfopen", "reject_control") \
        not in values
    assert cite("partition", "partition_control") in values
    diffs = "\n".join(data["differences"])
    assert "halfopen: the run files give over-estimates per run [(1, 8), (5, 8), (5, 8)]" in diffs
    assert "REJECT reproduction: 2 of 3 halfopen" in diffs
    assert "Valid lost-event runs: 11 of 12" in diffs
    assert "Validity computed again differs" in diffs
    assert "does not reproduce every row" in diffs
    assert common.shape_problems("lost-events", data) == []


def test_assemble_flags_a_repro_image_that_is_not_the_runs_image():
    runs, reject, partition, files = fake_facts()
    reject[0] = dict(reject[0], image_id="cd" * 32)
    data = lost.assemble(runs, reject, partition, files, True, WL)
    assert any("NOT the image ID" in d for d in data["differences"])


def test_a_failed_replay_that_mis_routes_otherwise_leaves_the_headline_text():
    """The first headline says what happened after the reconnect only where the
    run files give what WORKLOG reports; else that part is a difference."""
    runs, reject, partition, files = fake_facts()
    runs[7]["result"]["counts"]["misroute"] = 0  # noreplay seed 1: 0 mis-routes, not 2
    runs[1]["result"]["stream_lines"] = [{"kind": "replayed", "text": "x"}]  # idle seed 1: no Missed, no replay
    data = lost.assemble(runs, reject, partition, files, True, WL)
    first = data["headline"][0]
    assert first["value"] == "9 of 9" and "replay" not in first["text"]
    assert first["worklog"] == cite("reconnect")
    diffs = "\n".join(data["differences"])
    assert "blackout-noreplay: the run files give" in diffs and "mis-routes [2, 0, 3]" in diffs
    assert "Blackouts with the replay reachable" in diffs


def test_an_invalid_reset_run_does_not_count_for_the_reconnect_range():
    runs, reject, partition, files = fake_facts()
    runs[0].update(valid=False, reconnect_s=9.0)
    data = lost.assemble(runs, reject, partition, files, True, WL)
    assert data["headline"][0]["value"] == "8 of 8" and "8 of 8 runs" in data["headline"][0]["text"]


def test_a_reset_run_without_a_new_local_port_leaves_the_headline():
    """The connection open after the lift counts only if it is a new one."""
    runs, reject, partition, files = fake_facts()
    runs[4]["new_local_port"] = False
    data = lost.assemble(runs, reject, partition, files, True, WL)
    assert data["headline"][0]["worklog"] == cite("halfopen_quiet", "halfopen_over")
    assert any(d.startswith("Connection after the lift:") and "a new local port in 8 of 9" in d
               for d in data["differences"])


def test_a_reading_after_the_second_poll_leaves_the_headline(monkeypatch):
    """'At the first or second poll' holds only while every reading ends before two poll intervals."""
    runs, reject, partition, files = fake_facts()
    runs[8]["reconnect_s"] = 2 * lost.POLL_S + 0.1
    entry, anchors, _ = lost.WORKLOG["reconnect"]
    monkeypatch.setitem(lost.WORKLOG, "reconnect", (entry, anchors, (0.04, 2 * lost.POLL_S + 0.1)))
    data = lost.assemble(runs, reject, partition, files, True, WL)
    assert all("first or second poll" not in h["text"] for h in data["headline"])
    assert any(d.startswith("Connection after the lift:") for d in data["differences"])


def test_a_halfopen_run_on_a_new_port_is_named():
    runs, reject, partition, files = fake_facts()
    runs[10]["new_local_port"] = True
    data = lost.assemble(runs, reject, partition, files, True, WL)
    assert not any("It is not a reconnect" in d for d in data["differences"])
    assert any(d.startswith("halfopen: a run shows a new local port") for d in data["differences"])


def test_new_local_port():
    old = {"state": "ESTAB", "local": "gw:1", "peer": "e:5557"}
    new = {"state": "ESTAB", "local": "gw:2", "peer": "e:5557"}
    assert lost.new_local_port({"before": [old], "after": [new]})
    assert not lost.new_local_port({"before": [old], "after": [old]})
    assert not lost.new_local_port({"before": [old], "after": [old, new]})
    assert not lost.new_local_port({"before": [old], "after": [dict(new, state="SYN-SENT")]})
    assert not lost.new_local_port({"before": [old], "after": []})


def test_poll_interval_is_the_one_wait_connection_sleeps():
    """POLL_S is the sleep between the readings of harness.lost.Runner.wait_connection."""
    source = inspect.getsource(harness_lost.Runner.wait_connection)
    assert f"time.sleep({lost.POLL_S})" in source and source.count("time.sleep(") == 1


def test_write_summary_refuses_a_planted_address_in_the_lost_summary(tmp_path):
    runs, reject, partition, files = fake_facts()
    data = lost.assemble(runs, reject, partition, files, True, WL)
    data["differences"].append("gateway at " + ".".join(["10", "244", "0", "7"]))
    with pytest.raises(Stop) as e:
        common.write_summary("lost-events", data, tmp_path / "out")
    assert e.value.code == 2 and "IPv4 address" in str(e.value)
    assert "244" not in str(e.value)
    assert not (tmp_path / "out").exists()


def test_run_files_are_the_counted_ones():
    assert len(lost.RUN_FILES) == 36 and len(set(lost.RUN_FILES)) == 36
    assert not any(glob.has_magic(f) for f in lost.RUN_FILES)
    assert sum(f.endswith(".jsonl") for f in lost.RUN_FILES) == 12
    assert sum(f.endswith(".gateway.log") for f in lost.RUN_FILES) == 12
    assert sum(f.endswith("-halfopen.txt") or f.endswith("-control.txt") for f in lost.REJECT_FILES) == 6
    assert sum(f.endswith("-partition.txt") for f in lost.PARTITION_FILES) == 3
    assert sum(f.endswith("-partition-control.txt") for f in lost.PARTITION_FILES) == 3


def test_a_missing_run_file_stops_with_its_name(tmp_path):
    with pytest.raises(Stop) as e:
        lost.summarize(repo=tmp_path)
    assert e.value.code == 2
    assert lost.RUN_FILES[0] in str(e.value) and lost.PARTITION_FILES[-1] in str(e.value)


def test_worklog_holds_what_the_summary_cites():
    """Runs in CI: every cited text is on exactly one line of its entry in WORKLOG.md
    as it is, so the entries added on top of it change nothing."""
    text = (REPO / "WORKLOG.md").read_text(encoding="utf-8")
    assert lost.worklog_problems(Worklog(text, "0000000")) == []
    on_top = "# Worklog\n\n## 2026-12-31 — A later entry\n\n- All twelve runs were valid, quoted\n\n"
    assert lost.worklog_problems(Worklog(on_top + text, "0000000")) == []


def test_worklog_problems_names_a_text_that_is_gone():
    gone = Worklog(worklog_text().replace("49, 56 and 55 s after the lift", "rewritten"), "abc1234")
    problems = lost.worklog_problems(gone)
    assert len(problems) == 1 and "49, 56 and 55 s after the lift" in problems[0]


def test_summarize_checks_the_table_rows_in_worklog(tmp_path, monkeypatch):
    """summarize passes whether `harness.lost table` reproduces WORKLOG's rows on to the summary."""
    for name in lost.RUN_FILES:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x\n")
    (tmp_path / "WORKLOG.md").write_text(worklog_text())
    monkeypatch.setattr(common, "worklog_commit", lambda repo: "abc1234")
    runs, reject, partition, _ = fake_facts()
    by_name = {f"{s}.jsonl": r for s, r in zip(lost.LOST_STEMS, runs)}
    texts = iter(reject + partition)
    monkeypatch.setattr(lost, "lost_run", lambda p: by_name[Path(p).name])
    monkeypatch.setattr(lost, "parse_repro", lambda text: next(texts))
    monkeypatch.setattr(lost, "table_rows_in_worklog", lambda paths, repo: False)
    data = lost.summarize(repo=tmp_path)
    assert any("does not reproduce every row" in d for d in data["differences"])


@pytest.mark.skipif(not all((REPO / f).exists() for f in lost.RUN_FILES), reason="needs the run files under runs/")
def test_summarize_on_the_run_files():
    if common.worklog_uncommitted():
        pytest.skip(common.WORKLOG_UNCOMMITTED)
    data = lost.summarize()
    assert common.shape_problems("lost-events", data) == []
    wl = Worklog.read(REPO)
    assert [(h["value"], h["runs"], h["worklog"]) for h in data["headline"]] == [
        ("9 of 9", 9, lost.cite(wl, "reconnect", "idle_repaired", "idle_over", "reveal_repaired",
                                "noreplay_cleared", "noreplay_under", "noreplay_misroute")),
        ("12 of 24", 3, lost.cite(wl, "halfopen_quiet", "halfopen_over")),
        ("3 of 3", 6, lost.cite(wl, "reject_halfopen", "reject_control")),
        ("3 of 3", 6, lost.cite(wl, "partition", "partition_control"))]
    assert "(3 runs: under-estimates 1, 2, 3, mis-routes 2, 2, 3, no over-estimate)" in data["headline"][0]["text"]
    assert "at most 0.62 s after polling began" in data["headline"][0]["text"]
    assert sum("It is not a reconnect" in d for d in data["differences"]) == 1
    assert data["runs"] == 24
    assert data["aibrix"] == ["1d3b1b005a06f3c548f672aee8a400a1054dbc0d"]
    assert data["harness"] == ["4e7a0e8659a9b3497b20930d7a8f9f8d32e5d0cb"]
    assert len(data["derived"]) == 2 and len(data["run_files"]) == 36
    assert not any("differs" in d or "NOT" in d or "does not reproduce" in d for d in data["differences"])
    for text in (common.summary_json(data), common.summary_markdown(data)):
        assert common.privacy_problems(text) == []


def test_finding_reads_as_a_sentence():
    """The finding keeps WORKLOG's 'blackouts that the gateway's connection notices'."""
    assert lost.FINDING.startswith("Blackouts that the gateway's connection notices are repaired from the "
                                   "engine's buffer")
    assert "end in a cleared view when the replay fails" in lost.FINDING


def test_the_real_run_files_test_skips_while_worklog_is_uncommitted(monkeypatch):
    """With WORKLOG.md uncommitted, the recomputation from the real run files skips
    (with or without runs/), and says why; the real WORKLOG.md is not touched."""
    monkeypatch.setattr(common, "worklog_uncommitted", lambda repo=common.REPO: True)
    with pytest.raises(pytest.skip.Exception, match="WORKLOG.md has uncommitted changes"):
        test_summarize_on_the_run_files()


def test_the_real_run_files_test_does_not_skip_on_a_git_failure(monkeypatch, tmp_path):
    """A git that fails (here a broken GIT_DIR) stops the recomputation with git's
    message; it is not skipped with the reason that blames WORKLOG.md."""
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "nonexistent"))
    with pytest.raises(Stop, match="git log failed"):
        try:
            test_summarize_on_the_run_files()
        except pytest.skip.Exception as e:
            pytest.fail(f"skipped on a git failure: {e}")
