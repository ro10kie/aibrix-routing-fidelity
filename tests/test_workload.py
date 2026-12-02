import pytest

from harness.workload import build_sessions, interleaved_order, shared_prefix


def test_same_seed_same_workload():
    a = build_sessions(4, 2, 3, 10, seed=7)
    b = build_sessions(4, 2, 3, 10, seed=7)
    assert [(s.system_prompt, s.user_messages) for s in a] == [(s.system_prompt, s.user_messages) for s in b]


def test_sessions_share_prefix_by_prefix_id():
    sessions = build_sessions(4, 2, 2, 10, seed=0)
    assert sessions[0].system_prompt == sessions[2].system_prompt
    assert sessions[1].system_prompt == sessions[3].system_prompt
    assert sessions[0].system_prompt != sessions[1].system_prompt


def test_prefixes_differ_from_the_first_sentence():
    a, b = shared_prefix(0, 5), shared_prefix(1, 5)
    assert a.split(".")[0] != b.split(".")[0]


def test_each_turn_extends_the_previous_turn():
    s = build_sessions(1, 1, 3, 5, seed=0)[0]
    t0 = s.messages_for_turn(0)
    s.assistant_replies.append("reply 0")
    t1 = s.messages_for_turn(1)
    assert t1[: len(t0)] == t0
    assert t1[len(t0)] == {"role": "assistant", "content": "reply 0"}


def test_turn_needs_earlier_replies():
    s = build_sessions(1, 1, 3, 5, seed=0)[0]
    with pytest.raises(ValueError):
        s.messages_for_turn(1)


def test_interleaved_order_sends_turns_in_rounds():
    sessions = build_sessions(3, 1, 2, 5, seed=0)
    assert interleaved_order(sessions, 2) == [(0, 0), (1, 0), (2, 0), (0, 1), (1, 1), (2, 1)]


def test_without_a_salt_prefixes_depend_only_on_the_id():
    assert build_sessions(2, 2, 1, 5, seed=0)[1].system_prompt == build_sessions(2, 2, 1, 5, seed=9)[1].system_prompt


def test_a_salt_changes_the_prefix_text_but_keeps_it_shared():
    a = build_sessions(4, 2, 1, 5, seed=0, prefix_salt="seed-0")
    b = build_sessions(4, 2, 1, 5, seed=1, prefix_salt="seed-1")
    assert a[0].system_prompt == a[2].system_prompt
    assert a[0].system_prompt != b[0].system_prompt
    assert a[0].system_prompt != shared_prefix(0, 5)
    assert a[0].system_prompt.split(".")[0] != a[1].system_prompt.split(".")[0]
