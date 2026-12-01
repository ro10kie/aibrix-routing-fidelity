# Worklog

Dated entries, newest first. Failed attempts stay in the log.

## 2026-11-30 — Schedule changed; checkpoint-1 plan

**Done**

- Stopped tracking `CLAUDE.md`. It is git-ignored now; earlier versions stay in the history.
- Replaced the README's authorship section with a verification section.
- Updated `docs/design.md`:
  - the schedule is now two checkpoints ending 12-13 (section 2);
  - the harness-language options and a recommendation (section 5.2);
  - the two candidate defects (section 7).

**Decisions**

- Schedule: two checkpoints, 11-28 to 12-04 and 12-05 to 12-13, instead of three weekly checkpoints ending 12-18. The content of the third week moves into checkpoint 2.
- GPU spending limits: $15 for checkpoint 1, $60 for checkpoint 2.
  - Checkpoint 1 is meant to need no GPU. Its limit covers one L4 for verifying the restart candidate against a real engine, used only if the vLLM CPU spike fails.
  - Checkpoint 2's limit covers two small GPUs (L4 or A10) for validation against real engines.
- Still open: the harness language (`docs/design.md`, section 5.2; recommendation: Python).

**Failed or not done**

- The 11-29 and 11-30 items of the 11-28 plan were not done: the `/tokenize` reproduction, the local cluster scripts and the vLLM CPU spike. Nothing has run on a cluster yet. Checkpoint 1 is about two days behind the old plan, which is still inside the three-day rule.

**Next: checkpoint 1 plan (to 12-04)**

Target: AIBrix runs locally; vLLM CPU spike done; the harness replays shared-prefix requests and injects restarts; the two candidate defects verified or rejected; issues filed for the confirmed ones.

- 11-30:
  - Local cluster scripts: kind, AIBrix at `5eb34877ee63`, the mocked vLLM app. AIBrix runs locally.
  - Choose the harness language.
- 12-01:
  - vLLM CPU spike, capped at one day (the image is about 1.3 GB; the download needs a go-ahead).
  - Reproduce the mock `/tokenize` empty-prompt rejection on the cluster. Search for duplicates.
- 12-02:
  - Harness: replay shared-prefix requests and record the routing decision for each one.
  - Confirm the comparison: what is compared with engine state and what counts as a divergence. No divergence is reported before this.
- 12-03:
  - Harness: inject restarts (engine container restart in the same pod, and pod deletion).
  - Verify or reject the restart candidate: on CPU engines if the spike worked, otherwise on one rented L4. Write a minimal reproduction if it is confirmed.
- 12-04:
  - Issue drafts for the confirmed candidates, edited and posted from the owner's account.
  - Fresh-context review of the checkpoint's changes, then the checkpoint-1 report: what was built, numbers, how each was verified, what failed, money spent.
  - Decide whether to stay on AIBrix or switch to llm-d-router.
- If more than three days behind: cut the load-state comparison and keep the cache-index comparison.

## 2026-11-29 — Reading the KV-event path

**Done**

- Read the KV-event path at `5eb34877ee63`:
  - `pkg/utils/syncprefixcacheindexer/events.go`;
  - the pod lifecycle handlers in `pkg/kvevent/manager.go`;
  - the sequence handling in `pkg/cache/kvcache/zmq_client.go`.

**Findings**

- Candidate defect: an engine restart inside the same pod may leave stale index entries (`docs/design.md`, section 7). Not verified.
- `AllBlocksCleared` in `syncprefixcacheindexer` is an empty placeholder. Its handler `ProcessAllBlocksCleared` is not called outside tests, and its comment says the event is "not implemented". In fact the event is handled on a different path: `pkg/kvevent/handler.go` → `PurgePodPrefixCache` → `RemovePrefix`. This is a stale comment plus dead code: a low-value cleanup that has not been filed.

**Failed or not done**

- The `/tokenize` reproduction and the local cluster scripts planned for 11-29 were not done.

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
  - Local cluster scripts.
- 11-30:
  - vLLM CPU spike, capped at one day.
- 12-01:
  - Decide the harness language.
  - Write the workload generator.
  - Load-generator skeleton.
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
