"""Rerun planning of one verification arm (harness/arm.py)."""

import argparse
import json

import pytest

import harness.arm
from harness.arm import Arm, run_validity, seeds_to_run
from harness.verify import VMODULE


def test_three_valid_runs_need_no_more():
    assert seeds_to_run([]) == [0, 1, 2]
    assert seeds_to_run([True, True]) == [2]
    assert seeds_to_run([True, True, True]) == []


def test_an_invalid_run_is_repeated_with_the_next_seed_at_most_twice():
    assert seeds_to_run([True, False, True]) == [3]
    assert seeds_to_run([True, False, True, False]) == [4]
    assert seeds_to_run([False, False, False, False, False]) == []


def test_run_validity_reads_the_verification_row(tmp_path):
    assert run_validity(None) == (False, "no run file")
    path = tmp_path / "r.jsonl"
    path.write_text(json.dumps({"type": "run"}) + "\n")
    assert run_validity(path) == (False, "no verification row")
    path.write_text(json.dumps({"type": "verification", "valid": False, "checks_ok": False,
                                "problems": ["gateway restart_count changed: 0 -> 1"]}) + "\n")
    assert run_validity(path) == (False, "scenario checks failed; gateway restart_count changed: 0 -> 1")


def test_the_arm_checks_the_gateway_before_it_starts(monkeypatch, tmp_path):
    config = {"image": "aibrix/gateway-plugins:base", "auto_blend": True, "args": [VMODULE]}

    class FakeKube:
        def __init__(self, context):
            pass

        def gateway_config(self):
            return config

    monkeypatch.setattr(harness.arm, "Kube", FakeKube)
    arm = Arm(argparse.Namespace(out=tmp_path, context="kind", gateway_image="base", only=None))
    arm.check_gateway()
    config = {**config, "auto_blend": False}
    with pytest.raises(SystemExit, match="auto-blend off"):
        arm.check_gateway()
    config = {**config, "auto_blend": True, "image": "aibrix/gateway-plugins:nightly"}
    with pytest.raises(SystemExit, match="gateway runs aibrix/gateway-plugins:nightly"):
        arm.check_gateway()


def test_the_arm_runs_the_scenarios_in_the_order_of_section_5_7(monkeypatch, tmp_path):
    calls = []
    arm = Arm(argparse.Namespace(out=tmp_path, context="kind", gateway_image="base", only=None))
    monkeypatch.setattr(arm, "check_gateway", lambda: calls.append("check"))
    monkeypatch.setattr(arm, "setup", lambda engines: calls.append(f"setup {engines}"))
    monkeypatch.setattr(arm, "teardown", lambda engines: calls.append(f"teardown {engines}"))

    def run_one(label, scenario, seed):
        calls.append(f"{label} {seed}")
        return {"valid": (label, seed) != ("V4", 1)}  # one invalid run: V4 gets seed 3

    monkeypatch.setattr(arm, "run_one", run_one)
    arm.run()
    seeds = lambda label, extra=(): [f"{label} {s}" for s in (0, 1, 2, *extra)]  # noqa: E731
    assert calls == (["check", "setup vllm"] + seeds("V1") + seeds("V2") + seeds("V4", (3,)) + seeds("V5")
                     + seeds("V6") + seeds("V7") + ["teardown vllm", "setup sidecar"] + seeds("V8")
                     + ["teardown sidecar", "setup stormservice"] + seeds("V3") + ["teardown stormservice"])
