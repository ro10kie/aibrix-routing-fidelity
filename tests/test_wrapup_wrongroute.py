"""The wrong-route summary (harness/wrapup/wrongroute.py).

Most tests build tiny run files, a billing export and a WORKLOG.md in tmp_path,
so they run without runs/ (CI). One test recomputes from the real run
files and is skipped where runs/ is absent, or while WORKLOG.md has
uncommitted changes.
"""

import getpass
import json
import socket
import subprocess

import pytest

from harness import ttft
from harness.wrapup import common, wrongroute

LENGTHS = [512, 1024, 2048, 4096, 8192]
L4_GPU = "NVIDIA L4, 620.70.06, 23034 MiB, 210 MHz, 2040 MHz, 57.88, 18.86 W, 72.00 W"
A100_GPU = "NVIDIA A100 80GB PCIe, 620.70.06, 81920 MiB, 1410 MHz, 1410 MHz, 38.91, 279.57 W, 300.00 W"
A100_LOW = "NVIDIA A100 80GB PCIe, 620.70.06, 81920 MiB, 1410 MHz, 1410 MHz, 43.66, 100.54 W, 300.00 W"
# Per length: cold minus warm, warm TTFT (s), and the client-minus-engine gaps (ms) for cold and warm.
SHAPES = {
    "L4": ([0.104, 0.214, 0.526, 1.115, 2.444], [0.075, 0.077, 0.080, 0.086, 0.100],
           [5.0, 10, 10, 10, 10], [10, 10, 10, 10, 28.0]),
    "A100-80GB": ([0.027, 0.061, 0.130, 0.275, 0.597], [0.019, 0.020, 0.022, 0.027, 0.036],
                  [10, 10, 10, 10, 10], [9.0, 7, 7, 8, 9.4]),
}
TOTAL_REQUESTS = 475


@pytest.fixture(autouse=True)
def fixed_identity(monkeypatch):
    """The privacy check refuses the machine's user as a whole word; on GitHub's
    runners that is `runner`, also a word in harness names (harness.lost.Runner)."""
    monkeypatch.setattr(getpass, "getuser", lambda: "zz-test-user")
    monkeypatch.setattr(socket, "gethostname", lambda: "zz-test-host")


def _run(label: str, gpu: str, app_id: str, pairs: int = 3) -> dict:
    diffs, warms, cold_gaps, warm_gaps = SHAPES[label]
    requests = []
    for i, length in enumerate(LENGTHS):
        for p in range(pairs):
            for kind, t, gap in (("cold", warms[i] + diffs[i], cold_gaps[i]), ("warm", warms[i], warm_gaps[i])):
                requests.append({
                    "length": length, "kind": kind, "pair": p, "status": 200, "error": None,
                    "ttft_s": t, "first_text_s": t + 0.00019, "prompt_tokens": length + 28,
                    "cached_tokens": 0 if kind == "cold" else length, "common_prefix": length + 10,
                    "usage": {}, "idle_before": True,
                    "engine_metrics": {"time_to_first_token_ms": t * 1000 - gap, "queue_time_ms": 0.03}})
    while len(requests) < TOTAL_REQUESTS:
        requests.append({"length": 512, "kind": "warmup", "pair": None, "status": 200, "error": None,
                         "ttft_s": 0.1, "first_text_s": 0.1, "prompt_tokens": 540, "cached_tokens": 0,
                         "usage": {}})
    # One engine-counter record per length, as harness.ttft.run_lengths writes it: every request
    # of the length counted, no preemption.
    counters = {k: 0 for k in ttft.COUNTERS}
    records = {}
    for length in LENGTHS:
        n = sum(1 for r in requests if r["length"] == length)
        records[str(length)] = {"before": counters, "requests_sent": n,
                                "after": {**counters, "vllm:request_success_total": n,
                                          "vllm:time_to_first_token_seconds_count": n}}
    run = {"gpu_label": label, "gpu": gpu, "app_id": app_id, "lengths": LENGTHS, "pairs": pairs,
           "block_size": 64, "requests": requests, "metrics_per_length": records, "preflight_problems": [],
           "problems": [], "started_utc": "2026-12-08T01:07:00+00:00", "cpu": 8, "memory_mib": 32768,
           "image": "vllm/vllm-openai:v0.34.0@sha256:" + "0" * 64, "model": "Qwen/Qwen2.5-7B-Instruct",
           "smi_per_length": {"512": {"before": gpu, "after": gpu}}}
    if label == "A100-80GB":
        run["started_utc"] = "2026-12-08T01:07:20+00:00"
        run["smi_per_length"]["4096"] = {"before": A100_LOW, "after": gpu}
    run["summary"] = ttft.summarize(run)
    return run


QUOTES = ([q for q, _ in wrongroute.EXPECTED.values()] + [wrongroute.VALID_TEXT]
          + [q for _, qs in wrongroute.DERIVED.values() for q in qs]
          + [wrongroute.POWER_TEXT, wrongroute.COMMIT_TEXT, wrongroute.BILLING_TEXT])


def _worklog(on_top: int = 0) -> str:
    """A WORKLOG.md whose entry holds every quoted text, one per line in QUOTES's
    order (from line 7), under a newer entry that quotes one of them; `on_top`
    adds that many lines above everything."""
    lines = [""] * on_top + ["# Worklog", "", "## 2026-12-11 — Newer", "", f"- quoting {wrongroute.VALID_TEXT}", "",
                             wrongroute.ENTRY, ""] + [f"- {q}" for q in QUOTES] + [""]
    return "\n".join(lines)


def _ref(quote: str, on_top: int = 0) -> str:
    return f"WORKLOG.md@abc1234:{9 + on_top + QUOTES.index(quote)}"


def _write(repo, runs, worklog=None):
    for name, data in runs.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
    (repo / "WORKLOG.md").write_text(worklog if worklog is not None else _worklog())


@pytest.fixture
def tiny(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "worklog_commit", lambda repo: "abc1234")  # tmp_path is no git repository
    runs = {
        wrongroute.L4_RUN: _run("L4", L4_GPU, "ap-l4"),
        wrongroute.A100_RUN: _run("A100-80GB", A100_GPU, "ap-a100"),
        wrongroute.STOPPED_RUNS[0]: {"app_id": "ap-stop-l4", "requests": []},
        wrongroute.STOPPED_RUNS[1]: {"app_id": "ap-stop-a100", "requests": []},
        wrongroute.BILLING: [
            {"object_id": "ap-l4", "resource": "L4", "cost": "0.5"},
            {"object_id": "ap-l4", "resource": "CPU", "cost": "0.026"},
            {"object_id": "ap-a100", "resource": "A100-80GB", "cost": "0.681"},
            {"object_id": "ap-stop-l4", "resource": "L4", "cost": "0.1"},
            {"object_id": "ap-stop-a100", "resource": "A100-80GB", "cost": "0.16"},
            {"object_id": "ap-other", "resource": "CPU", "cost": "9.99"},
        ],
    }
    _write(tmp_path, runs)
    return tmp_path, runs


def test_summary_from_tiny_run_files(tiny):
    repo, _ = tiny
    data = wrongroute.summarize(repo)
    assert common.shape_problems("wrong-route", data) == []
    assert [h["value"] for h in data["headline"]] == ["104 ms → 2.44 s", "27 ms → 0.60 s", TOTAL_REQUESTS]
    assert [h["worklog"] for h in data["headline"]] == [_ref(wrongroute.EXPECTED["L4"][0]),
                                                        _ref(wrongroute.EXPECTED["A100-80GB"][0]),
                                                        _ref(wrongroute.VALID_TEXT)]
    assert [h["runs"] for h in data["headline"]] == [1, 1, 2] and data["runs"] == 2
    # the value is the median of the per-pair differences (harness.ttft.summarize's diff_p50)
    for h, gpu in zip(data["headline"][:2], ("L4", "A100-80GB")):
        assert h["text"].startswith(f"{gpu}: median of the per-pair differences in TTFT, a cold request (prefix not "
                                    "cached) minus a warm one with the same tokens, at 512 and 8,192 tokens of prefix")
    # each GPU's numbers name its own run file as their source
    assert wrongroute.L4_RUN in data["headline"][0]["source"] and wrongroute.A100_RUN not in data["headline"][0]["source"]
    assert wrongroute.A100_RUN in data["headline"][1]["source"] and wrongroute.L4_RUN not in data["headline"][1]["source"]
    assert data["aibrix"] == [] and data["harness"] == []
    derived_refs = [_ref(qs[0]) if len(qs) == 1 else f"{_ref(qs[0])}-{_ref(qs[-1]).split(':')[1]}"
                    for _, qs in wrongroute.DERIVED.values()]
    assert [d["worklog"] for d in data["derived"]] == derived_refs
    assert "$0.53, $0.68, $0.26, $1.47" in data["derived"][-1]["text"]
    assert not [d for d in data["differences"] if " reports " in d or "differs" in d]
    assert any("4 min 26 s (L4), 4 min 46 s (A100-80GB)" in d for d in data["differences"])
    assert any("except 100.54 W (before L=4096)" in d for d in data["differences"])
    assert [f["name"] for f in data["run_files"]] == wrongroute.RUN_FILES
    assert "NVIDIA L4 (driver 620.70.06, 23034 MiB, power limit 72.00 W)" in data["hardware"]
    for text in (common.summary_json(data), common.summary_markdown(data)):
        assert common.privacy_problems(text) == []


def test_a_number_that_differs_from_worklog_leaves_the_headline(tmp_path, tiny):
    repo, runs = tiny
    run = runs[wrongroute.L4_RUN]
    for r in run["requests"]:
        if r["kind"] == "cold" and r["length"] == 512:
            r["ttft_s"] += 0.006            # 110 ms instead of 104
            r["first_text_s"] += 0.006
            r["engine_metrics"]["time_to_first_token_ms"] += 6
    run["summary"] = ttft.summarize(run)
    _write(repo, runs)
    data = wrongroute.summarize(repo)
    assert [h["value"] for h in data["headline"]][0] == "2.44 s"  # 104 ms left out, 2.44 s kept
    assert any(d.startswith(f"{_ref(wrongroute.EXPECTED['L4'][0])} reports 104 ms for L4 at L=512")
               and "gives 110 ms" in d for d in data["differences"])
    assert common.shape_problems("wrong-route", data) == []


def test_a_stored_summary_that_differs_is_named(tiny):
    repo, runs = tiny
    runs[wrongroute.A100_RUN]["summary"] = []
    runs[wrongroute.A100_RUN]["problems"] = ["planted"]
    _write(repo, runs)
    data = wrongroute.summarize(repo)
    assert any("differs from the summary stored" in d for d in data["differences"])
    assert any("differs from the problems stored" in d for d in data["differences"])


@pytest.mark.parametrize("break_run", [
    lambda run: run.__setitem__("aborted", "RuntimeError: the container stopped"),
    lambda run: run["metrics_per_length"].pop("8192"),
])
def test_a_run_that_stopped_early_or_lacks_a_counter_record_is_not_valid(tiny, break_run):
    """Validity is recomputed with the run's 'aborted' (as harness.modal_ttft.run_on
    does) and with a counter record required for every length: either one keeps
    'both runs valid' out of the headline, while the TTFT numbers stay."""
    repo, runs = tiny
    break_run(runs[wrongroute.L4_RUN])
    _write(repo, runs)
    data = wrongroute.summarize(repo)
    assert [h["value"] for h in data["headline"]] == ["104 ms → 2.44 s", "27 ms → 0.60 s"]
    assert any(d.startswith(f"{_ref(wrongroute.VALID_TEXT)} reports both runs valid") and "Left out" in d
               for d in data["differences"])
    assert any("differs from the problems stored" in d for d in data["differences"])


def test_an_entry_added_on_top_moves_only_the_cited_numbers(tiny):
    repo, runs = tiny
    _write(repo, runs, worklog=_worklog(on_top=3))
    data = wrongroute.summarize(repo)
    assert data["headline"][0]["worklog"] == _ref(wrongroute.EXPECTED["L4"][0], on_top=3)


def test_a_quoted_text_that_is_gone_stops(tiny):
    repo, runs = tiny
    _write(repo, runs, worklog=_worklog().replace(wrongroute.POWER_TEXT, "rewritten"))
    with pytest.raises(common.Stop) as e:
        wrongroute.summarize(repo)
    assert e.value.code == 2 and "0 lines" in str(e.value)


def test_the_real_worklog_holds_every_quoted_text():
    """Runs in CI: every quoted text is on exactly one line of the entry in WORKLOG.md as it is."""
    wl = common.Worklog((common.REPO / "WORKLOG.md").read_text(encoding="utf-8"), "0000000")
    for quote in QUOTES:
        wl.line(quote, wrongroute.ENTRY)


def test_missing_run_file_stops(tiny):
    repo, _ = tiny
    (repo / wrongroute.BILLING).unlink()
    with pytest.raises(common.Stop) as e:
        wrongroute.summarize(repo)
    assert e.value.code == 2 and wrongroute.BILLING in str(e.value)


def test_write_refuses_a_planted_address_and_an_existing_directory(tiny):
    repo, _ = tiny
    data = wrongroute.summarize(repo)
    out = repo / "results" / "wrong-route"
    bad = dict(data, hardware=data["hardware"] + " at " + ".".join(["10", "20", "30", "40"]))
    with pytest.raises(common.Stop) as e:
        common.write_summary("wrong-route", bad, out)
    assert e.value.code == 2 and "IPv4 address" in str(e.value) and "10.20" not in str(e.value)
    assert not out.exists()
    common.write_summary("wrong-route", data, out)
    with pytest.raises(common.Stop):
        common.write_summary("wrong-route", data, out)


def test_harness_commit_time_matches_git():
    got = subprocess.run(["git", "-C", str(common.REPO), "show", "-s", "--format=%cI", wrongroute.HARNESS_COMMIT],
                         capture_output=True, text=True)
    if got.returncode != 0:
        pytest.skip("commit not in this clone")
    assert got.stdout.strip() == wrongroute.HARNESS_COMMIT_TIME


@pytest.mark.skipif(not all((common.REPO / f).exists() for f in wrongroute.RUN_FILES),
                    reason="needs the run files under runs/ttft/")
def test_real_run_files_give_what_worklog_reports():
    if common.worklog_uncommitted():
        pytest.skip(common.WORKLOG_UNCOMMITTED)
    data = wrongroute.summarize()
    assert common.shape_problems("wrong-route", data) == []
    assert [h["value"] for h in data["headline"]] == ["104 ms → 2.44 s", "27 ms → 0.60 s", 475]
    # both stored runs are valid under the current checks: a counter record for every length, not aborted
    for name in (wrongroute.L4_RUN, wrongroute.A100_RUN):
        run = json.loads((common.REPO / name).read_text(encoding="utf-8"))
        assert ttft.validity(run, run["gpu_label"]) == [] and not run.get("aborted")
        assert sorted(run["metrics_per_length"], key=int) == [str(L) for L in run["lengths"]]
    assert len(data["derived"]) == len(wrongroute.DERIVED)
    assert not [d for d in data["differences"] if " reports " in d or "differs" in d]
    sha = {f["name"]: f["sha256"] for f in data["run_files"]}
    assert sha[wrongroute.L4_RUN].startswith("75c6fd7f31f8ec18")
    assert sha[wrongroute.A100_RUN].startswith("a9c7b5c7340ba54f")
    for text in (common.summary_json(data), common.summary_markdown(data)):
        assert common.privacy_problems(text) == []


def test_the_real_run_files_test_skips_while_worklog_is_uncommitted(monkeypatch):
    """With WORKLOG.md uncommitted, the recomputation from the real run files skips
    (with or without runs/), and says why; the real WORKLOG.md is not touched."""
    monkeypatch.setattr(common, "worklog_uncommitted", lambda repo=common.REPO: True)
    with pytest.raises(pytest.skip.Exception, match="WORKLOG.md has uncommitted changes"):
        test_real_run_files_give_what_worklog_reports()
