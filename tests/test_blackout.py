"""The pure parts of the blackout tools (harness/blackout.py)."""

import pytest

from harness import blackout as b

GW = "10.244.0.104"


def test_rules_per_scenario():
    assert b.rules_for("blackout-idle", GW) == b.rules_for("blackout-reveal", GW) == [b.reset_rule(GW, 5557)]
    assert b.rules_for("blackout-noreplay", GW) == [b.reset_rule(GW, 5557), b.reset_rule(GW, 5558)]
    assert b.rules_for("halfopen", GW) == [b.halfopen_rule(GW)]
    assert " ".join(b.reset_rule(GW, 5557)) == \
        f"INPUT -p tcp -s {GW} --dport 5557 -j REJECT --reject-with tcp-reset"
    assert " ".join(b.halfopen_rule(GW)) == \
        f"OUTPUT -p tcp -d {GW} --sport 5557 -j REJECT --reject-with tcp-reset"
    with pytest.raises(ValueError):
        b.rules_for("evict", GW)


S = f"""-P INPUT ACCEPT
-P FORWARD ACCEPT
-P OUTPUT ACCEPT
-A INPUT -s {GW}/32 -p tcp -m tcp --dport 5557 -j REJECT --reject-with tcp-reset
-A OUTPUT -d {GW}/32 -p tcp -m tcp --sport 5557 -j REJECT --reject-with tcp-reset
"""


def test_listed_rules_and_matching():
    listed = b.listed_rules(S)
    assert len(listed) == 2 and all(l.startswith("-A ") for l in listed)
    assert b.rule_listed(b.reset_rule(GW, 5557), listed, GW)
    assert b.rule_listed(b.halfopen_rule(GW), listed, GW)
    assert not b.rule_listed(b.reset_rule(GW, 5558), listed, GW)
    assert not b.rule_listed(b.reset_rule("10.244.0.9", 5557), listed, "10.244.0.9")
    assert b.listed_rules("-P INPUT ACCEPT\n") == []


SS = """State      Recv-Q Send-Q   Local Address:Port    Peer Address:Port Process
ESTAB      0      0         [::ffff:10.244.0.104]:37726   [::ffff:10.244.0.106]:5557
SYN-SENT   0      1         10.244.0.104:37800   10.244.0.106:5557
ESTAB      0      0         10.244.0.104:59180   10.244.0.106:5558
ESTAB      0      0         10.244.0.104:40000   10.244.0.107:5557
"""


def test_connections_by_peer():
    c = b.connections(SS, "10.244.0.106", 5557)
    assert [(x["state"], x["local"]) for x in c] == [("ESTAB", "[::ffff:10.244.0.104]:37726"),
                                                     ("SYN-SENT", "10.244.0.104:37800")]
    assert [x["local"] for x in b.connections(SS, "10.244.0.106", 5558)] == ["10.244.0.104:59180"]
    assert b.connections(SS, "10.244.0.200", 5557) == []
    # The engine's side: local port 5557, any port of the gateway.
    engine = """State Recv-Q Send-Q Local Address:Port Peer Address:Port
ESTAB 0 0 10.244.0.106:5557 10.244.0.104:37726
ESTAB 0 0 10.244.0.106:5558 10.244.0.104:59180
"""
    assert [x["peer"] for x in b.connections(engine, "10.244.0.104", local_port=5557)] == ["10.244.0.104:37726"]


class FakeNetns:
    def __init__(self, fail_delete=False):
        self.listed: list[list[str]] = []
        self.fail_delete = fail_delete

    def add(self, rule):
        self.listed.append(rule)

    def delete(self, rule):
        if self.fail_delete:
            raise RuntimeError("no such rule")
        self.listed.remove(rule)

    def rules(self):
        return [" ".join(r) for r in self.listed]


def test_rules_in_removes_every_rule_even_on_error_and_skips_lifted_ones():
    ns, log = FakeNetns(), []
    rules = b.rules_for("blackout-noreplay", GW)
    with pytest.raises(KeyError):
        with b.rules_in(ns, rules, log) as added:
            assert ns.listed == rules
            b.delete_rule(ns, rules[0], log, added)
            assert added == [rules[1]]
            raise KeyError("scenario failed")
    assert ns.listed == []
    assert [x["step"] for x in log] == ["add", "add", "delete", "delete"]


def test_rules_in_records_a_failed_delete():
    ns, log = FakeNetns(fail_delete=True), []
    with b.rules_in(ns, [b.reset_rule(GW, 5557)], log):
        pass
    assert log[-1]["step"] == "delete failed"


def test_rules_in_deletes_a_rule_whose_insert_failed_after_taking_effect():
    class TimesOut(FakeNetns):
        def add(self, rule):  # the rule is inserted, then the command times out
            super().add(rule)
            raise TimeoutError("docker exec timed out")

    ns, log = TimesOut(), []
    with pytest.raises(TimeoutError):
        with b.rules_in(ns, [b.reset_rule(GW, 5557)], log):
            pass
    assert ns.listed == []
    assert log[-1]["step"] == "delete"


def test_sigterm_becomes_systemexit_so_cleanup_runs():
    import os
    import signal
    old = signal.getsignal(signal.SIGTERM)
    try:
        b.exit_on_sigterm()
        with pytest.raises(SystemExit) as e:
            os.kill(os.getpid(), signal.SIGTERM)
        assert e.value.code == 128 + signal.SIGTERM
    finally:
        signal.signal(signal.SIGTERM, old)
