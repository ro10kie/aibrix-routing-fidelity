"""What a run row records about the harness itself (harness/replay.py)."""

import re

from harness.replay import harness_commit


def test_a_run_names_the_harness_commit_that_wrote_it():
    h = harness_commit()
    assert re.fullmatch(r"[0-9a-f]{40}", h["commit"])
    assert isinstance(h["changed"], bool)
