# Agent instructions

`CLAUDE.md` and `AGENTS.md` are the same file; `tests/test_agent_files.py` fails if they differ.
Edit both or neither.

## What this repository is

A study of one question: under real engine state, does the AIBrix gateway's view of each instance's
prefix cache stay correct, and how does routing cost grow with fleet size? It holds a differential
harness in Python that replays shared-prefix requests against a local cluster, injects faults
(restart, cache eviction, lost KV events) and compares the gateway's cache index with the engines'
own state; minimal reproductions of the divergences found; Go benchmarks that run inside an AIBrix
checkout; and the results. AIBrix itself (https://github.com/vllm-project/aibrix) is not in this
repository.

## Commands

```bash
uv sync --locked                                  # Python 3.12 or later; uv only, no pip
uv run pytest                                     # all tests (CI); no cluster, GPU or run files needed
uv run pytest -q tests/test_compare.py            # one file; add -k <name> for one test
git ls-files -z '*.sh' | xargs -0 -n1 bash -n     # shell syntax (CI)
uv run python -m harness.wrapup readme --check    # exits 1 when the README's results block is stale
uv run python -m harness.wrapup readme            # regenerate that block from committed files
uv run python -m harness.wrapup summary <experiment>   # write results/<experiment>/summary.* from runs/; --force to overwrite
```

Everything else needs more than Python:

- `cluster/up.sh`, `cluster/vllm/up.sh`, `cluster/smoke.sh`, `cluster/down.sh`: a local kind cluster
  with AIBrix built from the checkout in `../aibrix`. It needs Docker, kind, kubectl and make, an
  arm64 host, and about 10 GiB of memory for Docker. The fault experiments (`harness.evict`,
  `harness.lost` and the others) run against it.
- `harness.modal_ttft`, `harness.modal_validate`: GPU containers on Modal, which are billed. Modal is
  a project dependency; its command line is `uv run modal`.
- `bench/run-fleet-bench.sh`, `bench/run-profiles.sh`: Go benchmarks and profiles on an export of
  the pinned AIBrix commit. They need Go (the profiles also libzmq); the fleet benchmark stops the
  kind node while it runs.
- `bench/make-scrape-bundle.sh`, `bench/vm/`: a measurement on a rented cloud VM, which is billed;
  `harness.scrapeimport` checks and places what comes back.

The commands of every experiment are in `README.md` under "Reproducing". Each harness module's
docstring lists its own subcommands and what they need.

## Where things are

- `harness/`: the differential harness. Its command-line modules run from the repository root as
  `uv run python -m harness.<module>`; the others are libraries. `harness/wrapup/` makes the
  summaries and the README table.
- `tests/`: unit tests of the harness and of the scripts under `bench/`.
- `cluster/`: the local kind cluster: its scripts and the kustomize overlays for the gateway, the
  mock engines and the vLLM CPU engines.
- `repro/`: minimal reproductions, one directory each.
- `bench/`: Go benchmark and test files that are copied into an AIBrix checkout, the scripts that
  run them, their test data, and `bench/vm/` for the measurement on a rented VM.
- `results/`: committed result files and, for each experiment, `summary.json` and `summary.md`.
- Git-ignored and never committed: `runs/` (raw run files), `private/` and `CLAUDE.local.md`.

## AIBrix

- The cluster and the harness run against one pinned AIBrix commit, `1d3b1b005a06`. `cluster/up.sh`
  refuses a checkout at another commit or one with local changes; `AIBRIX_COMMIT=<commit>` builds
  the cluster of an earlier result again. Every result names the commit it ran at.
- A statement about AIBrix or vLLM behaviour in `docs/` or `WORKLOG.md` cites the source file and
  line at a named commit. Read the source at that commit before writing one.
- Changes to AIBrix are not made in this repository. They follow AIBrix's own `CONTRIBUTING.md` and
  `AGENTS.md`.

## Rules that protect the results

- Every number in the README, `docs/` or a summary can be traced to one command and to the run or
  result files it came from.
- The README's results table sits between `<!-- results-table:start -->` and
  `<!-- results-table:end -->` and is generated (`harness.wrapup readme`). The summaries are
  generated too (`harness.wrapup summary`). Neither is typed or edited by hand;
  `tests/test_wrapup_readme.py` fails when the block is stale.
- Files under `results/` are written by harness and bench commands: the README's "Reproducing"
  section gives those of its table, and each module's docstring or script header gives its own.
  They are never edited by hand, moved or deleted. The commands that place them refuse a file in
  which their privacy scan finds a path or an identity string of the machine that ran; raw run
  files stay in `runs/`.
- A run counts only if its validity checks pass (`harness.verify`, `harness.evictcheck`,
  `harness.lostcheck`, `harness.ttft`). What the harness compares and what counts as a divergence
  is defined in `docs/design.md`; a change to either is recorded there first.
- Every measurement states the AIBrix commit, the cluster or hardware, the number of instances and
  of runs, and the command. Go benchmarks run 10 rounds or more and are compared with `benchstat`.
- A result worse than hoped, a failed attempt and a deviation from the protocol are reported as
  they are (`WORKLOG.md`; README, "Verification").
- Summaries cite `WORKLOG.md@<commit>:<line>`, and two tests read a file at a parent commit.
  Rewriting published history breaks both, and the tests need a full clone (CI sets
  `fetch-depth: 0`).

## Verification

- Before a change is reported done: `uv run pytest`, and `bash -n` on every changed shell script.
- Changed anything the README table or a summary reads: regenerate it and check that the diff is
  the one intended; `readme --check` must exit 0.
- With `runs/` present and `WORKLOG.md` committed, tests recompute the summaries from their run
  files and compare the committed summaries with the result. Otherwise they are skipped: say so
  when a change to a comparison was not checked against run files.
- Say what ran, what passed and what was not verified.

## Conventions

- English in code, comments, docs and commit messages.
- No formatter or linter is configured: do not reformat files; follow the style of the file edited.
- `WORKLOG.md` is a dated log, newest entry first: what was tried, what happened, what failed and
  what follows from it. Earlier entries are not rewritten; a correction is a new entry.

## Documents

- `docs/design.md`: the question, the scope, the architecture and every design decision with its
  options and the rejected ones (section 5). Code, tests, the README and `WORKLOG.md` cite its
  sections by number (for example 5.20): sections are added, never renumbered or removed. It is
  updated when a decision changes.
- `README.md`: the results table, the upstream contributions, how to reproduce each result and
  how each was verified.
- `WORKLOG.md`: what was tried, found and failed, by date.
- `results/<experiment>/summary.md`: an experiment's numbers with their sources.
- `docs/blog.md`: the write-up, a draft.
