# Worklog

Dated entries, newest first. Failed attempts stay in the log.

## 2026-11-30 — Harness language; candidate defects

**Done**

- Wrote down the harness-language options and the two candidate defects in `docs/design.md` (sections 5.2 and 7).

**Decisions**

- The harness is written in Python (`docs/design.md`, section 5.2). It shares no code with the gateway, so a mistake built into AIBrix's own Go types cannot also hide in the harness. The checkpoint-2 fake publisher can follow vLLM's Python publisher (`vllm/distributed/kv_events.py`) closely. Fixes, regression tests and Go benchmarks stay in Go in the AIBrix fork.

**Failed or not done**

- Nothing has run on a cluster yet.

**Next**

Checkpoint 1 target: AIBrix runs locally; vLLM CPU spike done; the harness replays shared-prefix requests and injects restarts; the two candidate defects verified or rejected; issues filed for the confirmed ones.

1. Local cluster scripts: kind, AIBrix at `5eb34877ee63`, the mocked vLLM app.
2. vLLM CPU spike, time-boxed to one day (`docs/design.md`, section 5.1).
3. Reproduce the mock `/tokenize` empty-prompt rejection on the cluster, and search for duplicates.
4. Harness: replay shared-prefix requests and record the routing decision for each one. Define what is compared with engine state and what counts as a divergence.
5. Harness: inject restarts (engine container restart in the same pod, and pod deletion).
6. Verify or reject the restart candidate, on CPU engines if the spike worked, otherwise on one rented L4. If it is confirmed, write a minimal reproduction.
7. Issues for the confirmed candidates.
8. Decide whether to stay on AIBrix or switch to llm-d-router.

## 2026-11-29 — Reading the KV-event path

**Done**

- Read the KV-event path at `5eb34877ee63`:
  - `pkg/utils/syncprefixcacheindexer/events.go`;
  - the pod lifecycle handlers in `pkg/kvevent/manager.go`;
  - the sequence handling in `pkg/cache/kvcache/zmq_client.go`.

**Findings**

- Candidate defect: an engine restart inside the same pod may leave stale index entries (`docs/design.md`, section 7). Not verified.
- `AllBlocksCleared` in `syncprefixcacheindexer` is an empty placeholder. Its handler `ProcessAllBlocksCleared` is not called outside tests, and its comment says the event is "not implemented". In fact the event is handled on a different path: `pkg/kvevent/handler.go` → `PurgePodPrefixCache` → `RemovePrefix`. This is a stale comment plus dead code: a low-value cleanup that has not been filed.

## 2026-11-28 — Kickoff

**Done**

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
