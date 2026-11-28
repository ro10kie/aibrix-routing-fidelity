# Worklog

Dated entries, newest first. Failed attempts stay in the log.

## 2026-11-28 — Kickoff

**Done**

- Wrote `CLAUDE.md` (agent rules plus the project section).
- Checked the plan's time-sensitive facts against GitHub and vendor pages:
  - AIBrix: v0.8.0 is still the latest release, about 5,200 stars, Apache-2.0.
  - Contribution rules: the issue-first policy and the templates are unchanged since late October, and a DCO check runs on pull requests.
  - The precedent fix, #2907, merged in 4 days.
  - Modal GPU prices are unchanged.
- Read the AIBrix source at `5eb34877ee63` to see how the gateway learns engine KV state (`docs/design.md`, section 3).

**Findings**

- The mocked vLLM app publishes no KV events. On the laptop, the gateway's cache index cannot be compared with engine state using the mock alone.
- The mock's `/tokenize` fails the gateway's remote-tokenizer health probe, because the probe sends an empty prompt and the mock returns 400. The mock also rejects chat-form tokenize requests. Without the simulator, its token IDs do not depend on content. Found by source reading only; not run. This could be a small, clear issue candidate: the mock does not behave like vLLM's `/tokenize` contract. No duplicate was found.
- `test/kv-event-sync-e2e.rst` refers to a test file that no longer exists.
- KV-event fault handling has had many recent fixes (#3140, #3203, #3385, #3114, #3125). Fault-only defects may be harder to find than planned.
- The vLLM CPU image for arm64 exists (`vllm/vllm-openai-cpu:v0.34.0-arm64`). Whether it runs under Docker Desktop with KV events enabled has not been tested.

- Set up the local environment:
  - Forked AIBrix and cloned it to `../aibrix` (`origin` is the fork, `upstream` is `vllm-project/aibrix`).
  - Pinned AIBrix commit: `5eb34877ee63`, the same commit the source reading used.
  - Docker Desktop is running with a VM of about 9.7 GiB of memory and 10 CPUs.
  - kind is installed.

**Failed or not done**

- Nothing has been run on a cluster yet.

**Decisions**

- How the laptop gets engine KV state (`docs/design.md`, section 5.1). Decided: run a vLLM CPU spike in week 1, capped at one day. If it fails, wait for real engines on rented GPUs. Build a harness-side fake publisher in week 2.
- Still open: whether the harness is written in Go or Python (`docs/design.md`, section 5.2).

**Next (week-1 plan, agreed 2026-11-28)**

- 11-28:
  - Start Docker Desktop and size its VM.
  - Fork AIBrix and clone it to `../aibrix`.
- 11-29:
  - Reproduce the mock `/tokenize` empty-prompt rejection; if confirmed, search for duplicates and file the issue.
  - Write reading notes on the KV-event path.
  - Agent: local cluster scripts.
- 11-30:
  - vLLM CPU spike, capped at one day.
  - Write reading notes on the routing path.
- 12-01:
  - Decide the harness language.
  - Write the workload generator.
  - Agent: load-generator skeleton.
- 12-02:
  - Record the routing decision for each request.
  - Compare with engine prefix-cache hits if the spike worked.
  - Follow up on triage.
- 12-03:
  - If the issue is accepted: write the smallest fix and a regression test.
  - Otherwise: keep reading the code for logic violations.
- 12-04:
  - Week-1 checkpoint.
  - Decide whether to stay on AIBrix or switch to llm-d-router.
- If more than three days behind: cut the load-state comparison and keep the cache-index comparison.
