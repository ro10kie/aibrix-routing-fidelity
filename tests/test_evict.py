"""The eviction runner's pure parts (harness/evict.py): prompts and the table."""

import json

from harness import evict


def test_build_prompts_is_deterministic_and_probes_share_the_system_prompt():
    a = evict.build_prompts(0, "evict", 8, 40, 13, 3)
    b = evict.build_prompts(0, "evict", 8, 40, 13, 3)
    assert [s.messages_for_turn(0) for s in a[0] + a[1] + a[2]] == [s.messages_for_turn(0) for s in b[0] + b[1] + b[2]]
    warm, probe, fill = a
    assert all(w.system_prompt == p.system_prompt and w.user_messages != p.user_messages for w, p in zip(warm, probe))
    assert len({s.system_prompt for s in fill}) == 3 and len(fill[0].system_prompt) < len(warm[0].system_prompt)
    other = evict.build_prompts(1, "evict", 8, 40, 13, 3)
    assert other[0][0].system_prompt != warm[0].system_prompt


def test_fix_length_lengthens_a_multiple_of_the_block_size(monkeypatch):
    calls = []

    def fake_tokenize(port, model, messages):
        calls.append(messages[-1]["content"])
        return [0] * (8 if len(calls) == 1 else 9)

    monkeypatch.setattr(evict, "tokenize", fake_tokenize)
    s = evict.build_prompts(0, "evict", 1, 2, 2, 0)[0][0]
    tokens = evict.fix_length(s, 0, "m", 4)
    assert len(tokens) == 9 and s.user_messages[0].endswith(" please") and len(calls) == 2


def test_table_leaves_out_the_counts_of_an_invalid_run(tmp_path):
    rows = [{"type": "run", "kind": "evict", "args": {"seed": 0}, "victim": "pod-abcde", "victim_prefixes": [1, 2],
             "fills": 12, "stop_reached": True},
            {"type": "evict_result", "no_control": False, "counts": {"type": {"match": 8}}},
            {"type": "verification", "valid": False, "problems": ["x"]}]
    path = tmp_path / "r.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    out = evict.table([path])
    assert "| False | abcde | 2 | 12 (True) | - |" in out and "match" not in out and "| x |" in out
