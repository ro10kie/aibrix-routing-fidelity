"""Tests of the table of M2 of a pull request in harness/scrapeloop.py
(docs/design.md 5.24, R4-H): records that carry `role` (rfPRResult), the
sections by interval and workload, the rows by pods and commit, the ratios to
the base, and that M2's table is unchanged without them."""

import json
import re
from pathlib import Path

import pytest

from harness import scrapeloop as sl
from tests.test_scrapeloop import META, record, write_run

ROOT = Path(__file__).resolve().parents[1]
BASE = "09b0f6207b56b8d3468fd4688e9707cfc94afde7"
VARIANT = "1111111122222222333333334444444455555555"
HEAD = "aaaaaaaabbbbbbbbccccccccddddddddeeeeeeee"
COMMITS = {"base": BASE, "variant": VARIANT, "head": HEAD}
SOURCE = "fetched from the pull request's fork (head url in bundle/BUNDLE) (depth 1), exported with git archive"
UPSTREAM = "fetched from https://github.com/vllm-project/aibrix.git (depth 1), exported with git archive"

PR_META = f"""measurement: M2 of a pull request, docs/design.md 5.24 R4-H and 5.17
aibrix base: {BASE}, {UPSTREAM}
aibrix variant: {VARIANT}, {SOURCE}
aibrix head: {HEAD}, {SOURCE}
added: pkg/cache/zz_rf_scrape_loop_test.go (sha256 {'1' * 64}), rf-fake-engine/main.go (sha256 {'2' * 64}), rf-fake-engine/main_test.go (sha256 {'3' * 64})
harness: 0123456789abcdef0123456789abcdef01234567
payload: bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt, 56615 bytes, 638 lines, sha256 {'9' * 64}
frames: bench/testdata/vllm-0.34-cpu-metrics-2/load.jsonl.xz, 100000 bytes (xz, sha256 {'4' * 64}), 1200 lines decompressed (sha256 {'5' * 64})
workloads: idle: one captured response; replay: the load phase in real time; completing: A, B, A, B, the families changed: vllm:e2e_request_latency_seconds
go: go version go1.22.6 linux/amd64; GOTOOLCHAIN=go1.22.6, GOFLAGS=-modcacherw, CGO_ENABLED=0, -trimpath
binary base: 09b0f620 go1.22.6, sha256 {'6' * 64}
machine: Intel(R) Xeon(R) CPU @ 2.60GHz, 4 CPUs online, 1 thread(s) per core, 31 GiB
  an indented line: skipped
unset variables: none
served: the payload on 1000 ports
engine encoding: plain (M2_ENGINE_ENCODING; amendment E5)
pinning: the test on CPUs 2-3
settings: intervals 50 1000 ms (AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS, asserted by the test), 10 workers, queue 100, fetch timeout 5 s (asserted by the test); pods 100 500 1000; GOMAXPROCS 2; warm-up 5s, but at 1000 ms 30s with 500 pods and 60s with 1000 pods (R4-M (b)); window 15s; rounds 2; order: rounds outermost
clock ticks: 100 a second (getconf CLK_TCK)
allocations: runtime.MemStats TotalAlloc and Mallocs of the test process over the window
heap: after the window's last reading, runtime.GC() then runtime.MemStats HeapAlloc and HeapInuse
idle: ok
round 1 interval 50 workload idle pods 100 base: 10:00:00Z, load 0.1 0.2 0.3
done: 2026-12-24T10:30:00Z
"""

# The relative costs the fixture gives each role: the base 1, the variant
# 0.8, the head 0.5 (CPU, bytes and allocations a scrape, and the heap 2, 3
# and 2.5 times the base's).
SCALE = {"base": 1.0, "variant": 0.8, "head": 0.5}
HEAP = {"base": 1.0, "variant": 3.0, "head": 2.5}


def pr_record(rnd, interval, workload, pods, role, **over):
    """A record with every field of rfPRResult; `over` changes some."""
    target = pods * 1000.0 / interval
    scrapes = target * 15.0
    cpu = 1.5e-4 * scrapes * SCALE[role] * (1 + 0.1 * rnd)
    r = record(rnd, 2, pods, interval_ms=interval, engine_encoding="plain", engine_gzip_responses=0,
               cpu_user_s=cpu * 0.8, cpu_sys_s=cpu * 0.2, cores=cpu / 15.0,
               scrapes_completed=scrapes, scrapes_per_s=target, target_per_s=target,
               sample_seed=rnd * 10000 + 2 * 1000 + pods,
               # The warm-up rule of R4-M (b), as the runner gives it.
               warmup_s={(1000, 500): 30.0, (1000, 1000): 60.0}.get((interval, pods), 5.0))
    r.update({
        "role": role, "commit": COMMITS[role], "workload": workload,
        "alloc_bytes": 500000.0 * scrapes * SCALE[role], "allocs": 12000.0 * scrapes * SCALE[role],
        "bytes_per_scrape": 500000.0 * SCALE[role], "allocs_per_scrape": 12000.0 * SCALE[role],
        "cpu_per_scrape_us": cpu * 1e6 / scrapes,
        "heap_alloc_bytes": 1e5 * pods * HEAP[role] + rnd * 1e4, "heap_inuse_bytes": 1.5e5 * pods * HEAP[role],
    })
    r.update(over)
    return r


def pr_records(rounds=(1, 2), intervals=(50, 1000), workloads=sl.WORKLOADS, pods=(100, 500, 1000),
               roles=sl.ROLES):
    """Every case of a run, in the runner's order: rounds, then intervals,
    workloads, pods and commits (turned round in even rounds)."""
    out = []
    for rnd in rounds:
        for iv in intervals:
            for wl in workloads:
                for n in pods:
                    for role in (roles if rnd % 2 else roles[::-1]):
                        out.append(pr_record(rnd, iv, wl, n, role))
    return out


def test_the_pr_fields_match_the_go_struct():
    # The json tags of rfPRResult after the embedded rfResult, in order, are
    # the fields PR_FIELDS adds to FIELDS.
    text = (ROOT / "bench" / "scrape" / "loop_test.go").read_text()
    if "type rfPRResult struct {" not in text:
        pytest.skip("bench/scrape/loop_test.go has no rfPRResult yet")
    body = text.split("type rfPRResult struct {", 1)[1].split("\n}", 1)[0]
    tags = tuple(line.split('json:"', 1)[1].split('"', 1)[0]
                 for line in body.splitlines() if 'json:"' in line)
    assert sl.FIELDS + tags == sl.PR_FIELDS


def test_has_roles_skips_lines_that_are_not_json(tmp_path):
    path = tmp_path / "raw.jsonl"
    path.write_text(json.dumps(record(1, 1, 8)) + "\n")
    assert not sl.has_roles(path)
    path.write_text("not json\n" + json.dumps(pr_record(1, 50, "idle", 100, "base")) + "\n")
    assert sl.has_roles(path)
    # M2's own error for a broken line stays M2's: load() reports it.
    path.write_text(json.dumps({"round": 1}) + "\nnot json\n")
    assert not sl.has_roles(path)
    with pytest.raises(ValueError, match="line 1: missing"):
        sl.load(path)


def test_the_full_fixture_gives_a_section_for_each_interval_and_workload(tmp_path):
    """Check (c) of task 7: 2 rounds x 2 intervals x 3 workloads x 3 pods x
    3 commits."""
    records = pr_records()
    assert len(records) == 108
    run = write_run(tmp_path / "results" / "scrape" / "pr41" / "m2-scale-09b0f620", records, PR_META)
    text = sl.table(run).read_text()
    assert str(tmp_path) not in text
    headings = [x for x in text.splitlines() if x.startswith("## ")]
    assert headings == [f"## Interval {iv} ms, workload {wl}" for iv in (50, 1000) for wl in sl.WORKLOADS]
    assert text.startswith("# M2 of a pull request: the metric refresh loop at its base, variant and head "
                           "(m2-scale-09b0f620)\n")
    assert "smoke" not in text.lower()
    for key in ("aibrix base", "aibrix variant", "aibrix head", "payload", "frames", "workloads", "settings",
                "machine", "allocations", "heap"):
        assert f"\n- {key}: " in text
    assert "an indented line" not in text and "binary base" not in text
    assert f"- commits of the records (raw.jsonl): base {BASE}, variant {VARIANT}, head {HEAD}" in text
    section = text.split("## Interval 50 ms, workload idle\n", 1)[1].split("\n## ", 1)[0]
    rows = [x for x in section.splitlines() if x.startswith("| ") and not x.startswith("| pods")]
    # Per pods: base, variant, its ratio, head, its ratio.
    assert [x.split(" | ")[1] for x in rows] == [
        "base 09b0f620", "variant 11111111", "ratio to base", "head aaaaaaaa", "ratio to base"] * 3
    assert [x.split(" | ")[0] for x in rows] == ["| 100"] * 5 + ["| 500"] * 5 + ["| 1000"] * 5
    columns = [c.strip() for c in section.splitlines()[1].strip("|").split("|")]
    assert columns[:3] == ["pods", "commit", "rounds"]
    assert columns[3:] == [t for t, _, _ in sl.PR_COLUMNS]
    cells = {x.split(" | ")[1]: [c.strip() for c in x.strip("|").split("|")] for x in rows[:5]}
    col = {t: i for i, t in enumerate(columns)}
    # 100 pods at 50 ms: a target of 2000 a second, 30,000 scrapes a window.
    assert cells["base 09b0f620"][col["rounds"]] == "2"
    assert cells["base 09b0f620"][col["scrapes/s"]] == "2000 (2000-2000)"
    assert cells["base 09b0f620"][col["of target"]] == "100.0% (100.0%-100.0%)"
    assert cells["base 09b0f620"][col["bytes a scrape"]] == "500000 (500000-500000)"
    assert cells["head aaaaaaaa"][col["allocations a scrape"]] == "6000 (6000-6000)"
    # CPU a scrape: 150 us x 1.1 and x 1.2 over the two rounds, median 172.5.
    assert cells["base 09b0f620"][col["CPU a scrape (us)"]] == "172.5 (165.0-180.0)"
    # Heap: 1e5 x 100 pods + 1e4 x round bytes, in MB.
    assert cells["base 09b0f620"][col["heap after GC, HeapAlloc (MB)"]] == "10.0 (10.0-10.0)"
    assert cells["variant 11111111"][col["HeapInuse (MB)"]] == "45.0 (45.0-45.0)"
    ratio_variant, ratio_head = rows[2], rows[4]
    r_v = [c.strip() for c in ratio_variant.strip("|").split("|")]
    r_h = [c.strip() for c in ratio_head.strip("|").split("|")]
    assert r_v[col["rounds"]] == "" and r_h[col["rounds"]] == ""
    assert r_v[col["CPU (cores)"]] == "0.800" and r_h[col["CPU (cores)"]] == "0.500"
    assert r_v[col["CPU a scrape (us)"]] == "0.800" and r_h[col["bytes a scrape"]] == "0.500"
    assert r_v[col["scrapes/s"]] == "1.000"
    assert r_h[col["HeapInuse (MB)"]] == "2.500"
    # A base median of 0 has no ratio.
    assert r_v[col["fetch failures"]] == "n/a" and r_v[col["missing"]] == "n/a"
    assert "No pass or fail verdicts." in text
    assert "pass" not in text.replace("No pass or fail verdicts.", "").lower()
    # 1000 pods at 1000 ms: a target of 1000 a second.
    late = text.split("## Interval 1000 ms, workload completing\n", 1)[1]
    assert "| 1000 | base 09b0f620 | 2 | " in late and "| 1000 (1000-1000) | 100.0% (100.0%-100.0%) |" in late
    assert "Incomplete" not in text


def test_an_incomplete_case_is_marked_and_listed(tmp_path):
    records = [r for r in pr_records() if not (r["round"] == 2 and r["pods"] == 500 and r["role"] == "head"
                                                and r["workload"] == "replay" and r["interval_ms"] == 1000)]
    text = sl.table(write_run(tmp_path / "m2-scale-09b0f620", records, PR_META)).read_text()
    assert "| 500 | head aaaaaaaa | 1 * |" in text
    assert "- * Incomplete: interval 1000 ms, replay, 500 pods, head: 1 of 2 rounds." in text


def test_a_smoke_is_labelled(tmp_path):
    meta = PR_META.replace("rounds 2", "rounds 1") + "smoke: yes, not a result\n"
    run = write_run(tmp_path / "m2-scale-09b0f620", pr_records(rounds=(1,), pods=(8,)), meta)
    text = sl.table(run).read_text()
    assert "**A smoke run: not a result.**" in text
    assert "- smoke:" not in text


def test_unread_ticks_show_as_na_and_their_ratio_too(tmp_path):
    records = [pr_record(1, 50, "idle", 100, role, test_cpus_busy_ticks=-1, test_cpus_steal_ticks=-1)
               for role in sl.ROLES]
    rows = sl.summarize_pr(records, rounds=1, ticks=100)
    assert rows[0].cells["test_cpus_busy_cores"] is None
    text = sl.render_pr(rows, {}, "m2-scale-x", 1, "plain", COMMITS)
    head_ratio = [x for x in text.splitlines() if x.startswith("| 100 | ratio to base")][1]
    assert head_ratio.endswith("| n/a | n/a |")


def _refused(tmp_path, records, match, meta=PR_META):
    with pytest.raises(ValueError, match=match):
        sl.table(write_run(tmp_path / "m2-scale-09b0f620", records, meta))


@pytest.mark.parametrize("change,match", [
    (lambda rs: [dict(rs[0], role="other")] + rs[1:], "line 1: role 'other', expected one of base, variant, head"),
    (lambda rs: [dict(rs[0], workload="busy")] + rs[1:], "line 1: workload 'busy'"),
    (lambda rs: [dict(rs[0], commit="09b0f620")] + rs[1:], "line 1: commit '09b0f620' is not a 40-character"),
    (lambda rs: [{k: v for k, v in rs[0].items() if k != "heap_inuse_bytes"}] + rs[1:],
     "line 1: missing heap_inuse_bytes"),
    (lambda rs: rs + [rs[0]], "round 1, interval 50 ms, workload idle, 100 pods, base appears twice"),
    (lambda rs: [r for r in rs if r["role"] != "variant"], "the records have the roles \\['base', 'head'\\]"),
    (lambda rs: [dict(r, commit=BASE) if r["role"] == "head" else r for r in rs], "two roles have the same commit"),
    (lambda rs: [dict(rs[0], commit=VARIANT[::-1])] + rs[1:], "role base has the commits"),
    (lambda rs: [dict(rs[0], gomaxprocs=1)] + rs[1:], "GOMAXPROCS \\[1, 2\\]"),
    (lambda rs: [dict(rs[0], engine_encoding="gzip")] + rs[1:], "encodings"),
    (lambda rs: [{k: v for k, v in r.items() if k != "role"} if i == 3 else r for i, r in enumerate(rs)],
     "line 4: missing role"),
])
def test_bad_records_are_refused(tmp_path, change, match):
    _refused(tmp_path, change(pr_records()), match)


def test_meta_commits_must_be_the_records(tmp_path):
    _refused(tmp_path, pr_records(), f"meta.txt says aibrix variant '{HEAD}', the records {VARIANT}",
             PR_META.replace(f"aibrix variant: {VARIANT}", f"aibrix variant: {HEAD}"))
    # A meta.txt without the lines (a hand-made directory) is accepted.
    meta = "".join(x for x in PR_META.splitlines(keepends=True) if not x.startswith("aibrix "))
    assert "ratio to base" in sl.table(write_run(tmp_path / "x" / "m2-scale-09b0f620", pr_records(), meta)).read_text()


def test_m2s_table_is_m2s_without_roles(tmp_path):
    """Records without `role` take M2's path: its title, its columns and its
    per-round table, and none of the pull request's parts."""
    run = write_run(tmp_path / "m2-20865462", [record(r, p, n) for r in (1, 2, 3) for p in (1, 2) for n in (8, 16)])
    text = sl.table(run).read_text()
    assert text.startswith("# M2: the metric refresh loop against pods (m2-20865462)\n")
    assert "ratio to base" not in text and "## Interval" not in text
    assert "## Record ages per round, with the reads behind them" in text


@pytest.mark.parametrize("name", ["m2-20865462", "m2-20865462-payload-load"])
def test_the_placed_m2_tables_regenerate_byte_for_byte(tmp_path, name):
    """Item 1 of task 7: the table of a copy of a placed M2 run directory is
    the placed table.md."""
    placed = ROOT / "results" / "scrape" / name
    copy = tmp_path / name
    copy.mkdir()
    for f in ("meta.txt", "raw.jsonl"):
        (copy / f).write_bytes((placed / f).read_bytes())
    assert not sl.has_roles(copy / "raw.jsonl")
    assert sl.table(copy).read_bytes() == (placed / "table.md").read_bytes()


def test_the_table_is_deterministic_in_the_order_of_the_records(tmp_path):
    records = pr_records()
    a = sl.table(write_run(tmp_path / "a" / "m2-scale-09b0f620", records, PR_META)).read_text()
    b = sl.table(write_run(tmp_path / "b" / "m2-scale-09b0f620", records[::-1], PR_META)).read_text()
    assert a == b
    assert re.search(r"^\| 100 \| base 09b0f620 \| 2 \| ", a, re.M)
