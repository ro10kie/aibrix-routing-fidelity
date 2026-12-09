"""Tests of harness/scrapeimport.py on synthetic archives.

Nothing here needs Go: the go, pprof, benchstat and `git archive` calls go
through a fake (FakeTools), and the share step and the table of
harness/scrapebench.py are replaced by fakes too, so these tests check the
import's own steps. Real pprof, benchstat and shares are exercised by the
smoke on the laptop (docs/design.md 5.17; not a result)."""

import gzip
import hashlib
import io
import json
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from harness import scrapeimport as si
from harness import scrapeloop
from harness.pprofscrub import _put_varint
# The synthetic-profile encoder of the share tests (pyproject's pythonpath
# puts the repository root on sys.path).
from tests.test_scrapebench import M, WORKER, encode, stack

PIN, MAIN = si.PIN, si.MAIN
PAYLOAD = "bench/testdata/vllm-0.34-cpu-metrics/payload-load.txt"
SCRIPTS = {
    "bench/vm/bootstrap.sh": "#!/usr/bin/env bash\necho bootstrap\n",
    "bench/vm/common.sh": "rf_state() { :; }\n",
    "bench/run-scrape-bench.sh": "#!/usr/bin/env bash\necho m1\n",
}
STAMP = "20261209T120000Z"
BINARY_PATH = f"/opt/scrape-bench/runs/{STAMP}-m1/work/bin/cache-1d3b1b00.test"


def profile_with(*strings: str) -> bytes:
    """A gzipped profile that holds only a string table (field 6): enough for
    the scrub and the privacy scan, which read nothing else."""
    body = b"".join(_put_varint(6 << 3 | 2) + _put_varint(len(s.encode())) + s.encode() for s in strings)
    return gzip.compress(body)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "commit.gpgsign=false", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """A repository with the bundle's files committed; returns (path, commit)."""
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    _git(r, "config", "user.name", "Test Person")
    _git(r, "config", "user.email", "person@example.invalid")
    for path, text in SCRIPTS.items():
        (r / path).parent.mkdir(parents=True, exist_ok=True)
        (r / path).write_text(text)
    (r / PAYLOAD).parent.mkdir(parents=True)
    (r / PAYLOAD).write_text("vllm:num_requests_running 1\n")
    _git(r, "add", ".")
    _git(r, "commit", "-q", "-m", "bundle files")
    return r, _git(r, "rev-parse", "HEAD")


@pytest.fixture(autouse=True)
def laptop_identity(monkeypatch):
    """A fixed laptop user and host, so the scan does not depend on the
    machine the tests run on."""
    monkeypatch.setattr(si.getpass, "getuser", lambda: "planteduser")
    monkeypatch.setattr(si.socket, "gethostname", lambda: "plantedhost.example")


@pytest.fixture
def shares_fake(monkeypatch):
    """Replace scrapebench.write_shares and scrapebench.table. write_shares
    returns `code` and, like the real one, writes shares.json only for 0.
    (test_the_real_share_step_stops_the_import runs the real one.)"""
    state = {"code": 0, "tables": []}

    def write_shares(run: Path) -> int:
        (run / "shares-check.txt").write_text("ok cpu fake\n")
        if state["code"] == 0:
            (run / "shares.json").write_text(json.dumps({"cpu": {"focus_total": 3549}}))
        return state["code"]

    def table(dirs) -> str:
        state["tables"].append([Path(d).name for d in dirs])
        return "# M1 table (fake)\n" + "".join(f"- {Path(d).name}\n" for d in dirs)

    monkeypatch.setattr(si.scrapebench, "write_shares", write_shares)
    monkeypatch.setattr(si.scrapebench, "table", table)
    return state


LIST_OK = ("ROUTINE ======================== github.com/vllm-project/aibrix/pkg/metrics.GetHistogramValue "
           "in pkg/metrics/utils.go\n     10ms      20ms (flat, cum)  0.5% of Total\n")
FOCUS_OK = ("File: cache-1d3b1b00.test\nType: cpu\nDuration: 60s, Total samples = 35.49s (59%)\n"
            "Active filters:\n   focus=/pkg/cache\\.\\(\\*Store\\)\\.worker$\n"
            "Showing nodes accounting for 1s, 2% of 35.49s total\n")


class FakeTools:
    """Stands in for run_command: answers the commands the import runs and
    records each call with its working directory and environment."""

    def __init__(self, list_text=LIST_OK, focus_text=FOCUS_OK, list_stderr="", list_fails_with=""):
        self.list_text, self.focus_text, self.list_stderr = list_text, focus_text, list_stderr
        # If set, `-list` fails as pprof does (exit 1, this text on stderr).
        self.list_fails_with = list_fails_with
        self.calls = []

    def __call__(self, cmd, cwd=None, env=None):
        self.calls.append((cmd, cwd, env or {}))
        err = b""
        if cmd[:2] == ["git", "-C"] and cmd[3] == "rev-parse":
            out = cmd[-1].split("^")[0].encode()
        elif cmd[:2] == ["git", "-C"] and cmd[3] == "archive":
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w") as tar:
                data = b"package metrics\n"
                info = tarfile.TarInfo("pkg/metrics/utils.go")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            out = buf.getvalue()
        elif cmd == ["go", "version"]:
            go = "go1.27.5" if env["GOTOOLCHAIN"] == "local" else env["GOTOOLCHAIN"]
            out = f"go version {go} darwin/arm64\n".encode()
        elif cmd[:3] == ["go", "tool", "pprof"]:
            if "-list" in cmd and self.list_fails_with:
                # A real failing command through the real run_command, so that
                # its conversion of a failure into Stop(1) is what is tested.
                return si.run_command(["sh", "-c", 'echo "$0" >&2; exit 1', self.list_fails_with])
            if "-list" in cmd:
                out, err = self.list_text.encode(), self.list_stderr.encode()
            elif "-focus" in cmd:
                out = self.focus_text.encode()
            else:
                out = b"File: cache-1d3b1b00.test\nType: cpu\n"
        elif cmd[:2] == ["go", "run"] and cmd[2] == si.BENCHSTAT:
            out = ("benchstat (fake) " + " ".join(cmd[3:]) + "\n").encode()
        else:
            raise AssertionError(f"unexpected command {cmd}")
        return subprocess.CompletedProcess(cmd, 0, out, err)


def meta_text(commit: str, harness: str, payload: str = "", floor: int = 3549) -> str:
    name = payload or "upstream sample pkg/metrics/testdata/vllm_metrics.txt"
    return "\n".join([
        "measurement: M1, docs/design.md 5.17",
        f"aibrix: {commit}, fetched from https://github.com/vllm-project/aibrix.git (depth 1), "
        "exported with git archive",
        f"harness: {harness}",
        f"payload: {name}, 62725 bytes, 600 lines, sha256 {'ab' * 32}",
        "go: go version go1.22.6 linux/amd64; GOTOOLCHAIN=go1.22.6, GOFLAGS=-modcacherw, CGO_ENABLED=0, -trimpath",
        f"binary: {commit[:8]} go1.22.6, sha256 {'cd' * 32}",
        "machine: Intel(R) Xeon(R) CPU @ 2.60GHz, 4 CPUs online, 1 thread(s) per core, 31 GiB",
        "os: Debian GNU/Linux 12 (bookworm)",
        "kernel: Linux 6.1.0-57-cloud-amd64 x86_64",
        "gce: n2-standard-8, us-central1-a, cpu platform Intel Ice Lake, image debian-cloud/debian-12-bookworm-v20261201",
        "unset variables: ",
        "rounds: 10; each: -test.count 1 -test.cpu 1,2,4 -test.benchmem, default -test.benchtime (1s); interleaved",
        "profile: -test.cpu 1 -test.benchtime 60s, -test.cpuprofile, -test.memprofile at the default rate",
        "idle: ok",
        "round 1: 12:00:00Z, load 0.10 0.20 0.30, steal_ticks 5, apt/dpkg processes 0, order 1d3b1b00 20865462",
        f"{si.FLOOR_KEY}: {floor}",
        "done: 2026-12-09T12:30:00Z",
    ]) + "\n"


def write_sums(stage: Path) -> None:
    """SHA256SUMS as `find . -type f | sha256sum` writes it on the machine."""
    lines = []
    for p in sorted(stage.rglob("*")):
        rel = p.relative_to(stage).as_posix()
        if p.is_file() and rel != "SHA256SUMS":
            lines.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  ./{rel}")
    (stage / "SHA256SUMS").write_text("\n".join(lines) + "\n")


def build_stage(root: Path, bundle_commit: str, repo: Path, payload: str = "") -> Path:
    """A complete, valid `rf-scrape-result/` as the machine packs it."""
    stage = root / "rf-scrape-result"
    stage.mkdir(parents=True)
    (stage / "STATUS").write_text("\n".join([
        "status: ok", "measurement: m1", f"payload: {payload or 'none'}", "step: done", "exit: 0 (done)",
        f"bundle commit: {bundle_commit}", "started: 2026-12-09T12:00:00Z  ended: 2026-12-09T12:30:00Z",
        "privacy: ok", "console privacy: ok"]) + "\n")
    for name in ("steps.txt", "console.log", "tools.txt"):
        (stage / name).write_text(f"{name} of the run\n")
    (stage / "machine.txt").write_text("machine: Intel(R) Xeon(R) CPU @ 2.60GHz\n")
    (stage / "lscpu.txt").write_text("Architecture: x86_64\nThread(s) per core: 1\n")
    (stage / "bundle").mkdir()
    (stage / "bundle" / "BUNDLE").write_text(
        f"bundle: rf-scrape\nrepository commit: {bundle_commit}\nmeasurements: m1\npayload: {payload or 'none'}\n")
    files = list(SCRIPTS) + ([payload] if payload else [])
    (stage / "bundle" / "SHA256SUMS").write_text("".join(
        f"{hashlib.sha256((repo / f).read_bytes()).hexdigest()}  {f}\n" for f in files))
    for name, commit in si.expected_runs(payload).items():
        run = stage / name
        run.mkdir()
        (run / "meta.txt").write_text(meta_text(commit, bundle_commit, payload))
        for f in si.RUN_FILES - {"meta.txt", "cpu.pprof", "mem.pprof"}:
            (run / f).write_text(f"{f} of {name}\n")
        for f in ("cpu.pprof", "mem.pprof"):
            (run / f).write_bytes(profile_with(BINARY_PATH, "github.com/vllm-project/aibrix/pkg/cache.(*Store).worker"))
    write_sums(stage)
    return stage


def pack(stage: Path, archive: Path) -> Path:
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(stage, arcname="rf-scrape-result")  # directory entries included
    return archive


def make_archive(tmp_path, repo, payload="", mutate=None, resum=True,
                 name=f"rf-scrape-m1-{STAMP}.tar.gz") -> Path:
    path, commit = repo
    stage = build_stage(tmp_path / "machine", commit, path, payload)
    if mutate:
        mutate(stage)
        if resum:
            write_sums(stage)
    return pack(stage, tmp_path / name)


def do_import(repo, archive, tools=None):
    path, _ = repo
    si.import_archive(archive, path, path / "results" / "scrape", path.parent / "aibrix", run=tools or FakeTools())


def placed(repo) -> list[str]:
    results = repo[0] / "results" / "scrape"
    return sorted(p.name for p in results.iterdir()) if results.exists() else []


# --- A complete archive -------------------------------------------------------

def test_a_complete_archive_is_imported(tmp_path, repo, shares_fake):
    archive = make_archive(tmp_path, repo)
    with tarfile.open(archive) as tar:
        assert any(m.isdir() for m in tar.getmembers())  # P13: directory entries are allowed
    tools = FakeTools()
    do_import(repo, archive, tools)

    assert placed(repo) == ["m1-1d3b1b00", "m1-20865462", "m1-compare.txt", "m1-table.md"]
    results = repo[0] / "results" / "scrape"
    expected = si.RUN_FILES | {"cpu.txt", "cpu.focus.txt", "mem.txt", "mem.focus.txt", "cpu.list.txt",
                               "mem.list.txt", "list-meta.txt", "shares.json", "shares-check.txt",
                               "benchstat.txt", "benchstat.csv", "report-meta.txt"}
    for name in ("m1-1d3b1b00", "m1-20865462"):
        assert {p.name for p in (results / name).iterdir()} == expected
    # The binary's path is scrubbed, and the strings around it kept.
    strings = gzip.decompress((results / "m1-1d3b1b00" / "cpu.pprof").read_bytes())
    assert b"/opt/scrape-bench" not in strings and b"<work>/runs/" in strings
    assert b"pkg/cache.(*Store).worker" in strings
    # The machine's logs stay in runs/.
    staging = repo[0] / "runs" / f"scrape-import-rf-scrape-m1-{STAMP}"
    assert (staging / "rf-scrape-result" / "console.log").exists()
    assert not list(results.rglob("STATUS")) and not list(results.rglob("console.log"))
    # The table covers both runs, pin first.
    assert shares_fake["tables"] == [["m1-1d3b1b00", "m1-20865462"]]
    assert (results / "m1-compare.txt").read_text() == \
        "benchstat (fake) pin=m1-1d3b1b00/raw.txt main=m1-20865462/raw.txt\n"
    meta = (results / "m1-20865462" / "report-meta.txt").read_text()
    assert f"archive sha256: {hashlib.sha256(archive.read_bytes()).hexdigest()}" in meta
    assert "benchstat: golang.org/x/perf/cmd/benchstat@" in meta and "go1.27.5" in meta
    assert "cpu: pkg/metrics.GetHistogramValue" in (results / "m1-20865462" / "list-meta.txt").read_text()


def test_pprof_and_benchstat_run_with_their_toolchains_on_relative_names(tmp_path, repo, shares_fake):
    tools = FakeTools()
    do_import(repo, make_archive(tmp_path, repo), tools)
    pprof = [(c, cwd, env) for c, cwd, env in tools.calls if c[:3] == ["go", "tool", "pprof"]]
    assert len(pprof) == 2 * 6
    for cmd, cwd, env in pprof:
        assert env == {"GOTOOLCHAIN": "go1.22.6", "TZ": "UTC"}
        assert cmd[-1] in ("cpu.pprof", "mem.pprof") and cwd.name.startswith("m1-")
        assert ("-sample_index=alloc_space" in cmd) == (cmd[-1] == "mem.pprof")
    focus = [c for c, _, _ in pprof if "-focus" in c and "-list" not in c]
    assert all("-nodefraction=0" in c and "-nodecount=100000" in c for c in focus)  # P22
    bench = [(c, env) for c, _, env in tools.calls if c[:2] == ["go", "run"]]
    assert len(bench) == 5 and all(env == {"GOTOOLCHAIN": "local"} for _, env in bench)
    assert all("/" not in c[-1] or c[-1].startswith("main=") for c, _ in bench)


def test_a_payload_run_is_imported_at_main_only(tmp_path, repo, shares_fake):
    archive = make_archive(tmp_path, repo, payload=PAYLOAD, name=f"rf-scrape-m1-payload-load-{STAMP}.tar.gz")
    tools = FakeTools()
    do_import(repo, archive, tools)
    assert placed(repo) == ["m1-20865462-payload-load", "m1-payload-load-table.md"]
    archives = [c for c, _, _ in tools.calls if c[:2] == ["git", "-C"] and c[3] == "archive"]
    assert [c[-1] for c in archives] == [MAIN]


# --- Rejected archives: nothing placed ----------------------------------------

def _member_archive(tmp_path, add) -> Path:
    """An archive with one good file and whatever `add(tar)` puts in."""
    archive = tmp_path / "rf-scrape-m1-x.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        data = b"ok\n"
        info = tarfile.TarInfo("rf-scrape-result/STATUS")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
        add(tar)
    return archive


def _link(kind, name="rf-scrape-result/x", target="/etc/passwd"):
    def add(tar):
        info = tarfile.TarInfo(name)
        info.type, info.linkname = kind, target
        tar.addfile(info)
    return add


def _file(name):
    def add(tar):
        info = tarfile.TarInfo(name)
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))
    return add


@pytest.mark.parametrize("add", [
    _link(tarfile.SYMTYPE),
    _link(tarfile.LNKTYPE, target="rf-scrape-result/STATUS"),
    _file("/rf-scrape-result/abs"),
    _file("rf-scrape-result/../escape"),
    _file("elsewhere/file"),
], ids=["symlink", "hard link", "absolute", "dotdot", "outside the prefix"])
def test_bad_members_are_refused_before_anything_is_written(tmp_path, repo, add):
    archive = _member_archive(tmp_path, add)
    with pytest.raises(si.Stop) as e:
        do_import(repo, archive)
    assert e.value.code == 2
    assert not (repo[0] / "runs").exists() and placed(repo) == []


def test_an_archive_over_the_size_limit_is_refused(tmp_path, repo, monkeypatch):
    monkeypatch.setattr(si, "MAX_BYTES", 10)
    with pytest.raises(si.Stop, match="more than 10"):
        do_import(repo, make_archive(tmp_path, repo))
    assert not (repo[0] / "runs").exists()


def _rejected(tmp_path, repo, code=2, match=None, tools=None, **kw):
    with pytest.raises(si.Stop, match=match) as e:
        do_import(repo, make_archive(tmp_path, repo, **kw), tools)
    assert e.value.code == code
    assert placed(repo) == []


def test_a_file_that_differs_from_sha256sums(tmp_path, repo, shares_fake):
    _rejected(tmp_path, repo, match="raw.txt does not match", resum=False,
              mutate=lambda s: (s / "m1-20865462" / "raw.txt").write_text("changed\n"))


def test_a_file_not_in_sha256sums(tmp_path, repo, shares_fake):
    _rejected(tmp_path, repo, match="not listed", resum=False,
              mutate=lambda s: (s / "m1-20865462" / "extra.txt").write_text("x\n"))


def _edit(path_in_stage, old, new):
    def mutate(stage):
        p = stage / path_in_stage
        assert old in p.read_text()
        p.write_text(p.read_text().replace(old, new))
    return mutate


@pytest.mark.parametrize("mutate,match", [
    (_edit("STATUS", "status: ok", "status: failed"), "status"),
    (_edit("STATUS", "privacy: ok\n", "privacy: FOUND user in m1-20865462/meta.txt\n"), "privacy"),
    (_edit("STATUS", "measurement: m1", "measurement: m2"), "BUNDLE: measurements \\['m1'\\], STATUS says"),
], ids=["failed", "privacy found", "m2 against an m1 bundle"])
def test_status_must_be_ok(tmp_path, repo, shares_fake, mutate, match):
    _rejected(tmp_path, repo, match=match, mutate=mutate)


def test_a_failed_archive_name_is_refused(tmp_path, repo, shares_fake):
    _rejected(tmp_path, repo, match="failed", name=f"rf-scrape-m1-{STAMP}-FAILED.tar.gz")


def test_a_bundle_file_that_differs_from_the_commit(tmp_path, repo, shares_fake):
    sha = hashlib.sha256(SCRIPTS["bench/vm/common.sh"].encode()).hexdigest()
    _rejected(tmp_path, repo, match="bench/vm/common.sh differs",
              mutate=_edit("bundle/SHA256SUMS", sha, "0" * 64))


def test_a_bundle_commit_not_in_the_repository(tmp_path, repo, shares_fake):
    other = "1" * 40
    def mutate(stage):
        for f in ("STATUS", "bundle/BUNDLE"):
            _edit(f, repo[1], other)(stage)
    _rejected(tmp_path, repo, match="not a commit", mutate=mutate)


def test_a_missing_run_file(tmp_path, repo, shares_fake):
    _rejected(tmp_path, repo, match="missing \\['floor.txt'\\]",
              mutate=lambda s: (s / "m1-1d3b1b00" / "floor.txt").unlink())


def test_an_extra_run_file(tmp_path, repo, shares_fake):
    _rejected(tmp_path, repo, match="extra \\['notes.txt'\\]",
              mutate=lambda s: (s / "m1-1d3b1b00" / "notes.txt").write_text("x\n"))


def test_an_extra_top_level_file(tmp_path, repo, shares_fake):
    _rejected(tmp_path, repo, match="top-level files",
              mutate=lambda s: (s / "notes.txt").write_text("x\n"))


def test_a_meta_aibrix_that_does_not_match_its_directory(tmp_path, repo, shares_fake):
    _rejected(tmp_path, repo, match="aibrix",
              mutate=_edit("m1-1d3b1b00/meta.txt", f"aibrix: {PIN}", f"aibrix: {MAIN}"))


def test_a_meta_go_other_than_go1_22_6(tmp_path, repo, shares_fake):
    _rejected(tmp_path, repo, match="go1.22.6",
              mutate=_edit("m1-20865462/meta.txt", "go version go1.22.6 linux/amd64", "go version go1.23.0 linux/amd64"))


def test_a_meta_floor_line_that_is_not_a_number(tmp_path, repo, shares_fake):
    _rejected(tmp_path, repo, match="is not a number",
              mutate=_edit("m1-20865462/meta.txt", f"{si.FLOOR_KEY}: 3549", f"{si.FLOOR_KEY}: many"))


def _profiles_under_the_focus(run: Path, under: int, floor: int) -> None:
    """Real profiles for one run directory: `under` CPU samples under the
    worker's focus (1,000 bytes each in mem.pprof), 10 outside it, and a
    floor.txt in which pprof counted `floor`."""
    rows = [(stack(WORKER, M + "parseFamilies"), [under, under * 1000]),
            (stack("runtime.gcBgMarkWorker"), [10, 10_000])]
    (run / "cpu.pprof").write_bytes(encode(["samples", "cpu"], rows))
    (run / "mem.pprof").write_bytes(encode(["alloc_objects", "alloc_space"], [(s, [v[0], v[1]]) for s, v in rows]))
    (run / "floor.txt").write_text(f"Type: samples\nDuration: 60s, Total samples = {floor} \n")
    _edit(f"{run.name}/meta.txt", f"{si.FLOOR_KEY}: 3549", f"{si.FLOOR_KEY}: {floor}")(run.parent)


@pytest.mark.parametrize("under,floor,line", [
    (1999, 1999, "FLOOR: 1999 CPU samples under the focus, fewer than 2000"),
    (2000, 2001, "FLOOR: ours 2000 CPU samples under the focus, floor.txt (pprof) 2001"),
], ids=["a floor of 1999", "pprof's count differs from Python's"])
def test_the_real_share_step_stops_the_import(tmp_path, repo, under, floor, line):
    # No shares_fake: scrapebench.write_shares runs on real profiles, and its
    # floor check (exit 3) stops the import before anything is placed.
    _rejected(tmp_path, repo, code=3, match="m1-1d3b1b00: the share step exited with 3",
              mutate=lambda s: _profiles_under_the_focus(s / "m1-1d3b1b00", under, floor))
    check = next((repo[0] / "runs").glob("scrape-import-*/rf-scrape-result/m1-1d3b1b00/shares-check.txt"))
    assert line in check.read_text().splitlines()
    assert not (check.parent / "shares.json").exists()


def test_a_failed_cross_check_stops_with_its_code(tmp_path, repo, shares_fake):
    shares_fake["code"] = 4
    _rejected(tmp_path, repo, code=4, match="exited with 4")


def test_an_existing_destination_places_nothing(tmp_path, repo, shares_fake):
    (repo[0] / "results" / "scrape" / "m1-20865462").mkdir(parents=True)
    with pytest.raises(si.Stop, match="nothing placed") as e:
        do_import(repo, make_archive(tmp_path, repo))
    assert e.value.code == 2
    assert placed(repo) == ["m1-20865462"]
    assert not any((repo[0] / "results" / "scrape" / "m1-20865462").iterdir())


def test_an_archive_already_imported_is_refused(tmp_path, repo, shares_fake):
    archive = make_archive(tmp_path, repo)
    (repo[0] / "runs" / f"scrape-import-rf-scrape-m1-{STAMP}").mkdir(parents=True)
    with pytest.raises(si.Stop, match="remove it"):
        do_import(repo, archive)


@pytest.mark.parametrize("tools,match", [
    # A focus that matches nothing: go1.22.6's `-top` exits 0 with "Total
    # samples = 0", and the `-list` after it exits 1 with this message.
    (FakeTools(focus_text="Duration: 60s, Total samples = 0 \nShowing nodes accounting for 0, 0% of 0 total\n",
               list_fails_with="Focus expression matched no samples"),
     "failed \\(exit 1\\):\nFocus expression matched no samples"),
    (FakeTools(list_text="no ROUTINE here\n"), "no function matched"),
    (FakeTools(list_stderr="pkg/metrics/utils.go: could not find file\n"), "source missing"),
], ids=["empty focus", "no routine", "source not found"])
def test_bad_pprof_reports_stop_the_import(tmp_path, repo, shares_fake, tools, match):
    _rejected(tmp_path, repo, code=1, match=match, tools=tools)


# --- Privacy scan -------------------------------------------------------------

# One example per generic pattern, in the form it would take in a file.
GENERIC_EXAMPLES = {
    "path /home/": "/home/someone/x",
    "path /root": "/root/go/pkg",
    "path /Users/": "/Users/someone/x",
    "path /var/folders/": "/var/folders/ab/T/x",
    "path /private/": "/private/var/x",
    "path /tmp/": "/tmp/x",
    "path /var/tmp/": "/var/tmp/x",
    "path /opt/scrape-bench": "/opt/scrape-bench/runs/x",
    "GCE internal DNS name": "vm-1.c.some-project.internal",
    "GCE metadata server": "http://metadata.google.internal/computeMetadata",
    "GCP project path": "projects/123456/zones/us-central1-a",
    "OS Login user name": "someone_example_com",
}


@pytest.mark.parametrize("name", list(GENERIC_EXAMPLES))
def test_each_generic_pattern_is_found_in_text_and_in_a_profile(tmp_path, name):
    text, prof = tmp_path / "a.txt", tmp_path / "a.pprof"
    text.write_text(f"first line\nvalue {GENERIC_EXAMPLES[name]} here\n")
    prof.write_bytes(profile_with("github.com/x", GENERIC_EXAMPLES[name]))
    hits = si.scan([text, prof], si.GENERIC_PATTERNS, tmp_path)
    assert f"a.txt:2: {name}" in hits
    assert any(h.startswith("a.pprof:") and h.endswith(f": {name}") for h in hits)


def test_clean_files_have_no_generic_hit(tmp_path):
    f = tmp_path / "meta.txt"
    f.write_text(meta_text(MAIN, "a" * 40) + "list: pkg/metrics\\.(GetHistogramValue)$\n<work>/runs/x/cache.test\n")
    assert si.scan([f], si.GENERIC_PATTERNS, tmp_path) == []


def test_identity_patterns_hold_the_laptop_the_git_identity_and_vm_strings(tmp_path, repo):
    path, _ = repo
    (path / "private").mkdir()
    (path / "private" / "vm-strings.txt").write_text("my-instance-7\n\n987654321\nab\n")
    patterns = si.identity_patterns(path)
    names = [n for n, _ in patterns]
    assert names == ["laptop user", "laptop host", "git user.name", "git user.email",
                     "private/vm-strings.txt line 1", "private/vm-strings.txt line 3"]  # "ab" is too short
    f = tmp_path / "x.txt"
    f.write_text("planteduser\nPlantedHost\nTest Person\nperson@example.invalid\nmy-instance-7\nnumber 987654321\n")
    hits = si.scan([f], patterns, tmp_path)
    assert hits == [f"x.txt:{i}: {n}" for i, n in enumerate(names, 1)]
    # The scan names the pattern, never the string it found.
    assert not any("my-instance-7" in h or "planteduser" in h for h in hits)


def test_identity_strings_match_whole_words_only(tmp_path):
    f = tmp_path / "x.txt"
    f.write_text("pod_metrics_scrape_benchmark_test.go\nscrapers\n")
    assert si.scan([f], [("user", si.whole_word("scrape"))], tmp_path) == []
    f.write_text("user scrape here\n")
    assert si.scan([f], [("user", si.whole_word("scrape"))], tmp_path) == ["x.txt:1: user"]


def test_an_identity_string_in_a_placed_file_stops_the_import(tmp_path, repo, shares_fake):
    _rejected(tmp_path, repo, match="startup-log.txt:2: laptop user",
              mutate=lambda s: (s / "m1-20865462" / "startup-log.txt").write_text("ok\nby planteduser\n"))


def test_a_vm_string_in_a_profile_stops_the_import(tmp_path, repo, shares_fake):
    (repo[0] / "private").mkdir()
    (repo[0] / "private" / "vm-strings.txt").write_text("my-instance-7\n")
    _rejected(tmp_path, repo, match="mem.pprof:1: private/vm-strings.txt line 1",
              mutate=lambda s: (s / "m1-1d3b1b00" / "mem.pprof").write_bytes(profile_with("host my-instance-7")))


def test_the_vm_name_scrape_bench_in_vm_strings_does_not_stop_a_real_layout(tmp_path, repo, shares_fake):
    # The VM is named scrape-bench. If the owner lists that name in
    # private/vm-strings.txt, the import still goes through: the profiles'
    # /opt/scrape-bench/... paths are scrubbed before the scan, and no placed
    # file names /opt/scrape-bench or run-scrape-bench.sh (bundle/SHA256SUMS,
    # which does, stays in runs/).
    (repo[0] / "private").mkdir()
    (repo[0] / "private" / "vm-strings.txt").write_text("scrape-bench\n")
    archive = make_archive(tmp_path, repo)
    with tarfile.open(archive) as tar:
        sums = tar.extractfile("rf-scrape-result/bundle/SHA256SUMS").read()
    assert b"bench/run-scrape-bench.sh" in sums
    do_import(repo, archive)
    assert "m1-table.md" in placed(repo)


def test_a_name_that_is_a_whole_string_of_a_profile_is_found(tmp_path):
    # In the raw bytes the next string's key byte ("2") follows the name
    # directly, which would hide it from a whole-word pattern.
    prof = tmp_path / "cpu.pprof"
    prof.write_bytes(profile_with("samples", "my-instance-7", "runtime.main"))
    assert si.scan([prof], [("vm", si.whole_word("my-instance-7"))], tmp_path) == ["cpu.pprof:2: vm"]


def test_an_identity_string_in_the_console_log_only_is_not_a_hit(tmp_path, repo, shares_fake):
    # console.log stays in runs/ and is never placed, so it is not scanned.
    make = make_archive(tmp_path, repo,
                        mutate=lambda s: (s / "console.log").write_text("sudo: unable to resolve host planteduser\n"))
    do_import(repo, make)
    assert "m1-table.md" in placed(repo)


def test_the_scrub_makes_the_scan_pass(tmp_path):
    prof = tmp_path / "cpu.pprof"
    prof.write_bytes(profile_with(BINARY_PATH))
    assert si.scan([prof], si.GENERIC_PATTERNS, tmp_path) == ["cpu.pprof:1: path /opt/scrape-bench"]
    run = tmp_path
    (run / "mem.pprof").write_bytes(profile_with(BINARY_PATH))
    si.scrub_profiles(run)
    assert si.scan([prof, run / "mem.pprof"], si.GENERIC_PATTERNS, tmp_path) == []


# --- M2: the same checks, its own file set, then the scrapeloop table ----------

SCRIPTS_M2 = {
    "bench/scrape/run-scrape-loop.sh": "#!/usr/bin/env bash\necho m2\n",
    "bench/scrape/loop_test.go": "package cache\n",
}


# The runner's `engine encoding:` line; amendment E5 allows only plain.
ENCODING_LINE = "engine encoding: plain (M2_ENGINE_ENCODING; amendment E5)"


def m2_meta(harness: str) -> str:
    return "\n".join([
        "measurement: M2, docs/design.md 5.17",
        f"aibrix: {MAIN}, fetched from https://github.com/vllm-project/aibrix.git (depth 1), exported with git archive",
        f"harness: {harness}",
        f"payload: upstream sample pkg/metrics/testdata/vllm_metrics.txt, 62725 bytes, 657 lines, sha256 {'ab' * 32}",
        "go: go version go1.22.6 linux/amd64; GOTOOLCHAIN=go1.22.6, GOFLAGS=-modcacherw, CGO_ENABLED=0, -trimpath",
        f"binary: 20865462 go1.22.6, sha256 {'cd' * 32}; fake engine go1.22.6, sha256 {'ef' * 32}",
        "machine: Intel(R) Xeon(R) CPU @ 2.60GHz, 4 CPUs online, 1 thread(s) per core, 31 GiB",
        "os: Debian GNU/Linux 12 (bookworm)",
        "kernel: Linux 6.1.0-57-cloud-amd64 x86_64",
        "gce: n2-standard-8, us-central1-a, cpu platform Intel Ice Lake, image debian-cloud/debian-12-bookworm-v20261201",
        "unset variables: none",
        "settings: interval 50 ms; pods 8; GOMAXPROCS 1; warm-up 5s; window 15s; rounds 1",
        "clock ticks: 100 a second (getconf CLK_TCK)",
        "idle: ok",
        "round 1 gomaxprocs 1 pods 8: 12:00:00Z, load 0.10 0.20 0.30, steal_ticks 5, apt/dpkg processes 0",
        "done: 2026-12-09T12:30:00Z",
    ]) + "\n"


def m2_record() -> str:
    record = {f: 1 for f in scrapeloop.FIELDS}
    record.update(round=1, pods=8, gomaxprocs=1, cpus_allowed="2-3", payload_model="m", payload_sha256="ab" * 32,
                  engine_encoding="plain")
    return json.dumps(record) + "\n"


@pytest.fixture
def repo_m2(repo):
    path, _ = repo
    for name, text in SCRIPTS_M2.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text)
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "m2 bundle files")
    return path, _git(path, "rev-parse", "HEAD")


def make_m2_archive(tmp_path, repo, mutate=None) -> Path:
    path, commit = repo
    stage = build_stage(tmp_path / "machine", commit, path)
    for name in si.expected_runs(""):
        for f in (stage / name).iterdir():
            f.unlink()
        (stage / name).rmdir()
    _edit("STATUS", "measurement: m1", "measurement: m2")(stage)
    files = ["bench/vm/bootstrap.sh", "bench/vm/common.sh", *SCRIPTS_M2]
    (stage / "bundle" / "BUNDLE").write_text(
        f"bundle: rf-scrape\nrepository commit: {commit}\nmeasurements: m2\npayload: none\n")
    (stage / "bundle" / "SHA256SUMS").write_text("".join(
        f"{hashlib.sha256((path / f).read_bytes()).hexdigest()}  {f}\n" for f in files))
    run = stage / "m2-20865462"
    run.mkdir()
    (run / "meta.txt").write_text(m2_meta(commit) + ENCODING_LINE + "\n")
    (run / "raw.jsonl").write_text(m2_record())
    (run / "startup-log.txt").write_text("klog of the first case\n")
    (run / "engine-log.txt").write_text("")  # normally empty
    (run / "lscpu.txt").write_text("Architecture: x86_64\n")
    if mutate:
        mutate(stage)
    write_sums(stage)
    return pack(stage, tmp_path / f"rf-scrape-m2-{STAMP}.tar.gz")


def test_an_m2_archive_is_imported_with_its_table(tmp_path, repo_m2):
    tools = FakeTools()
    do_import(repo_m2, make_m2_archive(tmp_path, repo_m2), tools)
    assert placed(repo_m2) == ["m2-20865462"]
    run = repo_m2[0] / "results" / "scrape" / "m2-20865462"
    assert {p.name for p in run.iterdir()} == si.RUN_FILES_M2 | {"table.md"}
    assert "| 1 | 8 | 1 |" in (run / "table.md").read_text()
    assert tools.calls == []  # no Go, pprof or benchstat for M2


@pytest.mark.parametrize("mutate,match", [
    (lambda s: (s / "m2-20865462" / "cpu.pprof").write_bytes(b"x"), "extra \\['cpu.pprof'\\]"),
    (_edit("m2-20865462/meta.txt", "measurement: M2", "measurement: M1"), "measurement 'M1, "),
    (_edit("m2-20865462/meta.txt", "linux/amd64", "darwin/arm64"), "expected 'go version go1.22.6 linux/amd64'"),
    (lambda s: (s / "m2-20865462" / "raw.jsonl").write_text('{"round": 1}\n'), "no table: line 1: missing"),
    # Amendment E5: a gzip run is refused even though a single bundle records
    # no encoding (the records are changed too, so that only the import's own
    # encoding check can stop it).
    (lambda s: [_edit("m2-20865462/meta.txt", "engine encoding: plain", "engine encoding: gzip")(s),
                _edit("m2-20865462/raw.jsonl", '"engine_encoding": "plain"', '"engine_encoding": "gzip"')(s)],
     "engine encoding \\['gzip'\\], expected \\['plain'\\] \\(amendment E5"),
    (_edit("m2-20865462/meta.txt", ENCODING_LINE + "\n", ""), "engine encoding \\[\\], expected \\['plain'\\]"),
], ids=["extra file", "meta measurement", "meta go", "raw.jsonl field missing", "gzip", "no encoding line"])
def test_a_bad_m2_archive_places_nothing(tmp_path, repo_m2, mutate, match):
    with pytest.raises(si.Stop, match=match) as e:
        do_import(repo_m2, make_m2_archive(tmp_path, repo_m2, mutate))
    assert e.value.code == 2
    assert placed(repo_m2) == []


# --- A session: several steps in one archive -----------------------------------

SESSION_NAME = f"rf-scrape-session-payload-load-{STAMP}.tar.gz"
SESSION_RUNS = ["m1-20865462-payload-load", "m2-20865462", "m2-20865462-payload-load"]


@pytest.fixture
def repo_session(repo_m2):
    """The M1 and M2 files and the payload, committed (repo_m2 has them all)."""
    return repo_m2


def _m2_run(stage: Path, name: str, harness: str, payload: str = "", encoding_line: str = ENCODING_LINE) -> None:
    """One M2 run directory, as bench/scrape/run-scrape-loop.sh writes it."""
    run = stage / name
    run.mkdir()
    meta = m2_meta(harness) + encoding_line + "\n"
    if payload:
        meta = meta.replace("upstream sample pkg/metrics/testdata/vllm_metrics.txt", payload)
    (run / "meta.txt").write_text(meta)
    (run / "raw.jsonl").write_text(m2_record())
    (run / "startup-log.txt").write_text("klog of the first case\n")
    (run / "engine-log.txt").write_text("")
    (run / "lscpu.txt").write_text("Architecture: x86_64\n")


def make_session_archive(tmp_path, repo, mutate=None, name=SESSION_NAME) -> Path:
    """A complete, valid session archive: M1 on the payload, M2 on the
    sample, M2 on the payload, all ok."""
    path, commit = repo
    stage = build_stage(tmp_path / "machine", commit, path, PAYLOAD)  # the M1 step's run and the top level
    (stage / "STATUS").write_text("\n".join([
        "status: ok", "measurement: session", f"payload: {PAYLOAD}", "step: done", "exit: 0 (done)",
        "m2 encoding: plain", "step 1: m1-payload-load ok", "step 2: m2-sample ok", "step 3: m2-payload-load ok",
        "failed step: none", "not run: none", f"bundle commit: {commit}",
        "started: 2026-12-09T12:00:00Z  ended: 2026-12-09T13:00:00Z", "privacy: ok", "console privacy: ok"]) + "\n")
    (stage / "bundle" / "BUNDLE").write_text(
        f"bundle: rf-scrape\nrepository commit: {commit}\nmeasurements: session\npayload: {PAYLOAD}\n"
        f"m2 encoding: plain\nstep: m1 {PAYLOAD}\nstep: m2 none\nstep: m2 {PAYLOAD}\n")
    files = [*SCRIPTS, *SCRIPTS_M2, PAYLOAD]
    (stage / "bundle" / "SHA256SUMS").write_text("".join(
        f"{hashlib.sha256((path / f).read_bytes()).hexdigest()}  {f}\n" for f in files))
    _m2_run(stage, "m2-20865462", commit)
    _m2_run(stage, "m2-20865462-payload-load", commit, PAYLOAD)
    if mutate:
        mutate(stage)
    write_sums(stage)
    return pack(stage, tmp_path / name)


def test_a_session_archive_is_imported_with_each_steps_run_and_table(tmp_path, repo_session, shares_fake):
    tools = FakeTools()
    do_import(repo_session, make_session_archive(tmp_path, repo_session), tools)
    assert placed(repo_session) == ["m1-20865462-payload-load", "m1-payload-load-table.md",
                                    "m2-20865462", "m2-20865462-payload-load"]
    results = repo_session[0] / "results" / "scrape"
    # M1: its reports, shares and benchstat, at main only; the table of its step.
    assert {"cpu.list.txt", "shares.json", "benchstat.txt", "report-meta.txt"} <= \
        {p.name for p in (results / "m1-20865462-payload-load").iterdir()}
    assert shares_fake["tables"] == [["m1-20865462-payload-load"]]
    archives = [c for c, _, _ in tools.calls if c[:2] == ["git", "-C"] and c[3] == "archive"]
    assert [c[-1] for c in archives] == [MAIN]
    # M2: each run with its own table, and nothing else added.
    for name in ("m2-20865462", "m2-20865462-payload-load"):
        assert {p.name for p in (results / name).iterdir()} == si.RUN_FILES_M2 | {"table.md"}
    assert not (results / "m1-compare.txt").exists()
    staging = repo_session[0] / "runs" / f"scrape-import-{SESSION_NAME.removesuffix('.tar.gz')}"
    assert (staging / "rf-scrape-result" / "STATUS").exists()


def _remove_run(name):
    return lambda s: shutil.rmtree(s / name)


@pytest.mark.parametrize("mutate,match", [
    (_remove_run("m2-20865462-payload-load"), "directories"),
    (_edit("STATUS", "step 3: m2-payload-load ok\n", ""), "STATUS: step 3 is None"),
    (_edit("bundle/BUNDLE", f"step: m2 {PAYLOAD}\n", ""), "STATUS names steps that BUNDLE does not list"),
    (_edit("STATUS", "step 2: m2-sample ok", "step 2: m2-sample FAILED"), "STATUS: step 2"),
    (_edit("STATUS", "status: ok", "status: failed"), "STATUS: status"),
    (_edit("bundle/BUNDLE", "step: m2 none", "step: m1 none"), "unknown step 'm1 none'"),
    (lambda s: (s / "m2-20865462" / "notes.txt").write_text("x\n"), "m2-20865462: missing \\[\\], extra \\['notes.txt'\\]"),
    (lambda s: (s / "m1-20865462-payload-load" / "table.md").write_text("x\n"), "extra \\['table.md'\\]"),
    (_edit("m2-20865462-payload-load/meta.txt", "engine encoding: plain", "engine encoding: gzip"),
     "m2-20865462-payload-load/meta.txt: engine encoding \\['gzip'\\], expected \\['plain'\\]"),
    (_edit("bundle/BUNDLE", "m2 encoding: plain\n", ""), "BUNDLE: m2 encoding None, expected plain"),
    # Amendment E5: a session whose BUNDLE and runs all say gzip is refused.
    (lambda s: [_edit("bundle/BUNDLE", "m2 encoding: plain", "m2 encoding: gzip")(s),
                _edit("STATUS", "m2 encoding: plain", "m2 encoding: gzip")(s),
                *[_edit(f"{r}/{f}", a, b)(s) for r in ("m2-20865462", "m2-20865462-payload-load")
                  for f, a, b in (("meta.txt", "engine encoding: plain", "engine encoding: gzip"),
                                  ("raw.jsonl", '"engine_encoding": "plain"', '"engine_encoding": "gzip"'))]],
     "BUNDLE: m2 encoding \\['gzip'\\], expected plain .*amendment E5"),
], ids=["a step's run missing", "a step missing in STATUS", "a step missing in BUNDLE", "a failed step",
        "a failed run", "an unknown step", "an extra file in an M2 run", "an extra file in the M1 run",
        "another encoding", "no encoding in BUNDLE", "a gzip session"])
def test_a_bad_session_archive_places_nothing(tmp_path, repo_session, shares_fake, mutate, match):
    archive = make_session_archive(tmp_path, repo_session, mutate)
    with pytest.raises(si.Stop, match=match) as e:
        do_import(repo_session, archive)
    assert e.value.code == 2
    assert placed(repo_session) == []


def test_a_failed_session_archive_is_refused_by_its_name(tmp_path, repo_session, shares_fake):
    name = SESSION_NAME.replace(".tar.gz", "-FAILED.tar.gz")
    with pytest.raises(si.Stop, match="marked this run as failed") as e:
        do_import(repo_session, make_session_archive(tmp_path, repo_session, name=name))
    assert e.value.code == 2
    assert placed(repo_session) == []


def test_a_session_with_an_existing_destination_places_nothing(tmp_path, repo_session, shares_fake):
    (repo_session[0] / "results" / "scrape" / "m2-20865462").mkdir(parents=True)
    with pytest.raises(si.Stop, match="already in .*\\['m2-20865462'\\]; nothing placed") as e:
        do_import(repo_session, make_session_archive(tmp_path, repo_session))
    assert e.value.code == 2
    assert placed(repo_session) == ["m2-20865462"]
    assert not any((repo_session[0] / "results" / "scrape" / "m2-20865462").iterdir())


# --- A failed session: its ok steps are imported, the rest made again ----------

FAILED_SESSION_NAME = SESSION_NAME.replace(".tar.gz", "-FAILED.tar.gz")
# The step states and the failed step of a session whose step 3 failed, as
# bench/vm/bootstrap.sh (session_status_lines) writes them.
STEP3_FAILED = ["step 1: m1-payload-load ok", "step 2: m2-sample ok", "step 3: m2-payload-load FAILED",
                "failed step: 3 m2-payload-load", "not run: none"]


def failed_status(commit: str, name: str, step: str = "run-3-m2-payload-load",
                  reason: str = "step 3 of 3 (m2-payload-load) failed with exit 1; the steps after it did not run",
                  step_lines: list[str] = STEP3_FAILED, privacy: str = "privacy: ok") -> str:
    """A failed session's STATUS, in the order and form of finish() in
    bench/vm/bootstrap.sh, with its `privacy masked` line (which names the
    machine's work directory)."""
    return "\n".join([
        "status: failed", "measurement: session", f"payload: {PAYLOAD}", f"step: {step}",
        "exit: 1 (other failure)", f"reason: {reason}", "m2 encoding: plain", *step_lines,
        f"bundle commit: {commit}", "started: 2026-12-09T12:00:00Z  ended: 2026-12-09T12:45:00Z", privacy,
        "privacy skipped (shorter than 3 characters): none",
        "privacy masked before the search (this run's own names): /opt/scrape-bench and every path under it; "
        "scrape-bench; rf-scrape-m1|m2|session[-<payload>]-<stamp>[-FAILED].tar.gz",
        "console privacy: ok", f"archive: {name}"]) + "\n"


def step3_failed(stage: Path, **kw) -> None:
    """Step 3 failed after writing part of its run directory: a meta.txt
    with no `done` line and a cut raw.jsonl, which the import ignores."""
    (stage / "STATUS").write_text(failed_status(bundle_commit(stage), FAILED_SESSION_NAME, **kw))
    run = stage / "m2-20865462-payload-load"
    for f in run.iterdir():
        f.unlink()
    (run / "meta.txt").write_text("measurement: M2, docs/design.md 5.17\n")
    (run / "raw.jsonl").write_text('{"round": 1, "po')


def bundle_commit(stage: Path) -> str:
    """The commit BUNDLE names, for a STATUS written over the stage's."""
    return si._fields((stage / "bundle" / "BUNDLE").read_text())["repository commit"][0]


def make_failed_session_archive(tmp_path, repo, mutate=None) -> Path:
    """A session whose steps 1 and 2 are ok and whose step 3 failed."""
    def both(stage):
        step3_failed(stage)
        if mutate:
            mutate(stage)
    return make_session_archive(tmp_path, repo, both, name=FAILED_SESSION_NAME)


def test_a_failed_session_imports_its_ok_steps_and_a_later_session_the_rest(
        tmp_path, repo_session, shares_fake, capsys):
    archive = make_failed_session_archive(tmp_path, repo_session)
    do_import(repo_session, archive)
    out = capsys.readouterr().out
    status_file = FAILED_SESSION_NAME.removesuffix(".tar.gz") + "-status.txt"
    # Steps 1 and 2 with everything a successful session places for them;
    # step 3's run directory is not placed.
    assert placed(repo_session) == ["m1-20865462-payload-load", "m1-payload-load-table.md", "m2-20865462",
                                    status_file]
    results = repo_session[0] / "results" / "scrape"
    assert {"cpu.list.txt", "shares.json", "benchstat.txt", "report-meta.txt"} <= \
        {p.name for p in (results / "m1-20865462-payload-load").iterdir()}
    assert {p.name for p in (results / "m2-20865462").iterdir()} == si.RUN_FILES_M2 | {"table.md"}
    # The session status file: what was placed, the archive's sha256, the
    # command for the rest, and the machine's STATUS lines but `privacy masked`.
    text = (results / status_file).read_text()
    assert f"archive sha256: {hashlib.sha256(archive.read_bytes()).hexdigest()}" in text
    assert "placed runs: m1-20865462-payload-load, m2-20865462" in text
    assert "ignored (the failed step's run directory, not placed): m2-20865462-payload-load" in text
    for line in [*STEP3_FAILED, "status: failed", "exit: 1 (other failure)", f"archive: {FAILED_SESSION_NAME}"]:
        assert line in text.splitlines()
    assert "/opt/scrape-bench" not in text
    # The printout names what was placed and the maker command for the rest.
    command = f'bench/make-scrape-bundle.sh session {PAYLOAD} --steps "m2-payload"'
    assert "partial import: placed the steps that are ok (1 m1-payload-load, 2 m2-sample)" in out
    assert "not placed: step 3 m2-payload-load FAILED (exit 1 (other failure)); not run: none" in out
    assert "ignored: m2-20865462-payload-load (the failed step's run directory)" in out
    assert out.rstrip().endswith(command)

    # The later session of the remaining step: its run goes into its own
    # directory, and nothing placed before is touched.
    before = {p: p.stat().st_mtime_ns for p in results.rglob("*")}

    def only_step3(stage):
        shutil.rmtree(stage / "m1-20865462-payload-load")
        shutil.rmtree(stage / "m2-20865462")
        _edit("STATUS", "step 1: m1-payload-load ok\nstep 2: m2-sample ok\nstep 3: m2-payload-load ok",
              "step 1: m2-payload-load ok")(stage)
        _edit("bundle/BUNDLE", f"step: m1 {PAYLOAD}\nstep: m2 none\n", "")(stage)
    second = "rf-scrape-session-payload-load-20261209T140000Z.tar.gz"
    (tmp_path / "second").mkdir()
    do_import(repo_session, make_session_archive(tmp_path / "second", repo_session, only_step3, name=second))
    assert placed(repo_session) == ["m1-20865462-payload-load", "m1-payload-load-table.md", "m2-20865462",
                                    "m2-20865462-payload-load", status_file]
    assert {p.name for p in (results / "m2-20865462-payload-load").iterdir()} == si.RUN_FILES_M2 | {"table.md"}
    assert all(p.stat().st_mtime_ns == t for p, t in before.items())


def test_a_failed_session_without_the_failed_steps_directory_is_imported(tmp_path, repo_session, shares_fake,
                                                                         capsys):
    do_import(repo_session, make_failed_session_archive(
        tmp_path, repo_session, _remove_run("m2-20865462-payload-load")))
    assert "m2-20865462-payload-load" not in placed(repo_session)
    out = capsys.readouterr().out
    assert "ignored:" not in out
    text = next((repo_session[0] / "results" / "scrape").glob("*-status.txt")).read_text()
    assert "ignored (the failed step's run directory, not placed): none" in text


def _status(**kw):
    """Replace STATUS with a failed session's, with the given changes."""
    return lambda s: (s / "STATUS").write_text(failed_status(bundle_commit(s), FAILED_SESSION_NAME, **kw))


STEP2_FAILED = ["step 1: m1-payload-load ok", "step 2: m2-sample FAILED", "step 3: m2-payload-load not run",
                "failed step: 2 m2-sample", "not run: 3 m2-payload-load"]


@pytest.mark.parametrize("mutate,match", [
    # The setup failed: no step lines, nothing ran.
    (lambda s: [_status(step="install-go", reason="", step_lines=[
        "failed step: setup (install-go)", "not run: every step (the list of steps was not read)"])(s),
        *[shutil.rmtree(s / r) for r in ("m1-20865462-payload-load", "m2-20865462")]],
     "in \\['setup \\(install-go\\)'\\] .* not in a step"),
    # The setup failed after the list of steps was read: every step "not run".
    (lambda s: [_status(step="fetch-aibrix", reason="", step_lines=[
        "step 1: m1-payload-load not run", "step 2: m2-sample not run", "step 3: m2-payload-load not run",
        "failed step: setup (fetch-aibrix)", "not run: 1 m1-payload-load, 2 m2-sample, 3 m2-payload-load"])(s),
        *[shutil.rmtree(s / r) for r in SESSION_RUNS]],
     "in \\['setup \\(fetch-aibrix\\)'\\] .* not in a step"),
    # A privacy hit refuses the whole archive, whichever file it is in.
    (_status(privacy="privacy: FOUND user in m2-20865462-payload-load/meta.txt"), "privacy \\['FOUND"),
    (_status(privacy="privacy: not checked (the identity strings could not be read)"), "privacy \\['not checked"),
    # An ok step that fails its own checks: a missing file, an extra file.
    (lambda s: (s / "m2-20865462" / "raw.jsonl").unlink(), "m2-20865462: missing \\['raw.jsonl'\\]"),
    (lambda s: (s / "m1-20865462-payload-load" / "notes.txt").write_text("x\n"), "extra \\['notes.txt'\\]"),
    (_edit("m2-20865462/meta.txt", "engine encoding: plain", "engine encoding: gzip"), "engine encoding \\['gzip'\\]"),
    # A not-run step must have no run directory.
    (lambda s: [_status(step="run-2-m2-sample", step_lines=STEP2_FAILED)(s),
                (s / "m2-20865462-payload-load" / "raw.jsonl").write_text(m2_record())],
     "directories .*expected \\['bundle', 'm1-20865462-payload-load'\\] \\(and possibly \\['m2-20865462'\\]"),
    # STATUS must agree with itself: the failed step, its line, the steps after it.
    (_status(step_lines=[*STEP3_FAILED[:3], "failed step: 2 m2-sample", "not run: none"]), "STATUS: step 2"),
    (_status(step_lines=[*STEP3_FAILED[:4], "not run: 3 m2-payload-load"]), "STATUS: not run"),
    (_edit("STATUS", f"archive: {FAILED_SESSION_NAME}", "archive: other.tar.gz"), "STATUS: archive"),
    (_edit("STATUS", "status: failed", "status: ok"), "but STATUS says status \\['ok'\\]"),
], ids=["setup failed", "setup failed after the steps were read", "privacy found", "privacy not checked",
        "an ok step's file missing", "an ok step's extra file",
        "an ok step's encoding", "a not-run step's directory", "failed step disagrees", "not run disagrees",
        "another archive name", "status ok"])
def test_a_failed_session_is_refused_whole(tmp_path, repo_session, shares_fake, mutate, match):
    with pytest.raises(si.Stop, match=match) as e:
        do_import(repo_session, make_failed_session_archive(tmp_path, repo_session, mutate))
    assert e.value.code == 2
    assert placed(repo_session) == []


def test_a_failed_session_whose_first_step_failed_places_nothing(tmp_path, repo_session, shares_fake):
    lines = ["step 1: m1-payload-load FAILED", "step 2: m2-sample not run", "step 3: m2-payload-load not run",
             "failed step: 1 m1-payload-load", "not run: 2 m2-sample, 3 m2-payload-load"]
    mutate = lambda s: [_status(step="run-1-m1-payload-load", step_lines=lines)(s),
                        *[shutil.rmtree(s / r) for r in ("m2-20865462", "m2-20865462-payload-load")]]
    with pytest.raises(si.Stop, match='the first step failed.*\n.*--steps "m1-payload m2-sample m2-payload"') as e:
        do_import(repo_session, make_failed_session_archive(tmp_path, repo_session, mutate))
    assert e.value.code == 2
    assert placed(repo_session) == []


def test_a_failed_session_whose_ok_m1_step_is_under_the_floor_is_refused_whole(tmp_path, repo_session):
    # No shares_fake: the real share step reads profiles with 1999 samples
    # under the focus in the ok M1 step and stops with exit 3.
    run = "m1-20865462-payload-load"
    with pytest.raises(si.Stop, match=f"{run}: the share step exited with 3") as e:
        do_import(repo_session, make_failed_session_archive(
            tmp_path, repo_session, lambda s: _profiles_under_the_focus(s / run, 1999, 1999)))
    assert e.value.code == 3
    assert placed(repo_session) == []


def test_a_failed_single_measurement_is_refused_whole(tmp_path, repo, shares_fake):
    _rejected(tmp_path, repo, match="marked this run as failed", name=f"rf-scrape-m1-{STAMP}-FAILED.tar.gz",
              mutate=_edit("STATUS", "status: ok", "status: failed"))


def test_a_failed_m1_step_after_an_ok_m2_step_gets_no_report(tmp_path, repo_session, shares_fake, capsys):
    # A session made with --steps "m2-sample m1-payload" whose M1 step
    # failed with its run directory complete (as after a signal at its end).
    # That directory is not scrubbed, reported or placed, and no M1 table is
    # written: no pprof, benchstat or AIBrix export runs at all.
    lines = ["step 1: m2-sample ok", "step 2: m1-payload-load FAILED", "failed step: 2 m1-payload-load",
             "not run: none"]

    def mutate(s):
        _edit("bundle/BUNDLE", f"step: m1 {PAYLOAD}\nstep: m2 none\nstep: m2 {PAYLOAD}\n",
              f"step: m2 none\nstep: m1 {PAYLOAD}\n")(s)
        shutil.rmtree(s / "m2-20865462-payload-load")
        _status(step="run-2-m1-payload-load", step_lines=lines)(s)
    tools = FakeTools()
    do_import(repo_session, make_session_archive(tmp_path, repo_session, mutate, name=FAILED_SESSION_NAME), tools)
    status_file = FAILED_SESSION_NAME.removesuffix(".tar.gz") + "-status.txt"
    assert placed(repo_session) == ["m2-20865462", status_file]
    assert tools.calls == []
    assert shares_fake["tables"] == []
    out = capsys.readouterr().out
    assert "ignored: m1-20865462-payload-load (the failed step's run directory)" in out
    assert out.rstrip().endswith(f'bench/make-scrape-bundle.sh session {PAYLOAD} --steps "m1-payload"')


def test_a_failed_session_without_an_exit_line_still_prints_the_command(tmp_path, repo_session, shares_fake,
                                                                       capsys):
    do_import(repo_session, make_failed_session_archive(
        tmp_path, repo_session, _edit("STATUS", "exit: 1 (other failure)\n", "")))
    out = capsys.readouterr().out
    assert "not placed: step 3 m2-payload-load FAILED (exit ?); not run: none" in out
    assert out.rstrip().endswith(f'bench/make-scrape-bundle.sh session {PAYLOAD} --steps "m2-payload"')
