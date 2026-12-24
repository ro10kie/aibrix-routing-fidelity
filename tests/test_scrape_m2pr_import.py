"""Tests of the import of M2 of a pull request (harness/scrapeimport.py:
read_m2_pull_request, check_meta_m2pr, check_m2pr_records, fork_patterns;
docs/design.md 5.24, R4-H) on synthetic archives, as the machine packs them
by the interfaces of task 7: BUNDLE with the m2 lines, `frames:`, `m2
encoding: plain` and the pull request's lines with `variant:`; STATUS with
the pull request, base, variant and head; one run directory
`m2-scale-<base8>` with M2's files, its meta.txt with the three commits'
lines and its raw.jsonl of rfPRResult records. No Go is called."""

import hashlib
import re
import shutil
from pathlib import Path

import pytest

from harness import scrapeimport as si
from harness import scrapeloop as sl
from tests.test_scrapeimport import (SCRIPTS_M2, STAMP, FakeTools, _edit, _git, build_stage, laptop_identity,  # noqa: F401
                                     pack, repo, write_sums)
from tests.test_scrapeloop_pr import BASE, HEAD, VARIANT, pr_records

NAME = "pr41"
URL = "https://github.com/fork-owner/aibrix.git"
RUN = f"m2-scale-{BASE[:8]}"
ARCHIVE = f"rf-scrape-m2-payload-load-{STAMP}.tar.gz"
COMMITS = {"base": BASE, "variant": VARIANT, "head": HEAD}
FILES_M2PR = {
    **SCRIPTS_M2,
    "bench/scrape/fakeengine/main.go": "package main\n",
    "bench/scrape/fakeengine/main_test.go": "package main\n",
    si.M2PR_PAYLOAD: "vllm:num_requests_running 1\n",
    si.M2PR_FRAMES: "xz frames\n",
}


def m2pr_meta(harness: str, source: str = si.HEAD_SOURCE) -> str:
    """meta.txt as bench/scrape/run-scrape-loop.sh writes it in pull-request
    mode (the spec of task 7), for 2 rounds."""
    return "\n".join([
        "measurement: M2 of a pull request, docs/design.md 5.24 R4-H and 5.17",
        f"aibrix base: {BASE}, {si.UPSTREAM_SOURCE}",
        f"aibrix variant: {VARIANT}, {source}",
        f"aibrix head: {HEAD}, {source}",
        f"added: pkg/cache/zz_rf_scrape_loop_test.go (sha256 {'1' * 64}), rf-fake-engine/main.go (sha256 "
        f"{'2' * 64}), rf-fake-engine/main_test.go (sha256 {'3' * 64})",
        f"harness: {harness}",
        f"payload: {si.M2PR_PAYLOAD}, 56615 bytes, 638 lines, sha256 {'9' * 64}",
        f"frames: {si.M2PR_FRAMES}, 100000 bytes (xz, sha256 {'4' * 64}), 1200 lines decompressed (sha256 {'5' * 64})",
        "workloads: idle: one captured response; replay: the load phase; completing: A, B, the families changed: "
        "vllm:e2e_request_latency_seconds",
        "go: go version go1.22.6 linux/amd64; GOTOOLCHAIN=go1.22.6, GOFLAGS=-modcacherw, CGO_ENABLED=0, -trimpath",
        f"binary base: {BASE[:8]} go1.22.6, sha256 {'6' * 64}",
        f"binary variant: {VARIANT[:8]} go1.22.6, sha256 {'7' * 64}",
        f"binary head: {HEAD[:8]} go1.22.6, sha256 {'8' * 64}",
        f"fake engine: go1.22.6, sha256 {'a' * 64}",
        "machine: Intel(R) Xeon(R) CPU @ 2.60GHz, 4 CPUs online, 1 thread(s) per core, 31 GiB",
        "os: Debian GNU/Linux 12 (bookworm)",
        "kernel: Linux 6.1.0-57-cloud-amd64 x86_64",
        "gce: n2-standard-8, us-central1-a, cpu platform Intel Ice Lake, image debian-cloud/debian-12-bookworm-v20261201",
        "unset variables: none",
        "served: the payload on 1000 ports, one per pod",
        "engine encoding: plain (M2_ENGINE_ENCODING; amendment E5)",
        "pinning: the test on CPUs 2-3",
        "settings: intervals 50 1000 ms (AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS, asserted by the test), 10 workers, "
        "queue 100, fetch timeout 5 s (asserted by the test); pods 100 500 1000; GOMAXPROCS 2; warm-up 5s, but at 1000 ms 30s with 500 pods and 60s with 1000 pods (R4-M (b)); window 15s; "
        "rounds 2; order: rounds outermost, then interval, then workload, then pods, then the commits",
        "sampling: every pod's KV-cache usage record",
        "cpu: getrusage(RUSAGE_SELF) of the test process",
        "scrapes: completed = responses less fetch failures",
        "engine cpu: getrusage of the fake engine's process",
        "other load: /proc/stat busy and steal ticks",
        "clock ticks: 100 a second (getconf CLK_TCK)",
        "allocations: runtime.MemStats TotalAlloc and Mallocs of the test process over the window, read just outside "
        "the CPU readings; for a scrape: over the completed scrapes",
        "heap: after the window's last reading, runtime.GC() then runtime.MemStats HeapAlloc and HeapInuse; outside "
        "the CPU window",
        "idle: ok",
        "round 1 interval 50 workload idle pods 100 base: 12:00:00Z, load 0.10 0.20 0.30",
        "done: 2026-12-24T12:30:00Z",
    ]) + "\n"


@pytest.fixture
def repo_m2pr(repo):
    """The bundle's files of M2 of a pull request, committed."""
    path, _ = repo
    for name, text in FILES_M2PR.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text)
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "m2pr bundle files")
    return path, _git(path, "rev-parse", "HEAD")


def build_m2pr_stage(root, repo_path, commit, url=URL, ref="", source=si.HEAD_SOURCE):
    stage = build_stage(root, commit, repo_path)
    for name in si.expected_runs(""):
        shutil.rmtree(stage / name)
    (stage / "STATUS").write_text("\n".join([
        "status: ok", "measurement: m2", f"payload: {si.M2PR_PAYLOAD}", f"pull request: {NAME}", f"base: {BASE}",
        f"variant: {VARIANT}", f"head: {HEAD}", "step: done", "exit: 0 (done)", f"bundle commit: {commit}",
        "started: 2026-12-24T12:00:00Z  ended: 2026-12-24T14:00:00Z", "privacy: ok", "console privacy: ok",
        f"archive: {ARCHIVE}"]) + "\n")
    (stage / "bundle" / "BUNDLE").write_text(
        f"bundle: rf-scrape\nrepository commit: {commit}\nmeasurements: m2\npayload: {si.M2PR_PAYLOAD}\n"
        f"frames: {si.M2PR_FRAMES}\nm2 encoding: plain\npull request: {NAME}\nbase: {BASE}\nvariant: {VARIANT}\n"
        f"head: {HEAD}\nhead url: {url}\n" + (f"head ref: {ref}\n" if ref else ""))
    files = ["bench/vm/bootstrap.sh", "bench/vm/common.sh", *FILES_M2PR]
    (stage / "bundle" / "SHA256SUMS").write_text("".join(
        f"{hashlib.sha256((repo_path / f).read_bytes()).hexdigest()}  {f}\n" for f in files))
    run = stage / RUN
    run.mkdir()
    (run / "meta.txt").write_text(m2pr_meta(commit, source))
    (run / "raw.jsonl").write_text("".join(sl.json.dumps(r) + "\n" for r in pr_records()))
    (run / "startup-log.txt").write_text("klog of the first case\n")
    (run / "engine-log.txt").write_text("")
    (run / "lscpu.txt").write_text("Architecture: x86_64\n")
    return stage


def make_m2pr_archive(tmp_path, repo, mutate=None, **kw):
    path, commit = repo
    stage = build_m2pr_stage(tmp_path / "machine", path, commit, **kw)
    if mutate:
        mutate(stage)
    write_sums(stage)
    return pack(stage, tmp_path / ARCHIVE)


def do_import(repo, archive, tools=None):
    path, _ = repo
    si.import_archive(archive, path, path / "results" / "scrape", path.parent / "aibrix", run=tools or FakeTools())


def tree(repo) -> list[str]:
    results = repo[0] / "results" / "scrape"
    return sorted(p.relative_to(results).as_posix() for p in results.rglob("*")) if results.exists() else []


PLACED = sorted([NAME, f"{NAME}/{RUN}"] + [f"{NAME}/{RUN}/{f}" for f in si.RUN_FILES_M2 | {"table.md"}])


# --- A complete archive -------------------------------------------------------------

def test_m2_of_a_pull_request_is_imported_and_placed_under_its_name(tmp_path, repo_m2pr, capsys):
    tools = FakeTools()
    do_import(repo_m2pr, make_m2pr_archive(tmp_path, repo_m2pr), tools)
    assert tree(repo_m2pr) == PLACED
    assert tools.calls == []  # no Go, pprof or benchstat
    run = repo_m2pr[0] / "results" / "scrape" / NAME / RUN
    text = (run / "table.md").read_text()
    assert text.startswith(f"# M2 of a pull request: the metric refresh loop at its base, variant and head ({RUN})\n")
    assert [x for x in text.splitlines() if x.startswith("## ")] == [
        f"## Interval {iv} ms, workload {wl}" for iv in (50, 1000) for wl in ("idle", "replay", "completing")]
    assert f"- aibrix variant: {VARIANT}, {si.HEAD_SOURCE}" in text
    # The table of the placed directory, made again, is the same bytes.
    copy = tmp_path / "copy" / RUN
    shutil.copytree(run, copy)
    assert sl.table(copy).read_text() == text
    # The fork's URL and its owner are in no placed file, nor in the output.
    for p in (repo_m2pr[0] / "results").rglob("*"):
        if p.is_file():
            assert b"fork-owner" not in p.read_bytes(), p
    out = capsys.readouterr().out
    assert "fork-owner" not in out
    assert f"M2 of pull request {NAME}: base {BASE}, variant {VARIANT}, head {HEAD}" in out
    assert f"runs {RUN}" in out


def test_expected_runs_of_m2_of_a_pull_request_is_one_directory_by_the_base():
    pr = {"name": NAME, **COMMITS, "head_source": si.HEAD_SOURCE}
    assert si.expected_runs(si.M2PR_PAYLOAD, "m2", pr) == {RUN: BASE}
    # A pull request's M1 is what it was.
    assert si.expected_runs("", "m1", {"base": BASE, "head": HEAD}) == {f"m1-{BASE[:8]}": BASE, f"m1-{HEAD[:8]}": HEAD}


def test_an_upstream_head_url_is_refused_and_has_no_fork_patterns(tmp_path, repo_m2pr):
    # The variant and the head come from a fork: the variant is fetched by its hash, and both
    # meta.txt lines name the fork (the maker's and the machine's rule).
    ref = "refs/pull/3993/head"
    source = f"fetched from {si.UPSTREAM_URL} as {ref} (depth 1), exported with git archive"
    with pytest.raises(si.Stop, match="takes its head url from a fork, not from upstream"):
        do_import(repo_m2pr, make_m2pr_archive(tmp_path, repo_m2pr, url=si.UPSTREAM_URL, ref=ref, source=source))
    assert not (repo_m2pr[0] / "results" / "scrape" / NAME).exists()
    assert si.fork_patterns({"head url": [si.UPSTREAM_URL]}) == []
    names = [n for n, _ in si.fork_patterns({"head url": [URL]})]
    assert names == ["the head url", "the head url's owner"]


# --- Refusals -----------------------------------------------------------------------

def _lines(path, change):
    def mutate(stage):
        p = stage / path
        p.write_text("\n".join(change(p.read_text().splitlines())) + "\n")
    return mutate


def _both(old, new):
    def mutate(stage):
        _edit("bundle/BUNDLE", old, new)(stage)
        _edit("STATUS", old, new)(stage)
    return mutate


def _records(change):
    def mutate(stage):
        records = [sl.json.loads(x) for x in (stage / RUN / "raw.jsonl").read_text().splitlines()]
        (stage / RUN / "raw.jsonl").write_text("".join(sl.json.dumps(r) + "\n" for r in change(records)))
    return mutate


OTHER = "7" * 40


@pytest.mark.parametrize("mutate,match", [
    (_edit("STATUS", f"variant: {VARIANT}", f"variant: {OTHER}"), re.escape(f"STATUS: variant ['{OTHER}'], BUNDLE says")),
    (_edit("STATUS", f"variant: {VARIANT}\n", ""), "STATUS: variant None, BUNDLE says"),
    (_edit("bundle/BUNDLE", f"variant: {VARIANT}\nhead: {HEAD}\n", f"head: {HEAD}\nvariant: {VARIANT}\n"),
     re.escape("needs each of ['pull request', 'base', 'variant', 'head', 'head url'] once, in this order")),
    (_edit("bundle/BUNDLE", f"head url: {URL}\n", ""), "head url x0"),
    (_both(f"variant: {VARIANT}", f"variant: {BASE[:8]}{'0' * 32}"), "do not differ in their first 8 characters"),
    (_both(f"variant: {VARIANT}", "variant: 1111"), "BUNDLE: variant '1111' is not a 40-character"),
    (_both(f"pull request: {NAME}", "pull request: 41"), "BUNDLE: pull request '41', expected pr<number>"),
    (_edit("bundle/BUNDLE", f"head url: {URL}", "head url: https://github.com/a/b?x=1"), "head url is not"),
    (_edit("bundle/BUNDLE", f"head url: {URL}\n", f"head url: {URL}\nhead ref: refs/../x\n"), "head ref is not"),
    (_edit("bundle/BUNDLE", f"frames: {si.M2PR_FRAMES}", "frames: bench/testdata/x.jsonl.xz"),
     f"needs frames '{si.M2PR_FRAMES}'"),
    (_edit("bundle/BUNDLE", "m2 encoding: plain\n", ""), "needs m2 encoding 'plain'; it has None"),
    (_both(f"payload: {si.M2PR_PAYLOAD}", "payload: none"), f"needs payload '{si.M2PR_PAYLOAD}'"),
    (lambda s: [_edit("bundle/BUNDLE", "measurements: m2", "measurements: m1")(s),
                _edit("STATUS", "measurement: m2", "measurement: m1")(s)], "needs measurements 'm2'; it has \\['m1'\\]"),
    (_edit("bundle/BUNDLE", f"head url: {URL}\n", f"head url: {URL}\nsecond benchmark: pkg/cache/x_test.go BenchmarkX\n"),
     "a second benchmark line in M2 of a pull request"),
    (_lines(f"{RUN}/meta.txt", lambda ls: [x.replace(si.HEAD_SOURCE, si.UPSTREAM_SOURCE) if x.startswith("aibrix variant")
                                           else x for x in ls]), "meta.txt: aibrix variant"),
    (_lines(f"{RUN}/meta.txt", lambda ls: [x.replace(si.UPSTREAM_SOURCE, si.HEAD_SOURCE) if x.startswith("aibrix base")
                                           else x for x in ls]), "meta.txt: aibrix base"),
    (_lines(f"{RUN}/meta.txt", lambda ls: [x.replace(HEAD[:8], BASE[:8]) if x.startswith("binary head") else x for x in ls]),
     "meta.txt: binary head"),
    (_lines(f"{RUN}/meta.txt", lambda ls: [x for x in ls if not x.startswith("heap: ")]),
     "meta.txt: 'heap' appears 0 times, expected once"),
    (_lines(f"{RUN}/meta.txt", lambda ls: ls + [ls[1]]), "meta.txt: 'aibrix base' appears 2 times"),
    (_lines(f"{RUN}/meta.txt", lambda ls: ["measurement: M2, docs/design.md 5.17"] + ls[1:]), "meta.txt: measurement"),
    (_lines(f"{RUN}/meta.txt", lambda ls: [x.replace(si.M2PR_FRAMES, "frames.jsonl.xz") for x in ls]), "meta.txt: frames"),
    (_lines(f"{RUN}/meta.txt", lambda ls: [x.replace(si.M2PR_PAYLOAD, "payload.txt") for x in ls]), "meta.txt: payload"),
    (_lines(f"{RUN}/meta.txt", lambda ls: [x.replace("linux/amd64", "darwin/arm64") for x in ls]), "meta.txt: go"),
    (_lines(f"{RUN}/meta.txt", lambda ls: [f"fake engine: go1.23.0, sha256 {'a' * 64}" if x.startswith("fake engine")
                                           else x for x in ls]), "meta.txt: fake engine"),
    (_lines(f"{RUN}/meta.txt", lambda ls: [x.replace("engine encoding: plain", "engine encoding: gzip") for x in ls]),
     "engine encoding \\['gzip'\\], expected \\['plain'\\]"),
    (_records(lambda rs: [dict(r, commit=OTHER) if r["role"] == "variant" else r for r in rs]),
     f"{RUN}/raw.jsonl: the roles' commits are"),
    (_records(lambda rs: [{k: v for k, v in r.items() if k != "role"} if i == 4 else r for i, r in enumerate(rs)]),
     f"{RUN}/raw.jsonl: line 5: missing role"),
    (_records(lambda rs: [r for r in rs if r["role"] != "head"]), f"{RUN}/raw.jsonl: the records have the roles"),
    (lambda s: (s / RUN / "startup-log.txt").write_text(f"cloning {URL}\n"), f"{RUN}/startup-log.txt:1: the head url"),
    (lambda s: (s / RUN / "engine-log.txt").write_text("hello Fork-Owner\n"), f"{RUN}/engine-log.txt:1: the head url's owner"),
    (lambda s: (s / RUN).rename(s / "m2-20865462-payload-load"), "directories"),
    (lambda s: (s / RUN / "notes.txt").write_text("x\n"), f"{RUN}: missing \\[\\], extra \\['notes.txt'\\]"),
])
def test_a_wrong_archive_of_m2_of_a_pull_request_places_nothing(tmp_path, repo_m2pr, mutate, match):
    with pytest.raises(si.Stop, match=match) as e:
        do_import(repo_m2pr, make_m2pr_archive(tmp_path, repo_m2pr, mutate))
    assert e.value.code == 2
    assert tree(repo_m2pr) == []


def test_a_refused_url_is_not_printed(tmp_path, repo_m2pr, capsys):
    mutate = _edit("bundle/BUNDLE", f"head url: {URL}", "head url: https://github.com/fork-owner/a?token=x")
    with pytest.raises(si.Stop) as e:
        do_import(repo_m2pr, make_m2pr_archive(tmp_path, repo_m2pr, mutate))
    assert "fork-owner" not in str(e.value) and "fork-owner" not in capsys.readouterr().out


def test_a_frames_line_needs_m2_of_a_pull_request():
    for bundle in ({"measurements": ["m2"], "frames": [si.M2PR_FRAMES]},
                   {"measurements": ["m1"], "payload": ["none"], "frames": [si.M2PR_FRAMES], "pull request": ["pr1"],
                    "base": [BASE], "head": [HEAD], "head url": [URL]}):
        with pytest.raises(si.Stop, match="a frames line without an M2 pull request") as e:
            si.read_pull_request(bundle, {})
        assert e.value.code == 2


def test_a_variant_line_in_status_alone_is_refused():
    with pytest.raises(si.Stop, match=re.escape("BUNDLE: M2 of a pull request needs each of")):
        si.read_pull_request({"measurements": ["m2"]}, {"variant": [VARIANT]})


# --- The texts are the machine's ------------------------------------------------------

def test_the_texts_are_the_runners_when_it_has_the_pull_request_mode():
    runner = (si.Path(__file__).resolve().parents[1] / "bench" / "scrape" / "run-scrape-loop.sh").read_text()
    if "M2_ROLES" not in runner:
        pytest.skip("bench/scrape/run-scrape-loop.sh has no pull-request mode yet")
    assert "M2 of a pull request, docs/design.md 5.24 R4-H and 5.17" in runner
    assert si.M2PR_MEASUREMENT.rstrip(",") in runner
    for key in ("allocations: ", "heap: ", "frames: ", "workloads: ", "fake engine: "):
        assert key in runner
    assert "m2-scale-" in runner
    for key in ("variant", "head"):
        assert f'echo "aibrix {key}: ${{commit_list[{1 if key == "variant" else 2}]}}, $VSOURCE"' in runner
    root = si.Path(__file__).resolve().parents[1]
    maker = (root / "bench" / "make-scrape-bundle.sh").read_text()
    assert f"M2PR_PAYLOAD={si.M2PR_PAYLOAD}\n" in maker and f"M2PR_FRAMES={si.M2PR_FRAMES}\n" in maker
    boot = (root / "bench" / "vm" / "bootstrap.sh").read_text()
    assert 'echo "variant: $PR_VARIANT"' in boot


# --- The warm-up of R4-M (b) -------------------------------------------------------

def _warmup(round_, interval, pods, value):
    """Sets warmup_s of the base's record of one case."""
    def mutate(stage):
        p = stage / RUN / "raw.jsonl"
        out = []
        for line in p.read_text().splitlines():
            r = sl.json.loads(line)
            if (r["round"], r["interval_ms"], r["pods"], r["role"]) == (round_, interval, pods, "base"):
                r["warmup_s"] = value
            out.append(sl.json.dumps(r))
        p.write_text("\n".join(out) + "\n")
    return mutate


def test_the_warm_up_rule_gives_each_case_its_warm_up():
    assert [si.m2pr_warmup_s(iv, n) for iv in (50, 1000) for n in (100, 500, 1000)] == [5, 5, 5, 5, 30, 60]
    runner = (Path(__file__).resolve().parents[1] / "bench" / "scrape" / "run-scrape-loop.sh").read_text()
    assert f'WARMUP_TEXT="{si.M2PR_WARMUP_RULE}"' in runner


@pytest.mark.parametrize("round_,interval,pods,value", [(1, 1000, 1000, 5.0), (2, 1000, 500, 60.0), (1, 50, 100, 30.0)])
def test_a_record_with_another_warm_up_than_the_rule_is_refused(tmp_path, repo_m2pr, round_, interval, pods, value):
    archive = make_m2pr_archive(tmp_path, repo_m2pr, mutate=_warmup(round_, interval, pods, value))
    with pytest.raises(si.Stop, match=f"{pods} pods, base: warm-up {value} s, the settings line gives"):
        do_import(repo_m2pr, archive)
    assert tree(repo_m2pr) == []


def test_a_run_whose_settings_line_states_no_rule_is_refused(tmp_path, repo_m2pr):
    archive = make_m2pr_archive(tmp_path, repo_m2pr, mutate=_edit(f"{RUN}/meta.txt", si.M2PR_WARMUP_RULE, "warm-up 5s"))
    with pytest.raises(si.Stop, match="states neither the warm-up rule"):
        do_import(repo_m2pr, archive)
    assert tree(repo_m2pr) == []


def test_a_smoke_may_state_one_warm_up_for_every_case(tmp_path, repo_m2pr):
    def smoke(stage):
        _edit(f"{RUN}/meta.txt", si.M2PR_WARMUP_RULE, "warm-up 1s")(stage)
        meta = stage / RUN / "meta.txt"
        meta.write_text(meta.read_text() + "smoke: yes, not a result\n")
        p = stage / RUN / "raw.jsonl"
        p.write_text("".join(sl.json.dumps({**sl.json.loads(ln), "warmup_s": 1.0}) + "\n"
                             for ln in p.read_text().splitlines()))
    do_import(repo_m2pr, make_m2pr_archive(tmp_path, repo_m2pr, mutate=smoke))
    assert tree(repo_m2pr) == PLACED
