"""Helpers shared by the experiment summaries and the README table.

A summary is a dict of one shape (SHAPE below, docs/design.md 5.21 RD-B (a)),
written as results/<experiment>/summary.json and summary.md, both only after
the privacy check that the other placed results pass
(harness.scrapeimport.GENERIC_PATTERNS and identity_patterns, called here)
plus IPv4 addresses.

Errors that end a command raise Stop(code, message); harness.wrapup's
command line prints the message and exits with the code (2: a check of the
input failed, a run file is missing, the privacy check refused, or the
output directory exists).
"""

from __future__ import annotations

import contextlib
import glob
import hashlib
import io
import json
import re
import subprocess
from pathlib import Path

from harness.scrapeimport import GENERIC_PATTERNS, identity_patterns

REPO = Path(__file__).resolve().parent.parent.parent
RESULTS = REPO / "results"

# Experiment name -> the module under harness/wrapup/ that summarizes it.
# The results directory is results/<experiment>/.
MODULES = {
    "restart": "restart",
    "eviction": "eviction",
    "lost-events": "lost",
    "wrong-route": "wrongroute",
    "gpu-validation": "gpu",
}
EXPERIMENTS = tuple(MODULES)

IPV4 = re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b")
# A WORKLOG.md line as of a commit (WORKLOG.md grows at the top, so a bare
# line number goes stale with the next entry): WORKLOG.md@<commit>:<line>[-<line>].
WORKLOG_REF = re.compile(r"^WORKLOG\.md@[0-9a-f]{7}:\d+(-\d+)?$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")

# The keys of a summary (docs/design.md 5.21 RD-B (a)); the README table reads them.
SHAPE = ("experiment", "finding", "headline", "runs", "aibrix", "harness", "hardware",
         "hardware_source", "run_files", "command", "differences", "derived")
HEADLINE_KEYS = ("text", "value", "runs", "source", "worklog")
DERIVED_KEYS = ("text", "method", "worklog")
RUN_FILE_KEYS = ("name", "sha256", "bytes")


class Stop(Exception):
    """The command stops; `code` is the exit status."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def command(experiment: str) -> str:
    """The command that writes an experiment's summary, as the summary records it."""
    return f"uv run python -m harness.wrapup summary {experiment}"


def results_dir(experiment: str) -> Path:
    return RESULTS / experiment


# --- WORKLOG.md ----------------------------------------------------------------

# Why the tests that recompute a summary from the real run files skip: the
# summary cites WORKLOG.md's lines at a commit, and `summary` refuses
# (worklog_commit) while the file differs from its last commit.
WORKLOG_UNCOMMITTED = ("WORKLOG.md has uncommitted changes (or no commit): a summary cites its lines at a "
                       "commit, so `summary` refuses and the recomputation from the run files waits until "
                       "WORKLOG.md is committed")


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


def _git_failed(what: str, done: subprocess.CompletedProcess) -> Stop:
    """A git command that failed is an error, not a WORKLOG.md without a commit
    or with changes: the caller raises this, with git's own message."""
    return Stop(2, f"git {what} failed (exit {done.returncode}): {done.stderr.strip() or 'no message'}; "
                   "cannot tell whether WORKLOG.md is committed")


def _worklog_last_commit(repo: Path) -> str | None:
    """The full hash of WORKLOG.md's last commit, or None when there is none.
    A repository with no commit at all is 'none'; any other git failure is Stop(2)."""
    if _git(repo, "rev-parse", "--verify", "-q", "HEAD").returncode == 1:
        return None  # a repository without any commit yet (outside one, git exits 128)
    log = _git(repo, "log", "-1", "--format=%H", "--", "WORKLOG.md")
    if log.returncode:
        raise _git_failed("log", log)
    return log.stdout.strip() or None


def _worklog_differs(repo: Path, commit: str) -> bool:
    """`git diff --quiet` exits 1 for a difference and 0 for none; anything else is Stop(2)."""
    diff = _git(repo, "diff", "--quiet", commit, "--", "WORKLOG.md")
    if diff.returncode not in (0, 1):
        raise _git_failed("diff", diff)
    return diff.returncode == 1


def worklog_uncommitted(repo: Path = REPO) -> bool:
    """True when worklog_commit would refuse: WORKLOG.md has no commit, or the
    working tree's WORKLOG.md differs from its last commit. A git command that
    fails (not a repository, a broken GIT_DIR, ...) is Stop(2), not True, so
    the tests that skip on True do not hide it behind WORKLOG.md's reason."""
    commit = _worklog_last_commit(Path(repo))
    return commit is None or _worklog_differs(Path(repo), commit)


def worklog_commit(repo: Path = REPO) -> str:
    """The commit, 7 characters, of the WORKLOG.md in the working tree: its
    last commit, when the working tree's WORKLOG.md equals it. Stop(2)
    otherwise, since a citation names the commit that holds the line."""
    commit = _worklog_last_commit(Path(repo))
    if commit is None:
        raise Stop(2, "WORKLOG.md has no commit; the summaries cite its lines at a commit, nothing written")
    if _worklog_differs(Path(repo), commit):
        raise Stop(2, f"WORKLOG.md differs from its last commit {commit[:7]}; commit it first, since the "
                      "summaries cite its lines at a commit. Nothing written")
    return commit[:7]


class Worklog:
    """WORKLOG.md's lines, found by their text (optionally inside one dated
    entry, named by its heading), and cited as WORKLOG.md@<commit>:<line>:
    the line of that commit's WORKLOG.md (`git show <commit>:WORKLOG.md`).
    Entries are added at the top, so the line numbers of the working tree
    move; a citation at a commit does not. An anchor or heading that is not
    there exactly once is Stop(2)."""

    def __init__(self, text: str, commit: str):
        self.text = text
        self.lines = text.split("\n")
        self.commit = commit

    @classmethod
    def read(cls, repo: Path = REPO) -> "Worklog":
        path = Path(repo) / "WORKLOG.md"
        if not path.is_file():
            raise Stop(2, "WORKLOG.md missing, nothing written")
        return cls(path.read_text(encoding="utf-8"), worklog_commit(Path(repo)))

    def entry(self, heading: str) -> tuple[int, int]:
        """The first and last line numbers of the entry whose heading line is `heading`."""
        starts = [n for n, line in enumerate(self.lines, 1) if line == heading]
        if len(starts) != 1:
            raise Stop(2, f"WORKLOG.md: the entry {heading!r} is there {len(starts)} times, not once; "
                          "nothing written")
        end = next((n - 1 for n, line in enumerate(self.lines, 1) if n > starts[0] and line.startswith("## ")),
                   len(self.lines))
        return starts[0], end

    def line(self, anchor: str, entry: str | None = None) -> int:
        """The number of the one line (of `entry`, if given) that holds `anchor`."""
        first, last = self.entry(entry) if entry else (1, len(self.lines))
        hits = [n for n in range(first, last + 1) if anchor in self.lines[n - 1]]
        if len(hits) != 1:
            where = f"the entry {entry!r}" if entry else "WORKLOG.md"
            raise Stop(2, f"{where} has {len(hits)} lines with {anchor!r}, not 1; nothing written")
        return hits[0]

    def ref(self, *numbers: int) -> str:
        """WORKLOG.md@<commit>:<line> or :<first>-<last> over the given line numbers."""
        lo, hi = min(numbers), max(numbers)
        return f"WORKLOG.md@{self.commit}:{lo}" + ("" if lo == hi else f"-{hi}")

    def cite(self, *anchors: str, entry: str | None = None) -> str:
        """The citation of the lines that hold `anchors` (first to last)."""
        return self.ref(*(self.line(a, entry) for a in anchors))

    def block(self, block: str) -> str | None:
        """The citation of a block of whole lines, or None when it is not there."""
        at = self.text.find(block)
        if at < 0 or (at > 0 and self.text[at - 1] != "\n"):
            return None
        first = self.text.count("\n", 0, at) + 1
        return self.ref(first, first + block.count("\n"))


# --- run files ---------------------------------------------------------------

def sha256_file(path: Path | str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_file_entry(path: Path | str, repo: Path = REPO) -> dict:
    """{"name": <path relative to the repository>, "sha256": ..., "bytes": ...}."""
    p = Path(path)
    if not p.is_absolute():
        p = repo / p
    try:
        name = p.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        raise Stop(2, f"run file outside the repository: {p.name}") from None
    return {"name": name, "sha256": sha256_file(p), "bytes": p.stat().st_size}


def resolve_run_files(patterns: list[str], repo: Path = REPO) -> list[Path]:
    """The run files named by `patterns` (paths relative to the repository,
    globs allowed), each glob's matches sorted, in the order given; duplicates
    dropped. A plain name that does not exist, or a glob that matches
    nothing, is Stop(2) naming every one that is missing."""
    found: list[Path] = []
    missing: list[str] = []
    for pattern in patterns:
        if glob.has_magic(pattern):
            matches = sorted(Path(m) for m in glob.glob(str(repo / pattern)) if Path(m).is_file())
            if not matches:
                missing.append(f"{pattern} (no match)")
            found += matches
        else:
            p = repo / pattern
            if p.is_file():
                found.append(p)
            else:
                missing.append(pattern)
    if missing:
        raise Stop(2, "run files missing, nothing written:\n" + "\n".join(missing))
    seen, out = set(), []
    for p in found:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


# --- privacy -----------------------------------------------------------------

def privacy_patterns(repo: Path = REPO) -> list[tuple[str, re.Pattern]]:
    """harness.scrapeimport's generic patterns and identity patterns (the
    laptop's user and host, git user.name and user.email, the lines of
    private/vm-strings.txt), plus IPv4 addresses. identity_patterns' notes
    on stdout are kept out of this command's output."""
    with contextlib.redirect_stdout(io.StringIO()):
        identity = identity_patterns(repo)
    return GENERIC_PATTERNS + identity + [("IPv4 address", IPV4)]


def privacy_problems(text: str, repo: Path = REPO) -> list[str]:
    """`line <n>: <pattern name>` for every hit; never the matched text."""
    patterns = privacy_patterns(repo)
    return [f"line {n}: {what}" for n, line in enumerate(text.split("\n"), 1)
            for what, rx in patterns if rx.search(line)]


# --- the summary -------------------------------------------------------------

def shape_problems(experiment: str, data: dict) -> list[str]:
    """What in `data` does not have the summary's shape."""
    p: list[str] = []
    if not isinstance(data, dict):
        return ["the summary is not a dict"]
    if missing := [k for k in SHAPE if k not in data]:
        p.append(f"missing keys: {', '.join(missing)}")
    if extra := sorted(set(data) - set(SHAPE)):
        p.append(f"unknown keys: {', '.join(extra)}")
    if experiment not in EXPERIMENTS:
        p.append(f"unknown experiment {experiment!r}")
    if data.get("experiment") != experiment:
        p.append(f"experiment is {data.get('experiment')!r}, not {experiment!r}")
    if "command" in data and data["command"] != command(experiment):
        p.append(f"command is not {command(experiment)!r}")
    for key in ("finding", "hardware", "hardware_source"):
        if key in data and not (isinstance(data[key], str) and data[key]):
            p.append(f"{key} is not a non-empty string")
    if "runs" in data and not _is_int(data["runs"]):
        p.append("runs is not an int")
    for key in ("aibrix", "harness", "differences"):
        if key in data and not (isinstance(data[key], list) and all(isinstance(v, str) for v in data[key])):
            p.append(f"{key} is not a list of strings")
    for key, keys in (("headline", HEADLINE_KEYS), ("derived", DERIVED_KEYS), ("run_files", RUN_FILE_KEYS)):
        if key not in data:
            continue
        if not isinstance(data[key], list):
            p.append(f"{key} is not a list")
            continue
        for i, item in enumerate(data[key]):
            if not isinstance(item, dict) or set(item) != set(keys):
                p.append(f"{key}[{i}] does not have exactly the keys {', '.join(keys)}")
                continue
            if "worklog" in item and not (isinstance(item["worklog"], str) and WORKLOG_REF.match(item["worklog"])):
                p.append(f"{key}[{i}].worklog is not WORKLOG.md@<commit>:<line>")
            if key == "headline":
                if not (isinstance(item["value"], str) or _is_number(item["value"])):
                    p.append(f"headline[{i}].value is not a number or string")
                if not _is_int(item["runs"]):
                    p.append(f"headline[{i}].runs is not an int")
            if key == "run_files":
                if not (isinstance(item["sha256"], str) and SHA256.match(item["sha256"])):
                    p.append(f"run_files[{i}].sha256 is not a sha256")
                if not _is_int(item["bytes"]):
                    p.append(f"run_files[{i}].bytes is not an int")
    if isinstance(data.get("headline"), list) and not data["headline"]:
        p.append("headline is empty")
    if isinstance(data.get("run_files"), list) and not data["run_files"]:
        p.append("run_files is empty")
    return p


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def summary_json(data: dict) -> str:
    """The data, sorted keys, 2-space indent, trailing newline."""
    return json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def _md(s) -> str:
    return str(s).replace("|", "\\|")


def summary_markdown(data: dict) -> str:
    """A short rendering of the summary for a reader."""
    lines = [f"# Summary: {data['experiment']}", "",
             f"Written by `{data['command']}` from the run files below (git-ignored, under `runs/`); "
             "`summary.json` holds the same data. Do not edit by hand.", "",
             "`WORKLOG.md@<commit>:<line>` is that line of `WORKLOG.md` as of the commit "
             "(`git show <commit>:WORKLOG.md`); new entries go on top and move the lines of later versions.", "",
             f"**Finding:** {data['finding']}", "",
             "## Headline numbers", ""]
    for h in data["headline"]:
        lines.append(f"- {h['text']} (value: {h['value']}; runs: {h['runs']}; "
                     f"source: `{h['source']}`; {h['worklog']})")
    lines += ["", "## Derived numbers", ""]
    if data["derived"]:
        lines += [f"- {d['text']} (method: {d['method']}; {d['worklog']})" for d in data["derived"]]
    else:
        lines.append("None.")
    lines += ["", "## Where the run files differ from WORKLOG.md", ""]
    if data["differences"]:
        lines += [f"- {d}" for d in data["differences"]]
    else:
        lines.append("None.")
    lines += ["", "## Provenance", "",
              f"- Runs: {data['runs']}",
              "- AIBrix (the gateway that ran): " + (", ".join(f"`{c}`" for c in data["aibrix"])
                                                     or "none listed (see the differences above)"),
              "- Harness: " + (", ".join(f"`{c}`" for c in data["harness"]) or "not recorded in the run files"),
              f"- Hardware: {data['hardware']} (source: {data['hardware_source']})",
              "", "## Run files", "",
              "| file | bytes | sha256 |", "|---|---:|---|"]
    lines += [f"| `{_md(f['name'])}` | {f['bytes']:,} | `{f['sha256']}` |" for f in data["run_files"]]
    lines += ["", "## Command", "", "```", data["command"], "```", ""]
    return "\n".join(lines)


def write_summary(experiment: str, data: dict, out_dir: Path | str, force: bool = False,
                  repo: Path = REPO) -> list[Path]:
    """Write out_dir/summary.json and out_dir/summary.md. Nothing is written
    if the data does not have the summary's shape, if either text fails the
    privacy check (the problems are given without the values), or if out_dir
    exists and `force` is not set. Returns the paths written."""
    out_dir = Path(out_dir)
    if problems := shape_problems(experiment, data):
        raise Stop(2, "the summary does not have its shape, nothing written:\n" + "\n".join(problems))
    files = {"summary.json": summary_json(data), "summary.md": summary_markdown(data)}
    hits = [f"{name}:{hit}" for name, text in files.items() for hit in privacy_problems(text, repo)]
    if hits:
        raise Stop(2, "privacy check found, nothing written:\n" + "\n".join(hits))
    if out_dir.exists() and not force:
        raise Stop(2, f"{_display(out_dir, repo)} exists; use --force to write over its summary")
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, text in files.items():
        (out_dir / name).write_text(text, encoding="utf-8")
        written.append(out_dir / name)
    return written


def _display(path: Path, repo: Path = REPO) -> str:
    """A path for messages: relative to the repository when inside it, else its name only."""
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return path.name
