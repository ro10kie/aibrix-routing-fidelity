"""Tests of harness/wrapup/readme.py, the README's results table.

None of them needs runs/: the table reads committed files only (the five
results/<experiment>/summary.json and the committed tables of rows 6 and 7),
and the other tests use changed copies of them in tmp_path."""

import getpass
import json
import shutil
import socket
from pathlib import Path

import pytest

from harness.wrapup import common, readme
from harness.wrapup.common import EXPERIMENTS, Stop

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def fixed_identity(monkeypatch):
    """The privacy check refuses the machine's user as a whole word; on GitHub's
    runners that is `runner`, also a word in harness names (harness.lost.Runner)."""
    monkeypatch.setattr(getpass, "getuser", lambda: "zz-test-user")
    monkeypatch.setattr(socket, "gethostname", lambda: "zz-test-host")

COMMITTED = (readme.FLEET_TABLE, readme.FLEET_META, *readme.OPTIMISATION)


def sample(experiment: str, **over) -> dict:
    """The committed summary of `experiment`, with `over` put in."""
    data = json.loads((REPO / "results" / experiment / "summary.json").read_text(encoding="utf-8"))
    data.update(over)
    return data


def headline(experiment: str, index: int, **over) -> list[dict]:
    """The committed summary's headline items, with item `index` changed by `over`."""
    items = [dict(h) for h in sample(experiment)["headline"]]
    items[index].update(over)
    return items


def fake_repo(tmp_path: Path, **summaries) -> Path:
    """A repository with hand-made summaries and copies of the committed tables."""
    for experiment in EXPERIMENTS:
        data = summaries.get(experiment.replace("-", "_"), sample(experiment))
        d = tmp_path / "results" / experiment
        d.mkdir(parents=True)
        (d / "summary.json").write_text(common.summary_json(data), encoding="utf-8")
    for name in COMMITTED:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / name, tmp_path / name)
    return tmp_path


README = "# x\n\n## Results\n\nbefore\n\n{start}\nold block\n{end}\n\nafter\n"


def readme_text() -> str:
    return README.format(start=readme.START, end=readme.END)


# --- the README in this repository -------------------------------------------

def test_readme_results_table_matches_the_script():
    """The README's block is what the script gives from the committed files.
    If this fails: `uv run python -m harness.wrapup readme`."""
    assert readme.check_readme(REPO / "README.md")


def test_table_passes_the_privacy_check():
    assert common.privacy_problems(readme.table()) == []


def test_table_has_the_seven_rows_in_order():
    """The order of docs/design.md 5.21 RD-A (a), written out here so that a
    change to readme.ROWS cannot pass on its own."""
    body = [line for line in readme.table().split("\n") if line.startswith("| ") and "---" not in line]
    parts = [line.split(" | ")[0].removeprefix("| ") for line in body[1:]]
    assert parts == [
        "Restart inside the same pod (#3728) and its fix (#3774)",
        "Cache eviction, and a reset of an awake, idle engine's cache",
        "Lost KV events",
        "The cost of a wrong route",
        "Validation on GPU engines",
        "Routing cost against fleet size",
        "Optimisation: #3818's first change",
    ]
    assert [kind for _, kind, _ in readme.ROWS] == ["summary"] * 5 + ["fleet", "optimisation"]
    assert [arg for _, _, arg in readme.ROWS][:5] == ["restart", "eviction", "lost-events", "wrong-route",
                                                      "gpu-validation"]


# --- rows 1-5 ----------------------------------------------------------------

def test_summary_row_prints_the_chosen_items_from_the_summary(tmp_path):
    """The values and run counts come from the summary: change them in a copy and the row follows."""
    items = headline("restart", 0, value=2, runs=5)
    items[2] = dict(items[2], value="17 of 18 vs 1 of 18", runs=40)
    repo = fake_repo(tmp_path, restart=sample("restart", headline=items))
    row = readme.summary_row("Restart", "restart", repo)
    assert row["headline"] == [
        "**2**: over-estimate after each in-place restart, in 5 of 5 runs",
        "**17 of 18 vs 1 of 18**: runs with a request routed on stale entries after a restart, "
        "base against the fix; in 6 of the fix's 18, no request reached a restarted pod (40 runs)"]
    assert row["finding"] == readme.SHORT_FINDING["restart"][0]
    assert row["aibrix"] == "`5eb34877ee63`, `1ec8682d404d`, `c0aa8a82577b`"
    assert row["hardware"] == "local kind cluster, two vLLM 0.34.0 CPU engines, no GPU (details in the summary)"
    assert row["files"] == ["results/restart/summary.md"]
    line = readme.render_row(row)
    assert "in 5 of 5 runs<br>**17 of 18 vs 1 of 18**" in line
    assert "[`results/restart/summary.md`](results/restart/summary.md)" in line


def test_summary_rows_print_these_items():
    """Which items each summary row prints (docs/design.md 5.21, "Decided on 2026-12-11"),
    written out here so that a change to readme.HEADLINES cannot pass on its own."""
    got = {exp: readme.summary_row(exp, exp)["headline"] for exp in EXPERIMENTS}
    assert got == {
        "restart": ["**1**: over-estimate after each in-place restart, in 3 of 3 runs",
                    "**18 of 18 vs 0 of 18**: runs with a request routed on stale entries after a restart, "
                    "base against the fix; in 6 of the fix's 18, no request reached a restarted pod (36 runs)"],
        "eviction": ["**24 of 24**: eviction probes where the gateway's score equalled the engine's hit (3 runs)",
                     "**3 of 3**: runs where a reset of an awake, idle engine's cache left exactly 1 over-estimate "
                     "(3 runs)"],
        "lost-events": ["**9 of 9**: noticed blackouts, connection reopened by the second 0.5 s poll, ≤ 0.62 s after "
                        "polling began, not a reconnect time (9 runs)",
                        "**12 of 24**: probes over-estimated under a half-open subscription, which the gateway "
                        "never noticed (3 runs)"],
        "wrong-route": ["**104 ms → 2.44 s**: L4: median of per-pair cold-minus-warm TTFT differences at 512 and "
                        "8,192 tokens of prefix (1 run)",
                        "**27 ms → 0.60 s**: A100-80GB: likewise (1 run)"],
        "gpu-validation": ["**9 of 9**: runs valid on two vLLM engines on Modal NVIDIA L4 GPUs (restart, evict, "
                           "evict-reset; seeds 0-2 each); no spare seed used (9 runs)"],
    }


def test_a_summary_item_that_no_longer_says_it_stops(tmp_path):
    repo = fake_repo(tmp_path, lost_events=sample("lost-events", headline=headline(
        "lost-events", 1, text="probes over-estimated under a half-open subscription, noticed at once")))
    with pytest.raises(Stop) as e:
        readme.summary_row("L", "lost-events", repo)
    assert e.value.code == 2 and "HEADLINES" in str(e.value) and "headline item 2" in str(e.value)


def test_a_run_count_the_text_does_not_hold_stops(tmp_path):
    """'in 9 of 9 runs' is printed only if the summary's text says so for its run count."""
    repo = fake_repo(tmp_path, lost_events=sample("lost-events", headline=headline("lost-events", 0, runs=8)))
    with pytest.raises(Stop) as e:
        readme.summary_row("L", "lost-events", repo)
    assert "8 of 8 runs" in str(e.value)


def test_wrong_route_lengths_come_from_the_text(tmp_path):
    items = headline("wrong-route", 1, text=sample("wrong-route")["headline"][1]["text"].replace(
        "at 512 and 8,192", "at 256 and 4,096"))
    repo = fake_repo(tmp_path, wrong_route=sample("wrong-route", headline=items))
    assert readme.summary_row("W", "wrong-route", repo)["headline"][1] == (
        "**27 ms → 0.60 s**: A100-80GB: median of per-pair cold-minus-warm TTFT differences at 256 and 4,096 "
        "tokens of prefix (1 run)")


def test_lost_row_reads_the_bound_and_the_poll_interval_from_the_text(tmp_path):
    text = sample("lost-events")["headline"][0]["text"]
    items = headline("lost-events", 0, text=text.replace("at most 0.62 s", "at most 0.55 s")
                     .replace("polls every 0.5 s", "polls every 0.25 s"))
    repo = fake_repo(tmp_path, lost_events=sample("lost-events", headline=items))
    first = readme.summary_row("L", "lost-events", repo)["headline"][0]
    assert "reopened by the second 0.25 s poll, ≤ 0.55 s after polling began, not a reconnect time" in first


def test_lost_row_needs_the_upper_bound_wording(tmp_path):
    text = sample("lost-events")["headline"][0]["text"]
    items = headline("lost-events", 0, text=text.replace("an upper bound, not a reconnect time", "the reconnect time"))
    repo = fake_repo(tmp_path, lost_events=sample("lost-events", headline=items))
    with pytest.raises(Stop) as e:
        readme.summary_row("L", "lost-events", repo)
    assert e.value.code == 2 and "an upper bound, not a reconnect time" in str(e.value)


@pytest.mark.parametrize("said", ["on a new local port", "after polling began",
                                  "at the harness's first or second poll"])
def test_lost_row_needs_what_its_cell_says(tmp_path, said):
    """'reopened' needs the summary's new local port; '≤ … after polling began' its clock."""
    text = sample("lost-events")["headline"][0]["text"]
    assert said in text
    items = headline("lost-events", 0, text=text.replace(said, "x"))
    repo = fake_repo(tmp_path, lost_events=sample("lost-events", headline=items))
    with pytest.raises(Stop) as e:
        readme.summary_row("L", "lost-events", repo)
    assert e.value.code == 2


def test_restart_row_reads_the_runs_without_a_request_from_the_text(tmp_path):
    text = sample("restart")["headline"][2]["text"]
    items = headline("restart", 2, text=text.replace("in 6 of the 18 runs", "in 5 of the 17 runs"))
    repo = fake_repo(tmp_path, restart=sample("restart", headline=items))
    assert "; in 5 of the fix's 17, no request reached a restarted pod" in \
        readme.summary_row("R", "restart", repo)["headline"][1]
    items = headline("restart", 2, text=text.replace("so their 0 is 0 of 0", "so"))
    repo = fake_repo(tmp_path / "b", restart=sample("restart", headline=items))
    with pytest.raises(Stop):
        readme.summary_row("R", "restart", repo)


def test_gpu_short_finding_needs_the_limits_in_the_summary(tmp_path):
    finding = sample("gpu-validation")["finding"]
    for limit in ("only that gateway ran, not the base", "the restart was a stand-in's",
                  "whether async scheduling was on was not read"):
        repo = fake_repo(tmp_path / limit[:8].replace(" ", "-"),
                         gpu_validation=sample("gpu-validation", finding=finding.replace(limit, "x")))
        with pytest.raises(Stop) as e:
            readme.summary_row("G", "gpu-validation", repo)
        assert "SHORT_FINDING" in str(e.value)
    row = readme.summary_row("G", "gpu-validation")
    assert row["finding"] == ("The laptop's restart, eviction and reset results hold on L4 GPUs; only the fixed "
                              "gateway ran, the restart was a stand-in's, async scheduling not read")


def test_a_short_finding_needs_what_the_summary_says(tmp_path):
    repo = fake_repo(tmp_path, restart=sample("restart", finding="An engine restarted inside its pod is purged at once"))
    with pytest.raises(Stop) as e:
        readme.summary_row("R", "restart", repo)
    assert e.value.code == 2 and "SHORT_FINDING" in str(e.value)


def test_a_summary_finding_that_fits_is_printed_as_it_is():
    assert "eviction" not in readme.SHORT_FINDING
    assert readme.summary_row("E", "eviction")["finding"] == sample("eviction")["finding"]


# --- the limits ------------------------------------------------------------------

def over_limits(rows: list[dict]) -> list[str]:
    """The rows whose finding or headline cell is longer than readme's limits."""
    out = []
    for row in rows:
        n = readme.row_lengths(row)
        if n["finding"] > readme.FINDING_MAX:
            out.append(f"{row['part']}: finding {n['finding']} > {readme.FINDING_MAX}")
        if n["headline"] > readme.HEADLINE_MAX:
            out.append(f"{row['part']}: headline {n['headline']} > {readme.HEADLINE_MAX}")
    return out


def test_every_row_keeps_to_the_limits():
    """docs/design.md 5.21, "Decided on 2026-12-11": one or two headline numbers and a
    one-sentence finding per row. A row that grows past the limits fails here."""
    assert (readme.FINDING_MAX, readme.HEADLINE_MAX) == (150, 250)
    rows = readme.rows()
    assert over_limits(rows) == []
    assert all(1 <= len(r["headline"]) <= 2 for r in rows)


def test_the_limit_check_catches_a_long_row():
    """A fixed short row, so that this test does not also fail when a real row
    grows past the limits (test_every_row_keeps_to_the_limits reports that)."""
    row = {"part": "E", "finding": "short", "headline": ["**1**: item (1 run)"], "aibrix": "a",
           "hardware": "h", "files": ["f"]}
    assert over_limits([row]) == []
    assert over_limits([dict(row, finding="x" * (readme.FINDING_MAX + 1))]) == [
        f"E: finding {readme.FINDING_MAX + 1} > {readme.FINDING_MAX}"]
    assert len(over_limits([dict(row, headline=row["headline"] + ["y" * readme.HEADLINE_MAX])])) == 1
    assert over_limits([dict(row, finding="a | b" * 30)]) != []  # escaped as rendered


def test_summary_row_without_aibrix_commit(tmp_path):
    repo = fake_repo(tmp_path, wrong_route=sample("wrong-route", aibrix=[]), restart=sample("restart", aibrix=[]))
    assert readme.summary_row("W", "wrong-route", repo)["aibrix"] == "none: no gateway in the path"
    assert readme.summary_row("R", "restart", repo)["aibrix"] == "none recorded (see the summary)"


def test_hardware_label_needs_what_it_says_in_the_summary(tmp_path):
    repo = fake_repo(tmp_path, lost_events=sample("lost-events", hardware="kind cluster, one GPU"))
    with pytest.raises(Stop) as e:
        readme.summary_row("L", "lost-events", repo)
    assert e.value.code == 2 and "HARDWARE_LABEL" in str(e.value)


def test_a_newline_in_a_cell_stays_on_one_table_line(tmp_path):
    repo = fake_repo(tmp_path, eviction=sample("eviction", finding="first\nsecond"))
    line = readme.render_row(readme.summary_row("E", "eviction", repo))
    assert "\n" not in line and "first second" in line


def test_summary_row_escapes_pipes(tmp_path):
    repo = fake_repo(tmp_path, eviction=sample("eviction", finding="a | b"))
    assert "a \\| b" in readme.render_row(readme.summary_row("E", "eviction", repo))


def test_missing_summary_stops(tmp_path):
    repo = fake_repo(tmp_path)
    (repo / "results" / "lost-events" / "summary.json").unlink()
    with pytest.raises(Stop) as e:
        readme.table(repo)
    assert e.value.code == 2
    assert "results/lost-events/summary.json" in str(e.value)


def test_summary_of_the_wrong_shape_stops(tmp_path):
    repo = fake_repo(tmp_path)
    bad = sample("gpu-validation")
    bad["extra"] = 1
    (repo / "results" / "gpu-validation" / "summary.json").write_text(json.dumps(bad))
    with pytest.raises(Stop) as e:
        readme.table(repo)
    assert e.value.code == 2 and "unknown keys: extra" in str(e.value)


# --- rows 6 and 7, from the committed tables ----------------------------------

def test_fleet_row_reads_the_committed_table():
    row = readme.fleet_row("Fleet")
    assert row["headline"] == [
        # 256: 4,096 / 16, the table's N column (docs/blog.md's "256 times the pods")
        "**14.1 → 4,251.9 µs**: per decision at 16 and 4,096 ready pods (256× the pods), every pod scored "
        "(least-request) (n = 10 per size)",
        # 16.8: 4,251.9 / 253.7, against every pod scored (least-request) at the same size
        "**253.7 µs**: at 4,096 ready pods on the default path (K=64), 16.8× less than every pod scored "
        "(n = 10)",
    ]
    assert row["aibrix"] == "`1d3b1b005a06` with `bench/fleet-sizes.patch`"
    assert row["hardware"].startswith("Apple M4, 10 CPUs, 16 GiB, macOS 27.2.1; upstream's in-process Go benchmarks")
    # 512: the default path's slowest size, read from the table
    # "nearly flat" is checked on least-request's default path only (load-balance's
    # default path above 64 pods is not measured), and the finding says so
    # 1.18 and 1.21: 301.80× and 310.46× (the table's growth at 4,096 pods) over the pods' 256×
    assert row["finding"] == ("Scoring all pods: time grew 1.18× and 1.21× the pods' growth (least-request, "
                              "load-balance); the default least-request path is nearly flat above 512")


def test_fleet_row_refuses_a_default_path_that_is_not_flat(tmp_path):
    repo = fake_repo(tmp_path)
    p = repo / readme.FLEET_TABLE
    p.write_text(p.read_text().replace("| 4096 | 253.7 ± 2% | 18.00×", "| 4096 | 353.7 ± 2% | 25.10×"))
    with pytest.raises(Stop) as e:
        readme.fleet_row("Fleet", repo)
    assert "nearly flat" in str(e.value)


def test_fleet_finding_prints_the_measured_growth(tmp_path):
    """The finding gives the time's growth over the pods' as measured: no 'in proportion'
    for growth that is not."""
    repo = fake_repo(tmp_path)
    p = repo / readme.FLEET_TABLE
    p.write_text(p.read_text().replace("| 2,585.2 ± 2% | 310.46× |", "| 2,585.2 ± 2% | 384.00× |"))
    finding = readme.fleet_row("Fleet", repo)["finding"]
    assert "time grew 1.18× and 1.50× the pods' growth" in finding and "proportion" not in finding


def test_table_section_parses_a_section():
    text = (REPO / readme.FLEET_TABLE).read_text()
    rows = readme.table_section(text, "full, load-balance")
    assert rows[4096][0] == "2,585.2 ± 2%"
    with pytest.raises(Stop):
        readme.table_section(text, "no such section")


def test_optimisation_row_reads_the_committed_tables():
    row = readme.optimisation_row("Opt")
    assert row["headline"] == [
        "**-5.36% to -5.22%** time, **-6.48% to -6.31%** bytes per scrape at GOMAXPROCS 1, 2, 4 "
        "(p = 0.000, n = 10 each)",
        "**2 of 2 states valid, 0 differences**: the gateway's export of engine histograms, base vs head "
        "(1 session)",
    ]
    assert row["files"] == list(readme.OPTIMISATION)
    assert "parse bucket bounds twice per export, not four times" in row["finding"]
    assert row["aibrix"] == ("`5303a54b2313` (base) against the head: `4d8f5a264249` (scrape) and `f93b23110d03` "
                             "(export), two commits with the same tree (`WORKLOG.md`, 2026-12-12)")
    assert row["hardware"].startswith("GCP n2-standard-8 (Intel Ice Lake, 4 CPUs online, 1 thread per core: "
                                      "SMT off, 31.4 GiB)")


def test_optimisation_row_refuses_evidence_that_does_not_pass(tmp_path):
    repo = fake_repo(tmp_path)
    p = repo / readme.OPTIMISATION.export
    p.write_text(p.read_text().replace("no difference in either: yes.", "no difference in either: no."))
    with pytest.raises(Stop) as e:
        readme.optimisation_row("Opt", repo)
    assert e.value.code == 2 and "does not pass" in str(e.value)


def test_optimisation_row_counts_only_valid_states(tmp_path):
    """The count of valid states comes from the state rows, not their number."""
    repo = fake_repo(tmp_path)
    p = repo / readme.OPTIMISATION.export
    p.write_text(p.read_text().replace("| S1 | yes | 0 | none |", "| S1 | no | 2 | none |"))
    row = readme.optimisation_row("Opt", repo)
    assert row["headline"][1].startswith("**1 of 2 states valid, 2 differences**")


def test_changes_item_gives_ranges_and_differing_p_and_n():
    time = [(1, "-1.00%", "0.000", "10"), (2, "-2.50%", "0.000", "10")]
    size = [(1, "-3.00%", "0.000", "10"), (2, "-3.00%", "0.000", "10")]
    assert readme.changes_item(time, size) == (
        "**-2.50% to -1.00%** time, **-3.00%** bytes per scrape at GOMAXPROCS 1, 2 "
        "(p = 0.000, n = 10 each)")
    size = [(1, "-3.00%", "0.002", "9"), (2, "-3.00%", "0.000", "10")]
    assert "(p = 0.000 to 0.002, n = 9 to 10 each)" in readme.changes_item(time, size)
    size = [(1, "~", "0.200", "10"), (2, "~", "0.300", "10")]
    assert readme.changes_item(time, size) == (
        "**-2.50% to -1.00%** time at GOMAXPROCS 1, 2; no significant change in bytes at GOMAXPROCS 1, 2 "
        "(per scrape; p = 0.000 to 0.300, n = 10 each)")
    with pytest.raises(Stop):
        readme.changes_item(time, [(1, "-3.00%", "0.000", "10"), (4, "-3.00%", "0.000", "10")])


def test_optimisation_row_reads_only_through_its_one_constant(tmp_path, monkeypatch):
    """Row 7's files are named in readme.OPTIMISATION alone: pointed at copies under
    other names (as a new measurement would be), with the old files gone, the row
    reads exactly those and links them."""
    repo = fake_repo(tmp_path)
    before = readme.optimisation_row("Opt", repo)
    moved = readme.OptimisationSources(compare="results/scrape/prX/compare.txt",
                                       table="results/scrape/prX/table.md",
                                       export="results/gateway-export/prX/table.md")
    for old, new in zip(readme.OPTIMISATION, moved):
        (repo / new).parent.mkdir(parents=True, exist_ok=True)
        (repo / old).rename(repo / new)
    monkeypatch.setattr(readme, "OPTIMISATION", moved)
    read = []
    real_read = readme._read
    monkeypatch.setattr(readme, "_read", lambda r, name: read.append(name) or real_read(r, name))
    row = readme.optimisation_row("Opt", repo)
    assert sorted(read) == sorted(moved)
    assert row["files"] == list(moved)
    # the same row as from the files under their old names, whatever measurement they hold
    assert {k: row[k] for k in row if k != "files"} == {k: before[k] for k in before if k != "files"}


def test_optimisation_row_keeps_to_the_limits_with_ranges_of_p_and_n(tmp_path):
    """A new measurement whose p and n differ between lines prints them as ranges;
    the headline cell still keeps to HEADLINE_MAX."""
    repo = fake_repo(tmp_path)
    p = repo / readme.OPTIMISATION.compare
    p.write_text(p.read_text().replace("-5.22% (p=0.000 n=10)", "-5.22% (p=0.002 n=8)"))
    row = readme.optimisation_row("Opt", repo)
    assert "(p = 0.000 to 0.002, n = 8 to 10 each)" in row["headline"][0]
    assert over_limits([row]) == []


def test_optimisation_row_reads_the_engines_and_sessions_from_the_export(tmp_path):
    """'two vLLM CPU engines' and '1 session' come from the export table."""
    row = readme.optimisation_row("Opt")
    assert "with two vLLM CPU engines" in row["hardware"] and row["headline"][1].endswith("(1 session)")
    repo = fake_repo(tmp_path)
    p = repo / readme.OPTIMISATION.export
    p.write_text(p.read_text().replace(", vllm-smollm2-6fc94bf85b-qb6f9 235", "")
                 .replace(", vllm-smollm2-6fc94bf85b-qb6f9 241", "")
                 .replace(", vllm-smollm2-6fc94bf85b-qb6f9 0", "")
                 .replace(", vllm-smollm2-6fc94bf85b-qb6f9 36", ""))
    row = readme.optimisation_row("Opt", repo)
    assert "with one vLLM CPU engine (" in row["hardware"]


def test_optimisation_row_refuses_readings_of_different_pods(tmp_path):
    repo = fake_repo(tmp_path)
    p = repo / readme.OPTIMISATION.export
    p.write_text(p.read_text().replace("| vllm-smollm2-6fc94bf85b-5q9v8 235, vllm-smollm2-6fc94bf85b-qb6f9 235 |",
                                       "| vllm-smollm2-6fc94bf85b-5q9v8 235 |", 1))
    with pytest.raises(Stop) as e:
        readme.optimisation_row("Opt", repo)
    assert "the same engine pods" in str(e.value)


def test_optimisation_row_says_smt_off_only_for_one_thread_per_core(tmp_path):
    repo = fake_repo(tmp_path)
    p = repo / readme.OPTIMISATION.table
    p.write_text(p.read_text().replace("1 thread(s) per core", "2 thread(s) per core"))
    with pytest.raises(Stop) as e:
        readme.optimisation_row("Opt", repo)
    assert e.value.code == 2 and "SMT off" in str(e.value)


def test_optimisation_row_refuses_an_increase(tmp_path):
    repo = fake_repo(tmp_path)
    p = repo / readme.OPTIMISATION.compare
    p.write_text(p.read_text().replace("-5.22% (p=0.000", "+5.22% (p=0.000"))
    with pytest.raises(Stop) as e:
        readme.optimisation_row("Opt", repo)
    assert "not every significant sec/op change is a decrease" in str(e.value)


# The -4 rows of pr12's comparison: time, then bytes, then allocations.
TIME_4 = "PodMetricsScrape-4   1.755m ± 1%   1.662m ± 1%  -5.29% (p=0.000 n=10)"
BYTES_4 = "PodMetricsScrape-4   617.9Ki ± 0%   578.9Ki ± 0%  -6.31% (p=0.000 n=10)"
ALLOCS_4 = "PodMetricsScrape-4   13.53k ± 0%   13.27k ± 0%  -1.91% (p=0.000 n=10)"


def edit_compare(tmp_path, *replacements) -> Path:
    repo = fake_repo(tmp_path)
    p = repo / readme.OPTIMISATION.compare
    text = p.read_text()
    for old, new in replacements:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    p.write_text(text)
    return repo


def test_a_row_without_a_significant_change_is_read_and_named(tmp_path):
    """benchstat prints '~ (p=… n=…)' for a row without a significant change: it is read,
    named as such, and not counted in the range of decreases."""
    repo = edit_compare(tmp_path, (BYTES_4, BYTES_4.replace("-6.31% (p=0.000", "~ (p=0.143")))
    assert readme.compare_changes((repo / readme.OPTIMISATION.compare).read_text())["B/op"][2] == \
        (4, "~", "0.143", "10")
    row = readme.optimisation_row("Opt", repo)
    assert row["headline"][0] == ("**-5.36% to -5.22%** time at GOMAXPROCS 1, 2, 4; **-6.48% to -6.41%** bytes at "
                                  "GOMAXPROCS 1, 2, no significant change at 4 (per scrape; p = 0.000 to 0.143, "
                                  "n = 10 each)")



def test_a_row_with_a_footnote_mark_is_read():
    """benchstat may put a footnote mark after a row ("~ (p=1.000 n=10) ¹"), as in
    results/scrape/pr11/m1-compare.txt; the row is read, not refused."""
    rows = readme.compare_changes((REPO / "results/scrape/pr11/m1-compare.txt").read_text())
    assert rows["allocs/op"] == [(1, "~", "1.000", "10"), (2, "~", "1.000", "10"), (4, "~", "1.000", "10")]
    assert readme.COMPARE_LINE.match("PodMetricsScrape-2   13.33k ± 0%   13.33k ± 0%       ~ (p=1.000 n=10) ¹")
    assert not readme.COMPARE_LINE.match("PodMetricsScrape-2   13.33k ± 0%   13.33k ± 0%       ~ (p=1.000 n=10) x")
def test_a_time_row_without_a_significant_change_stops(tmp_path):
    """'Makes a scrape cheaper' needs every time row to be a significant decrease; a GOMAXPROCS
    whose time and bytes are both '~' does not drop out of the row unnoticed."""
    repo = edit_compare(tmp_path, (TIME_4, TIME_4.replace("-5.29% (p=0.000", "~ (p=0.143")),
                        (BYTES_4, BYTES_4.replace("-6.31% (p=0.000", "~ (p=0.481")))
    with pytest.raises(Stop) as e:
        readme.optimisation_row("Opt", repo)
    assert e.value.code == 2 and "no significant change in sec/op at GOMAXPROCS [4]" in str(e.value)


def test_a_gomaxprocs_missing_from_one_unit_stops(tmp_path):
    repo = edit_compare(tmp_path, (ALLOCS_4 + "\n", ""))
    with pytest.raises(Stop) as e:
        readme.optimisation_row("Opt", repo)
    assert e.value.code == 2 and "not compared at the same GOMAXPROCS" in str(e.value)


def test_a_gomaxprocs_compared_twice_in_every_unit_stops(tmp_path):
    """Each unit at the same GOMAXPROCS, once each: a GOMAXPROCS repeated in every unit stops too."""
    repo = edit_compare(tmp_path, *((row, row + "\n" + row) for row in (TIME_4, BYTES_4, ALLOCS_4)))
    with pytest.raises(Stop) as e:
        readme.optimisation_row("Opt", repo)
    assert e.value.code == 2 and "once each" in str(e.value) and "[1, 2, 4, 4]" in str(e.value)


def test_a_benchmark_row_that_does_not_read_stops(tmp_path):
    repo = edit_compare(tmp_path, (TIME_4, TIME_4.replace(" (p=0.000 n=10)", "")))
    with pytest.raises(Stop) as e:
        readme.optimisation_row("Opt", repo)
    assert e.value.code == 2 and "does not read as" in str(e.value)


@pytest.mark.parametrize("image", ["5303a54b", "f93b2311"])
def test_optimisation_row_refuses_images_unlike_the_commits(tmp_path, image):
    """The base's image is the scrape's base; the head's is the commit SAME_TREE gives, no other."""
    repo = fake_repo(tmp_path)
    p = repo / readme.OPTIMISATION.export
    assert p.read_text().count(f"gateway-plugins:{image}") == 1
    p.write_text(p.read_text().replace(f"gateway-plugins:{image}", "gateway-plugins:00000000"))
    with pytest.raises(Stop) as e:
        readme.optimisation_row("Opt", repo)
    assert e.value.code == 2 and "its images are not the commits" in str(e.value)


def test_optimisation_row_refuses_two_heads_without_a_stated_same_tree(monkeypatch):
    monkeypatch.setattr(readme, "SAME_TREE", {})
    with pytest.raises(Stop) as e:
        readme.optimisation_row("Opt")
    assert e.value.code == 2 and "SAME_TREE" in str(e.value)


def test_optimisation_row_with_one_head_names_it_once(tmp_path):
    """The scrape and the export at one commit: no word on trees."""
    repo = fake_repo(tmp_path)
    p = repo / readme.OPTIMISATION.export
    (scraped, same), = readme.SAME_TREE.items()
    p.write_text(p.read_text().replace(same.export_head, scraped))
    assert readme.optimisation_row("Opt", repo)["aibrix"] == "`5303a54b2313` (base) against `4d8f5a264249` (head)"


def test_same_tree_is_what_the_worklog_says():
    """The entry a pair of SAME_TREE names as its source says that the two commits have one tree."""
    log = (REPO / "WORKLOG.md").read_text(encoding="utf-8")
    for scraped, same in readme.SAME_TREE.items():
        heading = f"\n## {same.date} — {same.entry}\n"
        assert log.count(heading) == 1
        entry = log.split(heading)[1].split("\n## ")[0]
        a, b = scraped[:8], same.export_head[:8]
        assert f"`{b}`" in entry and f"with the tree of `{a}` (`git diff {a} {b}` lists no file)" in entry


# --- writing and checking the README -----------------------------------------

def test_write_then_check(tmp_path):
    repo = fake_repo(tmp_path)
    path = tmp_path / "README.md"
    path.write_text(readme_text())
    assert not readme.check_readme(path, repo)
    readme.write_readme(path, repo)
    text = path.read_text()
    assert readme.check_readme(path, repo)
    assert text.startswith("# x\n\n## Results\n\nbefore\n\n" + readme.START + "\n")
    assert text.endswith(readme.END + "\n\nafter\n")
    assert "old block" not in text
    readme.write_readme(path, repo)
    assert path.read_text() == text  # stable
    # the check is exact: leftover text after the table, or a blank line less, fails it
    head, _, tail = text.partition(readme.END)
    path.write_text(head + "a leftover line\n" + readme.END + tail)
    assert not readme.check_readme(path, repo)
    path.write_text(text.replace(readme.START + "\n", readme.START, 1))
    assert not readme.check_readme(path, repo)
    path.write_text(text)
    # a changed summary makes the README stale
    (repo / "results" / "restart" / "summary.json").write_text(
        common.summary_json(sample("restart", headline=headline("restart", 0, value=2))))
    assert not readme.check_readme(path, repo)


@pytest.mark.parametrize("text", [
    "no markers\n",
    "{start}\n{end}\n{start}\n",
    "{end}\n{start}\n",
    "{start}\nonly the start\n",
])
def test_bad_markers_stop(tmp_path, text):
    repo = fake_repo(tmp_path)
    path = tmp_path / "README.md"
    path.write_text(text.format(start=readme.START, end=readme.END))
    before = path.read_text()
    for call in (readme.write_readme, readme.check_readme):
        with pytest.raises(Stop) as e:
            call(path, repo)
        assert e.value.code == 2
    assert path.read_text() == before
