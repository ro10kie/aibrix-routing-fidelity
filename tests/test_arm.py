"""Rerun planning of one verification arm (harness/arm.py)."""

import json

from harness.arm import run_validity, seeds_to_run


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
