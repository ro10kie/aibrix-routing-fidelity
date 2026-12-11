"""harness/wrapup/gpu.py: the summary of the validation on GPU engines.

Most tests build tiny run files and a tiny WORKLOG.md in tmp_path, so they
run without runs/ (CI). One test recomputes from the real run files and is
skipped when they are not there, or while WORKLOG.md has uncommitted changes.
"""

import getpass
import json
import socket
from pathlib import Path

import pytest

from harness import modal_validate as mv
from harness.wrapup import common, gpu
from harness.wrapup.common import REPO, Stop

PIN = "1d3b1b005a06f3c548f672aee8a400a1054dbc0d"
HARNESS = "ed13139543d020b24d97812aed1d584cc85e9a59"
IMAGE_ID = "sha256:" + "ab" * 32


@pytest.fixture(autouse=True)
def fixed_identity(monkeypatch):
    """The privacy check refuses the machine's user as a whole word; on GitHub's
    runners that is `runner`, also a word in harness names (harness.lost.Runner)."""
    monkeypatch.setattr(getpass, "getuser", lambda: "zz-test-user")
    monkeypatch.setattr(socket, "gethostname", lambda: "zz-test-host")


def _rows_restart(seed: int, laptop: bool, stale: int = 0, routed: int | None = None) -> list[dict]:
    run = {"type": "run", "kind": "scenario:restart_container" if laptop else "scenario:modal_kill",
           "args": {"seed": seed},
           "gateway_config": {"image": f"aibrix/gateway-plugins:{'c' * 40 if laptop else 'nightly'}",
                              "image_id": f"import@{IMAGE_ID}"},
           "expected_gateway": {"image_id": IMAGE_ID},
           "harness": {"commit": "6" * 40 if laptop else HARNESS, "changed": False}}
    fault = {"type": "fault", "pod": "p0", "container_started_utc": "2026-12-08T02:21:52+00:00",
             "ready_utc": "2026-12-08T02:23:00.000+00:00"}
    ver = {"type": "verification", "valid": True, "problems": [],
           "stale": {"stale": stale, "routed": [4, 4, 0][seed] if routed is None else routed},
           "patterns": {"p0": {"pattern": "H", "unsubscribed_utc": f"2026-12-08T02:21:53.{[0, 4, 8][seed]}00+00:00",
                               "subscribed_utc": ["2026-12-08T02:22:44.000+00:00", "2026-12-08T02:22:54.400+00:00",
                                                  "2026-12-08T02:22:49.800+00:00"][seed]}},
           "stale_scores": [{"score": 0.0}]}
    rows = [run, fault, ver]
    return rows if laptop else rows + [{"type": "modal_check", "problems": []}]


def _rows_evict(kind: str, seed: int, laptop: bool) -> list[dict]:
    run = {"type": "run", "kind": kind, "args": {"seed": seed}, "pinned_commit": PIN, "gateway_problems": [],
           "gateway_config": {"image": "aibrix/gateway-plugins:nightly", "image_id": f"import@{IMAGE_ID}"},
           "harness": {"commit": "0" * 40 if laptop else HARNESS, "changed": False}}
    types = {"match": 8} if kind == "evict" else {"match": 7, "over": 1}
    res = {"type": "evict_result", "counts": {"type": types, "view_victim_pod": types,
                                              "view_control_pod": {"match": 8}, "misroute": 0, "lag": 0,
                                              "unclassified": {}}}
    if kind == "evict-reset":
        res.update(first_probe_to_victim=16, probes=[{"index": 16, "kind": "over"}], all_blocks_cleared_seqs=[5])
    rows = [run, res, {"type": "verification", "valid": True, "problems": []}]
    return rows if laptop else rows + [{"type": "modal_check", "problems": []}]


def _write_rows(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def _seed(name: str, names: list[str]) -> int:
    kind = [n for n in names if _kind(n) == _kind(name)]
    return kind.index(name)


def _kind(name: str) -> str:
    return "restart" if "scenario-" in name else ("evict-reset" if "evict-reset" in name else "evict")


def _worklog(table: str) -> str:
    snippets = [gpu.W_SETUP, gpu.W_CLUSTER, gpu.W_HARNESS, gpu.W_VALID, gpu.W_LAPTOP_RESTART, gpu.W_TABLE_CMD,
                gpu.W_RESTART, gpu.W_ROUTED, gpu.W_EVICT, gpu.W_RESET, gpu.W_COST, gpu.W_COST_END]
    return "\n".join(["# Worklog", "", "## A later entry", "", gpu.W_EVICT, "", gpu.ENTRY, ""]
                     + [f"{s} ..." for s in snippets] + ["", table, "", "## An earlier entry", "", gpu.W_RESET, ""])


@pytest.fixture
def tiny(tmp_path, monkeypatch):
    """A repository in tmp_path with every run file gpu.RUN_FILES names, and a WORKLOG.md
    (cited as of a made-up commit: tmp_path is no git repository)."""
    monkeypatch.setattr(common, "worklog_commit", lambda repo: "abc1234")
    for names, laptop in ((gpu.GPU_RUNS, False), (gpu.LAPTOP_RUNS, True)):
        for n in names:
            k = _kind(n)
            rows = (_rows_restart(_seed(n, names), laptop) if k == "restart"
                    else _rows_evict(k, _seed(n, names), laptop))
            _write_rows(tmp_path / n, rows)
    engine = {"gpu": "NVIDIA L4, 1.2.3, 100 MiB", "cache": {"block_size": "64", "num_gpu_blocks": "128"}}
    session = {"engines": {"e0": engine, "e1": engine},
               "runs": [{"kind": k, "seed": s} for k in mv.SCENARIOS for s in (0, 1, 2)]}
    (tmp_path / gpu.SESSION).write_text(json.dumps(session))
    (tmp_path / gpu.SESSION_LOG).write_text("".join(f"(EngineCore pid={i}) INFO Initializing a V1 LLM engine "
                                                    "(v0.34.0) with config: ...\n" for i in range(4)))
    table = mv.table([tmp_path / n for n in gpu.LAPTOP_RUNS], [tmp_path / n for n in gpu.GPU_RUNS])
    (tmp_path / gpu.SAVED_TABLE).write_text(table + "\n")
    (tmp_path / "WORKLOG.md").write_text(_worklog(table))
    return tmp_path


def test_summary_from_tiny_run_files(tiny):
    d = gpu.summarize(tiny)
    assert common.shape_problems("gpu-validation", d) == []
    assert [h["value"] for h in d["headline"]] == ["9 of 9", 0, "24 of 24", 1]
    lines = (tiny / "WORKLOG.md").read_text().split("\n")
    snippets = [gpu.W_VALID, gpu.W_RESTART, gpu.W_EVICT, gpu.W_RESET]
    for h, s in zip(d["headline"], snippets):
        assert h["worklog"].startswith("WORKLOG.md@abc1234:")
        n = int(h["worklog"].split(":")[1].split("-")[0])
        assert s in lines[n - 1]
        assert lines.index(gpu.ENTRY) < n - 1  # the line in the GPU entry, not the same text elsewhere
    restart_text = d["headline"][1]["text"]
    assert "contains the fix (#3774, 4aa5a934)" in restart_text and "pattern" not in restart_text
    assert "(seed 2: no request reached the restarted pod; its 1 stale score was 0)" in restart_text
    assert "-" in d["headline"][1]["worklog"]  # the restart line and the line on seed 2
    assert any("its 4 engine startup lines all name v0.34.0" in x and "The digest is in none" in x
               for x in d["differences"])
    assert d["runs"] == 9 and d["aibrix"] == [PIN] and d["harness"] == [HARNESS]
    assert len(d["run_files"]) == len(gpu.RUN_FILES)
    assert [f["name"] for f in d["run_files"]] == gpu.RUN_FILES
    assert not any("left out of the headline" in x for x in d["differences"])
    assert not any("same classes" in x or "differs from" in x or "not, verbatim" in x for x in d["differences"])
    assert not any(x.startswith(("Unsubscribed delays", "Subscribed delays")) for x in d["differences"])
    assert [round(float(x), 1) for x in d["derived"][0]["text"].split("Unsubscribed ")[1].split(" s")[0]
            .split(", ")] == [1.0, 1.4, 1.8]
    assert "one NVIDIA L4 each (driver 1.2.3, 100 MiB)" in d["hardware"] and "128 KV blocks of 64 tokens" in d["hardware"]
    assert common.privacy_problems(common.summary_json(d)) == []
    assert common.privacy_problems(common.summary_markdown(d)) == []


def test_summary_writes_and_refuses_an_existing_directory(tiny, tmp_path_factory):
    d = gpu.summarize(tiny)
    out = tmp_path_factory.mktemp("results") / "gpu-validation"
    written = common.write_summary("gpu-validation", d, out)
    assert [p.name for p in written] == ["summary.json", "summary.md"]
    assert json.loads((out / "summary.json").read_text())["command"] == \
        "uv run python -m harness.wrapup summary gpu-validation"
    with pytest.raises(Stop) as e:
        common.write_summary("gpu-validation", d, out)
    assert e.value.code == 2


def test_a_stale_restart_is_left_out_of_the_headline_and_recorded(tiny):
    _write_rows(tiny / gpu.GPU_RUNS[1], _rows_restart(1, laptop=False, stale=1))
    d = gpu.summarize(tiny)
    assert [h["value"] for h in d["headline"]] == ["9 of 9", "24 of 24", 1]
    assert any(x.startswith("Restart on L4") and "left out of the headline" in x for x in d["differences"])
    assert any("same classes" in x for x in d["differences"])
    assert any("differs from runs/gpu-validate/table.md" in x for x in d["differences"])


def test_an_invalid_run_is_left_out_of_every_count_and_named(tiny):
    """An invalid GPU evict run does not feed the eviction count: 16 of 16 is not what
    WORKLOG reports, so the item leaves the headline, and the run is named."""
    rows = _rows_evict("evict", 0, laptop=False)
    rows[-1] = {"type": "modal_check", "problems": ["engine restarted"]}
    _write_rows(tiny / gpu.GPU_RUNS[3], rows)
    d = gpu.summarize(tiny)
    assert [h["value"] for h in d["headline"]] == [0, 1]
    name = Path(gpu.GPU_RUNS[3]).name
    assert any(x.startswith("Not valid (harness.modal_validate.run_valid), so left out of every count below: "
                            + name) for x in d["differences"])
    assert any(x.startswith("Eviction on L4") and "'16 of 16'" in x for x in d["differences"])
    assert any(x.startswith("Valid GPU runs") and "'8 of 9'" in x for x in d["differences"])


def test_an_invalid_restart_run_is_left_out_of_the_restart_count(tiny):
    rows = _rows_restart(1, laptop=False)
    rows[2]["valid"] = False
    _write_rows(tiny / gpu.GPU_RUNS[1], rows)
    d = gpu.summarize(tiny)
    assert [h["value"] for h in d["headline"]] == ["24 of 24", 1]
    assert any(x.startswith("Restart on L4") and "[0, 0]" in x for x in d["differences"])
    assert len(d["derived"][0]["text"].split("Unsubscribed ")[1].split(" s")[0].split(", ")) == 2


def test_an_invalid_reset_run_is_left_out_of_the_reset_count(tiny):
    """An invalid GPU evict-reset run does not feed the one over-estimate per run: the
    two valid runs give [1, 1] and 14 other matches, not WORKLOG's 1 and 21."""
    rows = _rows_evict("evict-reset", 0, laptop=False)
    rows[-1] = {"type": "modal_check", "problems": ["engine restarted"]}
    _write_rows(tiny / gpu.GPU_RUNS[6], rows)
    d = gpu.summarize(tiny)
    assert [h["value"] for h in d["headline"]] == [0, "24 of 24"]
    name = Path(gpu.GPU_RUNS[6]).name
    assert any(x.startswith("Not valid (harness.modal_validate.run_valid), so left out of every count below: "
                            + name) for x in d["differences"])
    assert any(x.startswith("Reset on L4") and "'over_per_run': [1, 1]" in x and "'other_matched': 14" in x
               for x in d["differences"])


def test_the_finding_states_the_limits(tiny):
    """Only the fixed gateway ran, the restart was the stand-in's, async scheduling was not read
    (docs/design.md 5.12)."""
    text = gpu.summarize(tiny)["finding"]
    for want in ("only that gateway ran, not the base",
                 "the base's stale window after a restart was not reproduced on GPUs", "the restart was a stand-in's",
                 "the engine was not a container of the restarted pod", "whether async scheduling was on was not read"):
        assert want in text, want


def test_routed_counts_unlike_worklog_drop_the_caveat(tiny):
    _write_rows(tiny / gpu.GPU_RUNS[2], _rows_restart(2, laptop=False, routed=3))
    d = gpu.summarize(tiny)
    assert d["headline"][1]["value"] == 0 and "no request reached" not in d["headline"][1]["text"]
    assert any(x.startswith("Requests routed to the restarted pod") and "[4, 4, 3]" in x for x in d["differences"])


def test_a_missing_run_file_stops_with_its_name(tiny):
    (tiny / gpu.GPU_RUNS[4]).unlink()
    with pytest.raises(Stop) as e:
        gpu.summarize(tiny)
    assert e.value.code == 2 and gpu.GPU_RUNS[4] in str(e.value)


def test_a_worklog_line_that_moved_out_of_the_entry_stops(tiny):
    wl = tiny / "WORKLOG.md"
    wl.write_text(wl.read_text().replace(f"{gpu.W_VALID} ...", "rewritten"))
    with pytest.raises(Stop) as e:
        gpu.summarize(tiny)
    assert e.value.code == 2 and "0 lines" in str(e.value)


def test_a_planted_address_is_refused_and_nothing_written(tiny, tmp_path_factory):
    d = gpu.summarize(tiny)
    d["differences"].append("seen at " + ".".join(["10", "244", "0", "86"]))
    out = tmp_path_factory.mktemp("results") / "gpu-validation"
    with pytest.raises(Stop) as e:
        common.write_summary("gpu-validation", d, out)
    assert e.value.code == 2 and "IPv4 address" in str(e.value) and "244" not in str(e.value)
    assert not out.exists()


@pytest.mark.skipif(not (REPO / "runs" / "gpu-validate").exists(), reason="needs the run files under runs/")
def test_real_run_files_give_worklogs_numbers():
    if common.worklog_uncommitted():
        pytest.skip(common.WORKLOG_UNCOMMITTED)
    d = gpu.summarize()
    assert common.shape_problems("gpu-validation", d) == []
    assert [h["value"] for h in d["headline"]] == ["9 of 9", 0, "24 of 24", 1]
    assert not any("left out of the headline" in x for x in d["differences"])
    assert not any("same classes" in x or "differs from" in x or "not, verbatim" in x for x in d["differences"])
    assert d["aibrix"] == [PIN] and d["harness"] == [HARNESS] and d["runs"] == 9
    assert common.privacy_problems(common.summary_json(d)) == []
    assert common.privacy_problems(common.summary_markdown(d)) == []


def test_the_real_run_files_test_skips_while_worklog_is_uncommitted(monkeypatch):
    """With WORKLOG.md uncommitted, the recomputation from the real run files skips
    (with or without runs/), and says why; the real WORKLOG.md is not touched."""
    monkeypatch.setattr(common, "worklog_uncommitted", lambda repo=common.REPO: True)
    with pytest.raises(pytest.skip.Exception, match="WORKLOG.md has uncommitted changes"):
        test_real_run_files_give_worklogs_numbers()
