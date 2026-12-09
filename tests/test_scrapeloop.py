import json
import shutil
import subprocess
from pathlib import Path

import pytest

from harness import scrapeloop as sl

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "bench" / "scrape" / "run-scrape-loop.sh"

META = """measurement: M2, docs/design.md 5.17
aibrix: 20865462417ca930ba112fea19ce46ed590b743e, fetched from https://github.com/vllm-project/aibrix.git (depth 1), exported with git archive
harness: 0123456789abcdef0123456789abcdef01234567
payload: upstream sample pkg/metrics/testdata/vllm_metrics.txt, 62725 bytes, 657 lines, sha256 b6120c79
machine: Intel(R) Xeon(R) CPU @ 2.60GHz, 4 CPUs online, 1 thread(s) per core, 31 GiB
  an indented line: skipped
engine encoding: gzip (M2_ENGINE_ENCODING; amendment E2: which encoding quoted numbers use is decided after M4)
pinning: the test on CPUs 2-3
settings: interval 50 ms, 10 workers, queue 100; pods 8 16; GOMAXPROCS 1 2; warm-up 5s; window 15s; rounds 3; order: rounds outermost
clock ticks: 100 a second (getconf CLK_TCK)
idle: ok
round 1 gomaxprocs 1 pods 8: 10:00:00Z, load 0.1 0.2 0.3
machine: a second machine line is ignored
done: 2026-12-10T10:30:00Z
"""


def record(rnd, procs, pods, **over):
    """A record with every field of rfResult; `over` changes some."""
    r = {
        "round": rnd, "pods": pods, "gomaxprocs": procs, "cpus_allowed": "2-3",
        "interval_ms": 50, "workers": 10, "queue": 100, "fetch_timeout_ms": 5000,
        "warmup_s": 5.0, "window_s": 15.0,
        "cpu_user_s": 3.0, "cpu_sys_s": 0.75, "cores": 0.25,
        "engine_encoding": "gzip", "engine_responses": 2400, "engine_gzip_responses": 2400, "fetch_failures": 0,
        "scrapes_completed": 2400, "count_window_s": 15.0, "scrapes_per_s": 160.0,
        "target_per_s": pods * 20.0,
        "sample_jitter": 1, "sample_seed": rnd * 10000 + procs * 1000 + pods,
        "sample_slots": 150, "slots_late": 0,
        "age_samples": pods * 150, "age_missing": 0, "age_p50_ms": 25.0, "age_p99_ms": 55.0,
        "engine_cpu_s": 0.3, "engine_cores": 0.02,
        "test_cpus_busy_ticks": 450, "test_cpus_steal_ticks": 15,
        "payload_model": "meta-llama/Llama-3.1-8B-Instruct", "payload_sha256": "b6120c79",
    }
    r.update(over)
    return r


def write_run(directory: Path, records, meta=META) -> Path:
    directory.mkdir(parents=True)
    (directory / "raw.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    (directory / "meta.txt").write_text(meta)
    return directory


def test_fields_match_the_go_struct():
    # The json tags of rfResult, in order, are the table's FIELDS.
    text = (ROOT / "bench" / "scrape" / "loop_test.go").read_text()
    body = text.split("type rfResult struct {", 1)[1].split("\n}", 1)[0]
    tags = tuple(line.split('json:"', 1)[1].split('"', 1)[0]
                 for line in body.splitlines() if 'json:"' in line)
    assert tags == sl.FIELDS


def test_load_rejects_a_missing_field(tmp_path):
    r = record(1, 1, 8)
    del r["age_p99_ms"]
    (tmp_path / "raw.jsonl").write_text(json.dumps(r) + "\n")
    with pytest.raises(ValueError, match="age_p99_ms"):
        sl.load(tmp_path / "raw.jsonl")


def test_load_rejects_a_case_twice(tmp_path):
    lines = json.dumps(record(1, 1, 8)) + "\n" + json.dumps(record(1, 1, 8, cores=0.3)) + "\n"
    (tmp_path / "raw.jsonl").write_text(lines)
    with pytest.raises(ValueError, match="twice"):
        sl.load(tmp_path / "raw.jsonl")


def test_median_range_on_odd_and_even_counts():
    assert sl.median_range([3, 1, 2]) == (2, 1, 3)
    assert sl.median_range([1, 2, 3, 4]) == (2.5, 1, 4)


def test_read_meta_keeps_the_first_value_and_skips_indented_lines(tmp_path):
    (tmp_path / "meta.txt").write_text(META)
    meta = sl.read_meta(tmp_path / "meta.txt")
    assert meta["machine"].startswith("Intel(R) Xeon(R)")
    assert not any(key.startswith("an indented") or key.startswith(" ") for key in meta)
    assert meta["round 1 gomaxprocs 1 pods 8"].startswith("10:00:00Z")
    assert sl.expected_rounds(meta) == 3
    assert sl.clock_ticks(meta) == 100


def test_summarize_medians_ratio_and_cpu_ticks():
    records = [
        record(1, 1, 8, cores=0.20, scrapes_per_s=150.0, age_p50_ms=20.0),
        record(2, 1, 8, cores=0.30, scrapes_per_s=160.0, age_p50_ms=30.0),
        record(3, 1, 8, cores=0.25, scrapes_per_s=140.0, age_p50_ms=10.0),
        record(1, 2, 16, cores=0.5),
        record(2, 2, 16, cores=0.7),
        record(3, 2, 16, cores=0.6),
    ]
    rows = sl.summarize(records, rounds=3, ticks=100)
    assert [(r.gomaxprocs, r.pods) for r in rows] == [(1, 8), (2, 16)]
    first = rows[0]
    assert first.complete and first.rounds == 3
    assert first.cells["cores"] == (0.25, 0.20, 0.30)
    assert first.cells["scrapes_per_s"] == (150.0, 140.0, 160.0)
    assert first.cells["of_target"] == pytest.approx((150 / 160, 140 / 160, 160 / 160))
    assert first.cells["age_p50_ms"] == (20.0, 10.0, 30.0)
    # 450 ticks at 100 a second over 15 s: 0.3 cores; 15 ticks: 0.01 cores.
    assert first.cells["test_cpus_busy_cores"] == pytest.approx((0.3, 0.3, 0.3))
    assert first.cells["test_cpus_steal_cores"] == pytest.approx((0.01, 0.01, 0.01))
    assert rows[1].cells["cores"] == (0.6, 0.5, 0.7)


def test_unread_ticks_show_as_na():
    records = [record(1, 1, 8, test_cpus_busy_ticks=-1, test_cpus_steal_ticks=-1)]
    row = sl.summarize(records, rounds=1, ticks=100)[0]
    assert row.cells["test_cpus_busy_cores"] is None
    assert "n/a" in sl.render([row], {}, "m2-x", 1)


def test_an_incomplete_case_is_marked_and_listed():
    records = [record(1, 1, 8), record(2, 1, 8), record(1, 1, 16), record(2, 1, 16),
               record(3, 1, 16)]
    rows = sl.summarize(records, rounds=3, ticks=100)
    assert not rows[0].complete and rows[1].complete
    text = sl.render(rows, {}, "m2-20865462", 3)
    assert "| 1 | 8 | 2 * |" in text
    assert "GOMAXPROCS 1, 8 pods: 2 of 3 rounds" in text


def test_table_writes_no_local_path(tmp_path):
    run = write_run(tmp_path / "results" / "scrape" / "m2-20865462",
                    [record(r, p, n) for r in (1, 2, 3) for p in (1, 2) for n in (8, 16)])
    out = sl.table(run)
    text = out.read_text()
    assert out == run / "table.md"
    assert str(tmp_path) not in text
    assert "table results/scrape/m2-20865462`" in text
    assert "- machine: Intel(R) Xeon(R) CPU @ 2.60GHz" in text
    assert "a second machine line" not in text
    assert "- idle: ok" in text
    assert "| 2 | 16 | 3 |" in text
    assert "0.25 (0.25-0.25)" in text          # CPU
    assert "100.0% (100.0%-100.0%)" in text    # of target at 16 pods: 320 of 320
    assert "smoke" not in text.lower()


def test_the_reads_behind_the_ages_are_printed_per_case_and_per_round(tmp_path):
    # Three rounds of one case with different read counts: the case's cell is
    # their median with the range; the second table lists each round.
    meta = META.replace("pods 8 16; GOMAXPROCS 1 2", "pods 8; GOMAXPROCS 1")
    records = [record(1, 1, 8, age_samples=1190, age_missing=10, slots_late=1, age_p50_ms=21.0),
               record(2, 1, 8, age_samples=1200, age_p50_ms=22.0, age_p99_ms=56.5),
               record(3, 1, 8, age_samples=1180, age_missing=20, age_p50_ms=23.0)]
    text = sl.table(write_run(tmp_path / "m2-20865462", records, meta)).read_text()
    head = [line for line in text.splitlines() if line.startswith("| GOMAXPROCS | pods | rounds")][0]
    columns = [c.strip() for c in head.strip("|").split("|")]
    p99 = columns.index("record age p99 (ms)")
    assert columns[p99 + 1] == "reads behind p50 and p99, a round"
    row = [line for line in text.splitlines() if line.startswith("| 1 | 8 | 3 |")][0]
    assert [c.strip() for c in row.strip("|").split("|")][p99 + 1] == "1190 (1180-1200)"
    assert "## Record ages per round, with the reads behind them" in text
    assert "| 1 | 8 | 1 | 21.0 | 55.0 | 1190 | 10 | 1 of 150 |" in text
    assert "| 1 | 8 | 2 | 22.0 | 56.5 | 1200 | 0 | 0 of 150 |" in text
    assert "| 1 | 8 | 3 | 23.0 | 55.0 | 1180 | 20 | 0 of 150 |" in text


def test_the_engine_encoding_is_stated_and_checked(tmp_path):
    records = [record(1, 1, 8), record(2, 1, 8), record(3, 1, 8)]
    text = sl.table(write_run(tmp_path / "a", records)).read_text()
    assert "- engine encoding: gzip (M2_ENGINE_ENCODING" in text
    assert "- engine encoding of every round (raw.jsonl): gzip" in text

    plain = [record(r, 1, 8, engine_encoding="plain", engine_gzip_responses=0) for r in (1, 2, 3)]
    meta_plain = META.replace("engine encoding: gzip", "engine encoding: plain")
    text = sl.table(write_run(tmp_path / "b", plain, meta_plain)).read_text()
    assert "- engine encoding of every round (raw.jsonl): plain" in text

    # A record of the other encoding, or meta.txt naming the other one, stops the table.
    with pytest.raises(ValueError, match="encodings"):
        sl.table(write_run(tmp_path / "c", records[:2] + [plain[2]]))
    with pytest.raises(ValueError, match="meta.txt says engine encoding gzip"):
        sl.table(write_run(tmp_path / "d", plain))
    with pytest.raises(ValueError, match="encodings"):
        sl.encoding([record(1, 1, 8, engine_encoding="br")], {})
    # A meta.txt without the line (an older runner) is accepted.
    assert sl.encoding(plain, {}) == "plain"


def test_a_smoke_is_labelled(tmp_path):
    run = write_run(tmp_path / "m2-20865462",
                    [record(1, 1, 8)],
                    META.replace("rounds 3", "rounds 1") + "smoke: yes, not a result\n")
    assert "A smoke run: not a result." in sl.table(run).read_text()


def test_main_usage(capsys):
    assert sl.main([]) == 2
    assert "usage" in capsys.readouterr().err


def test_runner_syntax():
    assert subprocess.run(["bash", "-n", str(RUNNER)]).returncode == 0


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_runner_refuses_bad_inputs_before_any_work(tmp_path):
    """The runner checks its inputs before it exports or builds anything."""
    def run(**env):
        base = {"PATH": "/usr/bin:/bin", "SMOKE": "1", "AIBRIX": str(tmp_path),
                "COMMITS": "0" * 40, "OUT_PARENT": str(tmp_path / "out"),
                "WORK": str(tmp_path / "work"), "HARNESS_COMMIT": "x",
                "RF_COMMON": str(tmp_path / "none.sh")}
        base.update(env)
        return subprocess.run(["bash", str(RUNNER)], env=base, capture_output=True, text=True)

    assert run(COMMITS="abc").returncode == 2
    assert run(COMMITS="0" * 40 + " " + "1" * 40).returncode == 2
    assert run(AIBRIX_RF_SAMPLE_JITTER="2").returncode == 2
    bad_encoding = run(M2_ENGINE_ENCODING="identity")
    assert bad_encoding.returncode == 2 and "M2_ENGINE_ENCODING" in bad_encoding.stderr
    assert run(HARNESS_COMMIT="").returncode == 2
    (tmp_path / "payload.txt").write_text("x\n")
    assert run(PAYLOAD=str(tmp_path / "payload.txt")).returncode == 2  # no PAYLOAD_NAME
    no_smoke = run(SMOKE="0")
    assert no_smoke.returncode == 2
    (tmp_path / "out" / "m2-00000000").mkdir(parents=True)
    exists = run()
    assert exists.returncode == 2 and "exists already" in exists.stderr
    assert not (tmp_path / "work").exists()


def test_runner_passes_the_encoding_to_the_engine_and_the_test():
    """The switch reaches the fake engine's flag, the ready-line check, the
    test's expectation and meta.txt (read from the script: running it needs a
    build)."""
    text = RUNNER.read_text()
    # Amendment E5: the default is plain, the encoding quoted numbers use.
    assert 'ENCODING="${M2_ENGINE_ENCODING:-plain}"' in text
    assert '-encoding "$ENCODING"' in text
    assert '[ "$ready_encoding" = "$ENCODING" ]' in text
    assert 'AIBRIX_RF_EXPECT_ENCODING="$ENCODING"' in text
    assert 'echo "engine encoding: $ENCODING' in text
    # The RF_AGES line is required once per case and copied into the log.
    assert "grep -c '^RF_AGES '" in text
    assert "sed -n 's/^RF_AGES /== /p'" in text


def test_go_test_prints_the_reads_behind_the_ages():
    text = (ROOT / "bench" / "scrape" / "loop_test.go").read_text()
    assert 'fmt.Printf("RF_AGES round %d, GOMAXPROCS %d, %d pods: record age p50' in text
    assert "res.AgeSamples" in text.split("RF_AGES", 2)[2]
