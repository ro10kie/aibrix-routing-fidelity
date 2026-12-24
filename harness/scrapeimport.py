"""Import the archive of an M1, M2 or M3 run on the rented machine
(docs/design.md, sections 5.17 and 5.18): check it, make the reports on the
laptop, and place the run under results/scrape/ (a pull request's M1: under
results/scrape/<name>/, see below).

The machine (bench/vm/bootstrap.sh) packs one archive, `rf-scrape-result/...`.
This script, run from the repository root on the laptop:

1. Checks the archive before anything is written: only regular files and
   directories, all under `rf-scrape-result/`, no absolute names, no `..`,
   at most MAX_BYTES in total.
2. Extracts it into a new directory `runs/scrape-import-<archive stem>/`.
3. Checks that `SHA256SUMS` matches every file, that `STATUS` says ok (a
   failed session: see below), that the bundle the machine ran is a commit
   of this repository with the same files, the layout, and each run's
   `meta.txt`.
4. Rewrites the work directory `/opt/scrape-bench/` in the profiles to `<work>/`.
5. Makes the pprof reports with go1.22.6's pprof (the toolchain that built the
   binaries), with `-list` against exports of the two AIBrix commits (the pin
   and main, or a pull request's base and head).
6. Computes the shares (harness/scrapebench.py), checks pprof's sample count
   against Python's, runs benchstat, and writes the table. (A pull request's
   M1 gets no shares: see below.)
7. Scans every file to be placed for paths and names that must not be
   committed, and only then copies the run directories, the table and the
   comparison under results/scrape/. It commits nothing.

`STATUS`, `console.log`, `steps.txt` and `tools.txt` stay in the staging
directory under `runs/` (git-ignored); they are never placed.

An M2 archive (bench/scrape/run-scrape-loop.sh) gets steps 1-3, its own file
set and meta keys, no profiles, pprof reports, shares or benchstat, and then
the table of harness/scrapeloop.py (`table.md` in its run directory), the scan
of step 7 and the placing.

An M3 archive (bench/scrape/run-route-loop.sh, 5.18) gets steps 1-3 as M2,
its own file set (with the directories `startup/` and `stamps/`) and meta
keys, the check that the verdict script harness/routeloop.py is the one the
bundle recorded, and then the table and the upstream text of
harness/routeloop.py (`table.md` and `upstream.md` in its run directory).
Its stamps (`stamps/*.csv.gz`) are scanned decompressed. M3 is never a
session step.

Every M2 run placed here must have run with the fake engine's plain encoding
(amendment E5 of 5.17: the quoted numbers use no gzip). The run directory's
name does not carry the encoding, so a gzip run would land where the quoted
M2 number is read from; the import refuses it, for a single M2 archive and
for each M2 run of a session alike.

A session archive (bench/make-scrape-bundle.sh session) holds the run
directories of several steps, which the machine ran one after another. BUNDLE
lists the steps (`step: <m> <payload path or none>`) and STATUS gives each
one's state (`step <n>: <label> ok`); every step must be ok (for a failed
session, see the next paragraph). Each run directory is checked against its
own measurement's file set and meta keys, and BUNDLE's `m2 encoding:` must
be plain, as each M2 run's is. Then each M1
run gets steps 4-6 and each M2 run its table, as above, and one scan (step 7)
covers everything before anything is placed.

A failed session (a session archive whose name ends in -FAILED) is imported
in part, so that a step that fails late does not cost the steps before it.
This needs all of: STATUS says `status: failed`, `privacy: ok`, and names a
step (not the setup) as `failed step: <n> <label>`; the steps before it are
ok and the steps after it `not run`; and STATUS's `archive:` is this
archive's name. Then only the ok steps are imported, each with every check
of a successful session; the failed step's run directory, if the runner
left one, is ignored (and named), and the not-run steps must have none.
Next to the runs it places `<archive stem>-status.txt`, which quotes the
session's STATUS lines and gives the archive's sha256, and it prints the
command that makes a bundle of the steps that were not placed
(bench/make-scrape-bundle.sh session <payload> --steps "..."). That later
archive is a session of its own; its runs go into their own directories,
and the placing refuses any destination that exists. Anything else that is
-FAILED (the setup, a privacy hit, a single measurement) is refused whole.

A pull request's M1 (bench/make-scrape-bundle.sh pr, docs/design.md 5.19)
is M1 on upstream's sample at two other commits: BUNDLE ends with the lines
`pull request: <name>`, `base: <commit>`, `head: <commit>`,
`head url: <url>` and optionally `head ref: <ref>`, and STATUS repeats the
first three. It is M1 with payload none, never a session. The run
directories are `m1-<base8>` and `m1-<head8>`; the base's meta.txt names
upstream's URL, the head's names upstream's URL (and the ref) if it came
from there, else only "the pull request's fork" (HEAD_SOURCE: a fork's URL
holds a GitHub login and stays in bundle/BUNDLE, which is never placed; see
head_source), and each says its `role:`. The
comparison's columns are `base` and `head`, the table's headings `(base)`
and `(head)`, and everything is placed under results/scrape/<name>/.
Without those lines in BUNDLE, an M1 archive is the pin's and main's.

A pull request's M1 makes no shares (docs/design.md 5.19, P1-D, decided
2026-12-10): M1's groups name functions of the code before the change, and a
head that no longer calls one of them would stop the share step. So its
runs get steps 4 and 5, benchstat and report-meta.txt, but no share step, and
no shares.json or shares-check.txt is placed (each run holds exactly
RUN_FILES | REPORT_FILES); the comparison of base and head stays; and its
table, `m1-table.md`, is harness/scrapebench.py's `pr_table`: each run's
heading with its role, its meta.txt lines and its table of medians, as M1's
table prints them, and nothing of the groups, the shares or their verdicts.
`uv run python -m harness.scrapebench pr-table <run directories>` on the
placed directories gives it byte for byte. In place of the share step's
floor, a pull request's run gets check_pr_floor: meta.txt's count under the
focus reaches MIN_FOCUS_SAMPLES and equals pprof's in floor.txt (exit 3). It
needs no group function; Python's own count of the profile, which the share
step compares as well, is not made.

A pull request's M1 may carry a second benchmark (bench/make-scrape-bundle.sh
pr ... --second-bench <file> <benchmark>, docs/design.md 5.23, P3-B (b)):
BUNDLE's `second benchmark: <file> <benchmark>` after the other pull-request
lines. Each run directory then holds `raw-<benchmark>.txt` as well, and
meta.txt the lines `second benchmark:` (the benchmark, its file, the file's
sha256 and where the base's copy came from), `second binary:`, `second
rounds:` and one `second round <n>:` per round (check_second). The import
checks that both commits ran the same file (the same sha256; the head's own;
the base's own or copied from the head), that each raw file holds
SECOND_ROUNDS results of every sub-benchmark and nothing else, the same
sub-benchmarks at both commits (for a benchmark that
harness.scrapebench.SECOND_BENCHMARKS describes, exactly its own), runs
benchstat of the base's raw file against the head's into
`m1-compare-<benchmark>.txt` and `.csv` beside `m1-compare.txt`, and the
table gets a second part (harness.scrapebench.second_part). The second
benchmark may be in any package, pkg/cache included (the runner builds the
first benchmark's binaries before it copies the file), and its result lines
may carry metrics of its own (b.ReportMetric) beside -benchmem's three units:
in every result of a sub-benchmark, and the same value in every result at
both commits unless the unit ends in `/op`.

A pull request's M1 may also carry a benchmark at the head only
(bench/make-scrape-bundle.sh pr ... --head-bench <file> <benchmark>,
docs/design.md 5.24, P4-E): BUNDLE's `head benchmark: <file> <benchmark>`,
with another name than the second benchmark's. The head's run directory then
holds `raw-<benchmark>.txt` as well, and its meta.txt the lines `head
benchmark:` (the benchmark, its file and the file's sha256), `head binary:`,
`head rounds:` and one `head round <n>:` per round (check_head_bench); the
base's has none of them. The import checks those lines and that the raw file
holds HEAD_ROUNDS results of every sub-benchmark and nothing else, and the
table gets a third part (harness.scrapebench.head_part). The privacy scan
covers these files as the others. Without these lines a pull request's
import is what it was.

When every sub-benchmark of the benchmark at the head only names a mode
(a `mode=` part of its name, as the comparison of bounds of docs/design.md
5.24, R4-L, has `closed` and the three bounds), the import also runs
`benchstat -col /mode raw-<name>.txt` in the head's run directory and places
its output beside the run directories as `m1-compare-<name>-modes.txt`
(harness.scrapebench.modes_compare_name): the modes as columns, the rest of
each name (the payload and the pattern) as rows. The table's third part
names that file. A head benchmark without such names gets no such call, and
its import and table are what they were.

M2 of a pull request (bench/make-scrape-bundle.sh m2pr, docs/design.md
5.24, R4-H) is an M2 archive whose BUNDLE has, after `payload:` (the fixed
M2PR_PAYLOAD), `frames:` (M2PR_FRAMES) and `m2 encoding: plain`, the lines
`pull request: <name>`, `base:`, `variant:`, `head:`, `head url:` and
optionally `head ref:`, in this order; STATUS repeats the first four. It has
one run directory, `m2-scale-<base8>`, with M2's file set; its meta.txt has
the `aibrix <role>:` and `binary <role>:` lines of the three commits in place
of M2's `aibrix:` and `binary:` (check_meta_m2pr: the base from upstream,
the variant and the head from head_source's text, as for M1's head), and
its raw.jsonl the records of the three roles with BUNDLE's commits, each
with the warm-up that meta.txt's settings line states for its interval and
pods: the rule of R4-M (b), which a run outside a smoke must state, or a
smoke's one warm-up of whole seconds for every case (check_m2pr_records). Then harness/scrapeloop.py makes the pull request's
table, the privacy scan looks besides for the head url's owner (a fork's URL
stays in bundle/BUNDLE, which is never placed), and the run is placed under
results/scrape/<name>/. A `frames:` line without this form is refused.

Exit status (as on the machine): 0 done; 1 another failure; 2 a check of the
input or a precondition failed; 3 fewer than MIN_FOCUS_SAMPLES samples under
the focus, or pprof's count differs from Python's; 4 a share disagrees with
pprof's report, or the samples outside the focus whose stacks the profiler
may have cut weigh more than one thousandth of the focus (see
harness/scrapebench.py, "Cut stacks"). Status 4 comes from the share step
only, so a pull request's import never exits with it; status 3 comes from
the share step, or for a pull request's run from check_pr_floor.

The go, pprof, benchstat and AIBrix-export calls all go through one function,
`run_command`, which the tests replace, so the tests need no Go.

Usage: uv run python -m harness.scrapeimport runs/<archive>.tar.gz [--aibrix ../aibrix]
"""

from __future__ import annotations

import argparse
import datetime
import getpass
import gzip
import hashlib
import io
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
from pathlib import Path, PurePosixPath

from harness import pprofscrub, scrapebench, scrapeloop

# The two AIBrix commits, defined once in harness.scrapebench.
PIN, MAIN = scrapebench.PIN, scrapebench.MAIN
# Where a run's AIBrix commit came from, as bench/run-scrape-bench.sh writes
# it after the commit in meta.txt's `aibrix:` line: upstream (the pin, main,
# a pull request's base) or a pull request's fork (its head, from
# bench/vm/bootstrap.sh). The head's text names no URL; see the docstring.
UPSTREAM_URL = "https://github.com/vllm-project/aibrix.git"
UPSTREAM_SOURCE = f"fetched from {UPSTREAM_URL} (depth 1), exported with git archive"
HEAD_SOURCE = "fetched from the pull request's fork (head url in bundle/BUNDLE) (depth 1), exported with git archive"
# A pull request's lines in BUNDLE, in this order (bench/make-scrape-bundle.sh
# pr), then optionally PR_REF_KEY; STATUS repeats the first three.
PR_KEYS = ("pull request", "base", "head", "head url")
PR_REF_KEY = "head ref"
PR_NAME = re.compile(r"pr[0-9]+")
PR_COMMIT = re.compile(r"[0-9a-f]{40}")
# No query, no credentials; `..` is refused on its own (the last part allows dots).
PR_HEAD_URL = re.compile(r"https://github\.com/[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+")
# A plain ref name; `..`, `//`, a trailing `/` or `.` and `.lock` are refused on their own.
PR_HEAD_REF = re.compile(r"refs/[A-Za-z0-9._/-]+")
# A pull request's optional second benchmark (docs/design.md 5.23, P3-B (b)):
# its BUNDLE line, the meta.txt lines the runner writes for it, and its rounds
# (bench/run-scrape-bench.sh, SECOND_ROUNDS).
SECOND_KEY = "second benchmark"
# Every part of the path begins with a letter or a digit, as the maker checks.
SECOND_LINE = re.compile(r"((?:[A-Za-z0-9][A-Za-z0-9_.-]*/)+[A-Za-z0-9][A-Za-z0-9_.-]*_test\.go) (Benchmark[A-Za-z0-9_]+)")
SECOND_META_KEYS = ("second benchmark", "second binary", "second rounds")
SECOND_ROUNDS = 10
# A pull request's optional benchmark at the head only (docs/design.md 5.24,
# P4-E): its BUNDLE line (of SECOND_LINE's form), the head's meta.txt lines
# for it, and its rounds (bench/run-scrape-bench.sh, HEAD_ROUNDS).
HEAD_BENCH_KEY = "head benchmark"
HEAD_META_KEYS = ("head benchmark", "head binary", "head rounds")
HEAD_ROUNDS = 10
# M2 of a pull request (docs/design.md 5.24, R4-H; bench/make-scrape-bundle.sh
# m2pr): its lines in BUNDLE, in this order (then optionally PR_REF_KEY;
# STATUS repeats the first four), its fixed payload and frames (bundled,
# tracked), its measurement line, and the keys its meta.txt has once
# (bench/scrape/run-scrape-loop.sh in pull-request mode).
M2PR_KEYS = ("pull request", "base", "variant", "head", "head url")
M2PR_ROLES = ("base", "variant", "head")
M2PR_PAYLOAD = "bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt"
M2PR_FRAMES = "bench/testdata/vllm-0.34-cpu-metrics-2/load.jsonl.xz"
M2PR_MEASUREMENT = "M2 of a pull request,"
META_KEYS_M2PR = (
    "measurement", "aibrix base", "aibrix variant", "aibrix head", "added", "harness", "payload", "frames",
    "workloads", "go", "binary base", "binary variant", "binary head", "fake engine", "machine", "os", "kernel",
    "gce", "unset variables", "engine encoding", "settings", "clock ticks", "allocations", "heap", "done")
# The warm-up of a case of M2 of a pull request (docs/design.md 5.24, R4-M
# (b)): 5 s, but at 1,000 ms 30 s with 500 pods and 60 s with 1,000, as
# bench/scrape/run-scrape-loop.sh's warmup_of gives it and its settings line
# states it. A run outside a smoke always states this rule; a smoke may state
# one warm-up for every case instead ("warm-up <seconds>s").
M2PR_WARMUP_RULE = "warm-up 5s, but at 1000 ms 30s with 500 pods and 60s with 1000 pods (R4-M (b))"
M2PR_WARMUP_FIXED = re.compile(r"; warm-up (\d+)s; ")


def m2pr_warmup_s(interval_ms: int, pods: int) -> float:
    """The rule's warm-up in seconds for a case of this interval and pods."""
    return {(1000, 500): 30.0, (1000, 1000): 60.0}.get((interval_ms, pods), 5.0)


MODULE = "github.com/vllm-project/aibrix"
# The toolchain that built the binaries on the machine; its pprof reads them.
PPROF_TOOLCHAIN = "go1.22.6"
# benchstat at a fixed version. Its go.mod needs go 1.26 or later, so it runs
# with the laptop's own Go (GOTOOLCHAIN=local), not with go1.22.6.
BENCHSTAT = "golang.org/x/perf/cmd/benchstat@v0.0.0-20261117185222-4febdb082b2c"
BENCHSTAT_MIN_GO = (1, 26)
# The functions the line-level reports show: the group functions of items 1,
# 2 and 4, two functions section 5.17 names inside items 2 and 4, and the two
# functions it names on their own.
LIST = (r"pkg/metrics\.(GetHistogramValue|\(\*HistogramMetricValue\)\.GetPercentile"
        r"|\(\*histogramCollector\)\.Set|buildMetricLabels|DefaultMetricLabels"
        r"|orderedGaugeLabelValues|mergeEngineSeries|mergeFamilyEngines"
        r"|defaultIncrementCounterMetric|\(\*EngineMetricsFetcher\)\.fetchTypedMetrics)$")

PREFIX = "rf-scrape-result"
MAX_BYTES = 200 * 2**20
# The machine's work directory. Profiles name the test binary by its path.
WORK_DIR = "/opt/scrape-bench/"
WORK_REPLACEMENT = "<work>/"

# What the archive holds at its top, besides the run directories. tools.txt is
# allowed but not required: the machine writes it only when it installed
# packages.
TOP_FILES = {"STATUS", "SHA256SUMS", "steps.txt", "console.log", "machine.txt", "lscpu.txt"}
TOP_OPTIONAL = {"tools.txt"}
BUNDLE_FILES = {"BUNDLE", "SHA256SUMS"}
# What one M1 run directory holds (bench/run-scrape-bench.sh).
RUN_FILES = {"meta.txt", "lscpu.txt", "raw.txt", "startup-log.txt", "bench-profile.txt",
             "profile-stderr.txt", "floor.txt", "cpu.pprof", "mem.pprof"}
# What the laptop adds to every M1 run directory: the pprof reports
# (make_reports), benchstat's output and report-meta.txt.
REPORT_FILES = {"cpu.txt", "cpu.focus.txt", "mem.txt", "mem.focus.txt", "cpu.list.txt", "mem.list.txt",
                "list-meta.txt", "benchstat.txt", "benchstat.csv", "report-meta.txt"}
# What the share step adds besides, for M1 at the pin and main and on a
# payload. A pull request's run has no share step, so a placed one holds
# exactly RUN_FILES | REPORT_FILES (docs/design.md 5.19, P1-D).
SHARE_FILES = {"shares.json", "shares-check.txt"}
# What one M2 run directory holds (bench/scrape/run-scrape-loop.sh);
# engine-log.txt is normally empty.
RUN_FILES_M2 = {"meta.txt", "lscpu.txt", "raw.jsonl", "startup-log.txt", "engine-log.txt"}
# What one M3 run directory holds (bench/scrape/run-route-loop.sh); a name
# ending in "/" is a directory, whose files are checked by M3_DIR_FILES.
RUN_FILES_M3 = {"meta.txt", "lscpu.txt", "order.txt", "probes.txt", "checks.txt", "raw-test.jsonl",
                "raw-sender.jsonl", "raw-runner.jsonl", "startup/", "stamps/", "engine-log.txt", "redis.txt",
                "runner-log.txt"}
# The files M3's directories may hold: per window, its start-up lines (and
# for a stopped or voided window its last 200 lines), and its stamps.
M3_DIR_FILES = {"startup": re.compile(r"[a-z0-9-]+(\.tail)?\.txt"), "stamps": re.compile(r"[a-z0-9-]+\.csv\.gz")}
# The steps a session may list (bench/make-scrape-bundle.sh), as
# (measurement, whether it reads the bundle's payload): M1 on the payload,
# M2 on upstream's sample, M2 on the payload.
SESSION_STEP_KINDS = {("m1", True), ("m2", False), ("m2", True)}
# Keys every meta.txt has exactly once (docs/design.md 5.17's fixed keys).
COMMON_META_KEYS = ("measurement", "aibrix", "harness", "payload", "go", "binary", "machine", "os",
                    "kernel", "gce", "unset variables", "done")
# M1's own keys besides.
META_KEYS = COMMON_META_KEYS + ("rounds", "profile", "profile focus samples (pprof)")
# M3's own keys besides (code design 5.8).
META_KEYS_M3 = COMMON_META_KEYS + (
    "verdict script", "engine encoding", "served", "cpuidle", "clock source", "layout", "cfs bandwidth slice us",
    "redis", "settings", "rate", "timeline", "seeds", "order", "klog", "prompt pool", "journal",
    "kv critical free", "idle")
# The verdict script of M3, recorded in BUNDLE and meta.txt by its sha256.
VERDICT_SCRIPT = "harness/routeloop.py"
GO_LINE = "go version go1.22.6 linux/amd64"
FLOOR_KEY = "profile focus samples (pprof)"


class Stop(Exception):
    """The import stops; `code` is the exit status."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def run_command(cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None
                ) -> subprocess.CompletedProcess:
    """Run a command (an argument list, no shell) and return its result, with
    stdout and stderr as bytes. `env` adds to the current environment. The
    tests replace this function."""
    try:
        return subprocess.run(cmd, cwd=cwd, env={**os.environ, **(env or {})},
                              capture_output=True, check=True)
    except subprocess.CalledProcessError as e:
        tail = e.stderr.decode("utf-8", "replace").strip().splitlines()[-5:]
        raise Stop(1, f"{' '.join(cmd[:4])} ... failed (exit {e.returncode}):\n" + "\n".join(tail))


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    """git in this repository. Always real, never replaced: the bundle check
    must read this repository's own history."""
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True)


def _fields(text: str) -> dict[str, list[str]]:
    """The `key: value` lines of a STATUS, BUNDLE or meta.txt file, as
    key -> every value it has (a key can appear more than once)."""
    out: dict[str, list[str]] = {}
    for line in text.splitlines():
        m = re.match(r"^([^:]+):(?: (.*))?$", line)
        if m:
            out.setdefault(m.group(1), []).append((m.group(2) or "").strip())
    return out


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- 1. The archive's members, before anything is written ---------------------

def check_members(archive: Path) -> None:
    with tarfile.open(archive, "r:gz") as tar:
        members = tar.getmembers()
    total = 0
    for m in members:
        name = m.name.rstrip("/")
        if name.startswith("/") or ".." in PurePosixPath(name).parts:
            raise Stop(2, f"archive member {m.name!r}: absolute or with '..'")
        if name != PREFIX and not name.startswith(PREFIX + "/"):
            raise Stop(2, f"archive member {m.name!r}: not under {PREFIX}/")
        # Only regular files and directories: a link could point outside the
        # staging directory, and a device or FIFO has no business here.
        if not (m.isreg() or m.isdir()):
            raise Stop(2, f"archive member {m.name!r}: not a regular file or directory")
        total += m.size
    if total > MAX_BYTES:
        raise Stop(2, f"archive holds {total} bytes, more than {MAX_BYTES}")


# --- 2. Extract into a new staging directory ---------------------------------

def archive_stem(archive: Path) -> str:
    name = archive.name
    if not name.endswith(".tar.gz"):
        raise Stop(2, f"{name}: expected a .tar.gz archive")
    return name[: -len(".tar.gz")]


def extract(archive: Path, staging: Path) -> Path:
    if staging.exists():
        raise Stop(2, f"{staging} exists: remove it to import this archive again")
    staging.mkdir(parents=True)
    with tarfile.open(archive, "r:gz") as tar:
        # filter="data" refuses links, absolute names and special files a
        # second time, and drops owners and odd permissions.
        tar.extractall(staging, filter="data")
    return staging / PREFIX


# --- 3. Integrity: SHA256SUMS against every file ------------------------------

def check_integrity(stage: Path) -> None:
    if not (stage / "SHA256SUMS").is_file():
        raise Stop(2, "the archive has no SHA256SUMS")
    sums: dict[str, str] = {}
    for line in (stage / "SHA256SUMS").read_text().splitlines():
        m = re.fullmatch(r"([0-9a-f]{64}) [ *](.+)", line)
        if not m:
            raise Stop(2, f"SHA256SUMS: unreadable line {line!r}")
        path = m.group(2).removeprefix("./")  # `find .` writes ./ before each name
        if path in sums:
            raise Stop(2, f"SHA256SUMS: {path} listed twice")
        sums[path] = m.group(1)
    on_disk = {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()}
    on_disk.discard("SHA256SUMS")
    if set(sums) != on_disk:
        missing, extra = sorted(set(sums) - on_disk), sorted(on_disk - set(sums))
        raise Stop(2, f"SHA256SUMS: files listed but missing {missing}, files not listed {extra}")
    for path, digest in sums.items():
        if _sha256((stage / path).read_bytes()) != digest:
            raise Stop(2, f"SHA256SUMS: {path} does not match")


# --- 4. STATUS ----------------------------------------------------------------

def read_status(stage: Path, archive_name: str) -> tuple[dict[str, list[str]], bool]:
    """STATUS's fields, and whether this is a failed session to be imported
    in part (see the module's docstring). Every other failed archive stops
    here."""
    failed = "-FAILED" in archive_name
    if not (stage / "STATUS").is_file():
        raise Stop(2, f"{archive_name}: the machine marked this run as failed" if failed
                   else "the archive has no STATUS")
    status = _fields((stage / "STATUS").read_text())
    # Only a session can be imported in part: a single measurement is one
    # step, so a failed one has nothing that finished.
    if failed and status.get("measurement") != ["session"]:
        raise Stop(2, f"{archive_name}: the machine marked this run as failed")
    if not failed and status.get("status") != ["ok"]:
        raise Stop(2, f"STATUS: status {status.get('status')}, step {status.get('step')}, "
                      f"exit {status.get('exit')}")
    # One `privacy: ok` line; a hit is one `privacy: FOUND ...` line each. A
    # hit refuses a failed session whole too, whichever file it is in.
    if status.get("privacy") != ["ok"]:
        prefix = f"{archive_name}: the machine marked this run as failed; " if failed else ""
        raise Stop(2, f"{prefix}STATUS: privacy {status.get('privacy')}")
    if failed:
        check_failed_session(status, archive_name)
    # A hit in the console log only does not fail the run (the console log is
    # never placed), but the owner should see it.
    print(f"console privacy on the machine: {', '.join(status.get('console privacy', ['?']))}")
    if status.get("measurement") not in (["m1"], ["m2"], ["m3"], ["session"]):
        raise Stop(2, f"STATUS: measurement {status.get('measurement')}")
    return status, failed


def check_failed_session(status: dict[str, list[str]], archive_name: str) -> None:
    """A failed session may be imported in part only if a step failed (not
    the setup) and STATUS names this archive. Which steps are ok is checked
    against BUNDLE later, by read_steps."""
    if status.get("status") != ["failed"]:
        # The machine names an archive -FAILED with `status: ok` only for a
        # privacy hit, which read_status has refused already.
        raise Stop(2, f"{archive_name}: the machine marked this run as failed, but STATUS says "
                      f"status {status.get('status')}")
    failed_step = status.get("failed step", [])
    if len(failed_step) != 1 or not re.fullmatch(r"\d+ \S+", failed_step[0]):
        raise Stop(2, f"{archive_name}: the machine marked this run as failed, in {failed_step} "
                      f"(exit {status.get('exit')}), not in a step: nothing of it is imported")
    if status.get("archive") != [archive_name]:
        raise Stop(2, f"STATUS: archive {status.get('archive')}, but this archive is {archive_name!r}")


# --- 5. Bundle trace: the scripts the machine ran are committed here ----------

def check_bundle(stage: Path, repo: Path, status: dict[str, list[str]]) -> tuple[str, str, dict[str, list[str]]]:
    """Return the bundle's commit, its payload path ("" for upstream's
    sample), and BUNDLE's fields (for a session's steps)."""
    bundle_dir = stage / "bundle"
    if not bundle_dir.is_dir() or {p.name for p in bundle_dir.iterdir()} != BUNDLE_FILES:
        raise Stop(2, f"bundle/ must hold exactly {sorted(BUNDLE_FILES)}")
    bundle = _fields((bundle_dir / "BUNDLE").read_text())
    commit = (bundle.get("repository commit") or [""])[0]
    if [commit] != status.get("bundle commit"):
        raise Stop(2, f"bundle commit: STATUS says {status.get('bundle commit')}, BUNDLE says {commit!r}")
    if bundle.get("measurements") != status.get("measurement"):
        raise Stop(2, f"BUNDLE: measurements {bundle.get('measurements')}, STATUS says "
                      f"{status.get('measurement')}")
    payload = (bundle.get("payload") or ["?"])[0]
    if [payload] != status.get("payload"):
        raise Stop(2, f"payload: STATUS says {status.get('payload')}, BUNDLE says {payload!r}")
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or _git(repo, "cat-file", "-e", f"{commit}^{{commit}}").returncode:
        raise Stop(2, f"bundle commit {commit!r} is not a commit of this repository")
    for line in (bundle_dir / "SHA256SUMS").read_text().splitlines():
        m = re.fullmatch(r"([0-9a-f]{64}) [ *](.+)", line)
        if not m:
            raise Stop(2, f"bundle/SHA256SUMS: unreadable line {line!r}")
        shown = _git(repo, "show", f"{commit}:{m.group(2)}")
        if shown.returncode or _sha256(shown.stdout) != m.group(1):
            raise Stop(2, f"bundle file {m.group(2)} differs from commit {commit[:8]}")
    return commit, "" if payload == "none" else payload, bundle


def head_source(url: str, ref: str) -> str:
    """Where a pull request's head came from, as its meta.txt `aibrix:` line
    says it after the commit (bench/vm/bootstrap.sh's head_source is the
    same): upstream by name, with the ref if any; a fork, whose URL and
    branch may name its owner, only as HEAD_SOURCE."""
    if url != UPSTREAM_URL:
        return HEAD_SOURCE
    if ref:
        return f"fetched from {UPSTREAM_URL} as {ref} (depth 1), exported with git archive"
    return UPSTREAM_SOURCE


def read_pull_request(bundle: dict[str, list[str]], status: dict[str, list[str]]) -> dict[str, str] | None:
    """A pull request's name, base, head and the head's source text (see
    head_source) from BUNDLE, or None for an archive without its lines (the
    pin and main). The checks are the maker's and the machine's: all four
    lines or none, each once, and at most one head ref; M1 on upstream's
    sample only; two commits whose run directories differ; a GitHub URL with
    no query or credentials; a plain refs/ name. STATUS must name the same
    pull request, base and head. The URL is not returned: nothing placed may
    hold a fork's.

    A BUNDLE or STATUS with a `variant:` line is M2 of a pull request:
    read_m2_pull_request. A `frames:` line belongs to it only."""
    if "variant" in bundle or "variant" in status:
        return read_m2_pull_request(bundle, status)
    if "frames" in bundle:
        raise Stop(2, "BUNDLE: a frames line without an M2 pull request (its variant line)")
    present = [k for k in PR_KEYS if k in bundle]
    if not present:
        if any(k in status for k in PR_KEYS[:3]):
            raise Stop(2, f"STATUS names a pull request ({status.get('pull request')}), BUNDLE does not")
        if PR_REF_KEY in bundle:
            raise Stop(2, "BUNDLE: a head ref without a pull request")
        if SECOND_KEY in bundle:
            raise Stop(2, "BUNDLE: a second benchmark without a pull request")
        if HEAD_BENCH_KEY in bundle:
            raise Stop(2, "BUNDLE: a head benchmark without a pull request")
        return None
    if present != list(PR_KEYS) or any(len(bundle[k]) != 1 for k in PR_KEYS):
        raise Stop(2, f"BUNDLE: a pull request needs each of {list(PR_KEYS)} once; it has "
                      + ", ".join(f"{k} x{len(bundle.get(k, []))}" for k in PR_KEYS))
    name, base, head, url = (bundle[k][0] for k in PR_KEYS)
    if not PR_NAME.fullmatch(name):
        raise Stop(2, f"BUNDLE: pull request {name!r}, expected pr<number>")
    for key, c in (("base", base), ("head", head)):
        if not PR_COMMIT.fullmatch(c):
            raise Stop(2, f"BUNDLE: {key} {c!r} is not a 40-character lowercase commit hash")
    # The run directories are m1-<first 8 characters>.
    if base[:8] == head[:8]:
        raise Stop(2, f"BUNDLE: base and head share their first 8 characters {base[:8]!r} "
                      "(the same run directory)")
    # The URL is not printed: it holds the fork owner's login.
    if not PR_HEAD_URL.fullmatch(url) or ".." in url:
        raise Stop(2, "BUNDLE: head url is not https://github.com/<owner>/<repository> "
                      "(no query, no credentials, no '..')")
    # Nor the ref: a fork's branch may be named after its owner.
    refs = bundle.get(PR_REF_KEY, [])
    if len(refs) > 1:
        raise Stop(2, f"BUNDLE: {len(refs)} head ref lines")
    ref = refs[0] if refs else ""
    if refs and (not PR_HEAD_REF.fullmatch(ref) or ".." in ref or "//" in ref
                 or ref.endswith(("/", ".", ".lock"))):
        raise Stop(2, "BUNDLE: head ref is not refs/<name> (no '..' or '//', not ending in '/', '.' or '.lock')")
    if bundle.get("measurements") != ["m1"] or bundle.get("payload") != ["none"]:
        raise Stop(2, f"BUNDLE: a pull request is M1 on upstream's sample only; measurements "
                      f"{bundle.get('measurements')}, payload {bundle.get('payload')}")
    for key, want in zip(PR_KEYS[:3], (name, base, head)):
        if status.get(key) != [want]:
            raise Stop(2, f"STATUS: {key} {status.get(key)}, BUNDLE says {want!r}")
    pr = {"name": name, "base": base, "head": head, "head_source": head_source(url, ref)}
    # The second benchmark, if any: once, as the maker writes it.
    seconds = bundle.get(SECOND_KEY, [])
    if len(seconds) > 1:
        raise Stop(2, f"BUNDLE: {len(seconds)} second benchmark lines")
    if seconds:
        m = SECOND_LINE.fullmatch(seconds[0])
        if not m or ".." in seconds[0] or "//" in seconds[0]:
            raise Stop(2, f"BUNDLE: second benchmark {seconds[0]!r} is not "
                          "'<path>/<name>_test.go Benchmark<name>'")
        pr["second_file"], pr["second_name"] = m.group(1), m.group(2)
    # The benchmark at the head only, if any: once, of the same form, with
    # another name than the second benchmark's.
    heads = bundle.get(HEAD_BENCH_KEY, [])
    if len(heads) > 1:
        raise Stop(2, f"BUNDLE: {len(heads)} head benchmark lines")
    if heads:
        m = SECOND_LINE.fullmatch(heads[0])
        if not m or ".." in heads[0] or "//" in heads[0]:
            raise Stop(2, f"BUNDLE: head benchmark {heads[0]!r} is not '<path>/<name>_test.go Benchmark<name>'")
        if m.group(2) == pr.get("second_name"):
            raise Stop(2, f"BUNDLE: head benchmark {m.group(2)} is the second benchmark too")
        pr["head_bench_file"], pr["head_bench_name"] = m.group(1), m.group(2)
    return pr


def read_m2_pull_request(bundle: dict[str, list[str]], status: dict[str, list[str]]) -> dict[str, str]:
    """M2 of a pull request (see the docstring): its name, the three commits
    and the variant's and the head's source text (head_source; both come
    from the head url), with "variant" as the mark of this kind. The checks
    are the maker's: all five lines, each once and in their order, at most
    one head ref; M2 with the fixed payload, frames and plain encoding, no
    benchmark lines of M1; three commits whose first 8 characters differ (each
    has its own binary); the URL and the ref as for M1. STATUS must name the
    same pull request and commits. The URL is not returned."""
    present = [k for k in bundle if k in M2PR_KEYS]  # in BUNDLE's order
    if present != list(M2PR_KEYS) or any(len(bundle[k]) != 1 for k in M2PR_KEYS):
        raise Stop(2, f"BUNDLE: M2 of a pull request needs each of {list(M2PR_KEYS)} once, in this order; it has "
                      + ", ".join(f"{k} x{len(bundle.get(k, []))}" for k in M2PR_KEYS))
    name, base, variant, head, url = (bundle[k][0] for k in M2PR_KEYS)
    if not PR_NAME.fullmatch(name):
        raise Stop(2, f"BUNDLE: pull request {name!r}, expected pr<number>")
    commits = {"base": base, "variant": variant, "head": head}
    for key, c in commits.items():
        if not PR_COMMIT.fullmatch(c):
            raise Stop(2, f"BUNDLE: {key} {c!r} is not a 40-character lowercase commit hash")
    # Each commit's binary is cache-<first 8 characters>.test.
    if len({c[:8] for c in commits.values()}) != 3:
        raise Stop(2, "BUNDLE: base, variant and head do not differ in their first 8 characters")
    # The variant and the head come from a fork (the maker's and the
    # machine's rule): the variant is fetched by its hash, and both meta.txt
    # lines name the fork.
    if url == UPSTREAM_URL:
        raise Stop(2, "BUNDLE: a pull request's M2 takes its head url from a fork, not from upstream")
    # The URL and the ref are not printed: they may name the fork's owner.
    if not PR_HEAD_URL.fullmatch(url) or ".." in url:
        raise Stop(2, "BUNDLE: head url is not https://github.com/<owner>/<repository> "
                      "(no query, no credentials, no '..')")
    refs = bundle.get(PR_REF_KEY, [])
    if len(refs) > 1:
        raise Stop(2, f"BUNDLE: {len(refs)} head ref lines")
    ref = refs[0] if refs else ""
    if refs and (not PR_HEAD_REF.fullmatch(ref) or ".." in ref or "//" in ref
                 or ref.endswith(("/", ".", ".lock"))):
        raise Stop(2, "BUNDLE: head ref is not refs/<name> (no '..' or '//', not ending in '/', '.' or '.lock')")
    for key, want in (("measurements", "m2"), ("payload", M2PR_PAYLOAD), ("frames", M2PR_FRAMES),
                      ("m2 encoding", M2_ENCODING)):
        if bundle.get(key) != [want]:
            raise Stop(2, f"BUNDLE: M2 of a pull request needs {key} {want!r}; it has {bundle.get(key)}")
    for key in (SECOND_KEY, HEAD_BENCH_KEY):
        if key in bundle:
            raise Stop(2, f"BUNDLE: a {key} line in M2 of a pull request")
    for key, want in zip(M2PR_KEYS[:4], (name, base, variant, head)):
        if status.get(key) != [want]:
            raise Stop(2, f"STATUS: {key} {status.get(key)}, BUNDLE says {want!r}")
    return {"name": name, **commits, "head_source": head_source(url, ref)}


def fork_patterns(bundle: dict[str, list[str]]) -> list[tuple[str, re.Pattern]]:
    """For M2 of a pull request: the privacy scan's patterns of its head url,
    the URL's `github.com/<owner>` and the owner as a whole word, unless the
    URL is upstream's. A placed file must hold neither (the docstring)."""
    url = bundle["head url"][0]
    owner = url.split("/")[3]
    if owner.lower() == UPSTREAM_URL.split("/")[3]:
        return []
    patterns = [("the head url", re.compile(re.escape(f"github.com/{owner}"), re.I))]
    if len(owner) >= 3:
        patterns.append(("the head url's owner", whole_word(owner)))
    return patterns


def check_meta_m2pr(run: Path, pr: dict[str, str], bundle_commit: str) -> None:
    """The meta.txt of M2 of a pull request: each of META_KEYS_M2PR once; the
    measurement; the three `aibrix <role>:` lines, the base from upstream
    and the variant and the head from head_source's text; the three
    `binary <role>:` lines and the fake engine's; go1.22.6; the harness is
    the bundle commit; the fixed payload and frames; a done line."""
    meta = _fields((run / "meta.txt").read_text())
    for key in META_KEYS_M2PR:
        if len(meta.get(key, [])) != 1:
            raise Stop(2, f"{run.name}/meta.txt: {key!r} appears {len(meta.get(key, []))} times, expected once")
    value = {key: meta[key][0] for key in META_KEYS_M2PR}
    if not value["measurement"].startswith(M2PR_MEASUREMENT):
        raise Stop(2, f"{run.name}/meta.txt: measurement {value['measurement']!r}, expected {M2PR_MEASUREMENT!r}...")
    for role in M2PR_ROLES:
        want = f"{pr[role]}, {UPSTREAM_SOURCE if role == 'base' else pr['head_source']}"
        if value[f"aibrix {role}"] != want:
            raise Stop(2, f"{run.name}/meta.txt: aibrix {role} {value[f'aibrix {role}']!r}, expected {want!r}")
        if not re.fullmatch(rf"{pr[role][:8]} go1\.22\.6, sha256 [0-9a-f]{{64}}", value[f"binary {role}"]):
            raise Stop(2, f"{run.name}/meta.txt: binary {role} {value[f'binary {role}']!r}, expected "
                          f"{pr[role][:8]} go1.22.6 with its sha256")
    if not re.fullmatch(r"go1\.22\.6, sha256 [0-9a-f]{64}", value["fake engine"]):
        raise Stop(2, f"{run.name}/meta.txt: fake engine {value['fake engine']!r}, expected go1.22.6 with its sha256")
    if not value["go"].startswith(GO_LINE):
        raise Stop(2, f"{run.name}/meta.txt: go {value['go']!r}, expected {GO_LINE!r}")
    if value["harness"] != bundle_commit:
        raise Stop(2, f"{run.name}/meta.txt: harness {value['harness']!r} is not the bundle commit")
    for key, want in (("payload", M2PR_PAYLOAD), ("frames", M2PR_FRAMES)):
        if not value[key].startswith(want + ", "):
            raise Stop(2, f"{run.name}/meta.txt: {key} {value[key][:80]!r}, expected {want}, ...")
    if not value["done"]:
        raise Stop(2, f"{run.name}/meta.txt: empty done")


def check_m2pr_records(run: Path, pr: dict[str, str]) -> None:
    """raw.jsonl of M2 of a pull request: records of rfPRResult
    (scrapeloop.load_pr), whose roles have BUNDLE's commits, and each with
    the warm-up that meta.txt's settings line states for its interval and
    pods: the rule of R4-M (b), which a run outside a smoke must state, or a
    smoke's one warm-up for every case."""
    try:
        records = scrapeloop.load_pr(run / "raw.jsonl")
    except ValueError as e:
        raise Stop(2, f"{run.name}/raw.jsonl: {e}")
    commits = scrapeloop.pr_commits(records)
    want = {role: pr[role] for role in M2PR_ROLES}
    if commits != want:
        raise Stop(2, f"{run.name}/raw.jsonl: the roles' commits are {commits}, BUNDLE says {want}")
    meta = _fields((run / "meta.txt").read_text())
    settings = (meta.get("settings") or [""])[0]
    fixed = M2PR_WARMUP_FIXED.search(settings)
    if M2PR_WARMUP_RULE in settings:
        warmup = m2pr_warmup_s
    elif fixed and "smoke" in meta:
        warmup = lambda interval_ms, pods, s=float(fixed.group(1)): s  # noqa: E731
    else:
        raise Stop(2, f"{run.name}/meta.txt: the settings line states neither the warm-up rule "
                      f"{M2PR_WARMUP_RULE!r} nor, in a smoke, one warm-up for every case")
    for r in records:
        if r["warmup_s"] != warmup(r["interval_ms"], r["pods"]):
            raise Stop(2, f"{run.name}/raw.jsonl: round {r['round']}, interval {r['interval_ms']} ms, "
                          f"{r['workload']}, {r['pods']} pods, {r['role']}: warm-up {r['warmup_s']} s, "
                          f"the settings line gives {warmup(r['interval_ms'], r['pods'])} s")


def pr_roles(pr: dict[str, str]) -> dict[str, str]:
    """Run directory name -> role, base first."""
    return {f"m1-{pr['base'][:8]}": "base", f"m1-{pr['head'][:8]}": "head"}


def step_label(measurement: str, payload: str) -> str:
    """A step's short name, as bench/vm/bootstrap.sh writes it into STATUS:
    m1-<payload base>, m2-sample, m2-<payload base>."""
    return f"{measurement}-{payload_base(payload) if payload else 'sample'}"


def read_steps(status: dict[str, list[str]], bundle: dict[str, list[str]], payload: str,
               failed: bool = False) -> tuple[list[tuple[str, str]], int]:
    """The steps of the archive, in order, as (measurement, payload path or
    ""), and the number of the failed step (0 if none failed). A single
    measurement is one step. A session's steps come from BUNDLE's `step:`
    lines; each must be a known step, listed once, and STATUS must name each
    one, in the same order, and no other: as ok, or, for a failed session
    (`failed`), the steps before the failed one as ok, it as FAILED, and the
    steps after it as not run, as its `not run:` line lists them."""
    measurement = status["measurement"][0]
    if measurement != "session":
        return [(measurement, payload)], 0
    steps: list[tuple[str, str]] = []
    for line in bundle.get("step", []):
        m, _, p = line.partition(" ")
        p = "" if p == "none" else p
        if (m, bool(p)) not in SESSION_STEP_KINDS or (p and p != payload):
            raise Stop(2, f"BUNDLE: unknown step {line!r}")
        if (m, p) in steps:
            raise Stop(2, f"BUNDLE: step {line!r} is listed twice")
        steps.append((m, p))
    if not steps:
        raise Stop(2, "BUNDLE: a session with no steps")
    # The failed step, as check_failed_session has read its form: `<n> <label>`.
    failed_at = 0
    if failed:
        number, label = status["failed step"][0].split(" ")
        failed_at = int(number)
        if not 1 <= failed_at <= len(steps) or label != step_label(*steps[failed_at - 1]):
            raise Stop(2, f"STATUS: failed step {status['failed step'][0]!r} is not a step that BUNDLE lists")
    for i, (m, p) in enumerate(steps, 1):
        state = "ok" if not failed_at or i < failed_at else "FAILED" if i == failed_at else "not run"
        want = f"{step_label(m, p)} {state}"
        if status.get(f"step {i}") != [want]:
            raise Stop(2, f"STATUS: step {i} is {status.get(f'step {i}')}, expected [{want!r}]")
    extra = sorted(k for k in status if re.fullmatch(r"step \d+", k) and int(k.split()[1]) > len(steps))
    if extra:
        raise Stop(2, f"STATUS names steps that BUNDLE does not list: {extra}")
    if failed_at:
        # The machine's `not run:` line: "<n> <label>, ..." or "none".
        later = ", ".join(f"{i} {step_label(m, p)}" for i, (m, p) in enumerate(steps, 1) if i > failed_at)
        if status.get("not run") != [later or "none"]:
            raise Stop(2, f"STATUS: not run {status.get('not run')}, expected [{later or 'none'!r}]")
    return steps, failed_at


def maker_step_name(measurement: str, payload: str) -> str:
    """A step's name for bench/make-scrape-bundle.sh --steps: m1-payload,
    m2-sample or m2-payload (STATUS's label names the payload instead)."""
    return f"{measurement}-{'payload' if payload else 'sample'}"


# The only engine encoding an M2 run placed under results/ may have
# (amendment E5): the fake engine sends the payload uncompressed, as the vLLM
# engine M4 measured did. The runner's gzip switch is not used for quoted numbers.
M2_ENCODING = "plain"


def session_encoding(bundle: dict[str, list[str]], steps: list[tuple[str, str]]) -> str:
    """BUNDLE's `m2 encoding:`, which a session with an M2 step must have,
    and which must be plain (amendment E5); "" for a session without an M2
    step and for a single bundle (a single M2 bundle records none: its
    encoding is only in the run's meta.txt, which check_encoding reads)."""
    if bundle.get("measurements") != ["session"] or not any(m == "m2" for m, _ in steps):
        return ""
    value = bundle.get("m2 encoding")
    if value != [M2_ENCODING]:
        raise Stop(2, f"BUNDLE: m2 encoding {value}, expected {M2_ENCODING} for a session with an M2 step "
                      f"(amendment E5: M2's quoted numbers use no gzip)")
    return value[0]


# --- 6. Layout and meta -------------------------------------------------------

def payload_base(payload: str) -> str:
    """`bench/testdata/.../payload-load.txt` -> `payload-load`."""
    return PurePosixPath(payload).name.removesuffix(".txt")


def expected_runs(payload: str, measurement: str = "m1", pr: dict[str, str] | None = None) -> dict[str, str]:
    """Run directory name -> the AIBrix commit it measured. M1 measures
    upstream's sample at the pin and at main (a pull request's: at its base
    and head, in that order), and a captured payload at main only; M2 and M3
    run at main only (M3 takes no payload). M2 of a pull request has one run
    directory, named by its base, for its three commits."""
    if pr and pr.get("variant"):
        return {f"m2-scale-{pr['base'][:8]}": pr["base"]}
    if pr:
        return {name: pr[role] for name, role in pr_roles(pr).items()}
    if measurement == "m3":
        return {f"m3-{MAIN[:8]}": MAIN}
    if measurement == "m2":
        return {f"m2-{MAIN[:8]}" + (f"-{payload_base(payload)}" if payload else ""): MAIN}
    if payload:
        return {f"m1-{MAIN[:8]}-{payload_base(payload)}": MAIN}
    return {f"m1-{PIN[:8]}": PIN, f"m1-{MAIN[:8]}": MAIN}


def runs_of_steps(steps: list[tuple[str, str]], pr: dict[str, str] | None = None) -> dict[str, tuple[str, str]]:
    """Run directory name -> (measurement, AIBrix commit), over every step
    (a pull request's archive has one step, M1)."""
    runs: dict[str, tuple[str, str]] = {}
    for m, p in steps:
        for name, commit in expected_runs(p, m, pr).items():
            if name in runs:
                raise Stop(2, f"two steps write the run directory {name}")
            runs[name] = (m, commit)
    return runs


def check_layout(stage: Path, runs: dict[str, str], run_files: set[str] | dict[str, set[str]] = RUN_FILES,
                 ignored: set[str] = frozenset()) -> None:
    """The top level and each run directory hold exactly the expected files.
    `run_files` is one file set for every run, or a set per run name (a
    session holds M1 and M2 runs). A directory in `ignored` (the failed
    step's, in a failed session) may be there or not, and is not checked."""
    files = {p.name for p in stage.iterdir() if p.is_file()}
    dirs = {p.name for p in stage.iterdir() if p.is_dir()}
    if dirs - ignored != set(runs) | {"bundle"}:
        raise Stop(2, f"directories {sorted(dirs)}, expected {sorted(set(runs) | {'bundle'})}"
                      + (f" (and possibly {sorted(ignored)}, ignored)" if ignored else ""))
    if not TOP_FILES <= files <= TOP_FILES | TOP_OPTIONAL:
        raise Stop(2, f"top-level files {sorted(files)}, expected {sorted(TOP_FILES)} "
                      f"(and optionally {sorted(TOP_OPTIONAL)})")
    for name in runs:
        run = stage / name
        # A directory is named with a trailing "/" (M3's startup/ and stamps/).
        found = {p.name + "/" if p.is_dir() else p.name for p in run.iterdir()}
        want = run_files[name] if isinstance(run_files, dict) else run_files
        if found != want:
            raise Stop(2, f"{name}: missing {sorted(want - found)}, extra {sorted(found - want)}")
        for d in (w[:-1] for w in want if w.endswith("/")):
            for p in (run / d).iterdir():
                if not p.is_file() or not M3_DIR_FILES[d].fullmatch(p.name):
                    raise Stop(2, f"{name}/{d}/{p.name}: not a file of {d}/")


def check_meta(run: Path, commit: str, bundle_commit: str, measurement: str = "m1", role: str = "",
               source: str = HEAD_SOURCE) -> None:
    """Check a run's meta.txt. The floor (MIN_FOCUS_SAMPLES) and the agreement
    of pprof's count with Python's are checked later, by
    scrapebench.write_shares, on floor.txt: the same number the machine copied
    into meta.txt's FLOOR_KEY line. Here only that line's form is checked.
    Not so for a pull request's runs, which get no share step: their floor is
    checked later by check_pr_floor (the FLOOR_KEY line against
    MIN_FOCUS_SAMPLES and floor.txt), without Python's count.

    `role` is a pull request's run's, base or head: then the whole `aibrix:`
    line is checked (the base from upstream, the head from `source`, its
    head_source) and meta.txt must say that `role:` once."""
    meta = _fields((run / "meta.txt").read_text())
    keys = {"m1": META_KEYS, "m3": META_KEYS_M3}.get(measurement, COMMON_META_KEYS)
    for key in keys:
        if len(meta.get(key, [])) != 1:
            raise Stop(2, f"{run.name}/meta.txt: {key!r} appears {len(meta.get(key, []))} times, expected once")
    value = {key: meta[key][0] for key in keys}
    if not value["measurement"].startswith(measurement.upper() + ","):
        raise Stop(2, f"{run.name}/meta.txt: measurement {value['measurement']!r}, STATUS says {measurement}")
    if value["aibrix"].split(",")[0].strip() != commit:
        raise Stop(2, f"{run.name}/meta.txt: aibrix {value['aibrix'][:40]!r} is not {commit}")
    if not value["go"].startswith(GO_LINE):
        raise Stop(2, f"{run.name}/meta.txt: go {value['go']!r}, expected {GO_LINE!r}")
    if value["harness"] != bundle_commit:
        raise Stop(2, f"{run.name}/meta.txt: harness {value['harness']!r} is not the bundle commit")
    if not value["done"]:
        raise Stop(2, f"{run.name}/meta.txt: empty done")
    if measurement == "m1" and not re.fullmatch(r"\d+", value[FLOOR_KEY]):
        raise Stop(2, f"{run.name}/meta.txt: {FLOOR_KEY} {value[FLOOR_KEY]!r} is not a number")
    if role:
        want = f"{commit}, {source if role == 'head' else UPSTREAM_SOURCE}"
        if value["aibrix"] != want:
            raise Stop(2, f"{run.name}/meta.txt: aibrix {value['aibrix']!r}, expected {want!r}")
        if meta.get("role") != [role]:
            raise Stop(2, f"{run.name}/meta.txt: role {meta.get('role')}, expected [{role!r}]")


def check_encoding(run: Path) -> None:
    """An M2 run's meta.txt has one `engine encoding:` line, whose first word
    is plain (amendment E5). For a session, session_encoding has already
    checked that BUNDLE says plain too. (harness/scrapeloop.py checks later
    that every record in raw.jsonl names the same encoding as meta.txt.)"""
    values = _fields((run / "meta.txt").read_text()).get("engine encoding", [])
    found = [v.split(" ", 1)[0] for v in values]
    if found != [M2_ENCODING]:
        raise Stop(2, f"{run.name}/meta.txt: engine encoding {found}, expected [{M2_ENCODING!r}] "
                      f"(amendment E5: M2's quoted numbers use no gzip)")


def check_verdict_script(run: Path, bundle: dict[str, list[str]], bundle_commit: str, repo: Path) -> None:
    """M3: BUNDLE's `verdict script:` (harness/routeloop.py and its sha256 at
    the bundle commit) equals meta.txt's, which adds `at <bundle commit>`,
    the verdict-script commit; and the laptop's harness/routeloop.py, which
    makes the table, is that same file: the verdict script is fixed before
    the session (docs/design.md 5.18)."""
    want = bundle.get("verdict script")
    if not want or len(want) != 1 or not re.fullmatch(re.escape(VERDICT_SCRIPT) + r" [0-9a-f]{64}", want[0]):
        raise Stop(2, f"BUNDLE: verdict script {want}, expected ['{VERDICT_SCRIPT} <sha256>']")
    digest = want[0].split(" ")[1]
    shown = _git(repo, "show", f"{bundle_commit}:{VERDICT_SCRIPT}")
    if shown.returncode or _sha256(shown.stdout) != digest:
        raise Stop(2, f"BUNDLE: verdict script {digest[:12]}... is not {VERDICT_SCRIPT} at {bundle_commit[:8]}")
    meta = _fields((run / "meta.txt").read_text()).get("verdict script")
    if meta != [f"{want[0]} at {bundle_commit}"]:
        raise Stop(2, f"{run.name}/meta.txt: verdict script {meta}, BUNDLE says {want} at {bundle_commit}")
    local = repo / VERDICT_SCRIPT
    if not local.is_file() or _sha256(local.read_bytes()) != digest:
        raise Stop(2, f"{VERDICT_SCRIPT} here differs from the verdict script the session was fixed with "
                      f"({digest[:12]}...): check out that version to make the table")


# --- 7. Scrub the work directory out of the profiles --------------------------

def scrub_profiles(run: Path) -> None:
    for name in ("cpu.pprof", "mem.pprof"):
        n = pprofscrub.scrub(run / name, WORK_DIR, WORK_REPLACEMENT)
        print(f"{run.name}/{name}: {n} strings under {WORK_DIR} rewritten to {WORK_REPLACEMENT}")


# --- Tools on the laptop -----------------------------------------------------

def check_tools(aibrix: Path, commits: list[str], run=run_command) -> tuple[str, str]:
    """Return the laptop's `go version` (for benchstat) and pprof's (go1.22.6)."""
    for c in commits:
        out = run(["git", "-C", str(aibrix), "rev-parse", "-q", "--verify", f"{c}^{{commit}}"])
        if out.stdout.decode().strip() != c:
            raise Stop(2, f"the AIBrix repository at {aibrix} lacks {c}")
    laptop = run(["go", "version"], env={"GOTOOLCHAIN": "local"}).stdout.decode().strip()
    m = re.match(r"go version go(\d+)\.(\d+)", laptop)
    if not m or (int(m.group(1)), int(m.group(2))) < BENCHSTAT_MIN_GO:
        raise Stop(2, f"benchstat needs go 1.26 or later; the laptop has {laptop!r}")
    pprof_go = run(["go", "version"], env={"GOTOOLCHAIN": PPROF_TOOLCHAIN}).stdout.decode().strip()
    if not pprof_go.startswith(f"go version {PPROF_TOOLCHAIN} "):
        raise Stop(2, f"GOTOOLCHAIN={PPROF_TOOLCHAIN} gives {pprof_go!r}")
    return laptop, pprof_go


def export_source(aibrix: Path, commit: str, src: Path, run=run_command) -> None:
    """Export one AIBrix commit under its module path, for `-list`. The
    profiles name files as `github.com/vllm-project/aibrix/...` (-trimpath)."""
    dest = src / MODULE
    dest.mkdir(parents=True)
    out = run(["git", "-C", str(aibrix), "archive", commit])
    with tarfile.open(fileobj=io.BytesIO(out.stdout), mode="r:") as tar:
        tar.extractall(dest, filter="data")


# --- 8.2 pprof reports --------------------------------------------------------

def make_reports(run: Path, commit: str, src: Path, run_cmd=run_command) -> None:
    """Write cpu.txt, cpu.focus.txt, mem.txt, mem.focus.txt, cpu.list.txt,
    mem.list.txt and list-meta.txt into the run directory.

    A focus that matches no sample stops the import here too: pprof's `-list`
    with that focus exits 1 ("Focus expression matched no samples"), and
    run_cmd turns that into Stop(1). (The `-top` before it exits 0 and prints
    `Total samples = 0`; write_shares' floor and cross-check would stop on
    that report as well. A pull request's runs get no write_shares; their
    floor is check_pr_floor's, on floor.txt and meta.txt, not on this
    report.)"""
    pp = ["go", "tool", "pprof"]
    # TZ=UTC: pprof prints the profile's time in the local zone otherwise.
    env = {"GOTOOLCHAIN": PPROF_TOOLCHAIN, "TZ": "UTC"}
    focus = ["-focus", scrapebench.FOCUS, "-relative_percentages"]
    list_meta = [
        "command: uv run python -m harness.scrapeimport",
        f"aibrix: {commit}, exported with git archive",
        f"toolchain: {PPROF_TOOLCHAIN}",
        f"focus: {scrapebench.FOCUS}",
        f"list: {LIST}",
    ]
    for kind, profile, index in (("cpu", "cpu.pprof", []), ("mem", "mem.pprof", ["-sample_index=alloc_space"])):
        # Profiles are named relative to the run directory, so no path enters a report.
        top = run_cmd(pp + index + ["-top", "-cum", "-nodecount=80", profile], cwd=run, env=env)
        (run / f"{kind}.txt").write_bytes(top.stdout)
        # -nodefraction=0 and a large -nodecount, so that every function under
        # the focus is listed, however small, for the cross-check.
        foc = run_cmd(pp + index + ["-top", "-cum", "-nodefraction=0", "-nodecount=100000"] + focus + [profile],
                      cwd=run, env=env)
        (run / f"{kind}.focus.txt").write_bytes(foc.stdout)
        lst = run_cmd(pp + index + ["-list", LIST] + focus + ["-source_path", str(src), profile],
                      cwd=run, env=env)
        (run / f"{kind}.list.txt").write_bytes(lst.stdout)
        text = lst.stdout.decode("utf-8", "replace")
        routines = re.findall(r"^ROUTINE =+ (.*) in ", text, re.M)
        if not routines:
            raise Stop(1, f"{run.name}/{kind}.list.txt: no function matched the list pattern")
        both = (text + lst.stderr.decode("utf-8", "replace")).lower()
        for missing in ("could not find", "no such file", "no source information"):
            if missing in both:
                raise Stop(1, f"{run.name}/{kind}.list.txt: source missing ({missing!r})")
        list_meta.append(f"{kind}: " + ", ".join(r.removeprefix(MODULE + "/") for r in routines))
    (run / "list-meta.txt").write_text("\n".join(list_meta) + "\n")


# --- 8.3 Shares, benchstat, report meta, table --------------------------------

def shares(run: Path) -> None:
    """write_shares checks the floor (MIN_FOCUS_SAMPLES, exit 3), pprof's count
    in floor.txt against Python's (exit 3), the shares against pprof's
    focus reports, and the possibly cut stacks outside the focus against one
    thousandth of the focus (exit 4), and writes shares.json only if all
    pass."""
    code = scrapebench.write_shares(run)
    if code:
        raise Stop(code if code in (3, 4) else 1, f"{run.name}: the share step exited with {code}")


def check_pr_floor(run: Path) -> None:
    """The floor of a pull request's run, which gets no share step (docs/design.md
    5.19, P1-D): meta.txt's FLOOR_KEY line (its form checked by check_meta)
    is at least MIN_FOCUS_SAMPLES, and pprof's `Total samples` in floor.txt
    is the same number; else exit 3, as write_shares' floor. It reads the
    count under the focus only, so it needs no group function: a head that
    no longer calls one of M1's passes. Unlike write_shares, it does not
    count the profile's samples itself."""
    n = int(_fields((run / "meta.txt").read_text())[FLOOR_KEY][0])
    if n < scrapebench.MIN_FOCUS_SAMPLES:
        raise Stop(3, f"{run.name}: {n} CPU samples under the focus (meta.txt), "
                      f"fewer than {scrapebench.MIN_FOCUS_SAMPLES}")
    theirs = scrapebench.floor_total((run / "floor.txt").read_text())
    if theirs != n:
        raise Stop(3, f"{run.name}: meta.txt's {FLOOR_KEY} {n}, floor.txt (pprof) {theirs}")


def second_run_files(pr: dict[str, str] | None) -> set[str]:
    """The files a pull request's run directory holds for its second
    benchmark: its raw file, or none."""
    if pr and pr.get("second_name"):
        return {scrapebench.second_raw_name(pr["second_name"])}
    return set()


def head_run_files(pr: dict[str, str] | None, run_name: str) -> set[str]:
    """The files a pull request's run directory holds for its benchmark at the
    head only: its raw file in the head's, else none."""
    if pr and pr.get("head_bench_name") and pr_roles(pr).get(run_name) == "head":
        return {scrapebench.second_raw_name(pr["head_bench_name"])}
    return set()


def check_head_bench(stage: Path, pr: dict[str, str]) -> None:
    """A pull request's benchmark at the head only (see the docstring): the
    head's meta.txt lines for it and its raw file; no such line at the base."""
    name, file = pr["head_bench_name"], pr["head_bench_file"]
    raw = scrapebench.second_raw_name(name)
    pkg = str(PurePosixPath(file).parent)
    after = "the second benchmark's rounds" if pr.get("second_name") else "the profiles"
    for run_name, role in pr_roles(pr).items():
        meta = _fields((stage / run_name / "meta.txt").read_text())
        if role == "base":
            stray = sorted(k for k in meta if k.startswith("head "))
            if stray:
                raise Stop(2, f"{run_name}/meta.txt: {stray[0]!r} at the base: the benchmark runs at the head only")
            continue
        run = stage / run_name
        for key in HEAD_META_KEYS:
            if len(meta.get(key, [])) != 1:
                raise Stop(2, f"{run_name}/meta.txt: {key!r} appears {len(meta.get(key, []))} times, expected once")
        if not re.fullmatch(rf"{re.escape(name)} in {re.escape(file)}, sha256 [0-9a-f]{{64}}", meta["head benchmark"][0]):
            raise Stop(2, f"{run_name}/meta.txt: head benchmark {meta['head benchmark'][0]!r} is not "
                          f"{name} in {file} with its sha256")
        if not re.fullmatch(rf"{pr['head'][:8]} \./{re.escape(pkg)}/ go1\.22\.6, sha256 [0-9a-f]{{64}}",
                            meta["head binary"][0]):
            raise Stop(2, f"{run_name}/meta.txt: head binary {meta['head binary'][0]!r}, expected "
                          f"{pr['head'][:8]} ./{pkg}/ go1.22.6 with its sha256")
        rounds = meta["head rounds"][0]
        want = f"{HEAD_ROUNDS}; each: -test.run '^$' -test.bench '^{name}$' -test.count 1 -test.cpu 1, "
        end = f"; at the head only, after {after}; into {raw}"
        if not rounds.startswith(want) or not rounds.endswith(end):
            raise Stop(2, f"{run_name}/meta.txt: head rounds {rounds!r}, expected {want!r}...{end!r}")
        round_keys = [k for k in meta if re.fullmatch(r"head round (0|[1-9][0-9]*)", k)]
        stray = sorted(k for k in meta if k.startswith("head ") and k not in HEAD_META_KEYS and k not in round_keys)
        if stray:
            raise Stop(2, f"{run_name}/meta.txt: {stray[0]!r} is not a line the runner writes for a benchmark "
                          "at the head only")
        numbers = sorted(int(k.split()[-1]) for k in round_keys)
        if numbers != list(range(1, HEAD_ROUNDS + 1)) or any(len(meta[k]) != 1 for k in round_keys):
            raise Stop(2, f"{run_name}/meta.txt: head rounds {numbers}, expected each of 1 to {HEAD_ROUNDS} once")
        try:
            results = scrapebench.result_metrics((run / raw).read_text(), name, benchmem=False)
        except ValueError as e:
            raise Stop(2, f"{run_name}/{raw}: {e}")
        counts = {sub: len(r) for sub, r in results.items()}
        if not counts or any(n != HEAD_ROUNDS for n in counts.values()):
            raise Stop(2, f"{run_name}/{raw}: results per sub-benchmark {counts}, expected {HEAD_ROUNDS} of each")
        for sub, rows in results.items():
            if any([u for u, _ in r] != [u for u, _ in rows[0]] for r in rows):
                raise Stop(2, f"{run_name}/{raw}: the results of {sub or name} report different metrics")


def check_second(stage: Path, pr: dict[str, str]) -> None:
    """A pull request's second benchmark (see the docstring), in its two run
    directories, base then head: meta.txt's lines for it, and its raw files."""
    name, file = pr["second_name"], pr["second_file"]
    raw = scrapebench.second_raw_name(name)
    pkg = str(PurePosixPath(file).parent)
    line_re = re.compile(rf"{re.escape(name)} in {re.escape(file)}, sha256 ([0-9a-f]{{64}}), (.+)")
    sums, subs = [], []
    for run_name, role in pr_roles(pr).items():
        run = stage / run_name
        commit = pr[role]
        meta = _fields((run / "meta.txt").read_text())
        for key in SECOND_META_KEYS:
            if len(meta.get(key, [])) != 1:
                raise Stop(2, f"{run_name}/meta.txt: {key!r} appears {len(meta.get(key, []))} times, expected once")
        m = line_re.fullmatch(meta["second benchmark"][0])
        if not m:
            raise Stop(2, f"{run_name}/meta.txt: second benchmark {meta['second benchmark'][0]!r} is not "
                          f"{name} in {file} with its sha256")
        origins = (["the head's own"] if role == "head"
                   else [f"copied from the head {pr['head'][:8]}", "the base's own, the same as the head's"])
        if m.group(2) not in origins:
            raise Stop(2, f"{run_name}/meta.txt: the second benchmark's file is {m.group(2)!r}, expected one of "
                          f"{origins}")
        sums.append(m.group(1))
        if not re.fullmatch(rf"{commit[:8]} \./{re.escape(pkg)}/ go1\.22\.6, sha256 [0-9a-f]{{64}}",
                            meta["second binary"][0]):
            raise Stop(2, f"{run_name}/meta.txt: second binary {meta['second binary'][0]!r}, expected "
                          f"{commit[:8]} ./{pkg}/ go1.22.6 with its sha256")
        rounds = meta["second rounds"][0]
        want = (f"{SECOND_ROUNDS}; each: -test.run '^$' -test.bench '^{name}$' -test.count 1 -test.cpu 1 "
                "-test.benchmem, ")
        if not rounds.startswith(want) or not rounds.endswith(f"; after the profiles; into {raw}"):
            raise Stop(2, f"{run_name}/meta.txt: second rounds {rounds!r}, expected {want!r}... into {raw}")
        # Only the runner's keys: its three lines and `second round <n>`, n
        # written as the runner writes a number; then each round once.
        round_keys = [k for k in meta if re.fullmatch(r"second round (0|[1-9][0-9]*)", k)]
        stray = sorted(k for k in meta if k.startswith("second ") and k not in SECOND_META_KEYS and k not in round_keys)
        if stray:
            raise Stop(2, f"{run_name}/meta.txt: {stray[0]!r} is not a line the runner writes for a second benchmark")
        numbers = sorted(int(k.split()[-1]) for k in round_keys)
        if numbers != list(range(1, SECOND_ROUNDS + 1)) or any(len(meta[k]) != 1 for k in round_keys):
            raise Stop(2, f"{run_name}/meta.txt: second rounds {numbers}, expected each of 1 to {SECOND_ROUNDS} once")
        try:
            counts = scrapebench.second_results((run / raw).read_text(), name)
        except ValueError as e:
            raise Stop(2, f"{run_name}/{raw}: {e}")
        if not counts or any(n != SECOND_ROUNDS for n in counts.values()):
            raise Stop(2, f"{run_name}/{raw}: results per sub-benchmark {counts}, expected {SECOND_ROUNDS} of each")
        subs.append(sorted(counts))
    if sums[0] != sums[1]:
        raise Stop(2, f"the base ran {file} with sha256 {sums[0]}, the head with {sums[1]}: not the same benchmark")
    if subs[0] != subs[1]:
        raise Stop(2, f"{raw}: sub-benchmarks {subs[0]} at the base, {subs[1]} at the head")
    spec = scrapebench.SECOND_BENCHMARKS.get(name)
    if spec and subs[0] != sorted(spec.subs):
        raise Stop(2, f"{raw}: sub-benchmarks {subs[0]}, expected {sorted(spec.subs)}")
    # A metric of the benchmark's own: in every result of a sub-benchmark,
    # and, unless its unit ends in /op, of the same value at both commits.
    try:
        further = scrapebench.further_values([(stage / d / raw).read_text() for d in pr_roles(pr)], name)
    except ValueError as e:
        raise Stop(2, f"{raw}: {e}")
    for sub, units in further.items():
        for unit, values in units.items():
            if not unit.endswith("/op") and len(set(float(v) for v in values)) != 1:
                raise Stop(2, f"{raw}: {sub or name} reports {unit} {sorted(set(values))}: a metric whose unit "
                              "does not end in /op must be the same in every result at both commits")


def compare_second(stage: Path, pr: dict[str, str], run_cmd=run_command) -> list[str]:
    """benchstat of the second benchmark's raw file at the base against the
    head's, as text and as CSV, beside the run directories. Returns their
    names."""
    name = pr["second_name"]
    raw = scrapebench.second_raw_name(name)
    args = [f"{role}={d}/{raw}" for d, role in pr_roles(pr).items()]
    written = []
    for suffix, fmt in (("txt", []), ("csv", ["-format", "csv"])):
        out = run_cmd(["go", "run", BENCHSTAT] + fmt + args, cwd=stage, env={"GOTOOLCHAIN": "local"})
        path = stage / scrapebench.second_compare_name(name, suffix)
        path.write_bytes(out.stdout)
        written.append(path.name)
    return written


def compare_modes(stage: Path, pr: dict[str, str], run_cmd=run_command) -> list[str]:
    """The comparison of the modes of the benchmark at the head only, when
    every sub-benchmark names one (scrapebench.has_modes; see the
    docstring): `benchstat -col /mode` of the head's raw file, run in the
    head's run directory on its relative name, written beside the run
    directories. Returns its name, or nothing for a benchmark without modes."""
    name = pr["head_bench_name"]
    raw = scrapebench.second_raw_name(name)
    head_dir = stage / f"m1-{pr['head'][:8]}"
    subs = scrapebench.result_metrics((head_dir / raw).read_text(), name, benchmem=False)
    if not scrapebench.has_modes(subs):
        return []
    out = run_cmd(["go", "run", BENCHSTAT, "-col", "/mode", raw], cwd=head_dir, env={"GOTOOLCHAIN": "local"})
    path = stage / scrapebench.modes_compare_name(name)
    path.write_bytes(out.stdout)
    return [path.name]


def check_pr_run_files(run: Path, second: set[str] = frozenset()) -> None:
    """A pull request's run directory, before the scan and the placing, holds
    exactly the machine's files and the laptop's reports: no file of the
    share step. `second`: its second benchmark's files."""
    found = {p.name for p in run.iterdir()}
    want = RUN_FILES | REPORT_FILES | second
    if found != want:
        raise Stop(1, f"{run.name}: missing {sorted(want - found)}, extra {sorted(found - want)} "
                      "(a pull request's run is placed without shares)")


def benchstat(run: Path, run_cmd=run_command) -> None:
    # Run inside the run directory with the relative name, so benchstat's
    # column is `raw.txt`, not a local path.
    env = {"GOTOOLCHAIN": "local"}
    out = run_cmd(["go", "run", BENCHSTAT, "raw.txt"], cwd=run, env=env)
    (run / "benchstat.txt").write_bytes(out.stdout)
    out = run_cmd(["go", "run", BENCHSTAT, "-format", "csv", "raw.txt"], cwd=run, env=env)
    (run / "benchstat.csv").write_bytes(out.stdout)


def compare(stage: Path, run_cmd=run_command, columns: list[tuple[str, str]] | None = None) -> Path:
    """benchstat of the pin against main (S-A (c)), or of the run directories
    `columns` names as (label, directory), in that order (a pull request's
    base against its head). The `label=file` form names the columns by their
    labels instead of by their paths."""
    columns = columns or [("pin", f"m1-{PIN[:8]}"), ("main", f"m1-{MAIN[:8]}")]
    out = run_cmd(["go", "run", BENCHSTAT] + [f"{label}={d}/raw.txt" for label, d in columns],
                  cwd=stage, env={"GOTOOLCHAIN": "local"})
    path = stage / "m1-compare.txt"
    path.write_bytes(out.stdout)
    return path


def importer_commit(repo: Path) -> str:
    """This script's own commit, marked when harness/ has uncommitted changes."""
    head = _git(repo, "rev-parse", "HEAD").stdout.decode().strip() or "?"
    dirty = _git(repo, "status", "--porcelain", "--", "harness").stdout.strip()
    return head + (" (with uncommitted or untracked changes in harness/)" if dirty else "")


def write_report_meta(run: Path, archive_sha: str, laptop_go: str, pprof_go: str, importer: str) -> None:
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (run / "report-meta.txt").write_text("\n".join([
        "command: uv run python -m harness.scrapeimport",
        f"archive sha256: {archive_sha}",
        f"imported: {now}",
        f"importer: {importer}",
        f"pprof: {pprof_go}",
        f"benchstat: {BENCHSTAT}, run with {laptop_go}",
    ]) + "\n")


def table_name(payload: str) -> str:
    return f"m1-{payload_base(payload)}-table.md" if payload else "m1-table.md"


# --- 8.4 Privacy scan ---------------------------------------------------------

def whole_word(text: str) -> re.Pattern:
    """`text` not inside a longer name: no letter, digit or `_` just before or
    after it. So a user named `scrape` is not found in `scrape_benchmark`."""
    return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(text) + r"(?![A-Za-z0-9_])", re.I)


# Paths and machine names that must never be committed.
GENERIC_PATTERNS = [
    (f"path {p}", re.compile(re.escape(p)))
    for p in ("/home/", "/root", "/Users/", "/var/folders/", "/private/", "/tmp/", "/var/tmp/",
              "/opt/scrape-bench")
] + [
    ("GCE internal DNS name", re.compile(r"\.internal\b")),
    ("GCE metadata server", re.compile(r"metadata\.google")),
    ("GCP project path", re.compile(r"projects/[0-9]")),
    # OS Login names users USERNAME_DOMAIN_SUFFIX.
    ("OS Login user name", re.compile(r"[a-z0-9]+_[a-z0-9_]+_(com|org|net|edu|io)\b")),
]


def identity_patterns(repo: Path) -> list[tuple[str, re.Pattern]]:
    """The laptop's user and host, the git identity, and the lines of the
    owner's optional private/vm-strings.txt. Strings shorter than 3
    characters are skipped: they would match almost anything."""
    values = [("laptop user", getpass.getuser()),
              ("laptop host", socket.gethostname().split(".")[0])]
    for key in ("user.name", "user.email"):
        out = _git(repo, "config", key)
        values.append((f"git {key}", out.stdout.decode().strip()))
    vm_strings = repo / "private" / "vm-strings.txt"
    if vm_strings.exists():
        lines = [line.strip() for line in vm_strings.read_text().splitlines()]
        values += [(f"private/vm-strings.txt line {i}", v) for i, v in enumerate(lines, 1) if v]
        print(f"privacy scan: private/vm-strings.txt used ({sum(1 for v in lines if v)} strings)")
    else:
        print("privacy scan: no private/vm-strings.txt")
    patterns = []
    for name, value in values:
        if len(value) < 3:
            print(f"privacy scan: {name} skipped (shorter than 3 characters)")
            continue
        patterns.append((name, whole_word(value)))
    return patterns


def profile_strings(raw: bytes) -> bytes:
    """The string table (field 6) of a decompressed profile, one string per
    line. All of a profile's text is there; its other fields hold numbers.
    In the raw bytes every string is followed directly by the next one's key
    byte, "2" (field 6, wire type 2), a digit, so a whole-word pattern would
    miss a name that is a string of its own. bench/vm/bootstrap.sh
    (mask_own_text) reads profiles the same way."""
    strings, i = [], 0
    while i < len(raw):
        key, i = pprofscrub._varint(raw, i)
        field, wire = key >> 3, key & 7
        if wire == 0:
            _, i = pprofscrub._varint(raw, i)
        elif wire == 1:
            i += 8
        elif wire == 5:
            i += 4
        elif wire == 2:
            n, i = pprofscrub._varint(raw, i)
            if field == pprofscrub.STRING_TABLE:
                strings.append(raw[i:i + n])
            i += n
        else:
            raise ValueError(f"unsupported wire type {wire}")
    return b"\n".join(strings)


def scan(files: list[Path], patterns: list[tuple[str, re.Pattern]], root: Path) -> list[str]:
    """`file:line: pattern name` for every hit; never the matched text.
    Profiles are read decompressed, as their strings, one per line: line n
    is string n - 1 of the table (string 0 is the empty string)."""
    hits = []
    for path in files:
        data = path.read_bytes()
        if path.suffix == ".pprof":
            data = profile_strings(gzip.decompress(data))
        elif path.name.endswith(".csv.gz"):  # M3's stamps
            data = gzip.decompress(data)
        for lineno, line in enumerate(data.decode("utf-8", "replace").split("\n"), 1):
            for name, rx in patterns:
                if rx.search(line):
                    hits.append(f"{path.relative_to(root).as_posix()}:{lineno}: {name}")
    return hits


# --- 8.4 Place ----------------------------------------------------------------

def place(stage: Path, results: Path, names: list[str]) -> None:
    """Copy the run directories and the files named into results/. Nothing is
    copied if any destination exists."""
    existing = [n for n in names if (results / n).exists()]
    if existing:
        raise Stop(2, f"already in {results}: {existing}; nothing placed")
    results.mkdir(parents=True, exist_ok=True)
    for n in names:
        if (stage / n).is_dir():
            shutil.copytree(stage / n, results / n)
        else:
            shutil.copy2(stage / n, results / n)
        print(f"placed {results / n}")


# --- The whole import ---------------------------------------------------------

def import_archive(archive: Path, repo: Path, results: Path, aibrix: Path, run=run_command) -> None:
    """Every step in order; raises Stop on the first failure."""
    stem = archive_stem(archive)
    check_members(archive)
    staging = repo / "runs" / f"scrape-import-{stem}"
    stage = extract(archive, staging)
    print(f"extracted to {staging}")

    check_integrity(stage)
    # `failed`: a failed session, to be imported in part (only its ok steps).
    status, failed = read_status(stage, archive.name)
    measurement = status["measurement"][0]
    bundle_commit, payload, bundle = check_bundle(stage, repo, status)
    # A pull request's base and head, or None for the pin and main.
    pr = read_pull_request(bundle, status)
    # One step for m1 or m2; a session's steps from BUNDLE and STATUS.
    steps, failed_at = read_steps(status, bundle, payload, failed)
    session_encoding(bundle, steps)  # a session's BUNDLE must say plain
    runs_of_steps(steps, pr)  # no two steps write the same run directory
    # The steps imported: all, or those before the failed one. The rest
    # (the failed step and the steps not run) must be made again.
    done = steps[:failed_at - 1] if failed_at else steps
    again = steps[len(done):]
    again_command = (f'bench/make-scrape-bundle.sh session {payload} '
                     f'--steps "{" ".join(maker_step_name(m, p) for m, p in again)}"')
    if failed_at and not done:
        raise Stop(2, f"{archive.name}: the first step failed, so no step can be imported; "
                      f"make a new bundle and run it again:\n{again_command}")
    runs = runs_of_steps(done, pr)
    roles = pr_roles(pr) if pr else {}
    # The failed step's run directory may hold what its runner wrote before
    # it failed: it is ignored, never checked or placed.
    ignored = set(runs_of_steps(again[:1])) if failed_at else set()
    check_layout(stage, {name: c for name, (_, c) in runs.items()},
                 {name: {"m1": RUN_FILES | second_run_files(pr) | head_run_files(pr, name),
                         "m3": RUN_FILES_M3}.get(m, RUN_FILES_M2)
                  for name, (m, _) in runs.items()},
                 ignored)
    m2pr = bool(pr and pr.get("variant"))  # M2 of a pull request
    for name, (m, c) in runs.items():
        if m2pr:
            check_meta_m2pr(stage / name, pr, bundle_commit)
        else:
            check_meta(stage / name, c, bundle_commit, m, roles.get(name, ""),
                       pr["head_source"] if pr else HEAD_SOURCE)
        if m in ("m2", "m3"):
            check_encoding(stage / name)  # single or session: plain only
        if m == "m3":
            check_verdict_script(stage / name, bundle, bundle_commit, repo)
    if pr and pr.get("second_name"):
        check_second(stage, pr)
    else:
        # A run that says it ran a second benchmark which BUNDLE does not name.
        for name, (m, _) in runs.items():
            stray = sorted(k for k in _fields((stage / name / "meta.txt").read_text()) if k.startswith("second "))
            if stray:
                raise Stop(2, f"{name}/meta.txt: {stray[0]!r} without BUNDLE's second benchmark line")
    if pr and pr.get("head_bench_name"):
        check_head_bench(stage, pr)
    else:
        # A run that says it ran a benchmark at the head only which BUNDLE does not name.
        for name, (m, _) in runs.items():
            stray = sorted(k for k in _fields((stage / name / "meta.txt").read_text()) if k.startswith("head "))
            if stray:
                raise Stop(2, f"{name}/meta.txt: {stray[0]!r} without BUNDLE's head benchmark line")
    print(f"checks passed: {measurement}, bundle commit {bundle_commit}, "
          f"payload {payload or 'upstream sample'}, runs {', '.join(runs)}")
    if m2pr:
        print(f"M2 of pull request {pr['name']}: base {pr['base']}, variant {pr['variant']}, head {pr['head']}; "
              f"to be placed under {results / pr['name']}")
        results = results / pr["name"]
    elif pr:
        print(f"pull request {pr['name']}: base {pr['base']}, head {pr['head']}; "
              f"to be placed under {results / pr['name']}")
        results = results / pr["name"]

    placed = list(runs)
    m1_runs = {name: c for name, (m, c) in runs.items() if m == "m1"}
    if m1_runs:
        placed += m1_reports(stage, staging, repo, archive, aibrix, done, m1_runs, run, pr)
    # M2: no profiles, reports, shares or benchstat; its table in its run directory.
    for name, (m, _) in runs.items():
        if m == "m2":
            if m2pr:
                check_m2pr_records(stage / name, pr)
            try:
                scrapeloop.table(stage / name)
            except ValueError as e:  # a missing field, a repeated case, no records
                raise Stop(2, f"{name}: no table: {e}")
        if m == "m3":
            # Imported here, so that the M1 and M2 imports need no M3 code.
            from harness import routeloop
            try:
                routeloop.table(stage / name)
            except ValueError as e:  # a missing field, a wrong position, a cross-check
                raise Stop(2, f"{name}: no table: {e}")
    if failed_at:
        found_ignored = sorted(n for n in ignored if (stage / n).is_dir())
        placed.append(write_session_status(stage, archive, repo, list(runs), found_ignored, again_command))
    scan_and_place(stage, staging, repo, results, placed, fork_patterns(bundle) if m2pr else [])
    if failed_at:
        print_partial(status, done, found_ignored, again_command)


def write_session_status(stage: Path, archive: Path, repo: Path, run_names: list[str],
                         ignored: list[str], again_command: str) -> str:
    """Write `<archive stem>-status.txt` next to the run directories of a
    failed session: what was placed, which directory was ignored, the
    command for the rest, and the session's STATUS as the machine wrote it.
    Returns the file's name."""
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = [
        "partial import of a failed session: only the steps marked ok are placed",
        "command: uv run python -m harness.scrapeimport",
        f"archive: {archive.name}",
        f"archive sha256: {_sha256(archive.read_bytes())}",
        f"imported: {now}",
        f"importer: {importer_commit(repo)}",
        f"placed runs: {', '.join(run_names)}",
        f"ignored (the failed step's run directory, not placed): {', '.join(ignored) or 'none'}",
        f"run the rest again with: {again_command}",
        "",
        "The session's STATUS, as the machine wrote it (without its `privacy masked` line):",
    ]
    # Every STATUS line but `privacy masked ...`, which names the machine's
    # work directory (/opt/scrape-bench), a path the final scan refuses.
    for line in (stage / "STATUS").read_text().splitlines():
        if not line.startswith("privacy masked"):
            lines.append(line)
    name = f"{archive_stem(archive)}-status.txt"
    (stage / name).write_text("\n".join(lines) + "\n")
    return name


def print_partial(status: dict[str, list[str]], done: list[tuple[str, str]], ignored: list[str],
                  again_command: str) -> None:
    """Tell the owner what a failed session's import placed and what to run again."""
    ok = ", ".join(f"{i} {step_label(m, p)}" for i, (m, p) in enumerate(done, 1))
    print(f"partial import: placed the steps that are ok ({ok})")
    # .get: this runs after the placing, so a STATUS without an `exit:` line
    # must not end the import with a traceback instead of the command below.
    print(f"not placed: step {status['failed step'][0]} FAILED (exit {', '.join(status.get('exit', ['?']))}); "
          f"not run: {status['not run'][0]}")
    if ignored:
        print(f"ignored: {', '.join(ignored)} (the failed step's run directory)")
    print("Run the steps not placed again, with a new bundle:")
    print(again_command)


def m1_reports(stage: Path, staging: Path, repo: Path, archive: Path, aibrix: Path,
               steps: list[tuple[str, str]], m1_runs: dict[str, str], run=run_command,
               pr: dict[str, str] | None = None) -> list[str]:
    """Steps 4-6 for every M1 run directory: scrub, pprof reports, shares,
    benchstat, report meta; then, per M1 step, its table, and for M1 on
    upstream's sample the pin-against-main comparison (a pull request's:
    base against head; the table's roles base and head come from meta.txt's
    `role:` lines). A pull request's runs get no shares, and its table is
    scrapebench.pr_table (see the module's docstring). Returns the
    names of the files written next to the run directories (comparison,
    tables)."""
    for name in m1_runs:
        scrub_profiles(stage / name)

    # In the expected runs' order: the pin before main, the base before the head.
    commits = list(dict.fromkeys(m1_runs.values()))
    laptop_go, pprof_go = check_tools(aibrix, commits, run)
    for c in commits:
        export_source(aibrix, c, staging / "src" / c[:8], run)
    for name, c in m1_runs.items():
        make_reports(stage / name, c, staging / "src" / c[:8], run)

    importer = importer_commit(repo)
    archive_sha = _sha256(archive.read_bytes())
    for name in m1_runs:
        # A pull request's runs get no share step (docs/design.md 5.19,
        # P1-D): M1's groups name functions of the code before the change,
        # which a head need not call. Its floor is checked without them.
        if pr:
            check_pr_floor(stage / name)
        else:
            shares(stage / name)
        benchstat(stage / name, run)
        write_report_meta(stage / name, archive_sha, laptop_go, pprof_go, importer)
        if pr:
            check_pr_run_files(stage / name, second_run_files(pr) | head_run_files(pr, name))
    written = []
    for m, payload in steps:
        if m != "m1":
            continue
        dirs = [stage / name for name in expected_runs(payload, m, pr)]
        if pr:
            roles = pr_roles(pr)
            written.append(compare(stage, run, [(roles[d.name], d.name) for d in dirs]).name)
            if pr.get("second_name"):
                written += compare_second(stage, pr, run)
            if pr.get("head_bench_name"):
                written += compare_modes(stage, pr, run)
        elif not payload:
            written.append(compare(stage, run).name)
        # No roles passed: the table takes them from the `role:` lines that
        # check_meta has checked, so the command its preamble names, run on
        # the placed directories, gives the same bytes. A pull request's
        # table is its own (pr_table): headings, meta lines and medians.
        if pr and (pr.get("second_name") or pr.get("head_bench_name")):
            # The second part reads benchstat's comparison, the third the
            # head's raw file: one they cannot read stops the import before
            # anything is placed.
            try:
                text = scrapebench.pr_table(dirs)
            except (ValueError, KeyError) as e:
                raise Stop(2, f"{table_name(payload)}: no table: {e}")
        else:
            text = scrapebench.pr_table(dirs) if pr else scrapebench.table(dirs)
        table = stage / table_name(payload)
        table.write_text(text)
        written.append(table.name)
    return written


def scan_and_place(stage: Path, staging: Path, repo: Path, results: Path, placed: list[str],
                   extra: list[tuple[str, re.Pattern]] = ()) -> None:
    """The final privacy scan over every file to be placed, then the placing.
    `extra`: patterns besides the generic and the identity ones (M2 of a
    pull request: fork_patterns)."""
    files = []
    for n in placed:
        if (stage / n).is_dir():
            files += sorted(p for p in (stage / n).rglob("*") if p.is_file())
        else:
            files.append(stage / n)
    hits = scan(files, GENERIC_PATTERNS + identity_patterns(repo) + list(extra), stage)
    if hits:
        raise Stop(2, "privacy scan found, nothing placed:\n" + "\n".join(hits))
    place(stage, results, placed)

    if results.resolve().is_relative_to(repo.resolve()):
        rel = results.resolve().relative_to(repo.resolve()).as_posix()
        print(_git(repo, "status", "--short", "--", rel).stdout.decode(), end="")
    print(f"STATUS, console.log, steps.txt and tools.txt stay in {staging}. Nothing was committed.")


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="python -m harness.scrapeimport", description=__doc__.split("\n")[0])
    parser.add_argument("archive", type=Path)
    parser.add_argument("--aibrix", type=Path, default=Path("../aibrix"))
    args = parser.parse_args(argv)
    repo = Path.cwd()
    if not (repo / "harness" / "scrapeimport.py").exists():
        sys.exit("run this from the repository root")
    try:
        import_archive(args.archive, repo, repo / "results" / "scrape", args.aibrix.resolve())
    except Stop as e:
        print(f"import stopped: {e}", file=sys.stderr)
        sys.exit(e.code)


if __name__ == "__main__":
    main(sys.argv[1:])
