"""The pure parts of the validation on GPU engines (harness/modal_validate.py)."""

import json

from harness import modal_validate as mv
from harness import verify
from harness.modal_engines import vllm_args

TUNNELS = {"http": ["r1.modal.host", 1001], "pub": ["r2.modal.host", 1002], "replay": ["r3.modal.host", 1003]}


def test_standin_has_a_new_name_per_generation_and_an_engine_container_name():
    a, b = mv.standin("e0", TUNNELS, 7), mv.standin("e0", TUNNELS, 8)
    assert a["metadata"]["name"] == "modal-e0-g7" and b["metadata"]["name"] == "modal-e0-g8"
    assert a["spec"]["containers"][0]["name"] == "vllm" == mv.CONTAINER
    assert a["metadata"]["labels"]["app"] == "vllm-modal" and mv.SELECTOR == "app=vllm-modal"
    assert mv.engine_of("modal-e1-g12") == "e1"


def test_cache_line_needs_the_run_cache():
    text = 'x\nvllm:cache_config_info{block_size="64",cache_dtype="auto",num_gpu_blocks="128"} 1.0\n'
    facts = mv.cache_facts(text)
    assert facts["block_size"] == "64" and facts["num_gpu_blocks"] == "128"
    assert mv.cache_line(facts)
    assert not mv.cache_line(mv.cache_facts(text.replace('"128"', '"9000"')))
    assert not mv.cache_line(mv.cache_facts(text.replace('"64"', '"16"')))
    assert mv.cache_facts("nothing") == {}


def test_restart_problems():
    before = {"e0": {"restarts": 3, "unasked": 0}, "e1": {"restarts": 3, "unasked": 0}}
    ok = {"e0": {"restarts": 4, "unasked": 0}, "e1": {"restarts": 3, "unasked": 0}}
    assert mv.restart_problems(before, ok, ["e0"]) == []
    assert mv.restart_problems(before, before, []) == []
    assert "e0: restarted 1 times, expected 0" in " ".join(mv.restart_problems(before, ok, []))
    assert "e1: restarted 0 times, expected 1" in " ".join(mv.restart_problems(before, ok, ["e0", "e1"]))
    crash = {"e0": {"restarts": 5, "unasked": 1}, "e1": {"restarts": 3, "unasked": 0}}
    problems = " ".join(mv.restart_problems(before, crash, ["e0"]))
    assert "restarted 2 times" in problems and "exited without being told to" in problems
    assert "not recorded" in " ".join(mv.restart_problems({}, ok, ["e0"]))


def test_verify_treats_modal_kill_as_an_engine_restart():
    fault = {"fault": "modal_kill", "pod": "modal-e0-g3", "container": "vllm", "injected_utc": "2026-12-08T01:00:00+00:00",
             "container_started_utc": "2026-12-08T01:00:09+00:00"}
    assert verify.expected_restarts(fault) == {("modal-e0-g3", "vllm"): 1}
    assert verify.engine_restarted_pods(fault) == ["modal-e0-g3"]
    assert verify.boundaries(fault)["modal-e0-g3"].startswith("2026-12-08T01:00:10")


class FakeKube:
    def __init__(self, pods):
        self.pods_seq = pods

    def pod_json(self, name):
        return self.pods_seq.pop(0) if len(self.pods_seq) > 1 else self.pods_seq[0]


def pod(restarts, ready, cid, started="2026-12-08T01:00:09Z"):
    return {"metadata": {"uid": "u1"}, "spec": {"nodeName": "n"},
            "status": {"podIP": "10.0.0.9", "conditions": [{"type": "Ready", "status": "True" if ready else "False"}],
                       "containerStatuses": [{"name": "vllm", "restartCount": restarts, "containerID": f"containerd://{cid}",
                                              "state": {"running": {"startedAt": started}}}]}}


def test_modal_kill_sends_kill_and_waits_for_the_standin(monkeypatch):
    state = {"e0": {"restarts": 2, "unasked": 0}}

    class State(dict):
        def __setitem__(self, k, v):
            super().__setitem__(k, v)
            if k == "e0:command" and v == "kill":
                super().__setitem__("e0", {"restarts": 3, "unasked": 0})

    s = State(state)
    monkeypatch.setattr(mv, "_STATE", s)
    monkeypatch.setattr(mv.faults.time, "sleep", lambda _: None)
    kube = FakeKube([pod(0, True, "a"), pod(0, False, "a"), pod(1, False, "b"), pod(1, True, "b")])
    rec = mv.modal_kill(kube, "modal-e0-g4", timeout_s=30)
    assert s["e0:command"] == "kill"
    assert rec["fault"] == "modal_kill" and rec["container"] == "vllm" and rec["engine"] == "e0"
    assert rec["restart_count_before"] == 0 and rec["restart_count_after"] == 1
    assert rec["container_id_before"] == "a" and rec["container_id_after"] == "b"
    assert rec["engine_restarts"] == [2, 3]


def test_engine_args_behind_the_proxy():
    a = vllm_args("m", "s", 2048, mv.ENGINE_EXTRA, mv.REVISION, proxy=True)
    assert a[a.index("--host") + 1] == "127.0.0.1" and a[a.index("--port") + 1] == "8001"
    assert a[a.index("--revision") + 1] == mv.REVISION
    assert "--num-gpu-blocks-override=128" in a and "--enable-per-request-metrics" in a
    b = vllm_args("m", "s", 2048, [], None, proxy=False)
    assert "--host" not in b and b[b.index("--port") + 1] == "8000" and "--revision" not in b


def test_plan():
    assert mv.plan("smoke") == [("restart", 0), ("evict", 0), ("evict-reset", 0)]
    assert len(mv.plan("runs")) == 9 and mv.plan("runs")[:3] == [("restart", 0), ("restart", 1), ("restart", 2)]


def write(tmp_path, name, rows):
    p = tmp_path / name
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return p


def test_run_valid_needs_both_rows():
    ok_ver = {"type": "verification", "valid": True, "problems": []}
    assert mv.run_valid([ok_ver, {"type": "modal_check", "problems": []}]) == (True, [])
    assert mv.run_valid([ok_ver]) == (False, ["no modal_check row"])
    assert not mv.run_valid([ok_ver, {"type": "modal_check", "problems": ["x"]}])[0]
    assert not mv.run_valid([{"type": "verification", "valid": False, "problems": ["y"]},
                             {"type": "modal_check", "problems": []}])[0]


def test_table_and_outcomes(tmp_path):
    restart = write(tmp_path, "a-scenario-modal_kill.jsonl", [
        {"type": "run", "kind": "scenario:modal_kill", "args": {"seed": 0}},
        {"type": "verification", "valid": True, "problems": [],
         "stale": {"stale": 0, "routed": 2}, "patterns": {"p": {"pattern": "H"}}, "stale_scores": [{"score": 0.0}]},
        {"type": "modal_check", "problems": []}])
    reset = write(tmp_path, "b-evict-reset.jsonl", [
        {"type": "run", "kind": "evict-reset", "args": {"seed": 1}},
        {"type": "evict_result", "counts": {"type": {"match": 7, "over": 1}, "misroute": 0, "lag": 0},
         "first_probe_to_victim": 17, "all_blocks_cleared_seqs": [5],
         "probes": [{"index": 17, "kind": "over"}, {"index": 18, "kind": "match"}]},
        {"type": "verification", "valid": True, "problems": []},
        {"type": "modal_check", "problems": ["engine e0: restarted 1 times, expected 0"]}])
    laptop = write(tmp_path, "c-evict.jsonl", [
        {"type": "run", "kind": "evict", "args": {"seed": 0}},
        {"type": "evict_result", "counts": {"type": {"match": 8}, "misroute": 0, "lag": 0}},
        {"type": "verification", "valid": True, "problems": []}])
    assert mv.outcome(mv.read_rows(restart)) == {"stale": 0, "routed_after": 2, "pattern": ["H"], "stale_scores": [0.0]}
    o = mv.outcome(mv.read_rows(reset))
    assert o["first_probe_kind"] == "over" and o["all_blocks_cleared_seqs"] == [5]
    t = mv.table([laptop], [restart, reset])
    lines = t.splitlines()
    assert lines[2].startswith("| laptop CPU | evict | 0 | True |")
    assert "| Modal L4 | restart | 0 | True |" in t
    # A GPU run with a modal_check problem is not valid, and its outcome is left out.
    row = next(l for l in lines if "b-evict-reset" in l)
    assert "| False | - |" in row and "restarted 1 times" in row


def test_timing_share(tmp_path):
    rows = [{"type": "run", "kind": "evict"},
            {"type": "request", "status": 200, "latency_s": 1.0,
             "engine_metrics": {"queue_time_ms": 1, "time_to_first_token_ms": 9, "generation_time_ms": 40}},
            {"type": "request", "status": 200, "latency_s": 0.1,
             "engine_metrics": {"queue_time_ms": 1, "time_to_first_token_ms": 9, "generation_time_ms": 50}},
            {"type": "request", "status": 200, "latency_s": 1.0, "engine_metrics": None},
            {"type": "request", "status": 500, "latency_s": 1.0, "engine_metrics": {"queue_time_ms": 1}}]
    t = mv.timing([write(tmp_path, "r.jsonl", rows)])
    assert t == {"requests": 2, "median": 0.6, "max": 0.6, "over_half": 1}


def test_spare_seeds_are_shared_by_a_scenario(monkeypatch):
    calls = []

    class S(mv.GpuSession):
        def __init__(self):
            self.args = type("A", (), {"mode": "runs"})()

        def engines_alive(self, calls_):
            pass

        def one_run(self, kind, seed):
            calls.append((kind, seed))
            return {"valid": seed >= 3 or kind != "restart"}

    S().runs({})
    restart = [c for c in calls if c[0] == "restart"]
    assert restart == [("restart", 0), ("restart", 3), ("restart", 1), ("restart", 4), ("restart", 2)]
    assert len(calls) == 11
