# aibrix-routing-fidelity

Differential testing of the prefix-cache state that the [AIBrix](https://github.com/vllm-project/aibrix) gateway uses to route requests, plus upstream fixes for the defects it finds.

**Status:** work in progress, started 2026-11-28. Three divergences of the cache view found: one filed, accepted and fixed upstream (#3728, #3774); two reproduced and not filed, for the reasons in [`docs/design.md`](docs/design.md), section 7 (a reset of an awake, idle engine's cache, and a half-open KV-event subscription). One optimisation proposed upstream (#3818); its four changes are merged (#3828, #3893, #3973 and #3993), all below. The results are in the table below; how to reproduce and how each was verified follow it.

## Question

Under real engine state, does the gateway's view of each instance's prefix cache stay correct, and how does routing cost grow with fleet size?

Scope, architecture and rejected alternatives: [`docs/design.md`](docs/design.md). The dated log, including failed attempts: [`WORKLOG.md`](WORKLOG.md).

## Results

<!-- results-table:start -->
<!-- Made by `uv run python -m harness.wrapup readme`; checked by tests/test_wrapup_readme.py. Do not edit by hand. -->

One row for each part of the measured answer (`docs/design.md`, section 5.5). The first five rows read each experiment's `summary.json`, which `uv run python -m harness.wrapup summary <experiment>` wrote from the run files under `runs/` (not committed; the summary lists their names and sha256). The last two read the committed tables named in the last column. Each row prints one or two headline numbers; the rest are in that summary or table. AIBrix commits are shortened to 12 characters; the summaries and tables give them in full.

| Part | Finding | Headline numbers (runs) | AIBrix | Hardware | Table or summary |
|---|---|---|---|---|---|
| Restart inside the same pod (#3728) and its fix (#3774) | A restarted engine's old index entries stay until its first event batch, and the gateway routes on them; the fix (#3774) removes the window | **1**: over-estimate after each in-place restart, in 3 of 3 runs<br>**18 of 18 vs 0 of 18**: runs with a request routed on stale entries after a restart, base against the fix; in 6 of the fix's 18, no request reached a restarted pod (36 runs) | `5eb34877ee63`, `1ec8682d404d`, `c0aa8a82577b` | local kind cluster, two vLLM 0.34.0 CPU engines, no GPU (details in the summary) | [`results/restart/summary.md`](results/restart/summary.md) |
| Cache eviction, and a reset of an awake, idle engine's cache | Eviction leaves the gateway's view correct; a prefix-cache reset of an awake, idle engine leaves one stale over-estimate per reset | **24 of 24**: eviction probes where the gateway's score equalled the engine's hit (3 runs)<br>**3 of 3**: runs where a reset of an awake, idle engine's cache left exactly 1 over-estimate (3 runs) | `1d3b1b005a06` | local kind cluster, two vLLM 0.34.0 CPU engines, no GPU (details in the summary) | [`results/eviction/summary.md`](results/eviction/summary.md) |
| Lost KV events | Blackouts the connection notices are repaired from the engine's buffer or end in a cleared view; a half-open subscription is never noticed | **9 of 9**: noticed blackouts, connection reopened by the second 0.5 s poll, ≤ 0.62 s after polling began, not a reconnect time (9 runs)<br>**12 of 24**: probes over-estimated under a half-open subscription, which the gateway never noticed (3 runs) | `1d3b1b005a06` | local kind cluster, two vLLM 0.34.0 CPU engines, no GPU (details in the summary) | [`results/lost-events/summary.md`](results/lost-events/summary.md) |
| The cost of a wrong route | On an idle engine, a request routed to a pod without its prefix waits for its prefill; the extra wait grows a little faster than linearly with length | **104 ms → 2.44 s**: L4: median of per-pair cold-minus-warm TTFT differences at 512 and 8,192 tokens of prefix (1 run)<br>**27 ms → 0.60 s**: A100-80GB: likewise (1 run) | none: no gateway in the path | one vLLM 0.34.0 engine on a Modal NVIDIA L4, one on an NVIDIA A100 80GB; no gateway (details in the summary) | [`results/wrong-route/summary.md`](results/wrong-route/summary.md) |
| Validation on GPU engines | The laptop's restart, eviction and reset results hold on L4 GPUs; only the fixed gateway ran, the restart was a stand-in's, async scheduling not read | **9 of 9**: runs valid on two vLLM engines on Modal NVIDIA L4 GPUs (restart, evict, evict-reset; seeds 0-2 each); no spare seed used (9 runs) | `1d3b1b005a06` | two vLLM engines on Modal NVIDIA L4 GPUs; the gateway on the local kind cluster (details in the summary) | [`results/gpu-validation/summary.md`](results/gpu-validation/summary.md) |
| Routing cost against fleet size | Scoring all pods: time grew 1.18× and 1.21× the pods' growth (least-request, load-balance); the default least-request path is nearly flat above 512 | **14.1 → 4,251.9 µs**: per decision at 16 and 4,096 ready pods (256× the pods), every pod scored (least-request) (n = 10 per size)<br>**253.7 µs**: at 4,096 ready pods on the default path (K=64), 16.8× less than every pod scored (n = 10) | `1d3b1b005a06` with `bench/fleet-sizes.patch` | Apple M4, 10 CPUs, 16 GiB, macOS 27.2.1; upstream's in-process Go benchmarks: no cluster, no running gateway, no KV-event sync in the end-to-end cases | [`results/fleet-bench/table.md`](results/fleet-bench/table.md) |
| Optimisation: #3818's first change | #3818's first change (#3828: parse bucket bounds twice per export, not four times) makes a scrape cheaper and leaves the gateway's export unchanged | **-5.36% to -5.22%** time, **-6.48% to -6.31%** bytes per scrape at GOMAXPROCS 1, 2, 4 (p = 0.000, n = 10 each)<br>**2 of 2 states valid, 0 differences**: the gateway's export of engine histograms, base vs head (1 session) | `5303a54b2313` (base) against the head: `4d8f5a264249` (scrape) and `f93b23110d03` (export), two commits with the same tree (`WORKLOG.md`, 2026-12-12) | GCP n2-standard-8 (Intel Ice Lake, 4 CPUs online, 1 thread per core: SMT off, 31.4 GiB) for the scrape; local kind cluster (arm64, Kubernetes v1.32.0) with two vLLM CPU engines (vllm/vllm-openai-cpu:v0.34.0-arm64) for the export | [`results/scrape/pr12/m1-compare.txt`](results/scrape/pr12/m1-compare.txt)<br>[`results/scrape/pr12/m1-table.md`](results/scrape/pr12/m1-table.md)<br>[`results/gateway-export/pr12/table.md`](results/gateway-export/pr12/table.md) |

<!-- results-table:end -->

Each summary cites the `WORKLOG.md` lines its numbers come from as `WORKLOG.md@<commit>:<line>`, the line in that commit's version (`git show <commit>:WORKLOG.md`): new entries go on top and move the lines of later versions. The run files behind the first five rows stay in `runs/`, which is not committed. Figures: [`docs/figures/`](docs/figures/) (the cost of a wrong route) and [`results/fleet-bench/fleet-routing.png`](results/fleet-bench/fleet-routing.png).

## Upstream contributions

| Issue | Pull request | Status |
|---|---|---|
| [vllm-project/aibrix#3728](https://github.com/vllm-project/aibrix/issues/3728): an engine that restarts in place keeps its old prefixes in the KV-sync index until it serves a request | [vllm-project/aibrix#3774](https://github.com/vllm-project/aibrix/pull/3774): purge the prefix index when a container restarts in place | Issue accepted 2026-12-04; pull request merged 2026-12-07 as `4aa5a934`, and the issue closed the same day |
| [vllm-project/aibrix#3818](https://github.com/vllm-project/aibrix/issues/3818) (RFC): remove repeated bucket parsing, label rebuilds and re-parsing of unchanged families from pod metric scrapes | [vllm-project/aibrix#3828](https://github.com/vllm-project/aibrix/pull/3828): parse histogram bucket bounds twice per export instead of four times, the RFC's first change.<br>[vllm-project/aibrix#3893](https://github.com/vllm-project/aibrix/pull/3893): merge one-engine metric series without copying their values, its second change.<br>[vllm-project/aibrix#3973](https://github.com/vllm-project/aibrix/pull/3973): build metric labels without a map and pass gauge label values through, its third change.<br>[vllm-project/aibrix#3993](https://github.com/vllm-project/aibrix/pull/3993): skip parsing metric families unchanged since a pod's last scrape, its fourth change | RFC accepted (`triage/accepted`) 2026-12-10 and closed 2026-12-29, after the merges below. The fourth change's pull request was opened 2026-12-23 at `f7cc36a8` and merged 2026-12-28 as `d0218f20`, after two review rounds; its numbers are in `results/scrape/pr4/`, measured at its first commit `457177cf`, and in `results/gateway-export/pr4/`. A test-only pull request, [vllm-project/aibrix#4082](https://github.com/vllm-project/aibrix/pull/4082), then took the reference copies out of the tests of the first two changes; it was opened 2026-12-29 and merged the same day as `61db396e`. The third change's pull request was opened 2026-12-22 at `aa91798f` and merged the same day as `46008965`, after one review round. The maintainer asked for simpler tests; `e40889ef` has them, and it is the version that was merged. It is a simpler change than the cache the RFC names, as agreed on the issue on 2026-12-19; its numbers at `e40889ef` are in `results/scrape/pr31/` and `results/gateway-export/pr31/`, and those at `aa91798f` in `results/scrape/pr3/` and `results/gateway-export/pr3/`. The second change's pull request was opened 2026-12-16 at `018cc673` and merged the same day as `41c10195`, after one review round. The maintainer found the change correct and suggested a sentence in a doc comment; `299e046c` added it, without a change of code. The numbers, measured at `018cc673`, are in `results/scrape/pr2/` and `results/gateway-export/pr2/`. The first change's was opened 2026-12-11 and merged 2026-12-13 as `c099b00e`, after two review rounds. Its first head, `90497457`, parsed the bounds once per export, through a second code path. The maintainer who accepted the RFC asked whether a gain of a few percent per scrape is worth that path and proposed a smaller variant. Measured against that first head, the variant took +0.74 to +1.25 % time per scrape, with no significant change in bytes or allocations (`results/scrape/pr11/m1-compare.txt`). The maintainer then asked for the variant with the slice's capacity preallocated, and for the title, commit message and description to say that an export parses twice, not once. That version, `f93b2311`, was pushed on 2026-12-12, then approved and merged. Row 7 of the results measures it |

States read from GitHub's API on 2026-12-23T02:55Z; dates and times in UTC.

## Reproducing

Prerequisites:

- An arm64 host (the engine image is `vllm/vllm-openai-cpu:v0.34.0-arm64`), with about 10 GiB of memory for Docker: with two engines, each using about 2.7 GiB, the node used about 8.3 of 9.7 GiB (`docs/design.md`, section 5.1).
- Docker Desktop, kind, kubectl, make and [uv](https://docs.astral.sh/uv/).
- An AIBrix checkout in `../aibrix` at the pinned commit `1d3b1b005a06`, upstream main on 2026-12-07, which contains the #3728 fix. `cluster/up.sh` refuses any other commit and a checkout with local changes. Earlier results ran at earlier pins: those from before the cluster was rebuilt on 2026-12-04 (the restart window of 2026-12-01 among them) at `5eb34877ee63`, and those from then until 2026-12-07 on a cluster installed at `1ec8682d404d`, the base of the fix (the #3728 verification swapped only the gateway image: base `1ec8682d` against the fix `c0aa8a82`). `AIBRIX_COMMIT=<commit> cluster/up.sh`, with `../aibrix` checked out at that commit, builds such a cluster again.

```bash
git -C ../aibrix checkout 1d3b1b005a06
```

The harness's own tests need no cluster:

```bash
uv run pytest
```

The results table is made from committed files only, and `--check` exits 1 when the README's block differs. Each summary of the first five rows is made from its run files under `runs/`: the command stops naming any that is missing, and overwrites an existing summary only with `--force` (`harness/wrapup/__main__.py`).

```bash
uv run python -m harness.wrapup readme
uv run python -m harness.wrapup readme --check
uv run python -m harness.wrapup summary <restart|eviction|lost-events|wrong-route|gpu-validation>
```

The commands of each experiment follow, in the order of the table. Each is taken from the `WORKLOG.md` entry named with it or from the module's docstring.

Local cluster: kind, the AIBrix control plane, and three mocked vLLM engines. `cluster/up.sh` builds the images at the pin, tagged with its full SHA and `nightly`, and `kind` makes `kind-aibrix-rf` the current kubectl context, which the commands below use.

```bash
cluster/up.sh
```

```bash
cluster/smoke.sh
```

Two vLLM CPU engines that publish KV events, with KV-event sync turned on in the gateway (the setup of `docs/design.md`, section 5.1):

```bash
cluster/vllm/up.sh
```

**Restart inside the same pod (#3728) and its fix.** Needs the local cluster with the vLLM engines.

- The restart window (`WORKLOG.md`, 2026-12-01), on the cluster of that day at `5eb34877ee63`, the pin until 2026-12-04, seeds 0 to 2. The cluster has not been built at that commit since 2026-12-04, so the first command is not tested since then:

  ```bash
  cluster/down.sh && git -C ../aibrix checkout 5eb34877ee63 && AIBRIX_COMMIT=5eb34877ee63 cluster/up.sh && cluster/vllm/up.sh
  uv run python -m harness.scenario restart_container --seed <n>
  uv run python -m harness.scenario burst --seed <n>
  uv run python -m harness.summarize <run files>
  ```

- `repro/engine-restart-window/reviewer.sh`: one in-place engine restart and the gateway's routing before and after it. It needs auto-blend at its defaults, which `cluster/vllm/up.sh` turns off, so switch the gateway first:

  ```bash
  kubectl apply -k cluster/aibrix-kvsync-blend --server-side --force-conflicts && kubectl -n aibrix-system rollout status deployment/aibrix-gateway-plugins
  ```

  Its header says what to expect. It was written before the fix was merged, so the behaviour it labels "main" is the base `1ec8682d`'s; AIBrix main includes the fix since 2026-12-07.
- `repro/engine-restart-window/run-unit-test.sh ../aibrix`: the reproduction as a Go test (`TestReproEngineRestartInPlacePurgesPrefixes`), run in Docker because it needs libzmq. It fails at `1ec8682d`, without the fix. At the pin, which contains the fix, it is expected to pass (by reading; not run there).
- The verification of the fix (`docs/design.md`, section 5.7): one arm per gateway image, then the table. The arms ran `aibrix/gateway-plugins:<full SHA>` images of the base `1ec8682d` and of the pull request's head `c0aa8a82`, on a cluster installed at the base. `up.sh` reuses an existing cluster without rolling its Deployments out again, so delete the current one first; then build the first image and that cluster, and add the engines:

  ```bash
  cluster/down.sh && git -C ../aibrix checkout 1ec8682d404d && AIBRIX_COMMIT=1ec8682d404d cluster/up.sh && cluster/vllm/up.sh
  ```

  For the second, fetch the head, build it, and return to the base:

  ```bash
  git -C ../aibrix fetch https://github.com/vllm-project/aibrix.git pull/3774/head && git -C ../aibrix checkout c0aa8a82577beba12ca0d7031c883a85d8244ccf && make -C ../aibrix docker-build-gateway-plugins IS_MAIN_BRANCH=false && git -C ../aibrix checkout 1ec8682d404d
  ```

  ```bash
  uv run python -m harness.arm --gateway-image <tag> --out runs/arm-<name>
  ```

  ```bash
  uv run python -m harness.summarize runs/arm-<name>/2026*.jsonl
  ```

  `harness/arm.py` names the gateway configuration each arm needs, and `cluster/gateway-image.sh` switches the gateway image.

**Cache eviction, and a reset of an awake, idle engine's cache** (`WORKLOG.md`, 2026-12-07, "Eviction results"; `harness/evict.py`). Needs the local cluster with the vLLM engines; each run recreates the engine pods. Seeds 0 to 2 of each scenario:

```bash
kubectl apply -k cluster/vllm-evict
kubectl apply -k cluster/aibrix-kvsync-blend-v5 --server-side --force-conflicts
uv run python -m harness.evict <evict|evict-reset> --seed <s> --out runs/evict
uv run python -m harness.evict table runs/evict/*Z-evict.jsonl runs/evict/*Z-evict-reset.jsonl
```

Afterwards put the engines and the gateway back as `cluster/vllm/up.sh` leaves them (`cluster/vllm/vllm.yaml`, `cluster/aibrix-kvsync`). The reset's minimal reproduction, with the setup of `WORKLOG.md`, 2026-12-07, "The reset gap": `KCTX=kind-aibrix-rf MODE=<stale|control> repro/reset-idle-engine/repro.sh`.

**Lost KV events** (`WORKLOG.md`, 2026-12-08, "Lost events", "The half-open subscription: minimal reproduction" and "... arises from a network partition"; `harness/lost.py`). Needs the local cluster with the vLLM engines, set up as for eviction (the two `kubectl apply` lines above). Seeds 0 to 2 of each scenario:

```bash
uv run python -m harness.lost <blackout-idle|blackout-reveal|blackout-noreplay|halfopen> --seed <s> --out runs/lost
uv run python -m harness.lost table runs/lost/*.jsonl
```

The half-open subscription's reproductions run on the engines of `cluster/vllm/vllm.yaml` with the gateway on `cluster/aibrix-kvsync-blend-v5`, restarted before each run as the script's header says; three runs of each mode, alternating:

```bash
KCTX=kind-aibrix-rf MODE=<halfopen|control> repro/halfopen-subscriber/repro.sh
KCTX=kind-aibrix-rf MODE=<partition|partition-control> repro/halfopen-subscriber/repro.sh
```

**The cost of a wrong route** (`WORKLOG.md`, 2026-12-08, "The cost of a wrong route"; `harness/modal_ttft.py`). Needs Modal (one GPU container per run); no cluster and no gateway. `--figures` makes the two figures in `docs/figures/`:

```bash
uv run python -m harness.modal_ttft run --gpu <L4|A100-80GB> --out runs/ttft
uv run python -m harness.modal_ttft report <L4 run file> <A100 run file> --figures docs/figures/wrong-route-cost
```

**Validation on GPU engines** (`WORKLOG.md`, 2026-12-08, "Validation on GPU engines"; `harness/modal_validate.py`). Needs Modal (two L4 engines) and the local cluster, with the gateway on `cluster/aibrix-kvsync-blend-v5` and the local CPU engines scaled to 0 during the session. The laptop files of the table are the six eviction runs and the three V1 `restart_container` runs of `runs/arm-h2/` (06:50Z to 06:53Z, not the three `[sidecar]` runs of 07:45Z; listed in `harness/wrapup/gpu.py`):

```bash
uv run python -m harness.modal_validate smoke --out runs/gpu-smoke
uv run python -m harness.modal_validate runs --out runs/gpu-validate
uv run python -m harness.modal_validate table --laptop <laptop run files> --gpu runs/gpu-validate/*.jsonl
```

**Routing cost against fleet size** (`WORKLOG.md`, 2026-12-08, "Routing cost against fleet size"; the script's header). Needs a Mac on AC power, uv and Go (the script fetches go1.22.6 and `benchstat`), and no cluster: the script stops the kind node while it runs and starts it again. It exports the pin from `../aibrix` with `git archive` and applies `bench/fleet-sizes.patch`; the second command makes the table and the figure again from the committed `benchstat.csv`:

```bash
bench/run-fleet-bench.sh
uv run python -m harness.fleetbench results/fleet-bench
```

**Optimisation: #3818's first change** (`WORKLOG.md`, 2026-12-11, "#3828: the variant measured", and 2026-12-12, "#3828: the cluster check at the new head passed"). The base is `5303a54b`. The scrape was measured at `4d8f5a26` and the export checked at `f93b2311`, the head of #3828: two commits with the same tree, so the code is the same file for file. Neither is on upstream main. The base and the head must be in the AIBrix checkout; the scrape measurement needs `4d8f5a26` there too:

```bash
git -C ../aibrix fetch https://github.com/vllm-project/aibrix.git pull/3828/head
```

`4d8f5a26` is on the branch `exp-3828-v2` of the pull request's fork (the branch's name there has a prefix, left out here). With that branch fetched too, `git -C ../aibrix diff 4d8f5a26 f93b2311` prints nothing. The results of the first head, `90497457`, stay in `results/scrape/pr1/` and `results/gateway-export/pr1/`.

- The scrape measurement needs a rented GCP `n2-standard-8` VM (Debian 12) created with `--threads-per-core=1` (SMT off, so 4 CPUs online; `bench/vm/bootstrap.sh` stops otherwise). On the laptop, `bench/make-scrape-bundle.sh pr pr12 <base> <head> <head url>` makes the bundle, with the full hashes of `5303a54b` and `4d8f5a26` and the fork's URL; on the VM, `bench/vm/bootstrap.sh m1` from the bundle runs it; back on the laptop the archive is imported, and the table regenerates from the placed run directories:

  ```bash
  uv run python -m harness.scrapeimport runs/<archive>.tar.gz
  uv run python -m harness.scrapebench pr-table results/scrape/pr12/m1-5303a54b results/scrape/pr12/m1-4d8f5a26
  ```

- The live-cluster evidence needs the local cluster with the vLLM engines, and the gateway images of `5303a54b` and `f93b2311` built in the AIBrix checkout with `make docker-build-gateway-plugins IS_MAIN_BRANCH=false`. One session reads S0 under the base's image and then the head's, sends the requests, and reads S1 under the head's and then the base's (`harness/gatewayexport.py`):

  ```bash
  uv run python -m harness.gatewayexport read --session runs/gwexport-2 --state <S0|S1> --arm <base|head> --tag <commit>
  uv run python -m harness.gatewayexport requests --session runs/gwexport-2
  uv run python -m harness.gatewayexport table --session runs/gwexport-2 --out results/gateway-export/pr12
  ```

Four other leads, reproduced but not filed (`WORKLOG.md`, 2026-12-03): `repro/kv-sync-guide-config/`, `repro/inplace-fallback/`, `repro/vllm-kv-event-flags/` and `repro/mock-tokenize-empty-prompt/`, each run with its `repro.sh`.

Delete the cluster when done:

```bash
cluster/down.sh
```

## Verification

- `uv run pytest` needs no cluster and runs in CI on every push to `main` and on every pull request (`.github/workflows/ci.yml`). It covers the harness's comparisons and run checks, and `tests/test_wrapup_readme.py` fails when the README's results block differs from what `harness.wrapup readme` makes from the committed files; it needs no `runs/`.
- Each summary under `results/` is made by calling the harness functions that made its numbers when they were reported. A number stays in a summary's headline only if it equals the value `WORKLOG.md` reports; otherwise it is left out and named under the summary's differences. A run that fails its validity checks is left out of every count and named. A summary is written only after the privacy check of the other placed results passes on it (`harness/wrapup/`). With `runs/` present and `WORKLOG.md` committed, `tests/test_wrapup_committed.py` recomputes each summary from its run files and compares it with the committed one, ignoring only the `WORKLOG.md@<commit>:<line>` citations.
- Restart: the burst runs of 2026-12-01 passed both consistency checks in all three runs (each request's `cached_tokens` and each pod's sum against the engines' counter deltas). They predate the fresh-prefix check (`harness.scenario.fresh_check`, `ce891e7`, 2026-12-02): in them the first warm request of 4, 12 and 12 of the 12 prefixes already reused cached blocks, left in the engines' caches before the run, so today's burst rule, which counts a run only if no prefix is stale, would count none of them. Their numbers are reported as stored; the restart summary says so. Each run file of the #3728 verification records the gateway image and image ID, the pod states around the fault, and a verification row; a run counts only if its checks pass (`docs/design.md`, sections 5.7 and 5.8), and `harness.summarize` shows each run's checks next to its counts. The fix was compared with its base on the same cluster, with only the gateway image different, 3 runs per scenario on each image. The summary prints the verification table again and finds it in `WORKLOG.md` as printed.
- The fix's regression test, `TestManagerPodUpdateContainerRestart` in AIBrix's `pkg/kvevent/manager_update_subscription_test.go`, fails at the base for the expected reason (`purges = []`) in its three restart cases and passes with the fix.
- Eviction: all six runs valid by `harness.evictcheck`; on every request the subscriber's record of the serving pod equalled the engine's `cached_tokens`. The summary recomputes each run's result and validity, finds them equal to the stored rows, and finds `harness.evict table`'s output in `WORKLOG.md` verbatim.
- Lost events: all twelve runs valid; the subscriber received every batch of both engines, and no rule was left in the victim's namespace. The reproductions stop as inconclusive on the checks their script lists, and each ran beside a control mode. The summary recomputes each run's result, finds it equal to the stored row, and finds every row of `harness.lost table` in `WORKLOG.md`.
- The cost of a wrong route: both runs valid by `harness.ttft.validity`: every cold request reused 0 tokens, every warm one exactly the full blocks of its common prefix, every timed request found the engine idle, and no request was preempted; each length has its record of the engine counters, which rose by exactly the 95 requests sent. The two runs predate the preflight check that the engine's `/metrics` has the running, waiting and preemption series (`d08050e`), and a missing series reads as 0 (`parse_prometheus`, `harness/cluster.py`), so "idle" and "not preempted" rest on series that the run files cannot show were present. The summary recomputes `harness.ttft.summarize` and finds it equal to what each run file stored.
- Validation on GPU engines: a run counts only if both its verification row and its `modal_check` row pass; 9 of 9 did. The summary recomputes `harness.modal_validate.table` and finds it equal to the saved table and in `WORKLOG.md`.
- Routing cost against fleet size: 10 rounds, each running every case once; medians with 95 % confidence intervals from `benchstat`, all within ± 6 %; no thermal warning in any round. A web browser stayed open, against the protocol.
- Scrape measurement: the import checks the archive and its checksums, each run's files and its floor of 2,000 profile samples, and the placed files for private strings; it ran in a clean clone, and the table regenerates byte for byte from the placed run directories (`results/scrape/pr12/`). No placed file holds a user name, a home path, a login or an address.
- Live-cluster evidence: both states met every rule of a valid state in `docs/design.md`, section 5.20, including the rule that every engine page holds histogram lines; no read of the gateway's page failed; a second reduction of the four readings, by line prefix and regular expressions, gives the four placed files byte for byte, and the table made again from the session equals the placed one (`results/gateway-export/pr12/`). No placed file holds a user name, a home path, a login or a host name. The scrape's commit and the export's have the same tree; `harness.wrapup readme` refuses any other pair of heads.
- The checkpoint 2 entries of `WORKLOG.md` up to 2026-12-08 were checked against the run files, the result files and AIBrix at the pin, and every reported number was recomputed (`WORKLOG.md`, 2026-12-08, "Corrections to the checkpoint 2 entries"), with one exception found later: the fleet-size entry gives the prefix-cache scorer without the sync index as "193.8 to 300.9" µs, where `results/fleet-bench/table.md` has 300.8 (`WORKLOG.md`, 2026-12-11).
- Every measurement in `WORKLOG.md` states the AIBrix commit, the cluster setup and the number of runs.

## Future work

Whether the gateway's view of each instance's load stays correct.

## License

MIT. See [`LICENSE`](LICENSE).
