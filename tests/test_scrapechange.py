import hashlib
import json
import lzma
import shutil
from fractions import Fraction
from pathlib import Path

import pytest

from bench.capture_kv_batches import read_records
from harness import scrapechange as sc
from harness.scrapebench import reaches

MAIN = sc.MAIN
CTYPE = ["content-type", "text/plain; version=0.0.4; charset=utf-8"]


def body(a: int, finished: float) -> str:
    """A small body in vLLM's shape; `a` is the value of a gauge that can change."""
    return ("# HELP vllm:request_success_total Count.\n"
            "# TYPE vllm:request_success_total counter\n"
            f'vllm:request_success_total{{finished_reason="stop"}} {finished}\n'
            "# HELP vllm:request_success_created Count.\n"
            "# TYPE vllm:request_success_created gauge\n"
            'vllm:request_success_created{finished_reason="stop"} 1.7e+09\n'
            f"vllm:num_requests_running 0.0\nvllm:num_requests_waiting 0.0\nvllm:a {a}\n")


def record(slot: int, text: str) -> dict:
    raw = text.encode()
    return {"slot": slot, "start_s": slot * 0.05, "late_ms": 0.0, "response_ms": 2.0 + slot, "status": 200,
            "headers": [CTYPE], "wire_bytes": len(raw), "wire_sha256": hashlib.sha256(raw).hexdigest(),
            "body": text, "body_sha256": hashlib.sha256(raw).hexdigest()}


def fam(n: int, tag: str) -> dict:
    return {"bytes": n, "sha256": tag}


def report(index: int, body_bytes: int, families: dict, always: dict | None = None) -> dict:
    always = always or fam(0, "none")
    return {"index": index, "body_bytes": body_bytes,
            "kept_bytes": always["bytes"] + sum(f["bytes"] for f in families.values()),
            "always_kept": always, "families": families}


# --- pairs, bodies, read_lines --------------------------------------------------------

def test_pairs_skip_across_missed_slots():
    assert sc.pairs([0, 1, 2]) == [(0, 1), (1, 2)]
    assert sc.pairs([0, 1, 3, 4, 7]) == [(0, 1), (3, 4)]
    assert sc.pairs([5]) == []


def test_scheduled_pairs_count_adjacent_slots_of_every_record():
    records = [record(0, "a"), record(1, "a"), {"slot": 2, "missed": True}, record(3, "a"),
               {**record(4, "a"), "status": 500}]
    assert sc.scheduled_pairs(records) == 4
    assert sc.scheduled_pairs([record(7, "a")]) == 0


def test_write_bodies_keeps_status_200_in_slot_order_in_the_go_format(tmp_path):
    records = [record(2, "c\n"), {"slot": 1, "missed": True}, record(0, "a é\n"),
               {**record(3, "x\n"), "status": 500}]
    path = tmp_path / "b.bin"
    assert sc.write_bodies(records, path) == 2
    assert read_records(path) == ["a é\n".encode(), b"c\n"]


def test_read_lines_reads_plain_and_xz(tmp_path):
    rows = [{"families": ["f"]}, report(0, 10, {"f": fam(3, "x")})]
    text = "".join(json.dumps(r) + "\n" for r in rows)
    (tmp_path / "a.jsonl").write_text(text)
    with lzma.open(tmp_path / "a.jsonl.xz", "wt") as f:
        f.write(text)
    for name in ("a.jsonl", "a.jsonl.xz"):
        assert sc.read_lines(tmp_path / name) == (["f"], rows[1:])
    (tmp_path / "bad.jsonl").write_text(json.dumps(rows[1]) + "\n")
    with pytest.raises(ValueError):
        sc.read_lines(tmp_path / "bad.jsonl")


def test_finished_requests_sums_reasons_ignores_created_and_none_when_absent():
    text = body(1, 3.0) + 'vllm:request_success_total{finished_reason="length"} 2.0\n'
    assert sc.finished_requests(text) == 5.0
    assert sc.finished_requests("vllm:request_success_created 1.7e+09\nvllm:a 1\n") is None


# --- the computations -----------------------------------------------------------------

def test_family_change_cases():
    reports = {
        0: report(0, 0, {"same": fam(10, "s"), "moves": fam(5, "m0")}),
        1: report(1, 0, {"same": fam(10, "s"), "moves": fam(5, "m1"), "appears": fam(4, "p")}),
        2: report(2, 0, {"same": fam(10, "s"), "moves": fam(5, "m1"), "appears": fam(4, "p")}),
    }
    out = sc.family_change(reports, [(0, 1), (1, 2)], ["same", "moves", "appears", "never"])
    assert out["same"] == {"pairs_present": 2, "pairs_unchanged": 2, "share": 1.0, "scrapes": 3, "mean_bytes": 10}
    # Changed in one pair of two.
    assert (out["moves"]["pairs_unchanged"], out["moves"]["pairs_present"]) == (1, 2)
    # Present in the second scrape only of (0, 1): counted, as changed.
    assert (out["appears"]["pairs_unchanged"], out["appears"]["pairs_present"]) == (1, 2)
    # Absent from the whole phase: no pair and no scrape.
    assert out["never"] == {"pairs_present": 0, "pairs_unchanged": 0, "share": None, "scrapes": 0,
                            "mean_bytes": None}


def test_family_change_does_not_count_a_family_absent_from_both():
    reports = {0: report(0, 0, {}), 1: report(1, 0, {}), 2: report(2, 0, {"late": fam(3, "x")})}
    out = sc.family_change(reports, [(0, 1), (1, 2)], ["late"])
    assert (out["late"]["pairs_present"], out["late"]["pairs_unchanged"]) == (1, 0)


def test_family_change_needs_bytes_and_hash_equal():
    reports = {0: report(0, 0, {"f": fam(10, "s")}), 1: report(1, 0, {"f": fam(11, "s")})}
    assert sc.family_change(reports, [(0, 1)], ["f"])["f"]["pairs_unchanged"] == 0


def test_scrape_unchanged_weights_by_bytes_and_counts_always_kept():
    reports = {
        0: report(0, 500, {"big": fam(300, "b"), "small": fam(100, "s0")}, fam(20, "k")),
        1: report(1, 500, {"big": fam(300, "b"), "small": fam(100, "s1")}, fam(20, "k")),
        3: report(3, 500, {"big": fam(300, "b2"), "small": fam(100, "s1")}, fam(20, "k2")),
        4: report(4, 500, {"big": fam(300, "b2"), "small": fam(100, "s1")}, fam(20, "k2")),
    }
    pair_list = sc.pairs(reports)
    assert pair_list == [(0, 1), (3, 4)]
    rows = sc.scrape_unchanged(reports, pair_list)
    # Slot 0 (the first) and slot 3 (after the gap) have no share.
    assert [r["slot"] for r in rows] == [1, 4]
    assert rows[0]["read_bytes"] == 420 and rows[0]["unchanged_bytes"] == 320  # big + always kept
    assert rows[1]["unchanged_bytes"] == 420
    assert rows[0]["share"] == Fraction(320, 420)
    assert sc.ratio_of_sums(rows) == Fraction(740, 840)


def test_scrape_unchanged_counts_always_kept_lines_only_if_they_match():
    # The always-kept lines count as unchanged only if their bytes and their
    # sha256 are the same in both scrapes of the pair (dict equality).
    same = {"f": fam(100, "f")}
    reports = {
        0: report(0, 500, same, fam(20, "k")),
        1: report(1, 500, same, fam(20, "k")),   # equal to slot 0: counted
        2: report(2, 500, same, fam(20, "k2")),  # same bytes, other sha256: not counted
        3: report(3, 500, same, fam(21, "k2")),  # other bytes, same sha256: not counted
    }
    rows = sc.scrape_unchanged(reports, [(0, 1), (1, 2), (2, 3)])
    assert [r["read_bytes"] for r in rows] == [120, 120, 121]
    assert [r["unchanged_bytes"] for r in rows] == [120, 100, 100]


def test_every_pair_floor_keeps_only_families_unchanged_in_every_pair():
    reports = {
        0: report(0, 500, {"big": fam(300, "b"), "small": fam(100, "s0")}, fam(20, "k")),
        1: report(1, 500, {"big": fam(300, "b"), "small": fam(100, "s0"), "new": fam(7, "n")}, fam(20, "k")),
        2: report(2, 500, {"big": fam(300, "b"), "small": fam(100, "s1"), "new": fam(7, "n")}, fam(20, "k")),
    }
    pair_list = [(0, 1), (1, 2)]
    rows = sc.scrape_unchanged(reports, pair_list)
    # small changes in the second pair only, and new appears in the first:
    # both count in the ratio where they are unchanged, but not in the floor.
    assert sc.ratio_of_sums(rows) == Fraction(320 + 427, 427 + 427)
    floor = sc.every_pair_floor(reports, pair_list)
    assert floor == {"share": Fraction(320 + 320, 427 + 427), "families": ["big"], "always_kept": True}
    assert floor["share"] <= sc.ratio_of_sums(rows)
    # The always-kept lines change once: they leave the floor.
    reports[2]["always_kept"] = fam(20, "k2")
    assert sc.every_pair_floor(reports, pair_list)["share"] == Fraction(600, 854)
    assert sc.every_pair_floor(reports, [])["share"] is None


def test_summary_odd_even_and_nearest_rank():
    assert sc.summary([3, 1, 2])["median"] == 2
    assert sc.summary([4, 1, 3, 2])["median"] == 2.5
    values = list(range(1, 21))  # 1..20: p10 is rank ceil(2.0) = 2
    s = sc.summary(values)
    assert (s["n"], s["p10"], s["min"], s["mean"]) == (20, 2, 1, 10.5)
    assert sc.nearest_rank(list(range(1, 11)), 0.10) == 1
    assert sc.nearest_rank(list(range(1, 11)), 0.99) == 10
    assert sc.summary([])["median"] is None


def test_ratio_of_sums_is_byte_weighted():
    rows = [{"read_bytes": 100, "unchanged_bytes": 100}, {"read_bytes": 900, "unchanged_bytes": 0}]
    assert sc.ratio_of_sums(rows) == Fraction(1, 10)
    assert sc.ratio_of_sums([]) is None


def test_summary_keeps_fractions_exact():
    s = sc.summary([Fraction(1, 3), Fraction(2, 3)])
    assert s["median"] == Fraction(1, 2) and s["mean"] == Fraction(1, 2)


def test_response_summary_is_nearest_rank():
    r = sc.response_summary([float(x) for x in range(1, 101)])
    assert (r["n"], r["median"], r["p90"], r["p99"], r["max"]) == (100, 50.5, 90.0, 99.0, 100.0)
    assert sc.response_summary([])["median"] is None


# --- M1's parse share ---------------------------------------------------------------------

def m1_run(path, commit=MAIN, sha="ab" * 32, done=True, shares=True, cpu=(6000, 10000), mem=(4000, 10000),
           listed=(), together=(0, 0), overlap=(0, 0), cut=(0, 0)):
    """An M1 run directory with meta.txt and shares.json. cpu and mem are
    (parseFamilies, everything under the focus) as integer counts; together
    is the union of the listed items per measure; overlap is the value under
    both parseFamilies and a listed item; cut is c of amendment E3."""
    path.mkdir(parents=True)
    meta = [f"measurement: M1, docs/design.md 5.17",
            f"aibrix: {commit}, fetched from https://github.com/vllm-project/aibrix.git (depth 1), exported with git archive",
            f"payload: bench/testdata/vllm-0.34-cpu-metrics/payload-load.txt, 100 bytes, 3 lines, sha256 {sha}"]
    if done:
        meta.append("done: 2026-12-10T00:00:00Z")
    (path / "meta.txt").write_text("\n".join(meta) + "\n")
    if shares:
        s = {"cpu": {"focus_total": cpu[1], "groups": {"parsing": {"value": cpu[0]}}},
             "alloc_space": {"focus_total": mem[1], "groups": {"parsing": {"value": mem[0]}}},
             "listed": list(listed),
             "together": {"cpu": {"value": together[0]}, "alloc_space": {"value": together[1]}},
             "parsing_and_listed": {"cpu": overlap[0], "alloc_space": overlap[1]},
             "cut_stacks": {"cpu": {"value": cut[0]}, "alloc_space": {"value": cut[1]}}}
        (path / "shares.json").write_text(json.dumps(s))
    return path


def test_m1_shares_returns_integer_counts_for_cpu_and_bytes(tmp_path):
    run = m1_run(tmp_path / "m1", listed=["item1"], together=(900, 800), overlap=(0, 3))
    assert sc.m1_shares(run, "ab" * 32) == {
        "listed": ["item1"],
        "cpu": {"focus_total": 10000, "parse": 6000, "together": 900, "parsing_and_listed": 0, "cut": 0},
        "bytes": {"focus_total": 10000, "parse": 4000, "together": 800, "parsing_and_listed": 3, "cut": 0}}


@pytest.mark.parametrize("kw", [{"commit": "1d3b1b005a06f3c548f672aee8a400a1054dbc0d"}, {"sha": "cd" * 32},
                                {"done": False}, {"shares": False}])
def test_m1_shares_refuses_another_run(tmp_path, kw):
    run = m1_run(tmp_path / "m1", **kw)
    with pytest.raises(SystemExit):
        sc.m1_shares(run, "ab" * 32)


# --- privacy ----------------------------------------------------------------------------------

def test_local_paths_finds_paths_and_markers_and_passes_a_clean_payload():
    assert "/Users/" in sc.local_paths("model=/Users/x/models")
    assert sc.local_paths("a line with someone-else in it", extra=("someone-else",)) == ["marker 1"]
    assert sc.local_paths(body(3, 1.0)) == []
    # A marker inside a longer word does not count.
    assert sc.local_paths("scrape_benchmark", extra=("scrape",)) == []
    assert sc.local_paths("scrapes 1", extra=("scrape",)) == []
    # A marker after or before '-' or '.' does, in any case.
    assert sc.local_paths("build-Alice9 x", extra=("alice9",)) == ["marker 1"]
    assert sc.local_paths("x alice9.local", extra=("alice9",)) == ["marker 1"]


def test_local_paths_finds_the_user_and_host_names(monkeypatch):
    monkeypatch.setattr(sc.getpass, "getuser", lambda: "alice9")
    monkeypatch.setattr(sc.socket, "gethostname", lambda: "box-host.example.net")
    assert sc.local_paths('x{dir="build-alice9"} 1') == ["the user name"]
    assert sc.local_paths("ran on BOX-HOST today") == ["the host name"]
    assert sc.local_paths("alice90 box-hosts") == []
    # Names shorter than 4 characters are not looked for.
    monkeypatch.setattr(sc.getpass, "getuser", lambda: "bob")
    assert sc.local_paths("bob") == []


# --- a synthetic capture end to end: check_capture, store, table ----------------------------------

FAMILIES = ["vllm:a", "vllm:absent", "vllm:request_success_total"]


def make_capture(root, a_changes_in_load=True, slots=6, missed=(3,), idle_missed=()):
    """A capture directory and the Go reports for it, as the runner would
    leave them in its temporary directory. Idle: nothing changes. Load: the
    finished counter and (optionally) vllm:a change every slot. `missed` and
    `idle_missed` are the slots missed in the load and the idle phase."""
    cap, tmp = root / "bench/testdata/cap", root / "tmp"
    cap.mkdir(parents=True)
    tmp.mkdir()
    phases = {}
    for phase in sc.PHASES:
        records, reports = [], []
        for slot in range(slots):
            if slot in (missed if phase == "load" else idle_missed):
                records.append({"slot": slot, "missed": True})
                continue
            load = phase == "load"
            a = slot if (load and a_changes_in_load) else 0
            text = body(a, float(slot) if load else 0.0)
            records.append(record(slot, text))
            fams = {"vllm:a": fam(10, f"a{a}"),
                    "vllm:request_success_total": fam(100, f"f{slot if load else 0}")}
            reports.append(report(len(reports), len(text.encode()), fams))
        phases[phase] = records
        sc.write_phase(cap / f"{phase}.jsonl.xz", records)
        rows = [{"families": FAMILIES}] + reports
        (tmp / f"{phase}-lines.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    last = sc.captured(phases["load"])
    (cap / "payload-load.txt").write_bytes(last[max(last)]["body"].encode())
    meta = {"pod": "default/vllm-0", "image": "vllm/vllm-openai:v0.34.0", "image_id": "sha256:00",
            "interval_ms": 50, "duration_s": 60, "replay": {"sessions": 12, "concurrency": 1, "salt": "s"},
            "files": {n: sc.sha256_file(cap / n) for n in sc.CAPTURE_FILES}}
    (cap / "capture.json").write_text(json.dumps(meta))
    (tmp / "names.json").write_text(json.dumps(["a", "b"]))
    sample = [{"families": FAMILIES}, report(0, 62725, {"vllm:a": fam(10, "x")})]
    (tmp / "sample-lines.jsonl").write_text("".join(json.dumps(r) + "\n" for r in sample))
    return cap, tmp


def stored(tmp_path, monkeypatch, **kw):
    monkeypatch.chdir(tmp_path)
    cap, tmp = make_capture(tmp_path, **kw)
    cap_rel, out_rel = cap.relative_to(tmp_path), tmp_path.joinpath("results/scrape/m4").relative_to(tmp_path)
    sc.check_capture(cap_rel)
    sc.store(tmp, out_rel, cap_rel, MAIN, "go version go1.22.6 darwin/arm64", "abc123")
    return cap_rel, out_rel


def test_store_adds_slots_and_writes_its_files(tmp_path, monkeypatch):
    cap, out = stored(tmp_path, monkeypatch)
    families, reports = sc.read_lines(out / "family-lines-load.jsonl.xz")
    assert families == FAMILIES
    assert [r["slot"] for r in reports] == [0, 1, 2, 4, 5]
    fj = json.loads((out / "families.json").read_text())
    assert fj["aibrix"] == MAIN and fj["upstream_sample"]["families_present"] == 1
    meta = (out / "meta.txt").read_text()
    assert f"aibrix: {MAIN}" in meta and "payload-load.txt sha256" in meta
    with pytest.raises(SystemExit):  # nothing is overwritten
        sc.store(tmp_path / "tmp", out, cap, MAIN, "go", "abc")


def test_store_rejects_a_count_mismatch(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cap, tmp = make_capture(tmp_path)
    lines = (tmp / "idle-lines.jsonl").read_text().splitlines()
    (tmp / "idle-lines.jsonl").write_text("\n".join(lines[:-1]) + "\n")
    with pytest.raises(SystemExit, match="reports for"):
        sc.store(tmp, tmp_path / "out", cap, MAIN, "go", "abc")
    assert not (tmp_path / "out").exists()


def test_store_rejects_a_body_length_mismatch(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cap, tmp = make_capture(tmp_path)
    rows = [json.loads(line) for line in (tmp / "load-lines.jsonl").read_text().splitlines()]
    rows[2]["body_bytes"] += 1
    (tmp / "load-lines.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    with pytest.raises(SystemExit, match="does not match the body"):
        sc.store(tmp, tmp_path / "out", cap, MAIN, "go", "abc")


def test_check_capture_rejects_a_changed_file_and_a_wrong_payload(tmp_path):
    cap, _ = make_capture(tmp_path)
    sc.check_capture(cap)
    good = (cap / "payload-load.txt").read_bytes()
    (cap / "payload-load.txt").write_bytes(good + b"#\n")
    with pytest.raises(SystemExit, match="sha256"):
        sc.check_capture(cap)
    meta = json.loads((cap / "capture.json").read_text())
    meta["files"]["payload-load.txt"] = sc.sha256_file(cap / "payload-load.txt")
    (cap / "capture.json").write_text(json.dumps(meta))
    with pytest.raises(SystemExit, match="last captured load body"):
        sc.check_capture(cap)


def test_sample_check_expects_present_and_kept(tmp_path):
    _, tmp = make_capture(tmp_path)
    got = sc.sample_check(tmp / "sample-lines.jsonl", (1, 10))
    assert (got["families_in_set"], got["families_present"], got["kept_bytes"]) == (3, 1, 10)
    with pytest.raises(SystemExit):
        sc.sample_check(tmp / "sample-lines.jsonl", (25, 35751))


def test_table_without_m1_waits_and_names_no_absolute_path(tmp_path, monkeypatch):
    cap, out = stored(tmp_path, monkeypatch)
    text = sc.table(cap, out)
    assert (out / "table.md").read_text() == text
    assert f"Waits for M1 at {MAIN}" in text
    assert str(tmp_path) not in text and "/Users/" not in text
    assert "`vllm:absent`" in text.split("Absent from both phases")[1]
    # Idle: nothing changes. Load: vllm:a and the counter change in every pair;
    # slot 3 was missed, so (2, 3) and (3, 4) are not formed: 3 pairs, 2 dropped.
    assert "| pairs scheduled (adjacent slots) | 5 | 5 |" in text
    assert "| consecutive pairs | 5 | 3 |" in text
    assert "gaps" not in text
    assert "| `vllm:a` | 10 | 100.0 % (5/5) | 10 | 0.0 % (0/3) |" in text
    # Ratio of sums and every-pair floor: idle 110/110 in both; load 0.
    assert "| idle | 5 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 0.00 |" in text
    assert "| load | 3 | 0.0 % |" in text
    # Finished requests: 0 -> 5 over slots 0..5, 0.25 s: 20 a second.
    assert "| finished requests a second | 0.00 | 20.00 |" in text
    # Response times 2.0 + slot ms: idle slots 0..5, load slots 0, 1, 2, 4, 5.
    assert ("| response time, ms: median / p90 / p99 / max (n) (through kubectl port-forward; context only) "
            "| 4.5 / 7.0 / 7.0 / 7.0 (6) | 4.0 / 7.0 / 7.0 / 7.0 (5) |") in text


def test_a_phase_dropping_more_than_ten_percent_is_marked_and_the_table_is_written(tmp_path, monkeypatch):
    # Load: 2 of 5 scheduled pairs dropped, 40 %.
    cap, out = stored(tmp_path, monkeypatch)
    m1 = m1_run(tmp_path / "results/scrape/m1-x", sha=sc.sha256_file(cap / "payload-load.txt"),
                cpu=(9000, 10000), listed=["item1"], together=(1200, 1200)).relative_to(tmp_path)
    text = sc.table(cap, out, m1)
    assert ("| usable for the estimate (at most 10 % of the scheduled pairs dropped) "
            "| yes (0 of 5 dropped, 0.0 %) "
            "| **not usable for the estimate** (2 of 5 dropped, 40.0 %, more than 10 %) |") in text
    assert "The load phase is not usable for the estimate" in text and "estimate reaches" not in text
    # Together falls back to M1's union of items 1, 2 and 4 alone.
    assert "| the worker's CPU samples | 12.0 % | not added | 12.0 % | no |" in text
    assert "Listed: item 1. Together: no." in text


@pytest.mark.parametrize("slots, usable", [(21, True), (20, False)])
def test_the_ten_percent_limit_is_judged_on_the_printed_figure(tmp_path, monkeypatch, slots, usable):
    # One missed slot drops 2 pairs: of 20 scheduled pairs that is 10.0 %, not
    # more than 10 %; of 19 it is 10.5 %.
    cap, out = stored(tmp_path, monkeypatch, slots=slots, missed=(10,))
    text = sc.table(cap, out)
    row = next(l for l in text.splitlines() if l.startswith("| usable for the estimate"))
    assert row.endswith("| yes (2 of 20 dropped, 10.0 %) |") if usable else "10.5 %, more than 10 %" in row


def test_table_refuses_absolute_paths(tmp_path, monkeypatch):
    cap, out = stored(tmp_path, monkeypatch)
    with pytest.raises(SystemExit):
        sc.table(tmp_path / cap, out)


# In the load phase of these tests only the counter (100 bytes) changes and
# vllm:a (10 bytes) stays, so the unchanged share is 10/110 = 1/11 in every
# pair. A parse share of 5445/10000 gives an estimate of exactly 4.95 %, a
# tie, printed 5.0 % (half up); 54439/100000 gives 4.949 %, printed 4.9 %.
TIE, BELOW = (5445, 10000), (54439, 100000)


def m1_for(tmp_path, cap, name="m1-20865462-payload-load", **kw):
    """An M1 run on the capture's payload, as a path relative to tmp_path (the
    working directory of these tests)."""
    return m1_run(tmp_path / "results/scrape" / name,
                  sha=sc.sha256_file(cap / "payload-load.txt"), **kw).relative_to(tmp_path)


def test_table_estimates_from_cpu_and_bytes_judged_as_printed(tmp_path, monkeypatch):
    cap, out = stored(tmp_path, monkeypatch, a_changes_in_load=False, missed=())
    text = sc.table(cap, out, m1_for(tmp_path, cap, cpu=TIE, mem=BELOW))
    assert Fraction(5445, 10000) * Fraction(1, 11) == Fraction(495, 10000)
    cpu_row = next(line for line in text.splitlines() if line.startswith("| of the worker's CPU samples"))
    bytes_row = next(line for line in text.splitlines() if line.startswith("| of its allocated bytes"))
    # value | x load ratio | x idle ratio | x load median | x load floor | rate | verdict
    assert cpu_row == "| of the worker's CPU samples | 54.5 % | 5.0 % | 54.5 % | 5.0 % | 5.0 % | 20.00 | yes |"
    assert bytes_row.endswith("| 4.9 % | 54.4 % | 4.9 % | 4.9 % | 20.00 | no |")
    assert "the unchanged share of the read bytes is 9.1 % (ratio of sums" in text
    assert "at 20.00 finished requests a second" in text
    assert "the families unchanged in every pair hold 9.1 % of the read bytes" in text
    # Listed if either measure reaches 5 %.
    assert "judged on the load column as printed): yes." in text
    assert "Waits for M1" not in text
    # Amendment E3: M1's bound is printed next to the parse share it gives.
    assert "M1's bound for stacks cut by the profiler (amendment E3), on the parse share above: CPU samples: c = 0" in text
    assert "not judged again for cut stacks" in text


def test_table_lists_item_3_only_if_a_measure_reaches(tmp_path, monkeypatch):
    cap, out = stored(tmp_path, monkeypatch, a_changes_in_load=False, missed=())
    # Item 3 not listed: not added, and an overlap in M1 does not matter then.
    text = sc.table(cap, out, m1_for(tmp_path, cap, cpu=BELOW, mem=(1, 10000), listed=["item2"],
                                     together=(10000, 0), overlap=(5, 0)))
    assert "judged on the load column as printed): no." in text
    assert "| the worker's CPU samples | 10.0 % | not added | 10.0 % | no |" in text


def test_together_adds_item_3_to_the_union_exactly(tmp_path, monkeypatch):
    cap, out = stored(tmp_path, monkeypatch, a_changes_in_load=False, missed=())
    # CPU: 15.05 % (union of item 1) + 4.95 % (item 3) = 20.00 % exactly: reaches 20.
    # Bytes: 0 + 4.949 % = 4.9 %: does not.
    text = sc.table(cap, out, m1_for(tmp_path, cap, cpu=TIE, mem=BELOW, listed=["item1"], together=(1505, 0)))
    assert "| the worker's CPU samples | 15.1 % | 5.0 % | 20.0 % | yes |" in text
    assert "| its allocated bytes | 0.0 % | 4.9 % | 4.9 % | no |" in text
    assert "Listed: item 1, item 3. Together: yes (CPU)." in text
    # One sample fewer in the union: 15.04 % + 4.95 % = 19.99 %, printed 20.0 %: still reaches.
    text = sc.table(cap, out, m1_for(tmp_path, cap, name="m1-b", cpu=TIE, mem=BELOW, listed=["item1"],
                                     together=(1504, 0)))
    assert "| the worker's CPU samples | 15.0 % | 5.0 % | 20.0 % | yes |" in text


def test_together_stops_if_a_sample_is_under_parsing_and_a_listed_item(tmp_path, monkeypatch):
    cap, out = stored(tmp_path, monkeypatch, a_changes_in_load=False, missed=())
    with pytest.raises(SystemExit, match="both parseFamilies and a listed item"):
        sc.table(cap, out, m1_for(tmp_path, cap, cpu=TIE, mem=BELOW, listed=["item1"],
                                  together=(1505, 0), overlap=(0, 1)))
    assert not (out / "table.md").exists()


def test_an_unusable_idle_phase_is_marked_in_the_estimate(tmp_path, monkeypatch):
    cap, out = stored(tmp_path, monkeypatch, a_changes_in_load=False, missed=(), idle_missed=(2,))
    text = sc.table(cap, out, m1_for(tmp_path, cap, cpu=TIE, mem=BELOW))
    cpu_row = next(line for line in text.splitlines() if line.startswith("| of the worker's CPU samples"))
    assert cpu_row == ("| of the worker's CPU samples | 54.5 % | 5.0 % | not usable | 5.0 % | 5.0 % | 20.00 "
                       "| yes |")


def test_the_estimate_prints_m1s_cut_stack_bound_and_does_not_judge_again():
    # Amendment E3: M4 prints M1's bound next to the parse share it takes from
    # M1, and says its verdicts are not judged again for cut stacks.
    m1 = {"listed": [], "cpu": {"focus_total": 8000, "parse": 4000, "together": 0, "parsing_and_listed": 0, "cut": 8},
          "bytes": {"focus_total": 10000, "parse": 5000, "together": 0, "parsing_and_listed": 0, "cut": 0}}
    line = sc.cut_stacks_line(m1)
    assert "CPU samples: c = 8 of 8,000, at most 0.1 points" in line
    assert "allocated bytes: c = 0 of 10,000, at most 0.0 points" in line
    assert "not judged again for cut stacks" in line


# --- the host's state in the table (shown only; no share depends on it) ----------------------------

def host_at(utc, cpu, load1, procs=(86.5, 2, 48.5, 2), errors=None):
    """A host record as bench/capture_metrics.py writes it: the process
    figures (docker_cpu_pct, docker_processes, outside_cpu_pct,
    outside_over_10), no name. procs=None: ps failed."""
    keys = ("docker_cpu_pct", "docker_processes", "outside_cpu_pct", "outside_over_10")
    r = {"utc": utc, "node_cpu_pct": cpu, "node_mem": "8.01GiB / 9.70GiB", "load1": load1, "load5": 2.8,
         "load15": 3.1, **dict(zip(keys, procs or (None,) * 4))}
    return {**r, "errors": errors} if errors else r


SETTLE = {"bounds": {"max_s": 600, "node_cpu_pct": 120.0, "load1": 5.0, "outside_cpu_pct": None, "samples": 5,
                     "interval_s": 15, "node": "aibrix-rf-control-plane"},
          "settled": True, "waited_s": 105.0, "samples": [{"t": 0.0}] * 8}
HOW = "ps -Aceo pid,ppid,pcpu,comm; Docker's processes: the name contains (any case) com.apple.Virtualization.VirtualMachine"


def with_host(cap):
    """Add a settle wait and host records to the synthetic capture's capture.json."""
    meta = json.loads((cap / "capture.json").read_text())
    meta["settle"] = SETTLE
    meta["host_processes"] = {"how": HOW}
    meta["phases"] = {
        "idle": {"host": {"start": host_at("2026-12-09T21:00:00+00:00", 85.0, 3.0),
                          "end": host_at("2026-12-09T21:01:02+00:00", 90.25, 3.21)}},
        "load": {"host": {"start": host_at("2026-12-09T21:01:30+00:00", None, 3.5, procs=None,
                                           errors={"node": "docker stats failed: CalledProcessError",
                                                   "processes": "ps failed: TimeoutExpired"}),
                          "end": host_at("2026-12-09T21:02:31+00:00", 400.0, 4.0)}}}
    (cap / "capture.json").write_text(json.dumps(meta))


def test_table_shows_the_settle_wait_and_the_host_per_phase(tmp_path, monkeypatch):
    cap, out = stored(tmp_path, monkeypatch)
    before = sc.table(cap, out)
    with_host(cap)
    text = sc.table(cap, out)
    assert ("Settle wait before the idle phase: settled yes, waited 105 s, 8 samples. Bounds: every engine pod "
            "Ready and the laptop's 1-minute load at most 5.0 at the last sample, and the kind node's "
            "(`aibrix-rf-control-plane`) CPU at most 120 % in each of the last 5 samples, 15 s apart; at most "
            "600 s, then the capture goes on either way. No bound on the CPU of the processes outside the "
            "Docker VM.") in text
    lines = text.splitlines()
    i = lines.index("| host | idle: start | idle: end | load: start | load: end |")
    assert lines[i + 1:i + 13] == [
        "|---|---|---|---|---|",
        "| time (UTC) | 2026-12-09T21:00:00+00:00 | 2026-12-09T21:01:02+00:00 | 2026-12-09T21:01:30+00:00 "
        "| 2026-12-09T21:02:31+00:00 |",
        "| laptop load average, 1 / 5 / 15 min | 3.00 / 2.80 / 3.10 | 3.21 / 2.80 / 3.10 | 3.50 / 2.80 / 3.10 "
        "| 4.00 / 2.80 / 3.10 |",
        "| kind node CPU (% of one core), `docker stats` | 85.0 % | 90.2 % | – | 400.0 % |",
        "| kind node memory, `docker stats` | 8.01GiB / 9.70GiB | 8.01GiB / 9.70GiB | 8.01GiB / 9.70GiB "
        "| 8.01GiB / 9.70GiB |",
        "| Docker VM's processes: CPU (% of one core), `ps` | 86.5 % (2 processes) | 86.5 % (2 processes) | – "
        "| 86.5 % (2 processes) |",
        "| all other processes: CPU summed (% of one core), `ps` | 48.5 % | 48.5 % | – | 48.5 % |",
        "| other processes above 10 % CPU | 2 | 2 | – | 2 |",
        "| errors | – | – | docker stats failed: CalledProcessError; ps failed: TimeoutExpired | – |",
        "",
        f"Process figures: {HOW}. `ps` CPU shares are averages, not instant readings (macOS: decaying, over up "
        "to a minute; Linux: over the process's life); no process name is recorded.",
        "",
    ]
    assert "## Families" in lines[i + 13]
    # The settle line and the host table sit in the phase section, after its
    # last row and before the families.
    assert text.index("| finished requests a second |") < text.index("Settle wait") < text.index("| host |") < \
        text.index("## Families")
    # Nothing else moved: without the host block the table is as before.
    assert without_host_block(text) == without_host_block(before)


def test_table_shows_the_outside_bound_when_set_and_escapes_a_bar(tmp_path, monkeypatch):
    cap, out = stored(tmp_path, monkeypatch)
    with_host(cap)
    meta = json.loads((cap / "capture.json").read_text())
    meta["settle"]["bounds"]["outside_cpu_pct"] = 150.0
    meta["phases"]["idle"]["host"]["end"]["errors"] = {"load": "load averages failed: a|b"}
    (cap / "capture.json").write_text(json.dumps(meta))
    text = sc.table(cap, out)
    assert ("600 s, then the capture goes on either way. Also the summed CPU of the processes outside the "
            "Docker VM (`ps`) at most 150 % in each of the last 5 samples, and on macOS at most one VM process "
            "in each of them (with two, the other VM's CPU counts as Docker's).") in text
    assert "| errors | – | load averages failed: a\\|b |" in text


def test_table_marks_a_reading_with_more_or_fewer_than_one_vm(tmp_path, monkeypatch):
    # vm_processes (macOS): 1 is the expected count; 3 means other VMs are in
    # the Docker cell; 0 means the VM was not matched; None (Linux) shows nothing.
    cap, out = stored(tmp_path, monkeypatch)
    with_host(cap)
    meta = json.loads((cap / "capture.json").read_text())
    host = meta["phases"]["idle"]["host"]
    host["start"]["vm_processes"] = 1
    host["end"].update(docker_cpu_pct=490.0, docker_processes=4, vm_processes=3)
    meta["phases"]["load"]["host"]["end"].update(docker_cpu_pct=0.5, docker_processes=1, vm_processes=0)
    (cap / "capture.json").write_text(json.dumps(meta))
    text = sc.table(cap, out)
    assert ("| Docker VM's processes: CPU (% of one core), `ps` | 86.5 % (2 processes, 1 VM) "
            "| 490.0 % (4 processes, 3 VMs) **more than one VM: includes other VMs' CPU** | – "
            "| 0.5 % (1 processes, 0 VMs) **no VM matched: the VM's CPU is in the next row** |") in text


def without_host_block(text: str) -> list[str]:
    """The table's lines without the settle line and the host lines: from the
    "Settle wait" line to the blank line before "## Families"."""
    lines = text.splitlines()
    a = next(i for i, line in enumerate(lines) if line.startswith("Settle wait"))
    b = next(i for i, line in enumerate(lines) if line.startswith("## Families"))
    return lines[:a] + lines[b - 1:]


def test_table_without_the_host_keys_says_not_recorded(tmp_path, monkeypatch):
    cap, out = stored(tmp_path, monkeypatch)
    meta = json.loads((cap / "capture.json").read_text())
    assert "settle" not in meta and "phases" not in meta
    text = sc.table(cap, out)
    assert "\n\nSettle wait before the idle phase: not recorded by the capture.\n\n" \
           "Host at the start and end of each phase: not recorded by the capture.\n\n## Families" in text
    assert "| host |" not in text
    # A settle wait without host records, and a settle that did not settle.
    meta["settle"] = {**SETTLE, "settled": False, "waited_s": 600.04}
    (cap / "capture.json").write_text(json.dumps(meta))
    text = sc.table(cap, out)
    assert "settled **no**, waited 600 s, 8 samples" in text
    assert "Host at the start and end of each phase: not recorded by the capture." in text


# The first capture (no settle wait, no host record) and its committed table.
REPO = Path(__file__).resolve().parents[1]
FIRST_CAPTURE, FIRST_RESULTS = "bench/testdata/vllm-0.34-cpu-metrics", "results/scrape/m4-20865462"


def test_the_first_capture_s_table_is_unchanged_but_for_the_not_recorded_lines(tmp_path, monkeypatch):
    shutil.copytree(REPO / FIRST_CAPTURE, tmp_path / FIRST_CAPTURE)
    (tmp_path / FIRST_RESULTS).mkdir(parents=True)
    for name in ("families.json", "family-lines-idle.jsonl.xz", "family-lines-load.jsonl.xz"):
        shutil.copy(REPO / FIRST_RESULTS / name, tmp_path / FIRST_RESULTS / name)
    monkeypatch.chdir(tmp_path)
    text = sc.table(Path(FIRST_CAPTURE), Path(FIRST_RESULTS))
    committed = (REPO / FIRST_RESULTS / "table.md").read_text().splitlines()
    new = text.splitlines()
    # The only change: these four lines, after the last row of the phase table.
    block = ["Settle wait before the idle phase: not recorded by the capture.", "",
             "Host at the start and end of each phase: not recorded by the capture.", ""]
    at = new.index(block[0])
    assert new[at - 2].startswith("| finished requests a second |") and new[at - 1] == ""
    assert new[at:at + 4] == block
    # The committed table was made again with these lines (and the median note),
    # so regenerating it gives it back byte for byte, numbers included.
    assert new == committed
