"""Multi-turn, shared-prefix chat workloads.

A workload is a list of sessions. Each session starts from one of a few shared
system prompts (the shared prefix) and then runs several turns. Every turn
sends the whole conversation so far: the system prompt, all earlier user
messages and the assistant's earlier replies, then a new user message. So
sessions that share a system prompt share a prefix, and each turn of a session
extends the previous turn's prompt.

Everything is generated from a seed, so the same arguments give the same
requests. Assistant replies come from the engine at replay time, so later
turns depend on what the model said.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

TOPICS = [
    "astronomy",
    "botany",
    "chemistry",
    "geology",
    "history",
    "linguistics",
    "music",
    "oceanography",
]


@dataclass
class Session:
    session_id: int
    prefix_id: int
    system_prompt: str
    user_messages: list[str]
    # Filled in during replay, one per completed turn.
    assistant_replies: list[str] = field(default_factory=list)

    def messages_for_turn(self, turn: int) -> list[dict[str, str]]:
        """The chat messages sent at `turn` (0-based)."""
        if turn > len(self.assistant_replies):
            raise ValueError(f"turn {turn} needs the replies of all earlier turns")
        msgs = [{"role": "system", "content": self.system_prompt}]
        for t in range(turn):
            msgs.append({"role": "user", "content": self.user_messages[t]})
            msgs.append({"role": "assistant", "content": self.assistant_replies[t]})
        msgs.append({"role": "user", "content": self.user_messages[turn]})
        return msgs


def shared_prefix(prefix_id: int, n_facts: int, salt: str | None = None) -> str:
    """A deterministic system prompt. Different prefix IDs differ from the first sentence.

    Without a salt the text depends only on the prefix ID, so every run uses the
    same prefixes. With a salt (the burst-style scenarios pass the run's seed)
    the facts differ between salts too.
    """
    topic = TOPICS[prefix_id % len(TOPICS)]
    lines = [f"You are reference assistant number {prefix_id}, an expert in {topic}."]
    rng = random.Random(f"prefix-{prefix_id}" if salt is None else f"prefix-{salt}-{prefix_id}")
    for i in range(n_facts):
        a, b = rng.randint(10, 999), rng.randint(10, 999)
        lines.append(f"Note {i} on {topic}: record {a} is filed under shelf {b}.")
    return " ".join(lines)


def build_sessions(
    n_sessions: int,
    n_prefixes: int,
    n_turns: int,
    n_facts: int,
    seed: int,
    prefix_salt: str | None = None,
) -> list[Session]:
    if n_prefixes < 1 or n_sessions < 1 or n_turns < 1:
        raise ValueError("n_sessions, n_prefixes and n_turns must be at least 1")
    rng = random.Random(seed)
    prefixes = [shared_prefix(p, n_facts, prefix_salt) for p in range(n_prefixes)]
    sessions = []
    for s in range(n_sessions):
        p = s % n_prefixes
        questions = [
            f"Session {s}, question {t}: which shelf holds record {rng.randint(10, 999)}?"
            for t in range(n_turns)
        ]
        sessions.append(Session(s, p, prefixes[p], questions))
    return sessions


def interleaved_order(sessions: list[Session], n_turns: int) -> list[tuple[int, int]]:
    """(session_id, turn) pairs, round-robin over sessions, one turn at a time.

    Turn t of every session comes before turn t+1 of any session, so a turn's
    previous reply always exists when it is sent.
    """
    return [(s.session_id, t) for t in range(n_turns) for s in sessions]
