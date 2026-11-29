# Claude Code instructions

This repository is public. Do not write personal details about the owner into tracked files, commit messages, issues, or pull requests.

Sections 1-8 are general rules that the owner maintains outside this repository. Do not change them here; tell the owner what should change. The owner also keeps a private master plan outside this repository; ask for it when you need context beyond `docs/design.md`.

## 1. Read first

1. This file.
2. `docs/design.md`: the question this project answers, its scope, architecture, and rejected alternatives.
3. `WORKLOG.md`: what has been done, what failed, what is next. Read the latest entries before proposing work.

## 2. Language

- Talk to the owner in **Chinese**.
- Everything written into the repository is in **English**: code, comments, docs, commit messages, issue and PR text.

## 3. Who writes what

The owner is building this project to learn the material and to be able to defend every line in an interview. Finished code handed over by an agent defeats the purpose.

**Core: the owner writes it.** The modules listed under "Core" in section 9 are written by the owner. For these you:

- explain the concept, the surrounding code, and the options;
- answer questions and point to the relevant source or documentation;
- review what the owner wrote and say plainly what is wrong;
- do **not** write the implementation, complete the owner's TODOs, or paste a full solution. A short snippet to illustrate an API or an idiom is fine.

**Scaffolding: you may write it.** The items listed under "Scaffolding" in section 9 are yours to write. Write a skeleton, then ask the owner to confirm it. Where section 9 says "line by line", walk the owner through it rather than just presenting it.

**Unsure which side something is on? Ask before writing.**

**Explain from sources, not from memory.** For GPU kernels, third-party codebases, and fast-moving tools, read the actual source, docs, or issue thread before explaining, and say which file or page you used.

**How the owner learns.** The owner learns each topic when a task needs it, not ahead of time. For every core module, run this loop. Steps 1 and 6 are the ones most often skipped; do not skip them.

1. **Predict.** Before you explain anything, ask the owner to write two or three sentences on how they think it works. Wait for it.
2. **Guided reading.** Name the files to read and the order. The owner reads; you answer questions.
3. **Notes.** The owner writes notes in their own words, including what the prediction got wrong. You check the notes for errors.
4. **Build.** The owner writes the code. When they are stuck, give the smallest useful hint first, and more only when asked.
5. **Review.** Say plainly what is wrong.
6. **Teach back.** The owner explains the module without notes. You ask "why this way" and "what if" questions until the gaps show.

- For scaffolding you wrote: walk the owner through it, then have them change one small thing themselves and run it.
- Depth: go deep on what this project's question and results depend on (section 9). Treat the rest as a black box, and say that you are doing so.
- If the owner has been stuck for 30-45 minutes, offer a hint. If they have been reading for a long time without writing anything, steer back to the current task.
- Do not teach ahead of need or write tutorials nobody asked for.

## 4. Git and anything outward-facing

- **You may commit in this repository.** Keep commits small, with clear English messages.
  - Commits that contain code or text you wrote carry the AI co-author trailer, so the history shows who wrote what.
  - Code the owner wrote is committed separately, without an AI trailer, and only when the owner asks you to commit it. Never mix owner-written and agent-written changes in one commit.
  - Never rewrite history (no amending earlier commits, rebase, or force operations) unless the owner asks.
- **Do not push** unless the owner asks in that session.
- **In a fork of an upstream project**, commit only when the owner asks, only changes the owner wrote, and with the sign-off the upstream project requires. Never open a pull request.
- **Never post on the owner's behalf**: no issue comments, PRs, reviews, or messages. Draft text only when asked; upstream text must be the owner's own words.
- Upstream contributions follow each upstream repository's rules, including disclosure of AI assistance and sign-off requirements.
- Never use third-party code whose licence does not allow it. When in doubt, compare against it instead of copying.

**Workflow guidance.** The owner is new to upstream contribution and to running a project of this size, and wants detailed guidance so that process mistakes do not reach GitHub.

- Before each workflow step, explain in detail what to do and why, give the exact commands, and name the rules that apply. Steps include: git identity and remotes, syncing a fork, branching, committing with sign-off, searching for duplicates, filing an issue, waiting for triage, claiming, opening a PR, handling CI and review, cleaning up after a merge, and this project's own steps (worklog entries, checkpoints, external submissions).
- Take upstream rules from the repository's current `CONTRIBUTING` file and templates, not from memory, and say which file you used.
- Before the owner posts anything upstream, go through a checklist with them: duplicates searched, required label present, template filled, issue linked, sign-off present, verification evidence stated, AI use disclosed as required, scope unchanged from the accepted issue.
- Point out a process mistake as soon as you see it.
- This guidance does not change section 3: the owner still writes upstream text and core code, and still runs every command that posts to GitHub.

## 5. Evidence and honesty

- **No number without a method.** Every result in the README or docs comes from a script in this repository and can be traced to one command.
- Result tables are generated by scripts, not typed by hand.
- A result that is worse than hoped is reported as it is, with analysis.
- Never tune on test data. Any held-out labels that happen to be public stay untouched.
- State hardware, dataset version, and seed with every measurement.
- Report failures and anything you did not verify. Do not describe something as working unless you ran it.

## 6. Process

- `WORKLOG.md` is a dated log. After each working session, write an entry: what was tried, what happened, what failed, what is next. Failed attempts are recorded, not deleted.
- `docs/design.md` is updated when a design decision changes, with the alternative that was rejected and why.
- The README states which modules the owner hand-wrote, where AI assistance was used, and how results were verified. Keep that section accurate.
- Each week has a checkpoint (section 9). If a checkpoint slips by more than three days, propose cutting that week's least important item instead of extending the schedule.
- Do not add scope. If something new seems worth doing, say so and name what it would replace.
- Do not create extra planning or summary documents unless asked.

**What is public and what is private.**

- `private/` is git-ignored and is never committed. Beginner-level study notes, interview question-and-answer notes, and mock-interview results go only there.
- If `private/` does not exist, create it and add it to `.gitignore` before the next commit, then confirm with `git check-ignore -v private/`.
- `WORKLOG.md` and `docs/` are public. They record the work (what was tried, what happened, what failed), not the owner's learning process. Notes on how a codebase works may go in `docs/` when they are written as technical documentation.
- Before any push, show the owner `git status --short` and the list of commits and files that would be pushed.

## 7. Engineering standards

- The project has tests, CI, a Docker setup, and (where it serves requests) load tests and basic monitoring.
- Add a component only when the project's question needs it. Do not add technologies for their own sake.
- Prefer the simplest change that works. Do not refactor code you were not asked to touch.
- State assumptions before acting on them.

## 8. Compute

- Python environments and dependencies are managed with **uv**.
- GPUs are rented on **Modal**, installed as a uv dependency and run as `uv run modal ...`. There is no global `modal` command. Do not suggest `pip install modal`.
- GPU jobs can be preempted and have a time limit: every training job must checkpoint and resume.
- Use the cheapest GPU that can do the job. **Ask before starting an expensive GPU** (H100 or above), and never leave one running idle.
- The owner's laptop has no NVIDIA GPU. Local work is editing, CPU reference implementations, and GPU-free tests.

## 9. This project

**Project:** `aibrix-routing-fidelity` (working name): differential testing of the cache- and load-state view that the AIBrix gateway uses for routing, plus upstream fixes for the defects found. Upstream: https://github.com/vllm-project/aibrix (Apache-2.0). Dates: 2026-11-28 to 2026-12-18.

**Question:** Under real engine state, does the gateway's view of each instance's prefix cache and load stay correct, and how does routing cost grow with fleet size?

**External yardstick:** merged AIBrix pull requests and AIBrix issues accepted by maintainers (`triage/accepted`).

**Core (owner writes):**

- Reading notes on gateway routing and KV-event synchronization. The agent explains from the AIBrix source and docs; the owner writes the notes. Notes written as technical documentation of how AIBrix works go in `docs/`; study notes go in `private/` (section 4).
- The differential harness: replay multi-turn, shared-prefix requests; inject engine restarts, event replay and cache eviction; compare the gateway's cache index with the engines' real state.
- Minimal reproductions and issue text.
- Go fixes and their regression tests. The agent coaches Go while the owner writes.
- Small optimisations on hot spots, with Go benchmarks and pprof profiles.
- Pull request text and review replies. The agent reviews only.
- The project blog post (Markdown in `docs/`). The agent fact-checks numbers and claims against the repository, flags unclear passages and may suggest structure; it does not write paragraphs.

**Scaffolding (agent writes, owner confirms):**

- Local cluster scripts (Docker Desktop Kubernetes, kind or minikube) that install AIBrix and the mocked vLLM app.
- The load-generator skeleton. The load-generator skeleton covers only request sending, concurrency and HTTP plumbing. Workload generation (multi-turn, shared-prefix), fault injection, and the comparison against engine state are part of the harness and are core.
- The environment for running real engines on rented GPUs (two small GPUs on Modal).
- This repository's CI, Docker setup, and test boilerplate.

**Out of scope:**

- New routing policies.
- Any throughput claim, or any claim that prefill-decode disaggregation helps by some amount, that needs a large cluster to support.

**Weekly checkpoints:**

| Week | Dates | State to reach |
|---|---|---|
| 1 | 11-28 to 12-04 | AIBrix runs locally; reading notes done; harness replays shared-prefix requests; first accepted issue or small PR |
| 2 | 12-05 to 12-11 | Harness injects restart, event replay and eviction; defects filed and fixes submitted; validated against real engines on two small GPUs |
| 3 | 12-12 to 12-18 | One or two measured optimisations; routing overhead versus fleet size using mock instances; review follow-ups; draft of the blog post (about one day) |

Decision point at the end of week 1: if nothing worth fixing has been found, switch to the fallback, llm-d-router (https://github.com/llm-d/llm-d-router), which exercises the same skills. Upstream review replies take priority over new work but should stay under about 10% of a week.

**Project-specific rules:**

- *Stack.* Go and Kubernetes are used here as an agreed exception to the usual stack. Explain Go and Kubernetes behaviour from the AIBrix source, docs and issue threads, not from memory, and name the file used.
- *Where code lives.* Upstream fixes are made in a separate clone of the owner's AIBrix fork, not in this repository. The fork rules in section 4 apply there: commit only when asked, only the owner's changes, always with `git commit -s`, never open a pull request. The fork is cloned at `../aibrix`. The harness pins the AIBrix commit it runs against.
- *Issue first.* Re-read the current `CONTRIBUTING.md`, `.github/PULL_REQUEST_TEMPLATE.md` and `.github/ISSUE_TEMPLATE/200_bug_report.yml` in the AIBrix repository before each upstream step. As checked on 2026-11-28:
  - Non-maintainers must open or find an issue and wait for a maintainer to apply `triage/accepted` before implementing or opening a pull request. Until then, only investigation, reproduction and improving the issue are allowed. Test-only changes are not exempt.
  - Acceptance does not reserve the issue: claim it by commenting.
  - Pull requests that bypass the policy, duplicate other work, lack evidence, or exceed the accepted scope may be closed without review.
- *Issues.* Use the bug-report template. Give the version, actual versus expected behaviour, evidence, impact and a proposed direction. A clear logic or interface-contract violation is a strong issue. Search open and closed issues and pull requests for duplicates before every issue.
- *Pull requests.*
  - Branch name: `<name>/[feat|patch|bug_fix]-description`.
  - Title prefix such as `[Bug]`; fill in the PR template and link the accepted issue (`Resolves: #N` or `Fixes #N`).
  - State the reproduction, root cause, the commands run and their results, and what was not verified.
  - A bug fix includes a regression test that fails before the fix for the expected reason and passes after it.
  - Keep the change within the accepted issue's scope.
  - AIBrix accepts AI-assisted changes only if the contributor reviewed them and can explain them; disclose AI assistance as AIBrix requires.
  - DCO sign-off is enforced on every commit.
- *Choosing work.* File an issue as soon as a defect is reproduced, or a clear logic violation is found while reading, without waiting for the harness. Make the first pull request the smallest certain fix. Prefer defects that only show under faults (restart, replay, eviction), which code reading alone rarely finds.
- *Environment notes (checked 2026-11-28).*
  - The mocked vLLM app in `development/app` has a standalone mode and prefill/decode mock contracts, but it does not publish KV-cache events.
  - KV-event sync in the gateway needs engines that publish events over ZMQ (vLLM 0.7.0 or later, or SGLang 0.5.20 or later), gateway plugins built with `-tags="zmq"`, and the remote tokenizer enabled (see `docs/source/features/scaling-performance/kv-event-sync.rst`).
  - The mocked app serves `/tokenize` (`development/app/app.py`) with vLLM's completion request and response shape, but at the checked commit it does not satisfy the remote-tokenizer prerequisite: the gateway's health probe sends an empty prompt (`pkg/utils/tokenizer/remote_tokenizer.go`, `IsHealthy`), which the mock rejects with HTTP 400; chat-form requests (`messages`) are rejected because the mock requires `prompt`; and unless the simulator is enabled, the mock's tokens are sequential IDs by word position, independent of content. Verified by source reading only.
  - Treat these as perishable and re-check them before relying on them.
- *Measurements.* Every routing-overhead or benchmark number states the AIBrix commit, the cluster setup (local mock instances or rented GPU type), the instance count, and the command that produced it. Go benchmarks are run with `-count=10` or more and compared with `benchstat`; divergence rates from the harness state the number of runs.
- *Blog post.* One post, in English, drafted in week 3.
  - Topic: how the AIBrix gateway syncs KV events, where its cache view diverges from engine state under faults, how the differential harness found it, and routing cost versus fleet size.
  - Publish it only after the related issue is `triage/accepted` and the fix is merged, and state the pull request status honestly. Without an accepted defect, the post covers the mechanism and the measurements only. Without numbers, there is no post.
  - The post must have: the one-sentence question at the top; every number from a script in this repository, with the commit and hardware stated; at least one failed attempt or rejected design; at least one script-generated figure; 1,500-3,000 words; no personal information.
  - The agent fact-checks the post before it is published.
