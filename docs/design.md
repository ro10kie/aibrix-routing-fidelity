# Design: routing-state fidelity in AIBrix

Status: skeleton, started 2026-11-28. Sections marked TODO are filled in as the work produces them.

## 1. Question

Under real engine state, does the gateway's view of each instance's prefix cache and load stay correct, and how does routing cost grow with fleet size?

## 2. Scope

In scope:

- A differential harness that replays multi-turn, shared-prefix requests, injects engine restarts, event replay and cache eviction, and compares the gateway's cache index with the engines' real state.
- Upstream issues and fixes, with regression tests, for defects the harness or code reading finds.
- Small measured optimisations of gateway hot spots, backed by Go benchmarks and pprof.

Out of scope:

- New routing policies.
- Throughput claims, or claims about how much prefill-decode disaggregation helps, that need a large cluster to support.

External yardstick: merged AIBrix pull requests and AIBrix issues accepted by maintainers (`triage/accepted`).

## 3. How the gateway learns engine state

Summary from reading AIBrix main at commit `5eb34877ee63` (2026-11-28). Not yet run.

- Engines publish KV-cache events over ZMQ. For each pod labelled `model.aibrix.ai/kv-events-enabled=true`, the gateway subscribes to a PUB socket at the pod IP. It also opens a DEALER socket to the engine's ROUTER socket to replay missed sequence numbers (`pkg/cache/kvcache/zmq_client.go`, `pkg/kvevent/manager.go`).
- The sync indexer (`pkg/utils/syncprefixcacheindexer`) stores the token blocks carried in `BlockStored` events, keyed by model and LoRA ID, and re-hashes them itself (XXHash). Request prefixes are then matched against these entries. Engine block hashes are used to apply `BlockRemoved` events.
- KV-event sync is enabled only when both `AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED` and `AIBRIX_PREFIX_CACHE_USE_REMOTE_TOKENIZER` are true (`pkg/kvevent/manager.go`, `validateConfiguration`). The gateway also needs to be built with `-tags="zmq"`.
- The remote tokenizer is probed with an empty prompt before use. If the probe fails, the gateway falls back to its default tokenizer and retries later (`pkg/utils/tokenizer/remote_tokenizer.go`, `pkg/plugins/gateway/algorithms/prefixcache/tokenizer_pool.go`).

TODO: load-state path (metrics scraping), and how the harness observes which pod a request was routed to.

## 4. Architecture

TODO: harness components, the workload generator, fault injectors, the comparison step, and where each runs (laptop cluster, rented GPUs).

## 5. Decisions

### 5.1 Source of engine KV state on the laptop

Status: **decided by the owner on 2026-11-28: follow the recommendation below.**

**Problem.** The mocked vLLM app (`development/app/app.py`, `simulator.py`) has no ZMQ or KV-event code, so it publishes no KV events. With the mock alone, the laptop cluster cannot test whether the gateway's cache index matches engine state. The mock's `/tokenize` also fails the gateway's remote-tokenizer probe (section 3), and without the simulator its token IDs do not depend on content.

**Options considered.**

| Option | What it gives | Cost and risk |
|---|---|---|
| (1) Wait for real engines on rented GPUs in week 2 | Real engine semantics, no new code in week 1 | Week 1 cannot test the index at all. Week 2 then has to carry fault injection, the first index comparison and GPU validation together. Open question: the gateway subscribes to pod IPs, so engines running on Modal must be exposed inside the local cluster, for example through a proxy pod that forwards the HTTP and ZMQ ports. |
| (2) vLLM CPU backend in the local cluster | Real KV events, real hashing and real eviction (with a small KV-cache size), plus a working `/tokenize` that also satisfies the remote-tokenizer prerequisite. Engines are real pods, so restarts can be injected by deleting pods. | Not yet run. vLLM docs list Linux AArch64 as a supported CPU target and publish `vllm/vllm-openai-cpu:v0.34.0-arm64` (about 1.3 GB compressed, linux/arm64 per its manifest). They mark automatic prefix caching as supported on CPU, but say nothing about Docker Desktop on macOS or about KV events on CPU. KV events are emitted from the device-independent v1 core (`vllm/v1/core/block_pool.py`). The laptop has 16 GB of RAM to share between kind, the gateway and at least two engine pods running a small model. Replayed, duplicated or out-of-order event batches cannot be injected precisely. |
| (3) Add a KV-event publisher to the upstream mock | Reusable by AIBrix's own tests | AIBrix requires an issue with `triage/accepted` before any implementation, so week 1 would wait on maintainers. It is a feature, not the smallest certain fix that the first pull request should be. It adds upstream scope that the question does not need. No existing issue or pull request was found (searched 2026-11-28). |
| (4) A fake publisher inside the harness, run as a sidecar in the mock pod so that it sits at the pod IP | Exact control of sequence numbers, duplicates, gaps, publisher restarts and removals, which are the faults week 2 needs. No upstream dependency. | It is core harness code (owner-written), and it implements the harness author's reading of vLLM's publisher protocol (PUB plus ROUTER replay, msgpack; `vllm/distributed/kv_events.py`), so it must be cross-checked against a real engine. The token IDs it publishes must match what the gateway's tokenizer produces for the same request. |

**Recommendation.**

- Week 1: run option (2) as a spike capped at one working day.
  - If it works, the week-1 harness compares the gateway against real CPU engines.
  - If it does not, fall back to option (1) for week 1 and record why in `WORKLOG.md`.
- Week 2: build option (4) as the injector for event replay, duplicates and gaps, which the week-2 checkpoint already calls for. Validate its protocol against the real engine from option (2) or from the rented GPUs.
- Do not pursue option (3) unless a later need comes up; if it does, it must replace another item.

**Effect on the week-1 checkpoint.** None of the options changes the checkpoint wording, which is: AIBrix runs locally; reading notes are done; the harness replays shared-prefix requests; first accepted issue or small PR.

- (1) narrows the replay item: requests are replayed and routing decisions recorded, but nothing is compared with engine cache state.
- (2) keeps the full replay item if the spike succeeds, and adds the spike to the "AIBrix runs locally" item. If the spike fails, the effect is the same as (1).
- (3) changes the checkpoint in practice: the replay item would depend on maintainer triage and an upstream merge.
- (4) does not narrow the replay item, but it pulls week-2 core work (the injector) into week 1, which would overload week 1. That is why it is placed in week 2.

**Rejected alternatives.**

- (1) as the plan for week 1: rejected because week 1 would test no index state, and week 2 would have to carry too much. It stays as the fallback if the CPU spike fails.
- (3): rejected because week 1 would depend on maintainer triage, and the change is an upstream feature the question does not need.
- (4) in week 1: rejected because it pulls week-2 core work into week 1. It is kept for week 2.

### 5.2 Harness language

Status: **open.** Go or Python, decided by the owner. TODO.

## 6. Risks

- The KV-event area is crowded and was recently hardened. Merged fixes include duplicate batches and publisher restarts (#3140), sequence-gap replay (#3203, #3385), late events for evicted indexes (#3114), and stale prefix matches (#3125). Fault-only defects may be rarer than the plan assumed. The end-of-week-1 decision point (fallback to llm-d-router) covers this.
- `test/kv-event-sync-e2e.rst` refers to `test/e2e/kv_sync_e2e_simple_test.go`, which no longer exists, so upstream KV-sync end-to-end coverage may be thinner than the doc suggests.

## 7. Open questions

- How the harness observes the routing decision for each request (response header, gateway log, or metrics).
- Whether the gateway exposes its index state directly. None was found so far, so the comparison may have to be inferred from routing decisions.
