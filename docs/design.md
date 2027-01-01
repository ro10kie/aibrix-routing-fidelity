# Design: routing-state fidelity in AIBrix

Status: in progress, started 2026-11-28. Sections marked TODO are filled in as the work produces them.

## 1. Question

Under real engine state, does the gateway's view of each instance's prefix cache stay correct, and how does routing cost grow with fleet size?

*Narrowed on 2026-12-10.* Until then the question asked whether the view of each instance's "prefix cache and load" stays correct. Whether the gateway's view of load stays correct is no longer part of this project; it is future work (section 5.4). The alternative was to keep the sentence and say in the write-up that its load half has no run. It was rejected because the write-up opens with this question, and half of it would stay unanswered.

## 2. Scope

In scope:

- A differential harness that replays multi-turn, shared-prefix requests, injects engine restarts, event replay and cache eviction, and compares the gateway's cache index with the engines' real state.
- Upstream issues and fixes, with regression tests, for defects the harness or code reading finds.
- Small measured optimisations of gateway hot spots, backed by Go benchmarks and pprof.

Out of scope:

- New routing policies.
- Throughput claims, or claims about how much prefill-decode disaggregation helps, that need a large cluster to support.

Future work, not part of this project (since 2026-12-10): whether the gateway's view of each instance's load stays correct (section 5.4).

External yardstick: merged AIBrix pull requests and AIBrix issues accepted by maintainers (`triage/accepted`). Since 2026-12-03 a measured answer to the question in section 1 also counts as a result, with or without an accepted issue (section 5.5).

Schedule: two checkpoints, 2026-11-28 to 12-04 and 12-05 to 12-13. Until 2026-11-30 the plan had three weekly checkpoints ending 12-18; the work is the same, compressed into two. The plan for checkpoint 1 is in `WORKLOG.md` (2026-11-30).

| Checkpoint | Dates | State to reach |
|---|---|---|
| 1 | 11-28 to 12-04 | AIBrix runs locally; vLLM CPU spike done; harness replays shared-prefix requests and injects restarts; the two candidate defects (section 7) verified or rejected; issues filed for the confirmed ones |
| 2 | 12-05 to 12-13 | Harness injects event replay and eviction; fixes for accepted issues submitted; validated against real engines on two small GPUs; one or two measured optimisations; routing overhead versus fleet size using mock instances; draft of the blog post |

The order of the fault work in checkpoint 2, and one measurement added to its GPU run, are in section 5.4. Section 5.9 (decided on 2026-12-07) sets the AIBrix commit checkpoint 2 runs on, how each of its items is done and in what order, and what is left narrower than this table says. Sections 5.10 to 5.16 are the protocols of its items and of the partition trigger of the half-open subscription. Section 5.17 (confirmed on 2026-12-09) chooses the path of the optimisation item, the gateway's metric scrape path, and is its protocol. Section 5.19 (confirmed on 2026-12-10) sets how its pull requests are prepared and holds the options for the first one. Section 5.20 (confirmed on 2026-12-10) is the protocol of the first one's live-cluster evidence. Section 5.22 (confirmed on 2026-12-15) holds the options for the second one. Section 5.23 (confirmed on 2026-12-19) holds the options for the third one.

## 3. How the gateway learns engine state

Summary from reading AIBrix main at commit `5eb34877ee63` (2026-11-28). Not yet run.

- Engines publish KV-cache events over ZMQ. For each pod labelled `model.aibrix.ai/kv-events-enabled=true`, the gateway subscribes to a PUB socket at the pod IP. It also opens a DEALER socket to the engine's ROUTER socket to replay missed sequence numbers (`pkg/cache/kvcache/zmq_client.go`, `pkg/kvevent/manager.go`).
- The sync indexer (`pkg/utils/syncprefixcacheindexer`) stores the token blocks carried in `BlockStored` events, keyed by model and LoRA ID, and re-hashes them itself (XXHash). Request prefixes are then matched against these entries. Engine block hashes are used to apply `BlockRemoved` events.
- KV-event sync is enabled only when both `AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED` and `AIBRIX_PREFIX_CACHE_USE_REMOTE_TOKENIZER` are true (`pkg/kvevent/manager.go`, `validateConfiguration`). The gateway also needs to be built with `-tags="zmq"`.
- The remote tokenizer is probed with an empty prompt before use. If the probe fails, the gateway falls back to its default tokenizer and retries later (`pkg/utils/tokenizer/remote_tokenizer.go`, `pkg/plugins/gateway/algorithms/prefixcache/tokenizer_pool.go`).

The load-state path is described only in part. Its scrape half, how the gateway fetches and parses each pod's metrics, is in section 5.17 as read at `1d3b1b00`. The rest is not written: the gateway's own request counts, and what each routing strategy reads. It belongs to the load view, which is future work since 2026-12-10 (section 5.4). How the harness observes which pod a request was routed to is answered in section 4.

## 4. Architecture

Everything runs on the laptop's kind cluster (`cluster/`); checkpoint 2 repeats the comparison on rented GPUs.

| Part | Where | What it does |
|---|---|---|
| Cluster | `cluster/up.sh`, `cluster/vllm/up.sh` | kind; AIBrix at the pinned commit; two vLLM CPU engines that publish KV events; the gateway with KV-event sync on (`cluster/aibrix-kvsync`) |
| Workload | `harness/workload.py` | Seeded multi-turn sessions over a few shared system prompts; each turn resends the whole conversation |
| Replay and record | `harness/replay.py`, `harness/cluster.py` | Sends requests one at a time through the gateway. Records the routing decision, the gateway's view and the engines' view for each request (below) |
| Fault injection | `harness/faults.py`, `harness/scenario.py` | Engine container restart in the same pod, pod deletion (checkpoint 1); event replay, eviction (checkpoint 2) |
| Comparison | `harness/compare.py` | Applies the definition below to the records |

**What is recorded per request** (implemented; observation only, no judgement):

- *Routing decision:* the `target-pod` response header.
- *Gateway's view:* the prefix-cache router's log record for the request's ID (`request-id` response header): `matched_pods`, each pod's prefix-match percentage, and `pod_request_count`. The percentage is `int(weight × 100 / B)` (`pkg/utils/syncprefixcacheindexer/sync_hash.go:322`). `B` is the number of full blocks in the request's tokens. `weight` adds 1.0 per matched GPU block (0.5 CPU, 0.25 storage). The engines here report their blocks with full GPU weight: a fully matched prompt shows 100.
- *Engines' view:* the change in each engine's `vllm:prefix_cache_queries_total` and `vllm:prefix_cache_hits_total` (tokens) across the request. Requests are sequential, so the change belongs to that request.

**What counts as a divergence** (confirmed 2026-12-01).

For a request `r` routed to pod `P`, with block size `S` (the engine's KV block size, read from `vllm:cache_config_info`; 128 here):

- `B = floor(prompt_tokens / S)`: the full blocks in the prompt.
- `G = gateway percentage for P` (0 if `P` is not in `matched_pods`).
- `E = floor(100 × floor(hit_tokens_P / S) / B)`: the engine's actual hit, on the gateway's scale.

Divergence types:

1. **Over-estimate (`G > E`).** The gateway believed `P` held more of the prefix than `P` actually reused. Example cause: stale entries after an engine restart or eviction. This is the main target, because it sends requests to a pod for a cache it no longer has.
2. **Under-estimate (`G < E`).** `P` reused more than the gateway knew. Example causes: a lost event, a gateway restart, or the index's own expiry of entries (`evictExpiredPodsInBatch`).
3. **Mis-route.** Another pod held a longer prefix than `P`. Engine counters only show the pod that served the request, so this needs an independent record of every engine's blocks: a harness subscriber to each engine's KV events, planned for checkpoint 2. Not measured in checkpoint 1.

Assumptions that are part of this definition:

- Exact equality, no tolerance. Both sides count whole blocks of the same size, and the first replay (12 requests, `runs/` 2026-12-01 03:08Z) matched exactly on all 12.
- The gateway records a prefix at routing time, before the engine's `BlockStored` event arrives (`AddPrefix` in the KV-sync router's `Route`). A request that follows another with the same prefix within milliseconds may therefore match on that early entry. With sequential replay this cannot cause `G > E` unless the earlier request failed.
- **Auto-blend is off in the harness configuration** (`cluster/aibrix-kvsync`). By default a bare `prefix-cache` request is routed as `prefix-cache:5,load-balance:4`. (This section first said that path logs no per-pod match. That was wrong: at verbosity 4 it logs each pod's raw `prefix-cache` score, see "Restart experiments to complete" below.) With the blend off, the gateway's index is the same, but the routing decision ignores load. Divergences of types 1 and 2 are about the index, so they carry over to the default configuration; the routing consequences measured here do not.

**Concurrent requests after a restart** (confirmed 2026-12-01).

The sequential restart runs show one over-estimate per restart. The reason is that the first request routed to the restarted engine makes it publish its first batch, and that batch resets the gateway's view. Requests that arrive together, before that batch, are all routed on the stale view. This scenario measures how many of them there are.

Scenario `burst` (`harness/scenario.py`):

1. *Warm.* Take `K` distinct shared prefixes (default 12). Send one request per prefix, then the same request again, sequentially. The pod that serves the second request holds that prefix; its `G` is expected to be 100.
2. *Fault.* `restart_container` on the pod that holds the most prefixes (the victim). Wait until it is Ready, then settle 5 s, as in the sequential scenario.
3. *Burst.* Send one new request per prefix, all `K` at the same moment from `K` threads. Each request is turn 0 of a new session over that prefix: the same system prompt and a new user question.
4. *Classify.* Apply the confirmed definition to every burst request, with `E` taken from the source below.

Where `E` comes from when requests overlap:

- Counter deltas cannot be attributed to one request when several run at once. Instead, `E` uses the engine's own per-request count, `usage.prompt_tokens_details.cached_tokens` in the response. vLLM returns it when it runs with `--enable-prompt-tokens-details`, which `cluster/vllm/vllm.yaml` would add.
- Two checks tie this to the confirmed counter-based source:
  - In the warm phase, which is sequential, each request's `cached_tokens` must equal its counter delta.
  - Over the burst, the sum of `cached_tokens` of the requests served by a pod must equal that pod's hit-counter delta across the burst.
  - A run that fails either check is reported as failed and is not classified.
- One burst request cannot reuse another's blocks. The prefixes differ from their first sentence, and the text the chat template puts before that sentence is shorter than one block (128 tokens). So any `E > 0` on the victim in the burst means that cache survived the restart.

What is reported per run:

- `K`;
- the number of prefixes the victim held;
- the count of match, over, under and skip in the burst, and among them the burst requests routed to the victim with `G > E`;
- the time the burst was sent and the time of the gateway's `KV event publisher ... restarted` log line.

Three runs, seeds 0 to 2, with one restart each.

Expected, not yet measured: every burst request for a prefix the victim held is routed to the victim with `G = 100` and `E = 0`; the others match.

Not covered by this scenario: requests that arrive spread out over the window instead of all at once, the default auto-blend configuration, and GPU engines.

Rejected alternative: keep the engines unchanged and use only aggregate counters. Count the burst requests routed to the victim with `G > 0`, and check that the victim's total hit delta across the burst is 0. This needs no engine flag. But it cannot classify each request when the total is not 0, and the confirmed definition is per request.

**Restart experiments to complete** (confirmed 2026-12-02).

The restart results above leave four gaps. All four run on the local cluster with the same engines, block size and divergence definition, so no GPU is used. Each run records the AIBrix commit, the gateway configuration, the seed and the command.

*A. The default auto-blend configuration.*

- Why: every run so far had the blend off. The stale entries are in the index whatever the configuration. Whether they also decide the routing under the default `prefix-cache:5,load-balance:4` has not been measured.
- Configuration: a new overlay, `cluster/aibrix-kvsync-blend`, is `cluster/aibrix-kvsync` without its two weight overrides. Everything else stays the same: KV-event sync, the remote tokenizer and `-vmodule=router=4`. After the runs, `cluster/aibrix-kvsync` is applied again.
- `G` under the blend:
  - The blended path logs one record per request at verbosity 4: `Multi-strategy routing decision for request [<id>]` (`pkg/plugins/gateway/algorithms/router.go:670`). It has one line per candidate pod, containing `prefix-cache(raw:<x>, ...)`.
  - `G` is the `raw` value on the target pod's line. Seen on the cluster on 2026-12-02, with the blend requested by header: `raw:100.00` on the pod that held the prefix, `raw:0.00` on the other.
  - The harness gets a parser for this record. `E` and the classification are unchanged.
- Runs:
  - A1, sequential: `restart_container` scenario, seeds 0 to 2.
  - A2, burst after a restart: seeds 0 to 2.
  - A3, control: the same burst, but the victim is deleted (`delete_pod`) instead of restarted. In both A2 and A3 the cold engine has an empty cache. The difference is that in A2 the gateway still has the victim's old entries, while in A3 they were purged with the pod. The difference between the two is therefore the effect of the stale entries alone.
- Reported per run: the A1/A2 classification counts, as before. For A2 and A3, also the share of burst requests, for the prefixes the victim held, that were routed to the cold pod (the restarted victim in A2, its replacement in A3).
- Expected by code reading, not yet measured:
  - With two pods, min-max normalization (`normalizeScores`, `router.go:780`) turns each scorer into a 0/1 vote. The prefix-cache weight (5/9) then beats the load-balance weight (4/9).
  - So A1 and A2 should look like the blend-off runs: every request for the victim's prefixes goes to it.
  - In A3 no pod matches those prefixes. Prefix-cache then scores both pods alike, and load-balance and the tie-break decide.
- Not covered: three or more pods, where normalization is graded rather than 0/1. Two engines are all the laptop's memory holds.
- Load-balance gives every pod the same capacity for 60 s after a pod becomes Ready (`AIBRIX_LOAD_BALANCE_CAPACITY_WARMUP`, #3692). The burst starts 5 s after Ready, inside that period, in both A2 and A3. The time from Ready to each request is recorded.

*B. Requests spread over the window.*

- Why: the burst sends everything at one instant. Real traffic arrives spread out, so the question is how many requests fall into the window at a given rate.
- Scenario `stream`, with the harness configuration (blend off):
  1. Warm and restart as in `burst`.
  2. From 5 s after Ready, send requests open-loop at a fixed rate `r` for 15 s. Each request is turn 0 of a new session, and requests go round-robin over the `K` prefixes.
  3. Send times follow a fixed schedule and do not wait for earlier requests to finish. With closed-loop clients, arrivals would depend on how slowly the cold victim answers.
- `E` comes from `cached_tokens`, with the per-pod sum check over the phase (as in the burst). The warm-phase check is unchanged.
- Rates: 1 and 4 requests/s. Seeds 0 to 2 at each rate.
- Reported per run:
  - the rate;
  - the requests the gateway routed before its reset log line, and how many of them were over on the victim;
  - the time from the first request's routing to the reset.
- Both times come from the gateway's log, not from the harness's clock. The harness runs on the laptop and the gateway in the Docker VM, and at 4 requests/s a skew of a few hundred milliseconds would move requests across the reset. Each run also records the skew between the two clocks.
- Unlike the burst, a prefix repeats within the phase (every `K / r` seconds). A repeat routed while the earlier request for that prefix is still running can be over on either pod without any stale state. So overs on the other pod are reported separately, and the window count above is the measure.

*C. An engine left idle after its restart.*

- Why: the window ends at the engine's first event batch, which needs a request. If no request comes, by the code the stale entries stay until the sync index's idle eviction (20 min, `sync_hash.go:37`).
- Scenario: warm, then restart. Wait 300 s after Ready with no request to any pod. Then send one request per prefix the victim held, sequentially.
- Reported: whether the first of those is over on the victim (`G = 100`, `E = 0`); whether the gateway logged a reset during the idle time; and the time of the reset.
- Seeds 0 to 2.

*D. Different placements per run.*

- Why: in the three burst runs, the victim held the same six prefixes. Two things are fixed: prefix text depends only on its ID, and the warm order is always 0..K-1, so the fallback placement repeats.
- Change, burst and stream only:
  - The prefix text is generated from the seed and the ID.
  - The warm phase sends the prefixes in a seed-shuffled order.
  - The sequential scenarios keep their current prefixes, so earlier runs stay reproducible.
- Reported: the set of prefix IDs the victim held in each run.
- The A2 and A3 runs and the B runs use the changed burst. D itself is the blend-off burst rerun with seeds 0 to 2.

Order: D (code), then the D runs, B, C with the harness configuration. Then the blend overlay for A1-A3, and back to the harness configuration. About 21 runs; the A3 deletions recreate one engine pod each.

Rejected alternatives:

- Request the blend per request with the header `prefix-cache:5,load-balance:4` instead of changing the gateway's environment. It needs no redeploy. But its equivalence to the default depends on reading `appendLoadBalanceBlend`, and the experiment is meant to run the deployment default.
- A2 without the A3 control. A share of requests routed to the victim cannot be read as the bug's effect: load-balance might have sent them there anyway.
- Waiting 20+ minutes in C to watch the idle eviction clear the entries. This would only check the index's own expiry, which is not the defect.

### Lost first batch after a restart (E1 confirmed and run 2026-12-03; E2 and E3 not run)

A maintainer asked on #3728 for three things:

1. how often the seq-0 reset is missing after an in-place restart under steady load;
2. if it is missing, how long the stale matches last;
3. the same with the proposed fix.

**Why the natural case is unlikely, by reading.** The case can only happen if the gateway is not subscribed when the restarted engine sends its first batch.

- vLLM 0.34.0 binds the PUB socket when the scheduler starts (`vllm/v1/core/sched/scheduler.py:203`, `vllm/distributed/kv_events.py:445`). It publishes a batch only when the KV-cache manager has events, that is, after a request (`scheduler.py:2690-2704`).
- The gateway never recreates its SUB socket across an engine restart: polling does not fail when the peer goes away. libzmq reconnects on its own. The gateway sets no reconnect interval, so libzmq's default applies (100 ms; not checked against the libzmq docs).
- So the engine binds, the gateway reconnects, the engine turns Ready, and only then does a request produce seq 0.
- The 15 earlier in-place restarts with reset timing recorded (`publisher_resets_utc`; burst, stream and idle runs) each logged exactly one reset. That is a lead, not a result: those runs were not designed for this question, and at `-vmodule=router=4` the sequence of the first batch is not visible.

**What a lost seq 0 would cost, by reading.**

- Batches up to the old engine's last sequence are skipped as duplicates (`zmq_client.go:412-415`). Later batches are applied without a reset.
- Index entries expire per (prefix, pod), 20 minutes after their last write or match (`sync_hash.go:990-1010`, `AIBRIX_SYNC_EVICTION_DURATION_MINUTES`). A routed request rewrites its own prefix (`PostRouteUpdate`, `prefixcache/router.go:567`), so its entry becomes true once the engine has served it.
- So each old prefix stays a stale match until its first request after the restart, or until 20 minutes pass, instead of until the engine's first batch.
- With two pods that each hold different prefixes, a stale-routed request is cold on either pod. The extra cost of a lost reset shows only in the window's length, or when another pod also holds the prefix.

**Proposed experiments.**

*E1. Does the reset go missing under load?* (answers item 1)

- Engines: the Deployment of `cluster/vllm` (the setup in the issue).
- Gateway: AIBrix default (auto-blend on), plus `zmq_client=5` in `-vmodule` (a new overlay) so that `Processed event batch N`, `Skipping duplicate or stale event batch` and the `Missed` / `gap` warnings are logged.
- New scenario `restart_under_load`:
  1. Warm K = 12 salted prefixes, as in `stream`.
  2. Start open-loop requests at 2/s, round-robin over the prefixes, **before** the fault.
  3. `crictl stop` the victim.
  4. Keep the load running until 60 s after the victim is Ready.
- 10 restarts, alternating the two engines, waiting for both Ready between runs (`--ready-timeout-s 900` for kubelet back-off).
- Reported per restart, all from the gateway's log after the injection:
  - whether a reset line appears for the victim;
  - the sequence number of the victim's first `Processed` or `Skipping` line, which should be 0, preceded by the reset;
  - any `Skipping duplicate`, `Missed` or `gap` line for the victim;
  - stale overs before the reset, as in `stream`.
- A run counts only if the warm checks pass and the victim served at least one request after Ready (otherwise no batch is expected).
- A restart counts as a missing reset if the victim's first logged batch after the injection is not seq 0, or no reset appears although the victim served requests.

*E2. The cost when it happens* (answers item 2). E1 is expected to show no misses, so the loss is constructed and reported as such.

1. Warm as in E1. Restart the victim.
2. While it starts, reject TCP connections to its port 5557 inside the pod's network namespace (iptables via `nsenter` on the kind node), so the gateway cannot resubscribe.
3. When it is Ready, send it requests for new prefixes. seq 0 and the first batches are published with no subscriber and are lost.
4. Remove the rule. The gateway reconnects and receives the later batches.
5. Probe one old prefix every 2 minutes for 24 minutes, sequentially, each probe for a different old prefix: a probe uses up its prefix's stale entry.
- Reported:
  - over/under for each probe against its time since the old entry's last write;
  - the `Skipping duplicate` lines;
  - whether any reset appears.
- Expected by the code: probes are over until about 20 minutes after warm-up, then not.
- To check before running: `nsenter` and `iptables` in the kind node, and that libzmq does reconnect once the rule is removed.

*E3. With the fix* (answers item 3). Superseded on 2026-12-04 by section 5.7, which runs the fix against a base image on the same cluster.

- A gateway image built from the pinned commit plus a scratch `isSamePod` that also compares each container's `restartCount`.
- Rerun 3 restarts of E1 and one E2.
- Expected by the code: the update with the new `restartCount` resubscribes and purges, so there are no stale overs. The new client starts at sequence -1, so a lost seq 0 makes a gap, and the replay from the publisher's buffer fills it.

Order: E1 first. E2 and E3 only on the owner's go-ahead after E1.

Result of E1 (`WORKLOG.md`, 2026-12-03): in 10 of 10 restarts the first batch was seq 0 and the reset came before it; no batch was skipped. E2 and E3 were not run: with no natural loss, E2 cannot change the maintainer's stated criterion, and E3 would be implementation before `triage/accepted`. Cost: no GPU. E1 is about 1 to 1.5 hours with the code; E2 is about 40 minutes; E3 needs one gateway image build.

Rejected alternatives:

- Sending load only after Ready, as `stream` does. The maintainer asked for load during the restart, and the gateway might route to the victim earlier than the harness assumes.
- Reusing the 15 earlier restarts as the answer. They were not designed for this question and do not show the first batch's sequence.
- Constructing the loss in E2 by dropping packets (iptables `DROP`) on an established connection. TCP retransmits after the rule is removed, so nothing is lost. The subscriber has to be unconnected when the batch is sent.
- A Go unit test of `applyEventBatch` alone for E2. It shows the skip logic but not how long the stale matches last against the real index.

## 5. Decisions

### 5.1 Source of engine KV state on the laptop

Status: **decided by the owner on 2026-11-28: follow the recommendation below.**

**Problem.** The mocked vLLM app (`development/app/app.py`, `simulator.py`) has no ZMQ or KV-event code, so it publishes no KV events. With the mock alone, the laptop cluster cannot test whether the gateway's cache index matches engine state. The mock's `/tokenize` also fails the gateway's remote-tokenizer probe (section 3), and without the simulator its token IDs do not depend on content.

**Options considered.**

| Option | What it gives | Cost and risk |
|---|---|---|
| (1) Wait for real engines on rented GPUs in checkpoint 2 | Real engine semantics, no new code in checkpoint 1 | Checkpoint 1 cannot test the index at all. Checkpoint 2 then has to carry fault injection, the first index comparison and GPU validation together. Open question: the gateway subscribes to pod IPs, so engines running on Modal must be exposed inside the local cluster, for example through a proxy pod that forwards the HTTP and ZMQ ports. |
| (2) vLLM CPU backend in the local cluster | Real KV events, real hashing and real eviction (with a small KV-cache size), plus a working `/tokenize` that also satisfies the remote-tokenizer prerequisite. Engines are real pods, so restarts can be injected by deleting pods. | Not yet run. vLLM docs list Linux AArch64 as a supported CPU target and publish `vllm/vllm-openai-cpu:v0.34.0-arm64` (about 1.3 GB compressed, linux/arm64 per its manifest). They mark automatic prefix caching as supported on CPU, but say nothing about Docker Desktop on macOS or about KV events on CPU. KV events are emitted from the device-independent v1 core (`vllm/v1/core/block_pool.py`). The laptop has 16 GB of RAM to share between kind, the gateway and at least two engine pods running a small model. Replayed, duplicated or out-of-order event batches cannot be injected precisely. |
| (3) Add a KV-event publisher to the upstream mock | Reusable by AIBrix's own tests | AIBrix requires an issue with `triage/accepted` before any implementation, so checkpoint 1 would wait on maintainers. It is a feature, not the smallest certain fix that the first pull request should be. It adds upstream scope that the question does not need. No existing issue or pull request was found (searched 2026-11-28). |
| (4) A fake publisher inside the harness, run as a sidecar in the mock pod so that it sits at the pod IP | Exact control of sequence numbers, duplicates, gaps, publisher restarts and removals, which are the faults checkpoint 2 needs. No upstream dependency. | It is core harness code, and it implements the harness author's reading of vLLM's publisher protocol (PUB plus ROUTER replay, msgpack; `vllm/distributed/kv_events.py`), so it must be cross-checked against a real engine. The token IDs it publishes must match what the gateway's tokenizer produces for the same request. |

**Recommendation.**

- Checkpoint 1: run option (2) as a spike capped at one working day.
  - If it works, the checkpoint-1 harness compares the gateway against real CPU engines.
  - If it does not, fall back to option (1) and record why in `WORKLOG.md`. In that case the restart candidate (section 7) may be checked on one rented L4 within checkpoint 1's GPU limit.
- Checkpoint 2: build option (4) as the injector for event replay, duplicates and gaps, which checkpoint 2 already calls for. Validate its protocol against the real engine from option (2) or from the rented GPUs.
  - *Changed on 2026-12-07 (section 5.9, P2):* checkpoint 2 loses real batches through connection blackouts instead, and option (4) is not built. If those runs show something the blackouts cannot explain, a relay in front of the real engines is taken up.
- Do not pursue option (3) unless a later need comes up; if it does, it must replace another item.

**Effect on checkpoint 1.** This analysis was made on 2026-11-28 against the first wording of the checkpoint: AIBrix runs locally; reading notes are done; the harness replays shared-prefix requests; first accepted issue or small PR.

- (1) narrows the replay item: requests are replayed and routing decisions recorded, but nothing is compared with engine cache state.
- (2) keeps the full replay item if the spike succeeds, and adds the spike to the "AIBrix runs locally" item. If the spike fails, the effect is the same as (1).
- (3) changes the checkpoint in practice: the replay item would depend on maintainer triage and an upstream merge.
- (4) does not narrow the replay item, but it pulls checkpoint-2 core work (the injector) into checkpoint 1, which would overload checkpoint 1. That is why it is placed in checkpoint 2.

On 2026-11-30 checkpoint 1 gained restart injection and verifying the two candidates (section 2). Restarts can be injected into real CPU engines under option (2) by restarting the engine container or deleting the pod, so the decision stands. Under the fallback, restart injection is exercised against the mock only, which publishes no KV events, so the restart candidate cannot be verified locally.

**Spike result (2026-11-30): option (2) works on the laptop.** Setup: `cluster/vllm/` on the kind cluster from `cluster/up.sh`; `vllm/vllm-openai-cpu:v0.34.0-arm64` (vLLM 0.34.0); model `HuggingFaceTB/SmolLM2-135M-Instruct`; two engine pods; AIBrix `5eb34877ee63`; Docker Desktop VM with 9.7 GiB and 10 CPUs.

- The gateway subscribed to both engines. The startup replay succeeded for both.
- Six chat requests with a 674-token shared system prompt went through the gateway with `routing-strategy: prefix-cache`. All six went to the same pod. That pod's vLLM counters show 3200 prefix-cache hits out of 4048 queried tokens; the other pod served nothing. The gateway's metrics show one `BlockStored` batch received from that pod and no missed events.
- Limits:
  - Two engines is the most the VM holds. Each uses about 2.7 GiB of anonymous memory with `torch.compile` off, and the node runs at about 8.3 of 9.7 GiB.
  - The engine block size is coarse, so a short prompt yields few full blocks: the 674-token prompt gave 640 cached tokens per hit.
  - This was one run, checked by hand, not a harness measurement.

**Rejected alternatives.**

- (1) as the plan for checkpoint 1: rejected because checkpoint 1 would test no index state, and checkpoint 2 would have to carry too much. It stays as the fallback if the CPU spike fails.
- (3): rejected because checkpoint 1 would depend on maintainer triage, and the change is an upstream feature the question does not need.
- (4) in checkpoint 1: rejected because it pulls checkpoint-2 core work into checkpoint 1. It is kept for checkpoint 2.

### 5.2 Harness language

Status: **decided on 2026-11-30: (a) Python, as recommended below.**

The language covers the harness only: workload replay, fault injection, the fake publisher of checkpoint 2, and the comparison against engine state. Fixes, regression tests and Go benchmarks go into the AIBrix fork and are Go in any case.

*Note of 2026-12-07:* checkpoint 2 builds no fake publisher (section 5.9, P2). The deciding reason below, independence from the gateway's code, does not depend on it.

| Option | For | Against |
|---|---|---|
| (a) Python | vLLM's publisher (`vllm/distributed/kv_events.py`) is Python, so the fake publisher can follow the reference protocol closely with pyzmq and msgpack. Workload generation, `kubectl`-driven fault injection, analysis and figures are short to write. Environments are already managed with uv. The harness shares no code with the gateway, so a misreading baked into AIBrix's Go types cannot hide itself (the point of a differential test). | Two languages in the project. Client-side timing from Python is too noisy to measure routing overhead, so that number must come from Go benchmarks or gateway-side metrics anyway. |
| (b) Go | One language with the fixes and benchmarks. Could import AIBrix packages, such as its msgpack encoder (`pkg/cache/kvcache/msgpack_encoder.go`) and event types. | Importing AIBrix's own encoder and types makes the harness depend on the code under test, so a shared mistake would pass unnoticed; avoiding that means re-implementing them. ZMQ in Go uses cgo and libzmq (`github.com/pebbe/zmq4`, built only with the `zmq` tag), which adds build friction on macOS. Figures need a second tool anyway. |

**Recommendation: (a) Python** for the harness. The independence from the gateway's code is the deciding reason; the fake publisher's closeness to vLLM's reference is the second.

**Rejected alternative.** (b) Go: rejected because a Go harness would most naturally reuse AIBrix's own encoder and types, which defeats the differential comparison, and avoiding that reuse removes Go's main advantage here.

### 5.3 How far to take a confirmed divergence

Status: **decided on 2026-12-03: (b), triage before characterisation.**

**Problem.** The restart window (section 7) was confirmed on 2026-12-01 by three sequential runs. They already showed that the window closes by itself, at the restarted engine's first event batch. About 40 more runs followed over two days: bursts, spread arrivals, an idle engine, the default blend, an in-place image update, restarts under load (`WORKLOG.md`, 2026-12-01 to 2026-12-03). They measured the window's size and its triggers, but they did not change what kind of defect it is. Each run answered a reasonable next question. At no point was the defect weighed against the other open leads, four of which waited without a decision (`WORKLOG.md`, 2026-12-03, "Triage of four open leads").

**Options considered.**

| Option | For | Against |
|---|---|---|
| (a) Characterise every confirmed divergence in full before moving on, as was done for the restart window | The issue carries every number a maintainer might ask for | The effort follows the number of scenarios one can think of, not what the divergence costs. Other leads wait. |
| (b) Triage first: answer four questions from the confirming runs and from reading, and let the answers set the depth | The effort follows the impact. Leads are compared with each other before one of them takes days. | A divergence judged minor is filed with less evidence, so some questions arrive on the issue instead of being answered in advance. |
| (c) File at the first confirmation and never characterise | Fastest | The bug-report template asks for impact, and the four questions are what that field needs. A divergence that does not correct itself would be under-reported. |

**The rule.** Once a divergence is confirmed, and before any further run, answer:

1. Does the gateway's view correct itself, and when: at the next event batch, at the next request for that prefix, when the index entry expires, or never?
2. Who is exposed: every deployment, or only those that turned an option on?
3. What does one wrong decision cost, compared with a control in which the gateway's view is correct?
4. How large is the fix, and does it leave a design question open?

Then:

- More scenarios are run for a divergence whose wrong view does not correct itself, or one that takes requests away from a pod that holds the prefix (a mis-route, type 3 in section 4).
- Any other divergence gets a minimal reproduction and one control, and is filed.
- A follow-up question on a filed issue is answered if it fits in about half a day. A larger one is decided separately, with the four answers in hand.
- The four answers are written next to the finding in `WORKLOG.md`.

**Applied to the restart window.**

1. Yes, at the engine's first event batch after the restart: 0.9 to 3.5 s after the first routed request in the stream and burst runs. Not while the engine stays idle: at least 300 s measured, 20 minutes by reading (`WORKLOG.md`, 2026-12-02).
2. Deployments that turned KV-event sync on, when an engine restarts inside its pod.
3. Where each prefix is held by one pod, the request is cold on either pod. The stale route then costs no extra cache miss; it decides only which pod takes the load (A2 against the control A3, `WORKLOG.md`, 2026-12-02). By reading, a prefix held by two pods can lose a warm hit during the window (`WORKLOG.md`, 2026-12-03). Not measured.
4. Small: one more comparison in `isSamePod`. Which containers count is open.

So the window is filed (#3728). One case is left open: a prefix held by two pods is a mis-route, which the rule would take further. Whether the restart is one of the faults when type 3 is measured in checkpoint 2 is not decided.

**Rejected alternatives.**

- (a): rejected because the depth was decided one run at a time, with no step at which the defect was compared with the other leads.
- (c): rejected because the four answers are what an issue's impact field needs. Skipping them moves that work into the issue thread.

### 5.4 Checkpoint 2: order of the fault work, and the cost of a wrong route

Status: **decided on 2026-12-03.** The protocol of the cost measurement is not written yet; it is confirmed before it runs.

- **Order.** Checkpoint 2 takes its faults by question 1 of section 5.3: how long a wrong view would last. Engine-side eviction and lost or replayed event batches come first. By reading, a removal the gateway misses has no later event that corrects it: the entry stays until that prefix's next routed request, or until it expires after 20 minutes (the code paths of section 4, "What a lost seq 0 would cost"). Not verified; these paths are read again before the scenarios are designed.
  - *Read again on 2026-12-07 (section 5.9, finding 3):* a later batch from the same engine does correct it. That batch reveals the gap, and the replay supplies the missed removal. The entry stays wrong only while no later batch arrives. By reading; not run. *Run on 2026-12-08 (section 5.13):* a blackout that the gateway's connection notices was repaired from the engine's buffer once the engine published again; a half-open subscription was never noticed (section 7).
- **The load view.** The question in section 1 includes the gateway's view of load. Section 3 still has a TODO for that path, and no checkpoint lists it. It is not added. If it is taken up, it replaces one of the two optimisations.
  - *Changed on 2026-12-08:* the load view is added to checkpoint 2, and nothing is removed for it. First the load path is read and written into section 3, where it is still a TODO; then the options for what to compare are written into a section of their own, one is chosen, and its protocol is confirmed before any run. What it adds is the second half of the question in section 1, which no run has answered yet.
  - *Decided on 2026-12-10:* deferred, to be done later. None of its steps is done; the scrape half of the load path is read (section 5.17) and M2 and M3 measured parts of it (`WORKLOG.md`, 2026-12-10, "The load view"). Until it is done, the second half of the question stays unanswered by a run.
  - *Decided on 2026-12-10, later the same day:* the load view is not part of this project; it is future work. The question in section 1 is narrowed to the cache view and routing cost, so it no longer has a half without a run. What exists stays as it is: the scrape half of the load path as read (section 5.17), and what M2 and M3 measured of it.
- **The cost of a wrong route.** The GPU run of checkpoint 2 also measures what one wrong route costs: the time to first token of the same request with its prefix cached and with it not cached, on a real model on a rented GPU.
  - This is the number that says how much a divergence matters. The laptop cannot produce it: timings on the CPU engines are not claimed as latency results (`WORKLOG.md`, 2026-12-01).
  - It uses the engines and the budget of the GPU validation. It is one measurement on one engine, not a throughput claim (section 2).
  - *Changed on 2026-12-07 (section 5.9, P4):* it runs on one engine on Modal, apart from the validation, on an L4 and on an A100 80 GB.
  - If GPU time runs short, it comes before repeating the laptop's scenarios on GPU.

**Rejected alternatives.**

- Using the GPU run only to repeat the laptop's comparisons on GPU engines: rejected because that would show that the divergences exist there without saying what one costs.
- Adding the load view on top of checkpoint 2's list: rejected because nothing would be removed to make room for it.

### 5.5 What counts as a result

Status: **decided on 2026-12-03: (c).**

**Problem.** The external yardstick (section 2) counts merged pull requests and accepted issues, and whether an issue is accepted depends on its impact. The method here is differential testing of a routing hint that has its own correcting mechanisms: the sequence reset, gap replay and entry expiry. It finds divergences, but it cannot promise that one of them is severe; section 6 already notes that the area had been hardened. With the yardstick alone, a checkpoint can end with correct measurements and nothing that counts.

| Option | For | Against |
|---|---|---|
| (a) Accepted issues and merged pull requests only | One external, unambiguous measure | As above. It also pushes effort toward showing that one defect is severe, instead of measuring the next one. |
| (b) Measurements only, no external yardstick | Independent of maintainers' time | Acceptance by maintainers is the one check on impact that does not come from this project. |
| (c) Keep the external yardstick, and also count a measured answer to the question in section 1 as a result | A checkpoint without a severe defect still ends with a result. The external check stays. | Two measures to report instead of one. |

**What a measured answer is.** For each fault type (restart, eviction, lost or replayed events): whether the gateway's view diverges, how long the divergence lasts, and what a wrong route costs (section 5.4). Then routing overhead against fleet size. Every number comes from a script in this repository, with its commit and hardware. A fault under which the view stays correct is a result too, reported with its runs.

**Rejected alternatives.** (a), because the method cannot guarantee what it counts. (b), because it removes the only outside check on impact.

### 5.6 The fix for #3728: what `isSamePod` compares

Status: **decided on 2026-12-04: (a) for each of D1 to D4, as recommended.** Read at AIBrix `5eb34877ee63`; `pkg/kvevent` is unchanged on main at `1ec8682d`. On 2026-12-06 D1 gained option (c), rejected, and D3 (c) its one case. The fix was merged on 2026-12-07 as `4aa5a934` (vllm-project/aibrix#3774), unchanged from the reviewed head `c0aa8a82`.

**Problem.** `isSamePod` (`pkg/kvevent/manager.go:374`) compares only the pod IP, so an engine container that restarts inside its pod is not seen as a new pod. Once `isSamePod` returns false, `OnPodUpdate` already does what the fix needs: it unsubscribes, purges the pod's prefixes, and subscribes again when the pod is Ready (`manager.go:221-265`). The new client starts at sequence -1 and asks for a replay from sequence 0 (`pkg/cache/kvcache/zmq_client.go:196-201`). `isSamePod` has no other caller. The direction accepted on #3728 is to also compare each container's `restartCount`, as `pkg/plugins/gateway/algorithms/pd/engine/trtllm_server_info.go:110-116` does. Four choices are left.

**D1. Which containers count.**

| Option | For | Against |
|---|---|---|
| (a) Every container in `status.containerStatuses` | Needs no knowledge of which container is the engine. Matches `trtllm_server_info.go` and the direction proposed on the issue on 2026-12-03. The issue's own text had left "which containers count" open, leaning towards not purging on a restart of a sidecar such as `aibrix-runtime`. | A sidecar restart also purges a healthy engine's prefixes. AIBrix's own samples have such a sidecar: `aibrix-runtime` in `samples/adapter/base.yaml`, with a liveness probe every 2 s. By reading, the new subscription's replay returns the engine's last 10,000 batches (`buffer_steps`, `vllm/config/kv_events.py` in vLLM 0.34.0), so entries stored within that window come back and older ones are missing until written again: an under-estimate. Not measured. |
| (b) Only the engine container | A sidecar restart leaves the index alone. | Nothing in AIBrix names the engine container. The model port comes from the `model.aibrix.ai/port` label (`GetModelPortForPod`, `pkg/utils/pod.go:350`). Matching it to a container's declared `containerPort` fails when the port is not declared, which Kubernetes allows ("Not specifying a port here DOES NOT prevent that port from being exposed", `core/v1/types.go`, `k8s.io/api` v0.31.8). A wrong match misses the engine's restart, which is the defect itself. |
| (c) Every container except one named `aibrix-runtime` | A restart of the runtime sidecar that AIBrix's webhook injects (`SidecarName`, `pkg/webhook/sidecar_injection.go:34`) leaves the index alone. | The name does not mark a container without an engine. In the ModelClaim sample the pod's only container is named `aibrix-runtime`, and it runs the engines: its agent starts one engine process per claim (`samples/modelclaim/warm-runtime-pool.yaml:24-29`; `subprocess.Popen` in `python/aibrix/aibrix/runtime/model_runtime.py:1015`). Skipping it misses those engines' restarts, which is the defect itself. No annotation tells the two roles apart: both `samples/adapter/base.yaml` and the ModelClaim sample declare the container by hand, without the webhook's `model.aibrix.ai/sidecar-injection` annotation. Whether ModelClaim pods use KV-event sync was not checked. Read on 2026-12-06 at `c0aa8a82`. |

In every option, init containers, native sidecars among them, are reported in `status.initContainerStatuses` and are not compared.

Recommendation: (a). The two errors are not symmetric: a needless purge is followed by a replay, while a missed purge leaves the stale window that #3728 reports.

**D2. The pod UID.**

| Option | For | Against |
|---|---|---|
| (a) Leave it out of this fix | Every changed line maps to a reproduced scenario with cluster evidence, which the pull request template requires for routing changes. Stays inside the accepted direction. | Leaves the case below open. |
| (b) Also compare `pod.UID` | `trtllm_server_info.go:105` keys on it because it "prevents Pod-name/IP reuse". By client-go's `processDeltas` (`tools/cache/controller.go`, v0.31.8), an object whose key is already in the informer's store is delivered as an update. So a pod deleted and recreated under the same name while the watch is down reaches `OnPodUpdate` as one update, and if it also kept its IP, nothing purges. | Not reproduced. A cluster run needs a watch gap and an IP that is reused, so no cluster evidence is available. It widens the accepted scope; AIBrix's `AGENTS.md` asks to return to the issue first. |

Recommendation: (a), naming (b) in the pull request as a possible follow-up.

**D3. What is compared for each container.**

| Option | For | Against |
|---|---|---|
| (a) `restartCount`, compared for inequality | The accepted direction; an integer. Kubernetes notes that the count "may be reset to 0" after a node restart (`core/v1/types.go`, `ContainerStatus`); inequality also catches that, and the engine's cache is gone then as well. | Misses one rare restart: when a node reboot has cleared the container runtime's state, the kubelet takes the count from the container's log directory and starts at 0 if that directory is missing or empty (`startContainer` and `calcRestartCountByLogDir`, `pkg/kubelet/kuberuntime/kuberuntime_container.go`, Kubernetes v1.31.8, and the same in v1.32.0, the cluster's version). An engine that had never restarted, in a pod that keeps its IP (for example with `hostNetwork`), then goes from 0 to 0 and is not purged; it stays stale until the sequence-0 reset, as before the fix. Read on 2026-12-04; not reproduced. |
| (b) `restartCount`, only when it increases | Reads as "restarted" | Misses the reset to 0. |
| (c) `containerID` | Changes on every restart. By reading, it would also catch the node reboot that (a) misses, since a new container starts there with count 0; not reproduced. | Not the accepted direction. Its format comes from the container runtime. In the one restart whose pod updates were watched on the cluster (`WORKLOG.md`, 2026-12-02; `repro/engine-restart-window/restart_repro_test.go`), it changed in the same update as `restartCount`, so it adds nothing in the reproduced cases. |

Recommendation: (a).

**D4. A container that appears in only one of the two updates.**

| Option | For | Against |
|---|---|---|
| (a) Compare only containers named in both, matched by name | No purge when a starting pod's statuses first appear. Matching by name does not depend on the order of the list. | None found. |
| (b) Compare the whole list as one key, as `trtllm_server_info.go` does | Shortest | The first update that carries statuses counts as a change. By reading this is harmless: a pod without container statuses has never been Ready, so it was never subscribed, and the only effect is a purge that removes nothing (`RemovePrefix`, `pkg/utils/syncprefixcacheindexer/sync_hash.go:616`). It makes the rule harder to state and to test. |

Recommendation: (a).

**Tests in the pull request.** The two tests from the issue: an in-place restart purges once; a readiness flap without a restart purges nothing. One more for each decision taken: under D1 (a), a restart of another container purges; under D3 (a), a count reset to 0 purges; under D4 (a), statuses that appear for the first time do not purge.

**Rejected alternatives.**

- D1 (b), only the engine container: rejected because nothing in AIBrix names the engine container, and a wrong match misses the restart that the fix is for.
- D1 (c), every container except `aibrix-runtime`: rejected because a container of that name runs the engines in AIBrix's ModelClaim sample, so skipping it misses their restarts. The pull request says that not purging on a runtime sidecar's restart needs a marker other than the container name.
- D2 (b), the pod UID: rejected for this fix because its case has no reproduction and no possible cluster evidence, and it lies outside the accepted direction. It stays a possible follow-up. The posted pull request says the UID is not compared, but neither describes its case nor offers it as a follow-up (`WORKLOG.md`, 2026-12-07).
- D3 (b), only an increase: rejected because it misses a count reset to 0 after a node restart. D3 (c), `containerID`: rejected because it is not the accepted direction and, in the reproduced cases, adds nothing to `restartCount`. The one case it would add, the node reboot of D3 (a), is not reproduced. The posted pull request says `containerID` is not compared but does not mention that case; `containerID` stays a possible follow-up.
- D4 (b), the whole list as one key: rejected because a starting pod's first statuses would count as a change. That is harmless, but the rule is harder to state and to test.

### 5.7 Verifying the fix for #3728 on the cluster

Status: **confirmed on 2026-12-04, with four amendments confirmed the same day.** They were made after the first smoke runs and are marked "Amended" below:

1. requests count from the restarted container's start, not from the injection ("What counts as stale", "Pass criterion");
2. stale scores, a reading of the index that does not depend on where requests went ("Stale scores");
3. a run states its arm, and is invalid on another image ("A valid run");
4. what is reported ("What is reported").

Seven further amendments to the run checks, R1 to R7, were decided on 2026-12-05 after the checks were reviewed against the runs of both arms (section 5.8). They amend:

- "A valid run" (R5, R7);
- "What counts as stale" (R1 to R3);
- "Stale scores" (R1, R6);
- the first request routed to a restarted pod in the "Pass criterion" (R1);
- "What is reported" (R4).

**What is asked.**

- On #3728 a maintainer asked for testing after the fix that shows the described scenarios no longer occur, and for steps a reviewer can follow to reproduce the issue. The comment of 2026-12-04 03:47Z promised the three in-place restarts (container stop, engine crash, StormService image change), with the gateway built from main and from the pull request.
- The pull request template asks for the tested commit and image (the head's SHA), the cluster, the steps with expected and observed results, and evidence. `AGENTS.md` requires live-cluster evidence for routing changes and says unit tests cannot provide it (level T3).

**Two gateway images on one cluster.**

- `B`: the upstream main commit the pull-request branch starts from. The whole cluster is installed from `B`: CRDs, dependencies, controller, gateway configuration (`WORKLOG.md`, 2026-12-04, "Next" 2).
- `H`: the branch head, `B` plus the fix and its tests, as a commit.
- The fix changes only `pkg/kvevent`, which is compiled only into the gateway (build tag `zmq`). So the two arms differ only in the gateway image.
- Both gateway images are built with `make docker-build-gateway-plugins IS_MAIN_BRANCH=false` from a clean checkout: each is tagged with its commit, and neither as `nightly`. The gateway Deployment names the tag of the arm being run.
- Every run file records the running gateway pod's image and image ID, and the tables name the arm from those. Today a run file records only the checkout's HEAD (`aibrix_commit`, `harness/replay.py`), which need not be the image that runs.
- The pull request reports the commit and image ID that were run. If the head changes after the runs, V1, V7 and V8 are run again on the new head before it is pushed; if the base changes too (a rebase), V1 is also run again on the new base. The pull request names the commits that were run.

**Gateway and engines.**

- Gateway: `cluster/aibrix-kvsync-blend-v5`, as in E1: AIBrix's default routing (auto-blend on), the three KV-sync variables, and `-vmodule=router=4,zmq_client=5`. `G` is the target pod's raw prefix-cache score (section 4).
- Engines: the two vLLM 0.34.0 CPU engines of `cluster/vllm`, the setup in the issue. V3 uses `cluster/vllm-stormservice`. V8 uses a copy of `cluster/vllm` whose pods also run a `busybox` container that only sleeps, standing in for a sidecar such as `aibrix-runtime`.
- Each arm starts with both engine pods recreated, so their caches are empty and the kubelet's restart back-off starts again.
- Seeds 0, 1 and 2 for every scenario, and the same order of scenarios in both arms, so both arms send the same prompts in the same sequence.
  - The salted scenarios keep their default salts. Recreated engines make those prefixes new in each arm, and the fresh-prefix check still guards this.
  - The sequential scenarios share their two system prompts across runs, as before (section 4, D). Both arms share them the same way.

**Scenarios.** Three runs per scenario and arm.

| | Scenario | Trigger | What it checks |
|---|---|---|---|
| V1 | sequential (`restart_container`) | `crictl stop` of the engine container | the issue's sequential row |
| V2 | sequential, new fault `crash_engine` | SIGKILL of the `VLLM::EngineCore` process; vLLM's API server then exits, and the kubelet restarts the container | the engine crash promised on the issue |
| V3 | sequential (`inplace_image_update`) | StormService image change; both engines restart in place | the image change promised on the issue |
| V4 | `burst`, K = 12 | `crictl stop` | the issue's concurrent row |
| V5 | `idle`, 300 s | `crictl stop` | the issue's idle row, which had auto-blend off. With two pods a stale entry decides the route under either setting (A1 and A2, section 4) |
| V6 | `load`, 2 requests/s from 10 s before the restart to 60 s after Ready | `crictl stop` | E1 with the fix, the maintainer's third request |
| V7 | sequential, new fault `pause_engine` | SIGSTOP of the vLLM API server, sent from the node, until the pod is NotReady; then SIGCONT until Ready. No restart | a readiness flap still keeps the pod's prefixes (#3402) |
| V8 | sequential, `restart_container` on the `busybox` container | `crictl stop` of the sidecar | what D1 (a) costs: a sidecar restart purges, and the replay should refill |

**A restart in the gateway log** (expected by reading; section 5.6 and `pkg/cache/kvcache/zmq_client.go`).

- `B`: no `Unsubscribed` or `Subscribed` line for the restarted pod. After the first request routed to it: `KV event publisher <pod> restarted; resetting sequence and cached view` (`zmq_client.go:539`).
- `H`:
  - `Unsubscribed from KV events for pod <pod>` (`pkg/kvevent/manager.go:527`) when the update with the new `restartCount` arrives. After an engine restart the pod is still NotReady then: the engine takes tens of seconds to start.
  - `Subscribed to KV events for pod <pod>` (`manager.go:407`) and `Replayed N event batches from seq 0` (`zmq_client.go:744`) once it is Ready.
  - No `restarted; resetting` line for it is expected. The new client starts at sequence -1, so the engine's first batch, sequence 0, is not taken as a restart (`zmq_client.go:405`). Such a line in `H` would clear only the new client's entries; it is reported, but does not fail a run.

**A valid run.** A run that fails any of these is reported as failed, kept, and repeated with the next seed (3, then 4), at most twice per scenario and arm.

- The scenario's own checks pass (`harness/scenario.py`). Sequential scenarios: every warm request matches. The others: `cached_tokens` equal the counter deltas in the warm phase, the prefixes are fresh, and, in `burst` and `load`, the per-pod sums agree with the counters.
- The gateway pod is the same from start to end (name and `restartCount`), and its image ID is the arm's.
- The fault did what it should: the restarted container's `restartCount` rose by one (V7: unchanged, same container ID), with the same pod UID and IP. No other engine container restarted.
- No pod in `kube-system`, `aibrix-system` or `envoy-gateway-system` restarted during the run. Most of them once restarted together without a known cause (`WORKLOG.md`, 2026-12-04, "Cluster").
- *Amended.* The run states its arm (`--gateway-image <tag>`), and the gateway runs that image: `aibrix/gateway-plugins:<tag>`, with the image ID of the local image of that tag. A run that states no arm is not valid. Without this, a run on the wrong image, for example after an overlay was applied again and set the image back to `nightly`, would pass.

**What counts as stale.** *Amended.* An over-estimate (`G > E`, section 4) among the successful requests the gateway routed to a restarted pod after its restarted container started. In V6 only the first such request for each prefix counts: a later one for the same prefix can be over while the earlier one is still running, without any stale state (section 4, B). Those are reported separately.

- The start is `startedAt` of the restarted container in the pod status. The kubelet sets it on the node, whose clock the gateway's log times also use.
- Why not from the injection, as first written: a request routed between the injection and that start goes to the old container. It fails, or the engine that still has its cache serves it, so it says nothing about stale entries. In a smoke run of the load scenario the gateway routed one to the victim 0.17 s after the injection; it failed with 503.
- Counted from the injection, such a request also broke two other checks. It counted as the first request routed to the pod, which with the fix comes before the `Unsubscribed` line, so the `H` pattern would fail for the wrong reason. And, had the old engine served it, it would have taken the "first request" of its prefix in V6, and the restarted engine's stale request for that prefix would have counted as a repeat.

**Stale scores.** *Amended.* For each prefix a restarted pod held before the fault: that pod's raw prefix-cache score on the first request for the prefix routed after the restarted container started while the pod was a candidate.

- The blended routing record lists every candidate's score, whichever pod the request went to (section 4, A). A request that reached the pod without a score ends the search for its prefix.
- The restarted engine's cache is empty, so a score above 0 can only come from stale entries.
- This reads the index even in runs where no request reached the restarted pod. With the fix that can happen: no pod matches the victim's old prefixes, so load-balance decides, and the stale count is then 0 of 0.

**Pass criterion.**

- V1 to V6:
  - `H`: no stale request in any valid run. For every restart, the `Unsubscribed` line comes before the first request the gateway routed to that pod after the fault, and the `Subscribed` and `Replayed` lines follow.
    - *Amended:* "after the fault" means after the restarted container started (above). Also no stale score above 0. A run in which no request reached the restarted pod is reported as such; its evidence is then the log pattern and the stale scores.
  - `B`: at least one stale request and the `B` pattern in every valid run. A `B` run without them is reported and explained before that scenario's `H` result is used: if the base does not show the defect, a zero in the head shows nothing.
  - Under-estimates are reported for both arms. One on a restarted pod in `H` without a counterpart in `B` is explained before the pull request.
- V7, both arms: no `Unsubscribed` line for the paused pod, and every request after the flap matches.
- V8:
  - `H`: the `Unsubscribed`, `Subscribed` and `Replayed` lines, with `N > 0`, and every request after the restart matches.
  - `B`: no `Unsubscribed` line, and every request matches.
  - An under-estimate on that pod in `H` means D1 (a) has a cost here. D1 then goes back to the owner before the pull request.
- Unit tests:
  - At `H`: `make test-zmq` and `go test -race -tags=zmq ./pkg/kvevent/...` pass.
  - At `B`, with `H`'s test file copied in: the tests for an in-place restart, another container's restart and a count reset to 0 fail on their purge assertion; the readiness-flap and first-statuses tests pass. The tests call only `OnPodUpdate` and the existing test helpers, so the file compiles at `B`.
- `git diff --check`, `gofmt -l` and `go vet -tags=zmq ./pkg/kvevent/` report nothing.

**What is reported.** One table from `harness.summarize`, one row per run, with the arm: the prefixes the restarted pod held, phase counts, stale requests against the requests routed to the restarted pod after the fault, the log pattern per restart, failed runs and why. It goes into `WORKLOG.md` and, shortened, into the pull request.

*Amended.* The table also shows the stale scores, and, per faulted pod, the match, over and under counts of the requests routed to it after its restart. The second shows an under-estimate on the sidecar pod in V8, which the stale count does not cover: that pod's engine did not restart.

**Steps for reviewers.** The pull request carries, in its own text, the unit-test command and one cluster procedure: the issue's setup with the default blend; one prompt sent twice, one `crictl stop` of the pod that served it, the same prompt again; and the log lines and scores to expect with main and with the pull request. Before the pull request is posted, the procedure is run as written on each image, and that output is its evidence.

**Harness changes needed** (core module):

1. Run files record the gateway pod's image and image ID; `harness.summarize` names the arm.
2. Faults `crash_engine` (as `repro/engine-restart-window/repro.sh` with `RESTART=engine-core`) and `pause_engine`. Each waits until the pod is Ready again and records `restartCount` and the container ID before and after. To check in the smoke runs: the pause turns the pod NotReady and Ready again without a restart.
3. A container option for `restart_container` (V8), and the engine manifest with the sidecar.
4. The validity checks, the stale count with V6's first-request rule, and the log pattern per restart, in the run file and the table.

**Order and time.**

1. The cluster rebuilt at `B` ("Next" 2). Then the harness changes, checked with smoke runs that are not results.
2. Arm `B`. It needs only `B`, so it can run while the fix is written.
3. Arm `H`, once the fix is committed in the fork.
4. The table, a `WORKLOG.md` entry, the pull-request text.

In both arms the order follows the engine setups: the `cluster/vllm` engines (V1, V2, V4, V5, V6, V7, in that order), then the sidecar copy (V8), then the StormService (V3). 48 runs in all; with restarts, back-off and the 300 s idle runs, about four to five hours, mostly unattended. No GPU.

If time runs short, cut in this order: V6, V7, then V5 to one run per arm. V1 to V4 and V8 stay: V1 to V3 were promised on the issue, V4 is its largest number, and V8 tests the one behaviour the fix adds.

**Not covered.** The posted pull request states the first item as not tested. It touches the fourth and sixth only where it describes the change (a count reset to 0 counts; the pod UID is not compared). The others were left out of its text (`WORKLOG.md`, 2026-12-07):

- three or more engines, GPU engines, SGLang, more than one node;
- an OOM kill or a failed liveness probe (V2 stands in for a crash);
- a lost first batch (E2): not constructed. With the fix the purge comes from the pod update, before any batch;
- a `restartCount` reset to 0 after a node restart, and container statuses that appear for the first time: unit tests only;
- an engine restarted by a supervisor inside its container: neither field changes, so it still relies on the seq-0 reset;
- a pod recreated under the same name and IP during a watch gap (D2): not in this fix;
- in V8, entries older than the engine's 10,000-batch replay buffer: not reached here.

**Rejected alternatives.**

- Comparing `H` with the issue's runs at `5eb34877` instead of running a base arm. Since the pin, Envoy Gateway moved from v1.2.8 to v1.9.4 (#3516) and `algorithms/router.go` changed. The arms must differ only in the fix, and the base must show the defect on the same cluster.
- Unit tests alone: `AGENTS.md` says they cannot satisfy T3.
- The harness overlay with auto-blend off: not what users run. Under the default blend the router logs each pod's raw score, so `G` is read as before.
- All scenarios of the issue again, with the stream at two rates and the `delete_pod` control. V6 covers spread arrivals during a restart. A deleted pod goes through `OnPodDelete` and `OnPodAdd`, which the fix does not change.
- Constructing a lost first batch (E2) on `H`: it needs iptables in the pod's network namespace, and by reading the fix does not depend on the batch.
- Alternating the arms run by run: each switch restarts the gateway and resubscribes every engine. Blocks per arm, each starting from recreated engines, keep this out of the runs.
- An end-to-end test in AIBrix's `test/e2e`: AIBrix has no KV-sync suite there (`test/kv-event-sync-e2e.rst`), and adding one widens the accepted scope.

### 5.8 The run checks of 5.7 after their review

Status: **decided on 2026-12-05: (a) for each of R1 to R7, as recommended; R6 revised to (c) on 2026-12-06.** Seven amendments to the run checks of section 5.7. None needs a run repeated ("Effect on the 48 runs"). Both arms are run again all the same, with the amended harness ("Runs", decided the same day).

**What was reviewed.** The code that judges a run of section 5.7:

- `harness/verify.py`;
- the checks each scenario passes to it, and the prefixes it records as held (`harness/scenario.py`);
- the faults (`harness/faults.py`);
- the arm runner (`harness/arm.py`);
- the verification table (`harness/summarize.py`).

Each finding was checked against the gateway source at `c0aa8a82` and the run files of both arms (`runs/arm-b/`, `runs/arm-h/`; not committed).

**Two facts about the gateway that the checks did not account for.**

- **One candidate pod.** When one candidate pod is left, the gateway routes to it without scoring and logs no routing record (`selectTargetPod`, `pkg/plugins/gateway/gateway.go`, the `len(readyPods) == 1` branch after `ApplyLoadImbalanceGate`). One pod is left when the other is NotReady, or when the load-imbalance gate keeps only the least-loaded pods (`ApplyLoadImbalanceGate`, `pkg/plugins/gateway/algorithms/load_balance.go:571`).
- **Prefix entries at routing time.** On both paths the gateway adds the request's prefix to the target pod's entries when it routes the request, before the engine has it:
  - `multiStrategyRouter.Route` calls `runPostRouteUpdates` (`pkg/plugins/gateway/algorithms/router.go:408`);
  - the one-pod path calls `PostRouteUpdate`;
  - the KV-sync prefix-cache router's `PostRouteUpdate` ends in `AddPrefix` (`pkg/plugins/gateway/algorithms/prefixcache/router.go:587-608`).

  A failed request does not take its entry back: `RemovePrefix` is called only from `pkg/kvevent/manager.go`.

**Requests without a routing record in the 48 runs.** There are 1,088, all in V6, all successful.

- 1,086 went to the other pod while the restarted pod was NotReady.
- Two went to the restarted pod after it was Ready: requests 269 and 276 of `B` V6 seed 1. The other pod had 15 to 17 requests outstanding against its 0 to 2, so the load-imbalance gate left one pod.
- Every warm request of the 48 runs has a routing record and is a match.

**R1. A request routed to a faulted pod without a routing record.**

- `harness/verify.py` orders requests by the time of their routing record and drops the others (`_in_routing_order`).
- Such a request is then missing from:
  - the stale count;
  - the counts per faulted pod;
  - the search for the first request routed to the pod (the log pattern);
  - the stale scores, where a request that reached the pod should end the search for its prefix ("Stale scores", section 5.7).
- In `B` V6 seed 1, request 269 was the first for prefix 5 on the restarted pod. The count took request 281 as the first instead: a match, whose `G` = 100 came from request 269. It showed 2 stale of 3 routed instead of 2 of 2 and one unclassified.

| Option | For | Against |
|---|---|---|
| (a) Count it, as unclassified. Its time is its send time (this machine's clock, 0.04 to 0.16 s from the node's in these runs); in the sequential scenarios, which record no send time, every request after the warm phase is after the boundary. It takes its prefix's first slot in V6, can be the first request routed to the pod, and ends the stale-score search for its prefix | Treats it like a request that has a record but no score. Every request that reached a faulted pod is accounted for | Orders these requests by another clock. The skew is far below the time from a restart to Ready, tens of seconds, before which a faulted pod gets no request |
| (b) Keep dropping it, and report how many reached each faulted pod | Smallest change | The count stays wrong where it happens, as in `B` V6 seed 1 |
| (c) Make the run invalid | Strict | Nothing in such a run is wrong: the gateway routed by load, as configured. `B` V6 seed 1 would need a spare seed, run on the cluster |

Recommendation: (a).

**R2. A failed request routed to a faulted pod.**

- The stale count reads only successful requests.
- A request that fails on the restarted pod has still left its prefix there (above). So the next request for that prefix on that pod can be over without any entry from before the restart, and it would count as stale.
- No failed request reached a faulted pod after its boundary in the 48 runs.

| Option | For | Against |
|---|---|---|
| (a) Count it as unclassified; it takes its prefix's first slot in V6. In the other scenarios, later requests for that prefix on that pod are reported apart and not counted | Keeps an effect of the gateway's routing-time entries out of the stale count | One more number in the table |
| (b) Keep as is | No change | A request that fails on the restarted pod in `H` can produce a false stale request |

Recommendation: (a).

**R3. The restart boundary.**

- The boundary is the restarted container's `startedAt`. The pod status gives it in whole seconds, as in every run file, and the container started within the second after it.
- In `B` V1 seed 0 the boundary lies 0.40 s before the injection, and in `B` V3 seed 0 0.07 s before it.
- A request routed in that second can still reach the old container, which amendment 1 was written to exclude.
- No request was routed to a faulted pod in that second in the 48 runs.

| Option | For | Against |
|---|---|---|
| (a) `startedAt` plus 1 s, when the restarted container is the engine | Never before the engine's start | Excludes a request routed to the new engine in its first second. None can be: the pod is NotReady until the engine has loaded, tens of seconds later |
| (b) The later of `startedAt` and the injection | Never before the injection | Can still include up to a second in which the old engine serves |

Recommendation: (a), for V3's per-pod starts too.

V8 restarts the sidecar. The engine keeps its cache and serves throughout, so no request there can reach an old engine, and its boundary stays `startedAt`.

**R4. What the table shows.**

- `harness/summarize.py` shows stale against routed without the unclassified requests.
- It shows the counts per faulted pod without `skip`.
- It does not show the number of requests without a routing record, which the run row has.

Proposed: show all three, and R2's requests reported apart. Presentation only.

Recommendation: show them.

**R5. Validity of burst, idle and load: the warm phase's routing records.**

- Their validity reads the engines' counters, not the gateway's records (`checks` in `run_window`, `run_idle` and `run_load`, `harness/scenario.py`). The sequential scenarios require every warm request to be a match (`warm_not_match`).
- If the gateway's log lines of a run were incomplete, a load run would show no request on the restarted pod, stale 0 of 0 and stale scores 0 of 0. That is the shape of a correct `H` row, and the run would be valid.
- Not seen: the `H` gateway's log is one 3.1 MB file for the whole arm, not rotated.

| Option | For | Against |
|---|---|---|
| (a) Also require every warm request to have a routing record and be a match | Catches a run whose gateway log is incomplete. All 48 runs meet it | None found |
| (b) Keep | No change | The case above passes as a valid run |

Recommendation: (a).

**R6. The prefixes a restarted pod held, for the stale scores.**

- `prefix_holders` (`harness/scenario.py`) takes the pod that served the last successful warm request of each prefix. Stale scores are read only for those prefixes.
- That leaves out a prefix the pod served before the fault when another pod served it later. In V6 it also leaves out one the pod gained during the 10 s of load before the restart.
- In the 48 runs, no restarted pod served a prefix before the injection that is not in its held set.

| Option | For | Against |
|---|---|---|
| (a) Every prefix the pod served successfully before the injection | Reads the index for more of the prefixes the pod can hold | Found in the review of the amended checks (below): it leaves out prefixes the gateway added for the pod at routing time from requests that failed, or that were routed between the injection and the boundary |
| (b) Keep | No change | Can leave a stale entry unread |
| (c) Every prefix routed to the pod before its boundary, of any status | Reads every entry the gateway can hold for the pod when its restarted container starts: the gateway adds a request's prefix when it routes the request, whether the request then succeeds or not, and the old engine can serve requests routed after the injection | None found |

Recommendation: (c). (a) was decided on 2026-12-05.

*Revised on 2026-12-06.* A review of the amended checks found the gap in (a). In `B` V6 seed 0, request 46 (prefix 10) reached the victim 2.5 s after the injection and failed with 503, and prefix 10 is not in the victim's held set under (a). It changed nothing there: that request's prefix-cache score was N/A, and the first later reading came after `B`'s reset.

**R7. The gateway's configuration in each run.**

- The arm runner checks the gateway's image, auto-blend and log levels once, at its start (`check_gateway`, `harness/arm.py`). Each run's validity checks only the image.
- A configuration changed in the middle of an arm that keeps the image would pass.
- Each run row records the gateway's configuration. Within each arm, all 24 are the same.

| Option | For | Against |
|---|---|---|
| (a) Each run's validity also checks what `check_gateway` checks: auto-blend on, and `-vmodule=router=4,zmq_client=5` | Covers the whole arm, not only its start. All 48 runs meet it | None found |
| (b) Keep | No change | A change of configuration within an arm goes unseen |

Recommendation: (a).

**Effect on the 48 runs.**

- **What the run files keep.** They keep what the checks read:
  - the request records with their routing records;
  - the gateway's subscription, replay and reset lines (the fault row's `gateway_log`);
  - the cluster snapshots at the start and the end of each run.
- **Recomputation with the current code.** Recomputed from the run files, all 48 verification rows equal the stored ones.
- **Recomputation with R1 to R3 (a).** A recomputation outside the harness changes one row, `B` V6 seed 1:
  - 2 stale of 2 routed and one unclassified, instead of 2 of 3;
  - repeats 0 over of 26 and one unclassified, instead of 0 of 25.

  No pass or fail changes, and no stale score or log pattern changes.
- **R5 and R7 (a).** Every run meets them.
- **R6.** Under (a) the stale scores do not change. Under (c), as revised, they also read the prefixes of requests that failed or that were routed between the injection and the boundary (R6).

So no run needs to be repeated. The amendments change only how a stored run is read. Collecting more, for example the gateway's full log in each run, would need new runs, and is not proposed.

The load table's first-batch column (E1) cannot be recomputed from the run files, for example from the boundary instead of the injection. It needs the gateway's `Processed` lines, which the run files do not keep. Section 5.7 does not use it. The `H` gateway's full log is kept with the run files; `B`'s went with its pod.

**Harness changes** (core module):

1. The decided amendments, in `harness/verify.py`, with the configuration check shared by the arm runner (R7), and in `harness/summarize.py` (R4).
2. Unit tests for each decided amendment, and for two cases no test covers now: an `H` pattern with a reset line, and the arm runner's order of scenarios and setups.

**Runs.** Both arms of section 5.7 are run again with the amended harness:

- in the order of section 5.7, arm `B` and then arm `H`;
- on the same gateway images: `B` is `1ec8682d` (image ID `a6c1b6a8bc97`) and `H` is `c0aa8a82` (`6457fb84f862`);
- into new run directories, `runs/arm-b2/` and `runs/arm-h2/` (not committed).

The verification rows written at run time are the table's only source. The 48 runs above are kept.

Both arms were run again on 2026-12-06: all 48 runs valid, and every scenario meets the pass criterion of section 5.7 (`WORKLOG.md`, 2026-12-06).

**Rejected alternatives.**

- R1 (b), keep dropping requests without a routing record and report their number: the count stays wrong where it happens, as in `B` V6 seed 1. R1 (c), make such a run invalid: nothing in the run is wrong, and `B` V6 seed 1 would need a spare seed on the cluster.
- R2 (b), keep counting only successful requests: a request that fails on the restarted pod in `H` can produce a false stale request.
- R3 (b), the later of `startedAt` and the injection: it can still include up to a second in which the old engine serves.
- R4, keep the table as it is: unclassified and skipped requests, and requests without a routing record, stay out of sight.
- R5 (b), keep the validity of burst, idle and load as it is: a load run whose gateway log is incomplete passes as a valid run that looks like a correct `H` row.
- R6 (b), keep the last warm holder: a stale entry can be left unread. R6 (a), every prefix the pod served successfully before the injection, as first decided: it leaves out prefixes the gateway added for the pod at routing time from requests that failed, or that were routed between the injection and the boundary.
- R7 (b), check the gateway's configuration only at the start of an arm: a change of configuration within an arm goes unseen.
- Recomputing the 48 stored runs with a command, first proposed as a harness change.
  - What it would have given: every amendment can be recomputed from the run files, and with the current code all 48 rows recompute identically.
  - Why it was rejected: running both arms again exercises the amended checks on the cluster from start to end, and leaves the rows written at run time as the table's only source.
  - What the rerun costs: about three hours of the local cluster and no money.

### 5.9 Checkpoint 2: scope, order, and the AIBrix commit

Status: **decided on 2026-12-07.** P1 (b). P2 (a). P3 (a). P4a (a), behind a spike. P4b (b). P5 (c), as a half-day profile first. P6: the leads stay on hold. What this leaves narrower than sections 2 and 5.1 planned is listed under "Narrower than planned".

**Where checkpoint 2 stands.** Of its items in section 2:

- Fixes for accepted issues submitted: done. The fix for #3728 was merged as #3774 on 2026-12-07.
- *Status on 2026-12-08:* items 1 to 6, 8 and 9 of the order below are done (sections 5.10 to 5.16), and so is the half-open reproduction with its partition trigger (section 5.14). Not done: item 7, and the lost-event scenarios on GPU engines (section 5.12, V-A (a); section 5.13). No optimisation issue is filed (section 5.16).
- Not started on 2026-12-07: event replay and eviction in the harness; validation against real engines on GPUs, with the cost of a wrong route (section 5.4); one or two measured optimisations; routing overhead against fleet size; the draft of the blog post.

**Found while planning.** Read on 2026-12-07 at upstream main `1d3b1b00`.

1. **Upstream already measures routing cost against fleet size, in process.**
   - `pkg/plugins/gateway/algorithms/fleet_routing_benchmark_test.go` measures "how the per-request routing cost grows with the number of ready replicas" for RFC #3188 (open since 2026-10-19). It covers least-request, load-balance and prefix-cache at 50, 500 and 2,000 synthetic pods.
   - `BenchmarkPrefixCandidateScores` (`algorithms/prefixcache/seeded_match_benchmark_test.go`) covers the prefix-cache scorer with KV-event sync on and off, at the same sizes.
   - `algorithms/candidatesim/RESULTS.md` tables CPU time and allocations per request at 300 to 2,000 pods.
   - A candidate stage bounds the work per request: `AIBRIX_ROUTING_CANDIDATE_K`, default 64 (`pkg/plugins/gateway/ENV_VARS.md`).
   - None of these runs a gateway with real pods. The end-to-end cases of the first file run prefix-cache without KV-event sync; only `BenchmarkPrefixCandidateScores` runs the sync index, at the scorer's level.
   - How many mock pods the laptop's cluster holds was not measured; it has run three. From the VM's memory the estimate is tens.
2. **Upstream is optimising the request path.** Since 2026-09 it has merged a series of changes that cut the cost of routing a request, among them #3254, #3343, #3353, #3553 and #3775, and of the ext_proc path around it (#3747, #3748). #3747, #3748 and #3775 came after the pin `1ec8682d`. In the same period, 19 of the 23 commits that touch `pkg/cache/kvcache`, `pkg/kvevent` and `pkg/utils/syncprefixcacheindexer` are correctness fixes, and none changes event decoding or the application of events for speed (#3089 changes `MatchPrefix`, the lookup made when a request is routed). An optimisation from outside needs an accepted issue before its pull request (AIBrix `CONTRIBUTING.md`). #3728 took about 30 hours from filing to `triage/accepted`.
3. **The fault paths already have recovery mechanisms.** By reading the code and its comments; not run.
   - `AllBlocksCleared`, sent when an engine wipes its prefix cache, purges the pod's entries (`pkg/kvevent/handler.go:159`, #2287). The handler's comment notes that vLLM flushes queued events only from inside a scheduler step, so an idle or sleeping engine may never emit it, and that ZMQ delivery is lossy. A backstop purges a pod whose sleep-state metric shows that it went to sleep (`CheckSleepStateBackstop`, `pkg/kvevent/manager.go`, #2735). By inference, an engine that is idle but awake emits the event at its next scheduler step, that is, with its next request.
   - A batch that arrives ahead of the next expected sequence is held, and the missing ones are asked for again from the engine's buffer (`applyEventBatch`, `pkg/cache/kvcache/zmq_client.go`). A gap that cannot be repaired clears the pod's cached view: when the held batches outgrow their buffer (`maxPendingBatches`), the stream continues from the newest batch; when a replay ran and left the gap open, from the oldest held batch (`recoverStalledGap`).
   - A batch at or below the last applied sequence is skipped as a duplicate. The exception is a live batch with sequence 0 after earlier traffic, which is taken as a publisher restart and clears the view (the reset of section 4).
   - Upstream's unit tests feed the client duplicated, stale, out-of-order and unrepairable streams (`TestZMQClientDropsDuplicateAndStaleBatches`, `TestZMQClientBuffersOutOfOrderBatches`, `TestZMQClientDropsStaleReplayBatch` in `pkg/cache/kvcache/zmq_client_test.go`; gap recovery in `fault_injection_test.go`).
   - So the expected outcomes are a window until the engine's next batch, as with #3728, or a cleared view (under-estimates). A lasting over-estimate needs a removal that is lost with no later batch to reveal the loss.
4. **On 2026-12-07 only Modal could be used for GPUs.**
   - No GPU machine could be rented. A new Google Cloud project had `GPUs (all regions)` at 0, which caps every region, and a new AWS account had `Running On-Demand G and VT instances` at 0 vCPUs. Requests to raise them were refused the same day; Google's refusal allows a new request after 48 hours. Lambda could not be used either; the reason was not recorded.
   - Modal needs no quota. Its documentation gives TCP tunnels: `modal.forward(port, unencrypted=True)` returns a host and a random port (tunnels guide, read on 2026-12-07). It does not say whether one container can open several tunnels, and it says nothing about Docker or Kubernetes inside its containers.

**P1. The AIBrix commit.**

| Option | For | Against |
|---|---|---|
| (a) `1ec8682d`, the pin until now. Its controller and gateway images are built | No build. The same code as every run since 2026-12-04, so new runs compare directly with the #3728 arms | The gateway still has the #3728 defect. A scenario in which an engine container restarts in place, planned or not (for example an engine killed for memory), shows the known window, which then has to be told apart from a new divergence. A finding must be reproduced again on main before an issue. The routing code has changed since (#3775 in `router.go` and `routeutil/normalize.go`; #3734, canary routing, in `gateway.go`), so fleet-size numbers would describe replaced code |
| (b) `1d3b1b00`, upstream main on 2026-12-07, which contains the fix `4aa5a934` | What upstream ships now. With the restart defect fixed, a divergence seen is new. A finding is already on the commit an issue would name. Between the two commits the KV-event code changed only by the fix (`pkg/kvevent/manager.go`); `pkg/cache/kvcache` and `pkg/utils/syncprefixcacheindexer` did not change, nor did the format of the routing record the harness reads (`Multi-strategy routing decision`, `router.go`) | The images are built again from scratch; the local build cache was cleared. The first `cluster/up.sh` took about 18 minutes, pulls included. The harness's parsers are checked again on the new gateway in a smoke run. New results no longer share a commit with the #3728 arms; each number states its own. Main keeps moving, so the pin is set once for the checkpoint |
| (c) The cluster at `1ec8682d`, with the gateway image of `c0aa8a82`, the head of #3774 (`1ec8682d` plus the fix; built; GitHub keeps it as `pull/3774/head`, a fetch that was not run) | No build. The fix is in. The base of every run since 2026-12-04 | Not a commit of main: the merge `4aa5a934` carries the same change on a later base. As in (a), the routing code is the replaced one, and a finding is checked again on main before an issue |
| (d) The fault work as in (c); the fleet-size benchmarks (P3) at `1d3b1b00`, which need the checkout, not the cluster | No rebuild of the cluster. The benchmarks run on current routing code | Two commits in one checkpoint. A fault finding is still checked again on main before an issue |

Decision: (b). A defect found here has to be shown on main before it is filed, and the known restart window must not mix with new faults.

**P2. The fault work: eviction, and lost events.** Each scenario's protocol, and what counts as a divergence in it, is written in this section and confirmed before any run counts. The three types of section 4 stay. Type 3, a mis-route, needs a record of what every engine holds, which section 4 planned for this checkpoint.

| Option | For | Against |
|---|---|---|
| (a) Eviction: engines with a KV cache small enough for a run to fill (`--num-gpu-blocks-override`, if the CPU backend honours it; to check); warm K prefixes, fill the cache with new prompts, send each warmed prefix again. A variant resets the whole cache (`/reset_prefix_cache`; to check that vLLM 0.34.0 serves it). A passive harness subscriber to each engine's PUB socket keeps each engine's block set, for type 3; `E` stays the engine's own count. Lost events: the gateway's connection to an engine's PUB port is reset and refused for a while (iptables in the pod's network namespace on the kind node, as planned for E2 in section 4) while the engine stores or evicts blocks. Variants: the replay port refused too, so the gap cannot be repaired; the loss at the end of activity, so no later batch reveals it. Effort: eviction 1.5 to 2 days, lost events 1 to 1.5 days | Real engine events throughout, and the path from engine to gateway is left as deployed. It constructs the case finding 3 points to: a lost removal that nothing reveals | A loss covers every batch of the blackout; one batch cannot be targeted. Duplicated and reordered batches are not constructed |
| (b) The same scenarios through a relay in each engine pod: the engine publishes on other ports, and the relay, on 5557 and 5558, forwards batches and replays, and drops, duplicates, reorders or refuses them on command. It also records what the engine published. About 3 to 3.5 days for both | One batch can be targeted. Duplicates and reordering are covered | A hop between engine and gateway that no deployment has. The relay's replay must follow vLLM's protocol (`vllm/distributed/kv_events.py`) and be checked against direct runs first. More code |

Decision: (a), eviction first.

- This replaces the checkpoint 2 part of section 5.1's recommendation, a fake publisher (its option (4)) for replay, duplicates and gaps. The fake publisher is not built: its events are synthetic, and the relay of (b) would give the same control over real ones.
- A blackout loses real batches and makes the gateway use its gap replay. It does not send a batch twice or out of order. Those streams are handled by sequence number and are covered by upstream's unit tests (finding 3).
- If a lost-event run shows something the blackouts cannot explain, the relay of (b) is taken up.

**P3. Routing overhead against fleet size.**

| Option | For | Against |
|---|---|---|
| (a) Upstream's in-process benchmarks (finding 1) at the pinned commit with `-count=10`, compared with `benchstat`, cost plotted against fleet size by a script here. Run with the cluster stopped, so that the benchmarks have the machine to themselves. About half a day | Sizes up to 2,000 pods, on stated hardware | The benchmark code is upstream's. No running gateway. KV-event sync is on only in the scorer-level benchmark (finding 1) |
| (b) A running gateway on the kind cluster with N mock pods, N up to what the laptop holds, read from the routing time the gateway logs for each request (`routing_time_taken`, `pkg/plugins/gateway/gateway_req_body.go`). 1 to 1.5 days | What section 2 names, mock instances, behind a running gateway | N is limited by the laptop, by estimate to tens (finding 1). The mocks publish no KV events, so the KV-sync path is not exercised |
| (c) Both, at the same commit | The running gateway at the sizes the laptop holds, and the in-process curve beyond them | Both efforts |

Decision: (a). The post names the benchmarks as upstream's.

**P4. The GPU work.** Both measurements stay: the validation of the laptop's scenarios against real engines on GPUs (section 2), and the cost of a wrong route (section 5.4). The model, prompt lengths and repetitions are part of each protocol, confirmed before it runs.

The cost of a wrong route is one measurement on one engine (section 5.4). It needs no gateway and no tunnel, so here it runs apart from the validation and does not depend on P4a.

*P4a. How engines on GPUs reach the gateway.* The gateway subscribes to each engine at its pod IP (section 3), so an engine has to appear as a pod of the cluster, with its HTTP port and both ZMQ ports.

| Option | For | Against |
|---|---|---|
| (a) Engines on Modal, the cluster on the laptop. Each engine's three ports are exposed through Modal TCP tunnels (finding 4). In the cluster, a stand-in pod per engine carries the engine labels and forwards its ports 8000, 5557 and 5558 to the tunnels. Its container exits when the remote engine stops answering, so that the kubelet restarts it in place and the gateway sees a restart count rise, as for an engine container. Not tried | The only GPUs available (finding 4). The cluster and the harness stay as they are, apart from the engine manifest. Engines no longer use the laptop's memory, so more than two fit | Three tunnels from one container are not documented. The restart is an approximation: the stand-in restarts some time after the engine stops, and the engine is not a container of the pod. Requests and events cross the internet between the laptop and Modal, so timings taken through the gateway are not usable; the comparisons use no timings. An unencrypted tunnel exposes the engine's HTTP and ZMQ ports on a public host and port, so tunnels are open only while a run lasts |
| (b) Kubernetes on a rented GPU machine: kind or k3s on a VM with two GPUs and NVIDIA's container runtime, set up by the same scripts with a GPU engine image | The laptop's setup on GPUs: every scenario and fault runs unchanged, restarts included. No tunnels | No GPU machine could be rented on 2026-12-07 (finding 4). The images are built again for amd64 (the laptop builds arm64). A second compute provider |

Decision: (a), behind a spike of at most half a day. The spike is a check of the setup, not a result. It uses two engines, because with one candidate pod the gateway routes without scoring and logs no routing record (section 5.8). It passes if:

1. each of two containers on Modal serves vLLM on a GPU with its three ports behind three tunnels;
2. the gateway subscribes to both engines through their stand-in pods, and each startup replay succeeds;
3. a new prompt is sent straight to one engine, not through the gateway, and then through the gateway: the routing record scores that engine's pod 100 and the other 0, the request goes to that engine, and its `cached_tokens` show the hit. Sending the prompt twice through the gateway would not do: the gateway records a prefix when it routes a request (section 4), so the second request would match without any event;
4. the same check with a new prompt every minute for 30 minutes, alternating the engines, passes every time, and the gateway logs no `Missed` events line for either engine. A dropped connection is not visible as such, because libzmq reconnects silently (section 4); it shows as a failed check or a `Missed` line;
5. when one engine's process on Modal is killed, its stand-in's container restarts in place, and the gateway logs `Unsubscribed` and then `Subscribed` for that pod.

| Spike result | What follows |
|---|---|
| 1 to 5 pass | The validation runs on Modal |
| Only 5 fails | The validation runs on Modal. Its restart scenario is then a restart inside a container, which the gateway sees only through the sequence reset; it is reported as that, not as an in-place container restart |
| Any of 1 to 4 fails | The validation on GPU engines is not run in this checkpoint, and is reported as not done with the spike's result. It is taken up with (b) if a GPU machine becomes available |

*P4b. The GPU type.* Modal's prices on 2026-12-07 are per second; per hour they are L4 $0.74, A10 $0.99, L40S $1.99, A100 40 GB $2.19, A100 80 GB $2.69, H100 $4.29.

- A faster GPU shortens prefill and decode, so each request finishes sooner.
- It does not shorten the waits in the scenarios (an engine's start after a restart, readiness, settle and idle periods), which took most of the time of the laptop's runs, nor the setup of P4a.
- For the cost of a wrong route, the GPU is part of the result: the cached and uncached times of the same request differ by GPU, so the number names its GPU.
- Rough cost of the validation, assuming about eight hours with both engines up: about $12 on L4, $43 on A100 80 GB, $69 on H100. An estimate.

| Option | For | Against |
|---|---|---|
| (a) L4 for everything | The small GPUs of section 2. The cheapest | The cost of a wrong route is shown for a small GPU only |
| (b) L4 for the validation; the cost of a wrong route on L4 and on one larger GPU (A100 80 GB) | The cost shown on two GPU classes, for about an hour of the larger GPU | One more setup |
| (c) A larger GPU for everything | Shorter request times | The waits dominate the validation's time, so little time is saved, at several times the price |

Decision: (b). The run on an A100 80 GB is an addition to the two small GPUs of section 2 and to the measurement of section 5.4. A short timing run on L4 shows whether the GPU is what limits the validation's speed; if it is, the validation moves to a faster GPU, chosen by that run.

**P5. Optimisations.** Each has a Go benchmark run with `-count=10` and compared with `benchstat`. Each is filed as an issue first and implemented after `triage/accepted`.

| Option | For | Against |
|---|---|---|
| (a) The routing path: profile the in-process benchmarks of P3, and take a hot spot outside the code changed since the pin | The path the question's second half is about | Upstream is optimising it (finding 2), so a change there is likely to meet upstream's own work |
| (b) The KV-event ingestion path: event decoding (`pkg/cache/kvcache/msgpack_decoder.go`) and the sync index (`pkg/utils/syncprefixcacheindexer`), profiled with its benchmarks (`sync_hash_bench_test.go`) | Inside this project's subject, and less contested (finding 2) | Whether it has a cost worth removing is unknown until it is profiled |
| (c) Profile both, and choose by measured cost | The choice rests on a measurement | Two profiles |

Decision: (c), with half a day for the two profiles, preferring (b) when both show something worth fixing. An issue is filed only for a cost the profiles show; the change and its benchmark follow `triage/accepted`, whenever that comes. If the profiles show no such cost, that is the result, reported with the profiles.

**P6. The leads on hold** (`WORKLOG.md`, 2026-12-03 and 2026-12-04). Each was reproduced by a script on 2026-12-03. Resuming one means rerunning its script at the pinned commit, repeating the duplicate search, and writing the issue again.

| Lead | What | Effort |
|---|---|---|
| 1 | KV-event sync stays off when the gateway is set up as the guide says. Inside the question; its wrong view does not correct itself | Half a day |
| 3 | The guide's vLLM arguments are not vLLM's. A documentation correction, which `CONTRIBUTING.md` lets go straight to a pull request; it would refer to #1721 | A quarter of a day |
| 2 | StormService `InPlaceIfPossible` recreates pods on an image-only change. Concerns the controller | A quarter to half a day |
| 4 | The mock's `/tokenize` rejects the gateway's health probe. Concerns a development mock | A quarter of a day |

Decision: the four leads stay on hold, and none is part of checkpoint 2. Their triage and reproductions are recorded in `WORKLOG.md` (2026-12-03). Of the files they cite, three changed between `1ec8682d` and `1d3b1b00`: `cmd/plugins/main.go` and `pkg/plugins/gateway/ENV_VARS.md` by #3734 (canary routing), and `pkg/kvevent/manager.go` by the #3728 fix. The passages the leads rely on are still there, at other lines. The scripts were not rerun there.

*Decided on 2026-12-08:* none of the four is filed in this project.

- Leads 1, 3 and 4 are dropped.
- Lead 2, StormService's in-place update that falls back to recreating the pod, is recorded as worth filing: by reading at main `bcc744ec`, any role with `InPlaceIfPossible` and a probe that leaves out a defaulted field, or a `fieldRef` without `apiVersion`, gets a recreate where an in-place restart was promised (`WORKLOG.md`, 2026-12-04 and 2026-12-08). It concerns the controller, outside this project's question (section 1), so it is not taken up here. Its reproduction, `repro/inplace-fallback/repro.sh`, ran at `5eb34877` and would run again at the commit an issue names.

**P7. The blog post draft**, with a script that writes the results table into the README, whose Results section has none yet.

**Order.** Efforts are estimates.

1. P1: pin `1d3b1b00`, rebuild the cluster, smoke run of the harness on the new gateway. A quarter of a day, mostly unattended.
2. P2: eviction, with the subscriber. 1.5 to 2 days.
3. P4a: the Modal spike. Half a day.
4. P4: the cost of a wrong route, on one engine on Modal. Half a day.
5. P2: lost events. 1 to 1.5 days.
6. P3: upstream's benchmarks at the pinned commit, with the cluster stopped. Half a day.
7. P7: the blog post draft and the README table, from the numbers of items 1 to 6. 1 to 1.5 days.
8. P4: the validation on GPU engines, if the spike allows it. 1.5 to 2 days.
9. P5: the two profiles, and an issue if they show a cost. Half a day. The change and its benchmark come after `triage/accepted`: about a day, at a time this plan does not fix.

*Changed on 2026-12-08:* item 8 is taken before item 5. Its protocol is section 5.12.

*Also changed on 2026-12-08:* after item 5, the half-open subscription it found was reproduced (section 7) and given a partition as its trigger (section 5.14); item 9 was taken before item 7. Still open: item 7, and the lost-event scenarios on GPU engines (section 5.12, V-A (a)), whose session also reads the engines' async-scheduling setting (decided on 2026-12-08).

*Changed on 2026-12-10:* the lost-event scenarios on GPU engines and the reading of the async-scheduling setting are not done in this project (section 5.13, "On GPU engines"). Still open: item 7.

In all about 7 to 9 days up to item 9's issue. The draft of item 7 is updated with the numbers of items 8 and 9.

What is confirmed before any number: for P2 to P5, the scenario or benchmark, what is compared, and what counts as a divergence or a result, written in this section or a section of its own first (sections 5.10 to 5.16).

**Narrower than planned.**

- *Event replay* (sections 2, 5.1, 5.2 and 5.5, which speak of a fake publisher or of replayed events): lost batches and the gateway's gap replay only. No duplicated or reordered batches, and no fake publisher (P2).
- *Fleet size* (section 2): in-process benchmarks with synthetic pods. No running gateway with mock instances (P3).
- *GPU engines* (section 2): on Modal the restart is an approximation, and the validation depends on the spike (P4a). The in-place container restart on GPU engines waits for a GPU machine.
- *Optimisations* (section 2): none, if the profiles show no cost worth an issue. One whose issue is accepted is implemented after that, possibly after the rest of the checkpoint (P5). *Decided on 2026-12-08:* the optimisation item stays. Which of the three hot spots of section 5.16 to file is open. The decoding one overlaps two open pull requests (#3766, #3788); the routing ones save microseconds a request, in an area upstream is optimising. (Corrected: an earlier note of the same day said none would be filed and dropped the item; that was not decided.) *Decided on 2026-12-09:* none of the three is filed, and the optimisation is looked for on the metric scrape path instead (section 5.17).

**Wider than planned.**

- The cost of a wrong route is also measured on an A100 80 GB (P4b).
- Added on 2026-12-08: lost events with no later batch, and a half-open subscription (section 5.13, L-A (a)); the half-open reproduction and its partition trigger (section 5.14); an allow-list proxy in front of the engines on Modal (section 5.12, V-C (a)); a patch to the sizes of upstream's benchmarks (section 5.15, F-B (b)); a benchmark of the KV-event ingestion path on captured batches (section 5.16, Q-B (a)). No planned item was dropped for them; item 7 and the lost-event session on GPU engines are what is still open.

**Rejected alternatives.**

- P1 (a), stay at `1ec8682d`: the known restart window would mix with new faults, and a finding would have to be shown again on main. P1 (c), the image of `c0aa8a82` on the old cluster: not a commit of main, with the replaced routing code. P1 (d), two commits: a fault finding is still checked again on main, and every number would need the reader to track which commit it is on.
- P2 (b), a relay in each engine pod: a hop no deployment has, and more code, for duplicated and reordered batches. By reading, the client skips or holds those by their sequence number, and upstream's unit tests cover them (finding 3). Kept as the fallback named under P2.
- The fake publisher of section 5.1, option (4): its events are synthetic and need token IDs that match the gateway's tokenizer, and the relay gives the same control over real events.
- P3 (b), a running gateway with mock pods, and (c), both. By estimate the laptop holds tens of mock pods (finding 1). Upstream's results (`candidatesim/RESULTS.md`) put the routing time at hundreds of pods in the hundreds of microseconds, so at tens of pods it would be a small part of that, which the routing time a running gateway logs may not resolve. Both steps are inferences; neither was measured. *Measured on 2026-12-08 (section 5.15):* neither holds as written. Prefix-cache routing took 192 µs at 16 pods and 221 µs at 64, 36 and 42 % of its 526 µs at 512, not a small part; least-request took 14 and 56 µs against 470 µs. And the gateway logs `routing_time_taken` as a Go duration, printed in full precision (`gateway_req_body.go`), so its resolution is not the limit. The decision was not reopened: the laptop holds tens of mock pods at most, and the mocks publish no KV events.
- P4a (b), Kubernetes on a GPU machine: none could be rented on 2026-12-07 (finding 4). It stays the way to run the in-place container restart on GPU engines.
- Timing the cost of a wrong route through the gateway on Modal: the path crosses the internet twice. Section 5.4 already measures it on one engine.
- P4b (a), L4 only: the cost of a wrong route would be shown for one small GPU. P4b (c), a larger GPU for everything: the scenarios' waits dominate the validation's time.
- P5 (a) or (b) chosen before any profile: the choice would rest on reading. An optimisation implemented before its issue is accepted: against AIBrix's `CONTRIBUTING.md`.
- Resuming the four leads in this checkpoint: none is in its list (section 2). Lead 1 is the one inside the question.
- Adding the gateway's view of load (section 5.4): nothing on that path has been read.

### 5.10 Eviction: the protocol

Status: **confirmed on 2026-12-07; run the same day** (`WORKLOG.md`, 2026-12-07, "Eviction results"). Item 2 of the order in section 5.9.

**What was read and checked first.** vLLM 0.34.0, from the engine image `vllm/vllm-openai-cpu:v0.34.0-arm64`; AIBrix at the pin `1d3b1b00`.

- *A small KV cache on the CPU backend.* `--num-gpu-blocks-override` is applied in the device-independent planning (`may_override_num_blocks` and `get_kv_cache_configs`, `vllm/v1/core/kv_cache_planning.py`). Checked on the cluster on 2026-12-07: with `--num-gpu-blocks-override=64` an engine logged `Overriding num_gpu_blocks=364 with num_gpu_blocks_override=64` and `CPU KV cache size: 8,192 tokens`. One of the 64 blocks is the null block, which the pool keeps, so 63 hold KV (`BlockPool`, `vllm/v1/core/block_pool.py`). The engines were then put back as they were.
- *A whole-cache reset.* `POST /reset_prefix_cache` is served only when the engine runs with `VLLM_SERVER_DEV_MODE=1` (`vllm/entrypoints/launchers/api_server/routers.py`). It fails while a request holds blocks (`BlockPool.reset_prefix_cache`). Checked on the cluster the same day: an idle engine answered `{"success":true}`.
- *When vLLM evicts, and what it sends.*
  - In this configuration (no KV connector), a cached block is evicted only when the block pool hands it out again (`get_new_blocks`, `_maybe_evict_cached_block`). The free queue hands out first the blocks that hold no cached prefix, then the cached ones in least-recently-freed order. A finished request frees its blocks last block first (`free_blocks(reversed(...))`, `single_type_kv_cache_manager.py`), so a prefix loses its blocks from the end.
  - Each evicted block gives one `BlockRemoved` with its engine block hash and the medium `GPU`. The CPU backend reports `GPU` as well: the block pool's default medium (`BlockPool`, `kv_cache_coordinator.py`).
  - vLLM does not de-duplicate cached blocks: a block that fills up with the same content as a cached one becomes a second copy under the same hash, with its own `BlockStored`. Evicting one copy sends `BlockRemoved` for the hash while the other copy stays (`BlockHashToBlockMap`, `block_pool.py`).
  - A cache hit is capped at the prompt's length minus one token, and rounded down to whole blocks (`get_max_cache_hit_length`, `vllm/v1/request.py`, called in `kv_cache_manager.py`). So when a prompt's length is an exact multiple of 128, vLLM never reuses its last block, although it holds it.
  - Events are queued during a scheduler step and handed to the publisher after it (`update_from_output`, `vllm/v1/core/sched/scheduler.py`); a background thread sends them (`ZmqEventPublisher`, `vllm/distributed/kv_events.py`). An idle engine runs no step, so the reset's `AllBlocksCleared` waits for the next request.
  - Events are msgpack maps tagged with their type. `BlockStored` carries the blocks' engine hashes, the parent hash of its first block (each later block chains from the one before), and the token IDs. Blocks reused from the cache are not announced again unless a request asks for it (`kv_cache_report_mode`, `kv_cache_manager.py`).
- *What the gateway does with them.*
  - `BlockStored` maps each engine hash to the gateway's own hash of the block's tokens, chained from its parent (`ProcessBlockStored`, `pkg/utils/syncprefixcacheindexer/sync_hash.go`).
  - `BlockRemoved` clears, on the pod that sent it, the tier bit of the medium it names; the pod leaves the entry when no bit is left (`removeBlocksFromContext`). It finds the entry only through that mapping.
  - The prefix the gateway adds when it routes a request has an unknown medium, which sets the same `GPU` bit (`AddPrefix`, `tierBit`). So a `BlockRemoved` from these engines also clears what routing added, provided the gateway tokenized the request as the engine did and so hashed the same blocks. When chat-template tokenization fails, the gateway falls back to the plain text (`tokenize`, `pkg/plugins/gateway/algorithms/prefixcache/router.go`); its entries then have hashes that no event maps to.
  - A pod's score counts its blocks from the start of the prompt and stops at the first one it lacks (`MatchPrefix`).
  - `AllBlocksCleared` purges every entry of the pod (`handleAllBlocksCleared`, `pkg/kvevent/handler.go`).

**Expected, by inference from the code above.** With sequential requests, the batch that removes a block is handed to the publisher before the reply of the request that evicted it, so it should reach the gateway before the next request is routed. Whether it did is checked for every probe (below). The fill scenario should then show no divergence, also for prefixes that lost only some blocks. After a reset of an idle engine, the first request the gateway routes to it is routed on the old entries; its step publishes `AllBlocksCleared`, and later requests match. That is one over-estimate per reset.

**Engines.** A copy of `cluster/vllm`, `cluster/vllm-evict`, with two changes:

- `--num-gpu-blocks-override=64`;
- `VLLM_SERVER_DEV_MODE=1`, for the reset.

Both engine pods are recreated at the start of every run, so each run starts with empty caches.

**Gateway.** `cluster/aibrix-kvsync-blend-v5`, as in section 5.7: AIBrix's default routing (auto-blend on), the three KV-sync variables, and `-vmodule=router=4,zmq_client=5`. Its routing record gives every candidate pod's raw prefix-cache score, which the comparison needs for both pods. At these levels it also logs how it tokenized each request (`tokenized using chat template`, with the token count) and each live event batch it processed (`Processed event batch N from <pod>`, with N the publisher's sequence number, as the subscriber sees it). The line is written also for a batch skipped as a duplicate or held for a replay; batches applied from a replay get none, only a summary `Replayed N event batches from seq S`.

**Prompts.** As in `burst` (section 4, D), with one rule: a prompt whose token count is an exact multiple of 128 is not sent. Its question is lengthened by one word until it is not. The token count comes from the engine's `/tokenize` with the same chat messages; that endpoint renders and tokenizes without scheduling anything, so it leaves the cache alone. Requests use `max_tokens` 16 and temperature 0, as now. All prompts of a run, the probes' included, are built and tokenized before its first request.

**The record of what each engine holds.** A new harness component, the subscriber.

- It subscribes to each engine's PUB socket (port 5557) through a `kubectl port-forward` from this machine. At the start it asks the engine's replay socket (5558) for every batch from sequence 0.
- It keeps, per engine, the blocks the engine holds, as a count of copies per engine hash, with each block's parent hash and token IDs. `BlockStored` adds a copy and `BlockRemoved` takes one away; a hash is held while one copy is. `AllBlocksCleared` empties the record.
- The engine's cache is empty from the moment a reset succeeds, but its `AllBlocksCleared` comes only with the next request. So the subscriber also empties a pod's record when the harness's own reset of that engine succeeds.
- It decodes vLLM's messages itself (pyzmq and msgpack, added as harness dependencies). It shares no code with the gateway.
- For a request `r`, `h_Q` is the number of blocks of `r`'s prompt that pod `Q` held, counted from the start. A block counts when `Q` holds a block with the same token IDs whose parent is the block counted before it (no parent for the first). This is vLLM's own matching, done on tokens instead of hashes; the two agree here because no LoRA adapter, multimodal input or cache salt enters the block hashes.
- `h_Q` is taken from the record as it stands when the harness sends `r`. Before each request, and before a reset, the harness:
  1. waits until 0.5 s have passed since the previous reply and no batch has arrived from either engine for 0.5 s;
  2. asks each engine's replay socket for the batches after the last one it received, and requires that only the end marker comes back. A batch enters the publisher's replay buffer when it is sent, so this shows that the record has every batch the engine had sent.
- By reading, vLLM sends nothing for a request after its reply: on the CPU backend a step's batch is handed to the publisher before the step's outputs (async scheduling is off, `vllm/platforms/cpu.py`), and freeing a finished request sends no event. So the record includes every batch of the earlier requests. No clocks are compared.
- At the end of the run, the subscriber asks each engine's replay socket for the batches after the last one it received. Only the end marker may come back; otherwise a batch was lost at the end.

**What is compared, for each request `r` routed to pod `P`.** `S` = 128, `B` = `floor(prompt_tokens / S)`, and `G` and `E` as in section 4.

- `G_Q`: pod `Q`'s raw prefix-cache score in `r`'s routing record, for both candidate pods.
- `H_Q = floor(100 × h_Q / B)`: what `Q` held, on the gateway's scale.

Divergences:

1. Types 1 and 2 of section 4, unchanged: `G_P` against `E_P`.
2. **View errors.** For both candidate pods, the routed one and the other: `G_Q > H_Q` is a view over-estimate on `Q`, `G_Q < H_Q` a view under-estimate. Reported per pod, with the routed and the other pod apart.
3. **Type 3, a mis-route:** another pod `Q` held more of the prefix than `P` (`H_Q > H_P`).
   - With two pods, min-max normalisation turns each scorer into a vote of 0 or 1, and prefix-cache weighs 5 against load-balance's 4 (`NormalizeScores`, `pkg/plugins/gateway/algorithms/routeutil/normalize.go`; the auto-blend weights, `AIBRIX_ROUTING_AUTO_BLEND_PREFIX_CACHE_WEIGHT` and `..._PREFIX_CACHE_LOAD_BALANCE_WEIGHT`, `pkg/plugins/gateway/algorithms/router.go`). So any difference in `G` decides the route; when `G` ties, load or the random tie-break does.
   - So with exact views, a pod that held more would score more and win. A mis-route therefore comes with a view error on one of the two pods.

`H_P` and `E_P` count the same thing from two sources, and must agree (below).

**Gateway lag.** For each probe, the gateway's `Processed event batch` lines before its routing record show the last live batch it had processed from each engine. If that is earlier than the last batch the subscriber had when the probe was sent, the probe is reported as lag, apart from the divergences. Under the validity conditions below (no reconnect, no replay after the start), a processed batch is an applied one. The log's order places a batch before or after the routing record only to within the routing's own time; with the wait above, nothing arrives in that time.

**Scenario `evict`, sequential.** Seeds 0, 1 and 2.

1. *Warm.* K = 8 salted prefixes. Each is sent twice through the gateway, in a seed-shuffled order. The holder of a prefix is the pod that served its second request. Which pod a new prefix lands on is decided by the gateway's tie-break, not by the seed.
2. *Fill.* The victim is the pod that holds the most prefixes.
   - Fill prompts are short: a new salted system prompt of about 256 tokens and a question, so that each takes only a few blocks.
   - They are sent one at a time straight to the victim's engine, not through the gateway. The gateway learns of them only through the engine's events, as it would for a request routed by another gateway replica.
   - A prefix's shared blocks are the leading blocks its warm prompt and its probe prompt have in common, from their token IDs. After each fill prompt, the harness computes `h` on the victim for each of its warmed prefixes' probe prompts. The fill stops when `h` is 0 for at least one of them and between 0 and the shared blocks for another. It also stops after 40 prompts; a run stopped that way is reported as such. By an estimate from the cache size and earlier prompt lengths, the stop comes after about 11 to 22 fill prompts.
3. *Probe.* Each of the K prefixes is sent once through the gateway, as turn 0 of a new session (same system prompt, new question), sequentially, in a seed-shuffled order.
   - A prefix is probed only once: a probe stores its prefix again.
   - A probe can evict blocks of a prefix probed later, so each probe is grouped by `h` on the victim just before it: all, some or none of its shared blocks.
   - The other pod's prefixes are the control. If the victim holds all eight, the run has none, and says so.
   - A run in which a group is empty is valid. The counts per group are reported, and the three runs together are expected to fill each group.

**Scenario `evict-reset`.** Seeds 0, 1 and 2.

1. *Warm*, as above.
2. *Reset.* `POST /reset_prefix_cache` to the victim's engine, which must answer `{"success":true}`. Then 10 s with no request.
3. *Probe*, as above.
4. Also reported: when the reset was sent, which probe was the first one routed to the victim, and the sequence number of the batch that carried `AllBlocksCleared`.

**A valid run.** A run that fails any of these is reported as failed, kept, and repeated with the next seed (3, then 4), at most twice per scenario.

- Both engine pods were created for this run (their UIDs differ from those before it), and their logs show `num_gpu_blocks_override=64`. No engine container restarted during the run.
- No prompt sent had a token count that is an exact multiple of 128.
- Warm: the first request of each prefix reused nothing (`cached_tokens` 0); each second request went to the same pod, matched, and scored 100. `cached_tokens` equal the counter deltas (as in section 4).
- The subscriber received every batch of both engines from sequence 0, with no gap, and every replay it asked for after the start, before a request, a reset or the end of the run, returned only the end marker.
- `H_P = E_P` on every successful request of the run, the fill's included (for a fill, `P` is the victim). A run in which they differ has a record that disagrees with the engine, and is investigated before anything is classified.
- The gateway:
  - logged `Subscribed` and `Replayed 0 event batches from seq 0` for both new engine pods before the warm phase;
  - logged no `Missed`, `Sequence gap`, `restarted; resetting` or reconnect line during the run, and no other `Replayed` line;
  - logged `tokenized using chat template` for every request it routed, with a token count equal to the request's `prompt_tokens`;
  - is the same pod from start to end, runs the pinned build (image ID `1e0e4450bb2a`), with the configuration above (section 5.8, R7).
- `evict-reset`: the reset answered `{"success":true}`.

A probe is unclassified, and the run stays valid, if it failed (section 5.8, R2), if it has no routing record, if the record lacks either pod, or if its prefix-cache score is N/A (section 5.8, R1).

**Reported per run.** One row per run, from a script: the victim and its warmed prefixes; the number of fill prompts and whether the stopping rule was met; per probe, its group, the routed pod, `G` and `H` of both pods, `E`, and lag; the counts of types 1 to 3 and of view errors per pod; for `evict-reset`, the three items above. Failed runs and why.

**Order.** The subscriber and its tests; the engine copy; the scenarios, with what the validity checks need that the harness does not record yet (the engine pods' UIDs before a run, the engines' start-up log line); smoke runs that check the subscriber against `E` (not results); the six runs; then the engines and the gateway put back as `cluster/vllm/up.sh` leaves them. The runs should take under an hour, an estimate; no GPU.

**Not covered.**

- A request routed while an eviction's batch is not yet published: the window of one engine step, which needs concurrent requests.
- Lost events: item 5 of section 5.9.
- Duplicate copies of a block. By reading, the gateway drops a prefix entry at the first copy's `BlockRemoved`, and a later block whose parent is the surviving copy is then skipped as an unknown parent (`removeBlocksFromContext`, `ProcessBlockStored`). That would be a view under-estimate. In this workload duplicates can arise only in a warm prompt's last block, filled by its question and output, which no probe shares. Not measured.
- GPU engines (P4), three or more pods, CPU offloading (other tiers).

**Rejected alternatives.**

- Sending the fill through the gateway: the gateway would place the prompts by its own choice, so the victim could not be filled on purpose, and the route would add entries that do not come from events.
- A small cache through `VLLM_CPU_KVCACHE_SPACE`: it takes whole GiB, and 1 GiB is 364 blocks. `--kv-cache-memory-bytes` would also work; the block override states the block count directly, and the engine logs it.
- A fixed number of fill prompts, chosen in smoke runs: the gateway's tie-break places the prefixes differently in every run, so a fixed count can stop on a prefix's boundary and leave no prefix partly evicted. The stopping rule reaches the intended state in every run.
- Classifying `evict-reset` by `G` against `E` alone: it would need a second definition for one scenario. Emptying the record at the harness's own reset keeps one definition.
- `h_Q` from engine block hashes computed by the harness. With vLLM's default `sha256` the hashes are the same in every process (`resolve_none_hash_seed`, `vllm/v1/core/kv_cache_utils.py`); the events carry their low 64 bits as integers (`maybe_convert_block_hash`, the same file). Computing them means copying vLLM's serialisation of a block, which can change between versions. Matching on the token IDs and parents that the events carry needs no hash.
- Taking "just before routing" from times: the engine's batch times and the gateway's log are on one node's clock, but a fill has no routing record and this machine's clock is up to 0.16 s off (section 5.8). Waiting for a quiet event stream before each request needs no clock.
- The subscriber as a pod in the cluster: it would ship harness code into the cluster. Through `port-forward` it stays in the package, with its tests, and a lost batch shows as a gap or in the final replay, either of which makes the run invalid.
- Probing each prefix before and after the fill: a probe stores its prefix again, so a prefix can be probed only once after the fill.

### 5.11 The cost of a wrong route: the protocol

Status: **confirmed on 2026-12-07:** P1 (a), P2 (a) with the per-request metrics of (c). Item 4 of the order in section 5.9; the measurement of section 5.4.

**What is measured.** On one vLLM engine, the time to first token (TTFT) of a request whose shared prefix the engine holds, against the same request when the engine holds none of it. That is what a request pays when the gateway sends it to a pod without its prefix instead of the pod with it: the prefix's prefill, on an otherwise idle engine. One engine at a time, no gateway, no tunnel.

**P1. The model.**

| Option | For | Against |
|---|---|---|
| (a) `Qwen/Qwen2.5-7B-Instruct` | A common size for a small GPU. Not gated on Hugging Face, Apache-2.0, 7.6 billion parameters, 15.2 GB of weights in bf16, a context of 32,768 tokens (read on huggingface.co on 2026-12-07). By estimate it fits an L4 with a KV cache of about 80,000 tokens | Its weights are downloaded once per GPU, unless kept in a Modal volume |
| (b) `HuggingFaceTB/SmolLM2-135M-Instruct`, the model of the laptop's runs | The same model as every other result | Far smaller than models served on these GPUs; by inference, its prefill is too cheap for the cost to describe a real deployment |
| (c) Both | The link to the laptop's model, and a realistic size | Twice the runs |

Recommendation: (a). The model is pinned to a Hugging Face commit (`--revision`), recorded with the image digest.

**P2. Where the time is taken.**

| Option | For | Against |
|---|---|---|
| (a) A client inside the engine's container, to `localhost:8000`, streaming | No network between client and engine | The API server's rendering and tokenization are in the time; by inference they grow with the prompt and are the same for cold and warm |
| (b) From the laptop through a tunnel | The same path as a remote client | By estimate, the internet's jitter (tens of milliseconds) is of the order of a warm TTFT |
| (c) Only vLLM's own measures: the `vllm:time_to_first_token_seconds` histogram, or per request with `--enable-per-request-metrics` (`time_to_first_token_ms` and `queue_time_ms` in each reply's usage) | The engine's own clock, from when it has the tokenized request | Leaves out the API server's rendering and tokenization, which a client does pay |

Recommendation: (a) as the result, with the per-request metrics of (c) recorded beside it, so each request's time splits into the API server's part, queueing and the engine's part.

**Requests.**

- For each prefix length L = 512, 1,024, 2,048, 4,096 and 8,192 tokens of system-prompt content, counted with the engine's `/tokenize`: a system prompt of L tokens and a short question. The chat template adds a few tokens around them; each request's `prompt_tokens` is recorded.
- Each request is streamed with `stream_options: {"include_usage": true}`, so that its last chunk carries `usage.prompt_tokens_details.cached_tokens` and the per-request metrics. `max_tokens` 16, temperature 0.
- A pair, for system prompt S_i and the questions Q_a and Q_b:
  1. *priming* (not timed): S_i with Q_a and the cache salt k_i;
  2. then, in a seed-shuffled order, *warm*: S_i with Q_b and the salt k_i; and *cold*: S_i with Q_b and a salt used for nothing else.
- vLLM's `cache_salt` enters the hash of a prompt's first block, and every later block's hash chains from it (`vllm/v1/core/kv_cache_utils.py`). So the cold request shares no block with anything the engine holds, while its tokens are the same as the warm request's.
- Per GPU and L: 5 untimed requests first, to warm the engine's code paths: one priming request, two hits of it and two misses. Then 30 pairs.
- One request at a time, 1 s apart. Before each timed request the engine reports `vllm:num_requests_running` and `vllm:num_requests_waiting` at 0.
- Seed 0.

**TTFT.** From sending the request to the first streamed chunk that carries a choice. vLLM sends that chunk with the first sampled token. The time of the first chunk with non-empty text is recorded too, and requests where the two differ are counted.

**Engine.** vLLM 0.34.0 (`vllm/vllm-openai:v0.34.0`) on Modal, in a function of its own, with no tunnel. Settings:

- `--max-model-len 10240`;
- `--enable-prompt-tokens-details` and `--enable-per-request-metrics`;
- KV-event publishing on, as for AIBrix's KV-event sync;
- prefix caching and chunked prefill at their defaults;
- *amended on 2026-12-08, after the first runs stopped at the preflight:* `VLLM_SERVER_DEV_MODE=1`, so that the effective settings are read from `/server_info` inside the container. No tunnel is opened.

Recorded from the engine:

- the KV block size B;
- the number of KV blocks;
- `max_num_batched_tokens`. By reading it defaults to 2,048 on both GPUs, so a prompt of 8,192 tokens is prefilled in four steps, and lengths just above a multiple of it take one more step (the run's prompts of 8,220 tokens would take five, by that arithmetic);
- the attention backend.

Also recorded: the container's 8 CPU cores and 32 GiB of memory, requested explicitly, and the GPU's name, driver, clocks, temperature and power from `nvidia-smi` before and after each length.

**GPUs.** One NVIDIA L4 (Modal `L4`), then one A100 80 GB (`A100-80GB`) (section 5.9, P4b). *As run:* the two ran at the same time, in separate containers that share only the volume of the weights. The weights are kept in a Modal volume, so the second GPU does not download them again.

**What is reported.** Per GPU and L, from a script, on the raw per-request records (kept):

- the median and the 10th and 90th percentile of cold and of warm TTFT, with numpy's default (linear) percentiles;
- the median of the 30 per-pair differences (cold minus warm), with a bootstrap 95% interval (10,000 resamples, seed 0);
- the ratio of the median cold to the median warm TTFT;
- the uncached tokens of each cold and warm request, and the prefill throughput they imply;
- the engine-side TTFT and queue time of the per-request metrics.

Two figures: TTFT against L, cold and warm, for both GPUs; and TTFT against pair index, which shows whether the warm-up was enough.

**A valid run.**

- Every request succeeded.
- Every cold request: `cached_tokens` 0.
- Every warm request: `cached_tokens` = floor(P / B) × B, where P is the number of leading tokens the priming and warm prompts have in common, from `/tokenize` with their messages. vLLM caps a hit at the prompt's length minus one, which P never reaches here.
- Before each timed request, no request was running or waiting on the engine. Over each length, `vllm:num_preemptions` did not rise.
- Over each length, `vllm:request_success_total` (summed over its labels) and the count of `vllm:time_to_first_token_seconds` rose by exactly the number of requests sent: 5 + 30 × 3.
- The GPU is the one named.
- *Amended on 2026-12-11, after the review of checkpoint 2:* every length of the run has its record of the engine counters. Before, the counter checks covered only the lengths that had a record, so a run whose counters failed to read after a length's last pair passed. The summary of section 5.21 also counts a run's `aborted` as a problem, as `harness.modal_ttft` does. Both stored runs pass: five records each, with 95 successes, 95 TTFT counts and no preemption at every length. They predate the preflight check that the engine's page has the running, waiting and preemption series (`d08050e`), and a missing series reads as 0 (`parse_prometheus`, `harness/cluster.py`), so their idle and no-preemption checks rest on series that the run files cannot show were present (`WORKLOG.md`, 2026-12-11).

**Expected, by inference.**

- Cold TTFT grows with L, about linearly with a growing attention term, and with steps where L crosses a multiple of `max_num_batched_tokens`.
- Warm TTFT grows only a little with L: the API server tokenizes the whole prompt and the engine hashes its blocks, but only the last block or so and the question are prefilled.
- By rough estimate: L4 warm at least about 50 ms and cold at L = 8,192 about 1.5 to 2.5 s; A100 80 GB warm about 10 to 15 ms.

**Not covered.**

- An engine under load: a wrong route there also waits behind other requests, and its prefill delays them. This is the idle case, a lower bound of what a wrong route costs in time.
- Other models, tensor parallelism, CPU offloading of the KV cache, a `max_num_batched_tokens` other than the default.
- The cost in GPU time and throughput: section 2 makes no throughput claim.

The warm case stands for any request whose prefix one pod holds, a later turn of a conversation included: by inference, the cost depends only on how many prefix tokens are not cached.

**Cost.** By estimate, under an hour of each GPU, with start-up and the weights' download. At Modal's prices of 2026-12-07 (L4 $0.74 per hour, A100 80 GB $2.69, CPU and memory about $0.45 per hour for 8 cores and 32 GiB), about $1.20 on the L4 and $3.20 on the A100 80 GB.

**Rejected alternatives.**

- Timing through the gateway on the laptop's cluster: the tunnel adds internet latency of the size of a warm TTFT (section 5.9, P4a).
- A cold prompt with new text instead of a new cache salt: the cold and warm prompts would differ in text and length. The salt keeps them token-identical.
- Resetting the engine's cache before each cold request: it needs development mode, fails while blocks are held, and would also wipe the primed prefixes. The salt needs none of that.
- Pinning `max_num_batched_tokens` to the longest prompt: it would remove the chunk steps, but the defaults are what a deployment runs.
- A single warm and cold request per length: one request's time varies; 30 pairs give a median and an interval.

### 5.12 Validation on GPU engines: the protocol

Status: **confirmed on 2026-12-08: V-A (a), V-B (b), V-C (a).** Item 8 of section 5.9, taken before item 5 (lost events).

**What it answers.** Whether the laptop's results hold when the engines are vLLM on GPUs, reached through the setup of the Modal spike (section 5.9, P4a). A result is either the same classification as on the laptop or a difference, reported with its runs. Nothing is tuned to make the two agree.

**What differs from the laptop, by reading.** vLLM 0.34.0, read in the package of `vllm/vllm-openai-cpu:v0.34.0-arm64`, which carries the same configuration and scheduler code as the CUDA image.

- *Async scheduling.*
  - The CPU platform turns it off (`vllm/platforms/cpu.py`, line 347). On CUDA it is on unless an option rules it out (`vllm/config/vllm.py`, from line 1610).
  - With it on, the scheduler plans step N+1 before it processes the output of step N. The KV events are taken when an output is processed (`update_from_output`, `vllm/v1/core/sched/scheduler.py`, line 2690).
  - Section 5.10 relied on the CPU order: a step's batch is handed to the publisher before that step's outputs. On a GPU, a batch could follow the reply.
  - Before each request, the subscriber's quiet wait and its replay check still capture such a batch. Gateway lag shows whether the gateway had it. This is the main thing the CPU runs could not test. *Run on 2026-12-08, not verified:* the runs did not read the engines' setting (`/server_info` was not read, and the engine log does not name it), so whether async scheduling was on is known by reading only. *Decided on 2026-12-08:* the lost-event session on GPU engines (section 5.13) reads it. *Decided on 2026-12-10:* that session is not run in this project, and the setting is not read. Whether async scheduling was on in the runs of 2026-12-08 stays known by reading only.
- *KV block size.* 64 tokens on the L4 (`WORKLOG.md`, 2026-12-07, spike), 128 on the CPU engines. The harness reads it from `vllm:cache_config_info`. Every rule that names 128 (sections 5.10 and 4) uses the engine's block size instead.
- *Attention kernels and CUDA graphs.* Not read. By inference they do not touch the prefix cache's bookkeeping, which is the block pool's.
- *The restart.* It is the stand-in's approximation (section 5.9, P4a; spike criterion 5).

**V-A. Which scenarios run now.** Lost events (item 5) are not built yet.

| Option | For | Against |
|---|---|---|
| (a) Restart, `evict` and `evict-reset` now. Lost events run on GPU engines in a second, short Modal session after item 5 is built | The GPU work that can run now is done now. Each scenario is checked on GPU | Two GPU sessions. The second one has its own setup, about half an hour, and its own cost, estimated at $1 to $2 |
| (b) The same three now. Lost events run on the laptop only | One GPU session | Lost events, the fault that finding 3 of section 5.9 points to, would not be checked on GPU engines. Narrower than section 2 |
| (c) Build item 5 first, then run all four on GPU together | One GPU session with every scenario | The GPU work waits for item 5, 1 to 1.5 days |

Recommendation: (a).

**V-B. The engines.**

| Option | For | Against |
|---|---|---|
| (a) As on the laptop: SmolLM2-135M-Instruct, `--block-size 128`, `--num-gpu-blocks-override=64` | Only the device differs | Not a GPU default. Whether the L4's attention backend accepts 128-token blocks for this model was not checked. Async scheduling is still on |
| (b) SmolLM2-135M-Instruct with the GPU's defaults (64-token blocks, async scheduling), `--num-gpu-blocks-override=128`: 8,192 tokens, as on the laptop | What a GPU deployment runs by default. The cache holds as many tokens as on the laptop. A restart takes the time of a small model | The block size differs from the laptop's, so per-block counts are not comparable one for one. The classification is |
| (c) Qwen2.5-7B-Instruct with the GPU's defaults, as in section 5.11 | A model of a size that is deployed | Each restart reloads 15 GB of weights, minutes per run. Its tokenizer differs, so the prompts change. The question is about the gateway's bookkeeping, which the model's size does not enter |

Recommendation: (b).

**V-C. The cache reset on a public tunnel.**

- `evict-reset` needs `POST /reset_prefix_cache`, which vLLM serves only with `VLLM_SERVER_DEV_MODE=1`.
- Development mode also serves sleep, server info and a collective RPC router that calls methods on the engine's workers (`register_vllm_dev_api_routers`, `vllm/entrypoints/serve/__init__.py`), and the RL routers (`vllm/entrypoints/launchers/api_server/routers.py`, line 46).
- On the laptop these stay inside the cluster. On Modal, port 8000 is a public, unencrypted tunnel.

| Option | For | Against |
|---|---|---|
| (a) vLLM listens on 127.0.0.1:8001. A small proxy in the same container listens on 8000 and forwards only the paths the gateway and the harness use: `/health`, `/metrics`, `/v1/models`, `/v1/chat/completions` and `/tokenize`. It answers 403 to anything else. The reset is a command through the `modal.Dict`, which the container sends to localhost | Nothing of development mode is reachable from outside | A hop for HTTP that no deployment has. It carries no events: the ZMQ ports stay direct. Some code, with its tests |
| (b) Development mode on the public tunnel while the runs last | No new code | For about two hours, anyone who finds the host and port can call the RPC router |
| (c) `evict-reset` is not run on GPU | No exposure, no code | The reset gap, the finding to be filed after #2287, is not checked on GPU engines |

Recommendation: (a).

**Setup.**

- *Engines.*
  - Two engines on Modal, one per L4 (P4b). Image `vllm/vllm-openai:v0.34.0`, pinned by its digest as in section 5.11.
  - Model `HuggingFaceTB/SmolLM2-135M-Instruct` at a revision pinned in the code, served as `smollm2-135m`. Maximum model length 2048.
  - `--enable-prompt-tokens-details`, the KV-event configuration of the spike, and `--num-gpu-blocks-override=128`.
  - `harness/modal_engines.py` gains the proxy (V-C) and a `reset` command. `kill` and `stop` stay as they are.
- *Cluster.*
  - The stand-in pods of the spike. The local CPU engines are scaled to 0 for the runs and back after them.
  - The gateway runs `cluster/aibrix-kvsync-blend-v5` at the pin `1d3b1b00`, with the image ID check of section 5.10.
- *Before each run.* Both stand-in pods are deleted. Both engines get `kill`, which restarts vLLM with an empty cache and a publisher that starts again at sequence 0. Once both answer `/health` through their tunnels, the stand-ins are created again. The run starts when both are Ready and the gateway has logged `Subscribed` and `Replayed 0 event batches from seq 0` for both. This replaces "both engine pods recreated" of sections 5.7 and 5.10: the stand-ins are new pods with new UIDs, and the engines' caches are empty.
- *Amended on 2026-12-11, after the review of checkpoint 2:* as built, the wait before a run (`wait_subscribed`, `harness/modal_validate.py`) accepts `Replayed N event batches from seq 0` for any N, not only 0. The restart runs do not keep these lines. The `evict` and `evict-reset` runs check for `Replayed 0` before their warm phase (`harness.evictcheck`), and each of their six gateway logs holds `Replayed 0 event batches from seq 0` twice, once per pod; each of the three restart runs logged `Replayed 0 event batches from seq 0` after its restart. Every value recorded is 0.

**Scenario `restart`.** Seeds 0, 1 and 2.

- It is the sequential scenario of section 5.7, V1, with the fault replaced by `kill` of vLLM's process group on the engine behind the pod that served prefix 0.
- What is compared is unchanged: `G` against `E` (types 1 and 2), what counts as stale, the stale scores, and the log pattern of arm `H` (sections 5.7 and 5.8).
- Changes:
  - *The fault check.* The faulted stand-in's `restartCount` rose by exactly one, with the same UID and IP. Its engine's record shows one `killed` and no exit it was not told of. The other stand-in and its engine did not restart.
  - *The restart boundary.* `startedAt` of the stand-in's restarted container. *As run:* one second after it, because the stand-in's container is named `vllm` and `harness/verify.py` applies section 5.8's R3 to that name. The "after" phase starts once that container has started and the pod is Ready.
- Expected, as in arm `H`: `Unsubscribed` when the update with the new `restartCount` arrives; `Subscribed` and `Replayed N event batches from seq 0` once the pod is Ready; no stale request.
- The laptop's runs to compare with are arm `H` of section 5.7, V1, at `c0aa8a82`. That is `1ec8682d` plus the fix. Between it and the pin, the KV-event code changed only by the fix as merged (section 5.9, P1 (b)).

**Scenarios `evict` and `evict-reset`.** Seeds 0, 1 and 2 each. As in section 5.10, with these changes:

- The engines are as above: 128 blocks of 64 tokens. The validity check "logs show `num_gpu_blocks_override=64`" becomes: `vllm:cache_config_info` gives `num_gpu_blocks` 128 and `block_size` 64.
- The fill's stopping rule and its cap of 40 prompts stay. The estimate of how many fill prompts it takes is not carried over.
- The reset is the `reset` command. The reply the container gets from vLLM must be `{"success":true}`, and it is recorded.
- The subscriber connects through `kubectl port-forward` to ports 5557 and 5558 of the stand-in pods, and so through socat and the tunnels. The run is valid only if it received every batch from sequence 0 with no gap, and every replay it asked for returned only the end marker, as before.
- "No engine container restarted" becomes: neither stand-in restarted, and neither engine's record shows a restart during the run.
- The laptop's runs to compare with are those of `WORKLOG.md`, 2026-12-07, "Eviction results", at the same pin.

**What counts as validated.** For each scenario, a table from a script sets the GPU runs' counts next to the laptop's runs, by scenario. What the laptop showed:

- `restart` (arm `H`): no stale request, and the `H` log pattern.
- `evict`: no divergence of any type and no lag in 24 probes.
- `evict-reset`: exactly one over-estimate per run, on the first probe routed to the reset pod, corrected by that probe's `AllBlocksCleared`.

A valid GPU run that classifies differently is reported as a difference and looked into before anything is concluded from it. A run that fails a validity check is a failed run, repeated with seed 3, then 4, at most twice per scenario, as before.

**Does the GPU limit the runs (P4b).** In the smoke run, the harness records for each request the engine's time (`--enable-per-request-metrics`, as in section 5.11) and the request's whole time at the harness. If the engine's share is under half, the GPU is not what limits the runs, and they stay on L4.

**Cost and time.**

- Smoke runs, the nine runs, and up to six repeats. Estimated at 2 to 3 hours with both containers up, which is about $2.6 to $3.9 at the spike's rate of $0.97 for 45 minutes. An estimate.
- Containers are started only for a session of runs and stopped at its end, as in the spike. The function's timeout bounds them.

**Not covered.**

- Lost events: V-A.
- An engine container restarting in its pod, as on the laptop. That waits for a GPU machine (section 5.9, P4a).
- The concurrent scenarios (`burst`, `stream`, `idle`, `load`). What they measure is a window in time, and timings through the tunnels are not usable (section 5.9, P4a).
- Three or more engines.

**Order.**

1. The engine container's proxy and `reset` command, with tests.
2. In the harness: engines on Modal behind the scenarios, that is, the restart by `kill`, the reset by command, and the stand-ins' life cycle per run.
3. A smoke run, which is not a result, including the timing above.
4. A fresh-context review.
5. The nine runs, after an explicit go-ahead.
6. The comparison table script.
7. The cluster put back as `cluster/vllm/up.sh` leaves it, and the containers stopped.

**Rejected alternatives.** Each is in the tables above. Also rejected: running the GPU validation through the gateway with timings. As in section 5.9, the path crosses the internet.

### 5.13 Lost events: the protocol

Status: **confirmed on 2026-12-08: L-A (a).** Item 5 of section 5.9 (P2 (a)). Four amendments, A1 to A4, came out of the review of the code on 2026-12-08, and were confirmed the same day. They are marked "Amended" below.

**What was read and checked first.** AIBrix at the pin `1d3b1b00`; vLLM 0.34.0, from the package in `vllm/vllm-openai-cpu:v0.34.0-arm64`.

- *How the gateway subscribes.*
  - One SUB socket per engine pod, connected to `<pod IP>:5557`, and one DEALER socket to 5558 for replays (`Connect`, `pkg/cache/kvcache/zmq_client.go`). The settings are the defaults of `DefaultZMQClientConfig` (`pkg/cache/kvcache/types.go`): poll timeout 100 ms, replay timeout 5 s, reconnect delay 1 s.
  - The Go client recreates its sockets only when polling or receiving fails (`consumeEventsWithReconnect`). A lost TCP connection does not make polling fail: libzmq reconnects underneath, by itself (section 4).
- *What a gap does* (`applyEventBatch`, `recoverStalledGap`).
  - A live batch whose sequence is beyond the last one seen logs `Missed N events`. It is held, and the missing batches are asked for from the engine's replay socket.
  - If the replay supplies them, the held batches are applied and the view is whole again.
  - If the replay fails or leaves the gap open, the gateway logs `Sequence gap … could not be replayed`, clears the pod's cached view, and goes on from the oldest held batch.
  - A gap is noticed only when a later live batch arrives. An engine that publishes nothing after the loss leaves the gap unnoticed.
- *The engine's buffer.* vLLM keeps the last 10,000 batches for replay (`buffer_steps`, `vllm/config/kv_events.py`). A run publishes far fewer.
- *Heartbeats.*
  - Neither end sets ZMQ heartbeats (`ZMQ_HEARTBEAT_*`) or TCP keepalive. Searched for in `pkg/cache/kvcache` (none) and in `vllm/distributed/kv_events.py` (only the high-water marks and IPv6).
  - The SUB socket sends nothing after its subscription, and it sets no TCP keepalive. So, by reading, a gateway whose connection is dropped at the engine's end without a packet reaching the gateway keeps a dead connection and never reconnects. libzmq's own behaviour here was not checked against its source.
- *Cutting the connection on the cluster.* Checked on 2026-12-08.
  - The kind node has `nsenter` and `iptables` (v1.8.9, nf_tables). From the node, `crictl inspectp` gives an engine pod's sandbox PID, and `nsenter -n -t <PID>` enters the pod's network namespace. There `iptables -S` lists no rules, and `ss -tn` shows the gateway's two connections, to 5557 and 5558, from the gateway pod's IP.
  - The node's kernel (`7.0.14-linuxkit`) has `REJECT` (`CONFIG_IP_NF_TARGET_REJECT=y`). It lacks `CONFIG_INET_DIAG_DESTROY`, so `ss -K` cannot close an established connection.
  - The harness's subscriber reaches the engine through `kubectl port-forward`. The port-forward connects inside the pod's namespace from 127.0.0.1, so rules that match the gateway pod's IP leave it alone. To confirm in the smoke runs.

**How the blackout is made.** All rules go into the victim engine pod's network namespace and match only the gateway pod's IP.

- *Reset* (scenarios `blackout-idle`, `blackout-reveal`, `blackout-noreplay`).
  - The rule: `iptables -I INPUT -p tcp -s <gateway IP> --dport 5557 -j REJECT --reject-with tcp-reset`.
  - Expected by reading:
    1. The engine's next batch still goes out on the open connection.
    2. The gateway's acknowledgement of it meets the rule, which answers with a reset. The gateway's connection is closed.
    3. Whether the gateway reads that batch before the reset arrives is a race. The gateway's log shows which way it went.
    4. Each reconnection attempt is refused while the rule stays.
    5. On the engine's side, the old connection gets no answer and keeps the later batches queued until it fails. They do not reach the gateway.
    6. When the rule is removed, libzmq connects again. The new connection carries only batches published after it.
- *Half-open* (scenario `halfopen`, L-A).
  - The rule: `iptables -I OUTPUT -p tcp -d <gateway IP> --sport 5557 -j REJECT --reject-with tcp-reset`.
  - The engine's next send to the gateway is answered with a reset inside the engine's own namespace, so the publisher drops the subscriber. No packet reaches the gateway.
  - By the reading above, the gateway keeps the dead connection after the rule is removed and receives nothing more from that engine.
- After each run, every rule this run added is removed, and `iptables -S` must list none. This also happens when the run fails.

**Engines, gateway, subscriber.** As in section 5.10: `cluster/vllm-evict` (64 blocks of 128 tokens, development mode), `cluster/aibrix-kvsync-blend-v5`, and the subscriber with its quiet wait and replay check before every request. Both engine pods are recreated at the start of every run.

**Scenarios.** Seeds 0, 1 and 2 each. Each starts like `evict` (section 5.10):

1. *Warm.* K = 8 salted prefixes, each twice through the gateway. The victim is the pod that holds the most.
2. *Blackout.* The rules go in. Then the fill of section 5.10 is sent straight to the victim, one prompt at a time, until its stopping rule holds or 40 prompts have been sent. Its batches carry new blocks (`BlockStored`) and evictions (`BlockRemoved`) that the gateway should lose.
3. *Lift.* The rule on 5557 is removed.
   - Reset scenarios: the harness waits, for at most 30 s, until the gateway has a connection to the victim's 5557 again.
     - *Amended on 2026-12-11, after the review of checkpoint 2:* the wait records `reconnect_s`, the time from after the rule's deletion and the listing of the rules that follows it (`delete_rule`, `harness/blackout.py`) to the first poll that sees an open connection (`wait_connection`, `harness/lost.py`). The polls are 0.5 s apart, so the value bounds the reconnect from above at that resolution; it is not a reconnect time. In the nine reset runs it was 0.04 to 0.62 s, and the connection was on a new local port each time; the lost-event summary reports this as 9 of 9 runs open again by the second poll. In `halfopen` the same wait records 0.04 to 0.05 s for the connection from before the blackout, on the same local port: that is no reconnect.
   - `halfopen`: the harness waits 30 s and records what it sees.
   - *Amended (A1).* The connection is read with `ss` in the gateway pod's namespace, not the victim's.
     - In the reset scenarios, the engine keeps its end of the dead connection while it retransmits, so the engine's side would show it open.
     - In `halfopen`, the engine's side shows the half-open state: its end is gone while the gateway's stays.
     - Both sides are recorded at each step (before the blackout, at the end of the fill, after the lift). The checks read the gateway's side.
     - The gateway's sockets are IPv6 with IPv4-mapped addresses, which the parsing allows for.

Then, by scenario:

| Scenario | After the lift | Expected by reading |
|---|---|---|
| `blackout-idle` | 10 s with no request, then the probes of section 5.10 | The gateway does not know of the gap. Its view of the victim misses the fill's stores and evictions: over-estimates on prefixes the fill evicted. The first probe routed to the victim publishes a batch that reveals the gap; the replay repairs it, and later probes match. So over-estimates on the victim until its first routed probe has been served, and no more after it. That is the shape of the reset gap |
| `blackout-reveal` | One new prompt straight to the victim (the reveal), then 10 s with no request (*Amended, A2*), then the probes | The reveal's batch reveals the gap, the replay repairs it, and the probes match. This is the control: it shows the replay path works |
| `blackout-noreplay` | As `blackout-reveal`, with a second rule added at the blackout that rejects the gateway's connections to 5558 too. It stays until the probes end | The reveal's batch reveals the gap. The replay fails within its 5 s timeout, and the gateway clears the victim's view. Probes: under-estimates on prefixes the victim still holds, no over-estimates |
| `halfopen` (L-A) | As `blackout-reveal` | The gateway receives neither the reveal's batch nor any later one from the victim, so no gap is ever noticed. Over-estimates on evicted prefixes, and under-estimates on prefixes the probes store on the victim afterwards. The view stays wrong until the pod is unsubscribed, or until its entries expire 20 minutes after their last write (section 4) |

**What is compared.** For each probe, as in section 5.10:

- types 1 and 2 (`G_P` against `E_P`);
- view errors on both pods (`G_Q` against `H_Q`);
- type 3, a mis-route (`H_Q > H_P`).

The probes are grouped by how much of their shared blocks the victim held.

*Amended (A2).* The 10 s wait after the reveal holds in every scenario with a reveal. In `blackout-noreplay` the failed replay takes the replay timeout, 5 s, before the gateway clears the view. Without the wait, the first probe could be routed while the gap was still open.

**What the gateway received.** In place of section 5.10's gateway lag, which assumes no loss, each run reports from the gateway's log and the subscriber's record:

- the victim's batches the subscriber received, by sequence number;
- which of them the gateway logged as processed live, and which it received through a replay (`Replayed N event batches from seq S`);
- the batches it never received;
- every `Missed`, `Sequence gap`, `could not be replayed`, `restarted; resetting`, `Attempting to reconnect` and `Replay … failed` line, with the probe it came before.

The table gives the counts per probe: the batches lost so far, and whether a gap was open when the probe was routed.

*Amended (A3).* The two are reported apart:

- *Lost so far*: batches the engine had sent before the probe that the gateway had not received by its routing line. After a cleared view these stay lost, so this count can be non-zero while the view is merely empty.
- *A gap open*: a `Missed` line for the victim before the routing line, with no `Replayed` line and no clear of the view in between.

**A valid run.** Section 5.10's conditions, except those that rule out loss, and with checks of the blackout itself. Changed:

- The gateway may log the lines listed above, but only for the victim. For the other pod none of them may appear.
- The rules:
  - Each rule was listed by `iptables -S` after it was added, and none was listed after the run.
  - The gateway's connection to 5557 changed as the scenario expects. Reset scenarios: closed during the blackout, back after the lift. `halfopen`: what is seen is recorded, not required.
- The subscriber:
  - It received every batch of both engines with no gap, and its replay checks fetched nothing.
  - So it was not cut off, and `H` stays the engine's own record.
  - `H_P = E_P` on every successful request.
- The fill: at least one of its batches was sent while the rule held, and at least one carried a `BlockRemoved`. Otherwise the run lost nothing that matters, and is reported as such.
- *Amended (A4).* `blackout-reveal` and `blackout-noreplay`: at least one batch of the reveal reached the gateway live.
  - The gateway's connection can be open before its subscription has reached the engine. A reveal published in that moment would be lost too, and the run would in effect be `blackout-idle`.
  - In `halfopen` the reveal is expected not to arrive, so this condition does not apply; what arrived is reported.
- The rest of section 5.10 holds: recreated pods, the override line, the warm checks, no prompt whose length is a multiple of 128, the tokenizer counts, the gateway's build and configuration.

A run that fails is kept, and the scenario is repeated with seed 3, then 4, at most twice per scenario.

**Reported per run.** One row per run, from a script:

- the victim and its prefixes, and the number of fill prompts;
- the batches lost, and whether the race of step 3 delivered the first one;
- per probe: its group, the routed pod, `G` and `H` of both pods, `E`, and the gap state;
- the counts of types 1 to 3 and of view errors per pod;
- the gateway's lines above;
- failed runs and why.

**L-A. The half-open scenario.**

| Option | For | Against |
|---|---|---|
| (a) Run `halfopen` too | It tests the one case that reading cannot settle: a connection that ends at the engine's side without the gateway hearing of it. If the gateway never notices, the wrong view lasts with no later batch to correct it, the case finding 3 of section 5.9 points to. If the run confirms it, that is the strongest candidate for an issue in this project | Wider than section 5.9 planned. The rule constructs the half-open state; how often it happens in a real cluster (a reset that does not reach the gateway) is not known, and an issue would have to say so. About half a day more, with three more runs |
| (b) The three reset scenarios only | As planned | The case that reading points to as a lasting divergence stays unchecked |

Recommendation: (a).

**On GPU engines** (section 5.12, V-A (a)). The same scenarios, in a second, short Modal session after these runs. There the rules go into the stand-in pod's namespace, in front of socat. Its own protocol details, such as whether socat closes the tunnel when the gateway's connection is reset, are checked in that session's smoke run, and the run needs its own go-ahead. *Decided on 2026-12-08:* still to run; the session also reads each engine's async-scheduling setting from `/server_info` (section 5.12). *Decided on 2026-12-10:* deferred, to be done later. The scenarios cannot run against the Modal engines as the code stands; what is missing, the session's protocol details as proposed (not confirmed), and the comparison with a rented GPU machine are in `WORKLOG.md` (2026-12-10). *Decided on 2026-12-10, later the same day:* not done in this project, and neither is the reading of the async-scheduling setting. The validation against real engines on GPUs is the session of 2026-12-08 (restart, `evict`, `evict-reset`; section 5.12). The lost-event results are those of the CPU engines on the local cluster, and every number from them is stated with that hardware.

**Order.**

1. The blackout tools (`nsenter` and `iptables` on the node, `ss` checks), with tests of the pure parts.
2. The scenarios in the harness, with the report of what the gateway received.
3. Smoke runs, which are not results. They check that the port-forward is untouched, that the reset closes the gateway's connection, that libzmq reconnects after the lift, and the race of step 3.
4. A fresh-context review.
5. The runs, after an explicit go-ahead: 3 scenarios, or 4 with L-A, times 3 seeds. About 3 minutes each, an estimate; no GPU.

**Not covered.**

- A blackout during concurrent requests.
- Losses of single batches: only whole stretches of time, as section 5.9, P2 (a) says.
- Duplicated or reordered batches: upstream's unit tests cover them (section 5.9, finding 3).
- A blackout on the replay socket alone.
- How often half-open connections happen in real clusters.

**Rejected alternatives.**

- `DROP` instead of `REJECT`. TCP retransmits after the rule is removed, so nothing is lost (section 4, E2).
- `ss -K` to close the established connection. The node's kernel lacks the option it needs (above).
- Rules in the gateway pod's namespace. They would touch its connections to every engine unless each rule names the engine's IP. The engine's namespace touches only the victim, and the rules there match only the gateway's IP.
- Restarting or deleting the gateway pod to lose batches. A new gateway subscribes again and replays from sequence 0, so it loses nothing the replay buffer holds.
- The relay of section 5.9, P2 (b). It stays the fallback, if a blackout shows something it cannot explain.

### 5.14 The half-open subscription: a partition as the trigger

Status: **confirmed on 2026-12-08: P-A (a), P-B (a). Run on 2026-12-08:** the half-open state arose in 3 of 3 `partition` runs and in the run at the default `tcp_retries2`; 3 of 3 controls recovered (`WORKLOG.md`). The reproduction of section 7 makes the half-open state with a `REJECT` rule that resets the engine's end inside its own namespace. That is a construction: an issue would be asked how the state arises in a real cluster. This section proposes a trigger that a real cluster has: a network partition between the gateway and an engine that lasts longer than the engine's TCP retransmission timeout, while the engine publishes.

**What was read and checked first.** Linux `v7.0` source, against the node's kernel `7.0.14-linuxkit`.

- *When TCP gives up.* An established connection whose retransmissions stay unacknowledged is closed when `retransmits_timed_out` says so (`tcp_write_timeout`, `net/ipv4/tcp_timer.c`). The limit is `tcp_retries2`, turned into a time by `tcp_model_timeout`: N retransmissions from an initial RTO of `TCP_RTO_MIN` (200 ms), doubling up to the socket's maximum RTO (`tcp_rto_max`, from the per-namespace `tcp_rto_max_ms`, 120 s by default). The default, 15 (`TCP_RETR2`, `include/net/tcp.h`), gives 924.6 s as a lower bound; TCP times out at the first RTO beyond it (`Documentation/networking/ip-sysctl.rst`). A socket option `TCP_USER_TIMEOUT` would override it; vLLM's publisher sets no such option (section 5.13).
- *What giving up sends.* `tcp_write_err` calls `tcp_done_with_error` (`net/ipv4/tcp_input.c`), which purges the write queue and moves the socket to `CLOSE`. No reset is sent; during a partition none would arrive anyway.
- *Per pod.* `tcp_retries2` is in `ipv4_net_table` (`net/ipv4/sysctl_net_ipv4.c`), so each network namespace has its own value, and the timer reads it from the socket's namespace when it fires. It can be lowered in the engine pod's namespace alone. On the node it is 15.
- *What the gateway sees.* By section 5.13: the SUB socket sends nothing, and neither end sets heartbeats or keepalive. So after the engine's end closes, nothing tells the gateway's end, and the state is the one the `REJECT` rule made.

**Steps** (new modes of `repro/halfopen-subscriber/repro.sh`; steps 1, 3 and 4 and the checks of the existing modes stay as they are):

1. As now: KV-event sync works, A scores 100.
2. Set A's `tcp_retries2` (below). Then partition: `DROP` every packet between the gateway pod's IP and A, in both directions, in A's namespace (`INPUT -s <gateway>` and `OUTPUT -d <gateway>`). Send prompt 2 straight to A, so its engine publishes while the partition holds. Hold the partition for `HOLD_S`, then record each end's connections to 5557 and remove both rules.
3. Wait until the gateway logs a processed batch from A, at most 90 s.
4. Steps 3 and 4 of the existing script.

Afterwards `tcp_retries2` is set back to the value it had, whatever happens.

The two modes differ only in `tcp_retries2`; the partition, its length and the requests are the same:

- `partition`: `tcp_retries2` 5, `HOLD_S` 60. By `tcp_model_timeout`, the lower bound is 12.6 s after the first unacknowledged send: with the RTO at its 200 ms minimum the retransmissions go at 0.2, 0.6, 1.4, 3.0, 6.2 and 12.6 s, and the expiry at 12.6 s closes the connection. A larger RTO moves it later.
  - *Amended after the runs, on 2026-12-08:* the text confirmed before them said that the engine's end closes "between about 13 and 26 s into the partition". The expiry at 12.6 s itself closes it, so the 26 s was wrong. No check of the runs used either figure.
- `partition-control`: `tcp_retries2` left at 15, `HOLD_S` 60. The engine keeps retransmitting. Its next retransmission after the lift comes, by the same arithmetic, about 102 s into the partition, so about 42 s after the lift; step 3 waits for it.

**What counts**, per run.

- *Inconclusive* if any check of the existing script fails, and:
  - `partition`: A's end still has the connection when the partition is lifted;
  - `partition-control`: A's end has lost the connection when the partition is lifted, or no batch from A is processed in step 3's 90 s.
- *Reproduced* (`partition`): A's end has no connection at the lift; the gateway's end keeps the same local port to the end; A scores 0 in steps 3 and 4, while its engine holds the prompts; the gateway processes no batch from A after the partition began and logs no `Missed` or reconnect line for A.
- *Recovered* (`partition-control`): A scores 100 in steps 3 and 4.

**Runs.** Smoke runs first, one of each mode; they are not results and check the timing above. Then 3 of each mode, alternated, with the gateway restarted before each run, as before. About 6 minutes a run; no GPU.

**P-A. How the engine is made to give up.**

| Option | For | Against |
|---|---|---|
| (a) `tcp_retries2` 5 for the 3 + 3 runs, then one more `partition` run at the default 15, the partition held until A's end closes (at most 20 minutes) | The paired runs are quick and differ in one value. The extra run shows the state arises with no tuning at all, from a partition of about 16 minutes, which answers "you lowered a sysctl" | About 25 more minutes. One run at the default, not three |
| (b) `tcp_retries2` 5 only | Quickest | An issue has to say the timeout was lowered; the default case stays an argument from the kernel source |
| (c) The default 15 only, for all runs | No tuning anywhere | Each `partition` run holds the partition for about 16 minutes and the control must then be redesigned: about 2 hours |

Recommendation: (a).

**P-B. What the partition cuts.**

| Option | For | Against |
|---|---|---|
| (a) All traffic between the gateway pod and A | What a real partition does. The control has the same partition, so any effect on the gateway's other traffic to A (metrics, for instance) shows in both modes | The gateway's HTTP traffic to A also stalls for a minute; if that changes routing, the control shows it but the cause takes reading |
| (b) Port 5557 only | Touches nothing but the subscription | Less like a real partition: an issue would have to explain why only one port fails |

Recommendation: (a).

**Not covered.**

- Partitions between nodes: the kind cluster has one node, so the partition is made between two pods' namespaces on it.
- The gateway giving up first: it sends nothing, so its TCP has nothing to retransmit and never times out.
- How often partitions longer than the engine's timeout happen in real clusters.

**Rejected alternatives.**

- `DROP` without lowering `tcp_retries2` and a short partition: TCP delivers after the lift and nothing is lost (section 4, E2). That is the control.
- Killing the engine's process: the kernel closes its sockets and sends a reset or FIN, which reaches the gateway, and the restart path is a different defect (#3728).

### 5.15 Routing cost against fleet size: the protocol

Status: **confirmed on 2026-12-08: F-A (a), F-B (b), F-C (a); amendment B1. Run on 2026-12-08** (`results/fleet-bench/`, `WORKLOG.md`). Item 6 of section 5.9, P3 (a): upstream's in-process benchmarks at the pin, `-count=10`, `benchstat`, and the cost plotted against fleet size by a script here.

**What was read first.** AIBrix at the pin `1d3b1b00`.

- *`pkg/plugins/gateway/algorithms/fleet_routing_benchmark_test.go`.*
  - Each iteration runs the part of the gateway's `selectTargetPod` that follows the cheap pod filters: the load-imbalance gate, the shuffle, the router's selection (with the load-balance auto-blend) and `Route`.
  - The pods are synthetic: a cache built in memory (`cache.NewWithPodsMetricsForTest`), with spread metrics so that scores do not tie, and 64 rotating prompts of about 2,800 characters.
  - No network, no Redis, no ext_proc, no tokenizer service.
  - `BenchmarkFleetRouting_Full` scores every ready pod: least-request, load-balance and prefix-cache at N = 50, 500 and 2,000.
  - `BenchmarkCandidateSelection_ByK` runs the candidate stage at K = 16, 32 and 64, and the full path, at N = 300, 500 and 2,000, for least-request and prefix-cache.
    - Its `e2e` case (`routeFleetCandidatesOnce`) includes choosing the candidates and then the gate, the shuffle and `Route` over them.
    - It fails when N < K, because the stage then returns fewer than K pods.
- *The shipped default.* `AIBRIX_ROUTING_CANDIDATE_K` defaults to 64 (`defaultRoutingCandidateK`, `algorithms/candidates.go:50`; `ENV_VARS.md`). Models with 64 or fewer routable pods bypass the stage. So the default path is the full path up to 64 pods and the `e2e` K=64 path above.
- *`prefixcache/seeded_match_benchmark_test.go`, `BenchmarkPrefixCandidateScores`.* The prefix-cache scorer alone, with KV-event sync off (the gateway's own prefix table) and on (the sync index), at N = 50, 500 and 2,000.
  - 16 pods are seeded with one prompt; tokens are cached, so tokenization is not timed.
  - Three modes: `estimate`, `estimate-and-score` (32 candidates), and `full-score`.
  - It needs N ≥ 32.
- *`candidatesim/RESULTS.md`* has upstream's own `ByK` numbers: `darwin/arm64`, the median of 3, `-benchtime=500ms`. They serve as a sanity check of this run's shape at 300, 500 and 2,000, not as a result.
- *Go version.* `go.mod` says `go 1.22.5` and `toolchain go1.22.6`. The gateway image is built with `golang:1.22` (`build/container/Dockerfile.gateway`). The laptop has `go1.27.4`.

**Method.**

1. A script here exports the pin with `git -C ../aibrix archive 1d3b1b00` into a temporary directory. The fork's checkout is not touched.
2. Under F-B (b) below, it applies a patch, kept here, that changes only the size lists.
3. It runs `go test -run='^$' -bench=<the benchmarks of F-A> -benchmem` in 10 rounds of `-count=1`, so that every case is spread over the whole run and drift from heat or background load is shared out. Under (a) of F-A, the selection is `^BenchmarkFleetRouting_Full$`, `^BenchmarkCandidateSelection_ByK$/^e2e$/^K=64$`, and `^BenchmarkPrefixCandidateScores$`.
4. Default `-benchtime` (1 s) and default `GOMAXPROCS` (10 on this machine). The benchmarks route on one goroutine.
5. The raw output of every round goes into one file, `raw.txt`. A second file, `meta.txt`, holds the commit, the Go version, the machine (`sysctl machdep.cpu.brand_string hw.ncpu hw.memsize`), the OS, the environment, and before each round the time, the power source (`pmset -g batt`), the thermal state and the load average. They are kept apart because `benchstat` reads `key: value` lines as configuration, and per-round lines would split its results by round.
   - `AIBRIX_*` variables are unset, so that upstream's defaults are measured; their names are recorded. The settings the test binaries log at start-up in round 1 are kept in `startup-log.txt`.
6. `benchstat` reads that file and writes the medians with 95 % confidence intervals, n = 10.
7. A script here makes the table and the figure from `benchstat`'s CSV:
   - time per routing decision against N, log-log;
   - the full path for each strategy, and the default path (full up to 64, `e2e` K=64 above);
   - allocations per decision in the table.
8. The machine:
   - plugged in, so the script stops if `pmset` reports battery power;
   - the kind cluster stopped (`docker stop aibrix-rf-control-plane`), and started again afterwards;
   - other applications closed. That one is not checked; the load average is recorded.
9. The raw file and the `benchstat` output are committed under `results/fleet-bench/`, so that the table and the figure can be made again from them.

**What is reported.**

- For each benchmark case: time, bytes and allocations per operation, as `benchstat`'s median ± its interval, n = 10, all in `benchstat.txt`.
- `table.md`: for the routing step, time, KiB and allocations per decision and the ratio of time to the smallest N of each series; for the prefix-cache scorer, time per call.
- The figure.
- The ± is `benchstat`'s: the larger one-sided width of the 95 % confidence interval of the median, in % of the median, rounded to a whole percent.
- No end-to-end latency: these are in-process costs of the routing step only.
- Nothing is called a defect or an optimisation here; item 9's profiles are the place for that.

**F-A. Which benchmarks.**

| Option | For | Against |
|---|---|---|
| (a) `FleetRouting_Full` (3 strategies), `ByK` restricted to `e2e/K=64` (the shipped default), and `PrefixCandidateScores` (KV-event sync off and on) | The full path, the path the gateway takes by default, and the only benchmark with the sync index. About 30 minutes | The other K values and the shuffle variants are left out |
| (b) Every benchmark in the two files that varies N, the shuffle variants and K=16 and 32 included | Everything upstream measures | About twice as long. Most of the extra cases are upstream's history (`crypto/rand` shuffle) or K values that are not shipped |

Recommendation: (a).

**F-B. Fleet sizes.**

| Option | For | Against |
|---|---|---|
| (a) Upstream's sizes as written: 50, 500, 2,000; 300, 500, 2,000 for `ByK` | No change to upstream's code | Three points per curve, and two sets of sizes. The step at 64, where the default path changes, and the `8K ≥ N` scout threshold at 512 fall between points |
| (b) A patch that changes only the size lists, to powers of two: 16 to 4,096 for `FleetRouting_Full`, 128 to 4,096 for `ByK` (it needs N > K), 32 to 4,096 for `PrefixCandidateScores` (it needs N ≥ 32) | A curve with 9 points (8 for `PrefixCandidateScores`, 6 for `ByK`). It shows the change of path at 64 and the threshold at 512, and goes past upstream's largest size | A change to upstream's benchmark file, kept here as a patch and named in the post. About 1.5 times as long as (a) |

Recommendation: (b).

**F-C. Go toolchain.**

| Option | For | Against |
|---|---|---|
| (a) `go1.22.6`, by `GOTOOLCHAIN=go1.22.6` | The module's own toolchain line, and the major version of the shipped image's builder | A download, by the `go` command from `proxy.golang.org` (about 70 MB, the official toolchain module) |
| (b) The laptop's `go1.27.4` | No download | Newer runtime and compiler than the gateway that ships. Map and GC changes since 1.22 can move these numbers, so they would describe a gateway nobody runs |

Recommendation: (a).

`benchstat` comes from `golang.org/x/perf`, run as `go run golang.org/x/perf/cmd/benchstat@<a pinned version>`. That is a second download, of a few MB.

*Amendment B1, confirmed on 2026-12-08.* Test binaries built by `go1.22.6` do not start on this laptop.
- dyld stops them with `missing LC_UUID load command`. That was observed on macOS 27.2.1 with a compile-only check; no benchmark ran.
- Built with `-ldflags=-linkmode=external`, so that Apple's linker links them, they carry `LC_UUID` (`otool -l`) and start.
- The compiler, the runtime and the standard library stay `go1.22.6`'s; only the linker changes. Linking can move code layout, which can move timings a little. That is not measured here.
- The alternative is F-C (b), the laptop's `go1.27.4`, whose own linker works.

**Not covered.**

- A running gateway: ext_proc, the HTTP and gRPC hops, Redis, the tokenizer service.
- The cost of applying KV events. Item 9's profiles cover it.
- KV-event sync in the end-to-end cases: `FleetRouting_Full` and `CandidateSelection_ByK` build prefix-cache without it: the router turns it on only from `AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED` (`prefixcache/router.go`), which the runner leaves unset with the other `AIBRIX_*` variables (section 5.9, finding 1). Only `PrefixCandidateScores` runs the sync index, which is the configuration this project studies.
- Other machines. Every number is for one Apple M4 laptop.
- A caveat from upstream's benchmark, not checked: in `FleetRouting_Full` each case builds a new prefix-cache router, whose table grows as `Route` runs. At large N a case runs fewer iterations, so prefix-cache at 2,048 and 4,096 pods may be timed before its table reaches a steady size.

### 5.16 The two profiles: the protocol

Status: **confirmed on 2026-12-08: Q-A (a), Q-B (a); amendments C1 to C5. Run on 2026-12-08:** three hot spots meet the four rules, decoding of KV events the largest (`results/profiles/`, `WORKLOG.md`); none filed. Rule 4 needs more than the run's searches gave it: the open #3766 changes `msgpack_decoder.go`, and #3343 limited the reuse of prefix matches to the candidate stage on purpose (`WORKLOG.md`, 2026-12-08, "Corrections"). Item 9 of section 5.9, P5 (c): profile the routing path and the KV-event ingestion path, and file an issue only for a cost the profiles show. P5 prefers the ingestion path when both show one.

**What was read first.** AIBrix at the pin `1d3b1b00`.

- *Ingestion.* After `zmq_client.go` receives a batch, the path is:
  1. `DecodeEventBatch` (`pkg/cache/kvcache/msgpack_decoder.go`). It unmarshals the whole batch into `interface{}` with `msgpack.Unmarshal`, then walks maps and arrays to build typed events. vLLM 0.34 sends map-encoded events (`{"type": "BlockStored", ...}`).
  2. `eventHandler.HandleEvent` (`pkg/kvevent/handler.go`), which converts each event and calls the sync index: `ProcessBlockStored`, `ProcessBlockRemoved`.
  3. The sync index (`pkg/utils/syncprefixcacheindexer/sync_hash.go`).
- *Upstream's ingestion benchmarks.*
  - `DecodeEventBatch` and the handler have none.
  - `sync_hash_bench_test.go` has `BenchmarkProcessBlockStored`, `BenchmarkAddPrefix`, `BenchmarkMatchPrefix` and others for the sync index alone. `BenchmarkProcessBlockStored` fills each block's tokens with `crypto/rand` inside the timed loop, so `crypto/rand` shows in its profile as benchmark work, not index work.
  - `BenchmarkZMQClientEventProcessing` (`zmq_client_test.go`) needs the `zmq` build tag and libzmq, sends one-block events in the old array form, and times the round trip through a socket.
- *Upstream's encoder* (`msgpack_encoder.go`) writes the old array form only, so it cannot make vLLM 0.34 batches.
- *Routing.* The benchmarks of section 5.15. In those results, prefix-cache costs about 190 µs at 16 pods where least-request costs 14 µs. The scorer alone costs about 194 µs with KV-event sync off and 48 µs with it on, with tokens cached (`PrefixCandidateScores`). Where that fixed cost goes is not known.
- *The gateway serves pprof* on `localhost:6060` in its pod (`--pprof-bind-address`, `cmd/plugins/main.go`).

**Method.**

- Profiles are taken from benchmarks, with `-cpuprofile` and `-memprofile`, one benchmark case per profile. Each case runs long enough for at least 1,000 CPU samples (`-benchtime`, about 10 s at pprof's 100 Hz). *As run:* the script checks the whole profile's samples, not those under C1's focus function. Under it the `ProcessBlockStored` case had 570 (5.70 s); every other case had 1,448 or more.
- The toolchain and the export are those of section 5.15: go1.22.6 with external linking, the pin exported with `git archive`, the kind node stopped, on AC power.
- The profiles are read with `go tool pprof -top -cum` and `-list`. *As run:* no `-list` report was made with the run; the judgements of the run rest on the `-top` reports and on reading the source at the pin. The line-level reports were made afterwards, on 2026-12-08, from the committed profiles by `bench/list-profiles.sh` (C5). The profile files and the text reports are committed under `results/profiles/`.
- *Routing cases* (with the size patch of section 5.15):
  - `FleetRouting_Full`, least-request and prefix-cache, at 64 pods (the largest fleet the default path scores in full) and at 4,096;
  - `CandidateSelection_ByK` `e2e` K=64, both strategies, at 4,096;
  - `PrefixCandidateScores`, KV-event sync off and on, `full-score`, at 32, for the fixed cost above.
- *Ingestion cases*: under Q-B below.

**What counts as a cost worth an issue.** A hot spot qualifies only if all four hold:

1. It is in AIBrix's code, or a library call that AIBrix's code makes. It takes at least 10 % of the case's CPU samples, counted cumulatively, or at least 10 % of its allocated bytes.
2. It is not benchmark scaffolding, such as `crypto/rand` in `BenchmarkProcessBlockStored`'s loop or the building of fixtures.
3. Reading the code shows that the work can be avoided or reduced without changing any result. Examples: work repeated where once would do, work done per pod that does not depend on the pod, or a generic decode where the shape is known.
4. No commit on upstream main after the pin, and no open issue or pull request, already deals with it. Searched before anything is drafted.

For a hot spot that qualifies:
- an issue is drafted with the profile as evidence;
- the saving is stated only as bounded by the hot spot's share;
- no change is written before `triage/accepted` (`CONTRIBUTING.md`).

If none qualifies, that is the result, reported with the profiles.

**Q-A. The threshold of rule 1.**

| Option | For | Against |
|---|---|---|
| (a) 10 % of CPU or of allocated bytes | A share a maintainer would take seriously; one benchmark's 10 % is visible in its time per operation | Smaller but real costs are passed over |
| (b) 5 % | More candidates | Weaker issues; nearer to the profiles' own noise |
| (c) 20 % | Only large costs | Likely to leave nothing |

Recommendation: (a).

**Q-B. What feeds the ingestion profile.**

| Option | For | Against |
|---|---|---|
| (a) A benchmark written here: real batches through `DecodeEventBatch` and the handler into the sync index, as after `zmq_client.go` receives them; plus upstream's `BenchmarkProcessBlockStored` and `BenchmarkAddPrefix` for the index alone. The batches are captured once from the kind cluster's vLLM 0.34 engines by the harness subscriber, during a short replay, and committed as test data. The benchmark is copied into the exported tree at its package, as the size patch is. How the handler is built follows upstream's own tests (`pkg/kvevent/test_helpers.go`), checked when it is written | Covers decoding, the one step with no benchmark upstream, with the shape vLLM 0.34 really sends. The benchmark would also be the one an optimisation is measured with | About half a day more than P5 planned: the capture, the benchmark, and its tests. The capture needs the cluster and a short run, with its own go-ahead. The benchmark is a core module |
| (b) Upstream's sync-index benchmarks only | No new code | Decoding is not profiled; the index benchmark profiles are partly `crypto/rand` |
| (c) A live CPU profile of the gateway on the kind cluster, through pprof, during a harness replay | The whole real process, routing and ingestion together | Two CPU engines give about one request a second, so the gateway is mostly idle; a 60 s profile would hold few samples of either path |

Recommendation: (a).

**Not covered.**

- Lock contention and concurrency: the profiles are single-goroutine benchmarks; of upstream's `ProcessBlockStored` cases, C4 keeps only `1Proc_10Blocks`.
- The ZMQ receive itself.
- The gateway's ext_proc and HTTP path.

**Amendments C1 to C5, confirmed on 2026-12-08.** They came out of the review of the code, which built the binaries and took short profiles on synthetic batches.

- *C1. Rule 1's denominator.*
  - A profile covers the whole process: the benchmark's set-up, timer stops, the runtime's threads and GC. The benchmark's own subtree was 38 to 82 % of the samples.
  - So each case names the function its timed operation calls, for example `routeFleetOnce`, `ScoreAll`, `DecodeEventBatch`, the ingestion pass or `ProcessBlockStored`. Rule 1's 10 % is a share of the CPU samples, or of the allocated bytes, under that function (`go tool pprof -focus <function> -relative_percentages`).
  - The reports over all samples are kept beside these.
  - Background GC is then outside the denominator. Its cause, allocation, is counted by the bytes half of rule 1.
- *C2. The capture.*
  - Prompts that the engine already holds produce `BlockStored` events whose parent a fresh index never saw. `ProcessBlockStored` skips those with a warning, and the warning's logging would then look like a hot spot.
  - So the replay's prompts are salted with the capture's start time.
  - A start sentinel and an end sentinel, unique prompts of several blocks, bound the capture. The wait for quiet counts from the later of the last batch and the end sentinel's reply.
  - The capture stops without writing on a sequence gap, a failed receive thread, or a `BlockStored` whose parent was not stored earlier in the capture.
  - Before profiling, a test checks that every event is taken and that the index then matches a stored chain (`MatchPrefix` above 0).
  - The metadata adds the engine's image and block size, its restart count, the salt and the data's sha256.
- *C3. The ingestion benchmark.*
  - Rebuilding the store, the manager and the handler for every pass, and stopping the timer twice per pass, made most of the first version's profile set-up and stop-the-world pauses.
  - Now the store, the manager and the handler are built once. Each pass gets a new index, built and closed in chunks of 256 passes with the timer stopped, and klog is silenced.
  - The client's two per-event metric calls (`handleEventBatch`) are included.
- *C4. Upstream's index benchmarks.*
  - `AddPrefix/1Writer` is dropped. After about 157 operations it reaches the per-context prefix limit and returns at once; its profile was 83 % `crypto/rand`.
  - `ProcessBlockStored/1Proc_10Blocks` stays, read under C1 relative to `ProcessBlockStored`. Its loop also spends time in `crypto/rand`, and its index grows without bound.
- *C5. Run settings.*
  - `-benchtime 20s`, and the script stops if a CPU profile holds less than 10 s of samples (1,000).
  - Binaries are built with `-trimpath`, and the script checks that no profile names a local path before they are committed.
  - Line-level reports (`-list`) are made against a fresh export of the pin with `-source_path`. *As run:* none with the run; made afterwards from the committed profiles by `bench/list-profiles.sh`, against an export of the pin with the size patch and the ingestion benchmark, under each case's focus (see Method).

### 5.17 The optimisation item: the metric scrape path, and its protocol

Status: **confirmed on 2026-12-09: S-A (c) for M1 and (b) for M2 and M4; S-B (b); S-C (b); S-D (a); S-E (c), changed to (b) the same day (amendment E1); S-F (b); amendments E2 and E3, confirmed the same day; amendments E4 and E5, confirmed the same day. M1 run on 2026-12-09 at the pin and at main on the rented machine; M4 captured on the kind cluster the same day, a second time on a quiet laptop under E4; M1 on the captured payload, M2 on both payloads and item 3's estimate the same day** (`results/scrape/m1-table.md`, `results/scrape/m1-payload-load-table.md`, `results/scrape/m4-20865462-2/table.md`, the first in `results/scrape/m4-20865462/table.md`, `results/scrape/m4-20865462-2-estimate/table.md`, `results/scrape/m2-20865462/table.md`, `results/scrape/m2-20865462-payload-load/table.md`, `WORKLOG.md`). Filed upstream as the RFC vllm-project/aibrix#3818 on 2026-12-09; `triage/accepted` the same day (2026-12-10T02:38:24Z) with conditions, and claimed (`WORKLOG.md`); a maintainer agreed on 2026-12-10 to separate pull requests in the order proposed (`WORKLOG.md`, 2026-12-10). No implementation has started; how the pull requests are prepared, and the options for the first, are in section 5.19. The item "one or two measured optimisations" of section 2. M3 is decided after M2's result, and its protocol is confirmed on its own (section 5.18). M3 was run on 2026-12-10 (`results/scrape/m3-20865462/table.md`). *Amended on 2026-12-11, after the review of checkpoint 2:* "No implementation has started" held when it was written; the first change was opened upstream as #3828 on 2026-12-11 at 03:04Z and merged on 2026-12-13 as `c099b00e` (section 5.19). The dates of this line without a time are the local dates of the work (`WORKLOG.md`, top); times marked Z are UTC: in UTC, #3818 was filed on 2026-12-10 at 00:49Z.

**The choice of path.** *Decided on 2026-12-09:* the optimisation is looked for on the gateway's metric scrape path, and it gets an issue of its own. The candidates were read at the pin `1d3b1b00` and searched for in upstream's issues and pull requests on 2026-12-09.

| Candidate | Outcome | Why |
|---|---|---|
| The metric scrape path: the gateway fetches and parses every ready pod's `/metrics` on each refresh | Chosen | The only candidate whose cost is counted in CPU cores: by arithmetic on upstream's numbers, 20 to 24 pods fill the gateway's one CPU (below). Four pieces of repeated work were found by reading, and no upstream issue or pull request names them |
| Prefix-match cost with many holders: both prefix indexes do map work per (block, holder) pair, and the candidate stage does not bound it | Not filed | Upstream states the complexity itself (#3291, #3553) and benchmarks the worst case of the sync index (`BenchmarkMatchPrefixSharedPrefix`, #3089). A benchmark tried on the laptop used the code-default block sizes, 4 bytes in the standard index and 16 in the sync index, where the shipped manifest sets 128 and the blocks of the L4 engines here are 64 tokens (256 bytes); its block counts were 32 and 16 times too high for the same token bytes, and it is not a result. How many pods hold one prefix in real routing was not measured: under the default blend a prompt stays on its holders until the load gate moves it (#3718) |
| The eviction pass of the sync index | Not taken | Not measured. By reading, `evictExpiredPodsInBatch` (`sync_hash.go:990`) holds a context's write lock while it visits every prefix and holder, once per eviction interval, 60 s by default |
| Typed decoding of KV events (section 5.16) | Not filed | Decoding and handling took 132.7 µs for the captured batches, 38 blocks of 128 tokens: about 27 ns per token ID. At 1,000 new tokens a request, an assumption, that is about 3 % of a CPU per 1,000 requests a second. A maintainer called a saving of 25 to 30 µs a request "invisible next to time to first token" (#3651). The open #3766 and #3788 change the same file |
| `GeneratePodKey` and the cache lookups after it (section 5.16) | Not filed | Tens of microseconds a decision, on a path several contributors are changing |
| The repeated prefix match in `PostRouteUpdate` without KV-event sync (section 5.16; `prefixcache/router.go:556`) | Not filed | 21.7 % of a decision at 64 pods in the profiled run: by arithmetic about 48 µs of the 221.4 µs of section 5.15's run. It exists only on the path that skips the candidate stage, where #3343 left it on purpose. Small by #3651's yardstick |
| The same repeat with KV-event sync | Held | By reading; not profiled. `kvSyncPrefixCacheRouter.PostRouteUpdate` matches the whole ready list again for the hashes alone and drops the matches (`prefixcache/router.go:603`), on every request that does not go through the candidate stage. The open #3788 rewrites the functions around that line |
| Tokenisation on the routing path | Not taken | Upstream's open #2019 covers it. What is missing there is a local tokenizer, which is a feature |
| Memory per block of the two prefix indexes | Future work | Below |

**Kept as future work: memory per block of the two prefix indexes.** Recorded on 2026-12-09. Not started; nothing measured.

- *Standard index.* A block is an LRU entry plus `Block.modelToPods`, a `map[string]map[string]time.Time` (`pkg/utils/prefixcacheindexer/hash.go:75`). Adding up the sizes of those structures for one model and one pod, with Go 1.22's map layout, gives 0.7 to 0.8 KB live per block.
  - Upstream's open #3792 reports a gateway at 22 to 27 GiB with a table of 10 M blocks, about 2.5 KB of resident memory per block. A maintainer answers there that 10 M blocks is in scope and asks whether the index lock or GC needs work next.
  - The two figures are not the same thing. The report is from a 0.5.x vendor fork; 10 M is the configured capacity, and how full the table was is not stated; resident memory covers the whole process and the GC's headroom; and that deployment has about 10 pods of two model families. What the remaining gap is made of is not known.
- *Sync index.* A prefix has a `map[string]*PodInfo` and a `PodInfo` per holder, and a block stored by an event has entries in three more maps (`pkg/utils/syncprefixcacheindexer/sync_hash.go:120`, `:795`): about 0.4 KB live per block by the same arithmetic. Its README gives "~64 bytes per prefix entry". `AIBRIX_SYNC_MAX_PREFIXES_PER_CONTEXT` is applied in `AddPrefixWithMedium` only (`sync_hash.go:586`), not to `BlockStored` events.
- *Direction.* A compact list of holders in place of the per-block maps. It would also cut the per-pair map work of the second candidate above.
- *Why not now.*
  - It changes the core structure of an index, which every match and every update goes through; the scrape items are separate functions.
  - Equivalence has to be shown over sequences of operations with expiry and concurrent use, not for one input at a time.
  - Pod names would become small IDs, and an ID freed too early would point an old entry at another pod.
  - The standard index is serialised for state sync (`sync.go`), whose format must not change; the sync index is being changed by the open #3788.
  - It is one large change, not several small ones, and an issue needs a prototype before it has numbers. 10 M blocks needs a machine with about 64 GB.
- *First step if taken up.* Measure the bytes per block and the GC cost of the real tables at 1 M blocks.

**What was read first.** AIBrix at the pin `1d3b1b00`. Each point holds on main at `b4bd176a` (2026-12-09) unless it says otherwise; line numbers are the pin's. By reading; nothing was run.

- *The cadence.* The shipped manifest and the Helm values set `AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS` to 50 (`config/gateway/gateway-plugin/gateway-plugin.yaml:103`, `dist/chart/values.yaml:97`). The code default has been 1,000 since #2635 (`pkg/cache/cache_metrics.go:47`). A pull request that removed the manifests' override was closed with a maintainer's "50ms is required, because some routing strategies heavily depend on these metrics" (#3295).
- *The CPU.* The shipped gateway has `cpu: 1` (`gateway-plugin.yaml:93`) and imports `automaxprocs` (`cmd/plugins/main.go:36`), so `GOMAXPROCS` is 1. The release overlay has 2 (`config/overlays/release/gateway_plugins_patch.yaml:24`).
- *The scheduler.* A ticker at that interval (`pkg/cache/cache_init.go:588`) calls `updatePodMetrics` (`cache_metrics.go:335`). It offers one job per ready pod to a queue of 100, served by 10 workers (`cache_metrics.go:48`). A pod that is already queued or in flight, in back-off, or that finds the queue full is skipped until the next tick. So the interval is a target: when the workers cannot keep up, each pod is scraped less often.
- *One scrape* (`worker`, `cache_metrics.go:390`):
  1. An HTTP GET of the pod's `/metrics` through a zero-value `http.Transport`, which asks for gzip (`pkg/metrics/engine_fetcher.go:68`).
  2. `parseFamilies` (`pkg/metrics/family_filter.go:38`): the line filter of #3455 blanks the families the gateway does not read, and `expfmt`'s text parser turns the rest into `dto.MetricFamily` values.
  3. `mergeEngineSeries` (`engine_fetcher.go:903`, `pkg/metrics/engine_series.go:42`) folds the series of a data-parallel pod's engines into one.
  4. The requested metrics are converted to typed values (`fetchTypedMetrics`, `engine_fetcher.go:246`).
     - Every scrape asks for all 44 metrics the cache lists: 22 counters and gauges, 17 histograms and 5 label metrics (`getAllAvailableMetrics`, `cache_metrics.go:848`). On main it is 46: #3790 added two histograms.
     - A metric is converted when it has a mapping for the pod's engine and its family is in the response. With upstream's vLLM sample that is 26 of the 44: 10 counters and gauges, 11 histograms and 5 label metrics, from 23 families, the number #3455 gives. On main it is 13 histograms.
  5. Each value is stored in the cache and exported again on the gateway's own `/metrics` (`EmitMetricToPrometheus`, `pkg/metrics/custom_metrics.go:461`); a histogram also as three gauges, p50, p90 and p99 (`custom_metrics.go:485`). On main one of the two added histograms is cached and not exported.
- *Repeated work in one scrape.* The four items the measurements are about:
  1. *Bucket bounds are turned into text once and parsed back four times.* `GetHistogramValue` formats each bucket's upper bound with `fmt.Sprintf("%f", …)` as the key of a `map[string]float64` (`pkg/metrics/utils.go:212`). `GetPercentile` parses every key back, collects and sorts them (`pkg/metrics/types.go:199`, `:210`), once for each of the three gauges. `histogramCollector.Set` parses every key again (`custom_metrics.go:369`). `%f` keeps six decimals, so the round trip rounds a bound: a change has to keep that rounding to leave the output unchanged.
  2. *Label sets are rebuilt on every call of `EmitMetricToPrometheus`.* A histogram's four series share one call.
     - `buildMetricLabels` (`custom_metrics.go:535`) calls `DefaultMetricLabels` (`:572`): a new map of nine labels, `GetEngineType(*pod)` with the pod passed by value (`pkg/metrics/utils.go:261`), and two or three scans of the pod's container environment (`GetPodEnv`, `pkg/utils/pod.go:499`). Then it makes three or four slices and sorts once or twice.
     - Setting a gauge builds one more map (`orderedGaugeLabelValues`, `custom_metrics.go:199`), and so does adding to a counter (`custom_metrics.go:254`).
     - The five label metrics build a label set and export nothing (`custom_metrics.go:479`).
     - A pod's labels do not change between scrapes.
  3. *Families are parsed again when their text has not changed.* A histogram's lines change only when it takes an observation. Nothing compares a family's bytes with the previous scrape before parsing them.
     - This item can skip parsing, not exporting. The worker adds each scraped counter's cumulative value to a Prometheus counter on every scrape (`custom_metrics.go:285`), which the open issue #3649 reports as a defect; leaving out the export of an unchanged family would change those series.
  4. *The engine merge copies every series, also for a pod with one engine.* vLLM puts an `engine` label on its series. For each family that has it, `mergeFamilyEngines` (`engine_series.go:48`) builds a sorted label key per series (`:100`) and copies the series, a histogram bucket by bucket (`:113`).
- *Smaller, in the same scrape.* Each requested metric that is mapped but absent from the response, 13 with the sample, builds two errors (`engine_fetcher.go:480` or `:701`, then `:349` or `:358`).
- *Repeated work per tick.* `updateModelReplicaMetrics` (`cache_metrics.go:790`) sets the constant gauge `model_replicas` to 1 for every ready pod on every tick, building its labels each time.
- *Upstream's numbers* (#3455, merged 2026-11-16; its author's machine, an Intel Xeon Platinum 8352Y, Go 1.22.6):
  - Benchmark time for one scrape of a 62 KB vLLM sample, `GOMAXPROCS=1`: 2.10 ms, 11,720 allocations and 535 KB after that change; 3.03 ms before it. A maintainer reproduced the ratio on another machine, 2.50 to 1.68 ms.
  - Process CPU time per scrape by `getrusage`, with the response compressed: 2.28 ms after the change, 3.13 ms before; 5.54 ms for a pod of four engines.
  - "In a CPU profile of the metrics worker, the parser was about 75% of each scrape", before the change. If the whole saving came out of the parser, the parser is 1.34 of the 2.10 ms after it, 64 %. That is arithmetic, not a profile.
  - The refresh loop at 50 ms with 10 workers, `GOMAXPROCS=2`: 25 pods take 1.21 to 1.27 CPU cores. At 50 pods the loop is CPU-bound and completes 781 to 805 of the 1,000 scrapes a second it aims at.
  - By arithmetic on these: 20 scrapes a second cost 42 to 46 ms per pod per second by the two per-scrape figures and 48 to 51 ms by the loop's, so 20 to 24 pods fill one CPU. A prefix-cache routing decision without KV-event sync cost 0.36 ms on the default path at 4,096 pods in section 5.15's run. That is another machine, so the comparison is one of orders of magnitude.
- *Upstream's benchmarks of this path.*
  - `BenchmarkPodMetricsScrape` (`pkg/cache/pod_metrics_scrape_benchmark_test.go:34`): one real worker scrape of `pkg/metrics/testdata/vllm_metrics.txt` (62,725 bytes, 657 lines) through an `httptest` server in the same process, uncompressed. Its pod has no containers, so the environment scans of item 2 cost nothing in it. The sample was rendered from vLLM's metric definitions, not scraped from a server (#3455), and it is the same on every scrape.
  - `TestMetricFreshnessCollectionScale` (`pkg/cache/metric_freshness_scale_test.go:37`, opt-in): the real scheduler and workers against 1,000 to 5,000 fake pods at the 1 s default. Its payload is one sample, and its fake engine waits 20, 50 or 200 ms a request. It measures how many pods go stale, not what a scrape costs.
- *Not found upstream.* No issue or pull request on the cost of the percentiles, the bucket round trip, label building or the engine merge. Searched on 2026-12-09: `GetPercentile`, `HistogramMetricValue`, `buildMetricLabels`, `DefaultMetricLabels`, `EmitMetricToPrometheus`, `POD_METRIC_REFRESH_INTERVAL`, `FetchAllTypedMetrics`, `expfmt`, `scrape metrics gateway CPU`.
- *Open upstream work on the same files*, each for another reason:
  - #3653, the fix for #3649, replaces the worker's two export calls, where item 2's labels are built, and changes `custom_metrics.go`;
  - #3741 changes `engine_fetcher.go` and `cache_metrics.go`;
  - #3473, a draft, changes `engine_fetcher.go`, `rawFamiliesToParse` included;
  - #2692 changes one line of the worker.
- *The accepted issue next to it.* #2569 (open, `triage/accepted`) lowers the cost by changing behaviour: a longer interval, which was merged for the code default only; collecting fewer metrics; exporting fewer series, the percentile gauges among them. The last two are not done. The items above keep the behaviour and remove work, and #2569 does not name them. If the percentile gauges are dropped, part of item 1 goes with them.
- *The load view* (section 5.4). This is the scrape half of the load path; section 3 does not describe the rest. Whether the gateway's view of load is correct is not what this section measures; M2's record ages are an input to that question, which is future work since 2026-12-10.

**What is measured.** Four measurements; S-B chooses among them.

- *M1. One scrape.*
  - Upstream's `BenchmarkPodMetricsScrape`, unchanged, on an export of the commit (S-A) made with `git archive`, as in section 5.15.
  - Time, bytes and allocations per scrape: 10 rounds of `-count=1` at `-cpu=1`, then at 2 and at 4; `benchstat` medians with 95 % intervals. One CPU is the shipped gateway, 2 the release overlay, and upstream asks for 1, 2 and 4.
  - Profiles at `-cpu=1` with `-benchtime=60s`: CPU and allocated bytes, read under the focus `cache.(*Store).worker` with `-relative_percentages` (section 5.16, C1).
    - The focus is the worker's own goroutine. It leaves out the benchmark's HTTP server, which runs in the same process; the HTTP client's connection goroutines, which are the gateway's work; and background GC, whose cause, allocation, the bytes profile counts. ns/op includes all three.
    - So every share below is a share of the worker's samples, not of the time per scrape. The focus's part of all samples is reported beside each share.
    - The run stops if fewer than 2,000 CPU samples lie under the focus, so that 5 % of them is at least 100 samples.
  - Shares are reported for groups of functions that are fixed here, before the run:
    - item 1: `GetHistogramValue`, `GetPercentile`, `histogramCollector.Set`;
    - item 2: `buildMetricLabels`, `orderedGaugeLabelValues`;
    - parsing, which item 3 is about: `parseFamilies`;
    - item 4: `mergeEngineSeries`;
    - the fetch: `fetchMetricsFromURL` less `parseFamilies` and the two merges;
    - the rest of the worker.
  - Line-level reports (`-list`) for the functions of items 1, 2 and 4, for `defaultIncrementCounterMetric`, whose label map is inline, and for `fetchTypedMetrics`, where the errors for absent metrics are built.
- *M2. The refresh loop against the number of pods.*
  - The real scheduler and workers as `initMetricsCache` runs them: `updatePodMetrics` and `updateModelMetrics` on a 50 ms ticker, 10 workers, a queue of 100. They run in a test of package `cache` that follows upstream's `TestMetricFreshnessCollectionScale` and is copied into the export, as section 5.16's ingestion benchmark is. It differs from that test in two places: the interval comes from `AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS=50` in the environment, where upstream's test requires 1 s; and a pod's record is read under the model name the payload carries, where upstream's test reads its own payload's `model`.
  - Pods: 8, 16, 32, 64, 128 and 256. Each pod has its own port on a fake engine, which runs as a separate process and serves the payload (S-C) with no added delay. It answers a request for gzip with a copy compressed once at start, so that compression is not part of what is timed. A port per pod keeps one idle connection per pod, as distinct pod IPs do.
  - `GOMAXPROCS` 1 and 2. On Linux the test and the fake engine are pinned to different cores, so that the engine's work is not counted as the gateway's; macOS cannot pin, which is said with any laptop number.
  - A 5 s warm-up, then a 15 s window; 5 rounds per case, reported as the median with the lowest and the highest.
  - Reported per case: the CPU the test process used over the window (`getrusage`, user plus system), in cores; scrapes completed a second against the target of 20 per pod; and the age of each pod's newest record, sampled every 100 ms, as a median and a 99th percentile.
- *M3. Routing latency while the loop runs.* With M2's loop running on one CPU, routing decisions are issued at a fixed rate, and their latency is compared with the loop off. Its design depends on whether M2 shows the loop filling the CPU, so its protocol is written after M2 and confirmed on its own. Its protocol is section 5.18, in a lean version.
- *M4. How much of a scrape changes between scrapes.*
  - `/metrics` of one vLLM 0.34 engine of the kind cluster is fetched every 50 ms for 60 s, twice: idle, and under the harness's replay load. Each response's body, headers and response time are kept, and the engine's count of finished requests over the window.
  - For each family the gateway reads (the set `rawFamiliesToParse` gives for the cache's list): the share of consecutive pairs of scrapes in which the family's lines are byte-identical. For each scrape: the share of the bytes the gateway reads that lie in unchanged families.
  - It gives an estimate for item 3, not a bound: the parse share of M1, taken again on a captured payload, times the unchanged share of the read bytes. Parsing does not cost the same for every byte.
  - It also shows whether a real engine compresses its response, and it gives M1 and M2 a scraped payload (S-C).

**What goes into the issue.** An item is listed only if all four hold:

1. It is work in AIBrix's code, or a library call that code makes, under the worker. It is not the benchmark's server or its fixtures.
2. It takes at least the share S-F sets for one item, of the worker's CPU samples or of its allocated bytes (M1). For item 3 the estimate of M4 is used.
3. Reading shows that it can be removed with every output unchanged: the typed result of the scrape, the cache's records and their timestamps, and the series the gateway exports.
4. No commit on upstream main, and no open issue or pull request, deals with it. The search is repeated, and main is read again, just before the draft.

The issue is drafted if the listed items reach the share S-F sets for them together. If they do not, that is the result, reported with the profiles, and what follows is decided then.

**S-A. The AIBrix commit.**

| Option | For | Against |
|---|---|---|
| (a) The pin `1d3b1b00` only | The commit of every other number here. The fork's checkout has it | The scrape path has changed on main since. #3790, the one commit between the two that touches it, adds two histograms to every scrape, computes one-minute means for more histograms, and adds a prefix-cache hit ratio. An issue would describe code that is no longer main |
| (b) Upstream main at `b4bd176a`, or at a later commit fixed before the run after the path's files are compared again | What an issue names and what maintainers reproduce on | The fork has to be fetched first, a command run in the fork by hand. These numbers then sit on another commit than the rest of the repository; each states its own |
| (c) Both | As (a) and (b). The difference between them is what #3790 added to a scrape | M1 runs twice, a few minutes more |

Recommendation: (c) for M1; (b) for M2 and M4.

**S-B. What is measured.**

| Option | For | Against |
|---|---|---|
| (a) M1 only | About half a day. Says where the worker's time goes, which is what items 1, 2 and 4 need | Nothing on fleet size, and no estimate for item 3 |
| (b) M1, M2 and M4 | About two days. Adds the cost against pods on one CPU and how stale the records get, and the estimate for item 3 | Two more pieces of measurement code. M4 needs the cluster |
| (c) All four | About three days. Adds what the loop does to routing latency, which nobody has measured | M3 is the hardest to make rigorous, and its design waits for M2 |

Recommendation: (b), with M3 decided after M2's result.

**S-C. The payload.**

| Option | For | Against |
|---|---|---|
| (a) Upstream's sample only | No capture. The input of upstream's own numbers | Rendered, not scraped, and the same on every scrape |
| (b) The sample, and payloads scraped from the kind cluster's CPU engines (M4) | A real vLLM 0.34 response. No GPU | The two CPU engines together finish about one request a second (section 5.16), so their families change less often than a GPU engine's under load: the unchanged share is too high for a busy GPU engine. It is reported against the measured rate of finished requests |
| (c) As (b), and one L4 engine on Modal under load | Change rates at a GPU's request rate | A Modal run, about $1, and its harness |

Recommendation: (b).

**S-D. How a saving is stated in the issue.**

| Option | For | Against |
|---|---|---|
| (a) As what the profile shows: each item's share of the worker's samples (M1), which the saving cannot exceed, and for item 3 the estimate of M4. No change to AIBrix's code is written before `triage/accepted` | The rule of section 5.16. Inside `CONTRIBUTING.md`'s "investigation, reproduction, and improving the issue". Upstream's #3545 was accepted with baseline numbers and a plan | A limit and an estimate, not a measured saving |
| (b) A throwaway prototype of each item, measured before and after, kept out of the fork | A measured saving, as upstream's #3752 and #3651 gave | Code written before acceptance. It has to be read and understood before its numbers are used, and it is wasted if the issue is declined |
| (c) (b) for items 1, 2 and 4, which are a few dozen lines each; (a) for item 3 | A measured saving where it is cheap | Two ways of stating a saving in one issue |

Recommendation: (a).

**S-E. Where it runs.**

| Option | For | Against |
|---|---|---|
| (a) The laptop (Apple M4, `darwin/arm64`), as sections 5.15 and 5.16 | Free and at hand. Two accepted upstream issues quoted `darwin/arm64` numbers (#3545, #3651) | The gateway runs on Linux, and upstream asks for `linux/amd64` numbers at `-cpu=1,2,4` on performance pull requests (#3651, #3752). M2 cannot pin its two processes on macOS |
| (b) A rented `linux/amd64` machine with no GPU, deleted after the run: for example a GCP `n2-standard-8`, 8 vCPUs on 4 cores, so that M2's test at `GOMAXPROCS=2` and its fake engine each have cores of their own | The platform of upstream's numbers; `-cpu=1,2,4` | An account, a sign-in and the machine have to be set up first. Whether a new account can create it was not checked |
| (c) M1's profiles on the laptop first; the numbers an issue quotes (M1's benchmark, M2) on the rented machine | Which items exist is known early and for free. Quoted numbers are on upstream's platform | Two machines |

Recommendation: (c).

*Amendment E1, decided on 2026-12-09: S-E is (b).* M1's timings and profiles, at both commits, and M2 run on the rented `linux/amd64` machine; the laptop is used for development and for smokes of a few seconds, and nothing from it is a result of M1 or M2. M4's capture stays on the kind cluster, as its method says, and its analysis reads that capture.
- *Why.* On the laptop the CPU profile of `BenchmarkPodMetricsScrape` cannot be read as M1 needs. In smoke profiles at the pin (`-cpu=1`, 3 s; not results), 60 to 74 % of all samples fell under the HTTP client's `persistConn.writeLoop` in `syscall.write`, which sends a request of a few hundred bytes, and 13 to 21 % under the worker; `getrusage` over the same kind of run counted 3.59 s of user and 0.21 s of system time in 3.89 s, so that write time is not spent in the kernel. A 60 s profile would hold about 800 samples under the worker, under the floor of 2,000. The same binary built for `linux/arm64` and profiled in a container on the laptop put 88 % of its samples under the worker (`WORKLOG.md`, 2026-12-09).
- *The machine*, created by the owner: GCP `n2-standard-8` in `us-central1-a`, `--threads-per-core=1`, `--min-cpu-platform="Intel Ice Lake"`, image family `debian-12`. It reported 4 CPUs on 4 cores, one thread per core, `Intel(R) Xeon(R) CPU @ 2.60GHz`, family 6, model 106, stepping 6 (an Ice Lake server core, the generation of the Xeon 8352Y behind upstream's numbers, at another base frequency), KVM, kernel `6.1.0-57-cloud-amd64`. `-cpu=1,2,4` fits, and M2's test and fake engine each get two cores. Each run records the machine again, since the machine may be re-created between runs.
- *How it runs.* The machine's side is one bundle and one command: it installs Go and git, fetches AIBrix from the public upstream repository at the fixed commits, runs, and packs one archive of results. The tables are made on the laptop from that archive. The meta file records `lscpu`, the kernel and the image.
- *The main commit of S-A (b)* is `20865462` (upstream main on 2026-12-09, after #3788). Between `b4bd176a` and it, nothing under `pkg/metrics` changes, and in `pkg/cache` only `kvcache/*`, which is built with the `zmq` tag only, and the sync-indexer adapter in `store_providers.go`; `pkg/types` gains `ChatCompletionRequest.UnmarshalJSON`. None of them is on the worker's path.

**S-F. The shares an item needs, and the listed items together.** Shares are of the worker's CPU samples or of its allocated bytes.

| Option | For | Against |
|---|---|---|
| (a) 10 % for an item; one listed item is enough | The rule of section 5.16 (Q-A (a)) | One item at 10 % is a weak issue beside the last change on this path, which saved 31 % of the benchmark's time (#3455). Small items that are certain are left out |
| (b) 5 % for an item; 20 % for the listed items together | Small certain items ride with a larger one. The whole is of the order upstream has merged on this path | Section 5.16 set 5 % aside as nearer to a profile's noise (Q-A (b)). M1 answers that with a 60 s profile and its floor of 2,000 samples, so that 5 % is at least 100 samples |
| (c) 10 % for an item; 20 % together | Every listed item stands on its own | By the arithmetic above, about 64 % of a scrape may be in the parser. Items 1, 2 and 4 share the rest with the fetch, so some of them may fall under 10 % |

Recommendation: (b).

*Amendment E2, confirmed on 2026-12-09.* Details that the method above does not settle, found while the code was designed. Each is built as the default and can be switched.

1. *M1, the order of the two commits.* The timing rounds alternate between the pin and main, and which commit goes first alternates from round to round, so that drift on the rented machine is shared out between the two and does not fall into their difference; upstream's #3455 alternated its two builds in the same way. The alternative is the pin's 10 rounds, then main's. One profile per commit, the pin's first.
2. *M2, when record ages are sampled.* A sample every 100 ms keeps step with the 50 ms ticker, so the ticker's phase at the start would decide the ages: in laptop smokes (not results) the median age came out at 2.0, 46.1 and 21.9 ms in three runs. Each sample is therefore taken at a uniformly random offset inside its 100 ms slot, still 10 a second, with the seed recorded. The number of samples behind each median and 99th percentile is printed. The alternatives are the fixed 100 ms with this caveat, or a 97 ms period.
3. *M4.*
   - (a) The unchanged share that enters the estimate for item 3 is the load phase's, weighted by bytes over all its pairs. Printed beside it: the idle phase's, the median over the load phase's scrapes, the share of the read bytes in families unchanged in every pair of the load phase (a floor that does not depend on how busy the CPU engine was), and the engine's finished requests a second over the window.
   - (b) "The bytes the gateway reads" are the bytes the family filter passes to the parser. The whole body is printed beside them.
   - (c) A pair is two scrapes in adjacent 50 ms slots. Pairs across a missed slot are dropped and counted; a phase that drops more than 10 % of its pairs is marked not usable for the estimate, and the capture does not stop. Each response's time is kept.
   - (d) The estimate is made with both of M1's parsing shares, of CPU samples and of allocated bytes, and each is judged by S-F.
   - The capture sends what the gateway's client sends: the method, path and headers of `fetchMetricsFromURL`, the `Accept-Encoding: gzip` that Go's transport adds, on a kept-alive connection.
4. *S-F, as applied.*
   - An item is listed if it reaches 5 % of the worker's CPU samples or of its allocated bytes.
   - "Together" is the share of the samples that lie under any listed item, per measure; it passes if either measure reaches 20 %.
   - Item 3's estimate is not a set of samples. It is added to that share only if no sample lies both under `parseFamilies` and under a listed item's functions; the script checks that and stops if it fails.
   - Each threshold is judged on the share as printed, to one decimal, computed exactly from the integer counts and rounded half up, so that a verdict never disagrees with the figure beside it.

Decided with the code, as implementation and not method: go1.22.6, the toolchain line of both commits' `go.mod` (`go 1.22.5`, `toolchain go1.22.6`), is installed on the machine from go.dev and checked against its published sha256; `benchstat`, pprof's text and line reports and the tables are made on the laptop from the archive; M2's test runs on CPUs 2 and 3 and the fake engine on 0 and 1, for both `GOMAXPROCS` values; the fake engine's encoding is a switch (the gzip copy of the method above, or plain), and which one quoted numbers use is decided after M4, since vLLM 0.34 may not compress `/metrics` (by reading).

*Amendment E3, confirmed on 2026-12-09: stacks cut by the profiler.* go1.22.6 keeps at most 64 frames of a CPU sample (`maxCPUProfStack`, `runtime/cpuprof.go:22`) and 32 of an allocation (`maxStack`, `runtime/mprof.go:46`), counted with inlined calls expanded, and drops the outermost callers of a longer stack. A cut stack can lose the worker's frame and fall outside the focus without a sign; pprof sees the same stacks, so the cross-check cannot catch it.
- *Possibly cut*: a sample whose depth is at least 64 in the CPU profile, or at least 27 in the heap profile. 27 is 32 less a margin of 5 for the leading `runtime.*` frames that pprof hides from heap stacks after the runtime counted them; the margin is an allowance, not a proof.
- Only possibly cut samples that do not show the worker count. A sample that shows the worker's frame keeps every frame between it and the leaf, so its groups are complete.
- *c* is the value of those samples, per profile. No share of the worker can be off by more than c over the focus's total: if they belonged to the worker and to a group, a share k/n would be (k+c)/(n+c); if to the worker and to no group, k/(n+c).
- The import stops (exit 4) if c is more than one thousandth of the focus's total in either profile (exactly: 1000·c > n), a tenth of a percentage point, the table's resolution. Otherwise it goes on; `shares-check.txt` and `shares.json` record the count, c and the bound, and the table prints one line under the shares with them.
- A verdict (an item's 5 %, the 20 % together) that comes out differently with c added to the item and to the focus, or to the focus alone, is marked "not robust to cut stacks" in its cell. The run does not stop for that.
- For "together", the listed set is judged again in each case too, since c can add an item to it or take one away; c is added to the union only if some item is listed.
- M4's verdicts that use M1's shares (item 3's estimate, and the listed items together with it) are not judged again for cut stacks: the estimate moves with the engine's load by far more than a tenth of a point. M4's table prints M1's bound next to the parse share it takes from M1, and says so.
- The alternatives were to stop on any sample at the limit, which rejects runs for init-time stacks outside the worker (one of 17 heap profiles of the laptop smokes had a 32-frame `regexp/syntax` stack, 0.03 % of the focus's bytes; with a 27-frame `yaml` stack, c was 0.06 %), and to stop when c could change any printed figure, which a shift of a few hundredths of a point does with a chance near 0.3 per figure.

*Amendment E4, confirmed on 2026-12-09: M4 captured a second time.* The first capture (`bench/testdata/vllm-0.34-cpu-metrics/`, `results/scrape/m4-20865462/`) began about 1.5 minutes after the kind node's start, on a busy laptop, and the capture recorded nothing about the host (`WORKLOG.md`, 2026-12-09). M4 is captured again on the laptop when it is quiet.
- The second capture goes into a directory of its own (`bench/testdata/vllm-0.34-cpu-metrics-2/`, `results/scrape/m4-20865462-2/`). The first stays as it is, with its results.
- Before the idle phase the capture waits for a settled host, at most 10 minutes, and then goes on either way and records which it was. Settled: every engine pod Ready; in each of the last 5 samples, 15 s apart, the kind node's CPU (`docker stats`) at 120 % or less and the summed CPU of the processes outside the Docker VM (`ps`) at 50 % or less, with one VM process matched; and the laptop's 1-minute load at 4.0 or less at the last sample, a catch for a gross case only.
- *What the bounds rest on.* Two looks at the idle node on 2026-12-09, with nothing captured.
  - The first (20:37 to 20:47Z, other work running on the laptop): the node peaked near 385 % CPU about 70 s after its start, its engines were Ready at about 80 s, and from about 110 s it stayed at 72 to 90 % (one sample 98 %) and 8.0 to 8.2 of 9.7 GiB; the laptop's 1-minute load was 2.4 to 3.8.
  - The second, at the start of the quiet session (21:34 to 21:43Z): peak 300 % at about 70 s, engines Ready at 82 s, then 70 to 78 % (one sample 108 %) and 8.0 to 8.1 GiB; 1-minute load 1.9 to 3.3; the summed CPU outside the Docker VM about 15 % (11 to 38 %, three single samples of 52 to 63 %).
  - The load cannot separate a quiet laptop from a busy one: macOS counts the Docker VM's threads in it, the settled node alone keeps about one core busy, and the quiet range overlaps the busy one. The share outside the VM does separate them: about 15 % quiet, against about 170 % for a browser alone in the first capture's load phase and 96 % read earlier that day with other sessions working. So the share outside the VM decides, and the load only catches a gross case.
  - The bound applies before the idle phase only: the load phase's own work raises the node's CPU and the load, and the host records show the rest.
- At the start and the end of each phase, and in every sample of the wait, the capture records the host: the load averages, the node's CPU and memory, and figures from `ps` that name no program: the CPU share of the Docker VM's processes, the summed CPU share of all other processes, how many of those are above 10 %, and how many VM processes were matched. Which programs run on the laptop is not recorded in tracked files; the names can be written, on request, to a git-ignored file under `private/`.
- The second capture is the one that item 3's estimate, M1 on the captured payload and M2 use; the first is reported beside it, with its conditions. If the second is not usable under E2, or the host was not settled by these bounds, no capture is chosen by the scripts and the choice is the owner's. The rule was fixed before the second capture ran.

*Note of 2026-12-09, decided by the owner: the shares the issue quotes.* S-F (b) was judged on the groups fixed before the run (items 1, 2 and 4 together: 24.3 % of the worker's CPU samples and 29.1 % of its bytes at main on the sample). The issue quotes a narrower figure: the union of the five functions the proposed changes act on (`GetPercentile`, `histogramCollector.Set`, `buildMetricLabels`, `orderedGaugeLabelValues`, `mergeEngineSeries`), 19.0 % and 24.5 % on the sample and 17.8 % and 23.8 % on the scraped payload. `GetHistogramValue`, item 1's `%f` keys, is left out of it because the proposed change keeps those keys; float keys remain an alternative for the maintainers. M1's table prints these per-function rows and the union, by the same rules as its groups.

*Amendment E5, confirmed on 2026-12-09: M2's fake engine sends the payload uncompressed.* M2's method above has the fake engine answer a request for gzip with a copy compressed once at start. M4 measured a vLLM 0.34 CPU engine answering the gateway's request, which carries `Accept-Encoding: gzip`, with no `Content-Encoding` on any of its 1,199 idle and 1,196 load responses (`bench/testdata/vllm-0.34-cpu-metrics/`). So M2's fake engine sends the payload uncompressed, as the real engine did, and the gateway's scrape includes no decompression. The gzip switch stays in the fake engine and is not used for the quoted numbers; the encoding is recorded in each M2 run's `meta.txt` and result lines.

**What is reported.**

- `results/scrape/`: the raw benchmark output, `meta.txt` (commit, toolchain, machine, load), the `benchstat` output, the profiles and their reports, and a table made by a script.
- Every number states its commit, machine, `GOMAXPROCS` and payload.
- Nothing is called a saving unless S-D (b) or (c) measured it.

**Runs.** Each starts on its own go-ahead: M1 on the rented machine (amendment E1); M2 there; M4's capture on the cluster. The fork has `20865462` since 2026-12-09.

**Not covered.**

- SGLang and TensorRT-LLM payloads, and data-parallel vLLM pods. Upstream measured 5.54 ms of CPU a scrape for a pod of four engines (#3455).
- What serving `/metrics` 20 times a second for each gateway replica costs the engine.
- The PromQL path (`enqueuePromQL`) and the scrapes of ModelClaim engines.
- The environment scans of item 2 on a pod that has containers; upstream's fixture has none.
- A running gateway on a cluster. A change sent upstream brings its own live-cluster evidence if it changes runtime behaviour.

### 5.18 M3: routing latency while the metric loop runs, and its protocol

Status: **confirmed on 2026-12-09: the lean version, with its particulars (16 a second per pod, 40 s windows, the no-op message reported only, the primary family of four). Decided on 2026-12-10, as the code was committed (`9c4439f`, `9a5669b`): the stamps committed with the results; the timed `sync` in the warm-up; the outcome text for three cases 5.18 had left open; the sender and the fake engine as core modules; and the added checks and run steps, each written where it belongs below and marked "Decided on 2026-12-10". Confirmed on 2026-12-10: the code (`9c4439f`, `9a5669b`, `bcc4d33`) and the items under "Details of the implementation" at the end, as coded. Run on 2026-12-10 on the rented machine, in one session with no void and no re-run; P1 passed.** At decision p99, three of the four primary cells are an effect in the "visible" band (median d_r 37.6 to 215.9 ms). 1 CPU, 16 pods is not judged: max aa_r/base_r is 0.2686, above 0.20. The result is in `results/scrape/m3-20865462/table.md`, and what was recorded beside it, what it does not establish and a limit of the generated draft are in `WORKLOG.md` (2026-12-10, "M3 run"). Decided on 2026-12-10: a check of this result with the shipped gateway on a live cluster is deferred, to be done when time allows (`WORKLOG.md`, 2026-12-10). M3 of section 5.17 times routing decisions and per-message wait with M2's 50 ms refresh loop on and off, on the shipped gateway's CPU. It replaces 5.17's "a fixed rate" and "one CPU" with a Poisson rate at 1 and 2 CPUs. #3818 says this effect was not measured; a result may go there as a comment. #3654 (an LRUStore PR) only exemplifies the evidence maintainers ask for: user-visible latency and GC's share of the tail.

**Sources.** AIBrix at `20865462` (line numbers refer to it), go1.22.6's runtime and `os` package, grpc-go v1.65.0 (`go.mod:50`), automaxprocs v1.6.0 (`go.mod:46`), klog v2.130.1 (`go.mod:61`, read from the Go module cache), Linux v6.1 (`sched-bwc.rst`, `cgroup-v2.rst`, `kernel/sched/fair.c`, `mm/backing-dev.c`, `mm/shmem.c`, `mm/page-writeback.c`), systemd v252 (`src/run/run.c`, `src/core/cgroup.c`), #3654 through `gh api`, read-only. Facts the decisions rest on:

- *No strategy is a shipped default* (`gateway_req_body.go:194-205`; `random` only in sidecar mode, `values.yaml:175`). Every ext_proc message still waits for the CPU; bodies are streamed, one message per SSE chunk (`gateway-plugin.yaml:283-290`).
- *Every non-exclusive strategy reads the records*: `prefix-cache` becomes `prefix-cache:5,load-balance:4` (`algorithms/router.go:263-323`), which reads `vllm:kv_cache_usage_perc` (`routeutil.ReadKVUsage`, `load_balance.go:547`); `stale` (`routeutil/kv_freshness.go:76`) after max(5 s, 3×refresh, fetch timeout+refresh): 5.05 s at 50 ms (`pkg/cache/metric_record.go:52-71`).
- *The loop does as much work as it can* (`cache_metrics.go:337-385`). Where it does not keep up, cheaper scrapes become more scrapes: at 32 pods and 1 CPU, 19 % cheaper raises M2's 504 a second to at most about 620, under the target of 640.
- *M2's brackets* (`results/scrape/m2-20865462/table.md`; pinned, no quota). At `GOMAXPROCS` 1 the loop kept up at 16 pods (0.64 cores), not at 32 (504/s, 78.7 %). At 2 it kept up at 32 (1.34 cores), not at 64 (969/s, 75.7 %). Saturated, it used 1.001-1.004 and 1.98-1.99 cores, so an equal quota should rarely throttle.
- *The CPU limit* is `cpu: 1` (`gateway-plugin.yaml:93`) or `"2"` (`config/overlays/release/gateway_plugins_patch.yaml:24`). automaxprocs rounds `cpu.max` down unless `GOMAXPROCS` is set. A CFS quota stops every thread; `GOMAXPROCS` bounds only Go threads. The image is Go 1.22 (`build/container/Dockerfile.gateway`).
- *Yardsticks.* The smallest TTFT measured here is 19 ms (5.11); no inter-token latency has been measured. In #3651 a maintainer called 25-30 µs per request "invisible next to time to first token".

#### (1) What a routing decision is

Each window is one process in package `gateway`: the real loop, Redis, static pods on a fake engine.

**S3-A. The unit that is timed.**

| Option | For | Against |
|---|---|---|
| (a) `validateModelAvailability` then `selectTargetPod`, wired as `main` does (`main.go:336-346`), with the post-route update | The gateway's functions, the pair upstream's benchmarks time; stable state | Leaves out parsing, logging, rate limiting, request counting |
| (b) `HandleRequestBody`, then `DoneRequestCount` | All the work on one body | Body size and counting must match across arms |
| (c) 5.15's `routeFleetOnce` | Comparable with 5.15 | Not the gateway's function |

Chosen (lean, 2026-12-09): (a), plus a **no-op message** on the same path in the same windows: the wait each ext_proc message (each streamed chunk) pays. The no-op is reported, not judged. Judged, it would have given a verdict on the per-chunk wait; left out for the lean version chosen on 2026-12-09.

**S3-B. The strategy.**

| Option | For | Against |
|---|---|---|
| (a) `prefix-cache`, auto-blended | This project's strategy; reads the records | One strategy |
| (b) (a) and `least-request` | A cheap decision too | About +2 h |
| (c) `random` | The chart's one value | Sidecar only; 300 s ramp (`least/request_top_k.go:62`) |
| (d) `least-kv-cache` | Metric alone | Costs as least-request |

Chosen (lean, 2026-12-09): (a). 5.15's costs (prefix-cache 192-221 µs, least-request 14-55 µs) were at `1d3b1b00`, block size 4 (`results/fleet-bench/meta.txt`); at 128 (about 32 times fewer blocks) the ranking is unknown; the off arm's service time is used.

**S3-P. Redis.** Kubernetes mode requires it (`cmd/plugins/main.go:267-273`). Each decision reads it in one pipeline, one `HGETALL` per pod (`cache_decode_ledger.go:352`), with a 100 ms timeout and a fallback logged only at V(4) (`cache_running_requests.go:106`); it adds three loops on `stopCh` (`cache_init.go:545-556`).

| Option | For | Against |
|---|---|---|
| (a) None | Least set-up | No Kubernetes deployment runs so; misses the network wait in every decision, where a saturated P may hold a request longest |
| (b) Debian 12 `redis-server` on CPU 0, loopback, `--save '' --appendonly no`, the client from `utils.GetRedisClient()` | The shipped path and its loops | An `apt` install; its CPU counts on CPU 0 (K6); running-request hashes stay empty |
| (c) miniredis v2.37.0 in another process | No install; upstream's Redis benchmark uses it | Another implementation and latency |

Chosen (lean, 2026-12-09): (b), version recorded.

**S3-Q. klog.** The post-route update re-tokenizes, matches again, calls `AddPrefix` and logs `prefix_cache_route` at level 0 when the match is above 0, to stderr (`prefixcache/router.go:597-624`); upstream's benchmarks silence it (`gateway_routing_benchmark_test.go:43-55`). With the blend, `multiStrategyRouter.Route` calls `SetTargetPod` (`algorithms/router.go:406`) and then runs the post-route updates synchronously (`:408`, `:456-475`). So `GetRoutingDelay` excludes the log write, but `t_end`, and with it the judged `t_ack − t_send`, includes it. Under the blend, `prefixCacheRouter.Route`'s own line (`prefixcache/router.go:581`) is not called; the candidate log (`algorithms/router.go:494`) and the loop's fetch-failure logs (`cache_metrics.go:423, 1149`) are at V(4). So the only level-0 line per decision is `prefixcache/router.go:612`, in both arms, and the loop writes no level-0 line in either arm. klog's default `logtostderr` is on (`klog.go:417`); each line is then one unbuffered `os.Stderr.Write` under klog's lock (`klog.go:856-888`). go1.22.6 treats an inherited blocking stderr as a non-polled file (`os/file_unix.go:105-121, 178`), so each line is one blocking `write(2)`, to a pipe or a file alike.

| Option | For | Against |
|---|---|---|
| (a) As shipped, to a pipe read on CPU 0, outside the cgroup, as a container runtime does; it keeps lines up to the first decision (K1) and counts `prefix_cache_route` lines | The shipped cost, a write under klog's lock, and the reader's wake-up | A lagging reader blocks writes, which needs a check on its lag; one more process on CPU 0 |
| (b) Silenced | No log I/O | Not the shipped process |
| (c) As shipped, stderr redirected by the runner to a file on tmpfs (`/dev/shm/rf-m3-<window>.log`), no reader | The same write under the same lock; nothing can block it; nothing more on CPU 0 | Not a container's pipe; the file's pages are allocated in the test's cgroup |

Chosen (lean, 2026-12-09): (c), recorded on every result line. It is the simplest arrangement that keeps the shipped log calls and still lets K1 read the start-up lines.
- *tmpfs, not ext4.* An ext4 file's dirty pages are written back by workers of an unbound workqueue (Linux v6.1 `mm/backing-dev.c:236`), which are not pinned and may run on CPUs 1-3. tmpfs pages are never written back by those workers (`mm/shmem.c:1362-1372`). The same holds for the runner's other per-window files, so each drain ends with `sync` (v6.1 `mm/page-writeback.c:101,108`: writeback every 5 s, pages older than 30 s). Decided on 2026-12-10: a timed `sync` also runs in the warm-up, after the K1 checks (window timeline, below).
- *How it differs from a container.* There, containerd-shim reads the pipe outside the cgroup and writes the node's log file. Each write wakes it, and a shim that lags blocks the writer once the pipe is full. Here no reader is woken and a full pipe cannot block the writer. The write itself goes through tmpfs rather than a pipe buffer, and which costs more was not read or measured. The measured log cost leaves out the shim's wake-up and any blocking; it is not the shipped cost.
- *Reading.* After the drain the runner reads the lines before the first decision for K1, counts `prefix_cache_route` lines and reports lines per decision by arm (recorded only), keeps K1's lines in the raw files and removes the file. With no reader, no check on a reader's lag is needed. If the window stops or voids, the file's lines before the first decision and its last 200 lines are kept in the raw files first.
- (a)'s pipe reader would have shown the wake-up cost a container runtime adds to each log write; left out for the lean version chosen on 2026-12-09.

*Settings, both arms.* `gateway-plugin.yaml:99-120`: refresh 50 ms; character tokenizer, block size 128; minimum gap 16, factor 2; state sync, KV-event sync, remote tokenizer off; Redis at `127.0.0.1:6379`. `AIBRIX_LOAD_BALANCE_CAPACITY_WARMUP=0`, since static pods are ready at process start and for 60 s load-balance uses capacity 1.0 with no record reads (`load_balance.go:516-536`); a window is shorter than that. No other `AIBRIX_*` variable except S3-I's threshold. `blacklist.Enabled = false` as the test's first statement (`TestMain` turns it on, `helpers_test.go:45`: three sweeps, a quarantine check on the scrape path, filters on every decision; upstream's benchmarks run with it on; production is off); `-test.run '^TestRFRouteLoop$'`. Decided on 2026-12-10: the test passes `main`'s flag defaults (`ModelListMaxAge` 0, `DiscoveryCheckInterval` 10 s, `DiscoveryUnreachableThreshold` 30 s, `ModelListMode` known), static endpoints without `engine`, `DisableModelClaimPodBindings` false. `POD_NAME` is not set (the shipped deployment sets it, `gateway-plugin.yaml:124`). The host name then stays in Redis keys, and the runner never reads keys out: it takes only `INFO` and `CONFIG GET` output.

*Prompts.* A seeded pool of 4,096: 64 groups of 64, each about 2,800 characters (22 blocks), 16 blocks shared. Every arm draws the same sequence; the pool's sha256 is recorded. The endpoints file names the payload's `model_name` (`resolveMetricModelName`, `cache_metrics.go:1176`). At most 64 pods bypass the candidate stage (`algorithms/candidates.go:50`).

#### (2) How decisions arrive

**S3-C. Arrivals.**

| Option | For | Against |
|---|---|---|
| (a) Open-loop Poisson: decisions at R, no-ops at R/2, seeded, shared by a cell's three windows in a round | No coordinated omission or lock onto the 50 ms ticker; pairing removes arrival noise | Bursts queue in both arms |
| (b) Constant gaps | Least variance | Gaps dividing 50 ms keep one phase against scrapes |
| (c) Closed loop | Simple | Coordinated omission |

Chosen (lean, 2026-12-09): (a).

**S3-D. The rate.**

| Option | For | Against |
|---|---|---|
| (a) 16 a second per pod: 256, 512, 1,024 | About one A100's uncached prefill ceiling (5.11); low end of upstream's "thousands of QPS" | High for a real engine |
| (b) (a), and 100 a second where the loop keeps up | #3651's rate; routing CPU a few percent, so the result does not rest on the per-pod rate | 30 more windows |
| (c) 4 a pod | About one L4 | Decision p99 at 16 pods barely clears its 2,000 (2,560); no-op p99 falls under (1,280) |

Chosen (lean, 2026-12-09): (a). The earlier proposal took (b): 100 a second would have shown whether a result holds at #3651's rate, where routing uses only a few percent of the CPU; left out for the lean version chosen on 2026-12-09.

**S3-E. Where messages come from.** grpc-go starts one goroutine per stream (`server.go:1022-1040`); a new goroutine runs next (`proc.go:4881`); the network is polled after the run queues (`proc.go:3230`), by sysmon after 10 ms (`:6026-6043`); a sleep can be 1 ms late (`netpoll_epoll.go:102-110`).

| Option | For | Against |
|---|---|---|
| (a) A dispatcher goroutine in the test | Least code | Jumps queued work; late sleeps |
| (b) A sender on CPU 0 over loopback TCP; one goroutine per message (grpc: per stream), one writer goroutine replying, as grpc's | Messages cross the netpoller, as Envoy's do | About 250 lines; cross-process stamps |
| (c) A real ext_proc stream | Closest | Brings in the proxy path |

Chosen (lean, 2026-12-09): (b), the sender at `SCHED_FIFO` 50, never waiting for replies. **Judged: `t_ack − t_send`**, send to reply. Reported: `t_end − t_send`, `t_end − t_sched`, sender lag, and the parts (delivery, start, service `t_end − t_start`, return, `GetRoutingDelay`).

Stamps, on the sender's `CLOCK_MONOTONIC`: sender `t_sched`, `t_send`; test `t_recv`, `t_start`, `t_end` (after `selectTargetPod`, or at once for a no-op); sender's reader `t_ack`.

#### (3) How the CPU limit is represented

**S3-F. The representation.**

| Option | For | Against |
|---|---|---|
| (a) G: `GOMAXPROCS` and pinning, as M2 | Links to M2; no sudo | No throttling; automaxprocs never runs |
| (b) Q: a cgroup v2 quota, `GOMAXPROCS` from automaxprocs | The shipped condition; throttling counted | Needs sudo and systemd |
| (c) Q, `GOMAXPROCS` given | — | Skips the mechanism the gateway relies on |
| (d) Q and G in every cell | The quota's part everywhere | About +25 min over (e); M2 predicts it small |
| (e) Q everywhere; G only where the loop does not keep up (32 pods at 1 CPU, 64 at 2) | Tests M2's brackets where throttling is likeliest | No Q-G split elsewhere |

Chosen (lean, 2026-12-09): (b), at 1 and 2 CPUs. The test imports automaxprocs blank, as `cmd/plugins/main.go:36` does. Every window reports `nr_throttled` and `throttled_usec`. The earlier proposal took (e): G windows in the two cells where the loop does not keep up would have shown the quota's part, e_r = d_r(Q) − d_r(G), which M2 predicts is not resolved; left out for the lean version chosen on 2026-12-09.

**S3-G. Which CPUs.**

| Option | For | Against |
|---|---|---|
| (a) As M2, test on CPUs 2-3 | M2's layout | A 2-CPU quota never binds |
| (b) Test on 1-3; everything else on CPU 0 | Every quota has a spare CPU | CPU 0 loaded (K6); not M2's layout |
| (c) No pinning | — | Engine side competes |

Chosen (lean, 2026-12-09): (b).

**S3-H. How the quota is applied.**

| Option | For | Against |
|---|---|---|
| (a) A transient scope per window: `systemd-run --scope -p CPUQuota=100%\|200% -p CPUQuotaPeriodSec=100ms`, as the user; G uses `CPUWeight=100` | The quota where automaxprocs and kubelet look | Depends on systemd-run; probes check it |
| (b) A hand-written cgroup | Kubelet's files | More root writes |
| (c) `systemd-run --user` | No root | Needs lingering |

Chosen (lean, 2026-12-09): (a), Q scopes only, units `rf-m3-<window>`; sudo only for `systemd-run`, `systemctl stop`/`reset-failed`, `chrt` and `apt`.

#### (4) The cases

**S3-I. What "loop off" means.** Both arms run the loop through a 5 s warm-up.

| Option | For | Against |
|---|---|---|
| (a) The off arm closes `stopCh` | Stops the loop at its source | Also stops the PromQL worker, the collectors (they unregister) and three Redis loops; workers stay |
| (b) The fake engine closes the window's ports; fetches fail and back off (1, 2, 4, 8, 16 s; `cache_metrics.go:572-592`) | Arms differ only in scraping: nothing else reads the backoff state (`git grep podMetricsBackoff`) | A 50 ms tick and about 5 failed dials a pod remain, recorded |
| (c) Interval 3600000 ms | No stop step | No record written: reads take the `missing` branch, other code |
| (d) Never start the ticker | — | As (c) |

Chosen (lean, 2026-12-09): (b). The off arm sets `AIBRIX_ROUTING_METRIC_STALE_THRESHOLD_MS=600000`, keeping warm-up records fresh; the override changes which branch an old record takes, not the work of a read. The earlier proposal added a fourth window closing `stopCh` at 32 pods and 1 CPU; its difference from (b) would have shown the Redis loops' and collectors' part; left out for the lean version chosen on 2026-12-09.

**S3-J. Pod counts, and the dose of #3818.**

| Option | For | Against |
|---|---|---|
| (a) M2's brackets: 16 and 32 pods at 1 CPU; 32 and 64 at 2 | #3818's counts | Says nothing about #3818's saving |
| (b) A pod grid (8-32 at 1 CPU, 16-64 at 2), reading #3818 at N(1 − s) | A dose-response curve | Pods also change routing load and cost, so N(1 − s) is not #3818's case; about +1 h 30 |
| (c) (a), plus where the loop keeps up a window at 62 ms: 19 % fewer scrapes, the worker-sample share of changes 1-3 (#3818) | Only loop CPU changes; an upper bound for changes 1-3, since the worker is not all of the loop's CPU | Rarer bursts, not shorter |

Chosen (lean, 2026-12-09): (a), the four bracket cells.
- "Keeps up": at least 99 % of target in M3's on windows; "does not": under 90 %; else "partly". Labels differing from M2's are reported.
- The earlier proposal took (c): the 62 ms windows would have given an emulated upper bound for changes 1-3 where the loop keeps up, never a saving (5.17); left out for the lean version chosen on 2026-12-09. No dose was planned where the loop does not keep up: there #3818 would change scrapes a second and record age, not CPU contention.

**S3-K. The payload.**

| Option | For | Against |
|---|---|---|
| (a) Upstream's sample | #3818's payload | Rendered, not scraped |
| (b) The captured body | Real | Mixes payloads in a comment |
| (c) Both | — | Twice the time; M2 saw no difference |

Chosen (lean, 2026-12-09): (a), uncompressed; sha256 and encoding checked.

#### (5) Windows, rounds and statistics

*A window* (from t0, the test's ready signal): warm-up [t0, t0+5 s], loop on, messages at the rate; the off arm's ports closed at t0+5 s; settling to t0+7 s; guard band to 7.2 s; **window [t0+7.2, t0+47.2 s]** (40 s), counting messages scheduled in it; guard band to 47.4 s; drain up to 5 s, then fetch failures gathered, record ages read, stamps written, the stderr file read and removed, then `sync`, so the window's own disk writes are written back before the next t0 (its duration recorded). No periodic harness goroutine runs from 7.0 to 47.4 s except P1's spinner. At most 52.4 s a window from t0, plus start-up.

Decided on 2026-12-10, in both arms:
- Redis gets `FLUSHALL` before every window. M3's own Redis runs on CPU 0, with Debian's `redis-server.service` stopped.
- The engine's close must end within [5.000, 5.100] s of t0, else K1 stops the session.
- A timed `sync` runs once more in the warm-up, right after the runner's K1 checks (`warmup_sync_ns`). It writes the start-up's journal entries (`sudo`, `systemd-run`, `chrt`) to disk there rather than by writeback inside the window.
- From the first guard read until the drain, the runner writes only to tmpfs (its progress lines, the engine's and Redis's logs). These reach disk in the drain, before the drain's `sync`.

*Rounds.* 5, outermost, then limit, then pods. A cell runs two off windows and one on. The order of a cell's three windows in a round (the on window first, second or third) is shuffled from a recorded seed, fixed in the runner and verdict script before the session; a two-sided sign test of first versus last off window over the 20 main cell-rounds is reported as a position check, not a gate. A voided round of a cell is re-run once, whole, at the end, same seed; a case is judged only on 5 complete rounds.

**S3-L. Percentiles.** Nearest rank; q is judged in a window only if n(1 − q) ≥ 20.

| Option | For | Against |
|---|---|---|
| (a) p50, p99, shares above 1 and 2 ms judged; p99.9 where n ≥ 20,000; maximum reported | What #3651 and #3654 asked for; shares hold at any n | No p99.9 at 16 pods, nor for no-ops below 64 pods |
| (b) (a) with 80 s windows | p99.9 for decisions everywhere | About +2 h |
| (c) p50 and p99 only | Fewer tests | Misses rare throttling and GC-assist stalls |

Chosen (lean, 2026-12-09): (a) without judging p99.9: p50, p99 and the shares above 1 and 2 ms; the maximum reported; each arm's GC cycles, pause and assist CPU beside each verdict. Judged, p99.9 would have tested the tail beyond 1 in 1,000 in the cells with n ≥ 20,000; left out for the lean version chosen on 2026-12-09.

**S3-M. Combining rounds.** (a) One value per window; median over rounds with range; verdicts on per-round paired differences. (b) A pooled and (c) a block bootstrap: rejected, since a window's decisions are not independent and 5 rounds gain little. Chosen (lean, 2026-12-09): (a), as S3-N (b) assumes. Pooled p99.9 and maximum are descriptive.

#### (6) What counts as an effect

Fixed here and in the verdict script, committed with synthetic-input tests before the session. Per case, quantity and round r: base_r = (off1_r + off2_r)/2; d_r = on_r − base_r; q_r = on_r / base_r; aa_r = |off1_r − off2_r|.

**S3-N. The criterion.**

| Option | For | Against |
|---|---|---|
| (a) on_r above both off windows in all 5 rounds, and median d_r above max aa_r | Chance (1/3)^5 ≈ 0.4 % with shuffled positions | A trivial effect counts |
| (b) (a), and median q_r ≥ 1.10 for latencies or median d_r ≥ 0.1 percentage points for shares | Rules out trivial effects | Two thresholds to defend |
| (c) Median p99 d_r ≥ 1 ms | Simple | No noise check |

Chosen (lean, 2026-12-09): (b). Verdicts: *not judged* (max aa_r / base_r above 20 % at p99 or 10 % at p50, max aa_r above 0.1 percentage points for a share, or under 5 complete rounds); *effect*; *no effect resolved* (with the largest d_r and aa_r).

- *Primary family*: decision p99 at the four bracket cells, four tests. Each has at most a (1/3)^5 = 1/243 ≈ 0.41 % chance of a false effect, with shuffled positions; for the family at most 4 × 0.41 % ≈ 1.6 %.
- *Secondary, judged and labelled so*: decision p50 and the decision shares above 1 and 2 ms at the four cells, 12 tests: at most 12 × 0.41 % ≈ 4.9 % chance of a false secondary effect.
- *Reported, no verdict*: the no-op message's figures, p99.9 where n ≥ 20,000, the maxima.
- The earlier family of 12 also held the decision share above 2 ms, which would have made a rare-stall effect a primary result, and no-op p99; both left out of the primary family for the lean version chosen on 2026-12-09 (the share is judged as secondary, the no-op only reported).
- *Bands for median p99 d_r*: under 0.1 ms negligible (about 0.5 % of the 19 ms TTFT; #3651 quoted separately); 0.1-1 ms up to about 5 %; 1 ms or more visible. No-op figures carry no verdict and no band.
- *A negative d_r* is reported as such (likely idle-CPU wake-up; `cpuidle` in `meta.txt`); nothing is subtracted. If over half of d_r is service time, it is stated as such.

*Controls*:
- *N1, A/A*: the two off windows of each round.
- *Harness floor*: off-arm no-op p50 under 0.1 ms, else "negligible" is unresolvable.
- *P1, a known delay*: 1 CPU, 16 pods, loop off, a goroutine spinning 5 ms every 50 ms; p99 should rise about 4.5 ms. Rounds of three windows (off, P1, off, shuffled). One gate round runs first and stops the session if p99 rises less than 2 ms (K8); 4 rounds run last: 15 windows. Decided on 2026-12-10: a void gate round (K9-K12) is re-run at once, once. If the re-run is void too, the session stops with its own reason, as a harness fault, not as K8. P1 fails if, over its 5 rounds, S3-N (b) does not give an effect at p99 with median d_r of at least 2 ms.
- *N3, the same load outside the process* (M2's binary scraping from CPU 3 against a second engine while M3's test ran with the loop off) would have bounded how much of an effect comes from shared CPU, caches and memory rather than from inside the process, and blocked an upstream sentence when at least half the main cell's; left out for the lean version chosen on 2026-12-09. Without it, nothing separates an effect of the loop's in-process work from the extra work of the fake engine and loopback on CPU 0, which Redis shares. Redis's run delay by arm is reported instead, and the upstream preface says so. Redis at `chrt -f 40`, below the sender, would keep it from queuing behind the fake engines; not taken, as a change beyond the lean version.
- *A GOGC diagnostic* (32 pods, 1 CPU, `GOGC=off`) would have bounded GC's part in an effect; left out for the lean version chosen on 2026-12-09. GC figures are still reported beside each verdict (S3-L).

#### (7) Not covered

The proxy path (Envoy, headers, body parsing, rate limiting, request counting, logging, gRPC framing); the streaming load (only each chunk's wait); real engines, end to end; informers, a larger live heap (fewer GC cycles for the same allocation; live heap reported), non-empty running-request hashes, KV-event ingestion, Prometheus scraping the gateway; other strategies, rates, intervals (1,000 ms, #3295), pod counts, payloads, `cpu: "4"`, non-integer limits, `cpu.max.burst`, other CFS periods, the static CPU manager, Go 1.25's `GOMAXPROCS`; any implemented #3818 saving.

**S3-O. The grid.**

| Option | Windows | Session |
|---|---|---|
| (a) Q at the 4 bracket cells (+62 ms at the 2 that keep up, +`stopCh` at 32@1); G at the 2 that do not; 100 a second at the 2 that keep up; prefix-cache. P1 15, N3 15, GOGC 9 | 135 + 39 = 174 | about 2 h 30, +20 min set-up, +15 min re-runs (10 %): about 3 h 05 |
| (b) (a) without 100 a second and GOGC | 135 | about 2 h 30 |
| (c) (a) and least-request | 309 | about 5 h |
| (d) (a) with G in all 4 cells | 204 | about 3 h 30 |
| (e) S3-J (b)'s grid in Q, G at the brackets | about 280 | about 4 h 35 |
| (f) Lean: Q at the 4 bracket cells, prefix-cache, 16 a second; P1 15 | 60 + 15 = 75 | about 1 h 05 measuring; about 1 h 50 in all |

Rows (a)-(e) give, as proposed earlier, measuring time with set-up and re-runs, without the idle wait or the separate smoke run; on that basis (f) is about 1 h 30. Costs in the option tables are against the earlier grid, S3-O (a); against (f), least-request adds about 52 min and 80 s windows about 50 min.

Chosen (lean, 2026-12-09): (f). The earlier proposal took (a). What each piece of (a) left out would have shown is recorded under its own decision (S3-D, S3-F, S3-I, S3-J, S3-L, S3-N, Controls, How it runs); each was left out for the lean version chosen on 2026-12-09.
- Main windows: 4 cells × 5 rounds × 3 windows = 60. P1: 5 rounds × 3 = 15. In all 75.
- Measuring: 75 × about 52 s ≈ 65 min, start-up not counted, P1's gate round included.
- Session: set-up 20 min + opening self-check about 5 min + idle wait up to 10 min + 65 min + re-runs 10 % of 65 ≈ 7 min = 107 min, at most about 1 h 50 (about 1 h 40 if the machine is idle at once).

**How it runs.** One detached session (`bootstrap.sh` step `m3`) on a rented n2-standard-8 (4 CPUs, one thread per core, Debian 12, kernel 6.1, cgroup v2); the VM is deleted after it.
1. Set-up: `apt install redis-server`; C1-C7; go1.22.6 sha256-checked; build with `-trimpath`; helper tests.
2. *The opening self-check, not a result; it stops the session on failure.* V1, V2, V4 and V5, then one short round at 4 pods, Q at 1 CPU: three windows with a 5 s counting interval (about 17 s each with warm-up and drain; two off, one on), with K1-K7 and K9-K12 applied. In the self-check any of them, a void included, stops the session, except K12's p99.9 part, which 480 messages cannot resolve. It exercises Redis, the FIFO sender, port close and reopen, the stderr file and its removal, and the trap's clean-up, after which C4 is checked again. Its lines are kept in the raw files, marked as self-check, and enter no table.
3. Idle wait up to 10 min; P1's gate round; the main rounds; P1's last 4 rounds; re-runs.
- *Cost*: about 1.8 h × $0.39 an hour ≈ $0.70 (us-central1 list price, unchecked; the owner checks it). One full repeat would bring it to about $1.40; a session stopped in its self-check costs about 25 min, about $0.16.
- *If it fails*: any stop (a C, V or K check, in the self-check or later) allows one repeat of the session, after a fix where the stop came from a harness fault (K1, K3, K5 or K11 from a bug, crash or misread probe); a session stopped in its opening self-check does not count as that repeat. V4 failing, K6 in both sessions, or P1's gate failing in both ends M3, recorded in `WORKLOG.md`. A third session needs the owner's go-ahead.
  - Decided on 2026-12-10: "P1's gate failing" means a K8 fail, a gate round judged and p99 rising less than 2 ms. A gate round void twice (K9-K12) stops the session with its own reason and is a harness fault. It allows the one repeat after a fix and does not count toward ending M3.
- A separate smoke run before the measurement run would have found harness faults on a VM thrown away, before any measurement; left out for the lean version chosen on 2026-12-09. The self-check stops the session instead.

**New code, and what is reused.**

| Piece | Status |
|---|---|
| `bench/scrape/routeloop_test.go` (copied in as `pkg/plugins/gateway/zz_rf_route_loop_test.go`), 2,506 lines with its helper tests | New; core module; blank-imports `go.uber.org/automaxprocs` (at `20865462` only `cmd/plugins/main.go:36` does); builds its Server with `NewServerWithOptions`; helper tests include zero allocation on the per-message path |
| `bench/scrape/routesender` (copied in as `rf-route-sender/`): `main.go` 678 lines, `clock_linux.go` 22 and `clock_other.go` 21, tests 607 | New; core module |
| `bench/scrape/routeengine` (copied in as `rf-route-engine/`): `main.go` 393 lines, tests 446 | New; core module (decided on 2026-12-10). It is M2's fake engine with what the off arm needs: one server per pod port, so one port can be closed with its connections; `/close` at a given time and `/open`; per-port response counts; `/stats` with M2's fields and those counts |
| `bench/scrape/run-route-loop.sh`: scopes, `chrt`, Redis, the stderr file, shuffled order, self-check, re-runs, trap | New, from M2's runner; no log reader |
| `bootstrap.sh` step `m3`, C checks, cleanup | Added |
| `harness/routeloop.py`: table, verdicts, upstream sentences, tests | New; committed before the session |
| M2's `rf*` helpers | Copied unchanged |

**For the implementation.** The sender uses `clock_nanosleep(TIMER_ABSTIME)`, `GOGC=off`, no per-message allocation, and `sudo -n chrt -f -a -p 50` after start, since whether `--scope` takes scheduling settings was not checked. Decided on 2026-12-10: the same `chrt` runs a second time before `RF_READY`, because `chrt -a` sets the threads one by one: a thread cloned during that walk by a thread not yet set would stay `SCHED_OTHER`. K1 checks every thread. Test stamps go to a pointer-free array sized before the warm-up. The runner reads `cpu.stat`, `schedstat`, `/proc/stat` and Redis `INFO` on CPU 0; `runtime/metrics` and `getrusage` are read in the guard bands. Seeds: round × 10000 + GOMAXPROCS × 1000 + pods + 100000 × case code (0 main, 1 P1, 2 self-check; the self-check is round 1, P1's gate round is round 1).

**Checks.** Thresholds fixed here; exit codes as M2.

*Before the build, stop on failure:* C1 cgroup2 at `/sys/fs/cgroup`; C2 `cpu` in `cgroup.controllers`; C3 `sudo -n`, `systemd-run`, `systemctl`, `chrt` work; C4 no `rf-m3-*` unit; C5 `sched_cfs_bandwidth_slice_us` recorded; C6 no ancestor quota; C7 `redis-cli ping` answers. Decided on 2026-12-10, C6:
- It is checked at set-up on `system.slice`, and again after V1 on every ancestor of the actual scope.
- A missing `cpu.max` counts as no quota: on systemd 252, `system.slice` has none until a unit needs the cpu controller.
- A `cpu.max` that exists must start with `max`.

*Probes, in the self-check, stop on failure:*
- V1, V2: Q at 100 % and 200 %: right cgroup and `cpu.max`, `cpu.max.burst` 0, automaxprocs setting `GOMAXPROCS` 1 and 2, CPUs `1-3`, uid not 0.
- (V3 probed a G scope; it was left out with G for the lean version chosen on 2026-12-09.)
- V4: Q with `GOMAXPROCS=3` and three spinners for 3 s: 1.00 ± 0.05 and 2.00 ± 0.05 cores, throttled in at least 90 % of periods.
- V5, recorded only: in V4 at 100 %, run delay grew at least 1 s.

*Per window, stop on failure:*
- K1: set-up not as specified, from the stderr file's lines before the first decision (klog's and automaxprocs's start-up lines and the test's `RF_SETUP` line, which the test writes to stderr): cgroup, `cpu.max`, `GOMAXPROCS` (`maxprocs: Updating GOMAXPROCS=<n>: determined from CPU quota`); CPUs, uid; `AIBRIX_*` set, strategy; payload sha256, plain encoding; threshold 5.05 s, or the off override; `pod blacklist disabled` (`gateway_blacklist.go:45`, logged only by a Server from `NewServerWithOptions`); `load-balance capacity warm-up disabled` (`load_balance.go:496-502`); `Connected to Redis` (`utils/redis.go:95`) and `Initializing running-requests liveness heartbeat` (`cache_init.go:554`). Also, from the runner rather than the file: sender `SCHED_FIFO` (`chrt -p`); the test's fd 2 (`readlink /proc/<pid>/fd/2`) is `/dev/shm/rf-m3-<window>.log`, and `stat -f -c %T /dev/shm` gives `tmpfs`. Decided on 2026-12-10, K1 also requires:
  - the whole freshness line, `KV routing freshness threshold=5.05s source=default refresh=50ms fetch_timeout=5s`, or `threshold=10m0s source=env` for the off override;
  - the start-up lines for `AIBRIX_POD_METRICS_WORKER_COUNT` 10 and `AIBRIX_POD_METRICS_JOB_QUEUE_SIZE` 100;
  - the sender's hello seed equal to `RF_ROUTE_SEED`;
  - the engine's close ending within [5.000, 5.100] s of t0.
- K2: after warm-up, a pod lacks a KV record or has one older than 1 s, or a capacity record is positive. Decided on 2026-12-10: read at t0+4.9 s, with ages on Go's clock (`time.Since` of the record's timestamp); the drain's ages are recorded.
- K3: not exactly one `RF_ROUTE_LOOP` line. Decided on 2026-12-10: K3 also fires if there is no `RF_READY` within 60 s, or if the test's timeline does not complete.
- K4: engine or Redis gone, or an on window had a fetch failure. Decided on 2026-12-10: fetch failures and rejections (K10) are gathered at t0+4.9 s and in the drain, so K4 and K10 cover [4.9 s, drain], which contains the window.
- K5: a scope left after the window.
- K6: CPU 0 busy more than 0.8 of a core.
- K7: usage above quota × 1.02, or cgroup usage and `getrusage` differ by more than 5 %.
- K8: P1's gate failed.

*Per window, void the window (re-run rule applies):*
- K9: an off window had a successful scrape on M3's ports. Decided on 2026-12-10: any response the engine finishes on the window's ports between the first guard read and the drain, counted per port.
- K10: any off-arm rejection, or a non-`stale` on-arm one; on-arm `stale` rejections are a result.
- K11: an error or no target, a negative stamp difference, messages lost, or one unfinished after the drain. Decided on 2026-12-10: also the test's reader still running at the deadline plus 1 s.
- K12: sender lag p99.9 (nearest rank at any n; S3-L's rule on n applies to verdicts only) above 200 µs, on-arm lag p99 over 20 µs above its round's off windows, or overload (over 5,000 unacknowledged, or one older than 5 s). Decided on 2026-12-10: the cross-window part is read as lag p99(on) − max(off1, off2) > 20 µs, and it is not applied to P1's rounds.

*Recorded only:* steal and other processes' CPU on CPUs 1-3 (kworker and jbd2 included); `Dirty` and `Writeback` from `/proc/meminfo` at t0+7.2 and t0+47.2 s; Redis's run delay per window (`/proc/<redis-pid>/schedstat`, second field), by arm; `prefix_cache_route` lines per decision, by arm; the off arm's own CPU and remaining loop work; decisions over 100 ms service (possible Redis fallback); send gaps; allocations and live heap. Decided on 2026-12-10: a runner read block that starts or ends outside its guard band is recorded only (`band_a_ok`, `band_b_ok`, shown in the table). It neither stops nor voids the window.

*Trap:* on any exit, stop the engines, Redis and sender; if a stderr file remains, copy its lines before the first decision and its last 200 lines into the raw files, then remove it; stop and reset every `rf-m3-*` scope; re-check C4.

**What is reported.** `results/scrape/m3-20865462/`: raw lines; stamps; `meta.txt`. Decided on 2026-12-10, the stamps:
- are those of the counted messages only, gzipped, one file per window (`stamps/<window>.csv.gz`). About 45-55 MB in all was estimated; the run's 78 files hold 79,042,940 bytes;
- are committed with the other result files, so the table can be recomputed from the repository alone. Keeping them only in the run's archive was rejected for that reason.

`meta.txt` holds the commit, versions, machine, `cpuidle`, clock source, layout, seeds, orders, verdict-script commit and the klog arrangement. There is also a script-made table of medians (lowest-highest), verdicts, bands, parts, GC, loop share of target, record ages, CPU, throttling and Redis figures.

**What would go upstream, by outcome.** The script fills these in; the owner edits and posts. Each has a preface: in process, S3-A's decision, loop off by closing the pods' ports, Redis on loopback sharing CPU 0 with the fake engines (its run delay by arm), blacklist and warm-up off, klog as shipped to a file on tmpfs; open loop, 16 a second per pod, send to reply; 5 shuffled rounds of 40 s; `20865462`, n2-standard-8, go1.22.6, the sample uncompressed; a 1 (2) CPU quota, automaxprocs; a lower bound without headers, counting, Envoy or streaming; the log goes to tmpfs, not a container's pipe.

- *O1, effect where the loop does not keep up*: "With the loop scraping {32} pods under a 1-CPU quota, routing decisions had p99 at least {on} ms against {off} ms with its scrapes failing (the pods' ports closed) ({…} rounds, …); each ext_proc message waited {no-op} ms at p99 against {off} ms (reported, not judged). The proposed changes in #3818 would raise scrapes a second and lower record age in this cell, not this latency: here the lever is the CPU limit or the refresh interval (#2569)."
- *O2, effect where it keeps up*: the on-off figures. Decided on 2026-12-10: a cell whose loop only partly keeps up (S3-J) is grouped with O2, and its draft says "partly keeps up".
- *O3, no effect resolved*: "Within the hops M3 times, we found no difference in routing latency beyond the noise between two loop-off windows: …, at most {max d} higher in any round. Per-message wait: {…} (reported, not judged)."
  - Decided on 2026-12-10: this sentence does not fit two cases.
    - A primary case has on above both off windows in all 5 rounds and median d_r above max aa_r, and fails only q ≥ 1.10. Its difference is then beyond the A/A noise, only below the threshold.
    - Every judged d_r is negative. "At most {max d} higher" would then print a negative number.
  - For these, the table's verdict row names the failed condition (for example "no effect resolved (median q_r under 1.10)") and the largest d_r as it is. The O3 draft keeps the plain sentence and adds, after it, a note to check the wording before use, naming the cell or the largest d_r. The sentence for such a case is worded only if the case occurs.
- *O4, effect only in a secondary quantity* (decision p50, decision shares above 1 or 2 ms): the figures, unexplained unless parts, throttling or GC show a cause.
- *O5, nothing posted* if P1 fails or no primary case is judged; `WORKLOG.md` records it.

**Resting on reading only.** The scheduler and timer claims; that closed ports only back scraping off; no `c.mu` writer with static discovery and the blacklist off; collectors not gathered in a window; throttled time in run delay (V5); kubelet's 100 ms period; the per-pod rate; that klog writes one unbuffered blocking `write(2)` per line (klog v2.130.1 `klog.go:417, 856-888`; go1.22.6 `os/file_unix.go:105-121, 178`); that tmpfs pages see no writeback workers (Linux v6.1 `mm/shmem.c:1362-1372`); how containerd-shim reads a container's pipe, and the cost of a tmpfs write against a pipe write (neither read).

**Details of the implementation.** These go beyond what was confirmed on 2026-12-09 and what was decided on 2026-12-10, which is marked in place above. Both groups were confirmed on 2026-12-10 as coded (`9c4439f`, `9a5669b`, `bcc4d33`); any can change later without changing the protocol above.

5.18's own details:
- S3-Q (c): stderr to a file on tmpfs, no reader; K1's check that fd 2 is that file on tmpfs.
- S3-M (a), which S3-N (b)'s per-round definitions assume.
- The secondary family: decision p50 and the shares above 1 and 2 ms, 12 tests, at most about 4.9 %.
- The share's noise rule: not judged if max aa_r is above 0.1 percentage points.
- P1's pass rule: an effect at p99 with median d_r of at least 2 ms over its 5 rounds; the gate's 2 ms.
- The opening self-check's size (4 pods, Q at 1 CPU, three windows of 5 s) and its stop rule (any C, V or K failure, a void included, except K12's p99.9 part).
- The single-session failure rule: one repeat, a stop in the self-check not counted; a third session on the owner's go-ahead.
- `sync` at the end of each drain, and `Dirty` and `Writeback` recorded at t0+7.2 and t0+47.2 s. The warm-up's timed `sync` was decided on 2026-12-10 (window timeline, above).
- The check thresholds C1-C7, V1-V5 and K1-K12 as written, carried from the earlier proposal (the additions marked 2026-12-10 excepted).
- Redis at `chrt -f 40`: not taken.

What is recorded and how values are computed:
- The clock: one `CLOCK_MONOTONIC` reading paired with Go's clock per process, then Go's clock with that offset (the pair's gap recorded).
- `t_recv` and `t_ack` are stamped once per read and shared by every message decoded from that read.
- The span to the reply ends at routing: the request context is deleted after the reply is queued.
- `runtime/metrics` values are differences between the two guard reads. The CPU classes are as of the last completed GC. Histogram buckets with infinite bounds are left out.
- P1's spinner spins 5 ms from its actual wake-up and records its bursts, spin time and latest wake-up. These are recorded only.
- `harness_heap_bytes`, a lower bound on the harness's own heap, is on each result line.
- With upstream's sample, load-balance reads every record but never changes the choice (`vllm:kv_cache_usage_perc` 0.9655 against the critical free fraction 0.10, `load_balance.go:215-235`). This is recorded in `meta.txt` and the table, not in the upstream preface.
- The outcomes' order:
  - O5 alone if P1 does not pass or no primary case is judged;
  - otherwise O1 or O2 for each primary effect;
  - with no primary effect, O4 if any secondary effect, else O3.
- How the script reads 5.18's definitions:
  - "max aa_r / base_r" is the maximum over rounds of aa_r / base_r;
  - S3-L's rule on n applies to all 15 windows of a case;
  - the harness floor is the largest no-op p50 of a cell's 10 off windows;
  - the loop's label comes from all 5 on windows;
  - "mostly service time" means service p99's median d_r above half of decision p99's;
  - the position check is on decision p99, first against last off window;
  - the self-check and P1 take their positions from the same `route-order.txt`.

### 5.19 The pull requests for #3818: how each is prepared, and the first one

Status: **confirmed on 2026-12-10: P1-A (a), P1-B (a), P1-C (a), P1-D (a), P1-E (a), and the particulars of P1-F. The first change and its tests are built on an export of `5303a54b` and checked there (`WORKLOG.md`, 2026-12-10). They are one commit in the fork, `90497457`, on `5303a54b`, pushed to the fork. P1-D ran on 2026-12-10 and its result is placed (`results/scrape/pr1/`, under P1-D below). P1-E ran on 2026-12-11 and passed: both states valid, no difference (`results/gateway-export/pr1/`, section 5.20). The pull request is open since 2026-12-11, 03:04Z, as vllm-project/aibrix#3828, at the head `90497457`, ready for review.** The implementation of section 5.17's item, in the four pull requests agreed on vllm-project/aibrix#3818 (`WORKLOG.md`, 2026-12-10). This section sets how each pull request is prepared and holds the options for the first one, P1-A to P1-E, with the particulars of P1-F. Each later pull request gets its options here when its turn comes.

*Amended on 2026-12-12:* the pull request's head is now `f93b2311`, one commit on `5303a54b`, in place of `90497457`; see "The second review round, 2026-12-12" below.

**What was read first.** On 2026-12-10: upstream through `gh api`, the code with `git show` at `20865462` in the fork.

- Upstream main is at `5303a54b`, 15 commits after `20865462`. Under `pkg/metrics` and `pkg/cache` only `pkg/metrics/engine_fetcher.go` and its test changed between the two (#3593). The two files the first change touches, `pkg/metrics/types.go` and `pkg/metrics/custom_metrics.go`, have the same blob at both commits, and so do `go.mod` and `go.sum`. Line numbers below are those of `20865462`.
- `CONTRIBUTING.md`, the pull-request template and `AGENTS.md` at `5303a54b` are byte-identical to the copies last read.
- The fork's `main` is at `1d3b1b00`, so it is synced to upstream main before a branch is cut.
- #3653 is still open (head `96ef681e`). In `custom_metrics.go` it adds an import, rewrites the `var` block (two variables are added, and `gofmt` realigns the rest), inserts new code directly before `SetHistogramMetric` and directly after `EmitMetricToPrometheus`, and adds lines to `DeleteEngineMetricFromPrometheus`.
- Two merged upstream pull requests are the pattern for the evidence.
  - #3455, the last change on this path: tests that compare the new parse with the full parse on the engine payload and on generated inputs, deliberate bugs that those tests catch, main and the branch alternated for the timings.
  - #3775, a refactor with identical output: a verbatim copy of the old function as the reference, compared by `math.Float64bits`; a test under `-race`; a fuzz target; interleaved rounds at `-cpu=1,2,4`. It reports cluster verification as `not_required`, on a waiver that a maintainer gave in its issue. #3818 has no such waiver.

**The four pull requests.**

| | Change | Where, as the issue names it | Waits for |
|---|---|---|---|
| 1 | The bucket bounds parsed once per histogram export | `GetPercentile` (`pkg/metrics/types.go:182`), `histogramCollector.Set` and `EmitMetricToPrometheus` (`custom_metrics.go:361`, `:461`) | Nothing |
| 2 | The one-engine merge without the copy | `mergeFamilyEngines` (`pkg/metrics/engine_series.go:48`) | Nothing; it shares no file with 1 |
| 3 | The label cache | `buildMetricLabels`, `orderedGaugeLabelValues` (`custom_metrics.go:535`, `:199`) | #3653: based on it while it is open, rebased onto it if it merges or changes first |
| 4 | The reuse of unchanged families | `parseFamilies` (`pkg/metrics/family_filter.go:38`) | The other three; it goes last, on its own |

Each pull request refers to the issue as "Part of #3818". A closing keyword in the first one would close the issue at its merge, with three still to come.

*Decided on 2026-12-10:* pull requests 2 to 4 are deferred. Only the first is prepared now; the others are taken up after it is opened, at the pace of upstream follow-ups. The issue is told so when the first pull request is linked there, so that the claim does not stand without a word. The alternative, to prepare all four in this checkpoint, was not taken: the third waits for #3653 in any case, and the fourth needs more evidence than the first.

*Amended on 2026-12-15:* the first is merged and the second is taken up; its options are in section 5.22. The third still waits for #3653, which is open.

*Amended on 2026-12-16:* the second is merged too, as #3893. The third and the fourth are not started, and #3653 is still open.

*Amended on 2026-12-19:* the third is taken up while #3653 is still open; its options are in section 5.23. The option recommended there needs no base but main, which is not what the table above says, so the issue is asked before anything is built. The maintainers answered the same day: that option, on main, independently of #3653.

*Amended on 2026-12-22:* the third is merged too, as #3973 (section 5.23, "As merged"). The fourth is not started.

*Amended on 2026-12-22, after that merge:* the fourth is taken up; its options are in section 5.24. The reference copies in the tests of the first two changes, which were to leave in the last pull request of the series, are P4-F there.

**How each pull request is prepared.** One at a time, in the order above.

1. The options for the change are written here, and one of each is chosen.
2. The change and its tests are built on an export of the base commit (`git archive`), outside the fork, and checked there: the package's tests, the same under `-race`, the fuzz target, `gofmt`, `go vet` and `golangci-lint` at upstream's version.
3. The change is reviewed line by line before it is committed.
4. In the fork: `main` is synced to upstream, a branch is cut, the change is applied as a patch and committed once with a sign-off, and the branch is pushed to the fork on GitHub.
5. The numbers before and after are measured (P1-D), then the live-cluster evidence is produced (P1-E). Each run starts on its own go-ahead.
6. The pull-request text is drafted from that evidence; the pull request is opened and linked in #3818.

*Decided on 2026-12-10:* the pull request is opened once P1-D and P1-E are done, ready for review, and not as a draft before them. A draft would have run upstream's CI on `linux/amd64` earlier and would have let the machine fetch the head from the upstream repository (`refs/pull/<N>/head`). It was not taken: the pull request is to be complete when it is opened. So the machine fetches the head from the fork, and the fork's address stays out of the tracked results.

**What one histogram export does today.** By reading at `20865462`.

- `GetHistogramValue` (`pkg/metrics/utils.go:199`) keys each bucket by `fmt.Sprintf("%f", bound)` (`:212`).
  - The infinite bound's key is `+Inf`. `%f` keeps six decimals, so bounds that print alike share one key, and the later bucket's count replaces the earlier one's.
  - It is the only code outside tests that builds a `HistogramMetricValue` with buckets (`engine_fetcher.go:867`). `ParseHistogramFromBody` (`utils.go:43`), which keeps the `le` text as the key, has no caller outside tests.
- `EmitMetricToPrometheus` (`custom_metrics.go:461`) exports a histogram with `SetHistogramMetric` and then calls `GetPercentile` for 50, 90 and 99 (`:481` to `:495`). A percentile that returns an error has its gauge deleted.
- `GetPercentile` (`types.go:182`), on each call:
  - the key `+Inf` is the infinite bucket; every other key goes through `strconv.ParseFloat`, and the first key that fails ends the call with that error (`:195` to `:208`);
  - the buckets are sorted by bound with `sort.Slice` (`:210`);
  - the total is `Count`, or the largest bucket count where `Count` is missing or smaller (`:215`); a total of 0 is the error "histogram has no observations" (#3290);
  - then it interpolates inside the first bucket that reaches the target.
- `histogramCollector.Set` (`custom_metrics.go:361`) trims and parses each key, skips a key that fails and a negative count, and puts the rest into a `map[float64]uint64` (`:366` to `:377`).
- So one export parses every key but `+Inf` four times and sorts the buckets three times. `GetPercentile` matches `+Inf` as text, so that key is parsed once, by `Set`.
- *The two readers do not treat every key alike.* Checked by running `strconv.ParseFloat` on each kind of key, with go1.27.5.

  | Key | `GetPercentile` | `Set` |
  |---|---|---|
  | Printed by `%f` | Parsed | Parsed, to the same number |
  | `+Inf` | Matched as text: the infinite bucket | Parsed, to an infinite bound |
  | With spaces around it | An error, so no percentile | Trimmed and parsed |
  | Not a number | An error, so no percentile | That bucket is skipped |
  | Infinity spelled another way (`Inf`, `+inf`) | A bucket whose bound is infinite, interpolated like a finite one | An infinite bound |

  Keys of the last three kinds cannot come from a scrape. They can come from a caller that builds the value itself: the three functions are exported, and one of upstream's tests passes the key `"1"` (`custom_metrics_test.go:342`).
- *Where today's result depends on the order in which Go walks the map.* The iteration order of a map is not fixed, and `sort.Slice` is not stable (`sort/slice.go`).
  - Two keys that parse to the same bound, such as `"1"` and `"1.0"`, or `-0.000000` and `0.000000`: the percentiles and the bucket's count can differ from one call to the next.
  - A key that parses to NaN: the sort has no single result.
  - Several keys that do not parse: which error text comes back.
  - Upstream's sample (21 histogram series, 314 buckets) and the two captured payloads (19 series, 304 buckets each) have no two bounds that print alike under `%f`, and no negative or zero bound. This was checked with an ad-hoc script, not a function of this repository.

**What "unchanged" means for this change.**

- For every histogram value whose result today does not depend on map order:
  - the three percentiles are the same bit for bit, or the same error;
  - the stored bucket map, count and sum are the same;
  - the same gauges are set or deleted, and the series a registry gathers after the export are the same.
- For the values of the paragraph above, the result is one of those today's code can give.
  - This rests on how the change is made: today's parse and sort run once, unchanged, and all four readers use that one result.
  - The tests check part of it: error against no error, an error text that one of the keys gives, and each stored count being the count of a key with that bound. They do not compare a percentile whose value depends on map order.
- `GetPercentile`, `SetHistogramMetric` and the type of `Buckets` keep their signatures, and the `%f` keys stay, as the triage asked.

**P1-A. Where the one parse lives.**

| Option | For | Against |
|---|---|---|
| (a) In the export call. A function inside `pkg/metrics` parses and sorts the buckets once. The three percentiles and the histogram's bucket map are computed from its result. `GetPercentile` keeps its signature and calls the same function | No stored state: nothing to keep in step with `Buckets`, and nothing shared between goroutines. No public type changes. It is the accepted item as worded, once per export | `Set` and `SetHistogramMetric` need an internal variant that takes the parsed buckets, so `custom_metrics.go` changes in more places, and #3653 changes that file too |
| (b) On the value. `HistogramMetricValue` keeps the parsed buckets in an unexported field, filled on first use | No call site changes | A field is added to a public type, which the triage asked to keep. The cache keeps the scraped value and gives it to readers on other goroutines (`updatePodMetricsFromTypedResultAt`, `pkg/cache/cache_metrics.go:477`), so a field filled on first use needs a lock or a `sync.Once` in every value. `Buckets` is a public map and can change after the first use. Two values with the same buckets stop being equal for `assert.Equal` once one of them has been used |
| (c) Shared by the three percentiles only; `Set` keeps its own parse | The smallest change: `types.go` and a few lines of the export | Two parses per export, not one. What it leaves in place is small: `Set`'s trimming, parsing and map walk are 0.81 s of the worker's 76.66 s in the line-level profile at `20865462` (`results/scrape/m1-20865462/cpu.list.txt`) |

Recommendation: (a).

*What the change can save, by arithmetic on that profile; not a measurement.* `GetPercentile` holds 5.95 s of the worker's 76.66 s over its three calls per export, and 5.83 s of that is the map walk, the parsing, the growth of the slice and the sort. With one call's worth left, about 3.9 s goes, 5.1 % of the worker's samples. With `Set`'s 0.81 s, (a) can remove about 6 % and (c) about 5 %. The bound is the two functions' share in the issue's table, 10.0 %.

**P1-B. A key that `GetPercentile` cannot parse.** Reached only with a value built by hand (above).

| Option | For | Against |
|---|---|---|
| (a) That export takes today's path unchanged: `SetHistogramMetric` as it is, and the three gauges deleted | Identical by construction for these inputs. A few lines | A second path through the export, which no scraped value takes. It needs test cases of its own |
| (b) One tolerant parse that records, for each key, what each reader would have done with it | One path | More logic than the code it replaces, and harder to show identical |
| (c) Such a histogram is not exported | The simplest | A change of behaviour: today it is exported without the buckets whose keys fail |

Recommendation: (a).

**P1-C. The evidence that the output is unchanged.**

| Option | For | Against |
|---|---|---|
| (a) A verbatim copy of today's `GetPercentile` and of `Set`'s bucket loop in the test file, as the reference, compared with the new code as described under this table | The pattern of #3455 and #3775, which the issue promised. The comparison of gathered series is the condition the triage set | The test file is several times the size of the change |
| (b) Table cases only | Short | Nothing on inputs nobody thought of, and less than the issue promised |
| (c) As (a), with the payload scraped from vLLM 0.34 added upstream as test data | A second real payload | A 56 KB file for histograms of the same shape as the sample's |

Recommendation: (a). What (a) compares:

- *Inputs.*
  - A table of edge cases: no observations; `Count` missing, smaller or larger than the buckets; the percentile falling in `+Inf`; bounds that round alike under `%f`; negative, fractional and NaN counts; each kind of key in the table of readers above.
  - Every histogram of upstream's sample, converted by `GetHistogramValue`.
  - Generated values through a Go fuzz target.
- *Outputs.*
  - Each percentile by `math.Float64bits`, and errors by their text.
  - The bucket map the collector stores.
  - The text of the series a registry gathers after the export. Each case first exports a histogram that sets the three gauges, so that a delete that goes missing shows.
- *Values whose result depends on map order* are recognised by the test, and each edge case states which parts depend on it. For them the test compares error against no error, and requires an error text that one of the keys gives and stored counts that are each the count of a key with that bound.
- *Concurrency.* One test exports the same value from several goroutines under `-race`.
- *Deliberate bugs* are tried by hand, and the pull-request text lists each with the test that fails for it.

**P1-D. The numbers before and after.**

| Option | For | Against |
|---|---|---|
| (a) M1's method (section 5.17) on the rented machine, unchanged: upstream's `BenchmarkPodMetricsScrape`, 10 rounds with the two commits interleaved, `-cpu=1,2,4`, `benchstat`, and one 60 s profile per commit. The base is the upstream commit the branch is cut from. The head is the pull request's head commit, which the machine fetches by hash from the fork on GitHub once the branch is pushed | The platform upstream asks for, and the machine of the issue's numbers, where the 95 % interval of a median was 0 to 1 % of it (`results/scrape/m1-table.md`). What is measured is the commit the pull request carries. The profile shows the two functions' shares after the change | `bench/vm/bootstrap.sh` fetches from the upstream URL only, and its commits are constants: it gains a second URL and takes the two hashes as arguments. The branch is on GitHub, in the fork, before the numbers exist |
| (b) As (a), with the head made on the machine: the base export with the change applied as a patch from the bundle | Numbers before anything is pushed | What is measured is not a commit, and has to be shown equal to the head commit afterwards |
| (c) The laptop | No machine | `darwin/arm64`, where upstream asks for `linux/amd64`, and where the benchmark's profile could not be read (section 5.17, amendment E1) |

Recommendation: (a).

*As built on 2026-12-10.* The two hashes are arguments of `bench/make-scrape-bundle.sh pr <name> <base> <head> <head url> [<head ref>]`, not of `bootstrap.sh`: the bundle's `BUNDLE` file carries them to the machine, where `bootstrap.sh m1` runs as before. The import and the table changed too: the two runs are labelled base and head, and they are placed under `results/scrape/<name>/`. A fork's URL holds its owner's login, so it stays in `BUNDLE`, under the git-ignored `runs/`, and the placed files say only that the head came from the pull request's fork. The head can also be fetched from the upstream repository as `refs/pull/<N>/head`; that source is named in full. What the runner measures, how often and in which order is the code of M1, unchanged.

*Decided on 2026-12-10, after the first import of a pull request's archive stopped* (`WORKLOG.md`): a pull request's import makes no shares and no table of M1's groups. Those groups name functions of the code before the change (section 5.17). The head's profile has no sample under two of them, `GetPercentile` and `histogramCollector.Set`, because the export no longer calls them, and the share step takes a named function without a sample as an error. The import of a pull request places the two runs with their `benchstat` output and their pprof reports, the comparison of base and head, and a table of each run's medians. The alternative was to add the new functions to the groups and to let a named function be absent. It was not taken: it changes groups that were fixed before M1 ran, for a figure the pull request does not need.

*As built on 2026-12-10* (`da2bc28`). In place of the share step, a pull request's import checks each run's floor without M1's groups: `meta.txt`'s count of samples under the focus is at least 2,000 and equals pprof's count in `floor.txt`. It does not count the profile's samples a second time in Python, as the share step does, because no figure of the table comes from the profile. It also checks that each run directory holds exactly the machine's 9 files and the laptop's 10 reports. The table, `m1-table.md`, prints for each run its role, its `meta.txt` lines and its medians, as M1's table prints them. `uv run python -m harness.scrapebench pr-table <base directory> <head directory>` gives it byte for byte, in that order only. An archive without the pull-request lines is imported as before.

*Result* (`results/scrape/pr1/`, placed with `a318200`). The archive of the run of 2026-12-10, 22:07:57Z, was imported in a clean clone at `da2bc28`. Base `5303a54b` against head `90497457`, n = 10 each, every p = 0.000 (`m1-compare.txt`): the time of one scrape falls by 5.46 %, 5.71 % and 5.66 % at `GOMAXPROCS` 1, 2 and 4 (1.917 ms to 1.812 ms at 1), its bytes by 5.01 %, 4.95 % and 4.89 %, and its allocations by 1.51 % at each. The 95 % interval of every median is 0 or 1 % of it (`m1-table.md`). The machine is the one of section 5.17's numbers: GCP `n2-standard-8`, Intel Ice Lake, 4 CPUs online with 1 thread per core, go1.22.6 on `linux/amd64`.

**P1-E. The live-cluster evidence.** The pull-request template asks external contributors for it when a change affects runtime behaviour, and to keep the pull request in draft until it is there.

| Option | For | Against |
|---|---|---|
| (a) Run it on the kind cluster with the vLLM CPU engines (section 5.7's setup), with the gateway built from the base commit and then from the head commit. While the engines are idle after the same requests their histograms do not change, so the histogram series and the three percentile gauges that each gateway exports on its own `/metrics` can be compared line by line. The protocol is written and confirmed before the run | The evidence the template asks for, on the path the change touches, with the series compared and not only present | Two gateway images and a cluster session |
| (b) Ask in #3818 for the waiver #3775 had, and report `not_required` | No cluster work | The answer may be no, or late, while the cluster exists here. Tests in one process cannot show that a deployed gateway exports the series |
| (c) As (a), with the deferred check of M3's result on a live gateway (`WORKLOG.md`, 2026-12-10) in the same session | One cluster session for both | The M3 check is a measurement with a protocol of its own, and it would hold up the first pull request |

Recommendation: (a). The M3 check stays deferred; it can follow once this pull request's own evidence is in.

**P1-F. The base, the branch and the references.** Particulars, confirmed with the options on 2026-12-10.

- *Base.* Upstream main at the commit the fork is synced to, `5303a54b` or later. The change is built on an export of that commit.
- *Branch.* `<name>/patch-parse-bucket-bounds-once`, by the pattern in `CONTRIBUTING.md`.
- *Lines #3653 changes.* The change leaves alone the import block of `custom_metrics.go`, the first lines of `SetHistogramMetric` and the end of `EmitMetricToPrometheus`, so that either pull request can merge first without a conflict. This is checked by applying both diffs to one export, in both orders. *Checked on 2026-12-10* against #3653 at `96ef681e`: both orders apply and give identical trees, and a 3-way merge of the file has no conflict. Applied one after the other, the hunks report line offsets, which is expected while both add code to the same file. The `var` block is not touched.
- *Title prefix.* `[Misc]`, as #3455 on the same path, or `[Feat]`, as #3775. Chosen when the text is drafted.

**Not covered.**

- The options for pull requests 2 to 4.
- `GetHistogramValue` and its `%f` keys (5.3 % of the worker's CPU samples in the issue's table): they stay. Float keys for `Buckets` would remove them and change a public type; #3818 names that as an alternative it does not take.

**The first review of the pull request (vllm-project/aibrix#3828), 2026-12-11.** Proposed and chosen on 2026-12-11: P1-G (a), P1-H (a), P1-I (a). V1 and V2 are built and checked on an export of the head (`WORKLOG.md`, 2026-12-11); nothing is committed in the fork, measured or answered yet.

*What came in.* Read from GitHub on 2026-12-11 at 05:36Z.

- Every check passed: DCO, the Go lint and unit tests, the Go integration tests, the installation tests and the Envoy contracts. This is the first run of the change's tests on `linux/amd64`.
- An automated review made three suggestions: a length check in `setParsedHistogramMetric`, an array in place of the slice of the percentile loop, and a capacity for the slice in `parseHistogramBuckets`. On the pull request's head the compiler reports that the loop's slice does not escape (`go build -gcflags=-m ./pkg/metrics/`), so the second changes nothing.
- A contributor traced the equivalence by hand and found the export unchanged; of the three suggestions they would take the capacity.
- The maintainer who accepted #3818 ran the tests and the benchmark (allocations −1.5 %, bytes about −4.6 %, time too noisy in three rounds), and asks three things:
  1. Whether the test file's copies of the replaced code are trimmed or reused when the series ends.
  2. Whether the second path is worth carrying. They tried a smaller variant: the export still parses once for the three percentiles, but always calls `SetHistogramMetric` as before, so `histogramCollector.Set` parses for itself, and `setParsedHistogramMetric`, `setParsed`, the split of `store` and the fallback branch go. In their three rounds it allocates the same as the head. They ask for the variant against the head with `benchstat`, 10 rounds, and would drop the second path if the time is the same.
  3. How much of the change is left if #2569 turns the percentile gauges off by default.

*What each version does for one histogram export.* The base parses the bucket keys four times and sorts three times. The head parses once and sorts once, with a second way to store the histogram. The variant parses twice, once of them in `Set` without a sort, and sorts once, with no second way.

**P1-G. The answer to the second path.**

| Option | For | Against |
|---|---|---|
| (a) Measure as asked, and follow the numbers. The variant is built on the head and measured against it with M1's method on the rented machine. If its time per scrape cannot be told from the head's, the pull request takes the variant. If the head is measurably faster, the numbers are posted and the choice is the reviewer's | Answers the request with the evidence the reviewer named. If nothing is lost, the change is smaller and has one path | A second measurement. A new head needs its tests, the description's benchmark and the cluster evidence again |
| (b) Take the variant without measuring | The fastest | The reviewer asked for the numbers, and the description's numbers would be those of another commit |
| (c) Keep the head and argue for the second path | No new work | Two paths to keep equivalent, for a gain over the variant that nobody has shown |

Recommendation: (a). Chosen on 2026-12-11: (a).

**P1-H. The capacity for the slice in `parseHistogramBuckets`.** Both reviewers and the automated review name it.

| Option | For | Against |
|---|---|---|
| (a) Take it, as a commit of its own on top of the variant, and measure both: V1 is the variant, V2 is V1 with the capacity | Its effect is seen by itself, and the pull request's new numbers are those of the commit it would carry | One more commit to measure |
| (b) Leave it out | The moved code stays as it was | Three readers asked for it |

Recommendation: (a). Chosen on 2026-12-11: (a).

**P1-I. The test file's copies of the replaced code.**

| Option | For | Against |
|---|---|---|
| (a) Keep the copies while changes 2 to 4 land, and remove them in the last pull request of the series; the table of edge cases stays as ordinary tests. With the variant, the copies of `SetHistogramMetric` and `Set` go now, because that code is no longer replaced | The reference is there while the same path is still being changed, and does not stay for good | A promise for a later pull request |
| (b) Remove the copies in this pull request | Nothing frozen in the tree | The later changes lose their reference |
| (c) Keep them for good | Nothing to remember | Frozen copies of code that no longer exists |

Recommendation: (a). Chosen on 2026-12-11: (a).

*The third question* has its answer in #3818's own text: if the percentile gauges go off by default, `GetPercentile` is not called, and the repeated parsing this change removes goes with it. What would be left is the split of `GetPercentile` into two functions, with no gain in time. What is said upstream is decided when the reply is written.

*As built.* The head's comment on `parseHistogramBuckets` says the parse also serves the histogram, which the variant makes untrue; V1 carries the comment corrected. The two measurement runs are named `pr11` (the head against V1) and `pr12` (the base against V2), because the tooling takes `pr` and digits only and `pr1` is taken.

*Steps.* V1 and V2 are built on an export of the head, with the tests kept as the reference. They are committed in the fork on two branches of their own, outside the pull request, and pushed, so that the machine can fetch them. Two runs of M1: the head against V1, and the base against V2. The reply carries the `benchstat` output. If the pull request takes V2, its branch gets the commits, the cluster evidence of section 5.20 is run again for the new head, and the description is brought up to date.

*The two runs, 2026-12-11* (`results/scrape/pr11/`, `results/scrape/pr12/`, placed with `29b93c9`; the same machine and method as P1-D, n = 10 for each commit and `GOMAXPROCS`).

- `pr11`, the pull request's head `90497457` against V1 `8906b7ff`: V1 takes 1.13 %, 1.25 % and 0.74 % more time per scrape at `GOMAXPROCS` 1, 2 and 4 (p = 0.001, 0.003 and 0.029). Bytes and allocations cannot be told apart (p from 0.25 to 1.0).
- `pr12`, the base `5303a54b` against V2 `4d8f5a26`: time −5.36 %, −5.22 % and −5.29 %, bytes −6.41 %, −6.48 % and −6.31 %, allocations −1.91 % at each, every p = 0.000.
- For comparison, P1-D measured the head against the base at −5.46 %, −5.71 % and −5.66 % in time, about −5.0 % in bytes and −1.51 % in allocations. That was another run: the same base took 1.917 ms per scrape then and 1.960 ms now, so only the percentages within a run are compared, and V2 was not measured against the head directly.

So the second path is worth about 1 % of a scrape in time and nothing in allocations, and the capacity saves about 1.4 points of bytes and 0.4 of allocations. By P1-G (a) the head is measurably faster than the variant, so the numbers are posted and the choice is the reviewer's. The answer was posted on 2026-12-11 at 14:39Z: the two comparisons, a lean to the variant with the capacity, and the answers to the two questions. The pull request's head is unchanged until the reviewer answers.

**The second review round, 2026-12-12.** Status: **chosen on 2026-12-12: P1-J (a), P1-K (a), P1-L (a).** The commit is made in the fork, `f93b2311` on `5303a54b` with the tree of `4d8f5a26`, and the cluster check passed at it on 2026-12-12 (`results/gateway-export/pr12/`; section 5.20). It was pushed on 2026-12-12 and merged on 2026-12-13 as `c099b00e`.

*Amended on 2026-12-12, after the push* (`WORKLOG.md`, 2026-12-12). The push, the title, the description and the comment of the steps below are done; times from GitHub's API, in UTC.

- The pull request's head is `f93b2311`, force-pushed at 15:05Z in place of `90497457`.
- The title is that of P1-L (a) since 15:08Z. The description is replaced: it says that an export parses twice, down from four, and carries the table of `pr12` with the statement of P1-K (a), and the table of `results/gateway-export/pr12/`.
- A comment of 15:19Z says what was pushed.
- On 2026-12-13 the maintainer approved it at 05:01Z and merged it at 05:02Z, by squash, as `c099b00e`: one commit with the pushed commit's message and the same three files (+588 −16). #3818 stays open for its other three changes.
- Read at 15:44Z: open, no approval and no review of the new head; six checks had passed (DCO, Go lint and unit tests, Go integration tests, the Helm installation smoke, the installation end-to-end tests, Envoy contracts); the repository's bot workflow failed to start, as it did at the first head.
- The results table's row for this change reads `pr12` and the new cluster result (section 5.21).

*What was read.* On 2026-12-12T13:47Z, through `gh api`: the pull request is open at `90497457` with its checks passed and no approval; the answer to the first review was posted on 2026-12-11T14:39Z with both tables above. The maintainer answered on 2026-12-11T19:18Z:

- go ahead with the variant plus the preallocated capacity (V2): about 1 % of a scrape is not worth a second path that has to stay equivalent to `Set`, the more so if #2569 turns the percentile gauges off by default;
- in the variant `Set` still parses for itself, so an export parses twice, down from four, not once: the title, the commit message and the description say "once" and are to be updated;
- the cluster check is to be run again at the new head, and the numbers in the description updated;
- dropping the test file's copies of `SetHistogramMetric` and `Set` now, and the copy of `GetPercentile` in the last pull request of the series, is agreed.

Upstream's `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md` and pull-request template are unchanged since `5303a54b` (the comparison of `5303a54b` with main lists none of them). They ask for one push per review round and for changes limited to what the review requested; they say nothing on squashing or on force-pushes. Upstream merges by squash: #3774, one commit, was merged as `4aa5a934` with that commit's message. Main is 8 commits ahead of `5303a54b`; none touches the three files of this change, so no rebase is asked for or needed.

**P1-J. How the branch gets the variant.** V2 is the commit `4d8f5a26` on a branch of its own: `90497457`, then V1 `8906b7ff`, then V2.

| Option | For | Against |
|---|---|---|
| (a) One commit: parent `5303a54b`, the tree of `4d8f5a26`, a new message; pushed with `--force-with-lease`. **Recommended** | The commit message can be corrected, which the review asks for; a squash merge of one commit takes that message, as with #3774; one commit to read | A force-push on a pull request under review; the commit gets a new hash, so the benchmark's commit is no longer the head (P1-K) |
| (b) Fast-forward the branch to `4d8f5a26`: three commits, no force-push | The measured commit is the head; nothing is rewritten | The first commit's message still says "once per export", so the request is not met; a squash merge of three commits carries all three messages |

**P1-K. The benchmark numbers of the description.** Only if P1-J is (a).

| Option | For | Against |
|---|---|---|
| (a) The table of `pr12` (`5303a54b` against `4d8f5a26`), with the statement that `4d8f5a26` has the same tree as the head and the command that shows it (`git diff 4d8f5a26 <head>` prints nothing). **Recommended** | No new run; the code measured is the code proposed, file for file; the maintainer has seen this table | The numbers carry another commit's hash than the head's |
| (b) Measure again at the new head on the rented machine | The numbers carry the head's own hash | One more billed run and its import, for numbers that can differ from `pr12` only by run-to-run noise |

The cluster check runs at the new head itself in either case: the review asks for it, and section 5.20 is its protocol, with the amendments of 2026-12-11.

**P1-L. The title.** The commit's first line is the same text.

| Option | For | Against |
|---|---|---|
| (a) `[Misc] Parse histogram bucket bounds twice per export instead of four times`. **Recommended** | States the count the maintainer states; no "once" left to misread | Says what the export does afterwards, less what the change is |
| (b) `[Misc] Parse histogram bucket bounds once for the percentile gauges` | Says what the change does: the three percentiles share one parse | Keeps the word the review objected to, if in a narrower sense |

*Steps once chosen.* The commit is made in the fork and stays local. It is read against the base and explained back before anything is pushed. The gateway image is built from it, and the cluster check of section 5.20 is run at it. The description is drafted from `pr12` and the new cluster table. Then one push covers the round, the title and description are updated, and a short comment says what was pushed. The results table's row for this change then reads `pr12` and the new cluster result.

### 5.20 The live-cluster evidence for #3818's first pull request: the protocol

Status: **confirmed on 2026-12-10: V1-A (a), V1-B (b), V1-C (a), with the rules for a valid state, the requests, the images and the steps as written. Chosen on 2026-12-10, after the code was built: V1-D (a), V1-E (a) and V1-F (a), at the end of this section, with the three rules they add to a valid state. Chosen on 2026-12-10: V1-G (a), with the four rules it adds or changes, and what the code compares, as built. The code is committed (`cdc9303`). Every step ran: the smoke, and on 2026-12-11 the readings, in one session with no repeat. Both states are valid and neither has a difference (`results/gateway-export/pr1/`; at the end of this section).** P1-E (a) of section 5.19. The head is `90497457395ef514bed06d8055111b3731be59b7`, one commit on the base `5303a54b`, committed in the fork and pushed to it on 2026-12-10. *Amended on 2026-12-12:* the pull request's head is now `f93b2311`; the check ran again at it and passed (`results/gateway-export/pr12/`; at the end of this section).

**What is asked.** Upstream's pull-request template asks an external contributor to verify a change that affects runtime behaviour on a live cluster: deploy the changed code from the head, exercise the affected behaviour, and report the commit and image, the cluster, the steps with what was expected and observed, and the evidence. The behaviour this change touches is the gateway's export of each engine histogram and of its three percentile gauges.

**What is compared.** The gateway built from the base (`B`) and the gateway built from the head (`H`) run one after the other on the same cluster while the engines' histograms do not change. The gateway's own `/metrics` page is read under each and reduced to the lines the change can affect. The two reductions must be equal.

**What was read first.** AIBrix at `5303a54b` with `git show`; this repository's cluster scripts.

- The gateway serves its own metrics at `/metrics` on port 8080 (`startModelListHTTPServer`, `pkg/plugins/gateway/gateway.go:1400`, started from `cmd/plugins/main.go:374` on the address of `:258`; the container port `metrics` in `config/gateway/gateway-plugin/gateway-plugin.yaml`). (This line first cited `pkg/metrics/server.go:34`. That file registers the same handler, `promhttp.Handler()`, but nothing in `cmd/` or `pkg/` calls its `NewServer`.)
- `pkg/metrics/metrics.go` defines 23 histogram metrics. Each is exported as a histogram and, when it has observations, as the gauges `<name>_p50`, `_p90` and `_p99` (section 5.19).
- The cluster is installed from `1d3b1b00` (`cluster/up.sh`). Between that commit and the base, the only change under `config/` and `api/` is `config/metadata/metadata.yaml`, for the metadata service, which this cluster does not install.
- `cluster/gateway-image.sh <tag>` loads the image `aibrix/gateway-plugins:<tag>` into the cluster, sets the gateway Deployment to it, waits for the rollout and prints the running pod's image ID (section 5.7).
- The engines are the two vLLM 0.34.0 CPU engines of `cluster/vllm` (Deployment `vllm-smollm2`, port 8000). In M4's idle phase no family the gateway reads changed between scrapes (section 5.17; `results/scrape/m4-20865462-2/table.md`).

**V1-A. The cluster under the gateway.**

| Option | For | Against |
|---|---|---|
| (a) The cluster as it is, installed from `1d3b1b00`. Only the gateway image changes, to `B` and to `H` | No reinstall. The two arms differ in the gateway binary only, as in section 5.7. Nothing the gateway takes from the cluster's manifests changed between `1d3b1b00` and the base | The gateway of `5303a54b` runs on manifests of an older commit, and the report has to say so. If it does not start there, (b) is needed |
| (b) The cluster reinstalled from the base, as section 5.7 did | Everything from one commit | A reinstall of about half an hour, and the pinned commit of this repository's cluster changes for the session |

Recommendation: (a).

**V1-B. The engine states, and the order of the two images.**

| Option | For | Against |
|---|---|---|
| (a) One state, after some requests: `B`, then `H` | The shortest | Only histograms with observations, and one order of the images |
| (b) Two states. S0, engines just recreated and no request sent: `B`, then `H`. S1, after the requests: `H`, then `B` | Both branches of the export are exercised: without observations no percentile gauge may appear, and with observations the gauges are set. Each image is read first once | Three changes of the gateway image |
| (c) As (b), with a third state after more requests | More values compared | Another round for the same two branches |

Recommendation: (b).

**V1-C. What is read, and what counts as a difference.**

- *Reading.* `kubectl get --raw /api/v1/namespaces/aibrix-system/pods/<gateway pod>:8080/proxy/metrics`, the API server's proxy to the pod. No port-forward runs.
- *Reduction.* Of the page, these lines are kept:
  - every sample line of a family whose `# TYPE` is `histogram` (its `_bucket`, `_sum` and `_count` lines);
  - every sample line of a gauge named `<histogram>_p50`, `_p90` or `_p99`;
  - in both cases only lines whose `pod` label is one of the two engine pods.

  The value of the label `gateway_pod` is replaced by a fixed word, because the gateway pod has a new name under every image. The kept lines are sorted.
- *A difference* is a line that one reduction has and the other lacks, in either state. The evidence passes with no difference in S0 and none in S1.
- *Not compared*, and why:
  - counters: the gateway adds a scraped counter's value again on every scrape (#3649), so they differ with the time of the reading;
  - other gauges: they follow the engine's load and the gateway's own state;
  - the gateway's own request metrics.

| Option | For | Against |
|---|---|---|
| (a) The reduction above | Exactly the series the change can affect, compared in full | A reader has to trust the reduction; it is a short function with tests, and the pages are kept |
| (b) The whole page | Nothing left out | It can never be equal: counters and the gateway's own metrics differ between two readings of an unchanged gateway |
| (c) The percentile gauges only | The shortest | Leaves out the histogram lines, which the change also writes |

Recommendation: (a).

**A valid state.** A state counts only if all of these hold; an invalid state is repeated from the recreation of the engines.

- Both engine pods are Ready, and are the same pods with the same restart counts, at both readings of the state.
- The engines did not change between the two readings: each engine's own `/metrics` (port 8000, through the same proxy) is read just before each gateway reading, and the sample lines of its histogram families are byte-identical in the two.
- The running gateway pod's image ID is the local image ID of the arm's tag.
- The gateway Deployment's container, apart from its image, is the same at every reading (arguments and environment).
- A gateway reading is taken once two readings 2 s apart give the same reduction and it has lines for both engine pods; if that has not happened after 120 s, the state is invalid.
- S0: no percentile line for an engine pod, under either image. S1: at least one histogram of one engine has a `_count` above 0, and at least one percentile line exists.
- Added with V1-E (a): each engine's histogram lines are the same at the end of a reading as at its start. The engine pages are read a second time after the accepted gateway page.
- Added with V1-F (a): every reading of an arm has the same tag, the two arms have different tags, and the two tags have different local image IDs.
- Added with V1-D (a): S1 counts only if the session's record of the requests shows the 20 requests below, each answered with status 200, and that the engines settled.
- Added with V1-G (a): the readings' start times follow the steps, and every request was sent after the last S0 reading ended and before the first S1 reading started.
- Added with V1-G (a): a reading in which a call failed after it had started does not count.
- Added with V1-G (a): the record of the requests shows 20 distinct prompts, and its count equals its rows.
- Changed with V1-G (a): in S1 each arm's reduction has at least one percentile line.

**Requests between S0 and S1.** 20 chat completions through the gateway, one after another, with `routing-strategy: random` (V1-D (a)), distinct prompts and `max_tokens` 16. The S1 readings start once an engine reading has stayed unchanged for 10 s.

**Images.** Each is built in the fork's checkout with `make docker-build-gateway-plugins IS_MAIN_BRANCH=false`, at the base and at the head, and is tagged with its commit (section 5.7). The commands in the fork are run by hand there.

**Steps.**

1. A smoke on the image the cluster runs now: one gateway reading and one engine reading, to see that the proxy path works, what a just-started engine exports, and how many lines the reduction keeps. Not a result. If a just-started engine exports no histogram line, S0 cannot be valid as written, and what replaces it is decided then.
2. The two images are built.
3. The engines are recreated. `B`: the S0 readings. `H`: the S0 readings.
4. The requests.
5. `H`: the S1 readings. `B`: the S1 readings.
6. The gateway is set back to the image of the pinned commit.

**What is reported.** A script-made table under `results/`: for each state and image, the image ID, the number of histogram lines and of percentile lines kept per engine, whether the state is valid, and the number of differences. The reductions are placed beside it; the pages stay under `runs/`. The pull request names the head, the two image IDs, the cluster (kind, the node image, the commit it is installed from) and the commands.

**The code.** One module in `harness/`, with the reduction and the comparison as functions that have tests, and the readings as its command. It is part of the comparison this project's results rest on, so what it compares is this section, confirmed before it runs.

**Not covered.**

- Engines on GPUs, SGLang, pods with several engines, and the ModelClaim path.
- `linux/amd64`: the kind node is `arm64`.
- A gateway that is routing requests while it is read; the readings are taken at rest.
- That the gateway does less work: that is P1-D.

**Points that came up while the code was built.** Proposed and chosen on 2026-12-10: V1-D (a), V1-E (a) and V1-F (a). Read for them: AIBrix at `5303a54b` with `git show`, and the engine page captured from this cluster under load (`bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt`).

Details that the text above left unsaid; the method does not change:

- An image built with `make docker-build-gateway-plugins IS_MAIN_BRANCH=false` is tagged with the full 40-character commit (`Makefile:2-3`). The two tags are `5303a54b2313f5675293acd38f96fe4b133ec461` and `90497457395ef514bed06d8055111b3731be59b7`. The fork's `main` is at the base.
- A reading is never overwritten: a state that is repeated goes into a new session directory.
- "Byte-identical" is judged on the text `kubectl` returns, after decoding.

**V1-D. The routing strategy of the 20 requests.** The text above does not name one. What was read:

- The gateway reads the engines' `http_request_duration_seconds` and `http_request_duration_highr_seconds` and exports them like its other histograms (`pkg/metrics/metrics.go`, `HTTPRequestDurationSeconds` and `HTTPRequestDurationHighRSeconds`). So a call that an engine counts there changes a compared line.
- With the remote tokenizer on, as on this cluster, the prefix-cache router makes a tokenizer for the model on the first request it routes (`GetTokenizer`, called only from `prefixcache/router.go:405` and `:417`). With no endpoint configured, the tokenizer points at one of the model's ready pods, picked at random (`prefixcache/tokenizer_pool.go`, `findEndpointForModel`). Each routed request's prompt is posted to that pod's `/tokenize`, and a background check posts an empty prompt there every 30 s for as long as the gateway pod lives (`performHealthCheck`, `tokenizer_pool.go:49`; `pkg/utils/tokenizer/remote_tokenizer.go:188`). A new gateway pod has no tokenizer until its first prefix-cache request.
- Whether vLLM 0.34.0 counts `/tokenize` in its `http_request_duration_*` histograms was not established. The captured page has only `handler="/v1/chat/completions"`, but the tokenizer of that run may have pointed at the other engine.
- A request with `routing-strategy: random` is routed by `randomRouter.Route`, which picks a ready pod at random and reads no metric (`pkg/plugins/gateway/algorithms/random.go`). The automatic blend with load-balance leaves it alone, because it does not score pods (`algorithms/router.go`, `tryAutoBlend`). No tokenizer is made.

| Option | For | Against |
|---|---|---|
| (a) `random` | The gateway never calls `/tokenize`. From the end of the requests to the last reading, only the scrapes and the kubelet's probes reach the engines, and M4's idle phase showed that those change no family the gateway reads. The requests are there to fill the engines' histograms; which pod serves each one does not enter the comparison | Not the strategy of this project's other experiments. `send_chat` in `harness/replay.py` gets an optional argument for the header; its default stays `prefix-cache` |
| (b) `prefix-cache`, as in every other experiment here | One strategy everywhere | Under `H`, which routes the requests, the gateway probes one engine's `/tokenize` every 30 s until its image is changed; under `B`, started after the requests, it never does. If vLLM counts those calls, that engine's `http_*` histograms change between the two S1 readings: S1 is then invalid, or shows a difference the change did not cause |

Recommendation: (a). Chosen on 2026-12-10: (a). The table checks it: S1 counts only if the session's record of the requests names `random`, 20 requests with `max_tokens` 16, each answered with status 200, and settled engines.

**V1-E. Reading the engines again at the end of a reading.** As built, each engine page is read once per reading, before the gateway page is polled, and the polling can take up to 120 s. An engine that changes during the polling of a state's second reading passes every rule above and shows as a difference.

| Option | For | Against |
|---|---|---|
| (a) Each engine page is read again after the accepted gateway page. The reading is valid only if each engine's histogram lines are the same as at its start | A histogram's counts only grow, so equal lines at both ends mean the engine did not change in between. A difference can then not come from the engines | Two more page reads per reading |
| (b) As built | Nothing to change | The hole above |

Recommendation: (a). Chosen on 2026-12-10: (a).

**V1-F. Two additions in the code that this section did not ask for.**

- A rule on the arms: every reading of an arm has the same tag, the two arms have different tags, and the two tags have different local image IDs. Without it, a session that read both arms under one image would pass.
- Every command that reads the cluster takes `--context`, default `kind-aibrix-rf`, and passes it to each `kubectl` call.

| Option | For | Against |
|---|---|---|
| (a) Keep both | The first closes a way to pass wrongly. The second keeps every call on the one cluster, whatever the current `kubectl` context is | A rule more than the list of a valid state above; it is added there |
| (b) Remove them | The code is what this section said | Both gaps stay |

Recommendation: (a). Chosen on 2026-12-10: (a).

**V1-G. Checks added when the code was reviewed.** Proposed and chosen on 2026-12-10: (a). The list of a valid state above did not name them:

- *The order.* The readings' start times follow the steps: S0 under the base, S0 under the head, S1 under the head, S1 under the base. Every request was sent after the last S0 reading ended and before the first S1 reading started. The commands take any state and arm in any order, so the order is checked on the times they wrote.
- *A whole reading.* A reading in which a call failed after it had started does not count.
- *The record of the requests.* Besides V1-D's points: the 20 prompts are distinct, and the record's count equals its rows. Each request's row is written as the request returns, so a run that stops part way leaves a record that fails and blocks a second run in the session.
- *S1's percentile lines.* Each arm's reduction has at least one, where the list above asks for one in all.

| Option | For | Against |
|---|---|---|
| (a) Keep the four | Each closes a way for a session that did not follow the steps to count | Four rules more than the list above; they are added there |
| (b) Remove them | The list above stays as confirmed | Those ways stay open |

Recommendation: (a). Chosen on 2026-12-10: (a), together with what the code compares and what counts as a valid state, as built and as the smoke showed it on a real page.

*As built on 2026-12-10, not committed and not run on a cluster.* The module is `harness/gatewayexport.py`, with the commands `smoke`, `read`, `requests` and `table`. `read` also exits with status 3 when the reading cannot count on its own; that is a signal at the keyboard and no rule. No page of the gateway has been captured yet: the tests' gateway pages are made for the purpose, from what `promhttp.Handler()` writes, and the smoke of step 1 is the first real one.

*Step 1, the smoke, on 2026-12-11 at 01:25Z, on the image the cluster ran (the pinned commit's), right after the kind node and with it every container had been started again. Not a result.* The pages are under `runs/gwexport-smoke-1/`.

- The proxy path works for the gateway's page and for the engines'.
- The gateway's page had 430,957 bytes and 1,569 sample lines, with 12 histogram families. All of it parsed.
- An engine that has just started exports its histograms with no observation: 317 histogram lines in 17 families on each engine's page, every count 0. The gateway exports them the same way: the reduction kept 213 histogram lines for each engine pod, in 10 families, every value 0, and no percentile line. So S0 is as this section assumed.
- Percentile gauges are on the page for the three pods of the mock app, which have observations: `<family>_p50`, `_p90` and `_p99`, each declared a gauge, with the histogram's labels without `le`. That is the form the reduction looks for.
- A kept line carries the labels `engine_type`, `gateway_pod`, `lora_adapter`, `model`, `model_name`, `namespace`, `pod`, `role`, `role_replica_index` and `roleset`, and `le` on a bucket. `pod` is the engine pod's name. None holds an address.
- The mock app's pods have histogram lines with a `pod` label too. They are not the two engines, so the reduction leaves them out.
- At rest the reduction did not change: three more reads 3 s apart gave the same 426 lines, and the engines' histogram lines stayed as they were. Of the whole page, 985 lines differed between two reads 6 s apart, which is why the whole page cannot be compared (V1-C (b)).
- The `target-pod` header of a response holds the pod's name (`pkg/plugins/gateway/gateway_rsp_headers.go:47`), so the table's line on the requests names pods, not addresses.

Not seen yet: the gateway of `5303a54b` on this cluster's manifests (V1-A (a)), the families it adds, and a page after requests to the two engines.

*Steps 3 to 6 and the table, on 2026-12-11 from 02:08Z to 02:12Z, in one session (`runs/gwexport-1`) with no repeat.* The result is `results/gateway-export/pr1/`, placed with `4b501a5`. The code is `harness/gatewayexport.py` at `cdc9303`; since the smoke it also records, for the table and for no rule, the harness commit, the node's versions and the engines' image.

- The gateways of `5303a54b` and of the head started on this cluster's manifests (V1-A (a)).
- S0, the engines just recreated: valid. Each image's reduction has 470 lines in 11 families, every value 0, and no percentile line. The two are byte-identical.
- The 20 requests all returned 200, 10 served by each engine, and the engines' histogram lines stayed unchanged for 10 s after 10.5 s.
- S1: valid. Each image's reduction has 554 lines in 12 families: 482 histogram lines and 72 percentile lines, 502 of the values other than 0. The two are byte-identical. The twelfth family is `http_request_duration_seconds`, which an engine has only after its first request; its only handler is `/v1/chat/completions`.
- The running image IDs were the local ones of the two tags, `sha256:55062669…` for the base and `sha256:13e388ff…` for the head.
- A reduction of the four accepted pages made a second way, by line prefix and regular expressions, gives the four placed files byte for byte.
- The gateway is back on the pinned commit's image.
- The cluster: kind v0.33.0, node image `kindest/node:v1.32.0`, installed from `1d3b1b00`; the table names the node's versions and the engines' image.

What this does not show is under "Not covered" above.

*Amended on 2026-12-11, after the review of checkpoint 2* (`WORKLOG.md`, 2026-12-11).

- *Engine pages without histograms.* The rules that the engines did not change compare the histogram lines of two engine pages, and two pages without any compared equal: pages from a wrong endpoint, or cut short, would have passed in S0, where no other rule asks for a histogram. Each engine page read at the start of a reading must now hold at least one histogram sample line (`rule_engines_unchanged`, `harness/gatewayexport.py`); the pages read at the end must equal those, so they hold some too. In `runs/gwexport-1` every engine page has 317 histogram lines in S0 and 342 in S1. Both states stay valid, and the table and the four reductions made again from the session equal the placed ones byte for byte.
- *A failed read of the gateway's page.* V1-G's "a reading in which a call failed after it had started does not count" holds for every call except the polling of the gateway's page (`poll_gateway`) and the read of the node. There a read that fails, or a page that does not parse, is recorded in the reading's `gateway_reads` with its error, a page that was read is kept as `gateway-<n>.txt`, and the comparison starts again: the reading counts only once two later consecutive reads give the same reduction, with lines for both engine pods, within the 120 s limit. A failed read of an engine page is recorded and leaves the state invalid, because the engine rules then find no page. A failed read of the node is recorded and is no rule. In `runs/gwexport-1`, 0 of the 8 reads of the gateway's page failed: each of the four readings was accepted at its second read.

*The check at the new head of the second review round, on 2026-12-12 from 14:02Z to 14:05Z, in one session (`runs/gwexport-2`) with no repeat.* Base `5303a54b` against `f93b2311` (section 5.19, P1-J (a)), with the code at `57108f2`, which has the amendment above. The result is `results/gateway-export/pr12/`.

- S0: valid. Each image's reduction has 470 lines in 11 families, every value 0, and no percentile line. The two are byte-identical.
- S1, after 20 requests that all returned 200, 10 served by each engine: valid. Each image's reduction has 554 lines in 12 families, 72 of them percentile lines, 504 with a value other than 0. The two are byte-identical.
- No gateway read failed in the session.

### 5.21 The README's results and the blog post

Status: **chosen on 2026-12-10: RD-A (a), RD-B (a), RD-C (a). Built and committed on 2026-12-11 (`e8aa16e` to `b2df7e9`): the five summaries, the README's table and sections, and the draft `docs/blog.md`, which stays a draft until it is revised.**

**Where things stand.** The README's results section says "No table here yet" and describes only the #3728 work. `results/` holds the tables of routing cost against fleet size, of the two profiles, of the scrape path (M1 to M4), and of #3818's first pull request (measurement and cluster evidence). The fault experiments of the harness (restart, eviction, lost events), the cost of a wrong route and the validation on GPU engines have their numbers in `WORKLOG.md` and their run files under `runs/`, which is not committed (1.4 GB). `docs/figures/` has the two figures of the cost of a wrong route, and `results/fleet-bench/` the figure of routing cost against fleet size. There is no blog draft.

**RD-A. What the README's results table holds.**

| Option | For | Against |
|---|---|---|
| (a) One row for each part of the measured answer of section 5.5: restart, eviction, lost events, the cost of a wrong route, the validation on GPU engines, routing cost against fleet size, and the optimisation. A row gives the finding in a few words, its headline numbers with the number of runs, the AIBrix commit, the hardware, and where its table is. A script writes the table between two markers of the README, and a test fails when the README and the script disagree | The table answers the question of section 1 in one screen, and every number in it is checked on every test run | Rows for the fault experiments need committed numbers first (RD-B) |
| (b) Only what `results/` holds today: fleet size, the scrape path, the pull request; the fault experiments stay a pointer to `WORKLOG.md` | No new result files | The project's main finding, the restart window, is not in its own results table |
| (c) Every measurement of the project | Nothing left out | Dozens of rows; the answer is lost in them. The tables under `results/` already hold the detail |

Recommendation: (a). Chosen on 2026-12-10: (a).

**RD-B. Where the numbers of the fault experiments come from.**

| Option | For | Against |
|---|---|---|
| (a) For each experiment a small summary file under `results/`, written by a script from its run files: the numbers, the run files' names with their sha256, the commits and the command. The privacy check of the other placed results runs on it. The run files stay uncommitted | Each number of the README is traced to a committed file and one command. Small | A reader cannot re-derive a summary without the run files; the sha256 only shows that they have not changed. Where the run files of an experiment no longer give what `WORKLOG.md` reports, the row says so and takes no number |
| (b) The run files themselves are committed | Fully re-derivable | Large, and they hold request records, pod addresses and gateway logs that would each have to be checked before the repository is public |
| (c) No summary files; the README quotes `WORKLOG.md` | Nothing to build | A table typed by hand, where every other result table here is made by a script |

Recommendation: (a). Chosen on 2026-12-10: (a).

**RD-C. The blog post.** Its topic and what it must contain are fixed: the question at its top; how the gateway syncs KV events; where its view diverges from the engines under faults; how the harness found that; routing cost against fleet size; every number from a script, with commit and hardware; a failed attempt or a rejected design; a script-made figure; 1,500 to 3,000 words; no personal information and no statement of who wrote what.

| Option | For | Against |
|---|---|---|
| (a) One post that follows the question: the mechanism; the restart window, how the harness showed it, and the fix that is merged (#3728, #3774); the faults under which the view held or was repaired, and the one that is never noticed; what a wrong route costs; routing cost against fleet size; then, shorter, the scrape path and #3818 with its pull request's state as it is. Failed attempts told where they happened: the first candidate defect that turned out narrower, and the leads that were reproduced and not filed. Figures: the two existing ones, of the cost of a wrong route and of fleet size; no new experiment | Covers the fixed topic, and every part already has its numbers | Near the upper word limit; the scrape path has to stay short |
| (b) A post on the restart window and the harness only, with the rest as a closing table | Shorter and sharper | Leaves out routing cost against fleet size, which the fixed topic names |

Recommendation: (a). Chosen on 2026-12-10: (a). The draft goes to `docs/blog.md`. It is a draft until it is revised at the end of the learning phase, and it is not published before then.

*Amended on 2026-12-12:* the limit of 1,500 to 3,000 words is lifted. In its place: the post says each thing clearly, with the limits of its results, and is no longer than that needs.

**Also in this work, with no choice to make.** The README's sections on reproducing and on verification are brought up to date for checkpoint 2, and its table of upstream contributions gains #3818 and its pull request.

*Decided on 2026-12-11, after the table was built* (`WORKLOG.md`, 2026-12-11). The rows came out 784 to 1,425 characters long. Each row is shortened to one or two headline numbers, and the rest stays in its summary or table, which the row names. `harness/wrapup/` reads results and writes the table; it compares nothing with an engine, so it is not part of the harness's core, and the comparison code it calls is unchanged. The tests that recompute from the run files are skipped while `WORKLOG.md` has uncommitted changes, since a summary cites that file's lines at a commit.

*Amended on 2026-12-11, after the review of checkpoint 2* (`WORKLOG.md`, 2026-12-11).

- A run that fails its validity checks is left out of every headline count of the eviction and GPU summaries, and named under the differences. Before, it was only named there. The restart, lost-event and wrong-route summaries already left such runs out.
- Row 7 reads a `benchstat` row printed as `~ (p=… n=…)`, with or without a footnote mark. It stops on a `PodMetricsScrape` row it cannot read, when the three units do not compare the same GOMAXPROCS values once each, and when a time row shows no significant change, since the finding says a scrape is cheaper. "Decrease" is checked on the significant rows only; a row without a significant change is named as such and kept out of the ranges.
- `tests/test_wrapup_committed.py` compares each committed `summary.json` with a recomputation from its run files, ignoring only the `WORKLOG.md@<commit>:<line>` citations, and each `summary.md` with the rendering of its `summary.json`. Like the other tests that recompute, it skips without `runs/` or while `WORKLOG.md` has uncommitted changes.

*Amended on 2026-12-12, after the push of #3828's new head* (`WORKLOG.md`, 2026-12-12). Row 7 reads `results/scrape/pr12/` and `results/gateway-export/pr12/` in place of the `pr1` folders, because those measure `90497457`, which is no longer the pull request's head and parsed the bounds once per export. The `pr1` and `pr11` folders stay as they are.

- The finding says what the change is now: the bounds parsed twice per export, not four times.
- The scrape was measured at `4d8f5a26` and the export read at `f93b2311`, so the rule that the export's images are the commits of the scrape's table no longer holds as it was. The base must still be the same commit. The head may be another commit only if `SAME_TREE` (`harness/wrapup/readme.py`) names the pair; any other pair stops the script. The row's commit column names both and says that they have the same tree.
- No file under `results/` records a tree, so the source of that statement is the entry of `WORKLOG.md` of 2026-12-12 on the cluster check, and a test checks that the entry says it.

### 5.22 The second pull request for #3818: the one-engine merge without the copy

Status: **confirmed on 2026-12-15: P2-A (a), P2-B (a), and P2-C (b), or (a) if its trial fails. The change and its tests are built on an export of `b443880f` and checked there (`WORKLOG.md`, 2026-12-15; "As built" below). They are one commit in the fork, `018cc673`, on `b443880f`, pushed to the fork. P2-B ran and its result is placed (`results/scrape/pr2/`, under P2-B below). P2-C ran as (b) and passed: both states valid, no difference (`results/gateway-export/pr2/`, under P2-C below). The pull request was opened on 2026-12-16 at 03:50Z as vllm-project/aibrix#3893, at the head `018cc673`. A second commit, `299e046c`, added a sentence to a doc comment, and it was merged the same day at 06:04Z as `41c10195` ("As merged" below).** Change 2 of the four agreed on vllm-project/aibrix#3818, prepared by the steps of section 5.19. This section holds its options, P2-A to P2-C, what its tests compare, and the particulars of its base and branch.

**What was read first.** On 2026-12-15, by reading only: upstream through `gh api` at main `b443880f`, 34 commits after `5303a54b`; the parser of `prometheus/common` v0.55.0 (`expfmt/text_parse.go`); vLLM v0.34.0. Line numbers of AIBrix are those of `b443880f`.

- `pkg/metrics/engine_series.go`, which holds the merge, is the same blob at `5303a54b` and `b443880f`. So are `sglang_series.go`, `engine_fetcher_test.go` with the merge's tests, upstream's sample, `go.mod` and `go.sum`.
- `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md` and the pull-request template are unchanged since `5303a54b`.
- Of the 70 open pull requests none changes `engine_series.go` or `sglang_series.go`. #3653, which change 3 waits for, is still open.

**What the merge does today.** Line numbers without a file are those of `engine_series.go`.

- A pod with several vLLM engines reports one series per engine, told apart by the label `engine`. `mergeEngineSeries` (`:42`) makes one series of them, in every parsed family of a scrape (`engine_fetcher.go:980`).
- `mergeFamilyEngines` (`:48`) groups a family's series by their other labels (`labelKeyWithoutEngine`, `:100`). The first series of a group is copied, value and all, without its `engine` label (`copyWithoutEngine`, `:113`). Each further one is added into that copy (`addSeries`, `:144`). Four gauges are averaged instead of summed (`:80`).
- The copy keeps the merge from writing into a parsed series (`:111`). The review of #3096, which added the merge, checked that property.
- vLLM labels the series of a one-engine pod too, with `engine="0"` (`vllm/v1/metrics/loggers.py:486`, `:499`). So each of them is copied, and nothing is ever added to the copy.
- On upstream's sample one scrape of the gateway merges 22 families with 24 series. 21 of the families have one series. 11 are histograms, with 217 buckets, and each bucket is copied with three allocations (`:136`, `:137`). The page captured from vLLM 0.34 (`bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt`) gives the same counts with 211 buckets. This was counted with two ad-hoc scripts, not functions of this repository, from the metric lists of `pkg/cache/cache_metrics.go` and the registry in `pkg/metrics/metrics.go`.
- Its share of the worker's samples is in the profile of `4d8f5a26`, which has the tree of the first change's last head (`results/scrape/pr12/m1-4d8f5a26/`: upstream's sample, `GOMAXPROCS` 1):

  | Part | Lines | CPU | Allocated bytes |
  |---|---|---:|---:|
  | The whole merge | | 2.77 % | 6.20 % |
  | Copying the values | `:120` to `:140` | 2.0 % | 5.0 % |
  | The new series and its labels | `:114` to `:118` | 0.2 % | 0.6 % |
  | Building the group keys | `:69` | 0.31 % | 0.55 % |

  The rest is the loop, the map and two slices. The figures come from `go tool pprof -top -cum -lines -nodefraction=0 -focus '/pkg/cache\.\(\*Store\)\.worker$' -relative_percentages` on `cpu.pprof`, and with `-sample_index=alloc_space` on `mem.pprof`; the second and third rows add up the lines named.
- The gateway is not the only one that runs it. The controller manager starts the same cache and worker when its model-adapter controller is on (`cmd/controllers/main.go:297`, `pkg/cache/cache_init.go:546`), and its pod autoscaler reads single metrics through the same fetch (`pkg/controller/podautoscaler/metrics/fetcher.go:103`, `:291`).

**What "unchanged" means for this change.** For every body the text parser accepts:

- each family has the same series in the same order, with the same labels in the same order;
- each series has the same value, bit for bit, as its readers read it: `GetCounterGaugeValue` and `GetHistogramValue` (`pkg/metrics/utils.go:184`, `:199`), and every bucket's bound and count;
- the merge writes into no parsed series and no parsed value. The family's `Metric` field is assigned, as today (`:44`).

One thing inside does differ. A histogram without a `_sum` or a `_count` line has a nil pointer there (`text_parse.go:450`, `:452`). Today's copy turns it into 0; with P2-A (a) a series that is alone in its group keeps it. Its one reader goes through getters, which give 0 for nil (`utils.go:209`, `:210`), so the difference cannot reach a result, and the tests compare what readers read.

**P2-A. How the copy is avoided.**

| Option | For | Against |
|---|---|---|
| (a) One path, with the copy made later. A series that is alone in its group shares its value with the parsed series; the value is copied when a second series joins the group | A one-engine pod copies no value. One loop and the same copying code, called later, so the result is the same for every body, two lines with the same labels included. Nothing parsed is written | The copy of a group of several engines moves too, which is more than the issue's sentence says. A merged series can now share its value with a parsed one, and a later change could write into it by mistake: a test guards that. The keys are still built |
| (b) A fast path: where all series of a family have the same `engine`, drop the label and return; every other family as today | The path of several engines stays untouched, as the issue words it. Saves the keys too | A second path to keep equivalent, which the review of #3828 turned down for about 1 % of a scrape. And it is not equivalent as it stands: the parser keeps two lines of a gauge or a counter with the same labels as two series (`text_parse.go:407`), which today's merge adds up (5 and 5 give 10) and this path would leave as two |
| (c) Take the label out of the parsed series' own slice | The fewest allocations | Writes into parsed series. #3096's review checked that the merge does not do that, and #3818 promises it. Change 4 would later reuse series that have lost their label |

Recommendation: (a). Chosen on 2026-12-15: (a).

*How (a) works.*

1. The first series of a group becomes a new series with the same labels but `engine`. Its value is the parsed series' own.
2. When a second series joins the group, the merged series first gets a copy of its value, made by today's copying code (`:120` to `:140`). Then `addSeries` adds, as today.
3. The keys, `addSeries`, the mean of the four gauges and the order of the series stay as they are. The mean touches only groups of two or more (`:82`), and those are copied by then.

*What the code has to keep.* The first two would end the process if missed: the worker is a plain goroutine without a `recover` (`pkg/cache/cache_init.go:307`, `cache_metrics.go:400`).

- The copy is today's code, not a clone of the parsed value. `addSeries` reads through the pointer to the sum (`:146`), which is nil for a histogram without a `_sum` line. Today's copy has a 0 there (`:133`).
- A series can have no label at all (`text_parse.go:265`) in a family where another has `engine`. A label slice made with room for one label fewer than the series has would panic on it.
- A sample's timestamp (`text_parse.go:487`) is not carried over today and stays out.

*The issue's wording.* #3818 says that multi-engine families keep the current path; its triage says "Skip the copy on the one-engine merge". Under (a) a group of several engines runs the same steps, with the copy made at its second series instead of its first. The pull request's description says so. Nothing is asked in the issue first, because the function and the result stay what the issue names.

*Smaller variants set aside.*

- Returning early for a family with one series, without building its key. It would save at most the 0.31 % and 0.55 % above, for a special case in the code. It can be offered if the review asks about the keys.
- An `addSeries` that returns a new value and never writes, so that nothing has to be copied. Each further engine would allocate a whole histogram: for four engines about twice today's bytes per bucket, by counting.

*Expected effect, by arithmetic; not a measurement.*

- Allocations: the value copy makes 773 per scrape of the sample, counted from the code, of 13,272 (`results/scrape/pr12/m1-table.md`): 5.8 %.
- Bytes: 5.0 % of the worker's.
- Time: about 2 %. The copy's lines hold 2.0 % of the worker's CPU samples and 1.7 % of all samples; what less garbage saves is not in these figures. For the first change the same arithmetic gave about 5 % (section 5.19, P1-A (c)), and 5.2 to 5.4 % was measured.

*What it means for change 4.* Change 4 would keep the parse of an unchanged family from one scrape to the next. Since (a) never writes into a parsed series, a kept one stays good. If change 4 keeps the merged series as well, an unchanged family is not merged again, and this change then saves only on the families that did change.

**The tests.** Not an option: the triage of #3818 asks for differential tests in every pull request. They go into a new file, `pkg/metrics/engine_series_test.go`.

- *Reference.* Verbatim copies of `mergeFamilyEngines` and `copyWithoutEngine` at the base. They leave with the last pull request of the series, as agreed on #3828 for the copy of `GetPercentile`; the edge cases stay as ordinary tests.
- *Inputs.*
  - Upstream's sample with all its families, because the pod autoscaler parses every family (`engine_fetcher.go:156`, `:965`).
  - The sample made into two and into four engines, with different values for each.
  - Edge cases: two lines with the same labels, in a counter and in a histogram; a family in which some series have no `engine`; a series without any label; groups of different sizes in one family; labels in another order for each engine; a histogram without `_sum`, without `_count`, without buckets; engines with different buckets; NaN, infinite and negative values; samples with timestamps; an untyped family; a summary, which the merge leaves alone (`:49`).
  - Bodies made by a fuzz target.
- *Comparison.* The three points of "What 'unchanged' means" above.
- *Nothing parsed is written.* After the merge the parsed series equal those of a second parse of the same body. This needs a test of its own: a merge that forgets the copy at the second series still gives the right numbers, because the series it spoils is not read again.
- *Allocations.* `testing.AllocsPerRun` of the new code against the reference: fewer for one engine, not more for four.
- The package's tests also run under `-race`. Deliberate bugs are tried by hand, and the pull-request text lists each with the test that fails for it.

*As built on 2026-12-15.* `copyWithoutEngine` is split in two. `withoutEngine` makes the new series and shares the value; `copyValue` is the copying code, and `mergeFamilyEngines` calls it when `engines[i]` is 1, just before a second series is added. What differs from the text above, or was not in it:

- The condition of the mean, `engines[i] > 1` (`:82`), has a second task now: it keeps the mean from writing into a value that is still shared.
- Two more readers look at the merged gauges, `readOmniStageGauge` and `sumModelServingPodGauge` (`engine_fetcher.go:612`, `:634`). They also ask whether a value is nil, so the comparison includes that. The parser always sets it (`text_parse.go:422`).
- On the one-engine sample the tests also require that no value was copied: each merged series still points at the parsed series' value.
- "Not more for four" is checked with a margin of 16 allocations. `addSeries` builds a map per histogram, Go seeds each map at random, and the count of either version moves by a few from run to run. A copy at every join would add about 2,200.
- The reference holds copies of the two functions that changed. `addSeries` and `labelKeyWithoutEngine` are used by both sides, so the comparison would not show a mistake in them. A later change to either copies them into the reference first.
- Counted on the code, merging the 22 families that the gateway reads takes 175 allocations instead of 948: the 773 fewer that are given above by counting. With every family of the sample it is 581 instead of 1,681, which is what the test prints.

**P2-B. The numbers before and after.**

| Option | For | Against |
|---|---|---|
| (a) As P1-D: `BenchmarkPodMetricsScrape` at the base and at the head on the rented machine, 10 interleaved rounds at `-cpu=1,2,4`, and one profile per commit. For several engines, the allocation test above | What the triage asks for, with a tool that exists | The sample has one engine, so no time is measured for a pod with several |
| (b) As (a), and the same on a body of four engines made from the sample | Time for both kinds of pod | The bundle, the machine's script and the import take no payload for a pull request, so all three change, for a path that runs today's steps in another order |

Recommendation: (a). Chosen on 2026-12-15: (a).

- *One change to the runner.* It pins the sha256 of upstream's benchmark file (`bench/run-scrape-bench.sh:84`), and upstream has since added another benchmark to that file, `BenchmarkUpdatePodMetricsSaturated`. `BenchmarkPodMetricsScrape` is the same text. The runner and the bundle maker take the new file's sum beside the old one, which the README's commands for the first change's numbers still need; the base and the head must have the same one. Nothing else of the method changes. *As built on 2026-12-15:* the new sum is `BENCH_FILE_SHA256_3832`, after the pull request that changed the file, #3832 (`fdc7b0eb`).
- The run is named `pr2`.
- Time, bytes and allocations are reported as they come out. If the time does not fall significantly at some `GOMAXPROCS`, the pull request says so.

*Result* (`results/scrape/pr2/`; the run of 2026-12-16, 01:27Z to 01:34Z, on the machine of section 5.17's numbers). Base `b443880f` against head `018cc673`, n = 10 each, at `GOMAXPROCS` 1, 2 and 4 (`m1-compare.txt`):

- time −2.07 %, −2.33 % and −1.39 % (p = 0.000, 0.001 and 0.000);
- bytes −5.21 %, −5.10 % and −5.33 %, and allocations −5.89 %, −5.90 % and −5.90 % (every p = 0.000).

Expected were about 2 %, 5.0 % and 5.8 %. A scrape makes 772 allocations fewer, where 773 were counted. In the profiles the merge falls from 3.02 % to 1.03 % of the worker's CPU samples and from 6.21 % to 1.31 % of its bytes; what is left is mostly the group keys.

**P2-C. The live-cluster evidence.**

| Option | For | Against |
|---|---|---|
| (a) The protocol of section 5.20 as it is, at the new base and head, with two one-engine pods | Nothing to prepare. Covers what the change is about: the histograms of one-engine pods, compared line by line | The merge of several engines, whose copy moves with P2-A (a), runs in tests only |
| (b) As (a), with one of the two engine pods replaced by a vLLM with two engines (`--data-parallel-size 2`) | Both kinds of pod in one session, with real engines. The comparison and its rules do not change: they count pods and compare pages, not engines | Whether a third engine fits the node is open, so it takes a trial first, and an overlay for the engines |
| (c) As (a), with the engine pods' gauges and counters compared too | Every kind of series that passes through the merge | It shows little at rest. In the four accepted pages of 2026-12-12 (`runs/gwexport-2`) `num_requests_running`, `num_requests_waiting` and `kv_cache_usage_perc` are 0 and `engine_sleep_state` is 1 for both pods every time. The counters grow with every scrape (#3649), so only their labels could be compared. The comparison code changes |

Recommendation: (b), and (a) if the trial fails. Chosen on 2026-12-15: (b).

- *What (b) rests on*, by reading vLLM v0.34.0: its CPU documentation names data parallel as supported (`docs/getting_started/installation/cpu.md:313`), and its metrics have one series per engine, labelled with the engine's index (`vllm/v1/metrics/loggers.py:499`, `:504`).
- *The trial* comes first, on the local cluster: a pod with two engines beside a pod with one. It passes if both become Ready and stay up, and the first one's `/metrics` has series with `engine="0"` and with `engine="1"`.
- *Memory* is what may fail it. Two engines are the most the node held so far, at about 2.7 GiB each and 8.3 of 9.7 GiB in all (section 5.1). Each engine now takes 1 GiB for its KV cache (`VLLM_CPU_KVCACHE_SPACE`, `cluster/vllm/vllm.yaml`), and the 20 short requests need far less, so the trial makes that smaller.
- *No KV events on the two-engine pod.* vLLM adds an engine's rank to the port of both event endpoints (`vllm/distributed/kv_events.py:362`, `:363`, `:572`). Here the second engine would publish on port 5558, where the first one answers replay requests (`cluster/vllm/vllm.yaml`). The check routes with `random` and reads no prefix index, so it does not need the events.
- *Two points that the tool does not check* are read from the engine pages it stores, and are reported: in every reading the two-engine pod's page has both values of `engine`; in S1 each of its two engines has a histogram with a `_count` above 0. An S1 without the second does not count, because adding an engine that is all 0 shows little.
- *The trial passed* on 2026-12-16, 03:01Z to 03:09Z (`WORKLOG.md`, 2026-12-15). The session uses the engines that ran in it, `cluster/vllm-dp2/`:
  - 128 MiB of KV cache for each of the three engines, set by `--kv-cache-memory-bytes`; the two-engine pod has a memory limit of 6 GiB and one API server process;
  - two variables without which, by reading, the second engine does not start on a node with one memory node: `CPU_VISIBLE_MEMORY_NODES=0,0` and `VLLM_CPU_OMP_THREADS_BIND=0-3|4-7` (`vllm/platforms/interface.py:318` to `:326`, `vllm/utils/ompmultiprocessing.py:155` to `:162`, `:217`);
  - Docker's memory limit at 12 GB, which gives the node 11.6 GiB. The pods start one after the other, the two-engine pod first.
- Both engines get requests although the 20 are sent one by one: after each choice vLLM starts at the next engine (`vllm/v1/engine/core_client.py:1873`). In the trial 8 requests went 4 and 4.
- *Result* (`results/gateway-export/pr2/`; the session `runs/gwexport-3` of 2026-12-16, 03:28Z to 03:29Z, with no repeat).
  - S0, before any request: valid. Each image's reduction has 470 lines, 235 for each pod, and no percentile line. The two are byte-identical.
  - S1, after 20 requests that all returned 200, 11 served by the one-engine pod and 9 by the two-engine pod: valid. Each image's reduction has 554 lines, for each pod 241 histogram lines and 36 percentile lines. The two are byte-identical.
  - The two points above hold: every page of the two-engine pod has both values of `engine`, and in S1 all 16 histogram families of each of its engines have observations.
- *The cluster* stays installed from `1d3b1b00`, and only the gateway image changes (V1-A (a)). Between that commit and `b443880f` nothing changed under `api/`. The gateway's role gained `get` on nodes (#3824); without it the gateway logs that once and goes on without the lookup (`pkg/cache/pod.go:424` to `:429`). Both images have that code.

**The base, the branch and the references.** Particulars, after the pattern of P1-F.

- *Base.* Upstream main at the commit the fork is synced to, `b443880f` or later. If `engine_series.go` has changed by then, this section is read against it again.
- *Branch.* `<name>/patch-one-engine-merge-without-copy`.
- *Files.* `pkg/metrics/engine_series.go` and the new test file.
- *Title prefix.* `[Misc]`, as #3828. The text says "Part of #3818", change 2 of 4, and names the controller manager and the pod autoscaler beside the gateway.

**Steps.** Those of section 5.19: the change and its tests on an export of the base; the review line by line; the commit in the fork; P2-B; the trial and P2-C; the text. Each run starts on its own go-ahead.

*As merged on 2026-12-16* (`WORKLOG.md`, 2026-12-16). The review found the change correct and suggested one sentence: merged series may share values with the parsed ones, so callers must not write into them. `299e046c` adds it to the doc comment of `mergeEngineSeries`, two lines and no code, so P2-B and P2-C were not repeated and stand for `018cc673`. The pull request was approved and merged at 06:04Z, by squash, as `41c10195` on upstream main: two files, +489 −10.

**Not covered.**

- The time per scrape of a pod with several engines (P2-B (a)).
- Gauges and counters on the cluster (P2-C (c)), and the controller manager there. The tests cover the merge that all of them share.
- Engines on GPUs, SGLang and the ModelClaim path.

### 5.23 The third pull request for #3818: the label work of each export

Status: **confirmed on 2026-12-19: P3-A (a), with the labels built only when something is exported; P3-B (a) and (b); P3-C (a). P3-A was put to the maintainers on #3818 on 2026-12-19 at 14:28Z, because (a) is not the mechanism the issue names and does not need the base its triage names. They answered at 16:57Z: (a), on main, with the conditions under P3-A and the benchmark of P3-B (b). The change, its tests and its benchmark are built on an export of `d438dc6e` and checked there ("As built" below). The tooling for P3-B (b) is built. On 2026-12-21 the patch was made again on `f4472fdc`, upstream's main after #3653 was merged, with its content unchanged ("Read again on 2026-12-21" below). It is one commit in the fork, `aa91798f`, on `f4472fdc`, pushed to the fork on 2026-12-21. P3-B ran on 2026-12-22 and its result is placed (`results/scrape/pr3/`, under P3-B below). P3-C ran on 2026-12-22 and passed: both states valid, no difference (`results/gateway-export/pr3/`, under P3-C below). The pull request was opened on 2026-12-22 at 03:04Z as vllm-project/aibrix#3973, at the head `aa91798f`, ready for review. Its CI passed, and its first review, of 2026-12-22, asks for simpler tests before it approves and offers one optional cleanup; the choices are at the end of this section ("The first review round"). The round was answered on 2026-12-22 with a second commit, `e40889ef`, measured and compared on the cluster again. It was approved and merged the same day at 23:57Z, by squash, as `46008965` ("As merged" at the end of this section).** Change 3 of the four agreed on vllm-project/aibrix#3818, prepared by the steps of section 5.19. This section holds its options, P3-A to P3-C, what its tests would compare, and the particulars of its base and branch.

**What was read first.** On 2026-12-19, by reading only: upstream through `gh api` and the fork's clone at main `d438dc6e`, 14 commits after #3893's merge `41c10195`; `client_golang` v1.20.2, the version of `go.mod`; #3653 at its head `2dc9345d`. Line numbers of AIBrix are those of `d438dc6e`, and a line without a file is of `pkg/metrics/custom_metrics.go`.

- `custom_metrics.go` is the same blob at `018cc673`, at `41c10195` and at `d438dc6e`. So the profile of `results/scrape/pr2/m1-018cc673/` is a profile of today's code on this path, with today's line numbers. `pkg/cache/cache_metrics.go`, `collectors.go` and `pod.go` are unchanged since `41c10195` too.
- `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md` and the pull-request template are unchanged since `b443880f`.
- Of the 73 open pull requests only #3653 changes `custom_metrics.go`. No other open issue or pull request names `buildMetricLabels` or `orderedGaugeLabelValues`.
- The benchmark file is the one of `BENCH_FILE_SHA256_3832` (`bench/run-scrape-bench.sh:91`), so the runner takes it as it is.

**What the export does today.**

- The worker exports each metric of a scrape with `EmitMetricToPrometheus` (`:461`; `pkg/cache/cache_metrics.go:445`, `:469`). Every call first builds the labels of its series with `buildMetricLabels` (`:543`): through `emitGaugeMetric` (`:239`) for a gauge, through `emitCounterMetric` (`:244`) for a counter, and directly for anything else (`:479`).
- `buildMetricLabels` calls `DefaultMetricLabels` (`:580`), which returns a new map of nine labels: `namespace`, `pod`, `model`, `lora_adapter`, `engine_type`, `roleset`, `role`, `role_replica_index` and `gateway_pod`. Without a pod there are three (`:582`). It then copies the map's keys into a slice, sorts them (`:552`), and looks each one up again to fill the names and the values (`:553` to `:556`). The labels of the metric itself, the extras, follow in their own sorted order, without an empty name and without a name the defaults have (`:558` to `:574`).
- Four of the nine are looked up in the pod: the engine type in a label (`pkg/metrics/utils.go:261`, which takes the pod by value), and the role set, the role and the replica index in the containers' environment (`pkg/utils/pod.go:499`), the role in a pod label first (`:613`). `model` and `lora_adapter` come from the routing context, which the worker makes for each call.
- A gauge is set by `defaultSetGaugeMetric` (`:211`). It puts the values into the order of the names the gauge was registered with (`orderedGaugeLabelValues`, `:199`), through a map from name to value and a new slice. A gauge is registered with the names of its first call (`:187` to `:194`). So for a metric whose label names do not change, the registered names are the names of every call, in the same order.
- A histogram is stored by `SetHistogramMetric` (`:288`), which reorders only when the names differ from the registered ones (`:310`). Its three percentile gauges are then set or deleted one by one (`:486` to `:503`), each through the gauge path. A counter goes through `defaultIncrementCounterMetric` (`:249`), which builds a map and a slice of its own (`:254`, `:281`).
- Counted on upstream's sample with the benchmark's pod: one scrape calls `buildMetricLabels` 27 times, for 4 gauges, 6 counters, 12 histograms and 5 metrics that are read as the value of a label (`kv_cache_block_size`, `kv_cache_num_gpu_blocks`, `max_lora`, `running_lora_adapters`, `waiting_lora_adapters`). For those 5 nothing is exported, because the labels are built before the check for a histogram value (`:479`, `:480`). 24 of the 27 calls have one extra, 2 have two and 1 has none. The gauge path runs 40 times, for the 4 gauges and the 36 percentiles, and all 40 times the names equal the registered ones. This was counted with counters added to a scratch copy of `d438dc6e` and one test that runs the benchmark's scrape, not with a function of this repository.
- Their shares of the worker's samples, in the profile of `018cc673` (`results/scrape/pr2/m1-018cc673/cpu.list.txt` and `mem.list.txt`: upstream's sample, `GOMAXPROCS` 1, 7,510 CPU samples under the worker):

  | Part | Lines | CPU | Allocated bytes |
  |---|---|---:|---:|
  | `buildMetricLabels`, all of it | `:543` to `:576` | 3.81 % | 5.27 % |
  | The map of `DefaultMetricLabels` | `:589` | 0.92 % | 3.00 % |
  | The slice of keys, the loop over the map, the sort | `:548` to `:552` | 1.48 % | 0.65 % |
  | The slices of names and values, and the lookups that fill them | `:545`, `:546`, `:553` to `:555` | 0.81 % | 1.55 % |
  | The extras | `:558` to `:572` | 0.52 % | 0.08 % |
  | The lookups in the pod | `:594` to `:597` | 0.08 % | none |
  | `orderedGaugeLabelValues`, all of it | `:199` to `:209` | 2.21 % | 5.21 % |
  | The map and the slice of `defaultIncrementCounterMetric` | `:254`, `:256`, `:281` to `:283` | 0.48 % | 0.82 % |

  The second to the sixth row add up to the first, but for rounding. The lookups in the pod are 6 of the 286 CPU samples of `buildMetricLabels`. The benchmark's pod has no containers (`pkg/cache/cache_metrics_test.go:1097`), so the environment costs nothing there; what it costs on a pod with an environment is not measured.

**#3653.** The pull request the triage of #3818 names as this change's base.

- It is open since 2026-11-28 and fixes #3649: engine counters are added in full on every scrape. At `2dc9345d` it adds `SetCounterSnapshotMetric`, a collector for counters and `EmitEngineMetricToPrometheus`, and it switches the worker's two calls and the ModelClaim path to that function. In `custom_metrics.go` it changes the imports and the block of variables and inserts after `:287`, after `:507` and after `:519`. It changes neither `buildMetricLabels` nor `orderedGaugeLabelValues`, and its new code calls both.
- The triage of 2026-12-10 says "Base the label-cache change on #3653 while that PR is open, since it edits the same emit path", and "If that PR merges or changes first, rebase onto it."
- Its state on 2026-12-19: no approval of its head. A maintainer's review of 2026-12-18 makes three suggestions, which it calls non-blocking, and asks for a benchmark. One of them is the check of `SetHistogramMetric`, names against registered names, before `orderedGaugeLabelValues` in the counter's delete. The author answered on 2026-12-19 that the benchmark comes first. So it will change again.
- Its `custom_metrics.go` merges without a conflict with a copy of main's in which every line of `DeleteGaugeMetric` (`:128` to `:144`), of `orderedGaugeLabelValues` and the three gauge functions (`:199` to `:233`) and of `buildMetricLabels` (`:543` to `:576`) is changed (`git merge-file`, exit 0).

**What "unchanged" means for this change.** Confirmed with the choice of 2026-12-19.

- `buildMetricLabels` returns the same names and the same values, in the same order, as the code it replaces. This holds for every pod, routing context and set of extras: without a pod, without a context, with an extra that has a default's name, with an extra whose name is empty, with the role in the pod's label or in its environment.
- After the same calls, a registry gathers the same families: the same series with the same label names, label values and sample values. The calls are those of the gauge functions (set, add one, take one, and the two deletes), with names in the registered order, in another order, and with fewer and with more names than registered.
- No slice handed to these functions is written into. `buildMetricLabels` returns new slices on every call, as today, because the first histogram call of a metric keeps the names it is given (`:301`, `:333`).
- The export of a metric that has neither a gauge's, a counter's nor a histogram's value leaves the registry as it was, as today.

**P3-A. How the label work is cut.**

| Option | For | Against |
|---|---|---|
| (a) In `custom_metrics.go` only, without a cache. `buildMetricLabels` writes the default labels in their sorted order directly: no map, no sort, no slice of keys. The gauge functions and `DeleteGaugeMetric` pass the values through when the names equal the registered ones, as `SetHistogramMetric` does | Takes out what the profile shows: the map, the sort and the keys, and the reordering. No state, so nothing that can go stale. Export and delete go on building their labels with one function. No new exported name and nothing in `pkg/cache`. It shares no changed line with #3653, so it can start from main | It is not the mechanism of the issue's sentence, a cache on the `*Pod`, and not on the base its triage names: the issue is asked first. The lookups in the pod stay. The sorted order of the nine names would be written down beside `DefaultMetricLabels`, so both have to come from one list |
| (b) The issue's sentence. The pod's default labels are made once for each cache `*Pod`, as `gatewayMetricLabelsOnce` does for the gateway's own gauges (`pkg/cache/pod.go:46`, `collectors.go:51`), and handed to a new export function. The gauge part as in (a) | Saves the lookups in the pod as well. It is the wording that was accepted | The lookups are 6 of the function's 286 CPU samples. `pkg/metrics` cannot see the cache's `Pod`, because the cache imports it, so it takes a new exported type or function, and the worker's two calls change: the lines #3653 changes. Based on #3653, it follows every change of that pull request. A delete would still build its labels from the pod (`:515`), so two paths have to give the same labels, or the series of a deleted pod stay |
| (c) Wait until #3653 is merged, then choose | No rebase | Open since 2026-11-28 and about to change again. Nothing in (a) depends on it |
| (d) A cache inside `pkg/metrics`, keyed by the pod object | No new function for the callers | Nothing tells `pkg/metrics` that a pod object was replaced. Its entries would need a rule of their own to be dropped, or they collect |

Recommendation: (a). Chosen on 2026-12-19: (a), after the maintainers' answer.

*On 2026-12-22, with the numbers of P3-B:* a prototype of (b) on a branch of its own, measured against (a) and reported, was considered and not built. What it could show is bounded by the lookups in the pod, 0.06 to 0.53 % of a scrape on the measured pods, less what the cache itself costs, and the answer on the issue defers the cache unless a measurement shows a meaningful benefit. The pull request's text gives the figures; a prototype can follow if the maintainers ask for one.

*The answer on the issue,* 2026-12-19 at 16:57Z, from the maintainer who accepted the RFC: "I prefer the simpler approach you proposed for change 3. Please proceed directly against `main`, independently of #3653. Keep the counter changes in #3653 as proposed." Its conditions:

- "a single source of truth for the default label definitions": step 1 below.
- "share the matching-order fast path across gauge operations, including deletion": one function holds the check, and every gauge operation calls it (step 3). `DeleteGaugeMetricForPod` is one of the deletions, so it takes the check too.
- "The differential tests should cover reordered labels, extras that collide with defaults, and nil pods": all three are among the inputs of the tests below.
- A benchmark on "a realistic pod spec containing multiple containers and 50–100 environment variables", which "should tell us how much time the lookups still take": P3-B (b).
- A cache per pod is deferred "unless those measurements show a meaningful benefit": option (b) above stays out.

No reply was posted. Two points are not known on the issue, and the pull request's text states them: the labels built only when something is exported (step 4), and the four pods of P3-B (b).

*How (a) works.*

1. One function gives the default labels as names and values in sorted order: `engine_type`, `gateway_pod`, `lora_adapter`, `model`, `namespace`, `pod`, `role`, `role_replica_index`, `roleset` with a pod, and `gateway_pod`, `lora_adapter`, `model` without one. `DefaultMetricLabels` builds its map from it and keeps its signature, so the names are in one place.
2. `buildMetricLabels` appends the extras as today: sorted, without an empty name and without a default's name.
3. One function holds the check: it returns the values as they are when `slices.Equal` finds the names equal to the registered ones, and reorders them with `orderedGaugeLabelValues` otherwise. `defaultSetGaugeMetric`, `defaultIncGaugeMetric`, `defaultDecGaugeMetric`, `DeleteGaugeMetric` and `DeleteGaugeMetricForPod` call it. `DeleteGaugeMetricForPod` loses the map it builds by hand (`:161` to `:168`), which does what `orderedGaugeLabelValues` does.
4. `EmitMetricToPrometheus` builds the labels only when there is a histogram value to export: the build moves behind the check (`:479`, `:480`).

*What the code has to keep.*

- Without a pod only three names are defaults. An extra named `pod` or `namespace` is kept then, and dropped when there is a pod (`:564`).
- An extra with a default's name is dropped even when its value differs; the default's value is the one exported (`:564`). An engine's own `engine_type` label is such an extra (`pkg/cache/cache_metrics.go:1242`).
- New slices of names and values on every call (above).
- Equal names leave nothing to reorder. A gauge cannot be registered with one name twice (`client_golang`, `prometheus/desc.go:139`, through `promauto/auto.go:305`), so names that equal the registered ones hold each name once, and the reordering would return the values as they are.
- The values that are passed through are not kept by the library: it copies them when it creates a series (`prometheus/vec.go:503`, `:644`) and only reads them otherwise.
- `DeleteGaugeMetric`'s case of a gauge registered without names (`:139`) stays.

*The issue's wording.* #3818 says "Cache the pod-derived labels on the `*Pod`, as `gatewayMetricLabelsOnce` (#3511) does, and pass gauge label values through when the names equal the registered ones", and its triage names #3653 as the base. (a) keeps the second half. For the first it reaches the same labels a cheaper way, and it needs no base but main. That is another mechanism than the accepted one, so the issue is asked before anything is built. The comment gives the two rows of the table above, the 6 of 286 samples, the two steps of (a), the merge with #3653's file, and asks whether (a) is fine or the cache on top of #3653 is preferred.

*Smaller variants.*

- Building the labels only when something is exported: in `EmitMetricToPrometheus` the build moves behind the check for a histogram value (`:479`, `:480`), which saves 5 of the 27 builds of a scrape of the sample. Chosen on 2026-12-19, as step 4 above. It is not in the comment on the issue; the pull request's text says it.
- The same check of names in `defaultIncrementCounterMetric`: left out. #3653 takes the engine counters off this function, and its insertion begins right after it (`:287`).
- No sort and no slice of keys for a single extra: left out, a special case for one allocation.
- `DeleteGaugeMetricForPod` (`:146`) builds a map of its own. This section first left it as it is, because it runs only when a pod leaves; by the maintainers' condition it takes the shared check (step 3).

*Expected effect, by arithmetic; not a measurement.* From the lines of the profile and the counts above. Counted with `testing.AllocsPerRun` on an untouched export of `d438dc6e`: a build makes 5 allocations without extras and 6 with one or two, and a reordering makes 2 for 9 to 11 names.

- Allocations: the map (2) and the keys (1) go from every build, which leaves 2, or 3 with extras. The 5 builds that export nothing go whole; each has one extra. The reordering goes from all 40 gauge calls. For a scrape of the sample that is 161 allocations in the builds today and 65 after, and 80 in the gauge calls today and none after: 176 fewer of 12,337 (`results/scrape/pr2/m1-018cc673/raw.txt`: 12,337 in 6 of its 10 rounds at one CPU, 12,336 in 4), 1.4 %. Without step 4 it would be 161.
- Bytes: the map, the keys and the reordering are 3.00 %, 0.65 % and 5.21 % of the worker's, together 8.9 %. Step 4 adds 5 of 27 parts of the slices of names and values, about 0.3 %.
- Time: the lines that go hold 0.92 %, 1.48 % and 2.21 % of the worker's CPU samples, and most of the lookups in the 0.81 %: 4.6 to 5 %, less the check of names. Step 4 adds 5 of 27 parts of what is left of a build, about 0.2 %. What less garbage saves is not in these figures. For the first two changes the same arithmetic gave about 5 % and about 2 %, and 5.2 to 5.4 % and 1.4 to 2.3 % were measured.
- Option (b) of P3-A would add the lookups in the pod: 0.08 % of the CPU samples on the benchmark's pod. P3-B (b) measures them on pods with an environment.

*What it means for change 4.* Change 4 would reuse the parse of a family whose text has not changed. The export still runs on every scrape, so what this change saves stays whatever change 4 does.

**The tests.** Not an option: the triage of #3818 asks for differential tests in every pull request. They would go into a new test file in `pkg/metrics`.

- *Reference.* Verbatim copies, at the base, of `buildMetricLabels` and `DefaultMetricLabels`, and of `orderedGaugeLabelValues` with the gauge functions that change. They leave with the last pull request of the series, like the copies of the first two changes.
- *Inputs.*
  - Pods: none; a plain one; one with the role in its label; one with the role set, the role and the replica index in the environment of the first or of a later container; one with the engine label.
  - Routing contexts: none, a model, a model with a LoRA adapter.
  - Extras: none, one, several; an empty name; a default's name with another value; names that sort before and after the defaults.
  - A fuzz target over the pod's fields and the extras.
- *Comparison.* The three points of "What 'unchanged' means" above. For the gauge functions the same calls go into two registries, one through the reference and one through the new code, and what the two gather is compared.
- *Allocations.* `testing.AllocsPerRun`: three fewer for a build, two fewer for a gauge call whose names equal the registered ones, and no more than before for one whose names differ.
- *Nothing exported, nothing built.* For a metric that is read as a label's value, the registry is as before the call, and the call makes no allocation for labels (step 4).
- The maintainers' three cases are among the inputs: names in another order than the registered one, an extra with a default's name, and no pod.
- The package's tests also run under `-race`. Deliberate bugs are tried by hand, and the pull-request text lists each with the test that fails for it.

*As built on 2026-12-19,* on an export of `d438dc6e` (`WORKLOG.md`, 2026-12-19). The patch adds 60 lines to `custom_metrics.go` and removes 46, and it adds two files: the tests (797 lines) and the benchmark (95 lines).

- `defaultMetricLabels` returns the default labels' names and values in sorted order, in new slices. The names are two package variables, one with a pod and one without. `DefaultMetricLabels` builds its map from it. `buildMetricLabels` uses it directly, and asks `slices.Contains` of the default names whether an extra has a default's name.
- `canonicalGaugeLabelValues` holds the check of step 3, and the five gauge functions call it.
- `EmitMetricToPrometheus` builds the labels inside the check for a histogram value.

What differs from the text above, or was not in it:

- The reference holds copies of the eight functions whose bodies change. `EmitMetricToPrometheus` is one of them, for step 4. `orderedGaugeLabelValues`, which the text above names, does not change and is not copied.
- `DefaultMetricLabels` makes 4 allocations where it made 2, because it builds its map from the two slices. It is not on the scrape's path: it runs once when the cache's package starts (`pkg/cache/collectors.go:34`), once for each pod object (`:54`), and when a pod of a ModelClaim is updated (`pkg/cache/modelclaim.go:317`).
- `resolvePodRole` does not change and has no copy, so a comparison with the reference cannot show a role read from the wrong place. A test states the expected roles outright.
- The fuzz target also runs the gauge functions, whenever the names it built can be registered.
- A delete for a pod whose names equal the registered ones must allocate exactly what the build of its labels does, not only less than before.
- 23 deliberate bugs were tried, and each fails a test.
- Allocations as the tests count them: a build 2 and 3, where the reference makes 5 and 6; a gauge call with the registered names 2 fewer than the reference; a delete for a pod 3, where the reference makes 8; the export of each of the five metrics that are read as a label's value none, where the reference makes 6.

**P3-B. The numbers before and after.**

| Option | For | Against |
|---|---|---|
| (a) As P2-B: `BenchmarkPodMetricsScrape` at the base and at the head on a rented machine of the same type, 10 interleaved rounds at `-cpu=1,2,4`, and one profile per commit | What the triage asks for, with a tool that exists and takes this benchmark file | The benchmark's pod has no containers, so the lookups in the pod cost nothing in it. The machine of the earlier numbers is deleted, so the run is on a new one of the same type, and only its own base and head compare |
| (b) As (a), and a benchmark of `buildMetricLabels` alone, on a pod with containers and an environment | Says what (b) of P3-A would add on such a pod | A benchmark that is not upstream's. It is needed only if the answer on the issue turns on the lookups |

Recommendation: (a), and (b) only if the maintainers ask for the cache. Chosen on 2026-12-19: (a) and (b); the maintainers' answer asks for (b), with several containers and 50 to 100 environment variables. The run is named `pr3`.

*The benchmark of (b).* `buildMetricLabels` alone, with `-benchmem`, on four pods. Each call has a model in its routing context and one extra, as 24 of a scrape's 27 builds have.

1. No containers: the pod of `BenchmarkPodMetricsScrape`.
2. Three containers with 50 environment variables in all, none of them a role variable, and no `role-name` label. Each of the three lookups then scans every variable.
3. The same with 100.
4. A pod as the RoleSet controller renders it: with the `role-name` label (`pkg/controller/roleset/utils.go:120`) and the role variables first in every container (`:176`, `:236`), before 100 other variables in all.

*How (b) is run.*

- The benchmark is a file of the pull request in `pkg/metrics` that uses only what the base has too; `buildMetricLabels` keeps its signature. The runner copies the head's file into the base's export, so both commits run the same benchmark.
- On the machine of (a), after its rounds and profiles: 10 interleaved rounds of the two commits' `pkg/metrics` test binaries, each `-test.count 1 -test.cpu 1 -test.benchmem`, compared with `benchstat` at the import.
- The time of the lookups at the head is a pod's time less that of the pod without containers. Times the 22 builds of a scrape, it is their time per scrape, to be set beside the scrape's time of (a). *At `f4472fdc` it is 23 builds ("Read again on 2026-12-21" below).*
- The runner, the bundle, the machine's script, the import and the table are extended for it. The part of (a) runs as it did for `pr2`.

*The tooling as built on 2026-12-19* (`2df713a`: `bench/make-scrape-bundle.sh`, `bench/run-scrape-bench.sh`, `bench/vm/bootstrap.sh`, `harness/scrapeimport.py`, `harness/scrapebench.py`).

- The second benchmark is asked for when the bundle is made: `bench/make-scrape-bundle.sh pr <name> <base> <head> <head url> [<head ref>] --second-bench <file> <benchmark>`. BUNDLE then has a line `second benchmark: <file> <benchmark>`, which the machine's script and the import read. Without the option a bundle, a run and its placed files are what they were.
- A run writes `raw-<benchmark>.txt` into each run directory. `meta.txt` gets the file's sha256, where the base's copy came from, the binary, and the machine's state before each round.
- The import requires the same file at both commits and 10 results of every sub-benchmark. It places `m1-compare-<benchmark>.txt` and `.csv` beside `m1-compare.txt`, and `m1-table.md` gets a second part.
- The file may not be in `pkg/cache`, the package of upstream's benchmark file: its copy into the base would change that benchmark's binary. *Since `aadc663` it may: the runner builds every commit's `pkg/cache` binary before the copy (section 5.24, "The tooling as built").*
- The table's part of differences, each pod's time less that of `no_containers` and that times 22, is written down for this benchmark by its name (`SECOND_BENCHMARKS` in `harness/scrapebench.py`). Another second benchmark is run, checked and compared, without that part. *Since `22d6c4e` it is times 23, the builds of a scrape at `f4472fdc`.*
- The table prints the lookups' time per scrape, not its share of the scrape's time. The pull request's text sets it beside the time of (a).
- A smoke runs all 10 rounds, at `-test.benchtime 100x`, where the smoke of (a) runs one.

*Result* (`results/scrape/pr3/`; the run of 2026-12-22, 01:17Z to 01:28Z, on a new machine of the type of section 5.17's numbers). Base `f4472fdc` against head `aa91798f`, n = 10 each, every p = 0.000.

- (a), at `GOMAXPROCS` 1, 2 and 4 (`m1-compare.txt`): time −6.50 %, −4.88 % and −5.05 % (1.800 ms to 1.683 ms at 1); bytes −9.65 %, −9.60 % and −9.67 %; allocations −1.45 %, −1.44 % and −1.45 %.
- Expected by the arithmetic above were about 5 % of the time, about 9 % of the bytes and, at `f4472fdc`, 179 allocations. By the medians a scrape makes 180 or 181 allocations fewer (12,475 to 12,294 at one CPU). In the profiles the build of the labels and the reordering of a gauge's values fall together from 6.07 % to 0.86 % of the worker's CPU samples and from 10.95 % to 1.60 % of its bytes; `orderedGaugeLabelValues` has no sample at the head.
- (b), at one CPU (`m1-compare-BenchmarkBuildMetricLabels.txt`): a build takes 467.2 ns instead of 1,997.0 ns on the pod without containers (−76.61 %), 703.9 ns instead of 2,248.0 ns with 50 variables (−68.69 %), 857.1 ns instead of 2,414.0 ns with 100 (−64.49 %), and 512.7 ns instead of 2,051.5 ns on the RoleSet's pod (−75.01 %). On every pod it makes 3 allocations and 336 bytes where it made 6 and 1,105.
- The lookups in the pod at the head (`m1-table.md`): 236.8 ns, 389.9 ns and 45.5 ns for a build, which is 5.45 µs, 8.97 µs and 1.05 µs for the 23 builds of a scrape. Beside the 1,683 µs of a scrape at one CPU in (a), that is 0.32 %, 0.53 % and 0.06 %: what option (b) of P3-A, the cache for each pod, could take off a scrape of such a pod. The scrape of (a) has the pod without containers, so no scrape of a pod with an environment was timed.

**P3-C. The live-cluster evidence.**

| Option | For | Against |
|---|---|---|
| (a) The protocol of section 5.20 as it is, at the new base and head, with the two one-engine pods of `cluster/vllm` | Nothing to prepare. A compared line is a series with all its labels, so the labels of every histogram series and of every percentile gauge are compared name for name and value for value. The percentile gauges go through the gauge path that changes | The engine pods' gauges and counters are not compared, and neither is what is left of a deleted pod |
| (b) As (a), with the label sets of the engine pods' gauges and counters compared too, their values left out | Every kind of series | The comparison code and the rules of section 5.20 change. These labels come from the function that makes the histograms' |
| (c) As (a), with a third state after an engine pod is deleted: no series of it is left under either image | The delete path on a cluster | A new state and a new rule in the protocol. Under P3-A (a) a delete builds its labels with the function the export uses, and the tests cover it |

Recommendation: (a). Chosen on 2026-12-19: (a).

*Result* (`results/gateway-export/pr3/`; the session `runs/gwexport-4` of 2026-12-22, 01:55Z to 01:57Z, with no repeat). Base `f4472fdc` against head `aa91798f`, on the two one-engine pods of `cluster/vllm`, recreated for the session.

- S0, before any request: valid. Each image's reduction has 470 lines in 11 families, 235 for each pod, every value 0, and no percentile line. The two are byte-identical.
- S1, after 20 requests that all returned 200, 10 served by each pod: valid. Each image's reduction has 554 lines in 12 families, for each pod 241 histogram lines and 36 percentile lines, 502 of the values other than 0. The two are byte-identical.
- Every compared line carries the nine default labels, which this change builds.
- *The cluster* stays installed from `1d3b1b00`, and only the gateway image changes (V1-A (a)); the gateways of `f4472fdc` and of the head started on it. Since `b443880f`, the base of the comparison before, `api/` and `config/` changed in the ModelClaim's and the PodAutoscaler's types and CRDs only (#3496, #3910). The gateway's role still lacks `get` on nodes (#3824): the gateway then turns its lookup of the node off, once, and goes on (`pkg/cache/pod.go:517` to `:524` at `f4472fdc`). Both images have that code.
- *The counters.* Section 5.20 leaves them out because the gateway added a scraped counter's value again on every scrape (#3649). The base has #3653, which exports an engine counter as the engine's value, so that reason no longer holds here. The protocol ran as it is. Read from the session's pages, outside of it: the engines' counters and gauges have the same names, labels and values under both images in both states (`WORKLOG.md`, 2026-12-21).

**The base, the branch and the references.** Particulars, after the pattern of P1-F.

- *Base.* Upstream main at the commit the fork is synced to, `d438dc6e` or later. If `custom_metrics.go` has changed by then, for example because #3653 is merged, this section is read against it again. On 2026-12-19 at 17:30Z main is three commits further, at `a430c7e2`, and none of the three changes a file under `pkg/metrics`. *On 2026-12-21:* #3653 is merged and the file has changed. The fork is synced to `f4472fdc`, and the reading is "Read again on 2026-12-21" below.
- *Branch.* `<name>/patch-metric-labels-without-map`.
- *Files.* `pkg/metrics/custom_metrics.go` and the new test file.
- *Title prefix.* `[Misc]`, as #3828 and #3893. The text says "Part of #3818", change 3 of 4.

**Read again on 2026-12-21, against `f4472fdc`.** Upstream main moved 17 commits past `d438dc6e` in two days, and #3653 was merged among them (`db6b3253`, on 2026-12-20): the case that "Base" above names. The fork's main is at `f4472fdc`. In this paragraph line numbers are those of `f4472fdc`; everywhere else in the section they stay those of `d438dc6e`.

- *What moved on the scrape's path.* The worker and the ModelClaim path call `EmitEngineMetricToPrometheus` (`:609`; `pkg/cache/cache_metrics.go:445`, `:469`; `pkg/cache/modelclaim.go:385`). For a counter it builds the labels with `buildMetricLabels` (`:614`) and sets a snapshot (`SetCounterSnapshotMetric`, `:293`), which copies the names when it registers (`:306`) and the values when it stores them (`:371`); `defaultIncrementCounterMetric` is no longer on a scrape's path. Every other metric goes on to `EmitMetricToPrometheus` (`:618`). The snapshot's set (`:314`) and its delete (`:638`) compare the names with the registered ones before they reorder, written in place, as the histogram's set is (`:409`). #3927 (`420d394d`) makes `http_requests_total` a counter of the pod (`pkg/metrics/metrics.go:270`), and upstream's sample has that family.
- *Counted again,* the same way, on a scratch copy of `f4472fdc`: one scrape calls `buildMetricLabels` 28 times, for 4 gauges, 7 counters, 12 histograms and the same 5 metrics that are read as a label's value. 24 calls have one extra, 2 have two and 2 have none. The gauge path runs 40 times, all 40 with the registered names. With the change 23 builds remain, where 22 remained at `d438dc6e`.
- *The shares* under "What the export does today" are of the profile at `018cc673`. `custom_metrics.go` is no longer that blob, so they are that commit's shares and not today's; the profiles of P3-B give today's.
- *The patch is the same change.* The patch file of 2026-12-19 applies to the new `custom_metrics.go` as it is. Made again from an export of `f4472fdc` (`runs/pr3818-3/f4472fdc/pr3.patch`, sha256 `adfc1675…`), it differs from that file in its `index` line and its ten hunk headers and in nothing else: 952 lines added and 46 removed, the same lines. The eight functions it changes are the same text at `d438dc6e` and at `f4472fdc`, so the reference copies are copies of the new base's functions. Their comments name `d438dc6e`, the commit they were taken at, and stay true.
- *Two points the new code raises,* each with its options. Chosen on 2026-12-21: (a) for both, so the content stays what it was.

  | Point | (a) | (b) |
  |---|---|---|
  | The two checks that #3653 writes in place, in the snapshot's set and delete | Left as they are. The maintainers' answer leaves the counters to #3653; the histogram's set has the same check in place and the patch never touched it; the patch stays the lines that were read | They call `canonicalGaugeLabelValues` too: one definition for the five gauge functions and both counter paths. It changes lines another author merged a day before, on the path this change was told to leave, with a function whose name says gauge |
  | A test through `EmitEngineMetricToPrometheus` | None. The function's body is not changed; it calls `buildMetricLabels` and `EmitMetricToPrometheus`, and the tests compare each with its copy. Upstream's own tests of it run on the patched code. The second comparison of `WORKLOG.md` covers it, over 30,000 calls and through the worker | A differential test of it, with a copy of it that calls the copies. The patch's tests would then go through the function the worker calls; the patch grows, and so does what is read line by line |

- *Expected effect at `f4472fdc`, by arithmetic; not a measurement.* The 23 builds that remain make 3 allocations fewer each (69), the 5 that export nothing go whole (30), and the 40 gauge calls make 2 fewer each (80): 179 fewer in a scrape of the sample, where it was 176. Two laptop smokes at one CPU printed 12,477 allocations at the base and 12,296 with the patch, and 12,476 and 12,297; they are smokes, not results.
- *P3-B (b).* The lookups' time is multiplied by the 23 builds of a scrape (`per_scrape` in `harness/scrapebench.py`, changed in `22d6c4e`). The whole way was smoked again on the new base: bundle, runner, import, table.
- *Checks.* All of 2026-12-19 were repeated on an export of `f4472fdc`, and the lint ran there (`WORKLOG.md`, 2026-12-21).

**Steps.** Those of section 5.19, with the scripts of P3-B (b) added: the change, its tests and its benchmark on an export of the base; the scripts; the review line by line; the commit in the fork; P3-B; P3-C; the text. Each run starts on its own go-ahead. *Amended on 2026-12-19:* this line first put the scripts before the change; the change was built first, because the scripts need its benchmark file.

**Not covered.**

- A whole scrape of a pod with an environment: P3-B (b) times the build of the labels alone, and the scrape's benchmark keeps its pod without containers.
- The reordering inside `defaultIncrementCounterMetric`, which is left to #3653.
- Engines on GPUs, SGLang, and the ModelClaim path on a cluster. The ModelClaim path exports through the same functions (`pkg/cache/modelclaim.go:401`), which the tests cover.

**The first review round, 2026-12-22.** Status: **chosen on 2026-12-22: R3-A (a), R3-B (a), R3-C (a) and R3-D (a); with R3-D (a), P3-B and P3-C are repeated at the new head (R3-E); the branch gets one more commit and one push (R3-F). Built and checked on an export of the head on 2026-12-22 ("As built" at the end of this part). It is a second commit in the fork, `e40889ef`, on `aa91798f`, made on 2026-12-22 and pushed to a side branch of the fork first. P3-B ran at the new head on 2026-12-22 and its result is placed (`results/scrape/pr31/`, under R3-E). P3-C ran at it on 2026-12-22 and passed: both states valid, no difference (`results/gateway-export/pr31/`, under R3-E). The pull request's branch got the commit on 2026-12-22 at about 21:19Z, in the round's one push; the description was replaced by the one for the new head, and the review was answered in the thread at 21:21Z (`WORKLOG.md`, 2026-12-22). Every check of the new head passed, and the pull request was approved and merged at 23:57Z ("As merged" at the end of this part).** The pull request is #3973 at the head `aa91798f`. Every check of its CI passed on 2026-12-22: DCO, the Go lint and unit tests, the Go integration tests, the installation tests and smoke, and the Envoy contracts. That is the first run of the change's tests on `linux/amd64`. Upstream main is one commit past the base, `27ee9413` (#3976), which changes nothing under `pkg/metrics` or `pkg/cache`. Since 18:58Z of that day it is two commits past it, at `3b2d6d53` (#3944): that one changes 14 files under `pkg/cache` and none under `pkg/metrics`, and GitHub reports the pull request as mergeable with it (`WORKLOG.md`, 2026-12-22).

*The review,* by the maintainer who accepted the RFC, on 2026-12-22 at 03:22Z, submitted as a comment:

- "The reported 5.5% reduction in scrape time and 9.6% reduction in allocated bytes look worthwhile. I'd keep the pre-sorted labels, the gauge fast path and the benchmarks."
- "Before approval, could we simplify `metric_labels_test.go`? Much of the 797-line file recreates the old implementation, including gauge operations and metric export. That leaves us maintaining two versions of the same logic. Please replace those copies with focused table-driven tests using explicit expected labels and series. Cover nil pods, extra labels that collide with defaults, reordered or missing labels, and gauge updates and deletion. Keep the allocation comparisons in the benchmarks so compiler changes or further improvements don't break CI over an exact count."
- "One optional cleanup — could the equal-names fast path live in `orderedGaugeLabelValues` itself? Only consolidate the helpers if the counter callers preserve their current behavior and slice ownership. I'd keep the counter work from #3653 out of scope."

An automated review of 03:05Z has no comment.

*What was read for it,* in `pkg/metrics/custom_metrics.go` at `aa91798f`. `orderedGaugeLabelValues` (`:193`) has six callers:

- `canonicalGaugeLabelValues` (`:213`), this change's helper, after its own comparison of the names.
- Three that compare the names themselves and call it only when they differ: the counter snapshot's set (`:317`), the histogram's set (`:412`) and the snapshot's delete (`:643`).
- Two that call it every time and only read what it returns: the delete of a counter of the older kind (`:652`, into `DeleteLabelValues`) and the histogram's delete (`:659`, into `strings.Join`). Both lines are older than #3653 (`:525` and `:532` at `d438dc6e`).
- The two collectors copy the values they keep (`counterCollector.Set`, `histogramCollector.Set`).

So with the comparison inside `orderedGaugeLabelValues`, the first three never reach it, the last two get their own slice back and only read it, and nothing keeps a slice it was handed.

**R3-A. The tests.**

| Option | For | Against |
|---|---|---|
| (a) As asked. The eight copies go, and with them every comparison against them. Table-driven tests state the expected names and values of `buildMetricLabels`, the expected map of `DefaultMetricLabels`, and the expected series after gauge calls, for the cases the review names and for what the code has to keep (above, "What the code has to keep") | What the review asks before it approves. One version of the logic in the tree | The comparison with the old code on generated inputs goes, so a case that nobody wrote down is no longer covered. The expected values are written by hand |
| (b) Keep the copies, and say why in the thread | The comparison on generated inputs stays | Against a request that the review ties to its approval |

Recommendation: (a). Chosen on 2026-12-22: (a).

**R3-B. The fuzz target.** It compares with the copies, so it cannot stay as it is.

| Option | For | Against |
|---|---|---|
| (a) It goes with the copies | The file the review wants smaller gets smaller. The review asks for focused tables | No generated inputs |
| (b) It stays and checks properties instead: the defaults first and in their order, the extras sorted, no empty name, no default's name twice, new slices on every call | Generated inputs stay | Code that the review did not ask for, in the file it asks to simplify |

Recommendation: (a). Chosen on 2026-12-22: (a).

**R3-C. The allocation checks.** `TestMetricLabelsAllocations` and the count in `TestExportOfLabelValueMetricBuildsNoLabels` require exact numbers.

| Option | For | Against |
|---|---|---|
| (a) They go. `BenchmarkBuildMetricLabels` reports the allocations of a build as before, and the scrape's benchmark those of a scrape. The test that a metric read as a label's value leaves the registry as it was stays, without its count | The review's last sentence | A change that only brings allocations back passes the tests, and only a benchmark shows it. Of the 23 deliberate bugs that holds for at least two, 16 and 23 |
| (b) As (a), with sub-benchmarks for a gauge call with the registered names and with reordered ones, and for the export of a label-valued metric | Each saving is visible in a benchmark of its own | More benchmark code than the review asks for |

Recommendation: (a). Chosen on 2026-12-22: (a).

**R3-D. The optional cleanup.**

| Option | For | Against |
|---|---|---|
| (a) Take it. `orderedGaugeLabelValues` returns the values as they are when the names are equal. `canonicalGaugeLabelValues` goes; the gauge's set, increment and decrement and `DeleteGaugeMetric` are the base's lines again; `DeleteGaugeMetricForPod` calls `orderedGaugeLabelValues` | One helper and four changed lines fewer. The review's condition holds, by the reading above. The two deletes that call it every time stop allocating for equal names as well | The gateway's code changes after it was measured and compared on a cluster, so both are repeated at the new head (R3-E). Two delete paths outside the gauge functions change what they allocate, though not what they do |
| (b) Leave it, and say why in the thread: only test files change in this round, so the measured code stays the head's code | No new measurement and no new cluster run: a test file is not in the gateway's binary | The second helper beside `orderedGaugeLabelValues` stays, which the reviewer would rather not have |

Recommendation: (a). Chosen on 2026-12-22: (a). The reviewer names the condition, and it holds.

**R3-E. The evidence at the new head.** Follows from R3-D.

- With R3-D (b): P3-B and P3-C are not repeated. The description says that no code of the gateway changed after the measured head, as #3893's did for its second commit.
- With R3-D (a): P3-B and P3-C are repeated at the new head, on a new rented machine and on the local cluster, and the description's numbers and tables are replaced by the new ones.

*Result of P3-B at the new head* (`results/scrape/pr31/`; the run of 2026-12-22, 20:33Z to 20:44Z, on a new machine of the type, image and kernel of the run of `aa91798f`). Base `f4472fdc` against head `e40889ef`, n = 10 each, every p = 0.000. The name `pr31` follows `pr11` and `pr12`: the tooling takes `pr` and digits only.

- The scrape, at `GOMAXPROCS` 1, 2 and 4 (`m1-compare.txt`): time −6.72 %, −5.05 % and −4.78 % (1.778 ms to 1.658 ms at 1); bytes −9.65 %, −9.54 % and −9.67 %; allocations −1.44 % at each, 180 fewer by the medians (12,474 to 12,294 at one CPU). The head's medians of the allocations, 12,294, 12,295 and 12,295, are those of `aa91798f` on its machine.
- In the profiles the build of the labels and the reordering of a gauge's values fall together from 5.79 % to 0.83 % of the worker's CPU samples and from 10.74 % to 1.52 % of its bytes. `orderedGaugeLabelValues`, which now holds the comparison of the names, has 0.03 s of the head's 74.81 s and no sampled byte.
- The build of the labels, at one CPU (`m1-compare-BenchmarkBuildMetricLabels.txt`): 464.1 ns instead of 1,981.0 ns on the pod without containers (−76.57 %), 695.7 ns instead of 2,231.5 ns with 50 variables (−68.82 %), 855.4 ns instead of 2,393.0 ns with 100 (−64.25 %), and 509.7 ns instead of 2,032.0 ns on the RoleSet's pod (−74.92 %). On every pod it makes 3 allocations and 336 bytes where it made 6 and 1,105.
- The lookups in the pod at the head (`m1-table.md`): 231.6 ns, 391.4 ns and 45.6 ns for a build, which is 5.33 µs, 9.00 µs and 1.05 µs for the 23 builds of a scrape, or 0.32 %, 0.54 % and 0.06 % of the 1,658 µs of a scrape at one CPU.
- The two heads ran on two machines of one type, each against the base on its own machine, so their figures are not a comparison of the two commits.

*Result of P3-C at the new head* (`results/gateway-export/pr31/`; the session `runs/gwexport-5` of 2026-12-22, 20:56Z to 20:57Z, with no repeat). Base `f4472fdc` against head `e40889ef`, on the two one-engine pods of `cluster/vllm`, recreated for the session. The base's image is the one of the session before; the head's is new, and its binary has one name under `pkg/metrics` more than the base's, `defaultMetricLabels`, and one fewer than the image of `aa91798f`, `canonicalGaugeLabelValues`.

- S0, before any request: valid. Each image's reduction has 470 lines in 11 families, 235 for each pod, every value 0, and no percentile line. The two are byte-identical.
- S1, after 20 requests that all returned 200, 11 served by one pod and 9 by the other: valid. Each image's reduction has 554 lines in 12 families, for each pod 241 histogram lines and 36 percentile lines, 502 of the values other than 0. The two are byte-identical.
- Every compared line carries the nine default labels.
- The cluster stays installed from `1d3b1b00`, and the gateway is back on the pinned commit's image after the session.
- Read from the session's pages, outside of the protocol, as on 2026-12-21: in S0 the engine pods' other series, 16 gauge lines and 12 counter lines, are the same under both images with their values. In S1 the 30 series that both pages have differ in the two pods' drain-rate gauge only, and the head's page has 16 lines more of the gateway's own request counters: its pod routed the requests (`WORKLOG.md`, 2026-12-22).

**R3-F. How the branch gets it.** One more commit on the branch and one push, without a force-push, as in #3893's round; upstream squashes at the merge. The 23 deliberate bugs are run again on the new tests, and the reply says how many still fail one and names those that only a benchmark shows.

*As built on 2026-12-22,* on an export of `aa91798f` (`runs/pr3818-3/r1/r1.patch`, sha256 `5c381f60…`; `WORKLOG.md`, 2026-12-22).

- `custom_metrics.go` is +51 −42 against the base, where it was +60 −46. The four gauge functions of R3-D (a) are the base's text, and no line of the counter or histogram code changed.
- The test file has 386 lines, where it had 797: four tests with 28 subtests, every expected name, value and series written out. Put into a copy of the base, they pass there too, so the expectations are the old code's. The benchmark file is unchanged. The pull request is +532 −42 over its three files, where it was +952 −46.
- Two rows go beyond the review's list. Both pin what "What 'unchanged' means" above has: no slice handed to a gauge function is written into, and without a pod an extra named `roleset` is kept, which the PD router passes (`pkg/plugins/gateway/algorithms/pd/router/router.go:774` at `aa91798f`).
- Of 35 deliberate bugs, the 23 of 2026-12-19 and 12 for the new place of the comparison, 32 fail a test. The three others change allocations only, which R3-C (a) leaves to the benchmarks: the labels built before the check for a histogram value, a delete for a pod that always reorders, and the comparison of the names taken out.
- The two deletes that call `orderedGaugeLabelValues` every time make 2 allocations fewer for registered names: a counter of the older kind 3 where it made 5, a histogram with its three percentiles 4 where it made 6.
- The commit is `e40889ef`, with the tree `6bfef610…` of the rehearsal. For R3-E the rented machine fetches it from a side branch of the fork: the pull request's branch gets the round's one push after the evidence at the new head, so that the head and the description change together.

*As merged on 2026-12-22* (`WORKLOG.md`, 2026-12-22, "#3973 merged"). Every check of `e40889ef` passed: DCO, the Go lint and unit tests, the Go integration tests, the installation tests and smoke, and the Envoy contracts. They ran on GitHub's merge of the head with main at `3b2d6d53`. No review or comment followed the round's reply. The maintainer who accepted the RFC approved `e40889ef` at 23:57Z, without a comment, and merged it in the same minute, by squash, as `46008965` on upstream main: three files, +532 −42, the same blobs as at `e40889ef`. So the measurement and the cluster comparison of R3-E are of the code that was merged. Main had moved once more four minutes before the merge, to `b5c6d0c7` (#3914), which changes no file under `pkg/metrics`; the pull request's checks did not run with it. A run of upstream's unit tests after the merge, of another pull request (#3984), tested that pull request's merge into `46008965`, and `pkg/metrics` passed there under the race detector. #3818 stays open for its fourth change.

### 5.24 The fourth pull request for #3818: the parse of unchanged families

Status: **chosen on 2026-12-22: P4-A (a), P4-B (a), P4-C (a), P4-D (a) and P4-E (a). Chosen on 2026-12-23: P4-F (b), the reference copies in the tests of the first two changes leave in a pull request after this one (section 5.25). The change, its tests and its two benchmarks are built on an export of `09b0f620` and checked there ("As built" below). Two choices followed the build, on 2026-12-23: a deleted pod's kept scrape stays as built, and the test in `pkg/cache` loses its comparison of allocations; that test file is made again, and the patch is `8ec704ca…` now ("Made again" below). The measuring scripts are built (`aadc663`). The change is one commit in the fork, `457177cf`, on `09b0f620`, pushed to the fork on 2026-12-23. The measurement ran on 2026-12-23 and its result is placed (`results/scrape/pr4/`, under P4-E below): a scrape takes 65 % less time when nothing changes and 4.7 % more when every family changes. Chosen on 2026-12-23: P4-G (a), the change stays as it is and the pull request's text states that worst case. A fuzz target, which the issue names and the tests lacked, is built and checked ("The fuzz target" below); it changes a test file only and is the branch's second commit, `f7cc36a8`, pushed to the fork on 2026-12-23. Chosen on 2026-12-23: the cluster comparison takes that commit as its head ("The head of part 5" under P4-E). The cluster comparison ran on 2026-12-23 and passed: both states are valid and neither has a difference (`results/gateway-export/pr4/`, "Result of part 5" under P4-E). The pull request is vllm-project/aibrix#3993, opened on 2026-12-23 at 21:52Z from `f7cc36a8`. It was reviewed the same day and changes are requested; what the round does is chosen under "The first review round" at the end of this section. The round's changes to the code and their tests are built and checked on an export of `f7cc36a8` ("As built" in that part), and a case of the bound that the text had left open is chosen as built (R4-K). The maintainer answered the round's plan on 2026-12-24 and asks for a comparison of three bounds before the value is settled; how it is made is chosen (R4-L), and the value is open until it has run. The two variants and the measuring tools are built and checked ("As built" in that part; `37282ae`, `1ec7197`). Two things that the build found are chosen: at 1 s the cases with 500 and 1,000 pods get a warm-up in which every pod is scraped first (R4-M (b)), which the runner has since `2707678`, and the bundle for the bounds takes the pull request's base as its base (R4-N (a)). The round's commit, `e87ba821`, and the two variants on it, `f2bd73d6` and `aff5f10a`, are in the fork on branches outside the pull request, whose branch is still at `f7cc36a8` ("The commits" at the end of that part). The comparison of bounds ran on 2026-12-24 and its result is placed (`results/scrape/pr43/`, "The result of R4-L" at the end of that part); the bound stays 256 KiB (R4-O (a), chosen on 2026-12-24), so the round's head is `e87ba821`. The two single-scrape comparisons ran on 2026-12-24 and are placed: the base against the round's head (`results/scrape/pr41/`) and against the simpler variant (`results/scrape/pr42/`; "The result for a single scrape" at the end of that part). The loop at 100, 500 and 1,000 pods ran on 2026-12-24 and is placed (`results/scrape/pr41/m2-scale-09b0f620/`; "The result of R4-H" at the end of that part). The cluster comparison at the round's head ran on 2026-12-24 and passed: both states are valid and neither has a difference (`results/gateway-export/pr41/`; "The cluster comparison at the round's head" at the end of that part). The round's measurements are complete. Chosen on 2026-12-25: R4-P (a), the pull request stays by family and the reply offers the switch to the simpler approach. The pull request's text with the round's numbers and the two replies are drafted and checked ("The round's text and replies" at the end of that part). Chosen on 2026-12-25: R4-Q (a), a kept scrape that an engine without requests builds again at every scrape stays as built, and the reply says so. The round was pushed on 2026-12-25: the pull request's head is `e87ba821`, its description is the round's text, the two replies are posted and a review is requested again ("The round's push" at the end of that part). The reviewer answered on 2026-12-28 with one point he ranks first, the kept parse of a body of high cardinality, and one he calls non-blocking; chosen for them on 2026-12-28: a limit of 1,024 series on a kept scrape beside the bound on the lines (R4-R (a), R4-S), the kept scrape left as it is when only declarations without series differ from it (R4-T (a)), no answer in the thread before the push (R4-U (b)), and the single scrape and the cluster comparison again at the new head (R4-V (b)) ("The second review round" at the end of this section). The round's code and tests are built and checked on 2026-12-28 and are the commit `f686d698`. Its measurements on the rented machine and its cluster comparison ran on 2026-12-28. The round was pushed on 2026-12-28: the pull request's head is `f686d698`, its description is the round's text and the reply is posted ("The second round's push" at the end of this section). The reviewer approved it at `f686d698` on 2026-12-28 at 22:29Z, and it was merged on 2026-12-28 at 23:53Z as `d0218f20` ("The merge" at the end of this section).** Change 4 of the four agreed on vllm-project/aibrix#3818, the last, prepared by the steps of section 5.19. This section holds its options, what its tests compare, and the particulars of its base and branch.

**What was read first.** On 2026-12-22 and 2026-12-23 (UTC), by reading only: upstream through `gh api` and the fork's clone at main `52f2f668`, one commit after #3973's merge `46008965`; `prometheus/common` v0.55.0, the version of `go.mod` (`:31`), in the module cache. Line numbers of AIBrix are those of `52f2f668`.

- `pkg/metrics/family_filter.go`, `engine_fetcher.go`, `engine_series.go`, `sglang_series.go` and `custom_metrics.go`, and `pkg/cache/pod.go`, `informers.go` and `modelclaim.go`, are the same blobs at `e40889ef` and at `52f2f668`. `pkg/cache/cache_metrics.go` differs in the estimate of running requests only (#3944), not in the worker. So the profile of `results/scrape/pr31/m1-e40889ef/` is a profile of today's code on the parse's path.
- `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md` and the files under `.github/` are unchanged since `f4472fdc`. `CONTRIBUTING.md` counts a change of environment variables among those that need a discussion first (`:65` to `:68`); `AGENTS.md` asks to return to the issue before the accepted scope grows (`:37`, `:38`).
- Twelve searches of upstream's issues and pull requests found no other work on the reuse of a parse. `parseFamilies` is named by #3818, by #3455, which wrote the filter, and by #3473, a draft that has not moved since 2026-11-17 and changes `engine_fetcher.go`, not the filter. #2569 and #3649 are open and have not changed since November.
- The shipped gateway still scrapes every 50 ms, with one CPU and 1 GiB of memory (`config/gateway/gateway-plugin/gateway-plugin.yaml:91` to `:97`, `:103`, `:104`).
- The benchmark file is the one of `BENCH_FILE_SHA256_3832` (`bench/run-scrape-bench.sh:108`), so the runner takes it as it is.

**What a scrape parses today.**

- The worker fetches a pod's metrics with `FetchAllTypedMetrics` (`pkg/cache/cache_metrics.go:419`; `pkg/metrics/engine_fetcher.go:277`). `fetchTypedMetrics` makes the set of families the requested metrics are read from (`:312`) and calls `fetchMetricsFromURL` (`:342`, `:982`), which parses the response with `parseFamilies` (`:1013`) and then merges the series of a pod's engines (`:1025`, `:1026`).
- `parseFamilies` (`pkg/metrics/family_filter.go:38`) reads the body into a pooled buffer (`:46`), lets the line filter blank every line of a family outside the set (`:49`, `:77`), and hands what is left to the library's parser (`:51`). A blanked line keeps its newline, so a parse error names the line of the response (`:75`, `:76`).
- The filter gives each line the family the parser would give it (`:152` to `:168`). The parser takes the family of that name, else the summary and then the histogram that a `_sum`, `_count` or `_bucket` name belongs to, else it makes a new one (`expfmt/text_parse.go:682` to `:718`). Three kinds of line always reach the parser: a malformed one, so that it is reported (`family_filter.go:97`, `:98`), the lines of a family that starts with a sample and not with a HELP or TYPE line (`:63` to `:65`), and an unterminated last line (`:82` to `:84`).
- Between two lines the parser keeps state for a family only: the current family, and for a summary or a histogram the series found so far, under a signature of their labels that includes the family's name (`text_parse.go:259` to `:261`, `:391`, `:399`). At the end it drops a family that has no series (`:108` to `:112`).
- After the parse, non-test code of `pkg/metrics` and `pkg/cache` assigns into parsed objects in two files only (searched for assignments to the fields of a family, a series, a bucket and a value). `mergeEngineSeries` and `mergeSGLangDPSeries` replace a family's list of series (`engine_series.go:46`, `sglang_series.go:97`). Every other assignment is into a series the merge made itself: the engine merge copies a value before it adds to it (`engine_series.go:87` to `:90`), and a merged series of one engine shares its value with the parsed one (`:128` to `:136`). No parsed series is written into.
- The SGLang merge reads one family for another: the weights of `sglang:token_usage` are the per-rank series of `sglang:max_total_num_tokens`, taken before the loop that merges that family too (`sglang_series.go:30`, `:31`, `:64` to `:71`).
- Other callers. The ModelClaim path calls the same `fetchTypedMetrics` for each bound engine (`pkg/cache/modelclaim.go:444`). The autoscaler's two calls parse every family with the full parser and do not come through `parseFamilies` (`engine_fetcher.go:165`, `:244`, `:1011`).
- One scrape of a pod runs at a time: the scheduler queues a pod only when no scrape of that pod is queued or in flight (`cache_metrics.go:368`, `:517` to `:537`), and the worker clears the mark at the end (`:411`). A pod update replaces the cache's `Pod` object (`pkg/cache/informers.go:238`, `:265`) and copies its metric records to the new one (`:267`).

**What it costs, and how much changes.**

- In the profile of `e40889ef` (`results/scrape/pr31/m1-e40889ef/cpu.focus.txt`, `mem.focus.txt`: upstream's sample, `GOMAXPROCS` 1, 7,481 CPU samples under the worker), `parseFamilies` holds 77.20 % of the worker's CPU samples and 78.33 % of its allocated bytes. The library's parser is 68.27 % and 75.24 %, and the line filter 8.25 % and 1.33 %. When #3818 was written, at `20865462`, `parseFamilies` was 66.0 % and 61.8 %: the three merged changes took work out around it.
- A scrape of the sample takes 1.658 ms and allocates 484.6 KiB at one CPU (`benchstat.txt` there). The parser's share of that is about 360 KiB a scrape. How much of it a kept parse holds is not measured.
- How much changes between two scrapes 50 ms apart was measured once, on one vLLM 0.34 CPU engine (M4 of section 5.17; `results/scrape/m4-20865462-2/table.md`). Idle, every family is unchanged in every pair. With one request in flight and 1.57 finished requests a second, 84.5 % of the bytes the gateway reads lie in unchanged families; the families that never changed hold 8.8 %. `vllm:iteration_tokens_total` and `vllm:generation_tokens_total` are unchanged in 350 of the 1,199 pairs (29.2 %), so the whole response is unchanged in at most that many. A count outside the harness, on the sha256 values of `family-lines-load.jsonl.xz`, finds exactly those 350: in 661 pairs three families changed, in 94 pairs seven to nine, and in 94 pairs fifteen.
- An engine that generates changes the token families at every step, and a finished request changes the request histograms. A busy GPU engine was not captured, and #3818's triage calls the saving of this change an upper bound.

**What "unchanged" means for this change.**

- For any sequence of responses from one endpoint, each scrape returns what today's code returns for that response alone: the same families with the same series, labels and values in the same order, or the same error with the same text, its line number included.
- A kept parse is replaced only by a response that parsed without an error. After an error it is the one from before.
- The merges, the conversion to typed values, the cache's records, their timestamps and the export run on every scrape as today. #3818 says so for the counters of #3649.
- A kept parse belongs to one pod object of the cache. It goes when the pod is deleted or updated, and it is never read for another pod.
- No kept series is written into, by this change or by the code after the parse.

**P4-A. What is compared.**

| Option | For | Against |
|---|---|---|
| (a) Each read family's lines with that family's lines of the pod's last parsed scrape, byte for byte. An equal family is not parsed: its kept parse is used. The others are parsed as today | The issue's sentence. Under the capture's load 84.5 % of the read bytes are in such families. It rests on what the filter already does: an unchanged family's lines are blanked the way an unread family's are | The filter has to learn which lines make up a family and compare them before it blanks. The lines are kept for each pod |
| (b) The whole of the read lines with the last scrape's. If equal, the whole kept parse is used | A few lines of code, and the same input to the same parser | Under the capture's load at most 29.2 % of the scrapes are equal as a whole, and of a busy engine hardly any |
| (c) As (a), with a hash of a family's lines kept in place of the lines | Less memory: 8 bytes a family | Two different texts can have one hash, and the gateway would then route on an old value without a sign. "Byte-identical" would no longer be what the code checks |

Recommendation: (a). Chosen on 2026-12-22: (a).

*Why blanking an unchanged family is safe.* By the parser's rule a line's family depends only on which families exist before it and on their types. Take away every line of some families, and each line that is left finds the same family as before: one of its own name was made by a line that is left; a summary or histogram base and its type come from lines that are left; and a name that was new stays new, because nothing was added. Upstream's filter relies on this for the families the gateway does not read, and its tests compare the result with the full parse on generated text (`pkg/metrics/family_filter_test.go:127` to `:216`). A family's parse then depends on its own lines only, so equal lines give an equal parse, and lines that parsed without an error the last time do so again.

**P4-B. Where the last scrape is kept.**

| Option | For | Against |
|---|---|---|
| (a) On the cache's `Pod` object, as a field beside the labels that are made once for it (`pkg/cache/pod.go:45` to `:47`). The worker hands it to the fetcher | Its lifetime is the object's: a deleted pod, an updated one and one with a new IP start empty, which is what the issue promises. Nothing to expire and nothing to look up | `pkg/metrics` cannot see the cache's `Pod`, so it takes a new exported type and a new fetch method beside `FetchAllTypedMetrics`, and the worker's call changes |
| (b) Inside the fetcher, under the endpoint's address | No new exported name, nothing in `pkg/cache` | Nothing tells the fetcher that a pod is gone. Entries need a rule of their own to be dropped, a shared map, and a clock in the tests |
| (c) In the store, in a map under the pod's key, cleared where the back-off state is cleared (`informers.go:257`, `:284`, `:350`) | No field on `Pod` | The same new names in `pkg/metrics` as (a), and one more place that has to be cleared at every exit |

Recommendation: (a). Chosen on 2026-12-22: (a).

**P4-C. How a kept parse is used again.**

| Option | For | Against |
|---|---|---|
| (a) The kept series are shared and only read. Each scrape gets a new family object that points at them, so that the merges, which replace a family's list of series, change the scrape's object and not the kept one | Nothing is copied. It needs only what holds today: no parsed series is written into after the parse | It depends on that staying true. A test has to hold it: after a whole fetch, the kept families still equal a new parse of their lines |
| (b) A deep copy of every reused family on every scrape | A later writer could not reach the kept parse | Every series is allocated again on every scrape, which gives back a good part of what the change saves |
| (c) Keep the families as they are after the merges | An unchanged family is not merged again | The SGLang merge of `sglang:token_usage` reads the per-rank series of the capacity family, which a merged capacity family no longer has: the usage would come out unmerged |

Recommendation: (a). Chosen on 2026-12-22: (a).

*How (a), (a) and (a) work together.*

1. A new type of `pkg/metrics` holds an endpoint's last parsed scrape: for each read family its lines and its parse. Its zero value is empty and ready. A scrape never changes a kept value: it builds the next one and puts it in place whole.
2. The cache's `Pod` gets one field of that type. The worker passes it to a new fetch method; every other caller passes none and runs today's code.
3. With a kept scrape, `parseFamilies` gives each line its family with the filter's own rules and compares each read family's lines, in their order, with the kept ones. A family is unchanged when it has kept lines and they are the same bytes, no more and no fewer.
4. The lines of unchanged families are blanked like those of unread ones, newlines kept, and the rest is parsed.
5. On an error the error is returned as today and the kept scrape stays. Otherwise the result is the parsed families and, for each unchanged one, a new family object with the kept name, help, type and series. The next kept scrape is the unchanged families' entries and a new entry for each read family that was just parsed.
6. The merges and everything after them run on the result as today.

*What the code has to keep.*

- A family that starts with a sample, a malformed line and an unterminated last line reach the parser as today, and no such family is kept.
- A family that the parser drops for having no series is not kept, so its lines are parsed again each time.
- A family whose lines come in more than one block is compared over all its lines in order.
- A family that is gone from a response is gone from the result and from the next kept scrape.
- The set of read families can differ between two scrapes of a pod, with the requested metrics or the engine type. A kept family outside the new set is not used.

*Without a size limit.* A kept scrape is as large as the pod's last response and its parse, and it goes with the pod object. No constant bounds it. If the memory figure of P4-E is far above the estimate, a bound is discussed before the pull request.

**P4-D. The scope.**

| Option | For | Against |
|---|---|---|
| (a) The worker's scrape of an ordinary pod only. The ModelClaim path keeps parsing every time. No environment variable and no switch | The path #3818 measured, and the smallest change. A switch would be a change of the kind `CONTRIBUTING.md` wants discussed first | A warm pod's bound engines gain nothing |
| (b) The ModelClaim path as well, with the kept scrape on its target (`pkg/cache/modelclaim.go:444`) | Every scrape of the gateway | A second owner with a lifetime of its own, and a second family set. More to read and to test in the pull request that carries the most risk |

Recommendation: (a). Chosen on 2026-12-22: (a). The pull request's text names the ModelClaim path as not covered.

**P4-E. The evidence.**

| Option | For | Against |
|---|---|---|
| (a) The five parts below | The benchmark the triage asks for, and beside it the cases it cannot show | A second benchmark and a memory figure to build and to run |
| (b) As (a), and a capture from a GPU engine under load | A measured share of unchanged families for a busy engine | Rented GPU time, and tooling that does not exist |

Recommendation: (a); (b) if the review asks for it. Chosen on 2026-12-22: (a).

1. *`BenchmarkPodMetricsScrape` before and after,* as P3-B (a): base and head on a rented machine of the type of section 5.17's numbers, 10 interleaved rounds at `-cpu=1,2,4`, one profile for each commit. Its server returns the same body every time (`pkg/cache/pod_metrics_scrape_benchmark_test.go:36` to `:40`), so at the head every family is reused from the second scrape on. It shows the best case, and the pull request's text says so.
2. *A second benchmark, with a body that changes,* in a file of the pull request that uses only what the base has too. It runs the worker as upstream's benchmark does, and its server alternates between two bodies made from the sample, so that every scrape differs from the last in the chosen families. Three patterns: the families that change while an engine generates; those that change when a request ends; and every read family, which is the worst case and shows what the comparison costs when nothing is reused.
3. *The memory of a kept scrape:* the heap in use after a collection, with the kept scrapes of a number of pods and without, for a pod.
4. *The measurement on the rented machine* for parts 1 and 2. The second benchmark lies in `pkg/cache`, where a copied file changes the test binary of upstream's benchmark (section 5.23, "The tooling as built"), so the tooling has to build it apart.
5. *The cluster comparison,* by the protocol of section 5.20 at the new base and head. Its second state reads the gateway's page after requests, when the engines' families have changed and then come to rest: a reuse that kept an old parse would export the first state's values there.

*The head of part 5, chosen on 2026-12-23.* After the measurement the branch got a second commit, the fuzz target, `f7cc36a8`, which changes a test file only. The comparison runs at that head, base `09b0f620` against head `f7cc36a8`, with an image built from it: the pull-request template asks for a cluster run "from the PR head" and for the "PR head SHA and image tag" (`.github/PULL_REQUEST_TEMPLATE.md:37` and `:56` at `09b0f620`). The other option was the image of `457177cf`, which is built, with a sentence in the text that the head adds a test file only, as #3893's text has for its second commit (section 5.23, R3-E). The measurement of parts 1 to 4 stays the one at `457177cf`; the text says that no code of the gateway differs between the two commits.

*Result of part 5* (`results/gateway-export/pr4/`; the session `runs/gwexport-6` of 2026-12-23, 21:05Z to 21:07Z, with no repeat). Base `09b0f620` against head `f7cc36a8`, on the two one-engine pods of `cluster/vllm`, recreated for the session. The base's image was built on 2026-12-23 at 16:50Z, the head's at 20:58Z from `f7cc36a8`. The head's 18 layers are those of the image of `457177cf`, and the gateway binary in the two is one file (sha256 `40eeb64a…`). Under `pkg/metrics` that binary has twelve names the base's lacks, among them `ScrapeCache`, `(*familyLineFilter).parseReusing` and `(*EngineMetricsFetcher).FetchAllTypedMetricsWithCache`.

- S0, before any request: valid. Each image's reduction has 470 lines in 11 families, 235 for each pod, every value 0, and no percentile line. The two are byte-identical.
- S1, after 20 requests that all returned 200, 14 served by one pod and 6 by the other: valid. Each image's reduction has 554 lines in 12 families, for each pod 241 histogram lines and 36 percentile lines, 503 of the values other than 0. The two are byte-identical.
- The head's gateway pod of S1 is the one of S0: its kept scrapes went from the first state's values through the requests to the second state's, and it exports what the base's new pod exports.
- The cluster stays installed from `1d3b1b00`, and the gateway is back on the pinned commit's image after the session.
- Read from the session's pages, outside of the protocol, as on 2026-12-22: in S0 the engine pods' other series, 16 gauge lines and 12 counter lines, are the same under both images with their values. In S1 the 30 series that both pages have differ in the two pods' drain-rate gauge only, and the head's page has 21 lines more of the gateway's own request metrics: its pod routed the requests (`WORKLOG.md`, 2026-12-23).
- *What it does not show.* That a scrape reused a kept parse: no line of the page says so. The benchmarks of parts 1 and 2 show the reuse; this comparison shows that the head exports what the base exports.

*The tooling as built on 2026-12-23* (`aadc663`: `bench/make-scrape-bundle.sh`, `bench/run-scrape-bench.sh`, `bench/vm/bootstrap.sh`, `harness/scrapeimport.py`, `harness/scrapebench.py`).

- A second benchmark may be in any package, `pkg/cache` included. The runner builds every commit's `pkg/cache` binary from its export as it is; only then does it copy the head's file into the base's export, check the copy against the head's sum and build the second benchmark's binaries apart. A wrong copy is found after the first builds now, not before them.
- A result line may carry metrics of the benchmark's own beside time, bytes and allocations. The import requires them in every result of a sub-benchmark. One whose unit does not end in `/op`, as `%changed`, has to be the same in every result at both commits, and the table prints it once.
- `--head-bench <file> <benchmark>`, last and after `--second-bench`, asks for a benchmark at the head only. BUNDLE then has a line `head benchmark: <file> <benchmark>`. The run: after the second benchmark's rounds, 10 rounds at the head, each `-test.count 1 -test.cpu 1`, into `raw-<benchmark>.txt` of the head's run directory, with `head …` lines in its `meta.txt`. The table gets a third part with each metric's median, lowest and highest. So part 3, the memory figure, comes from the rented machine with parts 1 and 2.
- Without the option, and with a second benchmark outside `pkg/cache` or none, a bundle, a run and a table are what they were: the six placed pull-request tables regenerate byte for byte, and the bundles of `pr3` and `pr31` made by the old and by the new maker hold the same members.
- That the base's first binary is the same file with and without a second benchmark in its package was shown on Linux, outside the runner: two builds, one sha256. On macOS every build's file differs, because of the linker, so the laptop's smoke cannot show it; a test with a stand-in for `go` holds the order of the builds.
- A smoke on the laptop ran the whole way with both options: bundle, runner, import, table. Its figures are not results. At one CPU, with 100 scrapes a round, `unchanged` took 59.1 % less time at the head, `generating` 52.8 % less, `request_end` 9.7 % less, and `all` 4.3 % more, with 10.1 % more bytes. A kept scrape held 104 KB of heap.

*Result* (`results/scrape/pr4/`; the run of 2026-12-23, 16:37Z to 16:48Z, on a new machine of the type of section 5.17's numbers). Base `09b0f620` against head `457177cf`, n = 10 each, every p = 0.000.

- Part 1, `BenchmarkPodMetricsScrape` at `GOMAXPROCS` 1, 2 and 4 (`m1-compare.txt`): time −64.80 %, −59.91 % and −59.16 % (1,704.3 µs to 600.0 µs at 1); bytes −70.77 %, −70.84 % and −70.88 %; allocations −80.58 %, −80.59 % and −80.59 % (12,294 to 2,387 at 1). Its body never changes, so this is the best case.
- Part 2, `BenchmarkPodMetricsScrapeChanging` at one CPU (`m1-compare-BenchmarkPodMetricsScrapeChanging.txt`, `m1-table.md`):

  | Pattern | Read bytes that change | Time, base | Time, head | Time | Bytes | Allocations |
  |---|---:|---:|---:|---:|---:|---:|
  | `unchanged` | 0 % | 1,699.8 µs | 594.8 µs | −65.01 % | −70.77 % | −80.58 % |
  | `generating` | 13.02 % | 1,696.0 µs | 760.9 µs | −55.13 % | −60.40 % | −69.97 % |
  | `request_end` | 83.12 % | 1,699.5 µs | 1,573.8 µs | −7.40 % | −2.71 % | −11.94 % |
  | `all` | 100 % | 1,701.3 µs | 1,780.5 µs | +4.66 % | +9.97 % | +0.70 % |

- Part 3, `BenchmarkScrapeCacheMemory` at the head (`m1-table.md`, third part): a kept scrape of the sample holds 104,201.5 bytes of heap objects by the median of the 10 results (104,194 to 104,214), and 221,402.5 bytes of heap spans (216,487 to 232,216). The estimate was less than 360 KiB.
- In the profiles of part 1, `parseFamilies` holds 34.80 % of the worker's CPU samples at the head, where it holds 76.10 % at the base (6,449 and 7,442 samples). The library's parser is 5.66 % where it was 67.78 %. The filter's pass over the lines is 24.02 % where it was 7.86 %: with nothing to parse it is most of what is left of the parse.
- *The worst case is slower.* With every read family changed in every scrape, a scrape takes 79 µs more at the head, and every round of the head is above every round of the base. It allocates 49.6 KB more, about the read lines it keeps and what it notes about them, in 86.5 allocations more. No scrape of the capture was in that state: the most that changed between two of its scrapes was 15 families, which is `request_end`, and five of its families, with 8.8 % of the read bytes, never changed under its load.

*Before the pull request.* If the worst-case pattern is slower at the head than at the base by more than the runs' spread, or a pod's kept scrape is far above the estimate, the numbers are discussed before a pull request is opened.

**P4-G. The worst case.** The result above has the case that "Before the pull request" names: with every read family changed in every scrape, a scrape is 4.66 % slower at the head.

| Option | For | Against |
|---|---|---|
| (a) The change as it is. The pull request's text states the worst case: the `all` row with its time and bytes, where they go, and that no scrape of the capture was in that state | Every state an engine was seen in is faster, the busiest by 7.4 %. The code stays as small as it is. A guard can follow if the review asks for one | A pattern exists in which a scrape is slower |
| (b) A guard first: a pod whose scrapes reuse nothing stops comparing for a while, and tries again later | Takes most of the 4.66 % away | More state and logic in the pull request with the most risk. Its tests, the measurement and the cluster comparison run again |
| (c) Ask on the issue first whether the worst case is acceptable | The maintainers' answer before the pull request | A round of waiting, for a question the pull request can carry |

Recommendation: (a). Chosen on 2026-12-23: (a), and the pull request's text has to state the worst case to the maintainers.

*Not asked on the issue first.* The mechanism is the issue's sentence, and the kept parse is dropped as the issue says. The memory it takes was not in the issue; the pull request's text gives the measured figure.

*Expected effect, by arithmetic; not a measurement.*

- Nothing changed, as in upstream's benchmark and on an idle engine: the parser's 68.27 % of the worker's CPU samples and 75.24 % of its bytes go, less the comparison and the new family objects.
- Under the capture's load: 84.5 % of 68.27 %, which is 57.7 % of the CPU samples. It overstates, for the reasons #3818 gives: parsing does not cost the same for every byte, and the comparison is added.
- Everything changed: nothing is saved, and the comparison, the copy of the read lines and the bookkeeping are added. That cost is not estimated.
- Memory: a pod's read lines and their parse stay in use between scrapes, where today they are garbage after each one. Less than the 360 KiB a scrape that the parser allocates for the sample; the measurement of part 3 gives the figure.

**The tests.** Not an option: the triage of #3818 asks for differential tests in every pull request. The review of #3973 asked for tests that state what they expect and hold no copy of old code. Both hold here without a copy: the reference is the parse without a kept scrape, which stays in the code as today's path, and which upstream's own tests compare with the full parser.

- *Sequences.* A sequence of texts goes through one kept scrape, and at every step the result is compared with the parse of that text alone: the same names, every family equal as a message, or the same error.
- *Inputs.* Upstream's vLLM sample with values changed between steps in the patterns of P4-E. A text of two engines, for the engine merge. The SGLang text of `family_filter_test.go:64` to `:76` with one family changed and the capacity family not, and the other way round. Generated text as upstream's test makes it, chained: each step is the last text with lines changed, added or dropped, or a new text.
- *Cases with stated expectations.* The first scrape; a scrape with nothing changed; one family changed; a family gone and back; a family in two blocks; a family declared without series; a family that starts with a sample; a malformed line in a changed family, with the same error and line, and then a good scrape; an unterminated last line; a read set that changes.
- *Through the fetcher.* `FetchAllTypedMetrics` and the new method return equal results over a sequence: the values, the model metrics and the errors.
- *Nothing writes into a kept series.* After a whole fetch with its merges, each kept family equals a new parse of its lines. Upstream has this check for the engine merge alone since #3893 (`pkg/metrics/engine_series_test.go:310` to `:321`, `:405`); here it goes through the fetch, the SGLang merge and the conversion included.
- *Under `-race`,* with two scrapes of one kept scrape at the same time.
- Allocations and times are claimed in benchmarks only. Deliberate bugs are tried by hand, and the pull request's text lists each with the test that fails for it.
- *A fuzz target.* Added on 2026-12-23. #3818 says how each of its changes is shown: differential tests, fuzzing and `-race`. This list first left the fuzzing out, and the chains of generated text above come from a fixed seed, so they are the same input on every run. `FuzzParseFamiliesWithCache` takes two texts and a read set, puts the first text, the first again, the second and the first again through one cache, and requires at each step what the parse without a cache returns, and that each kept family equals a new parse of its lines. It needs no copy of old code. It changes the test file only, so it goes into the fork as a second commit on `457177cf`, and the measurement stands for the code.

*As built on 2026-12-23,* on an export of `09b0f620` (`runs/pr3818-4/pr4.patch`, sha256 `d9f21fd8…`; `WORKLOG.md`, 2026-12-23). The patch changes four files of the code, +182 −17, and adds four files of tests and benchmarks: +1,167 −17 over eight files.

- `ScrapeCache` is the new type. It has one field, an atomic pointer to the kept scrape, which is a map from a read family's name to its lines and its parse. `FetchAllTypedMetricsWithCache` is the new method; no other name is exported. `parseFamilies` and `fetchTypedMetrics` take the cache as one more argument, and the filter's `keep` also returns the family of a line. `FetchAllTypedMetrics`, `FetchModelTypedMetrics` and `fetchMetricsFromURL` keep their signatures and pass no cache.
- With a cache, the filter notes, while it blanks the unread lines, where the lines of each read family end up, as blocks of consecutive lines. Each family's blocks are compared in order with its kept lines, and the total length has to match. The lines of the families that differ are copied into slices of their own, the blocks of the equal ones become newlines, and the rest is parsed.
- The family object in a kept scrape is one made for it, with the parser's name, help, type, unit and list of series. The object the parser returned goes into the result, where the merges change it. An unchanged family goes into the result as another new object over the kept series. Each such list has its capacity cut to its length, so that an append could not write into the kept one.
- The pod's field is `scrapeCache` on `Pod`, beside the labels' fields, and the worker passes its address.
- The tests are six in `pkg/metrics/family_reuse_test.go` and one in `pkg/cache/pod_scrape_cache_test.go`. A table of 13 named sequences states, for every step, the families that are reused and those that are kept. The others run the vLLM sample in the three patterns, the two merges, 600 chains of generated text, the fetcher, and two goroutines on one cache.
- The benchmarks are `BenchmarkPodMetricsScrapeChanging` with `unchanged`, `generating`, `request_end` and `all`, and `BenchmarkScrapeCacheMemory`. The sample has 26 read families with 36,190 bytes: `generating` changes 3 of them and 13.0 % of the bytes, `request_end` 15 and 83.1 %, `all` every one.

What differs from the text above, or was not in it:

- *An unterminated last line.* A body whose last line is neither terminated nor blank is parsed without the cache, as a whole, and the kept scrape stays as it is. Such a body always fails, and its error can depend on earlier lines of that line's family, which the cache might have blanked: an unterminated second `# HELP` line is reported as a second HELP line in full, and as the end of the input when the first one is blanked.
- *One exception to "its own lines only".* The parser finds a summary's or a histogram's series again through a 64-bit hash of its labels and the family's name, in one table for the whole parse (`text_parse.go:67`, `:70`, `:391`, `:399`). Two series of two families with the same hash would be taken for one, and then a family's parse would depend on the other family's lines. Upstream's filter depends on the same.
- *A deleted pod's kept scrape goes a minute or more late.* The store keeps a deleted pod's object in `recentlyDeletedPods` until a later update or delete of any pod finds it 60 s old (`pkg/cache/informers.go:663` to `:677`, `:686` to `:694`), and the kept scrape stays with it. An update takes its snapshot out again in the same call (`:495`), so an updated pod's old object is free at once. *Chosen on 2026-12-23:* it stays so. To drop the kept scrape at the delete itself would take one more exported method, a second call in the worker for a scrape that is in flight when its pod is deleted, and a test that cannot see a kept scrape from `pkg/cache`. It would free about 0.1 MB for a deleted pod a minute earlier, memory that was in use before the delete. The pull request's text says how long a kept scrape lives.
- *The test in `pkg/cache` compares allocations.* A scrape returns the same with and without the cache, and `pkg/cache` cannot see into the type, so the test shows the worker's hand-over by the work it saves: a scrape of an unchanged body must allocate less than half of what a pod's first scrape does. In the build's 40 runs it was 2,380 to 2,591 against 12,452 to 14,103. It is a bound and not a count, but it is an allocation in a test, which the review of #3973 wanted in benchmarks. *Chosen on 2026-12-23:* the comparison goes, as the allocation checks went in that round (section 5.23, R3-C (a)). A bound of one half would also fail, with the cache at work, once the parse itself became much cheaper. The test keeps what can be stated: a scrape of an unchanged body stores the pod's records again, and a changed family's new value reaches them. The two deliberate bugs that change only the work are then shown by the benchmarks alone.
- *The deliberate bugs.* All 22 of the build fail a test. Two of them fail only the test in `pkg/cache`, because they change the work and not the result: the worker passing no cache, and an unchanged family parsed again. Eleven more were tried in the check of the patch: ten fail a test, and the eleventh, the capacity of a shared list not cut, changes nothing today, because no code appends to a family's list.

*Checked a second time, apart from the build's own checks* (`WORKLOG.md`, 2026-12-23): the patch applied to a new export in a repository of its own gives the built tree; the tests of the four package groups pass plain and under `-race`; the linter finds nothing on empty caches; and the 2,400 scrapes of the capture of section 5.17, in their order, return at every step what the parse without a cache returns, what the library's full parse returns for the read families, and the same result from the fetcher. Under the capture's load 350 scrapes reuse every family, the 350 pairs of "What it costs, and how much changes" above.

*Made again on 2026-12-23,* for the choice on the test in `pkg/cache` (`WORKLOG.md`, 2026-12-23). The patch is `runs/pr3818-4/pr4.patch` with sha256 `8ec704ca…`, +1,210 −17 over the same eight files; the first one, `d9f21fd8…`, is kept beside it. The two give trees that differ in `pkg/cache/pod_scrape_cache_test.go` and in nothing else, so the code is the code that was checked.

- The test is `TestWorkerStoresUnchangedAndChangedFamiliesOfAPod`. One pod is scraped four times through the worker: a first body, the same body again, a body in which one gauge and one histogram have changed, and the first body again. After each scrape every record of the pod has been stored again, and the records equal the values the test writes out: after the third scrape the two changed families hold their new values and the other two the old ones.
- It has no allocation and no timing, and it passes whether or not the worker hands the kept scrape over: it shows that the reuse loses no value on the way to the pod's records, not that the reuse happens.
- Of the 22 deliberate bugs of the build 20 fail a test, four of them now this test too. The two that change only the work fail none. In a laptop smoke of `BenchmarkPodMetricsScrapeChanging/unchanged` a scrape makes 2,484 allocations without a bug, 12,299 with the worker passing no cache, and 12,362 with an unchanged family parsed again.
- Checked a second time on a new export, as the first patch was: it applies in a repository of its own and gives the built tree; the four package groups pass plain and under `-race`; the linter finds nothing on empty caches; the capture's 2,400 scrapes return what they returned.

*Smokes on the laptop, which are not results:* 100 scrapes of each pattern at the base and with the patch took 0.70 ms and 0.30 ms for `unchanged`, 0.70 and 0.34 for `generating`, 0.70 and 0.65 for `request_end`, and 0.71 and 0.73 for `all`, which also allocated 561 KB where the base allocates 513 KB. The memory benchmark read 102 KB of heap for a kept scrape of the sample.

*The fuzz target, built on 2026-12-23* (`WORKLOG.md`, 2026-12-23). It is `FuzzParseFamiliesWithCache` in `pkg/metrics/family_reuse_test.go`: 56 added lines and no other change (`runs/pr3818-4/pr4-fuzz.patch`, sha256 `b476203f…`, against the tree of `457177cf`). The patch from the base is `e5020dc6…` now, +1,266 −17 over the same eight files, and `8ec704ca…` is kept beside it.

- Its inputs are two texts and sixteen bits. Each bit puts one name into the read set: the fifteen names of the test on generated text, and `b_total`.
- It has two requirements more than the list of tests above gives it, and the table of sequences has both: a step that fails to parse leaves the kept scrape the one it was, and a family that a step returns and the cache keeps is returned as another object than the kept one.
- Seven seeds: one family changed; a family in two blocks, changed in the second; a malformed line in a read family, where the third step fails and the fourth reuses what the second kept; an unterminated last line; a family that starts with a sample, beside one that is reused; a histogram beside a counter named like one of its suffixes; an empty read set. Each was traced step by step and does what its comment says.
- *A first version was put right.* It could read the fifteen names only, and two of its seeds were about families outside them: the malformed line stood in a family that was not read, so no step failed, and the two-engine text reached no reuse at all. `b_total` became the sixteenth name and the seeds were written for the names. The two-engine text is no seed any more: this target runs no merge.
- *Fuzzing.* 10 minutes on the laptop from an empty corpus: 8,277,646 executions, 773 inputs kept for new coverage, no failing input (`runs/pr3818-4/fuzz.log`). The first version ran twice for 10 minutes, 8,390,730 and 8,194,277 executions, and found none either.
- *Deliberate bugs.* Five of the build's fail on the seeds (`runs/pr3818-4/mutations/fuzz-five.log`): only the length compared; a changed family's new lines kept with its old parse; a blanked line losing its newline; the kept family object itself returned; the kept scrape replaced after a failed parse. A sixth that no seed has, a family with fewer lines than kept taken as unchanged, passes the seeds, and the fuzzing finds it within 3 s as a text of two lines.
- *What it does not show.* Nothing in it requires that a family is reused; the table of sequences states the reuse step by step. It runs no merge and no conversion.
- *All 22 on the final tree.* On the tree of `f7cc36a8` the build's 22 deliberate bugs ran twice with the target's seeds among the tests (`runs/pr3818-4/verify-4b/run-final.log`, `run-final-2.log`): 20 fail a test in both runs, the same tests, and the seeds fail for ten of them. The two that change only the work fail none.
- Checked a second time on a new export of `457177cf` (`runs/pr3818-4/verify-4b/`): the patch applies in a repository of its own and gives the built tree, `49444c96…`; the four package groups pass plain and under `-race`; the linter finds nothing on empty caches; 3 minutes of fuzzing from an empty corpus, 2,472,642 executions, find no failing input.

**P4-F. The reference copies in the tests of the first two changes.** `pkg/metrics/histogram_export_test.go` holds `referenceGetPercentile`, a copy of `GetPercentile` at `5303a54b` (`:45`, `:46`), and the export that is built on it (`:115`). `pkg/metrics/engine_series_test.go` holds copies of `mergeFamilyEngines` and `copyWithoutEngine` at `b443880f` (`:38`, `:82`), under a comment that says both go with the last pull request of #3818 (`:36`, `:37`). Each file has two tests and a fuzz target that compare with its copies. Section 5.19, P1-I, has the first copy leave "in the last pull request of the series": on #3828 the maintainer asked on 2026-12-11 whether the copies would be trimmed at the end of the series, the answer named the last pull request and said that the edge cases stay as ordinary tests, and the maintainer agreed the same day. Section 5.22 says the same of the second. The copies of the third change left in #3973's review.

| Option | For | Against |
|---|---|---|
| (a) In this pull request, as a commit of its own | The pull request the promise names | The pull request with the most risk also rewrites the tests of two other changes, and the triage wants this change on its own |
| (b) In a test-only pull request after this one, which is then the last of the series. This pull request's text says so | This change stays on its own, and the rewrite is reviewed on its own | One more pull request |
| (c) Ask on the issue which of the two the maintainers prefer | Their choice | A question whose answer is likely (b) |

Recommendation: (b). Chosen on 2026-12-23: (b).

*What (b) asks of this pull request.* Its text says that the copies of the first two changes leave in a test-only pull request that follows it and is then the last of the series. It names the issue as "Part of #3818" and does not close it. If its review asks for the copies to go here, they go in that round. The pull request that follows changes the two test files only: the copies and the fuzz targets that compare with them go, and the comparing tests become tests that state what they expect, as in #3973's round.

**The base, the branch and the references.** Particulars, after the pattern of P1-F.

- *Base.* Upstream main at the commit the fork is synced to, `52f2f668` or later. If a file of this change has moved by then, this section is read against it again. *On 2026-12-23 at 13:40Z* main is three commits further, at `09b0f620`. One of them, #3967, adds a field to the cache's `Pod` (`pkg/cache/pod.go`, five lines, among the request counters and not beside the labels' fields). Nothing under `pkg/metrics`, no other file of this change and no rule file moved. The fork is synced to it before the build.
- *Branch.* `<name>/patch-reuse-unchanged-metric-families`.
- *Files.* `pkg/metrics/family_filter.go` and `engine_fetcher.go`, `pkg/cache/pod.go` and `cache_metrics.go`, a new test file and a new benchmark file.
- *Title prefix.* `[Misc]`, as the first three. The text says "Part of #3818", change 4 of 4. With P4-F (b) it does not close the issue.
- *Commit.* `457177cf` on 2026-12-23, with the tree `dbb3ee24…` that a rehearsal on a new export gave, +1,210 −17 over the eight files. Its message is the one of `runs/pr3818-4/commit-message.txt`, with one sign-off. The branch is on the fork; no pull request is open for it.
- *Second commit.* `f7cc36a8` on 2026-12-23, on `457177cf`: the fuzz target and nothing else, 56 added lines in `pkg/metrics/family_reuse_test.go`. Its tree is `49444c96…`, the one the patch gave on a new export and the checks of "The fuzz target" ran on. Its message is the one of `runs/pr3818-4/commit-message-fuzz.txt`, with one sign-off. It is the branch's head on the fork; no pull request is open. The measurement of P4-E ran at `457177cf`; the commit changes a `_test.go` file, which is not in the gateway's binary.
- *Pull request.* vllm-project/aibrix#3993, opened on 2026-12-23 at 21:52Z, ready for review, from `f7cc36a8`: two commits, eight files, +1,266 −17. Upstream main had moved to `530ac167` by then, two commits after the base, neither in a file of this change; the branch was not rebased, because its head is the commit the cluster comparison ran at. Its text is `runs/pr3818-4/pr-description.md`, whose numbers a script checks against the placed results (`runs/pr3818-4/verify-4b/check-description.py`).

**Steps.** Those of section 5.19: the change, its tests and its benchmark on an export of the base; the tooling for the second benchmark; the review line by line; the commit in the fork; the measurement; the cluster comparison; the text. Each run starts on its own go-ahead.

**Not covered.**

- A GPU engine under load, SGLang on a cluster and a data-parallel pod on a cluster. The tests cover the two merges on text.
- The ModelClaim path (P4-D).
- A replay of the capture's 1,200 scrapes through the worker, which would time a real sequence. The second benchmark's patterns stand in for it.
- The export of an unchanged family, which runs as today.

**The first review round, 2026-12-23.** Status: **chosen on 2026-12-23: R4-A (a) with a bound of 256 KiB, R4-B (a), R4-C, R4-D, R4-E, R4-F and R4-G as proposed, R4-H with the harness (a), both intervals (c) and the workloads (b), R4-I, and R4-J (a). The answer of R4-J was posted in the thread on 2026-12-23 at 22:26Z, and the maintainer answered it on 2026-12-24 at 00:24Z ("The answer to the plan" at the end of this part). R4-A to R4-E are built and checked on an export of `f7cc36a8` ("As built" at the end of this part). Chosen on 2026-12-24: R4-K (a), a case of R4-A that the text below had left open, and R4-L (a), the comparison of bounds the answer asks for; the value of R4-A is open until that comparison has run. The variants of R4-G and R4-L and the tools of R4-H are built and checked ("As built: the two variants" and "As built: the measuring tools" at the end of this part). Chosen on 2026-12-24: R4-M (b), because R4-H's statement that both commits keep up at 1 s does not hold at 500 and 1,000 pods, and R4-N (a), the base of the bundle for the bounds. The warm-up of R4-M (b) is built (`2707678`; "As built: the warm-up at 1 s" at the end of this part). The round's commit and the two variants were made in the fork and pushed to it on 2026-12-24, on branches outside the pull request ("The commits" at the end of this part). The comparison of bounds ran on 2026-12-24 ("The result of R4-L" at the end of this part), and the bound stays 256 KiB (R4-O (a), chosen on 2026-12-24), so the round's head is `e87ba821`. The single-scrape comparisons of R4-I and R4-G ran on 2026-12-24 ("The result for a single scrape" at the end of this part). R4-H ran on 2026-12-24 ("The result of R4-H" at the end of this part). The cluster comparison of R4-I ran on 2026-12-24 and passed ("The cluster comparison at the round's head" at the end of this part). The round's measurements are complete. Chosen on 2026-12-25: R4-P (a) at the end of this part, the pull request stays by family and the reply offers the switch to the simpler approach. The pull request's text with the round's numbers and the two replies are drafted and checked ("The round's text and replies" at the end of this part). Chosen on 2026-12-25: R4-Q (a) at the end of this part, as built and said in the reply. The round was pushed on 2026-12-25, with its text and its two replies ("The round's push" at the end of this part). The reviewer answered it on 2026-12-28 ("The second review round" after this part).**

*What the review says* (`runs/pr3818-4/review-round-1/reviews.md`; read through `gh api` on 2026-12-23 at 22:07Z). The maintainer who accepted the RFC reviewed #3993 eight minutes after it was opened and asks for changes.

- Two points he ranks first. A bound on what a pod's kept scrape may hold: a scrape over the bound is parsed and published as today and not kept, and what was kept before is released, with a regression test. His figure is the measured 104 KB a pod at 10,000 pods, about 1.04 GB a gateway. And the kept scrape released when its pod is deleted or replaced, so that a scrape in flight cannot put it back; a test of a deletion during a scrape "would be useful", and no new background loop.
- Two points he ranks second. When no family changed, the kept scrape stays the object it is and no new one is built. And a benchmark of a simpler approach, one comparison of the whole filtered text with reuse of the whole parse on an exact match, to show what keeping by family adds for its bookkeeping. He asks that no adaptive state is added unless a measurement calls for it; the guard that the pull request's text offered is such state.
- Validation: CPU, live heap and allocations before and after at 100, 500 and 1,000 pods, idle and busy "with frequent request completions". He notes that the pattern of a finished request saves 7.4 % of the time and that the pattern in which all changes is slower, and he wants the net benefit under realistic churn and at scale. A synthetic server for many pods is fine.
- A second comment, two minutes later, with two points he calls non-blocking. `forEachSampleLine` in the changing benchmark does not advance on a last line without a newline, so the benchmark would hang on such a sample. And the two loops of `parseReusing` over the blocks, the one that copies the changed families' lines out and the one that blanks the unchanged ones, can be one.
- A bot's review (gemini-code-assist) suggests converting the family's name to a string once, at the top of `addLine`.
- Neither the review nor the comment names the reference copies of the first two changes (P4-F).

*What was read for it.* AIBrix at `f7cc36a8` with `git show`.

- One place takes a pod's object out of the store: `deletePodLocked` (`pkg/cache/informers.go:661`), which the update handler calls for the old object (`:238`) and the delete handler for the deleted one (`:340`). It keeps the object in `recentlyDeletedPods` (`:663` to `:677`), which the same function prunes when an entry is 60 s old (`:630`, `:686` to `:694`).
- The worker fetches before it takes the store's lock, and under the lock it drops the result of a pod that is no longer the store's object (`pkg/cache/cache_metrics.go:419`, `:422` to `:427`). The kept scrape is stored inside the fetch, before that check.
- Upstream has a scale test of the worker, opt-in: `TestMetricFreshnessCollectionScale` (`pkg/cache/metric_freshness_scale_test.go:37`) runs the real queue, scheduler and ten workers against 1,000 to 5,000 pods on one test server, at the 1 s default interval, and reports scrapes a second and stale records. M2 of section 5.17 follows it with the 50 ms interval, a fake engine in a process of its own and one port a pod (`bench/scrape/loop_test.go`).
- The bot's suggestion was measured outside the tree (`runs/pr3818-4/review-round-1/bot-suggestion/`, go1.22.6): for 40 lines of one family, `addLine` as it is makes 1 allocation and the suggested form 40. The conversion inside the comparison does not allocate, and the one in the `append` runs once for a block.

**R4-A. The bound on a kept scrape.**

| Option | For | Against |
|---|---|---|
| (a) A constant bound on the bytes of the read families' lines, which is what a kept scrape holds beside their parse. Over it, the scrape is parsed without reuse, nothing is kept, and the cache is emptied | Bounds what is kept. The sum is known where the blocks are compared | The filter notes the blocks of an oversized scrape on every scrape before it knows |
| (b) A constant bound on the whole response's size, checked before the filter | One comparison at the top, and no notes for an oversized scrape | A response with many families the gateway does not read is turned away although little of it would be kept |
| (c) Families are kept until the bound is reached, and the rest is parsed | Part of a large response is still reused | More state and more cases. The review asks for a simple bound and for oversized scrapes to be skipped |

Recommendation: (a). Chosen on 2026-12-23: (a).

*The value.* The sample's read lines are 36,190 bytes and its kept scrape holds 104 KB of heap, 2.9 bytes of heap for a byte of lines. Proposed: 256 KiB of read lines, seven times the sample, about 0.75 MB of heap by that ratio. It is a constant in `family_filter.go` beside `maxPooledScrapeBuffer`, not an environment variable. The reply names the value and the ratio and asks whether another is wanted.

*The test.* A generated family larger than the bound: the result is the parse without a cache; nothing is kept afterwards, also when a smaller scrape was kept before; and a smaller scrape after it is kept again.

*What stays.* A body with an unterminated last line still leaves the kept scrape as it was. It is a response that fails to parse, and the issue has the kept scrape replaced only by a parse that succeeded. The reply says so, because the review's words are "when bypassing the cache".

**R4-B. The kept scrape of a pod that is deleted or replaced.** This takes back the choice of 2026-12-23 that left it to the store's grace period.

| Option | For | Against |
|---|---|---|
| (a) `ScrapeCache` gets a method that closes it for good: the pointer is set to a marker, a closed cache reuses nothing and keeps nothing, and a scrape stores its next kept scrape with a compare-and-swap against the one it loaded. `deletePodLocked` calls the method | One call at the one place that removes a pod's object, for a delete and for a replacement. A scrape in flight has loaded the old kept scrape, so its swap fails after the close and nothing comes back. No lock and no second call | One more exported method. Two scrapes of one cache at a time, which only a test runs, no longer both store: the second swap fails and its kept scrape is dropped |
| (b) A method that empties the cache, called in `deletePodLocked` and again by the worker when it finds that its pod is no longer the store's object | No marker | Two calls that have to stay in step, and any other caller of the fetch method would need the second one too |
| (c) As today, with the reason given again | Nothing to build | The review ranks the point first |

Recommendation: (a). Chosen on 2026-12-23: (a).

*The test of a deletion during a scrape* runs in `pkg/cache`, through the worker: the test's server holds its response until the test has deleted the pod, then answers, and afterwards the deleted object's cache must hold nothing. `pkg/cache` cannot see into the type, so the test needs a way to ask: a second exported method that reports whether a cache holds a kept scrape. A test in `pkg/metrics` sets a fetch in flight against a close without the store and needs no such method. Proposed: both tests, and the reporting method with them.

**R4-C. No new kept scrape when nothing changed.** When every read family of the scrape is unchanged and the kept scrape holds no other family, the next kept scrape would hold the same entries. Proposed as the review has it: the kept object stays, and no map is built or stored. A response that carries a read family without series still builds one each time, because that family is never kept. The table of sequences gets the requirement that the kept scrape is the same object after such a step. There is no option beside it: it is the shorter path and changes no result.

**R4-D. One loop over the blocks.** The review's reasoning holds. The loop that blanks writes no further than the end of the unchanged block it is at, so a changed block after it is still whole when the loop reaches it, and one before it has been copied out already. Proposed as asked. The deliberate bugs get one more: a changed block copied out after the blanking has passed it.

**R4-E. `forEachSampleLine` and a sample without a last newline.** Proposed: the loop takes a last line without a newline as a line, so that it cannot hang, and the benchmark requires that the sample ends with a newline and says so if it does not, because its two bodies are built from whole lines.

**R4-F. The bot's suggestion.** Not taken: it turns 1 allocation for a block of 40 lines into 40. The reply gives the two figures.

**R4-G. The simpler approach as a benchmark.** It is option (b) of P4-A. Proposed: a variant that keeps the filtered text and the whole parse and reuses the parse when the text is the same bytes. It is a commit on a branch of the fork that is no part of the pull request, as `exp-3828-v2` was for #3828. It runs in every benchmark of P4-E and in R4-H, beside the base and the head. What the capture already says: under its load 350 of 1,199 scrapes equal the one before as a whole, and 85.0 % of the kept bytes are in unchanged families.

**R4-H. The measurement at 100, 500 and 1,000 pods.**

*The harness.*

| Option | For | Against |
|---|---|---|
| (a) M2's loop test with more pods, a fake engine that serves a workload, and the heap and the allocations read beside the CPU | The real scheduler and workers at a real interval, the engine's work in another process on other cores, and tooling that exists | It is outside the pull request: the maintainer reads a table and cannot run it from the tree |
| (b) A Go benchmark in the pull request: one refresh of N pods against a test server | He can run it | The server's work is counted with the gateway's. A benchmark has no refresh interval, so it cannot show what a scrape finds after a real wait |

Recommendation: (a). Chosen on 2026-12-23: (a).

*The interval.* At the shipped 50 ms, 100 pods ask for 2,000 scrapes a second and 1,000 pods for 20,000. M2 found the loop at its limit with 16 to 32 pods on one CPU and with 32 to 64 on two. At these sizes the loop is therefore saturated at the base, both commits use the CPU they are given, and what differs is the scrapes a second and the age of the records. At the 1 s of the Go default, which upstream's scale test requires, both commits keep up, and the CPU can be compared.

| Option | For | Against |
|---|---|---|
| (a) 50 ms only | The shipped setting | No CPU comparison: both commits use what they are given |
| (b) 1 s only | CPU before and after for the same work | Not what is shipped. A busy engine changes most request families within a second, so this is the interval at which the reuse saves least |
| (c) Both | The shipped setting, and a setting in which the loop keeps up. Shows how the saving depends on the time between two scrapes of a pod | Twice the runs |

Recommendation: (c). Chosen on 2026-12-23: (c).

*The workloads.* What changes between two scrapes of a pod depends on the time between them, so a workload is a function of time and not of the number of scrapes.

| Option | For | Against |
|---|---|---|
| (a) Idle, and the patterns of the second benchmark by scrape: `generating` and `request_end` | Simple, and the patterns the pull request already has | The share of scrapes that see a finished request is chosen and not observed, and it does not grow when scrapes come further apart |
| (b) Idle; the capture's load phase played in real time, each pod at its own offset; and, as a bound, a finished request before every scrape, which is `request_end` every time | The churn of a real engine at the interval that is run, with no model of ours, and a bound for "frequent request completions" | The capture is one small CPU engine with 1.57 finished requests a second. The fake engine holds 1,200 bodies |
| (c) A model of an engine with the rate of finished requests as a parameter | Any rate | A model to build, to justify and to explain |

Recommendation: (b). Chosen on 2026-12-23: (b).

*What is reported,* for each number of pods, workload, interval and commit: the scrapes a second and their share of the target; the CPU in cores and for a scrape; the bytes and the allocations for a scrape, from the runtime's counters; the heap in use after a collection at the end of the window; and the age of the records. `GOMAXPROCS` 2, the test and the engine on different cores as in M2, five rounds. With three commits that is about an hour and a half on the rented machine.

**R4-I. The evidence at the new head.** The round changes the gateway's code. So every part of P4-E runs again at the round's commit, on a new rented machine and on the local cluster, as in #3973's round (section 5.23, R3-E), and the text's numbers are replaced. The 22 deliberate bugs run again, with those the round adds.

**R4-J. The reply.**

| Option | For | Against |
|---|---|---|
| (a) A short answer now: the points are taken, the bound's value, and how the measurement at scale will be made | He can change the plan before a rented machine runs it | One more message in the thread |
| (b) Nothing until the push | One message | A plan he would have changed is run first |

Recommendation: (a). Chosen on 2026-12-23: (a). The push is one for the round, with the replies to both of his comments and to the bot's. The reference copies stay as the text has them; the reply may ask once whether he wants them in this pull request.

*What the round takes.* Three small changes of the code and their tests; a variant for measuring; an extension of M2's test, of its fake engine, of its runner and of its table, which are core files; one session on a rented machine; one cluster comparison; the text. That is more than the tenth of a week that review follow-ups have. It is listed here whole, and nothing of it is dropped without a choice.

*What the measurement may show.* At 1 s under load the head may gain little, and the simpler variant may gain as much where engines are idle. The review asks for these numbers to decide by, and the pull request may then change to the simpler variant.

**R4-K. A scrape over the bound that fails to parse.** R4-A (a) has a scrape over the bound empty the cache, and "What stays" under it has a response that fails to parse leave the kept scrape as it was. A scrape that is over the bound and fails to parse, for a malformed line in it, is under both, and neither says which holds. The review's words are "release any previously kept snapshot when bypassing the cache"; the issue's are "the cache updated only from a successful parse".

| Option | For | Against |
|---|---|---|
| (a) The kept scrape stays: only a scrape that parsed changes the cache, over the bound too | The issue's rule without an exception, which the fuzz target requires after every failed parse. What a cache holds is within the bound either way, because only a scrape within it is ever kept | A pod whose scrapes are over the bound and fail to parse keeps its last kept scrape until a scrape parses or the pod is removed. A pod whose scrapes fail for any other reason does the same |
| (b) Every scrape over the bound empties the cache, also one that fails to parse | The review's sentence by its letter | An exception to the issue's rule, in the code, in the bound's test and in the fuzz target. A body with an unterminated last line is turned away before its size is taken, so it would stay a second exception |

Recommendation: (a). It is what is built, and the bound's test pins it: with the emptying moved before the check of the error, the step with a malformed line fails. The round's reply says it in a sentence. Chosen on 2026-12-24: (a).

*As built on 2026-12-23,* on an export of `f7cc36a8` (`runs/pr3818-4/pr4-round1.patch`, sha256 `846c842a…`; `WORKLOG.md`, 2026-12-23). The patch is R4-A to R4-E: five files, +344 −26, of which the code is `pkg/metrics/family_filter.go` (+61 −14) and three lines in `pkg/cache/informers.go`.

- *The bound.* `maxKeptScrapeLines`, 256 KiB, a constant beside `maxPooledScrapeBuffer`. `parseReusing` adds up the blocks the filter noted, which are the lines a kept scrape would hold, and over the bound it parses the filtered text as the path without a cache does. When that parses, the cache is emptied; when it fails, the cache is as it was (R4-K).
- *The close.* The two new exported names are `Close`, which stores a marker in place of the kept scrape, and `HasKeptScrape`, which reports whether a cache keeps the parse of any family. `parseFamilies` loads the kept scrape before it reads the body, and a loaded marker takes the path without a cache. Both stores, of the next kept scrape and of the emptying after an oversized one, are compare-and-swaps against the loaded pointer, so neither replaces the marker. `deletePodLocked` closes the cache of the object it takes out of the store.
- *Nothing changed.* When every family that has lines in the scrape equals its kept lines and the kept scrape holds no other family, the result is made over the kept series and nothing is built or stored. An empty cache stays empty after a scrape without a read family, where it got an empty kept scrape before.
- *One loop* over the blocks and *the line loop* of the benchmark, as R4-D and R4-E have them. The benchmark stops with a message when the sample does not end with a newline.
- *The tests.* Three are new. `TestParseFamiliesWithCacheOverTheBound` has ten steps: a family at the bound beside a family that is not read, one byte over, an oversized scrape after a kept one, and two oversized scrapes that fail. `TestFetchAllTypedMetricsWithCacheClosedDuringFetch` holds the response's body, closes the cache when the fetch first reads it and lets the body go, for a changed body and for one over the bound. `TestWorkerScrapeInFlightWhenPodIsDeletedOrReplaced` in `pkg/cache` holds the response until the pod is deleted or replaced. The table of sequences now states for every step whether the kept scrape is the object it was.
- *An existing test's bookkeeping changed.* `TestParseFamiliesWithCacheOnRandomText` noted the text of the last parse only when the kept object had changed. With R4-C that is no longer every parse, and the test counted 213 repeated texts, under the 240 it requires of itself; no requirement on a result failed. It now notes the text after every parse and counts 275. At `f7cc36a8` it counted 558: the difference is the repeats in a chain before anything is kept, which had an empty kept scrape then and have none now.
- *The deliberate bugs* (`runs/pr3818-4/verify-5/run-round1.log`): the 22 of the build and 15 for the round, each run twice. 35 fail a test in both runs. The worker passing no cache, which had failed none since the test in `pkg/cache` lost its allocations, fails the new test there. Two fail none: an unchanged family parsed again, which only a benchmark shows, as before; and an empty kept scrape stored by a first scrape without a read family, which changes no result and nothing that `HasKeptScrape` reports.
- *Not shown.* In the test in `pkg/cache` the pod is removed before the scrape has loaded the kept scrape, so the scrape finds the cache closed, and the compare-and-swap is not what stops it. The test in `pkg/metrics` is the one that reaches the swap: with a plain store in its place, that test fails and no other.

*Checked a second time, apart from the build's own checks* (`runs/pr3818-4/verify-5b/`; `WORKLOG.md`, 2026-12-23): the patch applied to a new export of `f7cc36a8` gives the built tree, 3,172 files; the tests of the four package groups pass plain and under `-race`, 36 package results each, with no data race; `go doc -all` differs from the head's by the two methods and one sentence; twelve deliberate bugs written apart from the build's each fail a test; three minutes of fuzzing find no failing input, after the build's ten; and a last line without a newline goes through the benchmark's line loop, where the head's loop does not end. The linter's run is the build's: no issue, on a tree equal to the built one.

**The answer to the plan, 2026-12-24** (`runs/pr3818-4/review-round-1/answer-to-plan.md`; read through `gh api` on 2026-12-24 at 00:47Z). The maintainer answered the plan of R4-J at 00:24Z.

- Go ahead with the proposed changes and benchmarks. The handling of a deletion and the comparison with the simpler approach "sound good".
- The reference copies leave in a test-only pull request of their own, which is P4-F (b).
- One request is new. Before 256 KiB is settled he asks for 64, 128 and 256 KiB compared "on a representative mix of scrape sizes, including multi-engine or higher-cardinality payloads", because the sample fits under all three: the share of scrapes that go past the cache, the CPU of a scrape and the heap kept for a pod. "A focused comparison is enough", and he prefers "the smallest cap that preserves most of the CPU savings". So the value of R4-A is open again.

**R4-L. The comparison of bounds.**

*What a bound decides.* A pod whose read lines are within the bound is treated as without a bound: its unchanged families are reused, and its kept scrape stays in memory. A pod over it gets no reuse and keeps nothing. So a bound changes nothing for the pods under it, the sample's 104 KB a pod included, and it takes the whole saving from the pods over it, which are the ones that cost most to parse. By the sample's ratio the most a pod can keep is about 0.19 MB of heap at 64 KiB, 0.38 MB at 128 KiB and 0.75 MB at 256 KiB.

*Which pods are larger.* A data-parallel vLLM server writes one series for each of its engines, told apart by the `engine` label (`pkg/metrics/engine_series.go:26` to `:28` at `f7cc36a8`), and upstream measured 5.54 ms of CPU a scrape for a pod of four engines (#3455; section 5.17). A laptop probe, which is no result, wrote every line of the sample that carries `engine="0"` once for each engine and added up the read lines as the changing benchmark does (`runs/pr3818-4/verify-5b/engine-sizes.log`):

| Engines | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---|---|---|---|---|---|---|---|
| Read lines, KiB | 35.3 | 63.7 | 92.0 | 120.3 | 148.6 | 177.0 | 205.3 | 233.6 |

With this sample 64 KiB holds a pod of two engines, with 340 bytes to spare, 128 KiB one of four and 256 KiB one of eight. A longer model name or longer values move these sizes, so a pod of two engines may as well be over 64 KiB.

*How it is measured.*

| Option | For | Against |
|---|---|---|
| (a) One benchmark of a pod's scrape, outside the pull request: the round's code with the bound as a variable. For the sample written with 1, 2, 4 and 8 engines and for each of the three bounds, the scrape in the patterns `unchanged` and `request_end`, beside the scrape without a cache; and the heap of the kept scrape for each payload and bound | What is asked, a focused comparison: for each size and bound whether the scrape goes past the cache, what it costs, and what is kept. Minutes on the rented machine, in the session that R4-I needs | One more commit outside the pull request, which the runner has to run and the table to show. The share of scrapes past the cache is stated for a mix and not observed |
| (b) Pods of several sizes in the runs of R4-H, once for each bound | The share is observed in a running loop | Three times the hour and a half of R4-H, for a share that follows from the sizes. The answer says a focused comparison is enough |
| (c) The sizes above and no measurement | Nothing to build | The answer asks for the CPU of a scrape and for the kept heap |

Recommendation: (a). Chosen on 2026-12-24: (a).

*The benchmark, as chosen.* The variant is the round's code with the bound as a variable that a benchmark can set, and nothing else differs. One benchmark, in `pkg/cache`, scrapes one pod through the worker, as the pull request's benchmarks do. Its payloads are the sample with 1, 2, 4 and 8 engines: every line that carries `engine="0"` is written once for each engine. For each payload it runs the patterns `unchanged` and `request_end` four times: with the pod's cache closed, which is the parse without a cache, and with the bound at 64, 128 and 256 KiB. It reports the time, the bytes and the allocations of a scrape and whether the scrape was kept. For each payload and bound it also reports the heap of a kept scrape, measured as `BenchmarkScrapeCacheMemory` measures it. It runs at 1 CPU for ten rounds on the rented machine, as the benchmark at the head only of a pull-request bundle (P4-E) whose base is the pull request's base and whose head is the variant (R4-N); the bundle's first benchmark then repeats R4-I's comparison for the variant's tree, which differs from the round's in the variable alone.

*The mix.* Nothing here says what fleets run: the capture and the sample are one engine with one model, and the repository has no SGLang or TensorRT-LLM capture. The table has a row for each payload, so the share for any mix can be read from it. The reply gives it for pods of one engine, where no scrape goes past the cache at any of the three bounds, says which sizes each bound turns away, and names the largest pod upstream has measured, four engines.

*What follows.* The value is chosen after the measurement, by the answer's rule. Until then the code has 256 KiB. The tests are built from the constant: with 64 and with 128 KiB in its place the cache's tests in both packages pass (`runs/pr3818-4/verify-5b/bound-64-128.log`), so another value changes one line. The measuring tools of R4-H get this benchmark's run and its table.

*As built on 2026-12-24: the two variants* (`runs/pr3818-4/whole.patch`, sha256 `f9abc35e…`, and `runs/pr3818-4/bound.patch`, sha256 `f3af1376…`, each against the round's tree; `WORKLOG.md`, 2026-12-23).

- *The simpler approach (R4-G).* The cache keeps the filtered text of the last scrape that parsed, and its parse. A scrape whose filtered text is the same bytes gets the kept parse as new family objects. Any other scrape is parsed as without a cache and then kept, or empties the cache when its filtered text is over the bound. The close, the compare-and-swap and the round's tests stay, the tests changed only where they name what is reused. Against the base its code outside the tests is +108 −8, where the round's is +232 −17, and the filter's `apply` and `keep` are the base's text again.
- *The bounds (R4-L).* The bound is a variable with a function that sets it, and `BenchmarkPodMetricsScrapeBound` has 44 sub-benchmarks: for the sample with 1, 2, 4 and 8 engines, the modes `closed`, `64KiB`, `128KiB` and `256KiB` in the patterns `unchanged` and `request_end`, and the heap of a kept scrape for each payload and bound. The payloads' read lines are 36,190, 65,196, 123,208 and 239,232 bytes, as the probe had them. Each case requires that the scrape is kept exactly when its read lines are within the bound.
- *Two sets of families.* The pull request's `BenchmarkScrapeCacheMemory` asks for every vLLM metric the fetcher has a name for (`getAvailableMetricsForEngine`, `pkg/metrics/engine_fetcher.go:555` at `f7cc36a8`). The worker asks for the lists the store processes (`getAllAvailableMetrics`, `pkg/cache/cache_metrics.go:880`). On the sample the first reads 28 families with 38,609 bytes and the second 26 with 36,190: `vllm:num_preemptions_total` and `vllm:request_max_num_generation_tokens` are only in the first (`runs/pr3818-4/verify-6b/family-sets.log`). So the 104 KB of P4-E is the kept scrape of two families more than a gateway reads, and the heap that the benchmark of the bounds reports for one engine, measured with the worker's list, will be smaller. The reply says so where the two figures stand together.
- *Checked a second time* (`runs/pr3818-4/verify-6b/`): each patch applied to a new copy of the round's tree gives the built tree; each tree's four package groups pass plain and under `-race`, 36 package results each; two minutes of fuzzing of the simpler variant find no failing input, after the build's three; ten deliberate bugs in the simpler variant, written apart from the build's five, each fail a test; and the benchmark of the bounds fails when the function does not set the bound and when `closed` does not close the cache.
- *Seen in the checks.* In the simpler variant the check of the last line decides nothing: a text with an unterminated last line never parses, so it is never kept, and no test fails without the check. It stays, so that what surrounds the comparison is the round's code.

*As built on 2026-12-24: the measuring tools* (`37282ae` for the loop test and the fake engine, `1ec7197` for the runner, the bundle maker, the machine's script, the import and the tables; `WORKLOG.md`, 2026-12-23).

- *A bundle for three commits,* `bench/make-scrape-bundle.sh m2pr <name> <base> <variant> <head> <head url>`. The machine fetches the base from upstream and the two others from the pull request's fork; the runner exports and builds each apart and runs every case for each: 100, 500 and 1,000 pods, 50 ms and 1 s, three workloads, five rounds, `GOMAXPROCS` 2, a warm-up of 5 s and a window of 15 s, the order of the commits turned round in every second round. That is 270 cases, about 100 minutes after about 6 of builds. The warm-up and the length have changed since, for R4-M (b) ("As built: the warm-up at 1 s" below).
- *The loop test* takes the interval it requires from a setting. With a workload named it also reads the process's allocated bytes and objects just outside the CPU's window, and the heap after a collection at the window's end, and reports for a scrape the bytes, the allocations and the CPU: the window's rate over the scrapes a second.
- *The fake engine's workloads,* all from the capture of section 5.17: `idle` serves the payload; `replay` serves pod i at time t the frame (⌊t / 50 ms⌋ + 743 i) mod 1,200; `completing` serves each pod in turn the payload and a body in which every value of the fifteen `request_end` families is one more.
- *The table* has a section for each interval and workload, a row for each number of pods and commit with the median and the range of each measure, and after the variant's and the head's row their ratio to the base's median.
- *The three single-scrape bundles* of R4-I, R4-G and R4-L run with the pull-request bundle as it was. One thing is new: when every sub-benchmark of the benchmark at the head only names a mode, the import also places `benchstat`'s table with the modes as columns.
- *What the tools state and do not remove.* The heap is read while the loop still runs. The figures of a scrape hold the sampler's reads and each tick's work, a larger share at 1 s. Replay's time 0 is the engine's start, which is once for each round, interval and workload.
- *Not run.* Nothing ran on Linux: the pinning, the fetches and the full matrix ran only in the tests' stand-ins, and the loop itself ran on the laptop with 8 pods in every case, and with 100 and 1,000 pods for the idle workload at 1 s.
- *Checked a second time:* the suite passes with the tools in place (2,218 passed, 1 skipped); the two placed tables of M2 and the placed table of `pr4` are made again byte for byte; the fake engine's tests pass, and the loop test's helper tests pass in copies of the base's, the variant's and the round's tree; the three Go files were read.

**R4-M. The 1 s interval at 500 and 1,000 pods.** R4-H's paragraph on the interval says that at 1 s both commits keep up. At 500 and 1,000 pods neither does, and the reason is not the CPU. Each tick, `updatePodMetrics` offers every pod to the workers' queue with a send that does not wait, and a pod that finds the queue full is left for the next tick (`pkg/cache/cache_metrics.go:337`, `:382` at `09b0f620`). The queue holds ten jobs for each of ten workers (`:48`, `:49`, `:163`, `:172`), and the shipped manifests set the interval and neither of those two (`dist/chart/stable.yaml:71`). So a tick starts about 110 to 130 scrapes whatever the CPU: at 1 s every pod of 100, about a quarter of 500 and an eighth of 1,000. At 50 ms the queue admits about 2,200 scrapes a second, more than two CPUs do, so R4-H's other statements stand.

A laptop smoke, which is no result (`runs/pr3818-4/t7/smoke-scale/smoke-scale.log`), had 128 to 129 scrapes a second at 1,000 pods and 1 s for each of the three commits, and after its warm-up of 5 s more than a third of the window's reads found a pod without a record. The pods a tick reaches first differ from tick to tick: the store's map is a `sync.Map` (`pkg/utils/sync_map.go:24`), which at the Go version of these builds, 1.22, ranges over a Go map, and Go does not keep a map's order from one iteration to the next. So a pod is scraped about every 8 s, and many pods have their first scrape, for which nothing is kept, inside the window.

| Option | For | Against |
|---|---|---|
| (a) As built: every number of pods at both intervals, the default queue, a warm-up of 5 s | The defaults, and nothing to change | At 1 s with 500 and 1,000 pods the window holds many first scrapes, and the heap is read before every pod has a kept scrape. The head then looks worse than it is once every pod has been scraped |
| (b) As (a), with a warm-up at 1 s in which every pod is scraped first: 30 s at 500 pods and 60 s at 1,000 | The defaults, and a window after the start-up. The table's count of missing reads shows whether the warm-up was long enough | About an hour more on the rented machine. The three commits still scrape at the queue's rate, so these cells compare the CPU and the allocations of a scrape, not the scrapes a second |
| (c) A larger queue for the 1 s cases, so that every pod is scraped each second | The CPU at the rate R4-H had in mind | A setting that no manifest has, so not what a gateway does by default. The loop test requires the default queue and would need a setting |
| (d) 1 s at 100 pods only | No queue limit there, and a shorter run | The review asks for 100, 500 and 1,000 pods |

Recommendation: (b). By the smoke's rate, a pod has a chance of about 0.24 a tick at 500 pods and 0.13 at 1,000, which leaves fewer than one pod in a thousand unscraped after 30 and 60 ticks. The round's reply corrects the plan's sentence: at 1 s the default queue, and not the CPU, bounds the loop at 500 and 1,000 pods, for every commit. Chosen on 2026-12-24: (b).

**R4-N. The base of the bundle for the bounds.** The machine fetches a pull-request bundle's base from upstream by its hash. R4-L's bundle names the round's head as its base, a commit that upstream does not hold before the round's push, and the push comes after the measurements.

| Option | For | Against |
|---|---|---|
| (a) The pull request's base `09b0f620` as the bundle's base | Fetched as for `pr4`. The benchmark of the bounds runs at the variant either way | The bundle's first benchmark no longer sets the round's head beside the variant. It compares the base with the variant, which repeats R4-I's comparison for a tree that differs from the head in the variable alone |
| (b) The pull request's present head `f7cc36a8` as the base | Upstream holds it under the pull request's ref | A fetch by hash of a commit that only a pull request's ref holds has not been tried with these tools, and it would first fail on the rented machine |
| (c) The round's commit pushed before the measurements | The bundle as R4-L has it | Against one push for a round, made after its evidence |

Recommendation: (a). Chosen on 2026-12-24: (a). The sentence of "The benchmark, as chosen" that names the bundle is changed with it.

*As built on 2026-12-24: the warm-up at 1 s* (`2707678`; `runs/pr3818-4/report-8.md`; `WORKLOG.md`, 2026-12-24).

- *The rule.* Outside a smoke a case's warm-up is 5 s, but at 1,000 ms it is 30 s with 500 pods and 60 s with 1,000. The window stays 15 s. The record's `warmup_s` is what the case had, the settings line of `meta.txt` states the rule in words, and the import refuses a record whose warm-up is not the rule's for its interval and pods. A case now has 3 minutes; the longest took 76 s on the laptop.
- *The run's length.* The 45 cases at 1,000 ms with 500 pods take 25 s more each and the 45 with 1,000 pods 55 s more, an hour in all: about 160 minutes after about 6 of builds, where it was about 100.
- *A laptop smoke with the run's warm-ups,* which is no result (`runs/pr3818-4/t8/smoke7.log`): 1,000 ms, the idle workload, one round. With 500 and with 1,000 pods each of the three commits made 116 scrapes a second, 23 % and 12 % of the target. After the warm-up no read found a pod without a record, but for one commit at 1,000 pods, where 58 of 150,000 reads did.
- *The bundle for the bounds on the pull request's base (R4-N (a))* went through the maker, the runner, the import and the table in a laptop smoke with the base's tree as the base (`runs/pr3818-4/t8/smoke8.log`). No tool changed for it: the base is an argument of the maker.
- *Checked a second time:* the suite passes with the change, 2,227 passed and 1 skipped; the two placed tables of M2 and the placed table of `pr4` are made again byte for byte; the smoke's nine records carry the warm-ups of the rule.
- *Not run:* anything on Linux; the rule with the replay and the completing workloads.

*The commits, 2026-12-24* (`WORKLOG.md`, 2026-12-24). Three commits were made in the fork and pushed to it at about 14:22Z, none of them to the pull request's branch, which stays at `f7cc36a8` until the round's one push.

| Commit | What | On | Tree, as built and checked |
|---|---|---|---|
| `e87ba821` | The round: R4-A to R4-E (`pr4-round1.patch`) | `f7cc36a8` | `b9abeb88…`, the tree of `runs/pr3818-4/work/` |
| `f2bd73d6` | The simpler approach, for measuring (`whole.patch`) | `e87ba821` | `351a5624…`, the tree of `runs/pr3818-4/whole/` |
| `aff5f10a` | The settable bound and its benchmark, for measuring (`bound.patch`) | `e87ba821` | `c7567cdf…`, the tree of `runs/pr3818-4/bound/` |

Each tree is the one a rehearsal in a scratch repository gave for the patch on its parent, and that rehearsal's files equal the built directories, so what was tested is what was committed. Each message is the prepared text with one sign-off and names no issue. The round's commit is on a side branch, from which the rented machine fetches it, as in #3973's round (section 5.23, R3-E). At 14:23Z neither the pull request nor the issue had a new reference.

**The result of R4-L, 2026-12-24** (`results/scrape/pr43/`; `WORKLOG.md`, 2026-12-24). The bundle `pr43`: the pull request's base `09b0f620` against the variant `aff5f10a`, on a GCP n2-standard-8 with four CPUs online, one thread a core, go1.22.6. The benchmark of the bounds ran at the variant at 1 CPU for ten rounds; every figure below is a median of ten, from `m1-compare-BenchmarkPodMetricsScrapeBound-modes.txt`.

A scrape of an unchanged body, in ms, and the heap of a kept scrape:

| Engines | Read lines | Cache closed | 64 KiB | 128 KiB | 256 KiB | Heap of a kept scrape |
|---|---|---|---|---|---|---|
| 1 | 35.3 KiB | 1.615 | 0.562 | 0.564 | 0.565 | 94.7 KiB |
| 2 | 63.7 KiB | 2.632 | 0.739 | 0.737 | 0.737 | 165.1 KiB |
| 4 | 120.3 KiB | 4.511 | 4.542, not kept | 0.951 | 0.956 | 305.3 KiB |
| 8 | 233.6 KiB | 8.292 | 8.299, not kept | 8.317, not kept | 1.363 | 581.0 KiB |

A scrape in the pattern `request_end`, in ms:

| Engines | Cache closed | 64 KiB | 128 KiB | 256 KiB |
|---|---|---|---|---|
| 1 | 1.618 | 1.484 | 1.486 | 1.488 |
| 2 | 2.625 | 2.381 | 2.380 | 2.376 |
| 4 | 4.509 | 4.525, not kept | 4.014 | 4.030 |
| 8 | 8.275 | 8.274, not kept | 8.262, not kept | 7.270 |

- *A bound changes nothing for a pod within it.* The three bounds give the same time within 1 % and the same kept heap for every payload they keep.
- *A pod over the bound gets nothing.* Its scrape takes what it takes with the cache closed, 0.7 % more at most, and nothing is kept for it.
- *The saving grows with the pod.* An unchanged scrape takes 65 % less for one engine, 72 % for two, 79 % for four and 84 % for eight, and `request_end` 8 % to 12 % less. So what a bound takes away is largest for the pods that cost most to scrape.
- *The heap of a kept scrape* is 2.5 to 2.7 bytes for a byte of read lines, so a pod within a bound of 64, 128 or 256 KiB keeps at most about 0.17, 0.33 or 0.65 MB.
- *The bundle's first benchmark* sets the base beside the variant on upstream's sample: 1,607.2 µs against 561.5 µs at 1 CPU, 65.06 % less, with 12,294 against 2,382 allocations (`m1-compare.txt`). The variant is the round's code with the bound as a variable, and `pr4` had 64.80 % for the first commit.

**R4-O. The value of the bound.** The answer to the plan asks for "the smallest cap that preserves most of the CPU savings". Which cap that is depends on the pods a fleet has, and nothing here says what fleets run. Upstream's own measurement of the scrape's cost was of a pod with four engines (#3455; section 5.17).

| Option | Keeps, of the sample's payloads | For | Against |
|---|---|---|---|
| (a) 256 KiB, as built | One to eight engines; eight are 9 % under the bound | Every measured pod keeps its saving, and four engines have half the bound to spare | A pod can keep up to about 0.65 MB |
| (b) 128 KiB | One to four engines; four are 6 % under the bound | Half the most a pod can keep, 0.33 MB. The smallest of the three that keeps four engines | A pod of four engines is 6 % under it on this sample: a longer model name or a few more series put it over, and it then loses a saving of 79 % with nothing to show it. Eight engines lose theirs |
| (c) 64 KiB | One engine; two by 340 bytes | The least a pod can keep, 0.17 MB | Pods of two and more engines lose savings of 72 % to 84 % |

Recommendation: (a). A bound does not lower what an ordinary pod keeps: one engine keeps 94.7 KiB under each of the three. It only caps large pods, and those are the pods whose scrapes cost most and for which the reuse saves most. The reply gives both tables, and says that 128 KiB is the smallest of the three that keeps four engines, by 6 %, in case the maintainer weighs the 0.33 MB more. Chosen on 2026-12-24: (a). The round's commit `e87ba821` is therefore its final head, and the runs that remain take it as the head.

**The result for a single scrape, 2026-12-24** (R4-I and R4-G; `results/scrape/pr41/` and `results/scrape/pr42/`; `WORKLOG.md`, 2026-12-24). Two bundles on the same GCP n2-standard-8, one after the other, go1.22.6, ten rounds each: `pr41`, the base `09b0f620` against the round's head `e87ba821`, and `pr42`, the base against the simpler variant `f2bd73d6`. Each has its own base run; the two bases agree within 0.5 %.

A scrape at 1 CPU, in µs, with the change against the run's own base (`m1-compare.txt` and `m1-compare-BenchmarkPodMetricsScrapeChanging.txt` of each):

| Body | Base | Round's head, by family | Simpler variant, the whole text |
|---|---|---|---|
| `BenchmarkPodMetricsScrape`, unchanged | 1,641.3 | 569.8, −65.28 % | 513.9, −68.73 % |
| `unchanged` | 1,645.6 | 572.1, −65.23 % | 515.9, −68.62 % |
| `generating`, 3 of 26 families, 13.02 % of the read bytes | 1,658.4 | 729.3, −56.03 % | 1,687, +2.18 % |
| `request_end`, 15 families, 83.12 % | 1,646 | 1,519, −7.70 % | 1,676, +1.93 % |
| `all` | 1,646 | 1,706, +3.64 % | 1,681, +2.13 % |

(The base column is `pr41`'s; `pr42`'s base has 1,643.3, 1,643.7, 1,651, 1,644 and 1,646.)

- *The round's head against the first commit.* `pr4` had 64.80 % less time, 70.77 % fewer bytes and 80.58 % fewer allocations for an unchanged scrape; the round's head has 65.28 %, 71.21 % and 80.62 % (12,294 allocations against 2,383). The patterns are 65.23 %, 56.03 % and 7.70 % less and 3.64 % more, where they were 65.01 %, 55.13 %, 7.40 % and 4.66 %. The bytes of `all` are 9.97 % more, as before. So the round changes what a scrape costs by little, and nowhere for the worse.
- *The simpler variant saves a little more when nothing changed, and nothing otherwise.* An unchanged scrape takes 10 % less than at the round's head (513.9 µs against 569.8 µs), with 1,682 allocations against 2,383. As soon as one family changes it parses everything: 2 % slower than the base in each of the three patterns, with 9 % more bytes, where the round's head is 56 % faster while an engine generates.
- *The memory of a kept scrape,* `BenchmarkScrapeCacheMemory` at each head: 104,203 B of heap objects at the round's head (104,197 to 104,213) and 101,964 B for the simpler variant (101,960 to 101,967). The two keep about the same.
- *The profile at the round's head:* `parseFamilies` takes 34.64 % of the scrape's CPU, the filter's `apply` 24.77 % and the parser 5.35 % (`m1-e87ba821/cpu.focus.txt`), as at the first commit.

What decides between the two is how often a scrape finds nothing changed. In the capture of section 5.17, under load, 350 of 1,199 scrapes equal the one before as a whole. The loop of R4-H measures it at 50 ms and at 1 s.

**The result of R4-H, 2026-12-24** (`results/scrape/pr41/m2-scale-09b0f620/`; `WORKLOG.md`, 2026-12-24). The bundle `pr41` of the kind M2, made at `f91eba3`: the refresh loop at the base `09b0f620`, at the simpler variant `f2bd73d6` and at the round's head `e87ba821`, on the same GCP n2-standard-8, go1.22.6, from 15:49Z to 18:24Z. The test has two CPUs and `GOMAXPROCS` 2, and the fake engine has the other two. The workers and their queue are the defaults, 10 and 100. A case is a warm-up by R4-M (b) and a window of 15 s. There are 270 cases: three commits, two intervals, three workloads and three numbers of pods, five rounds of each. Every figure below is a median of five, from `table.md`.

At 50 ms, the shipped interval: the scrapes a second, their share of the target, and the test's CPU in cores.

| Workload | Pods | Base | Simpler variant | Round's head |
|---|---|---|---|---|
| idle | 100 | 1,188, 59.4 %, 1.99 | 2,002, 100.1 %, 1.12 | 2,001, 100.0 %, 1.23 |
| idle | 500 | 1,068, 10.7 %, 1.99 | 2,162, 21.6 %, 1.31 | 2,125, 21.3 %, 1.43 |
| idle | 1,000 | 997, 5.0 %, 2.00 | 2,144, 10.7 %, 1.38 | 2,090, 10.4 %, 1.49 |
| replay | 100 | 1,185, 59.2 %, 1.99 | 1,406, 70.3 %, 1.99 | 1,998, 99.9 %, 1.60 |
| replay | 500 | 1,067, 10.7 %, 2.00 | 1,109, 11.1 %, 2.00 | 1,560, 15.6 %, 1.94 |
| replay | 1,000 | 997, 5.0 %, 2.00 | 1,026, 5.1 %, 2.00 | 1,292, 6.5 %, 1.99 |
| completing | 100 | 1,191, 59.6 %, 1.98 | 1,161, 58.1 %, 1.99 | 1,355, 67.7 %, 1.99 |
| completing | 500 | 1,073, 10.7 %, 2.00 | 1,064, 10.6 %, 2.00 | 1,239, 12.4 %, 2.00 |
| completing | 1,000 | 1,005, 5.0 %, 2.00 | 1,008, 5.0 %, 2.00 | 1,166, 5.8 %, 2.00 |

The CPU of a scrape in µs, with its ratio to the base's in brackets:

| Interval | Workload | Pods | Base | Simpler variant | Round's head |
|---|---|---|---|---|---|
| 50 ms | idle | 100 | 1,670.9 | 560.0 (0.335) | 614.2 (0.368) |
| 50 ms | idle | 500 | 1,867.2 | 604.5 (0.324) | 672.7 (0.360) |
| 50 ms | idle | 1,000 | 2,003.2 | 644.6 (0.322) | 709.3 (0.354) |
| 50 ms | replay | 100 | 1,679.6 | 1,415.5 (0.843) | 799.0 (0.476) |
| 50 ms | replay | 500 | 1,870.0 | 1,800.7 (0.963) | 1,241.5 (0.664) |
| 50 ms | replay | 1,000 | 2,004.4 | 1,947.5 (0.972) | 1,532.9 (0.765) |
| 50 ms | completing | 100 | 1,665.1 | 1,714.7 (1.030) | 1,468.9 (0.882) |
| 50 ms | completing | 500 | 1,860.3 | 1,877.0 (1.009) | 1,611.2 (0.866) |
| 50 ms | completing | 1,000 | 1,988.6 | 1,982.7 (0.997) | 1,714.5 (0.862) |
| 1 s | idle | 100 | 1,671.8 | 570.5 (0.341) | 633.8 (0.379) |
| 1 s | idle | 500 | 1,867.3 | 646.2 (0.346) | 722.7 (0.387) |
| 1 s | idle | 1,000 | 2,004.8 | 726.1 (0.362) | 782.1 (0.390) |
| 1 s | replay | 100 | 1,690.6 | 1,710.4 (1.012) | 1,534.4 (0.908) |
| 1 s | replay | 500 | 1,866.5 | 1,869.9 (1.002) | 1,767.4 (0.947) |
| 1 s | replay | 1,000 | 2,107.1 | 2,045.4 (0.971) | 1,901.9 (0.903) |
| 1 s | completing | 100 | 1,653.6 | 1,718.8 (1.039) | 1,446.4 (0.875) |
| 1 s | completing | 500 | 1,830.7 | 1,896.8 (1.036) | 1,597.0 (0.872) |
| 1 s | completing | 1,000 | 2,067.1 | 2,047.8 (0.991) | 1,805.8 (0.874) |

The heap after a collection at 1 s, `HeapAlloc` and `HeapInuse`, in MB of 10^6 bytes:

| Workload | Pods | Base | Simpler variant | Round's head |
|---|---|---|---|---|
| idle | 100 | 30.7 and 47.7 | 36.5 and 59.2 | 36.7 and 60.5 |
| idle | 500 | 76.9 and 134.1 | 119.6 and 192.8 | 120.5 and 191.7 |
| idle | 1,000 | 137.6 and 239.7 | 223.1 and 343.5 | 224.7 and 355.1 |
| replay | 100 | 44.3 and 58.3 | 49.9 and 81.9 | 37.6 and 78.9 |
| replay | 500 | 77.4 and 133.0 | 120.8 and 222.9 | 121.5 and 223.0 |
| replay | 1,000 | 138.5 and 226.8 | 224.6 and 373.4 | 226.2 and 423.7 |
| completing | 100 | 32.9 and 49.4 | 43.6 and 76.2 | 36.7 and 75.1 |
| completing | 500 | 76.9 and 135.5 | 120.0 and 221.6 | 120.4 and 228.6 |
| completing | 1,000 | 137.2 and 218.8 | 223.6 and 377.1 | 224.6 and 405.6 |

- *Idle engines.* At 50 ms the variant and the head keep 100 pods at the target, with 1.12 and 1.23 cores, where the base reaches 59.4 % with both CPUs. A scrape takes 63 to 65 % less CPU at the head and 66 to 68 % less at the variant at 50 ms, and 61 to 62 % and 64 to 66 % less at 1 s. The head's scrape takes 8 to 12 % more CPU than the variant's.
- *The replayed load at 50 ms.* The head keeps 100 pods at the target, 99.9 %, with 1.60 cores; the variant reaches 70.3 % and the base 59.2 %, each with both CPUs. A scrape takes 52.4 % less CPU at the head and 15.7 % less at the variant. With 500 and 1,000 pods no commit keeps up: the head makes 46 % and 30 % more scrapes than the base, with 33.6 % and 23.5 % less CPU for each, and the variant 4 % and 3 % more. A pod's scrapes are then 0.3 s and 0.8 s apart at the head, and the saving falls with that distance.
- *The replayed load at 1 s.* A scrape takes 5 to 10 % less CPU at the head, and between 1.2 % more and 2.9 % less at the variant. R4-H's table of intervals names 1 s as the interval at which the reuse saves least.
- *A finished request before every scrape.* The head makes 14 to 16 % more scrapes than the base at 50 ms, and a scrape takes 12 to 14 % less CPU at both intervals. The variant's scrape takes between 3.9 % more and 0.9 % less CPU than the base's, with 7 % more bytes.
- *The bytes and the allocations of a scrape* follow the CPU. With 100 idle pods at 50 ms: 502,209 B and 11,614 allocations at the base, 118,289 B and 1,714 at the variant, 140,965 B and 2,395 at the head. Under the replayed load there: 503,187 B and 11,641, 426,453 B and 9,004, 193,431 B and 3,728.
- *The age of a record at 50 ms* follows the scrapes a second. Its median and 99th percentile with 100 idle pods: 42.5 and 110.4 ms at the base, 26.2 and 66.4 ms at the variant, 26.4 and 70.0 ms at the head. With 100 pods under the replayed load: 42.9 and 111.5 ms, 35.8 and 97.7 ms, 25.9 and 73.0 ms. With 1,000 pods under that load: 623 ms and 4.2 s, 601 ms and 4.1 s, 508 ms and 3.3 s.
- *The queue bounds the loop at 1 s with 500 and 1,000 pods,* as R4-M has it: every commit makes 113 to 116 scrapes a second there, 23 % and 11.3 to 11.5 % of the target, and a record's age is the queue's whatever the commit, with medians of 2.7 to 2.9 s and 99th percentiles of 15 to 21 s at 500 pods, and of 5.5 to 6.5 s and 31 to 41 s at 1,000. So these cells compare a scrape's CPU and allocations, and the heap. With 100 pods every commit keeps up at 1 s, and a record's median age is 0.5 s. At 50 ms the queue also bounds the variant and the head with 500 and 1,000 idle pods: 2,090 to 2,162 scrapes a second with 1.31 to 1.49 of the two CPUs in use.
- *The heap at 1 s.* With 500 and 1,000 pods `HeapAlloc` after a collection is 85 to 88 KB a pod above the base's, for every workload: 85.2 to 86.8 KB for the variant and 87.0 to 88.2 KB for the head, which is 224.7 MB against the base's 137.6 MB with 1,000 idle pods. `HeapInuse`, which counts whole spans, is 104 to 180 KB a pod above the base's for the variant and 115 to 197 KB for the head. With 100 pods the differences of `HeapAlloc` are within the rounds' spread. `BenchmarkScrapeCacheMemory` has 104,203 B for a kept scrape of upstream's sample with two families more than a worker reads ("Two sets of families" above); the loop keeps the worker's families of the capture's payload.
- *The heap at 50 ms* is read while the loop allocates at its full rate, and the reading holds what the workers allocated since the collection began, as the table's notes say: the base's own `HeapAlloc` with 1,000 pods is 266 to 270 MB, where it is 137 to 139 MB at 1 s. With 500 and 1,000 pods the head's is 63 to 133 KB a pod above the base's and the variant's 18 to 159 KB; `HeapInuse` is 107 to 241 KB and 64 to 234 KB a pod above it.
- *Reads that found no record.* 15 of the 270 records have some, all with 1,000 pods, and the most is 2,250 of a round's 150,000 reads, 1.5 %. Nine are at 50 ms after its warm-up of 5 s, with 2 to 584 reads. Six are at 1 s after the warm-up of 60 s, with 280 to 2,250 reads: three rounds of the base, one of the variant and two of the head, of 15 each. R4-M's estimate for that warm-up was fewer than one pod in a thousand without a scrape; 2,250 reads are at least 15 pods. The median of every case is 0 but one, which has 7. These rounds are counted as they are.
- *Nothing else ran:* no fetch failed, no slot was late and no tick of steal was read in any of the 270 records, and the test's CPUs carried at most 0.02 cores beside the test.
- *Checked a second time* (`runs/pr3818-4/verify-m2/`): a script that shares no code with the harness computed every cell of the table again from `raw.jsonl`, 1,026 cells and 684 ratios, and none differs. It also checked each record's commit, settings, warm-up and derived fields, and that the 270 cases ran in the stated order. With one value and one warm-up altered in a copy it reports both. No placed file holds a private string or an address.

*What it says for R4-G.* The simpler approach is the cheaper of the two for idle engines, where the head's scrape takes 8 to 12 % more CPU than its, and it keeps as much. Under the replayed load it saves 15.7 % of a scrape's CPU with 100 pods at 50 ms and under 4 % in every other loaded case, where the head saves 52.4 % and 5 to 34 %. With a finished request before every scrape it saves nothing, and the head 12 to 14 %.

**The cluster comparison at the round's head, 2026-12-24** (R4-I; `results/gateway-export/pr41/`; the session `runs/gwexport-7` of 2026-12-24, 18:54Z to 18:56Z, with no repeat; `WORKLOG.md`, 2026-12-24). By the protocol of section 5.20: base `09b0f620` against the round's head `e87ba821`, on the two one-engine pods of `cluster/vllm`, recreated for the session. The base's image is the one of the first comparison, built on 2026-12-23 at 16:50Z. The head's was built on 2026-12-24 at 18:50Z from `e87ba821` (`sha256:d7bcd931…`, `linux/arm64`, go1.22.12). Its gateway binary (sha256 `f0b63c88…`) has two function names that the binary of `f7cc36a8` lacks, `(*ScrapeCache).Close` and `(*ScrapeCache).HasKeptScrape` under `pkg/metrics`, which are the two the round adds, and it lacks none of that binary's (`runs/gwexport-7-log/image-names.log`).

- S0, before any request: valid. Each image's reduction has 470 lines in 11 families, 235 for each pod, every value 0, and no percentile line. The two are byte-identical.
- S1, after 20 requests that all returned 200, 11 served by one pod and 9 by the other: valid. Each image's reduction has 554 lines in 12 families, for each pod 241 histogram lines and 36 percentile lines, 503 of the values other than 0. The two are byte-identical.
- The head's gateway pod of S1 is the one of S0: its kept scrapes went from the first state's values through the requests to the second state's, and it exports what the base's new pod exports.
- *Checked a second time* (`runs/gwexport-7-log/recheck.py`): a script that shares no code with the harness makes each of the four reductions again from the session's pages, and each is the placed file line for line. The engine pods are the same two by UID in the four readings, with no restart, each reading's gateway pod ran the local image of its tag, and the times follow the steps. With one value altered in a copy of a placed file it reports the difference. No placed file holds a private string or an address.
- *Not reached by the comparison:* no engine pod is deleted while the head's gateway runs, so the session does not exercise the close of R4-B, and an engine's page here has 51 to 57 KB, far under the bound of R4-A. The round's tests cover both ("As built" above).
- The cluster stays installed from `1d3b1b00`, the gateway is back on the pinned commit's image after the session, and the node is stopped.

**R4-P. Which approach the pull request keeps.** R4-J foresaw this choice. The review asks for the simpler approach's numbers to "quantify the incremental benefit of family-level caching and justify its additional bookkeeping", and they are in ("The result for a single scrape" and "The result of R4-H" above). Each column is against the base:

| | Simpler approach, `f2bd73d6` | By family, the round's head `e87ba821` |
|---|---|---|
| Code outside the tests | +108 −8 | +232 −17 |
| Nothing changed: a single scrape's time, and a scrape's CPU in the loop with idle engines | 68.7 % less, and 64 to 68 % less | 65.3 % less, and 61 to 65 % less |
| While an engine generates, a single scrape, 3 of 26 families | 2.2 % more | 56.0 % less |
| The replayed load at 50 ms with 100 pods | 15.7 % less CPU for a scrape, the loop at 70.3 % of its target | 52.4 % less, the loop at 99.9 % |
| The replayed load at 50 ms with 500 and 1,000 pods | 3.7 % and 2.8 % less | 33.6 % and 23.5 % less |
| The replayed load at 1 s | 1.2 % more to 2.9 % less | 5 to 10 % less |
| A finished request before every scrape | 3.9 % more to 0.9 % less | 12 to 14 % less |
| Every family changed, a single scrape | 2.1 % more | 3.6 % more |
| Kept for a pod, the heap after a collection at 1 s | 85 to 87 KB | 87 to 88 KB |

| Option | For | Against |
|---|---|---|
| (a) The pull request stays by family. The reply gives both columns, says where the simpler approach is ahead, and offers the switch if the maintainer weighs the smaller change more | Under load the simpler approach saves next to nothing, and by family is the only one of the two that keeps 100 pods at the shipped interval under the replayed load. The numbers were asked for to judge the bookkeeping by, and that judgement is the maintainer's. The variant is built and tested, so the switch is a known change | He may take the offer. The variant is then the head, with its own cluster comparison and a second push |
| (b) As (a), without the offer | No second push for a switch | The reply would treat as settled a question that the review leaves to its numbers |
| (c) The pull request changes to the simpler approach | Less than half the code outside the tests, and a scrape of an idle engine takes 7 to 11 % less CPU than by family | It gives up 52 % under the replayed load for 16 %, and all of the saving with frequent completions. The saving it keeps is for a fleet that serves nothing |

Recommendation: (a). Chosen on 2026-12-25: (a). The pull request stays by family, with `e87ba821` as the round's head, and the reply offers the switch.

*What the reply and the text say:*

- The review's four points and the two follow-ups, each with what the round's commit does (R4-A to R4-E), and the bot's suggestion with its two figures (R4-F).
- The bound: both tables of "The result of R4-L", the value 256 KiB with its reason, and that 128 KiB is the smallest of the three that keeps four engines, by 6 % (R4-O).
- R4-K's case in one sentence.
- The loop's tables, with three things said plainly. At 1 s under load the head saves 5 to 10 % of a scrape's CPU. The default queue, and not the CPU, bounds every commit at 1 s with 500 and 1,000 pods, which corrects the plan's sentence (R4-M). A pod keeps 85 to 88 KB of heap after a collection, and 104 to 197 KB counted as spans in use.
- The memory figures side by side with their sets of families ("Two sets of families").
- The evidence at the new head: the single-scrape numbers of `pr41` in place of `pr4`'s, the cluster comparison of `pr41`, and that its session deletes no pod, so the close is shown by its two tests.

**The round's text and replies, drafted on 2026-12-25** (`runs/pr3818-4/review-round-1/pr-description-round1.md`, `reply-2.md` and `reply-bot.md`; `WORKLOG.md`, 2026-12-25). Not posted.

- *How they are made.* The prose is in two templates. A script puts every table and both blocks of `benchstat` into them from the placed files, so none is typed (`runs/pr3818-4/verify-round1/build-description.py`). A second script, which shares no code with the first, checks each number of the three texts against the file it comes from, 241 checks, and requires that no number of the prose is left without one (`check-description.py`). With one number altered in a copy, it fails; six were tried.
- *Checked again at the round's tree for the text.* The capture's 2,400 scrapes, each phase in its order through one kept scrape, by a test that is not in the patch, with the worker's list of metrics: every scrape returns what the parse without a cache returns, and the fetcher returns the same result with the cache as without. Idle, all 1,199 scrapes after the first reuse every family. Under load 350 do, 849 reuse some and none reuses nothing, with 84.6 % of the kept bytes reused (`runs/pr3818-4/verify-round1/capture/`). `make licensecheck` passes on the tree.
- *Outside the protocol of section 5.20,* from the pages of `runs/gwexport-7`: the other series with an engine pod's label are 28 in S0, with the same values under both images. In S1 the 30 that both pages have differ in the two pods' `realtime_running_requests_drain_rate_1m` only, which a gateway computes from the requests it tracks, and the head's page has 15 series more of the gateway's own request counters: its pod routed the requests (`runs/gwexport-7-log/other-series.log`).
- *Seen in the checks: how far two scrapes are apart.* In the capture's load phase, two scrapes 50 ms apart have 84.6 % of their kept bytes in unchanged families, and in 350 of the 1,199 pairs no family changed. At 100 ms it is 77.3 %, at 250 ms 56.6 %, at 500 ms 27.0 % and at 1 s 11.3 %, where every pair has a changed family (`lag.log`). This is what the loop's results of R4-H show as a saving that falls with the interval, and why the simpler approach saves nothing at 1 s.
- *Seen in the checks: R4-C on an engine that has served no request.* In the capture's idle phase none of the 1,199 unchanged scrapes keeps the kept scrape's object: each reuses every family and still builds and stores a new one. The engine had finished no request (`capture.json`), and its page declares two read families without a series, `http_requests_total` and `http_request_duration_seconds` (`sets.log`). R4-C has this case in its text: a read family without series is never kept, so the number of read families in the scrape differs from the number kept. Under load the 350 scrapes that find nothing changed all keep the object.

**R4-Q. A kept scrape that is built again although nothing changed.** What the last point costs, from the placed single-scrape results: the first commit, which builds a new kept scrape at every scrape, made 2,387 allocations with 141.6 KiB for an unchanged scrape (`pr4`), and the round's head makes 2,383 with 139.5 KiB (`pr41`). So such an engine pays 4 allocations and about 2 KiB a scrape more than one whose families all have series, and reuses every family all the same.

| Option | For | Against |
|---|---|---|
| (a) As built. The reply to the review's second P2 says that a response with a read family without series still builds a new kept scrape, names the two families of the idle capture, and asks whether the maintainer wants it handled | The round's commit, with everything measured at it, stays. The review asks to keep this point simple. What is lost is 4 allocations of 2,387 for an engine that serves nothing | The review's words, "when the cached family set and lines remain identical", cover this engine, and for it the point is not met |
| (b) The rule changed before the push, so that a read family without series does not count as a change | The point is met for every engine | A new commit: the single-scrape runs, the loop, the cluster comparison, the deliberate bugs and the fuzzing are of `e87ba821` and would all be made again, for about 2 KiB a scrape of an idle engine |
| (c) As (a), without the sentence in the reply | A shorter reply | A limit that the review's reader would find in the code, or in an engine's numbers, with nothing said about it |

Recommendation: (a). The drafts have it. Chosen on 2026-12-25: (a).

**The round's push, 2026-12-25** (`WORKLOG.md`, 2026-12-25). The pull request's branch was moved forward to `e87ba821`, one commit on `f7cc36a8`, and pushed without a forced update. Before the text was posted, the lengths of the loop's warm-ups were added to the description's draft, with their check; the other four points that the drafts leave unsaid stay unsaid (the warm-up apart: the scrapes a second and the cores at 1 s as a table, the plan's 0.75 MB against the measured 0.65 MB, that no payload of higher cardinality was measured, and the changed line of the random-text test).

Read through `gh api` at 15:06Z:

- The head is `e87ba821`, with three commits. The description is the draft byte for byte, 49,249 characters.
- The reply to the bot's comment was posted at 15:02Z and the reply to the review at 15:04Z, each the draft as it was, and a review was requested again at 15:04Z.
- On the new head five checks had passed, the lint and unit tests, the integration tests, the Helm installation smoke, the envoy contracts and the DCO check; one was skipped, and the installation's end-to-end tests were still running.
- #3818 has no new reference: the round's commit names no issue.

By upstream's rule nothing more is pushed until a reviewer responds, a fix of CI apart (`CONTRIBUTING.md:101` to `:103` at `a4c3e742`).

**The second review round, 2026-12-28.** Status: **chosen on 2026-12-28: R4-R (a), R4-S with 1,024 series, R4-T (a), R4-U (b), without an answer in the thread before the push, and R4-V (b). The round's code and tests are built and checked on an export of `e87ba821` ("As built" at the end of this part). They are the fork's commit `f686d698` since 2026-12-28, on a branch outside the pull request, with the benchmark file in a commit `8750863b` on it ("The round's commits" at the end of this part). The measurements on the rented machine ran on 2026-12-28 ("The result at the round's commit" at the end of this part); the cluster comparison at `f686d698` ran on 2026-12-28 and passed ("The cluster comparison at the round's commit" at the end of this part). The round's measurements are complete. Its text and its reply are drafted and checked ("The round's text and reply" at the end of this part). The round was pushed on 2026-12-28, with its text and its reply ("The second round's push" at the end of this part). The reviewer approved the pull request at `f686d698` on 2026-12-28 at 22:29Z ("The approval" at the end of this part). It was merged on 2026-12-28 at 23:53Z as `d0218f20` ("The merge" at the end of this section).** When the review came, the pull request was #3993 at the head `e87ba821`, the head of the first round. Every check of its CI passed, the installation's end-to-end tests last, on 2026-12-25 at 15:19Z.

*What the review says* (`runs/pr3818-4/review-round-2/reviews.md`; read through `gh api` on 2026-12-28 at 13:36Z). The maintainer answered the round in two comments on 2026-12-28, at 08:33Z and 08:35Z. He submitted no new review: the one of 2026-12-23 that asks for changes stands, and the review requested on 2026-12-25 is still requested.

- He takes the loaded replay as the case for keeping the reuse by family, which closes R4-P: the switch to the simpler approach that the reply offered is not asked for. The tests of the two packages, race checks of his choice and the four changing-scrape benchmarks passed for him locally.
- A first point, which he ranks P1. The bound counts the bytes of the lines, and the parse that is kept beside them can take much more heap than the description's bodies of several engines suggest. He measured the live heap after a collection over 16 caches, through `FetchAllTypedMetricsWithCache`, on bodies of `http_requests_total` series with three labels, each series with a handler of its own:

  | Bytes of the body | Series | Heap a pod keeps |
  |---|---|---|
  | 65,515 | 937 | 584 KB |
  | 131,056 | 1,861 | 1.17 MB |
  | 262,122 | 3,707 | 2.33 MB |
  | 263,116 | 3,721 | about none: over the bound |

  The published total was right in the four cases. With 1,000 pods of the third body the kept scrapes alone are about 2.33 GB a gateway. He asks whether a second limit can be added, on the number of series, or a budget on an estimate of the parsed memory. The regression test he sketches starts with a cache that holds a scrape; a scrape of high cardinality that is under the bound on the lines must then still publish the right total and release what was kept.
- A second point, which he ranks P2 and calls non-blocking: R4-Q's case. If it stays simple, the kept scrape should stay when the parsed families that have samples are unchanged, with the declarations without samples still validated. His second comment measures it at `e87ba821`, by 100 repeats of one input through `parseFamilies` on a warm cache: for one gauge the kept scrape is replaced 0 times of 100, at 19 allocations a scrape; for the same gauge with a `TYPE` line for each of the two HTTP families, 100 times of 100, at 51. He adds that the allocations include the parse of the two declarations, and that the identity of the kept scrape is the more direct check.

*What was read for it.* AIBrix at `e87ba821` with `git show`; upstream through `gh api`.

- *The bound.* `parseReusing` adds up the bytes of the read families' blocks and compares the sum with `maxKeptScrapeLines` before it parses (`pkg/metrics/family_filter.go:124` to `:137`). A kept family holds its lines and its parse (`:67` to `:72`), and nothing counts what the parse holds.
- *The review's family is one the gateway reads.* The worker asks the fetcher for the store's list of names (`pkg/cache/cache_metrics.go:415`, `:419`, `:880` to `:889`), and `http_requests_total` is the vLLM family behind one of them (`pkg/metrics/metrics.go:277`).
- *R4-Q's case in the code.* `changed` is set when the scrape has another number of read families than the kept scrape (`family_filter.go:151`), and a family whose parse has no series is not kept (`:195` to `:198`): the text parser removes a family without series from its result (`expfmt/text_parse.go:107` to `:112` in prometheus/common v0.55.0, the version of `go.mod:31`). So a body that declares a read family without series has one family more than its kept scrape at every scrape.
- *What the first round left out.* The description's 2.5 to 2.7 bytes of heap for a byte of lines are of the sample written for one to eight engines, and "The round's push" above records that no payload of higher cardinality was measured. The review's bodies are such a payload.
- *Upstream's main* is `4a68531a`, 20 commits past `a4c3e742`. They change 18 files under `pkg/metrics` and `pkg/cache`, and one of the pull request's nine: `pkg/cache/informers.go`, where #4010 registers and unregisters a pod's key in the handlers and in `addPodLocked` and puts a comment above `deletePodLocked`. The function's body, which holds the pull request's three lines, is unchanged (`:657` to `:686` at `4a68531a`), and GitHub reports the pull request as mergeable. `Makefile`, `go.mod`, `go.sum`, `.golangci.yml` and the files under `.github` are not among the changed files. Not checked: the pull request's tests on a merge with `4a68531a`; upstream's CI runs on that merge at the next push.
- *Upstream's rules* are the blobs of 2026-12-25: `CONTRIBUTING.md` `b6691ba5`, `AGENTS.md` `67b7e563`, `CLAUDE.md` `0a50dc06` and the pull-request template `83f61ab5`. #3818 is open and accepted, with no new comment and no new reference.

*A laptop probe, which is no result* (`runs/pr3818-4/review-round-2/probe/`: three test files that are in no patch and have not been reviewed, on a scratch export of `e87ba821`, go1.22.6, `darwin/arm64`). It scrapes a body through `FetchAllTypedMetricsWithCache` with the 46 names the worker asks for, reads what the kept scrape holds, and measures the heap that a cache retains over 16 caches by the method of `BenchmarkScrapeCacheMemory`.

| Body | Read lines, bytes | Series | Label pairs | Buckets | Heap a cache keeps | Heap for a byte of lines |
|---|---|---|---|---|---|---|
| The sample, 1 engine | 36,190 | 34 | 94 | 255 | 97.7 KB | 2.7 |
| The sample, 8 engines | 235,678 | 202 | 591 | 1,774 | 588.9 KB | 2.5 |
| The review's, 937 series | 65,515 | 937 | 2,811 | 0 | 584.1 KB | 8.9 |
| The review's, 1,861 series | 131,056 | 1,861 | 5,583 | 0 | 1,169.5 KB | 8.9 |
| The review's, 3,707 series | 262,122 | 3,707 | 11,121 | 0 | 2,333.8 KB | 8.9 |
| The review's, 3,721 series | 263,116 | not kept | | | none | |
| 1,000 series with 1 label | 43,925 | 1,000 | 1,000 | 0 | 369.9 KB | 8.4 |
| 1,000 series with 3 labels | 59,925 | 1,000 | 3,000 | 0 | 609.6 KB | 10.2 |
| 1,000 series with 6 labels | 83,925 | 1,000 | 6,000 | 0 | 963.0 KB | 11.5 |
| 1,000 series with 12 labels | 135,925 | 1,000 | 12,000 | 0 | 1,684.1 KB | 12.4 |
| A histogram, 200 series of 10 buckets | 163,330 | 200 | 200 | 2,000 | 514.0 KB | 3.1 |
| A histogram, 1,000 series of 2 buckets | 260,610 | 1,000 | 1,000 | 2,000 | 1,063.0 KB | 4.1 |

- The review's four figures come out as given. The bodies of several engines are those of the tests' `withEngines`, which also changes each value, so the eight engines have 1.5 % fewer bytes of read lines than the description's 233.6 KiB.
- A series with one label keeps about 0.37 KB, its line included, and each further label about 0.12 KB. A histogram's bucket keeps about 0.12 KB beside its line.
- The largest body that the bound was chosen to keep (R4-O), eight engines, keeps 0.59 MB with 202 series. The review's 937 series keep as much, 0.58 MB.
- The second point comes out as given too: 0 of 100 and 100 of 100 replacements, at 18 and 50 allocations a scrape here.

**R4-R. A second limit on what a kept scrape holds.** The bound on the lines stays as it is in each option but (c).

| Option | For | Against |
|---|---|---|
| (a) A limit on the number of series of a kept scrape, counted on the parse when the next kept scrape is built. Over it the scrape's result is returned as parsed, nothing is kept and what was kept is released, as over the bound on the lines | The review's first suggestion and the unit of its table. One constant and a sum over the read families. A reader of a metrics page can count series | It is known only after the parse. A pod over it therefore copies its read lines at every scrape and drops them, the cost of the pattern `all` (3.64 % of a scrape for the sample), where a scrape over the bound on the lines costs 0.7 % at most. And the heap of a series grows with its labels: a series with 12 labels keeps 2.8 times what one with 3 keeps |
| (b) A budget on an estimate of the kept heap: for each kept family the bytes of its lines and the numbers of its series, label pairs and buckets, each times a constant | The review's second suggestion. It bounds the heap whatever makes a body large: series, labels or buckets | Constants that are measurements of one version of the library on one platform, and a sum that nobody can read off a metrics page. About twice the code of (a), and a walk over the series of every family that changed. The same cost as (a) for a pod over it |
| (c) A lower bound on the lines and no second limit | One constant | A body of short lines keeps 8 to 12 times its bytes at any bound, and a lower bound takes the reuse from pods of several engines (R4-O). Not what the review asks |
| (d) As built, with the reason given | Nothing to build | The review ranks the point first and has measured it |

Recommendation: (a). It is the smaller of the review's two suggestions, and with the value of R4-S it holds the review's bodies to what a pod of eight engines keeps. What it leaves open, series with many labels, is said in the answer with its figure, so that the reviewer can ask for (b) instead before anything is pushed. Chosen on 2026-12-28: (a). With R4-U (b) no answer goes out before the push, so it is the round's reply that says what the limit leaves open.

**R4-S. The value of the limit,** for R4-R (a). By the probe a pod of one engine has 34 series and one of eight 202.

| Value | The review's bodies | The most that series of the review's kind keep | A pod of eight engines |
|---|---|---|---|
| 512 | None is kept | 0.32 MB | 2.5 times under the limit |
| 1,024 | The 937 series are kept, with 0.58 MB; the 1,861 and the 3,707 are not | 0.64 MB | 5 times under it |
| 2,048 | The 937 and the 1,861 are kept, with up to 1.17 MB | 1.28 MB | 10 times under it |

Recommendation: 1,024. Chosen on 2026-12-28: 1,024. The review's kind of body then keeps at most what the largest pod of several engines keeps under the bound on the lines, about 0.6 MB, and no pod of the sample's kind comes near the limit. At 12 labels a series the most is 1.7 MB. It is a constant in `family_filter.go` beside `maxKeptScrapeLines`.

**R4-T. The kept scrape of an engine without requests,** the review's second point. R4-Q (a) left it as built, because changing it then meant every run of the round again before its push. A new commit follows from R4-R now.

| Option | For | Against |
|---|---|---|
| (a) As the review describes it. The kept scrape stays when every read family that has series is unchanged and the kept scrape holds no other family. A read family that is declared without series is parsed at every scrape, as today, and is not kept | What is asked, with the check that is asked: the table of sequences already requires the identity of the kept scrape after an unchanged step. By reading, about ten lines of `parseReusing` | The lines of the declarations are still copied at each scrape |
| (b) The declarations are kept too, without a parse, and their lines skipped like those of any unchanged family | Saves the parse of the declarations as well | The review wants them validated at each scrape. A kept family without a parse is a new state for the tests and the fuzz target |
| (c) As built, and said again in the answer | Nothing to build. The point is called non-blocking | A request of the reviewer is left out although the code changes anyway |

Recommendation: (a). Chosen on 2026-12-28: (a).

**R4-U. The answer in the thread.** Both points are put as questions, and the first leaves a choice between two limits. Upstream has a reviewer's question answered in the thread before code changes in response to it (`CONTRIBUTING.md:99`, `AGENTS.md:80` and `CLAUDE.md:11` at `4a68531a`).

| Option | For | Against |
|---|---|---|
| (a) A short answer first: the limit of R4-R with its value and what it leaves open, and that the second point is taken. The build starts when it is posted. The push follows when the build, its checks and R4-V are done, unless the reviewer answers otherwise before | The rule. As in the first round (R4-J), where the answer to the plan changed the plan before the push | One more comment in the thread |
| (b) No answer before the push; the round's reply says what was done | One comment less | Against the rule's letter, and if the reviewer wanted the estimate, the round's one push is spent |

Recommendation: (a). Chosen on 2026-12-28: (b). Both points are taken as what the review asks for: the first names the limit of R4-R (a) as one of the two it would take, and the second describes its change. The round's reply, posted with the push, says which limit was built, its value and what it leaves open.

**R4-V. The evidence at the new head.** The round changes the gateway's code again, so the description's evidence is of the commit before, as in the first round (R4-I).

| Option | For | Against |
|---|---|---|
| (a) Everything of the first round again at the new head: the single scrape and the loop of R4-H on a rented machine, and the cluster comparison | Every figure of the description is of the head | The loop took 2 h 35 min of the machine, and its pods reach neither limit. For its idle workload R4-T (a) changes about 4 allocations of 2,387 a scrape (R4-Q) |
| (b) The single scrape and the cluster comparison at the new head. The loop's figures stay those of `e87ba821`, and the text says so and says what the new commit changes for them | The cluster comparison is what upstream requires of a change to runtime behaviour, at the tested commit (`AGENTS.md:43` to `:45`, `:66` at `4a68531a`). The single scrape is the description's first table and one short run | The loop's figures are of the commit before |
| (c) The cluster comparison only | The least | The description's first table is of the commit before too |

Recommendation: (b). With each option the build adds what the two points need: the regression test the review sketches, the identity of the kept scrape for a body with declarations without series, what a scrape of a pod over the new limit costs against a closed cache, and the memory benchmark on a body of the review's kind. Each run starts on its own go-ahead. Chosen on 2026-12-28: (b). The last two of that list are one benchmark file beside the patch and not in the pull request, as the benchmark of the bounds was (R4-L), so that the pull request's diff holds only what the review asks for.

*As built on 2026-12-28,* on an export of `e87ba821` (`WORKLOG.md`, 2026-12-28; the build's reports `runs/pr3818-4/report-9.md` and `report-9b.md`). The patch is `runs/pr3818-4/pr4-round2.patch`, sha256 `173402f8…`, 393 lines: `pkg/metrics/family_filter.go` +33 −9 and `pkg/metrics/family_reuse_test.go` +230 −9. No file of `pkg/cache` changes and no exported name. With it the pull request is +1,829 −17 over its nine files. Not a commit yet.

- *The limit on the series* (R4-R (a), R4-S). `maxKeptScrapeSeries = 1024` stands beside `maxKeptScrapeLines`. After the parse, where the next kept scrape would be built, `parseReusing` adds up the series of the families it would keep, by the length of each family's list of series, so a histogram with its buckets is one. A family that starts with a sample, one that is not read and one without series count nothing. Over the limit the function returns the result, complete with the families that are unchanged from the kept scrape, and releases what was kept by the compare-and-swap against the kept scrape it loaded, so a closed cache stays closed. 1,024 series are kept and 1,025 are not. The bound on the lines is checked before the parse, as before.
- *The kept scrape of an engine without requests* (R4-T (a)). Whether the scrape differs from the kept one is decided after the parse: it does when a kept family is gone or has other lines, or when another read family has series in the parse. If it does not, nothing is built and nothing is stored. A read family declared without series is never unchanged, so its lines reach the parser at every scrape. On a cache that holds nothing, a scrape with only such declarations leaves the pointer nil, where `e87ba821` stored an empty kept scrape.
- *The total of the review's test.* For `http_requests_total` the fetcher publishes the sum of its series' values (`pkg/metrics/metrics.go:270` to `:280`, `pkg/metrics/engine_fetcher.go:583`, `:584`, `:722` to `:745` at `e87ba821`).
- *New tests.* `TestParseFamiliesWithCacheOverTheSeriesLimit`: one cache through eight steps, with 1,024 series kept and reused, 1,025 not kept and the kept scrape released, the mixed case in which two families are unchanged and a third grows over the limit, and a cache closed during a scrape over the limit. `TestParseFamiliesWithCacheOfAnIdleEngine`: a gauge beside `TYPE` lines of two read families without series, 100 scrapes, the kept scrape the same object after each. `TestFetchAllTypedMetricsWithCacheOverTheSeriesLimit`, the review's sketch: the sample is kept; then 1,861 series in 131,056 bytes give the result of the fetch without a cache, the published total 1,861 and a cache that holds nothing; then the sample is kept again. The table of sequences has one row changed, a body with a declaration without series now keeps the same object, and two rows added. Every new test compares with the parse or the fetch without a cache, and none counts allocations.
- *Two existing tests changed, because the round's code changes what they met* (`runs/pr3818-4/stop-9.md`). `TestParseFamiliesWithCacheOverTheBound` had a body at the bound of 13,795 series, which the new limit no longer keeps. Its steps and expectations stay; the two bodies get a long label, so that each has 929 series, and a requirement says so. The two deliberate bugs of the bound's edge still fail this test and no other. `TestParseFamiliesWithCacheOnRandomText` has a floor on repeated texts and counted only repeats on a kept scrape that is not nil: 275 at `e87ba821` and 109 on the round's code, under the floor of 240, because a cache that holds nothing no longer stores an empty kept scrape. Now every repeat of the last parsed text with the same read set must leave the kept scrape the object it was, nil included, and counts: 558, of which 75 on a kept scrape with a family. The floor stays, and those 75 get a floor of their own, `steps/100`, which is 48.
- *A benchmark file beside the patch,* not in the pull request (`runs/pr3818-4/pr4-series-bench.patch`, sha256 `9ae7bad4…`, one new file of 147 lines). `BenchmarkScrapeCacheMemoryOfSeries` measures the heap a cache keeps for 937, 1,024 and 1,025 series of three labels and for 1,024 series of 12 and of 21 labels. `BenchmarkScrapeOverTheSeriesLimit` times a scrape of 1,861 series with a cache, with a closed cache and without one.
- *The build's checks,* on the final files: `gofmt`, `go vet` and the build are clean; 36 package results pass plain and 36 under `-race`; the six new and changed tests pass 30 times plain and 10 times under `-race`; ten minutes of fuzzing from an empty corpus, 6,918,192 executions, find no failing input, after 8,298,764 on the files before the last four small edits; `golangci-lint` v2.13.1 reports no issue and the licence check passes; `go doc -all` of the two packages prints what it printed at `e87ba821`.
- *Deliberate bugs:* 53, the 37 of the first round anchored again in the new code and 16 new ones, each run twice. 52 fail a test in both runs. "An unchanged family parsed again and not blanked" fails none, as in the first round: its results are right, and only its cost shows it. The first round's other one, an empty kept scrape stored at a first scrape, now fails the table's new row; a scrape with no read family at all, on a cache that holds nothing, is still in no test that requires the pointer to stay nil. The runner ran before the last four small edits, which reword three comments and add the one floor.

*Checked a second time, apart from the build's own checks* (`runs/pr3818-4/verify-9b/`). The final patch applied to a new export of `e87ba821` gives the built tree, and `family_filter.go` is the file that the earlier checks ran on (`fd9bc4d5…`). On the final tree 36 package results pass plain, and those of `pkg/metrics` and `pkg/cache` under `-race`; on the patch before the last four edits all 36 passed under `-race`. Thirteen deliberate bugs written apart from the build's each fail a test. Two minutes of fuzzing from an empty corpus, 1,299,828 executions, find nothing.

*The probe on the round's code,* a laptop probe and no result (`runs/pr3818-4/verify-9b/probe-after.log`, `probe-worst.log`). The review's 937 series are kept with 584.1 KB, and its 1,861 and 3,707 series are not kept. The sample's rows are as at `e87ba821`. The idle body replaces the kept scrape 0 times of 100, at 47 allocations a scrape where it was 50.

*What the limit leaves open, in figures.* By the same probe 1,024 series of three labels keep 0.64 MB, 1,024 series of 12 labels 1.73 MB, and 1,024 series of 21 labels 2.90 MB in 231,373 bytes of lines, which is under the bound on the lines; 22 labels fit too, with 3.01 MB. So under the two limits a pod can still keep more than 3 MB, which is more than the review's 2.33 MB, if its series carry over twenty labels each. R4-S's sentence on 12 labels gave the figure for 12 labels and not the most. In the sample the read families have 94 label pairs for 34 series. The round's reply states this with the benchmark's figures.

*The round's commits, 2026-12-28* (`WORKLOG.md`, 2026-12-28). Two commits in the fork, each with one sign-off and no issue number, made at 20:05Z and 20:06Z and pushed to branches of the fork outside the pull request:

- `f686d698a3674a5a64b3fdb7ce179628bc3de130` on `e87ba821`, "[Misc] Limit the series of a pod's kept scrape": the two files of `pr4-round2.patch`, +263 −18. Its tree is `73005de2…`, the tree the patch gave on a new export of `e87ba821` in a repository of its own.
- `8750863bc1b4a45fcc046a8d09c972ef3b8e852b` on it, "[Misc] Experiment: benchmarks of the limit on a kept scrape's series": the benchmark file of `pr4-series-bench.patch`, 147 lines. Its tree is `b7a0acd0…`, the tree of that rehearsal too. It is for measuring and stays out of the pull request.

The pull request's branch is at `e87ba821`, in the clone and in the fork. It gets `f686d698` in the round's one push, after R4-V.

*On a merge with upstream's main* (`runs/pr3818-4/verify-9b/merge-main/`). Upstream's main `4a68531a` was fetched into the clone. In a repository of its own, made from exports of the base `09b0f620`, of `4a68531a` and of `f686d698`, each with the tree of its commit, the merge of the two onto their base has no conflict: git merges `pkg/cache/informers.go` itself, and the result differs from `4a68531a` in the pull request's nine files, +1,829 −17. On the merged tree `go vet` of the two packages is clean, the 36 package results pass plain, and those of `pkg/metrics` and `pkg/cache` pass under `-race` with no data race.

**The result at the round's commit, 2026-12-28** (R4-V (b); `results/scrape/pr44/`, `pr45/` and `pr46/`; `WORKLOG.md`, 2026-12-28). Three bundles made at `436f2e2`, one after the other on the same GCP n2-standard-8 with four CPUs online, one thread a core, go1.22.6, ten rounds each: `pr44`, the base `09b0f620` against the round's commit `f686d698`, from 20:18Z to 20:27Z; `pr45` and `pr46`, the base against `8750863b`, the commit with the benchmark file, from 20:30Z to 20:37Z and from 20:38Z to 20:44Z. The tooling takes one benchmark at the head only for a bundle, so each of the file's two benchmarks has a bundle of its own.

A scrape at 1 CPU, in µs, with the change against the run's own base (`pr44`: `m1-compare.txt` and `m1-compare-BenchmarkPodMetricsScrapeChanging.txt`); the last column is `pr41`, the first round's head against its own base:

| Body | Base | The round's commit `f686d698` | `e87ba821` in `pr41` |
|---|---|---|---|
| `BenchmarkPodMetricsScrape`, unchanged | 1,648.9 | 574.8, −65.14 % | 569.8, −65.28 % |
| `unchanged` | 1,655.7 | 571.4, −65.49 % | 572.1, −65.23 % |
| `generating`, 13.02 % of the read bytes | 1,660.9 | 736.9, −55.64 % | 729.3, −56.03 % |
| `request_end`, 83.12 % | 1,654 | 1,531, −7.44 % | 1,519, −7.70 % |
| `all` | 1,654 | 1,723, +4.17 % | 1,706, +3.64 % |

- *The round's commit costs a scrape what the first round's head did.* The four patterns move by 0.3 to 0.5 points of a percent, in both directions, which is the spread between two runs: `all` was 4.66 % slower at the first commit, 3.64 % at `e87ba821` and is 4.17 % now. An unchanged scrape makes 2,383 allocations against the base's 12,294, as before, with 71.21 % fewer bytes; `generating` has 60.40 % fewer bytes and `request_end` 2.71 % fewer, and `all` 9.98 % more.
- *The two other bundles* have the same comparison of the unchanged sample at `8750863b`, whose code is that of `f686d698`: 65.18 % and 65.31 % less time.
- *The heap of a kept scrape for the sample,* `BenchmarkScrapeCacheMemory` at `f686d698`: 104,207 B (104,200 to 104,212), where `e87ba821` had 104,203 B.
- *The profile at `f686d698`:* `parseFamilies` takes 34.18 % of the scrape's CPU, the filter's `apply` 24.14 % and the parser 5.08 % (`pr44/m1-f686d698/cpu.focus.txt`), as at `e87ba821`.

The heap that a cache keeps at the limit, `BenchmarkScrapeCacheMemoryOfSeries` at `8750863b` (`pr45/m1-table.md`; medians of ten, with the lowest and the highest):

| Body | Live heap a cache keeps | Heap spans |
|---|---|---|
| 937 series of three labels, the review's first body | 582,662 B (582,647 to 582,670) | 695,563 B |
| 1,024 series of three labels | 642,468 B (642,468 to 642,469) | 773,837 B |
| 1,025 series of three labels | none: −1,467 B (−1,474 to −1,458) | −2,171 B |
| 1,024 series of 12 labels | 1,722,187 B (the same in the ten) | 1,929,913 B |
| 1,024 series of 21 labels | 2,901,074 B (2,901,005 to 2,901,095) | 3,140,772 B |

- The review measured 584 KB for its 937 series; the benchmark has 583 KB.
- *At the limit a pod keeps 0.64 MB* of series of the review's kind, and one series more keeps nothing.
- *What the limit leaves open is measured too:* 1.72 MB for 1,024 series of 12 labels and 2.90 MB for 1,024 series of 21 labels, as the laptop probe had them.

A scrape of a body over the limit, 1,861 series in 131,056 bytes, at 1 CPU (`pr46/m1-table.md`; medians of ten):

| Cache | µs a scrape | Bytes a scrape | Allocations |
|---|---|---|---|
| A cache | 4,611.6 (4,570.6 to 4,653.5) | 1,753,563 | 60,018.5 |
| A closed cache | 4,543.1 (4,514.5 to 4,616.0) | 1,622,420 | 60,016 |
| No cache | 4,538.3 (4,498.6 to 4,612.3) | 1,622,404 | 60,015 |

- *A pod over the limit pays 1.6 % of a scrape's time and 8.1 % of its bytes* for the copies of its read lines that are then dropped: 1.61 % more time than without a cache and 1.51 % more than with a closed cache. The ranges of the ten overlap; in 91 of the 100 pairs of results the scrape with the cache is the slower one. R4-R (a) had put this cost at that of the pattern `all`, 3.64 % for the sample.
- A closed cache costs what no cache costs, 0.10 % apart.

*Checked.* The import's checks passed for each archive. Apart from the harness, every cell of the three tables and benchstat's changes were recomputed from the raw files (`runs/pr3818-4/verify-round2/recheck_m1.py`): 86, 54 and 46 cells and counts, none different, and one altered value in a copy of each is reported. Each table comes out byte for byte from `harness.scrapebench pr-table` on a copy without it. No round of the three has a steal tick or an apt or dpkg process, and each run waited for an idle machine. No placed file holds a private string, an address or a path of the laptop.

**The cluster comparison at the round's commit, 2026-12-28** (R4-V (b); `results/gateway-export/pr44/`; the session `runs/gwexport-8` of 2026-12-28, 21:22Z to 21:23Z, with no repeat; `WORKLOG.md`, 2026-12-28). By the protocol of section 5.20: base `09b0f620` against the round's commit `f686d698`, on the two one-engine pods of `cluster/vllm`, recreated for the session. The base's image is the one of the earlier comparisons, built on 2026-12-23 at 16:50Z. The head's was built on 2026-12-28 at 21:19Z with the clone at `f686d698` and no tracked change (`sha256:7dc87145…`, `linux/arm64`). Its gateway binary (sha256 `082d6de4…`) is another than the one of `e87ba821` (`f0b63c88…`) and has the same function names under the module, 167 of them under `pkg/metrics`: the round adds no function.

- S0, before any request: valid. Each image's reduction has 470 lines in 11 families, 235 for each pod, every value 0, and no percentile line. The two are byte-identical.
- S1, after 20 requests that all returned 200, 11 served by one pod and 9 by the other: valid. Each image's reduction has 554 lines in 12 families, for each pod 241 histogram lines and 36 percentile lines, 502 of the values other than 0. The two are byte-identical.
- The head's gateway pod of S1 is the one of S0, so its kept scrapes went through the requests.
- *The idle path ran on real pages.* In S0 each engine's page declares `http_requests_total` and `http_request_duration_seconds` without a sample, which is the case of R4-T; in S1 each has samples. So the head's gateway scraped pages with declarations without series before the requests and exports what the base's does.
- *Checked a second time* (`runs/gwexport-8-log/recheck.py`, the script of the first round with the head's tag): each of the four reductions made again from the session's pages is the placed file line for line; the engine pods are the same two in the four readings, with no restart; each reading's gateway pod ran the local image of its tag; the times follow the steps. With one value altered in a copy of a placed file it reports the difference. The table made again from the session differs in the line that names `--out` only. No placed file holds a private string or an address.
- *Outside the protocol* (`runs/gwexport-8-log/other-series.log`): the other series that name an engine pod are equal in S0, 28 of them; in S1 the 30 that both have differ in the two pods' `realtime_running_requests_drain_rate_1m` only, and the head's gateway, which served the requests, has 15 series more of `gateway_*` counters. As in the first round.
- *Not reached by the comparison:* an engine's page here has 51 to 57 KB and a few dozen series, far under both limits, and no engine pod is deleted. The round's tests cover the limits.
- Every command of the session exited with 0. The gateway is back on the pinned commit's image, and the node, started at 21:20Z, was stopped at 21:24Z.

**The round's text and reply, drafted on 2026-12-28** (`runs/pr3818-4/review-round-2/pr-description-round2.md` and `reply-3.md`; `WORKLOG.md`, 2026-12-28). Not posted.

- *The description* is the first round's with what the second changes, 60,116 characters: the figures at the head from `pr44`, a new section on the limit on the series from `pr45` and `pr46`, the cluster comparison of `pr44`, the tests and the 53 deliberate bugs. Three sections are marked as measured at `e87ba821` and not repeated: the bound on the lines, the simpler approach, and the loop at 100, 500 and 1,000 pods.
- *The reply* answers both points. It says which limit was built, what it leaves open with the two figures (1.72 MB at 12 labels a series and 2.90 MB at 21), what a pod over the limit pays, which two existing tests changed and why, what was measured again and what was not, and it offers the estimate if bodies with many labels are to be bounded too.
- *How they are made and checked.* Every table and both benchstat blocks are built from the placed files (`runs/pr3818-4/verify-round2/build-description.py`). A checker that shares no code with the builder sets 253 points of the two texts against the files they come from, the fork's commits and the session's logs, and requires that no number of either text's prose is left unchecked (`check-description.py`, made from the first round's by `make-checker.py`). 24 numbers altered one at a time each fail it. No private string is in either text, and every table renders.

*What the drafting found.*

- *The loop's pages declare no family without series.* Its `idle` workload serves one response of the capture's load phase, and neither that page nor any of the 1,200 replayed responses declares a family without a sample line; the most sample lines in one is 450 (`runs/pr3818-4/verify-round2/capture/pages.log`). R4-V's table put about 4 allocations a scrape on the idle workload for R4-T (a). That does not hold: the round's commit changes nothing that the loop measures, and the description says so.
- *The first round's offer of 128 KiB is dropped.* Its description said that 128 KiB is a change of one line, with the tests passing at 64 and at 128 KiB. With the round's two new tests that is no longer so: their bodies are sized for 256 KiB, the fetch test's being the review's 131,056 bytes, and their own size requirements fail with a smaller bound (`verify-round2/bound-64-128.log`). The sentence is gone from the description, and the reply says so.
- *The capture's replay at the round's tree,* a laptop probe (`verify-round2/capture/probe.log`): of the 1,199 idle scrapes after the first, each leaves the kept scrape the object it was, where none did at `e87ba821`; under load 350 of the 1,199 do, as before.
- `make licensecheck` passes on the round's tree.

**The second round's push, 2026-12-28** (`WORKLOG.md`, 2026-12-28). The pull request's branch was moved forward to `f686d698`, one commit on `e87ba821`, and pushed without a forced update at about 22:11Z.

Read through `gh api` at 22:15Z:

- The head is `f686d698`, with four commits, +1,829 −17 over nine files. The description is the draft byte for byte once the line ends are set alike, 60,116 characters.
- The reply was posted at 22:14Z. It is the draft with a mention of the reviewer put before its first word.
- A review is still requested from the reviewer, as it has been since 2026-12-25.
- On the new head the DCO check and the envoy contracts had passed and one check was skipped; the lint and unit tests, the integration tests, the Helm installation smoke and the installation's end-to-end tests were still running.
- #3818 has no new comment and no new reference: the round's commit names no issue.

Read before the push: upstream's main was `f4fdc06e`, seven commits past `4a68531a`, none of which changes a file under `pkg/metrics` or `pkg/cache`, and GitHub reported the pull request as mergeable. One of them changes `CONTRIBUTING.md` (blob `16a0f858`), in its community links only; the rules on review rounds are as they were (`:99` to `:107`). `AGENTS.md`, `CLAUDE.md` and the pull-request template are the blobs of 2026-12-25. No other open pull request of upstream does what this one does; #3741 and the draft #3473 change `pkg/metrics/engine_fetcher.go` and other files of it for other ends.

By upstream's rule nothing more is pushed until a reviewer responds, a fix of CI apart (`CONTRIBUTING.md:101` to `:103` at `f4fdc06e`).

*The checks of the new head,* read from 22:23Z to 22:29Z (`runs/pr3818-4/review-round-2/ci/`). `Go Lint and Unit Tests` failed, and not by this change. The run tested `b05adb40`, GitHub's merge of `f686d698` with main `f4fdc06e`, and main does not compile its gateway tests since `fb80bb26` of 2026-12-28, 20:17Z: `pkg/plugins/gateway/validate_request_test.go:3645`, which that commit adds, assigns three values where `validateResponsesRequest` returns four since #4035 (`pkg/plugins/gateway/validate_request.go:410` at `f4fdc06e`). The pull request changes no file of that package.

- The lint reports that one issue and no other. The unit-test step stops at `go vet` on the same line, so the unit tests did not run in it, those of `pkg/metrics` included. `pkg/cache` ran in the ZMQ step and passed.
- The DCO check, the envoy contracts, the integration tests and the Helm installation smoke passed; the installation's end-to-end tests were still running.
- Upstream's #4069, opened by a collaborator at 21:54Z, changes that one line and was open.
- The local merge check had passed on `4a68531a`, which is before `fb80bb26`.
- Nothing is pushed for it: the line is upstream's to change, and the check has to run again on this pull request once main compiles.

**The approval, 2026-12-28** (`runs/pr3818-4/review-round-2/approval.md`; read through `gh api` at 22:34Z; `WORKLOG.md`, 2026-12-28). The maintainer who accepted the RFC approved the pull request at `f686d698` on 2026-12-28 at 22:29Z, eighteen minutes after the round's push.

- He says he verified the limit on the series, the release of the cache and the reuse of the kept scrape of an idle engine on his own, and that 1,024 series beside 256 KiB look reasonable for the engines that are expected.
- *What R4-R (a) leaves open is taken as it is.* The heap of series with many labels is, in his words, worth monitoring, and does not warrant more complexity in this pull request. So the estimate that the reply offered is not asked for.
- *The failed check.* He finds it unrelated to the change and reproducible on main, and wants it resolved apart from this pull request before the merge.
- The pull request is open and not merged. No review is requested any more. Main is `f4fdc06e` and upstream's #4069 is open; the installation's end-to-end tests of the head were still running.

Nothing is pushed while it waits: the branch needs no change, and a push would start the checks on a main that does not compile.

**After the approval, read on 2026-12-28 at 23:16Z** (`gh api`). Upstream's #4069, the fix of that one line, was merged at 23:06Z, and main is `6fce1066`.

- Since `4a68531a`, the commit of the local merge check, main has eight commits. None changes a file under `pkg/metrics` or `pkg/cache`, the module files, the lint configuration, the Makefile or a workflow.
- The checks of the head are as they were. `Go Lint and Unit Tests` shows its failed run on the merge with the earlier main and has not run again. The installation's end-to-end tests passed, so every other check of the head passed or was skipped.
- The review decision reads `APPROVED`, and GitHub reports the pull request as mergeable. A review request of 23:14Z is open; the approval stands.
- The pull request is open and not merged, and nothing is pushed.

**The branch updated, 2026-12-28, 23:27Z** (read with `gh api` at 23:38Z). The maintainer merged main into the pull request's branch on GitHub: `8c9a05ae`, a merge of `f686d698` with `6fce1066`. The pull request is open and not merged.

- Its own diff is what it was, +1,829 −17 over nine files, now against `6fce1066`.
- The approval stands at the new head, and the review decision reads `APPROVED`.
- The checks run again on the new head. At 23:38Z the DCO check, the envoy contracts, the integration tests and the Helm installation smoke had passed and one check was skipped; `Go Lint and Unit Tests` and the installation's end-to-end tests were running.
- The measured and cluster-tested commit is still `f686d698`, the merge's first parent. The local merge check was made on `4a68531a`, and main has no change under `pkg/metrics` or `pkg/cache` from there to `6fce1066`, so for those two packages the merged tree is the one that was checked.
- The fork's clone on the laptop has the branch at `f686d698`, one commit behind the branch on GitHub. Nothing is pushed from it.

**The merge, 2026-12-28, 23:53Z** (read with `gh api` on 2026-12-29 at 01:30Z). The maintainer merged the pull request as one commit, `d0218f209956ce14616ac208e444003b2b274c49`, on `6fce1066`: nine files, +1,829 −17.

- Every check of the head `8c9a05ae` had passed, the skipped one apart. `Go Lint and Unit Tests` passed there, which is the first run of the unit tests of `pkg/metrics` on upstream's CI with the round's code, and so did the installation's end-to-end tests.
- With it the four changes of #3818 are merged. The RFC is open, since the pull requests link it with `Part of`; the test-only pull request of section 5.25 is to close it.
- On the new main the two test files of that pull request, the code they test and the sample are the blobs they were, and `family_reuse_test.go` is the blob of the merged tree that its build uses.
- The fork is not synchronised yet: the clone's main is at `09b0f620` and its `upstream/main` at `4a68531a`.

**Kept as future work on 2026-12-28: the heap of a kept scrape whose series carry many labels.** Not started, and not part of #3993.

- *What is known.* The limit of R4-R (a) counts series, and the heap of a series grows with its labels, by about 0.12 KB a label pair, its text included. On the rented machine at `8750863b`, 1,024 series keep 0.64 MB with three labels each, 1.72 MB with 12 and 2.90 MB with 21 (`results/scrape/pr45/`; "The result at the round's commit" above). By the laptop probe, which is no result, 22 labels a series still fit under the bound on the lines, with 3.01 MB, and a histogram family of 1,000 series with two buckets each keeps 1.06 MB (`runs/pr3818-4/verify-9b/probe-worst.log`). So under the two limits a pod can keep several times the 0.64 MB that the limit was chosen for.
- *What upstream said.* The approving review calls it worth monitoring and not worth more complexity in that pull request ("The approval" above).
- *What it could be,* neither designed nor chosen: the estimate of the parsed heap from series, label pairs and buckets, as a budget beside or in place of the count (R4-R (b)); or a way to see it on a running gateway, which is what "monitoring" asks for, such as a count of pods whose scrape is not kept.
- *What comes before any of it.* Whether an engine exports a family the gateway reads with many labels a series: in the sample the read families have 94 label pairs for 34 series. What such a pod costs at the shipped settings. And upstream's own gate: a change of behaviour needs an issue that is accepted before it is implemented.
- *When.* After #3993 is merged and after the test-only pull request for the reference copies of the first two changes (P4-F (b)).

**The first of those checked on 2026-12-31: no engine that the gateway maps is found to export such a page.** Chosen on 2026-12-31: nothing is proposed upstream for now, and the item stays future work. By reading only: no engine was run and nothing was measured. AIBrix was read through `gh api` at upstream's main `a1e6580a`, and each engine at the head of its main branch, on 2027-01-01 between 00:05Z and 00:40Z (`WORKLOG.md`, 2026-12-31).

- *Upstream since the merge.* The two limits are as merged, 256 KiB of lines and 1,024 series (`pkg/metrics/family_filter.go:37`, `:43`). #4125 removed `family_reuse_test.go` and the file of the memory benchmark; the tests of the series limit and `BenchmarkScrapeCacheMemory` are in `family_filter_test.go` now (`:630`, `:1140`, `:1322`). #4113 added two histograms, of the time of a pod's scrape and of a refresh of all pods (`pkg/metrics/custom_metrics.go:60`, `:65`). Eight searches of upstream's issues and pull requests found nothing about what a kept scrape holds outside #3818 and #3993.
- *What a pod's scrape reads.* One endpoint, the pod's metric port, for the 46 names of three lists (`pkg/cache/cache_metrics.go:59` to `:131`, `:465` to `:470`); for each name, the family that the registry maps for the pod's engine type (`rawFamiliesToParse`, `pkg/metrics/engine_fetcher.go:537`). The engine type is the pod's `model.aibrix.ai/engine` label, and `vllm` without it (`GetEngineType`, `pkg/metrics/utils.go:261`). The registry has families for vLLM, vllm-omni, SGLang, TensorRT-LLM and xLLM (`pkg/metrics/metrics.go:156`). It also has five `gen_ai_server_*` names of Kubernetes' model-serving-signals (`:147` to `:151`); they are in none of the three lists, so a pod's scrape does not read them.
- *vLLM* (`vllm-project/vllm` at `3a5cc38a`). A series carries `model_name` and `engine` (`vllm/v1/metrics/loggers.py:512`), and `sleep_state` too in `vllm:engine_sleep_state` (`:607` to `:614`); `vllm:lora_requests_info` has three labels of its own (`:1146` to `:1153`). One read family carries many: `vllm:cache_config_info` has the fields of the cache configuration as its labels, in one series for each engine index (`log_metrics_info`, `:1156` to `:1178`; read through `pkg/cache/cache_metrics.go:127` and `pkg/metrics/metrics.go:860`). In upstream's sample that series has 22 labels (`pkg/metrics/testdata/vllm_metrics.txt:549` at `7a2a25fe`; the same blob at `a1e6580a`), and the three `http_*` families, which that file does not define, have three at most (`:555`). That file has no option that adds labels.
- *TensorRT-LLM* (`NVIDIA/TensorRT-LLM` at `cdbfc24b`). `model_name` and `engine_type` (`tensorrt_llm/metrics/collector.py:130`, `:131`) on the four histograms that are read (`:196` to `:231`), and `dp_rank` too on `trtllm_kv_cache_utilization` (`:179`, `:351`). `from_args` gives a collector those two labels and no others.
- *SGLang* (`sgl-project/sglang` at `c537161e`; `python/sglang/srt/observability/metrics_collector.py`). The scheduler's series, which are the gauges that are read and the histogram of stages, carry `model_name`, `engine_type`, `tp_rank`, `pp_rank` and `moe_ep_rank`, `priority` with priority scheduling and `dp_rank` where there is one (`:1314` to `:1324`), and the histogram `stage` too (`:857` to `:861`). The request series carry `model_name` and `engine_type`, and `priority` likewise (`:1858` to `:1873`). Three request families are read, all histograms: time to first token, inter-token latency and end-to-end latency, the first and the last with `is_streaming` too (`:2094` to `:2126`). Two server options add labels:
  - `--extra-metric-labels` takes a JSON object, and each of its pairs goes on every series of both kinds (`python/sglang/srt/arg_groups/fields/observability.py:98` to `:104`; `metrics_collector.py:1325`, `:1871`). Its definition sets no limit on their number. It adds labels and no series.
  - The allowed custom labels (`observability.py:91` to `:97`) and the priority are on every request series and get their values from each request (`metrics_collector.py:1858` to `:1873`, `:2146`), and the scheduler's queue gauges get a series for each priority seen (`:1355` to `:1368`). They add series: to the three request histograms, and a line each to the queue gauges.
- *The `gen_ai_server_*` families,* were they read: the exporter of `kubernetes-sigs/model-serving-signals` (at `dfd22d32`) makes them from the engine's own families, a series for each of theirs with that series' labels and none of the exporter's (`perSample` and `labelsOf`, `pkg/translator/translator.go:205` to `:231`).
- *vllm-omni* (`vllm-project/vllm-omni` at `5fc612b9`), by its documentation and not its source: the two families that are read carry `model_name` (`docs/usage/metrics.md:28`, `:29`), and the vLLM families that it wraps have `stage` and `replica` in the place of `engine` (`:102`).
- *xLLM.* Its source was not found: upstream's documentation names the engine and links nothing for it (`docs/source/features/model-serving/multi-engine.rst`). Two families are read for it (`pkg/metrics/metrics.go:544`, `:555`).
- *What follows, by reasoning and not measured.* The 2.90 MB of "What is known" are 1,024 series of 21 labels in 231,373 bytes of lines, which leaves room for one line a series. No engine read here has such families. vLLM and TensorRT-LLM have two or three labels a series. SGLang gets more only from `--extra-metric-labels`, which adds no series. What adds series in SGLang adds them to histograms, whose default bounds there are 18, 22 and 23 (`metrics_collector.py:2019`, `:2041`, `:2067`), and a histogram writes its series' labels on a line for each bound. The two limits meet at 256 bytes of lines a series, so a page that grows by such series meets the bound on the lines, which is checked before the parse (`pkg/metrics/family_filter.go:135`), long before it has 1,024 of them. Over that bound nothing is kept (`:136` to `:143`): the pod costs the parse of every scrape, as before #3993, and no kept heap.
- *Not verified.* No page of a running SGLang or TensorRT-LLM engine was captured, so the number of series in their read families is not known here, nor what a page of many histogram lines keeps just under the bound on the lines. The engines were read at the head of their main branches, not at a release.
- *What would reopen it.* An engine or an exporter whose page has many series of many labels, a line each, in families that the gateway reads; or upstream asking for the estimate.

### 5.25 The fifth pull request for #3818: the reference copies leave the tests

Status: **chosen on 2026-12-28: P5-A (a), P5-B (a), P5-C (a), P5-D (a) and P5-E (a). Built and checked a second time on 2026-12-29, the patch `3a0f559e…` ("The rework and the second check of it" at the end of this section). It is the fork's commit `680b1f4d` since 2026-12-29, on a branch from the main that holds #3993, was opened as vllm-project/aibrix#4082 on 2026-12-29 at 03:16Z, and was merged the same day at 03:58Z as `61db396e` ("The commit in the fork", "The pull request's text", "The pull request" and "The merge" at the end of this section). #3818 was closed as completed on 2026-12-29 at 13:05Z.** The last step of the series: a test-only pull request. #3993, which it follows, was merged on 2026-12-28 at 23:53Z (P5-F).

**What was agreed.**

- On #3828, on 2026-12-11, the maintainer asked whether the test file's verbatim copies of the replaced code, frozen at `5303a54b`, would be trimmed or reused at the end of the series (04:34Z). The answer of 14:39Z: the copy of `GetPercentile` stays as the reference while changes 2 to 4 touch the same path, it is removed in the last pull request of the series, and the edge cases are kept as ordinary tests. The reply of 19:18Z: dropping "the `GetPercentile` copy in the last PR of the series works for me". Section 5.22 gave the copies of the second change the same end, and the third change's copies left in its review (section 5.23, R3-A).
- On #3993, on 2026-12-24 at 00:24Z: "Please keep the reference test cleanup in a separate test-only PR" (`runs/pr3818-4/review-round-1/answer-to-plan.md`). #3993's description says that it is a test-only pull request after that one.
- #3818 itself proposes four changes, each "shown by differential tests against a copy of the current code, fuzzing and `-race`". It does not name this cleanup: the agreement is the two above. Its four pull requests link it with `Part of #3818 (change N of 4)`.

**What was read.** AIBrix at `4a68531a`, upstream's main in the clone, with `git show`. The two test files, the code they test and the sample are the same blobs there and at upstream's main of 2026-12-28, 23:04Z (`f4fdc06e`, read with `gh api`). At #3993's head, which is based on an earlier main, one of them differs: `custom_metrics.go` is there without `980dd4c0`, which changed the counter code and not the histogram export.

- `pkg/metrics/histogram_export_test.go`, 543 lines. The copies are `referenceGetPercentile` (`:46`), which is `GetPercentile` at `5303a54b`, and `referenceEmitHistogram` (`:115`), the export's histogram branch calling it. `TestHistogramExportMatchesReferenceOnEdgeCases` (`:355`) compares 43 values, a nil value and five of the values exported in turn. Of the 43, 35 have one result, and for 8 the result depends on the order in which Go walks the map of buckets. `TestHistogramExportMatchesReferenceOnEnginePayload` (`:438`) compares the 21 histogram series of upstream's sample. `TestHistogramExportConcurrent` (`:471`) takes what it expects from the copies. `FuzzHistogramExportMatchesReference` (`:525`) has seven seeds.
- `pkg/metrics/engine_series_test.go`, 471 lines. The copies are `referenceMergeFamilyEngines` (`:38`) and `referenceCopyWithoutEngine` (`:82`), at `b443880f`. `TestMergeFamilyEnginesMatchesReferenceOnEdgeCases` (`:372`) compares 11 bodies, and `TestMergeFamilyEnginesMatchesReferenceOnEnginePayload` (`:380`) the sample as one, two and four engines. `TestMergeFamilyEnginesAllocations` (`:432`) counts allocations against the copy. `FuzzMergeFamilyEnginesMatchesReference` (`:458`) is seeded with the 11 bodies, each as one and as three engines, and with one more body. `TestMergeEngineSeriesWritesNoParsedSeries` (`:405`) uses no copy.
- *A copy has already been in the way of an upstream change.* #3927 (`420d394d`, 2026-12-21) made the merge return `http_requests_total` as parsed. The copy still merges that family, so #3927 took it out of the comparison (`engine_series_test.go:332` to `:335`) and added the fuzz target's one more seed.
- *The code under test today.* `GetPercentile` checks the percentile, parses the bounds with `parseHistogramBuckets` and interpolates with `histogramPercentile` (`pkg/metrics/types.go:190` to `:200`, `:212`, `:235`). The export parses once and interpolates three times (`pkg/metrics/custom_metrics.go:574` to `:590`). So the export and the public method are two callers of the same two functions. `mergeFamilyEngines` returns `http_requests_total` as parsed and merges every other family by its `engine` label (`pkg/metrics/engine_series.go:50` to `:56`, `:58`); the fetch calls it for every family (`engine_series.go:44`, `pkg/metrics/engine_fetcher.go:1025`).
- *The trees before the two changes.* At `5303a54b`, before the first, `parseHistogramBuckets` and `histogramPercentile` do not exist; `GetPercentile`, the export and what the tests use of the registry do. At `b443880f`, before the second, `mergeEngineSeries` and `mergeFamilyEngines` exist, a lone series' value is copied, and `http_requests_total` is merged like any counter. The sample is the same blob at both and today (`e76443de…`).
- *The sample,* `pkg/metrics/testdata/vllm_metrics.txt`: a page of one engine. 377 of its 483 sample lines carry `engine="0"`. It has 18 histogram families with 21 series, two of the four gauges that the merge averages, and no timestamps. Its `http_requests_total` and its two summaries carry no `engine` label.
- *Other tests of these functions.* Two call `GetPercentile`. `TestHistogramMetricValue` holds three percentiles to within 0.1 and the error's text for a percentile out of range (`pkg/metrics/types_test.go:125` to `:139`). `TestHistogramPercentileWithoutObservations` holds the error without observations and one exact value (`:192`, `:200`). The merge is called directly in this file only; the fetcher's tests reach it through pages of more than one engine (`pkg/metrics/engine_fetcher_test.go`).
- *The names.* No helper of the two files is used in another test file, at upstream's main and at #3993's head. #3993 changes neither file, so the two pull requests do not meet in a file. The test files of a package share their names, though, so a new helper must not take a name of #3993's test files.
- *The deliberate bugs kept from the two builds:* 22 for the first change's first version and 23 for the second change, each a text replacement run through `go test -overlay` (`runs/pr3818-1/mutations`, `runs/pr3818-2/mutations`). The first change was merged in the variant of its review (section 5.19), so some of its 22 no longer have a place in the code.
- *Upstream's rules,* read on 2026-12-28 at 23:04Z, the same blobs as for #3993's second round (`CONTRIBUTING.md` `16a0f858`, `AGENTS.md` `67b7e563`, `CLAUDE.md` `0a50dc06`, the pull-request template `83f61ab5`). A test-only change is not exempt from the accepted issue, and it has to name the real behaviour or risk it protects (`CONTRIBUTING.md:70` to `:73`). A pull request links its accepted issue with `Fixes #` (`:82`, `:83`) and stays within the scope accepted there (`:89`, `:90`). A test-only edit reports the relevant checks and marks the cluster verification `not_required` (the template, `:35`, `:36`).
- *Other work upstream,* read with `gh api` on 2026-12-28 at 23:05Z: of 68 open pull requests none changes either file. #3473, a draft, adds to `pkg/metrics/types.go` and `types_test.go` and does not touch the percentile code.

**What the tests have to hold afterwards,** whichever options are chosen.

- Each of the 43 values and of the 11 bodies, the sample, and the one body that #3927 added to a fuzz target's seeds, is still the input of a test.
- No test holds a copy of replaced code, and no helper works a result out by the steps of the code under test.
- What the tests expect is what the replaced code gave. That is shown once, in the build. The new histogram file passes as it is on the tree before the first change, which means that it calls `GetPercentile` and the export and not the two functions that change added. The new merge file passes on the tree before the second change, except for what came later: that a lone series' value is not copied (the second change), and that `http_requests_total` comes back as parsed (#3927).
- A NaN is expected as a NaN, whatever its bits. The copies ran on the same machine as the code; a written-out expectation does not.
- For the same reason a written-out percentile is expected to within rounding, not by its bits: its last bit differs between arm64 and x86-64 (added on 2026-12-29, after the first build failed on x86-64; below).
- Only the two test files change.

**P5-A. What stands in the place of the comparison with a copy.**

| Option | For | Against |
|---|---|---|
| (a) Written-out expectations for the edge cases. For the sample, comparisons that need no copy: the export against `GetPercentile`, which is its second caller, and a page of several engines against the one-engine page it was built from | The answer on #3828 word for word, the edge cases as ordinary tests, and the form #3973's review asked for, explicit expected values in tables. The export against `GetPercentile` is what the first change has to keep, and it needs no number | The expectations are produced once from the copies and then stand as numbers in the file: 43 rows of percentiles and 11 merged pages. The sample's own percentiles are not written out; its export is held to `GetPercentile`, which the table states |
| (b) Everything written out, also the 63 percentiles of the sample's 21 series and its merged pages for two and four engines | Every expected value is in the file | Two more pages of 483 lines each, and numbers that nobody reads line by line |
| (c) The expectations in golden files under `testdata` | Short test files | The expectations move out of sight, and new files have to be kept in step with the tests. #3973's review asked for expected values in tables |
| (d) The edge cases only; the tests on the sample go | The smallest pull request | The sample is the one real page these tests have |

Recommendation: (a). Chosen on 2026-12-28: (a).

*What (a) means for each file.*

- *Histograms.* A table of the 43 values: for each of the 35 the percentile at 50, 90 and 99 or the error's text, and for the other 8 what does not depend on the map's order, as today. The other percentiles and those out of range are stated on a few of the values. The export is checked on the 43 values, on the nil value, on the five in turn and on the sample's 21 series: its three gauges hold what `GetPercentile` returns and are gone where it fails. The concurrency test takes what it expects from `GetPercentile` and from one export of the same value.
- *Merges.* Each of the 11 bodies has its merged page written beside it, in the same text format. The sample as one engine: every merged series is its parsed series without the label. As two and four engines: the series of the one-engine merge, each value the sum of its engines' values, or their mean for the gauges that are means. The test knows the engines' values because it builds the page: `withEngines` gives engine k the first engine's value plus k.

**P5-B. The two fuzz targets.** They compare with the copies, so they cannot stay as they are. In #3973's round the same question was answered with (a), in a file that the review asked to make smaller (R3-B).

| Option | For | Against |
|---|---|---|
| (a) They go with the copies | As in #3973's round, which was approved. The smallest pull request, and nothing in it that the agreement does not name | #3818 names fuzzing among the ways each change is shown, and the first three changes then have no fuzz target in the tree: the third change's left in its review. Generated inputs are in the pull requests' history only |
| (b) They stay and check what needs no copy. Histograms: on any value, the export sets and deletes its three gauges as `GetPercentile` returns and fails, with the values compared where they do not depend on the map's order. Merges: no parsed series is written; a family that carries the `engine` label comes back without it, with one series for each set of the other labels; a histogram family's counts add up to the same before and after | Generated inputs stay, on what the two changes rest on: one parse in the place of three, and no write into a parsed series, which #3818 names for the second change. The checks are those of the tables, run on generated input. #3993 keeps a fuzz target that compares two paths of today's code, and neither of its review rounds asked for it to go | More test code than the agreement names, in a pull request that is about taking code out. Weaker than the comparison was: the merged values are stated by the table only. The reviewer may ask for them to go; then they go, in one more round |

*What fuzzing does upstream.* The Makefile and the workflows run no `-fuzz` (`git grep` at `4a68531a`), and without it a fuzz test runs its seed corpus only (`go doc testing.F`, go1.22.6). So in CI a target is its seeds, and generated inputs run when someone asks for them. The tree has four other fuzz targets.

Recommendation: (b). Chosen on 2026-12-28: (a).

*With (a):*

- The targets' seeds go with them. Today they run as tests in every run: seven values, and 23 bodies, which are the 11 edge bodies as one and as three engines and the body that #3927 added. That body is another change's test input, so it stays: as a row of the table of edge cases, which expects `http_requests_total` as parsed. Where a deliberate bug of P5-E is caught by a seed and by no row of the tables, a row is added for it.
- The description says that the two targets compared with the copies and left with them, as #3973's did.
- No fuzzing is part of this pull request's evidence.

**P5-C. The allocation test of the merge.** `TestMergeFamilyEnginesAllocations` compares with the copy.

| Option | For | Against |
|---|---|---|
| (a) It goes | #3973's review: "Keep the allocation comparisons in the benchmarks so compiler changes or further improvements don't break CI over an exact count" (R3-C). What it stood for is still required by `TestMergeEngineSeriesWritesNoParsedSeries`: on the one-engine sample each merged series holds its parsed value, so nothing was copied | No allocation count for the merge alone; the scrape's benchmark counts a whole scrape |
| (b) It becomes a benchmark of the merge | The count stays visible | New benchmark code in a cleanup |

Recommendation: (a). Chosen on 2026-12-28: (a).

**P5-D. How the pull request names the issue.**

| Option | For | Against |
|---|---|---|
| (a) `Fixes #3818`: the series is complete with it, and the merge closes the RFC | Upstream's rule for a pull request on an accepted issue (`CONTRIBUTING.md:82`, `:83`). It is the last step that was agreed | Only right once #3993 is merged |
| (b) `Part of #3818`, as the four before it, with a line that the series is complete with it | Right in any order | The maintainers close the RFC by hand |

Recommendation: (a), since P5-F has it opened after #3993's merge. Chosen on 2026-12-28: (a).

**P5-E. The deliberate bugs.**

| Option | For | Against |
|---|---|---|
| (a) The deliberate bugs of the two builds that still have a place in today's code run again against the new tests, with what each failed before and what it fails now | It shows what the cleanup gives up: a bug that only the comparison caught is named | The runners have to be anchored in today's code |
| (b) A new, smaller list | Less work | No comparison with before |
| (c) None | The least | A change to tests with nothing that says the tests still bite |

Recommendation: (a). Chosen on 2026-12-28: (a).

*The rest of the evidence is not a choice.* The new files pass on upstream's main and on its merge with #3993's head, plain and under `-race`, repeated; on the trees before the two changes, as said above; `gofmt`, `go vet`, the lint and the licence check; and the statements of the code under test that the package's tests reach are those they reached before (`go test -coverprofile`). No benchmark and no cluster run: no code that runs changes, and the pull request reports `not_required`. Its description names what the tests protect: the percentiles and the three gauges that an export sets or deletes, and the merge's values, its labels and that it writes into no parsed series.

**P5-F. When and on what.** Not a choice. One pull request for both files, as "a separate test-only PR" has it. It is opened after #3993's merge, as #3993's description says. It is built, checked and read before: the patch is made on an export of upstream's main, where the two files are what they are at #3993's head, it is checked on the merge of that main with #3993's head, and it is applied to the main that holds #3993 for the commit in the fork.

**A copy outside the series.** `pkg/plugins/gateway/algorithms/routeutil/normalize_test.go:35` holds a copy of the same kind, `referenceNormalizeScores`, from #3775, which is older than #3818. It is not part of this pull request: nothing was agreed about it.

**Steps.** Those of section 5.19: the build on an export, in the build session; the checks a second time; the review line by line; the commit in the fork on a branch from the main that holds #3993; the pull request's text; the pull request.

**The first build and what the second check found, 2026-12-29** (`WORKLOG.md`, 2026-12-28). The build session's first task (`runs/pr3818-5/brief-1.md`; its report, `runs/pr3818-5/report-1.md`) rewrote the two files: `histogram_export_test.go` from 543 to 419 lines, `engine_series_test.go` from 471 to 551, as the patch `cfe0f666…`. It was checked a second time on fresh exports (`runs/pr3818-5/verify-1/`).

- *What held.* The patch applies to `4a68531a` and to its merge with #3993's commit, and gives the build's trees file for file. In both, the tests of `pkg/metrics` and `pkg/cache` pass plain and under `-race`, and the nine tests of the two files 20 times, 5 times under `-race` and once shuffled. On `5303a54b` the new histogram file passes as it is. On `b443880f` two requirements fail and no other, the two that came later: the row of `http_requests_total`, and that a lone series' value is not copied.
- *The tables, a second way.* The 12 merged pages were worked out by hand and are what the file writes. The percentile table was computed again in Python from the algorithm's description: of its 108 written cells 99 are the same, and 9 differ in their last digits.
- *What failed: those nine cells hold the laptop's last bit.* Compiled for x86-64 and run under Rosetta, `TestGetPercentileOnEdgeCases` fails in six rows, the nine cells (`verify-1/amd64-two-files.log`), on today's tree and on `5303a54b` alike. For `histogramPercentile` go1.22.6 emits a fused multiply-add and a fused multiply-subtract on arm64 (`FMADDD`, `FNMSUBD`) and separate `MULSD`, `SUBSD` and `ADDSD` on amd64 (`go build -gcflags=-S`). The copies ran on the machine of the code and could not show it; upstream's CI is x86-64. The merges only add and divide, and every other test of the two files passes on both.
- *Deliberate bugs of the second check,* 34, each alone, against the tests before and after (`verify-1/mut/`). 28 fail both. Four fail only the new tests: they sit in `addSeries` and `labelKeyWithoutEngine`, which the copy called too, so the comparison could not see them. One fails neither, the export ignoring the parse error, which cannot change what is exported. One fails only the old tests, and there only the allocation test: a merge without the early return for a family that has no `engine` label. No value test, before or after, has a family without the label in which two series have the same labels.
- *What the build's report adds.* Of its 61 deliberate bugs, one that the old tests caught is caught no longer, an extra copy that changes allocations only (P5-C (a)). The export test leaves out two requirements of today's: at most one stored histogram series, and the list of the gathered families.
- *Back to the build session* (`runs/pr3818-5/brief-1b.md`): a written percentile compared to within a relative 1e-12, with NaN, infinities and zeros exactly; the values written as the arithmetic gives them; the two requirements back in the export test; a thirteenth row of bodies, the family without the label; and every check again with a run for x86-64 added.

**The rework and the second check of it, 2026-12-29** (`runs/pr3818-5/report-1b.md`; `runs/pr3818-5/verify-1b/`). The patch is `1feab7c9…`: `histogram_export_test.go` from 543 to 429 lines (+268 −382), `engine_series_test.go` from 471 to 559 (+246 −158), and no other file.

- *What changed against the first build.* A written percentile is required within a relative 1e-12, a NaN as a NaN, an infinity and a zero exactly. Thirteen cells are now the exact decimal of their row's arithmetic, 0.988 for 0.9880000000000001, and two more are another notation of the same number. The export test requires one series of the histogram, and nothing gathered beside the histogram and its gauges. A thirteenth row of bodies holds a family without the label whose two series have the same labels.
- *The files as they are.* Histograms, six tests: `TestGetPercentileOnEdgeCases`, the 43 values at 50, 90 and 99, of whose 129 cells 108 are written and 21 are left open where the result depends on map order; `TestGetPercentileAtOtherPercentiles`, 11 rows; `TestHistogramExportOnEdgeCases` (the 43, the nil value, five in turn) and `TestHistogramExportOnEnginePayload` (the sample's 21 series), which hold the export's gauges to `GetPercentile`; `TestHistogramExportStoresTheHistogram`, three values; `TestHistogramExportConcurrent`. Merges, three tests: `TestMergeFamilyEnginesOnEdgeCases`, 13 bodies each with its merged page; `TestMergeFamilyEnginesOnEnginePayload`, the sample as one, two and four engines; `TestMergeEngineSeriesWritesNoParsedSeries`, unchanged.
- *Checked a second time,* on fresh exports. The patch applies to `4a68531a` and to its merge with #3993's commit and gives the build's trees. On arm64, in both: `pkg/metrics` and `pkg/cache` plain and under `-race`; the nine tests 20 times, 5 times under `-race`, and shuffled. Compiled for x86-64 and run under Rosetta, in both: the nine tests five times; and the whole of `pkg/metrics` once on the first. On `5303a54b` the histogram file passes on both architectures. On `b443880f` the two expected requirements fail on both, and nothing else.
- *The table without the Go code.* The 119 written cells, 108 and 11, were computed again in Python. The 47 errors and the 16 special values (NaN, infinities, zeros) are what the file writes. Of the 56 other values, 36 equal the exact rational result of the row's arithmetic, with the bounds read as the decimals their keys write, and 20 are a bound returned as it is. All 56 are within a relative 4.1e-16 of the float64 result, computed with the two fused operations and without them.
- *The second check's 34 deliberate bugs* against the final files: 33 fail a test of the two files, the family without the label now by the thirteenth row; the one that fails none is the export ignoring the parse error.
- *The build's own checks:* 62 deliberate bugs, of which the comparison within rounding lets none through that the comparison by bits caught; one of them, the family without the label, also fails a test of the fetcher, before and after (`TestEngineMetricsFetcher_SGLangDPPools`), so the statement above that no value test had such an input holds for the two files only. Coverage of the code under test loses no block; the lint has no issue; three workflows ran, with eight agents.
- *Not done by the build:* the arithmetic by hand, which a safeguard stopped in the first task. The second check did it, for the 12 pages and for the percentile table.
- *Open.* The fork's clone is not synchronised, so the patch is not yet tried on upstream's main `d0218f20` itself; the two files are the same blobs there. The thirteenth row goes beyond the agreed list of inputs; it is kept (chosen on 2026-12-29).
- *One comment more* (`runs/pr3818-5/brief-1c.md`, `report-1c.md`; `runs/pr3818-5/verify-1c/`). The constants' comment named "-0", which no cell writes, and names it no longer. The patch is now `3a0f559e608162842de2701e92d9dec2be0c50b3ed56b6b13b133e497934c95b`: `histogram_export_test.go` 428 lines (+267 −382), `engine_series_test.go` 559 (+246 −158). Against the rework it differs in that comment and nothing else. Checked again on fresh exports: on `4a68531a` and on the merge, `pkg/metrics` and `pkg/cache` plain and under `-race` on arm64, the nine tests ten times on arm64 and five times compiled for x86-64; the histogram file on `5303a54b` on both architectures; on `b443880f` the two expected failures on both.

**The commit in the fork, 2026-12-29** (read with `git log`, `git diff` and `git ls-tree`). The fork's main was synchronised to upstream's `7a2a25fe`, which is #3993's merge commit `d0218f20` and one commit more, #4070; that commit changes no file under `pkg/metrics` or `pkg/cache`. The patch is the commit `680b1f4d0bc61cffe70e99f25fcbc71a9368f720` on a branch from that main: one commit, two files, +513 −540, one sign-off, and no issue number in its message. It is not pushed.

- Its tree, `78a52d6b…`, is the tree of the export of `7a2a25fe` with the patch applied, on which the checks had run before the commit (`runs/pr3818-5/verify-main/`): `gofmt`, `go vet` and `go build ./...`; `pkg/metrics` and `pkg/cache` plain and under `-race`; the nine tests ten times and once shuffled; compiled for x86-64, the nine tests five times and the whole of `pkg/metrics` once.
- Statement coverage of `types.go`, `custom_metrics.go` and `engine_series.go` by the package's tests, on `7a2a25fe` and on the commit: 279 of 305 blocks are reached in both, and they are the same blocks.
- The lint ran again on the final files, in the tree of `4a68531a`: no issue (`runs/pr3818-5/lint-1d.log`).

**The pull request's text, drafted on 2026-12-29** (`runs/pr3818-5/pr-title.txt`, `pr-description.md`, `check-description.py`). Upstream's rule files were read again at `7a2a25fe` and are the blobs of section 5.25's reading. The title is `[Misc] Remove the reference copies from the metric tests`: the template's list of prefixes has none for tests. The description follows the template: the problem; what changed; what the tests protect; where they differ from the comparison, which is the rounding, the tables shown on the replaced code and what is no longer compared; the deliberate bugs; `Fixes #3818`; and `not_required` for the cluster, with the other checks.

- 82 statements of it are checked against the commit, the two files before and after, the logs and the bugs' results, and each of 26 altered statements fails the check.
- *The deliberate bugs in one count.* 96 from the two lists, 62 and 34. The tests of the two files failed for 82 before and fail for 87 now. One is caught no longer, the extra copy at every join. Six are caught now and were not. Eight fail neither: five cannot change what is exported or merged, one fails another test of the package, and two change how the histogram collector's `Set` treats a negative count and a bound with spaces, which no test of the package states.

**The pull request, 2026-12-29** (`runs/pr3818-5/posted/`; read with `gh api` at 03:19Z). The branch was pushed and the pull request opened at 03:16Z as vllm-project/aibrix#4082: head `680b1f4d`, base main at `7a2a25fe`, one commit, two files, +513 −540, not a draft, and open to edits by maintainers.

- The title is the drafted one. The description is the draft but for one sentence: "Two test files, +513 −540." reads "Two test files." as posted.
- #3818 has the comment that the pull request is up (03:18Z); the description links it with `Fixes #3818`.
- Before it was posted: upstream's main was still `7a2a25fe`, the branch's parent; none of 68 open pull requests changed either file; #3818 was open with `triage/accepted`; the four rule files were the blobs read before.
- The checks, three minutes after the opening: the DCO check had passed, one check was skipped, and the others were queued or running, `Go Lint and Unit Tests` among them. It will be the first run of the two files on x86-64 Linux.

**The merge, 2026-12-29, 03:58Z** (read with `gh api` at 12:55Z; `runs/pr3818-5/posted/`). The maintainer approved the pull request at `680b1f4d`, forty-two minutes after it was opened, and merged it as one commit, `61db396ea3e78282683f1cb2f50dc65ab6426197`, on `24646a6b`: two files, +513 −540. The approval has no text and there is no review comment; an automated review had no feedback.

- Every check of the head passed, the skipped one apart. `Go Lint and Unit Tests` passed: the first run of the two files on x86-64 Linux, where the first build's comparison by bits would have failed.
- On upstream's main the two files are the blobs of the fork's commit, `1fb3ca9b…` and `a401df26…`.
- With it the series of #3818 is merged: #3828, #3893, #3973, #3993 and #4082.
- *The RFC is still open.* The description's `Fixes #3818` linked the pull request as closing the issue, and the merge did not close it. The same is seen on #3728: #3774, which closes it by the same kind of link, was merged on 2026-12-07 at 06:53Z, and the issue was closed at 15:23Z. So P5-D (a) did not have the effect it was chosen for, and the RFC waits for a maintainer to close it.
- *Closed on 2026-12-29 at 13:05Z,* as completed and by hand (read at 13:07Z). With that nothing of #3818 is open upstream.

## 6. Risks

- The KV-event area is crowded and was recently hardened. Merged fixes include duplicate batches and publisher restarts (#3140), sequence-gap replay (#3203, #3385), late events for evicted indexes (#3114), and stale prefix matches (#3125). Fault-only defects may be rarer than the plan assumed. Checkpoint 1's decision point (fallback to llm-d-router) is past. Checkpoint 2 bears this out: eviction left the view correct, blackouts that the connection notices are repaired, and the two new candidates are a reproduction of the closed #2287 and a half-open subscription that needs a partition longer than the engine's TCP timeout (sections 5.10, 5.13, 5.14).
- Acceptance takes time: #3728 took about 30 hours to `triage/accepted`. A change for an issue filed late in the checkpoint may come after it (section 5.9, P5).
- Two of the three hot spots of section 5.16 are on the routing path, where upstream is optimising (section 5.9, finding 2). The third, the decoding of KV events, is in a file that an open pull request, #3766, changes.
- The metric scrape path (section 5.17) sits next to an accepted upstream issue, #2569, whose open parts would stop exporting the percentile gauges and collect fewer metrics. Either would remove part of what section 5.17 sets out to save. Four open pull requests change files on the same path (#3653, #3741, #3473, #2692), and the open issue #3649 limits what an unchanged family may skip. What each of the four items costs is not measured yet. By arithmetic on upstream's numbers most of a scrape may be in the parser, which only item 3 reaches, and item 3's saving is an estimate.
- `test/kv-event-sync-e2e.rst` referred to `test/e2e/kv_sync_e2e_simple_test.go`, which no longer exists, so upstream KV-sync end-to-end coverage may be thinner than the doc suggested. Upstream rewrote that guide around the tests that exist (#3737, 2026-12-03).

## 7. Open questions

Candidate defects. The first ones were found by source reading at `5eb34877ee63` and verified or rejected in checkpoint 1; the later ones come from runs, as each says.

- **Status 2026-12-08: a half-open KV-event subscription is never noticed.** Found by runs at `1d3b1b00`, not by the source reading above.
  - What happens: when the TCP connection behind the gateway's subscription to an engine ends at the engine's side, without a packet reaching the gateway, the gateway keeps the dead connection. It then processes no more KV events from that engine.
  - By reading, neither the gateway's ZMQ client nor vLLM's publisher sets ZMQ heartbeats or TCP keepalive. By reading too, it would last until the pod is unsubscribed.
  - How long it lasted:
    - observed: at least 2 min 43 s in the first reproduction. In the partition run at the default `tcp_retries2`, A's end was gone by the lift at 14:29:50Z, and A still scored 0 at step 4, about 14:33Z;
    - in the lost-event runs (section 5.13): 12 over-estimates in 24 probes of `halfopen`.
  - Reproduced by `repro/halfopen-subscriber/repro.sh`: in 3 of 3 runs the gateway processed no batch from the engine after the rule, and 3 of 3 controls recovered (`WORKLOG.md`, 2026-12-08).
  - The half-open state was first made by an `iptables` `REJECT` rule. It also arises from a network partition between the gateway and the engine that outlasts the engine's TCP retransmission timeout while it publishes (section 5.14): 3 of 3 runs with the engine's `tcp_retries2` at 5, 1 of 1 at the default 15 (the engine's end was gone by 954 s), and 3 of 3 controls, at 15 with a 60 s partition, recovered (`WORKLOG.md`, 2026-12-08). How often such partitions happen in real clusters is open.
  - No duplicate found in AIBrix or vLLM. Not filed. *Decided on 2026-12-08:* not filed, for how rarely real clusters would meet it.
    - A container restart, a node restart or a new pod IP ends it: the gateway subscribes again (`OnPodUpdate`).
    - A whole node cut off is unlikely to cause it: its engine soon stops publishing, and its pods tolerate `node.kubernetes.io/unreachable` for 300 s (read on the local cluster's engine pods), so they are evicted well before the engine's TCP timeout.
    - Every new pod network namespace starts at `tcp_retries2` 15 (`tcp_sk_init`, `net/ipv4/tcp_ipv4.c`), whatever the node's value, so the timeout is at least 924.6 s unless a pod sets the sysctl itself.
    - What remains is a cut between the gateway's node and the engine's node alone, both Ready, lasting at least about 15 minutes while the engine keeps publishing; by reasoning only, also a path that drops the engine's large batches, or a stateful filter that forgets a long-idle connection. How often any of these happens was not measured.

- **Status 2026-12-07: a reset of an awake, idle engine's prefix cache leaves its old entries in the KV-sync index until a request reaches the engine.** Found in the eviction results (section 5.10) and reproduced by `repro/reset-idle-engine/repro.sh`: 3 of 3 runs stale, 3 of 3 controls not (`WORKLOG.md`, 2026-12-07). It is the reproduction of the closed #2287, whose fixes cover the event and sleep but not a reset of an awake engine that then stays idle. No open duplicate. It also shows on GPU engines (section 5.12). Not filed. *Decided on 2026-12-08:* not filed. It needs a reset of an awake engine's cache, which vLLM serves only in development mode or runs on paths rarely behind a gateway, and it corrects itself at the next request to that engine.

- **Status 2026-12-08: three costs from the profiles (section 5.16), none filed.**
  - The decoding of KV events: a generic `msgpack` decode into `interface{}`. The open #3766 changes the same file, `msgpack_decoder.go`, for other reasons.
  - `GeneratePodKey`, and the cache lookup (`metaPods.Load`) that follows each key: both repeated per pod per routing decision.
  - The repeated prefix match in `PostRouteUpdate`: only on the full path (64 pods or fewer, or the candidate stage off), because #3343 reuses the match on the candidate stage.
  - Which to file, for the optimisation item that stays in checkpoint 2, is open (section 5.9, "Narrower than planned"). *Decided on 2026-12-09:* none of the three. The item moves to the metric scrape path; section 5.17 lists each candidate with its reason.

- **Status 2026-12-07: engine restart inside the same pod: filed as #3728, accepted on 2026-12-04, fixed by #3774, merged on 2026-12-07** (section 5.6).

- **Status 2026-12-01: engine restart inside the same pod: confirmed, with a narrower scope than first read.** The sequence-0 reset does fire, but only when the restarted engine publishes its first event batch, which happens after it serves a request. Until then the gateway routes on the old entries. Result: 1 over-estimate per restart, in 3 of 3 runs with sequential requests; 0 divergences after a pod deletion (1 run). Details in `WORKLOG.md` (2026-12-01).

- **Status 2026-12-03: mock `/tokenize`: reproduced by script.** `repro/mock-tokenize-empty-prompt/repro.sh` sends the gateway's health-probe body to `/tokenize`: the mock answers HTTP 400 (`'prompt' is a required parameter`), a vLLM 0.34.0 engine answers 200 with no tokens. Through the gateway, the mock's model gets "Created tokenizer for model llama2-7b is not healthy". This candidate and three other leads are triaged and reproduced in `WORKLOG.md` (2026-12-03).

- **Engine restart inside the same pod.** When the engine container restarts in the same pod, the pod keeps its name and IP. `OnPodUpdate` (`pkg/kvevent/manager.go`) purges a pod's index entries only when the IP changes (`isSamePod`), the model or LoRA changes, or the pod stops being subscribable, so this restart purges nothing there. The engine's cache is empty after the restart, but the index still lists the old prefixes for that pod, so the gateway would keep routing matching requests to a pod that has to recompute them. Another mechanism may cover it: `applyEventBatch` in `pkg/cache/kvcache/zmq_client.go` resets the pod's view when a live batch with sequence 0 arrives after earlier traffic. Whether that reset fires when the first batches after a restart are lost, or when the engine stays idle, is what verification must show.
- **Mock `/tokenize` rejects an empty prompt.** The gateway's remote-tokenizer health probe sends an empty prompt, which the mocked vLLM app rejects with HTTP 400 (section 3 and section 5.1).

Other open questions:

- ~~How the harness observes the routing decision for each request.~~ Answered: the `target-pod` and `request-id` response headers, and the prefix-cache router's log at `-vmodule=router=4` (section 4).
- Duplicate copies of a block (section 5.10, "Not covered"): by reading, a possible view under-estimate. Not measured.
- Memory per block of the two prefix indexes (section 5.17, "Kept as future work"): estimated by reading at 0.7 to 0.8 KB and about 0.4 KB. Not measured; not started.
- The heap of a kept scrape whose series carry many labels (section 5.24, "Kept as future work on 2026-12-28"): under the two limits of #3993 a pod keeps 0.64 MB with three labels a series and 2.90 MB with 21, measured. Future work since 2026-12-28. Not started. Its first precondition was checked by reading on 2026-12-31 ("The first of those checked on 2026-12-31" there): no engine that the gateway maps is found to export such a page, and nothing is proposed upstream for now.
- Whether the gateway's view of each instance's load stays correct (section 5.4): future work since 2026-12-10. Not started.
- Whether the gateway exposes its index state directly. None was found. The harness reads the gateway's per-request match from its log instead (section 4).
