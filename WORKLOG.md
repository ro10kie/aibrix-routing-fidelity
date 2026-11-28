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

**Failed or not done**

- Docker Desktop was not running, so nothing was run locally.

**Decisions**

- How the laptop gets engine KV state (`docs/design.md`, section 5.1). Decided: run a vLLM CPU spike in week 1, capped at one day. If it fails, wait for real engines on rented GPUs. Build a harness-side fake publisher in week 2.
- Still open: whether the harness is written in Go or Python (`docs/design.md`, section 5.2).

**Next**

- Write the skeleton for `README.md`.
- Draft the week-1 plan.
