# Does the gateway know what the engines cache? Testing AIBrix's prefix-cache view under faults

*Draft, not published. Every measured number comes from the README's results table or a committed file under `results/`; upstream dates and states were read from GitHub on 2026-12-12 at 15:44Z.*

**Question:** Under real engine state, does the gateway's view of each instance's prefix cache stay correct, and how does routing cost grow with fleet size?

**Short answer.** Mostly, yes. Eviction left the view correct, and lost events that the connection notices were repaired, some after a stale route, or ended in a cleared view. Three faults left it wrong: an engine restarted inside its pod, until it published again (fixed upstream); a reset of an idle engine's cache, until its next request; and a half-open event subscription, never noticed (both reproduced, not filed). Scoring every pod costs time growing a little faster than the pods (least-request and load-balance); with least-request, the default candidate stage keeps a decision nearly flat above 512 pods.

## How the gateway learns what an engine caches

With prefix-cache routing and KV-event sync on, AIBrix's gateway keeps an index of which vLLM pod holds which prefix blocks, fed by the engines' own KV-cache events. The files below are read at `1d3b1b00`, the commit most results ran at.

**Turning it on.** The event code is built only with the `zmq` tag (`pkg/kvevent/manager.go`; otherwise a stub in `pkg/cache/kv_event_manager.go`), and starts only when KV-event sync and the remote tokenizer are on and the tokenizer type is `remote` (`validateKVEventConfiguration`, `pkg/cache/kv_event_manager_zmq.go`); otherwise it runs without sync.

**One subscription per engine pod.** When a pod turns Ready, `subscribeToPod` in `manager.go` starts a client from `pkg/cache/kvcache/zmq_client.go`, with a SUB socket to the engine's event publisher and a DEALER socket to its replay endpoint. On start the client asks for a replay from the beginning.

**Sequence numbers do the bookkeeping** (`applyEventBatch`). A live batch beyond the next expected one logs `Missed`, is buffered, and triggers a replay. If the replay cannot close the gap, `recoverStalledGap` clears the pod's view. A live batch with sequence 0 after earlier traffic means the publisher restarted, and `resetEventStreamLocked` clears the view. A gap or a restart is seen only when the next live batch arrives on the same socket.

**The index** (`pkg/utils/syncprefixcacheindexer/sync_hash.go`). `ProcessBlockStored` maps each engine block hash to the gateway's own hash of the parent and the block's tokens, and adds the pod to that prefix with a bit for its storage tier. `BlockRemoved` clears the bit, and `AllBlocksCleared` removes the pod from every prefix of the model (`pkg/kvevent/handler.go`).

**Scoring.** `MatchPrefix` walks the request's blocks from the first; a pod counts a block only if it held every earlier one. The score is the matched share of the request's blocks as a percentage, CPU and storage tiers weighted below GPU. `kvSyncPrefixCacheRouter.Route` takes the highest-scoring pod within a load bound, else the pod with fewest requests, then adds the routed prefix to the index for the chosen pod (`AddPrefix`). So the view is the engines' events plus the gateway's own decisions.

**Pod changes.** Informer hooks (`pkg/cache/informers.go`) call `OnPodUpdate`, which unsubscribes and purges a pod when `isSamePod` says it moved, when its model or LoRA changes, or when it stops being subscribable.

## How the harness compares the view with the engine

The gateway has no endpoint for its index, so reading it directly was rejected. The harness records, for every request:

- **the decision:** the `target-pod` response header (`pkg/plugins/gateway/gateway_rsp_headers.go`), joined to the gateway's log by request ID;
- **G, the gateway's view:** its score for the routed pod, from the router's verbose `prefix_cache_matched_pods` record, or from the raw prefix-cache score of the multi-strategy record when the default blend is on;
- **E, the engine's state:** what the engine reused, from vLLM's prefix-cache hit counter or the response's `cached_tokens`, as the same block share.

G above E is an over-estimate: the request went to a pod for a cache it lacked. G below E is an under-estimate. From the eviction runs on, the harness also subscribes to each engine's events itself, so it can score every pod and catch mis-routes, where a pod that held more was passed over.

The harness is in Python: a Go harness would reuse AIBrix's encoder and types, defeating a differential comparison. A fake event publisher was dropped: synthetic events need token IDs matching the gateway's tokenizer, so the faults went into real vLLM engines.

*Laptop setup:* a local kind cluster in a Docker Desktop VM with 9.7 GiB and 10 CPUs; two vLLM 0.34.0 CPU engines serving SmolLM2-135M-Instruct; no GPU.

## The restart window (#3728) and its fix (#3774)

**As first read.** At `5eb34877`, `isSamePod` in `pkg/kvevent/manager.go` compared only `Status.PodIP` ("For now, we just check if PodIP is the same"). A container that restarts in place keeps its pod and IP, so `OnPodUpdate` purged nothing, and on Ready `subscribeToPod` found the existing client and returned. Whether the sequence-0 reset covered it was open.

**As the runs showed.** The sequence-0 reset does cover it, late. It fires when the restarted engine publishes its first batch, and vLLM publishes from inside a scheduler step, so only after it gets a request. Until then the gateway routes on the old entries. The first candidate defect turned out to be a window, not a permanent error.

*AIBrix `5eb34877ee63`, laptop setup, blend off:*

- With sequential requests, each in-place restart cost exactly 1 over-estimate, in 3 of 3 runs; the other 15 requests matched, none under.
- In a concurrent burst over K = 12 prefixes, 6 of 6 requests for prefixes the restarted engine held were over-estimated on it, in each of 3 runs. The reset came 1.7, 1.8 and 2.8 s after the burst was sent. The 3 runs are one placement (the same six prefixes each time), and predate the check that a run's prefixes start uncached, which they would fail.
- An engine that stays idle after its restart publishes nothing, so its stale entries stay until a request reaches it or, by reading `sync_hash.go`, until they expire after 20 minutes unused.

It was filed as #3728 with its reproduction and a Go test that expects one `RemovePrefix` and fails with `purges = []`. A maintainer called it a short, self-correcting window, low priority unless the reset is missed. It was accepted on 2026-12-04.

**The fix**, #3774, merged on 2026-12-07 as `4aa5a934`. At `c0aa8a82`, `isSamePod` still requires the same IP, and now also the same restart count for every container both updates carry. A changed count marks the pod as moved: it is unsubscribed and purged at that update, and subscribed again once Ready, with a new client that replays from the beginning. The regression test is `TestManagerPodUpdateContainerRestart` in `pkg/kvevent/manager_update_subscription_test.go`.

**Its verification** ran the base `1ec8682d404d` and the fix `c0aa8a82577b` on the laptop setup, only the gateway image different, over restart scenarios: a stopped container, a crashed engine core, a burst, an idle engine, steady traffic and an in-place image update. A request was routed on stale entries in 18 of 18 base runs and 0 of 18 fix runs; all 48 runs of both arms were valid. In 6 of the fix's runs no request reached a restarted pod, so their 0 is 0 of 0. 83 of 83 stale-score readings of restarted pods were 0 under the fix, over 18 runs.

*On GPU engines: AIBrix `1d3b1b005a06`, which contains the fix; two vLLM engines on Modal, one NVIDIA L4 each, 128 KV blocks of 64 tokens; the gateway on the laptop's kind cluster.* 9 of 9 runs were valid; only the fixed gateway ran, and async scheduling was not read. In 3 restart runs, made with a stand-in pod for the engine, no request was stale: the gateway logged `Unsubscribed` within 2 s of the container's start, before any request reached it, and subscribed and replayed 51.35, 61.32 and 56.35 s after that.

## Faults the gateway notices, at once or late

*AIBrix `1d3b1b005a06`; the laptop's kind cluster; two vLLM 0.34.0 CPU engines with 64 KV blocks of 128 tokens, small enough to force eviction; no GPU.*

**Eviction.** The engines' `BlockRemoved` events kept the gateway in step. In 24 of 24 probes the gateway's score on the routed pod equalled the engine's hit, with 0 mis-routes and 0 probes routed before the gateway had the events, over 3 runs. On the two L4 engines: 24 of 24 again.

**A reset of an idle engine's cache** has the restart window's shape without a restart. In 3 of 3 runs a prefix-cache reset of an awake, idle engine left exactly 1 over-estimate, at the first probe routed to the reset pod, 10.1 to 11.6 s after the reset, ending the stale view; 21 of 24 probes matched. Nearly all of that delay is the harness's own: it waits 10 s after a reset before its first probe. With other traffic, the view stays stale until a request reaches the pod. On the L4s, 1 over-estimate per run again, in 3 runs. It reproduces the closed #2287 for an awake engine; the merged backstop of #2735 covers sleep only. Not filed: vLLM serves such a reset only in development mode or on paths rarely behind a gateway.

**Blackouts the connection notices.** An `iptables` rule in the engine pod's network namespace cut the gateway off, and the connection was reset. After the lift the connection was open again on a new local port in 9 of 9 runs, by the harness's second 0.5 s poll: at most 0.62 s after polling began, an upper bound, not a reconnect time. By reading, libzmq reconnected by itself, with no error reaching AIBrix's client. With the replay endpoint reachable (6 runs), the next live batch showed the gap and the gateway replayed it from the engine's buffer. Before that it routed on the old view: in the three runs where only a probe routed to that engine could reveal the gap, 0, 1 and 1 over-estimates came first. With the replay blocked (3 runs), the gateway cleared the view: under-estimates 1, 2 and 3, mis-routes 2, 2 and 3, and no over-estimate.

## The fault that is never noticed: a half-open subscription

The last blackout ends the connection at the engine's side without a packet reaching the gateway. Same setup, 3 runs:

- 12 of 24 probes were over-estimated (2, 5 and 5 of 8 per run). The gateway logged no `Missed` line and no replay after subscribing.
- 6 of the 12 were on prefixes the engine still held in full at the lift (5 if each probe's whole prompt is counted). Earlier stale routes evicted them: each made the engine compute and store a prefix it lacked, pushing out another, and those removals never reached the gateway either. A half-open subscription feeds itself.
- The last over-estimate of each run came 48.6, 55.5 and 54.9 s after the lift. Two runs ended there; in the third, three later probes matched. How long the error would have lasted was not measured.

**Why, by reading `1d3b1b00`.** `Connect` in `zmq_client.go` sets only IPv6 and the subscription; `git grep` finds no heartbeat or keepalive in `pkg/cache/kvcache` or `pkg/kvevent`. By reasoning, not from that source: a SUB socket sends nothing after subscribing, so without keepalive the gateway's TCP has nothing to retransmit and never times out. A poll on a dead connection returns no message rather than an error, so the client never reconnects. Gap detection needs a later live batch on this socket, which never comes. vLLM 0.34.0's publisher (`kv_events.py`) sets no heartbeat either. libzmq's reconnect behaviour was not checked against its source.

**Reproduced twice more** (same cluster, default KV blocks). A minimal script with a REJECT rule gave the same state in 3 of 3 runs: the gateway processed no batch from the engine and scored it 0 for prompts it held; the control recovered in 3 of 3. A real trigger is a network partition that outlasts the engine's TCP retransmission timeout: with `tcp_retries2` at 5 and a 60 s partition, 3 of 3 runs ended with the engine's end gone at the lift and no events received. At 15, 3 of 3 controls received events again. The engine's TCP timing out is inferred from this contrast, on a one-node cluster.

**Not filed**, as real clusters would rarely meet it: a container restart or a new IP resubscribes and ends it; a node cut off entirely gets no requests, so its engine has nothing to retransmit, and its pods are evicted (by reading). What remains is a long node-to-node cut with both pods Ready or, by reasoning only, a path dropping large batches or a filter forgetting idle connections. The fix direction, by reading, is ZMQ heartbeats on the gateway's side. Nothing was written or run.

**Other leads, reproduced and not filed:** KV-event sync can stay off under a guide's settings while the router logs it as on; the mocked vLLM app's `/tokenize` rejects the gateway's empty-prompt health probe (the other original candidate, true, but about a development mock); and leads on a controller and a guide's flags. None was taken further.

## What a wrong route costs

An over-estimate sends a request to a pod that must compute the prefix again. To price that, one engine was measured with no gateway.

*One vLLM 0.34.0 engine serving Qwen2.5-7B-Instruct per Modal container (8 CPU and 32768 MiB requested), on an NVIDIA L4 and an NVIDIA A100 80GB PCIe; one run per GPU, 475 requests each, all with status 200; 30 cold and warm pairs at each length, 600 timed requests in all.*

The cost is the median, over the pairs, of a cold request's time to first token (prefix not cached) minus that of a warm one with the same tokens, on an idle engine:

- L4: 104 ms at 512 tokens of prefix (95 % CI 102 to 107 ms); 2.44 s at 8,192 (2,420 to 2,463 ms).
- A100: 27 ms at 512; 0.60 s at 8,192.
- Each doubling of the prefix multiplies the cost by 2.1 to 2.5 on both GPUs. The A100's cost is 0.24 to 0.29 of the L4's at every length.

"Idle" has a limit here. Each timed request was sent when the engine's gauges showed nothing running or waiting. But both runs predate the harness's check that the engine exports these gauges and its preemption counter. A missing series reads as 0, so the run files cannot show that the series were there. A busy engine was not measured.

One stale route on a long shared prefix costs seconds on a small GPU.

![Median time to first token against shared prefix length, cold and warm, on an L4 and an A100](figures/wrong-route-cost-ttft-vs-length.png)

*Figure 1. Median time to first token, prefix cached (warm) and not (cold), one engine, idle by the gauges described above. Made by `uv run python -m harness.modal_ttft report <L4 run file> <A100 run file> --figures docs/figures/wrong-route-cost`.*

## Routing cost against fleet size

*Upstream's in-process Go benchmarks at AIBrix `1d3b1b005a06`, with `bench/fleet-sizes.patch`, which only changes the size lists; Apple M4, 10 CPUs, 16 GiB, macOS 27.2.1; go1.22.6; `benchstat` medians, n = 10 per size.*

- **Scoring every pod** grows a little faster than the ready pods with least-request and load-balance. With least-request, a decision takes 14.1 µs at 16 pods and 4,251.9 µs at 4,096: 301.80 times as long for 256 times the pods, 1.18 times their growth. Load-balance grows 310.46 times, 1.21 times. Prefix-cache starts at 192.1 µs and grows only 17.22 times.
- **The default path** scores every pod up to 64 and runs a candidate stage with K=64 above. Above 512 pods a decision stays nearly flat: 253.7 µs with least-request at 4,096 pods, 16.8 times less than scoring every pod.
- **The prefix-cache scorer alone**, on the sync index this project studies, costs 47.9 µs per full-score call at 32 pods and 151.9 µs at 4,096; without the sync index, 193.8 and 300.8 µs.

These are in-process numbers, without ext_proc, network hops or the tokenizer service, and the end-to-end cases ran without KV-event sync. A failed attempt came first: dyld on this macOS refused binaries from `go1.22.6`'s own linker (`missing LC_UUID load command`), and external linking fixed it.

![Routing step cost against ready pods, and the prefix-cache scorer alone](../results/fleet-bench/fleet-routing.png)

*Figure 2. Left: µs per routing decision, every pod scored and on the default path. Right: the prefix-cache scorer alone. Made by `uv run python -m harness.fleetbench results/fleet-bench` from the committed `benchstat.csv`.*

## The scrape path and #3818

Each gateway replica also scrapes every engine pod's metrics in a loop, repeating work such as parsing histogram bucket bounds each time. The RFC #3818 proposes changes that remove it and keep every output unchanged; it was accepted on 2026-12-10.

Its first change, pull request #3828, parses histogram bucket bounds twice per export instead of four times. *Base `5303a54b2313` against `4d8f5a264249`, which has the same tree as the head `f93b23110d03`; upstream's scrape benchmark on a GCP n2-standard-8 (Intel Ice Lake, 4 CPUs online, SMT off, 31.4 GiB), go1.22.6, interleaved rounds:*

- time per scrape −5.36 %, −5.22 % and −5.29 % at GOMAXPROCS 1, 2 and 4, each p = 0.000, n = 10;
- bytes per scrape −6.41 %, −6.48 % and −6.31 %; allocations −1.91 % at each.

On the local kind cluster (arm64, two vLLM 0.34.0 CPU engines), the gateway's export of engine histograms was read under the base's and the head's images, before and after requests: 2 of 2 states valid, 0 differences.

A failed attempt: the macOS profiler misattributed samples to a system call, so the measurement moved to a rented `linux/amd64` machine.

**State at 2026-12-29T01:30Z.** #3828 was merged on 2026-12-13 as `c099b00e`, after two review rounds. Its first version parsed the bounds once per export, through a second code path. The maintainer who accepted the RFC asked whether a few percent per scrape is worth that path, and proposed a smaller variant without it. Measured against the first version, the variant took slightly more time per scrape, with no significant change in bytes or allocations ([`results/scrape/pr11/m1-compare.txt`](../results/scrape/pr11/m1-compare.txt)). The maintainer then asked for the variant, with the capacity of the slice of parsed bounds allocated up front. That is the version measured above, and the one that was merged. The RFC's second change, #3893, was merged on 2026-12-16 as `41c10195`, after one review round, which suggested a sentence in a doc comment. The third, #3973, was merged on 2026-12-22 as `46008965`, after one review round, which asked for simpler tests. The fourth, #3993, was merged on 2026-12-28 as `d0218f20`, after two review rounds; its numbers are not in this draft yet.

## What this does not show

The faults ran on two CPU engines on a laptop cluster and two L4 engines on Modal, with no production traffic. How often a half-open subscription arises in real clusters was not studied. The wrong-route cost is for idle engines; the fleet-size numbers are in-process.

Within those limits, the gateway's view of the prefix cache holds through eviction, and it is repaired or cleared after losses the gateway can see. It drifts in three places, each a gap between an event and the gateway noticing it. The restart window is closed upstream; an idle engine's cache reset corrects itself at the next request; the half-open subscription waits for a heartbeat.
