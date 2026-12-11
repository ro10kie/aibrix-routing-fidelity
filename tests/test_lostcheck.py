"""The comparison and checks of the lost-event scenarios (harness/lostcheck.py)."""

from harness import lostcheck as lc
from harness.blackout import halfopen_rule, reset_rule
from harness.cluster import MULTI_STRATEGY

S = 128
PODS = ["vllm-a", "vllm-b"]
GW = "10.244.0.104"


def line(t, text):
    return f"I1208 10:00:{t:06.3f}       1 zmq_client.go:1] {text}"


def batch(seq, *types):
    return {"seq": seq, "events": [{"type": t} for t in types]}


def subs(victim_batches):
    return [{"pod": "vllm-a", "batches": victim_batches}, {"pod": "vllm-b", "batches": []}]


def probe(index, prefix, target, raw, h, cached, last_seq_a):
    rid = f"r{index}"
    return {"type": "request", "index": index, "phase": "probe", "via": "gateway", "prefix_id": prefix,
            "status": 200, "request_id": rid, "target_pod": target, "served_by": target,
            "prompt_tokens": 900, "cached_tokens": cached, "token_count": 900,
            "sub": {"vllm-a": {"h": h[0], "last_seq": last_seq_a}, "vllm-b": {"h": h[1], "last_seq": 3}},
            "gateway": [{"msg": MULTI_STRATEGY, "request_id": rid, "target_pod": target, "prefix_cache_raw": raw}]}


def route(t, rid, target):
    return line(t, f"Multi-strategy routing decision for request [{rid}]. Selected target pod: [{target}]. "
                   "Candidate pod details:")


def scenario():
    """Batches 0-2 before the blackout, 3-6 during it (4 lost, 3 delivered by
    the race), 7 the reveal; the gap is replayed before probe r1, not before r0."""
    batches = [batch(0, "BlockStored"), batch(1, "BlockStored"), batch(2, "BlockStored"),
               batch(3, "BlockStored"), batch(4, "BlockStored", "BlockRemoved"), batch(5, "BlockRemoved"),
               batch(6, "BlockStored"), batch(7, "BlockStored")]
    lines = [line(1, f"Processed event batch {s} from default/vllm-a (topic=, 1 events)") for s in (0, 1, 2, 3)]
    lines += [route(2, "r0", "vllm-a"),
              line(3, "Processed event batch 7 from default/vllm-a (topic=, 1 events)"),
              line(3.1, "Missed 3 events for default/vllm-a (last live/applied=3, current=7)"),
              line(3.2, "Replayed 3 event batches from seq 4 for default/vllm-a"),
              route(4, "r1", "vllm-b")]
    run = {"kind": "blackout-reveal", "victim": "vllm-a", "victim_prefixes": [1, 2],
           "shared_blocks": {"1": 6, "2": 6, "3": 6},
           "blackout": {"gateway_ip": GW, "rules": [reset_rule(GW, 5557)], "seq_at_add": 2, "seq_at_lift": 6,
                        "seq_after_reveal": 7,
                        "rules_before": [], "rules_after": [],
                        "log": [{"step": "add", "rule": reset_rule(GW, 5557),
                                 "listed": [f"-A INPUT -s {GW}/32 -p tcp -m tcp --dport 5557 -j REJECT "
                                            "--reject-with tcp-reset"]},
                                {"step": "delete", "rule": reset_rule(GW, 5557), "listed": []}],
                        "conn": {"before": [{"state": "ESTAB", "local": "x:1"}], "during": [],
                                 "after": [{"state": "ESTAB", "local": "x:2"}]}}}
    records = [probe(0, 1, "vllm-a", {"vllm-a": 100.0, "vllm-b": 0.0}, (0, 0), 0, 6),   # stale: over
               probe(1, 3, "vllm-b", {"vllm-a": 0.0, "vllm-b": 100.0}, (0, 7), 7 * S, 7)]
    return run, records, subs(batches), lines


def test_receipt_live_replay_lost():
    run, records, sub_rows, lines = scenario()
    r = lc.receipt(lines, "vllm-a", list(range(8)))
    assert [r[s]["how"] for s in range(8)] == ["live"] * 4 + ["replay"] * 3 + ["live"]


def test_receipt_replay_covers_exactly_n_batches_from_its_seq():
    # Replayed 3 from seq 4 covers 4, 5 and 6; 3 before it and 7 after it, with no live line, are lost.
    lines = [line(1, "Replayed 3 event batches from seq 4 for default/vllm-a"),
             line(2, "Replayed 0 event batches from seq 9 for default/vllm-a")]
    r = lc.receipt(lines, "vllm-a", list(range(3, 11)))
    assert {s: x["how"] for s, x in r.items()} == {3: "lost", 4: "replay", 5: "replay", 6: "replay",
                                                   7: "lost", 8: "lost", 9: "lost", 10: "lost"}
    assert [r[s]["line"] for s in (4, 5, 6)] == [0, 0, 0]


def test_result_classifies_every_probe_and_reports_the_stream():
    run, records, sub_rows, lines = scenario()
    res = lc.result(run, records, sub_rows, lines, S, PODS)
    p0, p1 = res["probes"]
    assert p0["kind"] == "over" and p0["view"]["vllm-a"] == "over"
    assert p0["stream"]["missing"] == [4, 5, 6] and p0["stream"]["cleared_before"] == []
    assert p0["stream"]["gap_open"] is False          # no batch had revealed the gap yet
    assert p1["stream"]["missing"] == [] and p1["kind"] == "match" and p1["stream"]["gap_open"] is False
    c = res["counts"]
    assert c["type"] == {"over": 1, "match": 1} and c["routed_with_missing"] == 1 and c["routed_with_gap_open"] == 0
    assert c["view_victim_pod"] == {"over": 1, "match": 1} and c["group"] == {"none:over": 1}
    b = res["batches"]
    assert b["during_blackout"] == [3, 4, 5, 6] and b["during_with_removed"] == [4, 5]
    assert b["first_during_blackout"] == 3 and b["first_delivered_live"] is True
    assert b["lost"] == [] and b["replayed"] == [4, 5, 6] and b["received"] == {"live": 5, "replay": 3}
    assert b["reveal"] == {"7": "live"}
    assert [x["kind"] for x in res["stream_lines"]] == ["missed", "replayed"]


def test_stream_lines_and_clears():
    lines = [line(1, "Sequence gap for default/vllm-a could not be replayed; resetting the cached view"),
             line(2, "Replay from seq 4 failed for default/vllm-a: timeout"),
             line(2.5, "Replay retry 2/4 from seq 4 failed for default/vllm-a: timeout"),
             line(3, "Attempting to reconnect to default/vllm-a after 1s"),
             line(4, "Missed 1 events for default/vllm-b (last live/applied=1, current=3)")]
    s = lc.stream_lines(lines, "vllm-a")
    assert [x["kind"] for x in s] == ["gap_unreplayable", "replay_failed", "replay_failed", "reconnect"]
    receipts = {4: {"how": "lost", "line": None}}
    assert lc.at_line(receipts, s, 10, 4) == {"missing": [4], "gap_open": False, "cleared_before": ["gap_unreplayable"]}
    assert lc.at_line(receipts, s, 10, 3) == {"missing": [], "gap_open": False, "cleared_before": ["gap_unreplayable"]}


def test_gap_open_from_missed_until_replayed_or_cleared():
    s = [{"line": 1, "kind": "missed"}, {"line": 3, "kind": "replayed"},
         {"line": 5, "kind": "missed"}, {"line": 7, "kind": "replay_failed"}, {"line": 9, "kind": "gap_unreplayable"}]
    assert [lc.gap_open(s, n) for n in (1, 2, 4, 6, 8, 10)] == [False, True, False, True, True, False]


def test_blackout_problems():
    run, records, sub_rows, lines = scenario()
    assert lc.blackout_problems(run, sub_rows, lines) == []
    # The reveal must reach the gateway live.
    no_reveal = [l for l in lines if "Processed event batch 7 " not in l]
    assert "no batch of the reveal [7] reached the gateway live" in " ".join(
        lc.blackout_problems(run, sub_rows, no_reveal))
    assert "the reveal produced no batch" in " ".join(
        lc.blackout_problems(dict(run, blackout=dict(run["blackout"], seq_after_reveal=6)), sub_rows, lines))
    bad = dict(run, blackout=dict(run["blackout"], rules_after=["-A INPUT ..."],
                                  conn={"before": [], "during": [{"state": "ESTAB", "local": "x:1"}], "after": []}))
    p = " | ".join(lc.blackout_problems(bad, sub_rows))
    for needle in ("rules left after the run", "no connection to the victim's 5557 before",
                   "still open at the end of the fill", "did not connect to 5557 again"):
        assert needle in p, needle
    # halfopen: the connection during and after is recorded, not required.
    half = dict(run, kind="halfopen", blackout=dict(run["blackout"], rules=[halfopen_rule(GW)],
                log=[{"step": "add", "rule": halfopen_rule(GW),
                      "listed": [f"-A OUTPUT -d {GW}/32 -p tcp -m tcp --sport 5557 -j REJECT --reject-with tcp-reset"]}],
                conn={"before": [{"state": "ESTAB", "local": "x:1"}], "during": [{"state": "ESTAB", "local": "x:1"}],
                      "after": [{"state": "ESTAB", "local": "x:1"}]}))
    assert lc.blackout_problems(half, sub_rows) == []
    # Nothing that matters lost: no batch during the blackout removed a block.
    quiet = subs([batch(0, "BlockStored"), batch(3, "BlockStored")])
    assert "no batch sent while the rule held removed a block" in " ".join(lc.blackout_problems(run, quiet))
    none = subs([batch(0, "BlockStored")])
    assert "sent no batch while the rule held" in " ".join(lc.blackout_problems(run, none))
    unlisted = dict(run, blackout=dict(run["blackout"], log=[dict(run["blackout"]["log"][0], listed=[])]))
    assert "not listed after it was added" in " ".join(lc.blackout_problems(unlisted, sub_rows))


def test_table_leaves_out_counts_of_an_invalid_run():
    run, records, sub_rows, lines = scenario()
    res = lc.result(run, records, sub_rows, lines, S, PODS)
    run_row = dict(run, type="run", args={"seed": 0}, fills=7, stop_reached=True)
    ok = [run_row, res, {"type": "verification", "valid": True, "problems": []}]
    bad = [run_row, res, {"type": "verification", "valid": False, "problems": ["x"]}]
    t = lc.table([("a.jsonl", ok), ("b.jsonl", bad)]).splitlines()
    assert "{'over': 1, 'match': 1}" in t[2] and "4 (2)" in t[2]
    assert "{'over'" not in t[3] and t[3].endswith("| x |")
