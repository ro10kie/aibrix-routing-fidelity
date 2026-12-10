# M3: routing latency while the metric loop runs (m3-20865462)

Made by `uv run python -m harness.routeloop table results/scrape/m3-20865462` from raw-test.jsonl, raw-sender.jsonl, raw-runner.jsonl, checks.txt, order.txt, stamps/ and meta.txt. docs/design.md, section 5.18.

- measurement: M3, docs/design.md 5.18
- aibrix: 20865462417ca930ba112fea19ce46ed590b743e, fetched from https://github.com/vllm-project/aibrix.git (depth 1), exported with git archive; added pkg/plugins/gateway/zz_rf_route_loop_test.go (sha256 eebd0e0310e01c6d523cf3a1c149367a6596169aab70afc86fdebf549cf293bb), rf-route-sender/clock_linux.go (sha256 8da4377f5b3838d75efa16b170c16d8e6c3a1eccc39a99325bef4542529b317f), rf-route-sender/clock_other.go (sha256 cd56ae2a3b94ada8038747c67d1a39a7f6b210baff4c6fec3d5d589cafda5828), rf-route-sender/main.go (sha256 d45369fb7c3691f733e4f573b1a17c480efd64a3102d47fba14653f3a6d7469d), rf-route-sender/main_test.go (sha256 f3b20b7a0a4f2e1b3d219a8536d1a8904db3d6c02051639727814fc5a5c86516), rf-route-engine/main.go (sha256 df5a1c99cc064dd54e0680e44748b0c73d551fc1bf6b224e1acaf26777ac1845), rf-route-engine/main_test.go (sha256 2d284cabde91252e776a8e5c1422d954a5f8b9c98039f790a4597e6693cb9e72)
- harness: b0e73fb3c91ef2dd90e67922483f93c5bb446a9b
- verdict script: harness/routeloop.py d62f78d39cdeacc3be93277a2134493bf919199c68473e72329039627d0aa0b2 at b0e73fb3c91ef2dd90e67922483f93c5bb446a9b
- payload: upstream sample pkg/metrics/testdata/vllm_metrics.txt, 62725 bytes, 657 lines, sha256 b6120c7923c6d6cba6116b0c49f2bd28e42812e3a5fc44ce3e352a28c2baf9d5
- served: the payload as one engine's /metrics on 64 ports, pod i on port 18000+i; a window's pods are the first <pods> ports; no delay; in the off and p1 arms the engine closes the window's ports at t0+5 s (POST /close) and the runner reopens them in the drain
- engine encoding: plain (the payload is never compressed, although the gateway's client asks for gzip)
- go: go version go1.22.6 linux/amd64; GOTOOLCHAIN=go1.22.6, GOFLAGS=-modcacherw, CGO_ENABLED=0, -trimpath
- binary: 20865462 gateway.test go1.22.6, sha256 acffc281a421a6df69c23caa42e9e06eaa7ee676fc350619e1533cfa7b0ff046; route-sender go1.22.6, sha256 40c5aad5a03e6fe983a96b647951369ee77addc14118a41f46e4270ab8624805; route-engine go1.22.6, sha256 0fc4c119e00ea5433032a324791f65ecbc9f5f256eb3a764890361d43b0e91d2
- machine: Intel(R) Xeon(R) CPU @ 2.60GHz (family 6, model 106, stepping 6), 4 CPUs online, 1 thread(s) per core, 31.4 GiB
- os: Debian GNU/Linux 12 (bookworm)
- kernel: Linux 6.1.0-57-cloud-amd64 x86_64
- gce: n2-standard-8, us-central1-a, cpu platform Intel Ice Lake, image debian-cloud/debian-12-bookworm-v20261202
- cpuidle: driver none, governor menu, cpu1 states: none
- clock source: tsc
- layout: the test on CPUs 1-3 (taskset -c 1-3) inside a transient scope rf-m3-<window> (systemd-run --scope) with CPUQuota=100% or 200% and CPUQuotaPeriodSec=100ms, as the user (uid 1000, not 0); GOMAXPROCS from automaxprocs; the sender at SCHED_FIFO 50 (sudo -n chrt -f -a -p 50), the fake engine, Redis and this runner on CPU 0
- cfs bandwidth slice us: 5000
- redis: Redis server v=7.0.15 sha=00000000:0 malloc=jemalloc-5.3.0 bits=64 build=ae4d7c971a948f0; arguments --port 6379 --bind 127.0.0.1 --save '' --appendonly no --daemonize no --dir <tmpfs> --logfile ''; on CPU 0 as the user; Debian's redis-server.service stopped; FLUSHALL before every window
- settings: every arm: REDIS_HOST=127.0.0.1 REDIS_PORT=6379 AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS=50 AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE=character AIBRIX_PREFIX_CACHE_BLOCK_SIZE=128 AIBRIX_LOAD_BALANCE_IMBALANCE_MIN_GAP=16 AIBRIX_PREFIX_CACHE_STANDARD_DEVIATION_FACTOR=2 AIBRIX_PREFILL_REQUEST_TIMEOUT=60 AIBRIX_STATESYNC_ENABLED=false AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED=false AIBRIX_PREFIX_CACHE_USE_REMOTE_TOKENIZER=false AIBRIX_LOAD_BALANCE_CAPACITY_WARMUP=0; off and p1 add AIBRIX_ROUTING_METRIC_STALE_THRESHOLD_MS=600000; no other AIBRIX_* variable; not set: GOMAXPROCS, GOGC, GODEBUG, GOMEMLIMIT, POD_NAME; strategy prefix-cache (auto-blended prefix-cache:5,load-balance:4); blacklist off (blacklist.Enabled = false)
- rate: open-loop Poisson, decisions at 16 a second per pod (256, 512, 1024 at 16, 32, 64 pods) and no-op messages at half that, one schedule per cell-round seed; judged t_ack - t_send
- timeline: t0 = the test's ready signal; warm-up to t0+5 s (off and p1: ports closed at t0+5 s); P1's spinner from t0+7.0 s; guard reads at t0+7.05 s and t0+(7.2+C+0.05) s; counted interval [t0+7.2, t0+7.2+C) s, C = 40 s (self-check 5 s); guard band to t0+(7.2+C+0.2) s; drain up to t0+(7.2+C+5.2) s, then sync; one more sync in the warm-up after the K1 checks (warmup_sync_ns)
- seeds: 100000 x case code (main 0, p1 1, selfcheck 2) + round x 10000 + CPUs x 1000 + pods; the three windows of a cell-round and its re-run share one
- order: seed 20261209, order.txt sha256 dbe1f296e9229f238c4d253457c839842b6f1d2453e85077d91bcf86cdcb68da (bench/scrape/route-order.txt)
- klog: stderr to /dev/shm/rf-m3-<window>.log on tmpfs, no reader; start-up lines kept, file removed after each window
- prompt pool: seed 20261209, 4096 prompts, sha256 6128ad432becafc7c28b7b4f0126c355e78ffcc03b8963e8ee261857e62cf205
- journal: /var/log/journal exists: journald writes to disk; sudo, systemd-run and the scope starts write journal entries before t0, whose pages show only in Dirty and Writeback
- kv critical free: the sample's vllm:kv_cache_usage_perc 0.9655 is above 1 - 0.10, so loadBalanceScore is +Inf for every pod and normalizes to 0 in the blend (load_balance.go:215-235): load-balance reads every record but never changes the choice, and a stale record routes as a fresh one
- idle: ok
- unset variables: none
- done: 2026-12-10T14:56:19Z
- klog of the windows (raw-test.jsonl): stderr-file-tmpfs-no-reader

## Verdicts (S3-N (b))

### Primary: decision p99, send to reply

| case | rounds | verdict | median on (ms) | median base (ms) | median d_r (µs) | median q_r | max aa_r (µs) | harness floor (µs) | loop | GC cycles, on / off | GC pause upper bound (ms), on / off | GC assist CPU (s), on / off |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 CPU, 16 pods | 5 | not judged: max aa_r/base_r 0.2686 above 0.20 | 65.776 | 0.685 | 65118.4 | 99.9336 | 199.7 | 113.9 | keeps up | 175 / 9 | 7.060 / 0.332 | 0.629 / 0.001 |
| 1 CPU, 32 pods | 5 | effect | 217.081 | 1.245 | 215854.9 | 177.0609 | 179.3 | 89.1 | does not keep up | 182 / 25 | 7.720 / 0.930 | 1.705 / 0.006 |
| 2 CPUs, 32 pods | 5 | effect | 38.336 | 0.747 | 37574.9 | 51.6245 | 108.8 | 77.1 | partly | 323 / 25 | 26.525 / 1.123 | 1.763 / 0.006 |
| 2 CPUs, 64 pods | 5 | effect | 70.804 | 1.536 | 69265.2 | 46.0169 | 154.3 | 61.3 | does not keep up | 300 / 79 | 36.354 / 3.699 | 3.046 / 0.014 |

Bands of the judged primary cases (median p99 d_r):

- 1 CPU, 32 pods: visible (1 ms or more) (median d_r 215854.9 µs, exactly 215854851.5 ns); mostly service time (median service-p99 d_r 198857.8 µs)
  - #3651: 25-30 µs per request, called invisible next to TTFT
- 2 CPUs, 32 pods: visible (1 ms or more) (median d_r 37574.9 µs, exactly 37574903 ns); mostly service time (median service-p99 d_r 20315.6 µs)
  - #3651: 25-30 µs per request, called invisible next to TTFT
- 2 CPUs, 64 pods: visible (1 ms or more) (median d_r 69265.2 µs, exactly 69265199.5 ns); mostly service time (median service-p99 d_r 54945.1 µs)
  - #3651: 25-30 µs per request, called invisible next to TTFT

### Secondary (judged, labelled secondary)

| case | quantity | rounds | verdict | median on | median base | median d_r | median q_r | max aa_r | GC cycles, on / off | GC pause upper bound (ms), on / off | GC assist CPU (s), on / off |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 CPU, 16 pods | decision p50 (µs) | 5 | not judged: max aa_r/base_r 0.2507 above 0.10 | 8271.1 | 382.5 | 7909.1 | 22.4110 | 98.3 | 175 / 9 | 7.060 / 0.332 | 0.629 / 0.001 |
| 1 CPU, 16 pods | decision share above 1 ms | 5 | not judged: max aa_r 0.129 % above 0.100 % | 66.492 % | 0.404 % | 65.969 % | n/a | 0.129 % | 175 / 9 | 7.060 / 0.332 | 0.629 / 0.001 |
| 1 CPU, 16 pods | decision share above 2 ms | 5 | effect | 63.875 % | 0.189 % | 63.634 % | n/a | 0.069 % | 175 / 9 | 7.060 / 0.332 | 0.629 / 0.001 |
| 1 CPU, 32 pods | decision p50 (µs) | 5 | not judged: max aa_r/base_r 0.1656 above 0.10 | 129564.9 | 355.1 | 129178.9 | 366.3238 | 64.8 | 182 / 25 | 7.720 / 0.930 | 1.705 / 0.006 |
| 1 CPU, 32 pods | decision share above 1 ms | 5 | not judged: max aa_r 0.161 % above 0.100 % | 100.000 % | 1.203 % | 98.787 % | n/a | 0.161 % | 182 / 25 | 7.720 / 0.930 | 1.705 / 0.006 |
| 1 CPU, 32 pods | decision share above 2 ms | 5 | effect | 100.000 % | 0.570 % | 99.430 % | n/a | 0.054 % | 182 / 25 | 7.720 / 0.930 | 1.705 / 0.006 |
| 2 CPUs, 32 pods | decision p50 (µs) | 5 | effect | 5496.9 | 380.8 | 5127.6 | 14.8841 | 33.7 | 323 / 25 | 26.525 / 1.123 | 1.763 / 0.006 |
| 2 CPUs, 32 pods | decision share above 1 ms | 5 | not judged: max aa_r 0.143 % above 0.100 % | 66.406 % | 0.610 % | 65.762 % | n/a | 0.143 % | 323 / 25 | 26.525 / 1.123 | 1.763 / 0.006 |
| 2 CPUs, 32 pods | decision share above 2 ms | 5 | effect | 62.009 % | 0.192 % | 61.792 % | n/a | 0.059 % | 323 / 25 | 26.525 / 1.123 | 1.763 / 0.006 |
| 2 CPUs, 64 pods | decision p50 (µs) | 5 | effect | 31351.4 | 436.1 | 30910.6 | 72.1082 | 33.8 | 300 / 79 | 36.354 / 3.699 | 3.046 / 0.014 |
| 2 CPUs, 64 pods | decision share above 1 ms | 5 | not judged: max aa_r 0.352 % above 0.100 % | 99.966 % | 2.072 % | 97.886 % | n/a | 0.352 % | 300 / 79 | 36.354 / 3.699 | 3.046 / 0.014 |
| 2 CPUs, 64 pods | decision share above 2 ms | 5 | not judged: max aa_r 0.127 % above 0.100 % | 99.794 % | 0.527 % | 99.267 % | n/a | 0.127 % | 300 / 79 | 36.354 / 3.699 | 3.046 / 0.014 |

### N1, A/A: the two off windows of each round

| case | quantity | median aa_r | max aa_r | max aa_r/base_r |
|---|---|---|---|---|
| 1 CPU, 16 pods | decision p99 (µs) | 30.6 | 199.7 | 0.2686 |
| 1 CPU, 32 pods | decision p99 (µs) | 111.1 | 179.3 | 0.1440 |
| 2 CPUs, 32 pods | decision p99 (µs) | 24.3 | 108.8 | 0.1430 |
| 2 CPUs, 64 pods | decision p99 (µs) | 98.7 | 154.3 | 0.1035 |
| 1 CPU, 16 pods | decision p50 (µs) | 24.3 | 98.3 | 0.2507 |
| 1 CPU, 16 pods | decision share above 1 ms | 0.039 % | 0.129 % | 0.2778 |
| 1 CPU, 16 pods | decision share above 2 ms | 0.030 % | 0.069 % | 0.2979 |
| 1 CPU, 32 pods | decision p50 (µs) | 3.9 | 64.8 | 0.1656 |
| 1 CPU, 32 pods | decision share above 1 ms | 0.106 % | 0.161 % | 0.1202 |
| 1 CPU, 32 pods | decision share above 2 ms | 0.044 % | 0.054 % | 0.0926 |
| 2 CPUs, 32 pods | decision p50 (µs) | 10.8 | 33.7 | 0.0890 |
| 2 CPUs, 32 pods | decision share above 1 ms | 0.063 % | 0.143 % | 0.2292 |
| 2 CPUs, 32 pods | decision share above 2 ms | 0.044 % | 0.059 % | 0.3333 |
| 2 CPUs, 64 pods | decision p50 (µs) | 11.4 | 33.8 | 0.0790 |
| 2 CPUs, 64 pods | decision share above 1 ms | 0.115 % | 0.352 % | 0.1708 |
| 2 CPUs, 64 pods | decision share above 2 ms | 0.087 % | 0.127 % | 0.2444 |
| P1, 1 CPU, 16 pods | decision p99 (µs) | 15.2 | 87.1 | 0.1210 |

## P1, a known delay (1 CPU, 16 pods, loop off, 5 ms spin every 50 ms)

- verdict at decision p99 over 5 complete rounds: effect
- median d_r 4785.7 µs (exactly 4785673 ns), median q_r 8.2490; passes with an effect and median d_r of at least 2 ms
- P1: **pass**
- spinner p1-r1-c1-p16-w3: 808 bursts (expected 808), 5.000 ms spun per burst, latest wake-up 13.904 ms after its start; 5 ms every 50 ms as specified: yes (recorded only)
- spinner p1-r2-c1-p16-w1: 808 bursts (expected 808), 5.000 ms spun per burst, latest wake-up 8.968 ms after its start; 5 ms every 50 ms as specified: yes (recorded only)
- spinner p1-r3-c1-p16-w3: 808 bursts (expected 808), 5.001 ms spun per burst, latest wake-up 7.082 ms after its start; 5 ms every 50 ms as specified: yes (recorded only)
- spinner p1-r4-c1-p16-w2: 808 bursts (expected 808), 5.000 ms spun per burst, latest wake-up 10.725 ms after its start; 5 ms every 50 ms as specified: yes (recorded only)
- spinner p1-r5-c1-p16-w3: 808 bursts (expected 808), 5.000 ms spun per burst, latest wake-up 16.852 ms after its start; 5 ms every 50 ms as specified: yes (recorded only)
- gate p1-r1-c1-p16: pass, d_1 = (2 p1 - off1 - off2)/2 = 4702.7 µs (2 d_1 = 9405348 ns in checks.txt, recomputed equal)

## Position check (reported, not a gate)

- decision p99, first off window against the last, over 20 complete main cell-rounds: first higher 10, last higher 10, ties 0 (dropped); two-sided sign test p = 1 = 1.0000

## Decisions, send to reply, per window: median (lowest to highest) over the arm's windows in complete rounds

| case | arm | windows | p50 (ms) | p99 (ms) | share > 1 ms | share > 2 ms | max (ms) | n | p99.9 (ms), n >= 20,000 |
|---|---|---|---|---|---|---|---|---|---|
| 1 CPU, 16 pods | on | 5 | 8.271 (7.944 to 8.571) | 65.776 (61.279 to 71.138) | 66.492 % (65.626 % to 67.029 %) | 63.875 % (63.131 % to 64.392 %) | 91.529 (84.621 to 144.899) | 10151 (10057 to 10315) | n/a (a window under 20,000) |
| 1 CPU, 16 pods | off | 10 | 0.363 (0.340 to 0.441) | 0.668 (0.644 to 0.843) | 0.408 % (0.301 % to 0.547 %) | 0.196 % (0.165 % to 0.266 %) | 4.898 (4.483 to 6.374) | 10151 (10057 to 10315) | n/a (a window under 20,000) |
| 1 CPU, 32 pods | on | 5 | 129.565 (128.354 to 130.089) | 217.081 (214.549 to 222.816) | 100.000 % (99.990 % to 100.000 %) | 100.000 % (99.990 % to 100.000 %) | 333.178 (296.911 to 364.290) | 20657 (20466 to 20711) | 272.462 (267.497 to 281.782) |
| 1 CPU, 32 pods | off | 10 | 0.355 (0.335 to 0.424) | 1.230 (1.134 to 1.396) | 1.211 % (1.111 % to 1.422 %) | 0.571 % (0.497 % to 0.640 %) | 6.308 (4.660 to 7.282) | 20657 (20466 to 20711) | 3.476 (3.275 to 3.831) |
| 2 CPUs, 32 pods | on | 5 | 5.497 (5.100 to 6.198) | 38.336 (37.787 to 40.327) | 66.406 % (65.720 % to 68.911 %) | 62.009 % (61.060 % to 64.698 %) | 57.605 (53.068 to 65.099) | 20581 (20339 to 20709) | 48.369 (48.028 to 49.308) |
| 2 CPUs, 32 pods | off | 10 | 0.382 (0.362 to 0.401) | 0.738 (0.707 to 0.826) | 0.610 % (0.493 % to 0.693 %) | 0.194 % (0.145 % to 0.238 %) | 6.310 (4.098 to 11.784) | 20581 (20339 to 20709) | 2.499 (2.310 to 3.053) |
| 2 CPUs, 64 pods | on | 5 | 31.351 (30.198 to 33.814) | 70.804 (67.980 to 74.599) | 99.966 % (99.949 % to 99.980 %) | 99.794 % (99.767 % to 99.847 %) | 108.668 (94.362 to 123.134) | 40893 (40726 to 41186) | 88.922 (82.250 to 92.464) |
| 2 CPUs, 64 pods | off | 10 | 0.438 (0.411 to 0.455) | 1.555 (1.413 to 1.617) | 2.074 % (1.736 % to 2.248 %) | 0.546 % (0.432 % to 0.594 %) | 7.563 (4.646 to 15.871) | 40893 (40726 to 41186) | 3.099 (2.794 to 3.713) |
| P1, 1 CPU, 16 pods | p1 | 5 | 0.384 (0.379 to 0.413) | 5.456 (5.437 to 5.486) | 11.102 % (10.789 % to 11.493 %) | 8.839 % (8.569 % to 9.299 %) | 10.295 (8.877 to 13.235) | 10295 (10064 to 10489) | n/a (a window under 20,000) |
| P1, 1 CPU, 16 pods | off | 10 | 0.372 (0.344 to 0.408) | 0.671 (0.631 to 0.763) | 0.424 % (0.327 % to 0.514 %) | 0.192 % (0.143 % to 0.287 %) | 5.242 (3.908 to 5.949) | 10295 (10064 to 10489) | n/a (a window under 20,000) |

## Decisions pooled over the arm's windows in complete rounds (descriptive)

| case | arm | windows | n | p99.9 (ms) | max (ms) |
|---|---|---|---|---|---|
| 1 CPU, 16 pods | on | 5 | 50954 | 84.469 | 144.899 |
| 1 CPU, 16 pods | off | 10 | 101908 | 2.761 | 6.374 |
| 1 CPU, 32 pods | on | 5 | 103152 | 272.253 | 364.290 |
| 1 CPU, 32 pods | off | 10 | 206304 | 3.499 | 7.282 |
| 2 CPUs, 32 pods | on | 5 | 102848 | 48.687 | 65.099 |
| 2 CPUs, 32 pods | off | 10 | 205696 | 2.591 | 11.784 |
| 2 CPUs, 64 pods | on | 5 | 204699 | 89.361 | 123.134 |
| 2 CPUs, 64 pods | off | 10 | 409398 | 3.061 | 15.871 |
| P1, 1 CPU, 16 pods | p1 | 5 | 51244 | 5.805 | 13.235 |
| P1, 1 CPU, 16 pods | off | 10 | 102488 | 2.643 | 5.949 |

## No-op messages (reported, not judged)

| case | arm | windows | p50 (ms) | p99 (ms) | max (ms) | n | p99.9 (ms), n >= 20,000 |
|---|---|---|---|---|---|---|---|
| 1 CPU, 16 pods | on | 5 | 3.885 (3.350 to 3.959) | 40.581 (40.013 to 42.238) | 58.273 (55.203 to 123.695) | 5098 (5019 to 5190) | n/a (a window under 20,000) |
| 1 CPU, 16 pods | off | 10 | 0.092 (0.085 to 0.114) | 0.272 (0.248 to 0.304) | 3.784 (1.654 to 4.583) | 5098 (5019 to 5190) | n/a (a window under 20,000) |
| 1 CPU, 32 pods | on | 5 | 16.766 (16.338 to 17.187) | 60.460 (57.470 to 61.312) | 86.185 (81.569 to 129.548) | 10233 (10172 to 10320) | n/a (a window under 20,000) |
| 1 CPU, 32 pods | off | 10 | 0.071 (0.067 to 0.089) | 0.615 (0.496 to 0.694) | 3.717 (3.483 to 5.070) | 10233 (10172 to 10320) | n/a (a window under 20,000) |
| 2 CPUs, 32 pods | on | 5 | 2.703 (2.207 to 3.279) | 27.942 (26.557 to 28.206) | 41.422 (38.042 to 45.204) | 10346 (10197 to 10393) | n/a (a window under 20,000) |
| 2 CPUs, 32 pods | off | 10 | 0.069 (0.063 to 0.077) | 0.244 (0.219 to 0.257) | 3.361 (2.889 to 10.574) | 10346 (10197 to 10393) | n/a (a window under 20,000) |
| 2 CPUs, 64 pods | on | 5 | 12.921 (12.500 to 13.439) | 39.028 (37.233 to 40.679) | 51.817 (50.653 to 56.206) | 20584 (20296 to 20826) | 47.069 (44.532 to 48.405) |
| 2 CPUs, 64 pods | off | 10 | 0.057 (0.051 to 0.061) | 0.761 (0.703 to 0.843) | 3.870 (3.030 to 14.684) | 20584 (20296 to 20826) | 2.044 (1.860 to 2.422) |
| P1, 1 CPU, 16 pods | p1 | 5 | 0.098 (0.094 to 0.107) | 5.089 (5.067 to 5.107) | 9.460 (5.272 to 12.714) | 5091 (5064 to 5189) | n/a (a window under 20,000) |
| P1, 1 CPU, 16 pods | off | 10 | 0.093 (0.085 to 0.104) | 0.271 (0.257 to 0.284) | 4.324 (2.229 to 5.894) | 5091 (5064 to 5189) | n/a (a window under 20,000) |

## Parts at p99, decisions (median over windows of each window's p99)

| case | arm | windows | lag p99 (µs) | delivery p99 (µs) | start p99 (µs) | service p99 (µs) | return p99 (µs) | delay p99 (µs) | end - send p99 (µs) | end - sched p99 (µs) | service > 100 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 CPU, 16 pods | on | 5 | 61.8 (60.6 to 65.9) | 32452.5 (31839.3 to 33403.3) | 22867.4 (20330.8 to 25974.3) | 36909.5 (34395.9 to 38411.9) | 197.4 (182.6 to 257.7) | 36870.9 (34373.5 to 38384.0) | 65569.6 (61267.6 to 70910.7) | 65584.8 (61279.2 to 70975.1) | 0 |
| 1 CPU, 16 pods | off | 10 | 66.4 (61.8 to 80.3) | 161.5 (149.3 to 206.6) | 120.7 (115.3 to 131.4) | 463.5 (438.6 to 565.1) | 75.1 (69.3 to 100.0) | 406.8 (380.6 to 505.6) | 612.4 (587.6 to 779.1) | 663.5 (632.5 to 834.2) | 0 |
| 1 CPU, 32 pods | on | 5 | 55.9 (51.4 to 58.2) | 40927.7 (40334.3 to 41900.5) | 30384.7 (29179.9 to 32140.8) | 199400.2 (196034.0 to 202454.3) | 15243.4 (14260.0 to 15959.9) | 199378.8 (196004.0 to 202433.8) | 216266.0 (214450.5 to 221381.0) | 216282.4 (214455.8 to 221407.3) | 97339 |
| 1 CPU, 32 pods | off | 10 | 54.7 (50.3 to 68.4) | 556.5 (472.4 to 628.1) | 164.3 (154.9 to 187.9) | 540.8 (503.0 to 628.0) | 76.1 (70.5 to 100.3) | 494.1 (456.2 to 578.3) | 1139.8 (1056.4 to 1289.4) | 1163.0 (1071.5 to 1313.4) | 0 |
| 2 CPUs, 32 pods | on | 5 | 53.2 (48.4 to 58.6) | 20462.2 (20225.3 to 20871.4) | 13161.4 (12543.6 to 14740.8) | 20833.6 (19759.6 to 20881.4) | 1205.6 (942.2 to 1683.7) | 20542.8 (19333.7 to 20764.7) | 38040.9 (37463.0 to 39434.3) | 38063.9 (37504.9 to 39445.6) | 0 |
| 2 CPUs, 32 pods | off | 10 | 53.8 (51.7 to 57.8) | 203.0 (191.5 to 211.7) | 44.5 (40.3 to 48.8) | 518.0 (506.7 to 568.8) | 78.2 (74.1 to 87.3) | 465.3 (452.4 to 509.6) | 674.3 (644.8 to 735.2) | 715.0 (684.9 to 780.6) | 0 |
| 2 CPUs, 64 pods | on | 5 | 49.8 (45.9 to 51.8) | 29714.2 (29203.8 to 31102.0) | 20784.6 (19574.7 to 21093.9) | 55671.2 (52597.4 to 58015.5) | 13060.7 (12091.8 to 13919.9) | 54107.3 (51144.2 to 56778.3) | 70000.4 (66456.8 to 73314.9) | 70010.6 (66470.5 to 73347.8) | 8 |
| 2 CPUs, 64 pods | off | 10 | 49.1 (46.3 to 52.6) | 645.6 (572.8 to 661.4) | 109.5 (100.6 to 119.8) | 755.0 (695.1 to 793.6) | 93.7 (79.1 to 103.3) | 703.1 (650.2 to 742.0) | 1467.2 (1338.3 to 1551.1) | 1485.2 (1361.4 to 1566.3) | 0 |
| P1, 1 CPU, 16 pods | p1 | 5 | 64.8 (64.2 to 69.0) | 4572.6 (4568.1 to 4667.4) | 5005.4 (289.2 to 5006.1) | 526.3 (509.7 to 549.9) | 92.0 (77.5 to 121.7) | 483.8 (468.0 to 503.4) | 5401.5 (5371.2 to 5437.5) | 5426.2 (5397.9 to 5461.5) | 0 |
| P1, 1 CPU, 16 pods | off | 10 | 66.0 (62.4 to 72.9) | 160.3 (144.7 to 202.2) | 123.7 (117.0 to 128.3) | 459.6 (441.4 to 508.9) | 74.6 (70.8 to 91.8) | 406.6 (384.7 to 452.6) | 617.8 (579.4 to 692.6) | 665.5 (623.7 to 739.4) | 0 |

## Parts at p99, no-op messages

| case | arm | windows | lag p99 (µs) | delivery p99 (µs) | start p99 (µs) | service p99 (µs) | return p99 (µs) | delay p99 (µs) | end - send p99 (µs) | end - sched p99 (µs) |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 CPU, 16 pods | on | 5 | 62.7 (60.0 to 65.7) | 32933.9 (32616.9 to 34246.3) | 22175.7 (20828.5 to 24986.0) | 0.4 (0.3 to 0.4) | 102.0 (95.6 to 104.3) | 0.0 (0.0 to 0.0) | 40537.2 (39993.6 to 42191.5) | 40553.6 (39999.1 to 42228.1) |
| 1 CPU, 16 pods | off | 10 | 65.9 (61.3 to 79.7) | 167.7 (145.2 to 204.9) | 123.8 (116.7 to 132.2) | 0.2 (0.2 to 0.2) | 74.7 (69.9 to 96.0) | 0.0 (0.0 to 0.0) | 236.2 (215.6 to 257.4) | 279.4 (251.5 to 307.6) |
| 1 CPU, 32 pods | on | 5 | 56.4 (53.5 to 59.2) | 41039.9 (40287.4 to 41608.1) | 30871.7 (28999.5 to 32372.4) | 0.3 (0.3 to 0.4) | 8241.2 (6270.1 to 9962.3) | 0.0 (0.0 to 0.0) | 57943.5 (56124.1 to 58914.8) | 57969.6 (56137.2 to 58933.8) |
| 1 CPU, 32 pods | off | 10 | 54.4 (51.3 to 68.0) | 546.5 (432.9 to 622.2) | 162.7 (147.7 to 173.9) | 0.2 (0.1 to 0.2) | 66.2 (60.8 to 80.2) | 0.0 (0.0 to 0.0) | 597.1 (487.5 to 662.2) | 612.3 (492.6 to 691.4) |
| 2 CPUs, 32 pods | on | 5 | 51.9 (48.0 to 60.3) | 20560.6 (20227.2 to 21116.0) | 12947.5 (12327.1 to 14737.4) | 0.4 (0.3 to 0.4) | 687.0 (346.2 to 1136.3) | 0.0 (0.0 to 0.0) | 27771.2 (26351.3 to 27998.8) | 27777.1 (26363.2 to 28018.1) |
| 2 CPUs, 32 pods | off | 10 | 54.7 (51.3 to 58.0) | 205.3 (188.8 to 215.0) | 44.7 (40.8 to 49.5) | 0.3 (0.3 to 0.3) | 67.2 (63.9 to 73.3) | 0.0 (0.0 to 0.0) | 217.5 (197.7 to 229.8) | 233.7 (215.0 to 244.3) |
| 2 CPUs, 64 pods | on | 5 | 49.9 (45.5 to 52.6) | 29834.7 (29340.6 to 31175.9) | 20705.2 (18941.8 to 21533.7) | 0.3 (0.3 to 0.4) | 6333.2 (5531.8 to 7127.4) | 0.0 (0.0 to 0.0) | 38600.4 (36457.2 to 40240.6) | 38606.2 (36473.5 to 40245.6) |
| 2 CPUs, 64 pods | off | 10 | 49.9 (46.0 to 52.7) | 618.4 (560.6 to 690.4) | 115.5 (102.6 to 123.3) | 0.3 (0.2 to 0.3) | 62.7 (54.7 to 66.8) | 0.0 (0.0 to 0.0) | 730.4 (674.8 to 807.7) | 748.4 (689.5 to 820.7) |
| P1, 1 CPU, 16 pods | p1 | 5 | 64.8 (62.6 to 68.9) | 4561.9 (4424.8 to 4676.2) | 221.8 (185.9 to 5006.9) | 0.2 (0.2 to 0.3) | 77.7 (76.7 to 83.0) | 0.0 (0.0 to 0.0) | 5042.4 (5027.1 to 5052.7) | 5057.1 (5045.5 to 5070.6) |
| P1, 1 CPU, 16 pods | off | 10 | 65.8 (63.5 to 73.8) | 161.4 (148.6 to 179.0) | 120.7 (113.6 to 127.6) | 0.2 (0.2 to 0.3) | 73.4 (70.4 to 81.8) | 0.0 (0.0 to 0.0) | 237.7 (225.2 to 246.7) | 279.4 (261.7 to 288.2) |

## GC by arm (CPU classes are as of the last completed GC before each read)

| case | arm | windows | GC cycles | GC pauses | pause upper bound (ms) | pauses in +Inf bucket | GC CPU (s) | GC assist CPU (s) | all CPU classes (s) | allocated (MB) | allocated objects | live heap (MB) | of it the harness's, at least (MB) | sched latency p99 bucket (µs) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 CPU, 16 pods | on | 5 | 175 (171 to 180) | 350 (342 to 360) | 7.060 (6.761 to 7.251) | 0 (0 to 0) | 4.553 (4.456 to 4.581) | 0.629 (0.604 to 0.674) | 40.140 (40.094 to 40.181) | 8499.2 (8492.6 to 8513.9) | 161664070 (161524476 to 161902067) | 65.5 (58.0 to 67.5) | 12.4 (12.4 to 12.4) | 14680.1 (12582.9 to 14680.1) |
| 1 CPU, 16 pods | off | 10 | 9 (9 to 10) | 18 (18 to 20) | 0.332 (0.306 to 0.377) | 0 (0 to 0) | 0.222 (0.216 to 0.247) | 0.001 (0.001 to 0.002) | 38.549 (37.006 to 42.262) | 374.9 (371.9 to 380.5) | 4988950 (4946563 to 5063801) | 50.7 (50.4 to 50.9) | 12.4 (12.4 to 12.4) | 57.3 (24.6 to 81.9) |
| 1 CPU, 32 pods | on | 5 | 182 (182 to 186) | 364 (364 to 371) | 7.720 (7.414 to 7.923) | 0 (0 to 0) | 6.322 (6.247 to 6.396) | 1.705 (1.636 to 1.732) | 40.220 (40.192 to 40.345) | 12085.9 (12058.2 to 12276.7) | 225082825 (224601294 to 228870435) | 73.8 (70.5 to 74.6) | 13.2 (13.2 to 13.2) | 29360.1 (29360.1 to 29360.1) |
| 1 CPU, 32 pods | off | 10 | 25 (25 to 26) | 50 (50 to 52) | 0.930 (0.864 to 0.979) | 0 (0 to 0) | 0.786 (0.759 to 0.810) | 0.006 (0.003 to 0.008) | 39.559 (39.237 to 40.868) | 1233.3 (1223.6 to 1237.1) | 16696931 (16562360 to 16748055) | 55.3 (55.0 to 55.7) | 13.2 (13.2 to 13.2) | 57.3 (49.2 to 81.9) |
| 2 CPUs, 32 pods | on | 5 | 323 (318 to 332) | 647 (636 to 664) | 26.525 (25.284 to 27.261) | 0 (0 to 0) | 10.737 (10.648 to 11.102) | 1.763 (1.650 to 1.780) | 80.411 (80.322 to 80.511) | 17419.3 (17354.7 to 17438.2) | 328304355 (326987268 to 328549512) | 69.5 (66.2 to 76.2) | 13.2 (13.2 to 13.2) | 8388.6 (8388.6 to 10485.8) |
| 2 CPUs, 32 pods | off | 10 | 25 (25 to 25) | 50 (50 to 50) | 1.123 (1.000 to 1.229) | 0 (0 to 0) | 0.796 (0.775 to 0.804) | 0.006 (0.004 to 0.012) | 80.168 (79.028 to 80.668) | 1231.5 (1217.4 to 1237.8) | 16676508 (16482092 to 16762419) | 54.8 (54.6 to 55.2) | 13.2 (13.2 to 13.2) | 20.5 (16.4 to 24.6) |
| 2 CPUs, 64 pods | on | 5 | 300 (296 to 303) | 601 (592 to 606) | 36.354 (28.928 to 41.523) | 0 (0 to 0) | 12.573 (12.451 to 12.627) | 3.046 (2.968 to 3.137) | 80.375 (80.267 to 80.433) | 24186.1 (23916.3 to 24516.0) | 437900670 (432999575 to 444472083) | 83.3 (81.4 to 86.7) | 14.8 (14.8 to 14.8) | 14680.1 (14680.1 to 16777.2) |
| 2 CPUs, 64 pods | off | 10 | 79 (79 to 80) | 159 (158 to 160) | 3.699 (3.492 to 4.091) | 0 (0 to 0) | 3.081 (3.025 to 3.197) | 0.014 (0.009 to 0.020) | 80.177 (79.869 to 80.549) | 4349.1 (4329.8 to 4377.0) | 59398358 (59128635 to 59778993) | 62.2 (61.8 to 63.4) | 14.8 (14.8 to 14.8) | 28.7 (24.6 to 32.8) |
| P1, 1 CPU, 16 pods | p1 | 5 | 10 (9 to 10) | 20 (18 to 20) | 0.371 (0.312 to 0.406) | 0 (0 to 0) | 0.247 (0.217 to 0.250) | 0.001 (0.001 to 0.002) | 41.126 (37.178 to 42.223) | 379.2 (372.7 to 385.4) | 5043282 (4955583 to 5127745) | 50.8 (50.4 to 51.0) | 12.4 (12.4 to 12.4) | 131.1 (114.7 to 131.1) |
| P1, 1 CPU, 16 pods | off | 10 | 9 (9 to 10) | 18 (18 to 20) | 0.331 (0.314 to 0.375) | 0 (0 to 0) | 0.225 (0.208 to 0.249) | 0.001 (0.000 to 0.003) | 38.298 (37.024 to 41.937) | 379.3 (372.8 to 385.5) | 5049232 (4959986 to 5134413) | 50.7 (50.3 to 50.9) | 12.4 (12.4 to 12.4) | 45.1 (20.5 to 81.9) |

## The loop (share of target, label) and record ages

| case | arm | windows | scrapes/s | of target | record age at 4.9 s, median (ms) | record age at 4.9 s, max (ms) | record age at drain, median (ms) | record age at drain, max (ms) |
|---|---|---|---|---|---|---|---|---|
| 1 CPU, 16 pods | on | 5 | 319 (319 to 319) | 99.723 % (99.602 % to 99.799 %) | 14.5 (10.8 to 36.5) | 50.0 (46.7 to 59.6) | 15.6 (14.1 to 27.9) | 29.1 (26.3 to 50.5) |
| 1 CPU, 16 pods | off | 10 | 0 (0 to 0) | 0.000 % (0.000 % to 0.000 %) | 24.5 (10.7 to 37.0) | 47.2 (23.0 to 75.9) | 42412.2 (42397.6 to 42439.7) | 42425.4 (42410.2 to 42457.5) |
| 1 CPU, 32 pods | on | 5 | 429 (428 to 437) | 66.982 % (66.823 % to 68.223 %) | 52.4 (26.9 to 64.4) | 109.9 (56.8 to 128.7) | 37.2 (30.3 to 42.9) | 67.3 (57.3 to 70.8) |
| 1 CPU, 32 pods | off | 10 | 0 (0 to 0) | 0.000 % (0.000 % to 0.000 %) | 36.5 (25.6 to 52.0) | 101.4 (68.3 to 126.0) | 42425.3 (42414.0 to 42443.1) | 42467.0 (42453.0 to 42508.2) |
| 2 CPUs, 32 pods | on | 5 | 635 (633 to 636) | 99.284 % (98.891 % to 99.351 %) | 13.7 (11.6 to 35.8) | 63.7 (34.8 to 66.0) | 18.5 (16.9 to 32.9) | 34.0 (29.7 to 45.5) |
| 2 CPUs, 32 pods | off | 10 | 0 (0 to 0) | 0.000 % (0.000 % to 0.000 %) | 19.6 (13.1 to 30.2) | 62.6 (29.8 to 77.7) | 42419.8 (42411.3 to 42435.7) | 42433.3 (42425.0 to 42461.3) |
| 2 CPUs, 64 pods | on | 5 | 782 (773 to 796) | 61.102 % (60.397 % to 62.215 %) | 55.3 (31.9 to 63.6) | 115.7 (82.7 to 128.9) | 62.8 (36.6 to 68.4) | 129.6 (110.5 to 143.8) |
| 2 CPUs, 64 pods | off | 10 | 0 (0 to 0) | 0.000 % (0.000 % to 0.000 %) | 32.9 (26.7 to 58.3) | 110.9 (61.6 to 130.4) | 42442.6 (42431.7 to 42453.0) | 42507.4 (42475.5 to 42523.5) |
| P1, 1 CPU, 16 pods | p1 | 5 | 0 (0 to 0) | 0.000 % (0.000 % to 0.000 %) | 23.6 (16.1 to 39.2) | 49.2 (28.4 to 75.7) | 42418.8 (42401.1 to 42438.4) | 42430.8 (42413.5 to 42453.5) |
| P1, 1 CPU, 16 pods | off | 10 | 0 (0 to 0) | 0.000 % (0.000 % to 0.000 %) | 20.9 (10.5 to 40.2) | 33.5 (22.6 to 58.3) | 42412.9 (42398.6 to 42434.4) | 42436.4 (42424.6 to 42455.9) |

- 1 CPU, 16 pods: keeps up (M2: keeps up)
- 1 CPU, 32 pods: does not keep up (M2: does not keep up)
- 2 CPUs, 32 pods: partly (M2: keeps up); differs from M2's (keeps up)
- 2 CPUs, 64 pods: does not keep up (M2: does not keep up)

## CPU and throttling

| case | arm | windows | cores (getrusage) | nr_throttled/nr_periods | throttled (ms) | test run delay (ms) |
|---|---|---|---|---|---|---|
| 1 CPU, 16 pods | on | 5 | 0.714 (0.713 to 0.719) | 0.000 (0.000 to 0.005) | 0.0 (0.0 to 0.0) | 3.687 (2.409 to 15.205) |
| 1 CPU, 16 pods | off | 10 | 0.089 (0.083 to 0.100) | 0.000 (0.000 to 0.000) | 0.0 (0.0 to 0.0) | 3.486 (2.265 to 5.834) |
| 1 CPU, 32 pods | on | 5 | 1.000 (0.999 to 1.000) | 0.868 (0.669 to 0.915) | 104.0 (99.6 to 136.1) | 106.225 (98.691 to 132.207) |
| 1 CPU, 32 pods | off | 10 | 0.177 (0.171 to 0.199) | 0.000 (0.000 to 0.000) | 0.0 (0.0 to 0.0) | 5.995 (4.863 to 8.214) |
| 2 CPUs, 32 pods | on | 5 | 1.510 (1.489 to 1.542) | 0.000 (0.000 to 0.000) | 0.0 (0.0 to 0.0) | 34.980 (17.375 to 66.523) |
| 2 CPUs, 32 pods | off | 10 | 0.209 (0.198 to 0.219) | 0.000 (0.000 to 0.000) | 0.0 (0.0 to 0.0) | 24.156 (13.553 to 35.614) |
| 2 CPUs, 64 pods | on | 5 | 1.993 (1.993 to 1.993) | 0.425 (0.393 to 0.488) | 293.7 (285.9 to 302.9) | 302.522 (297.465 to 340.934) |
| 2 CPUs, 64 pods | off | 10 | 0.475 (0.455 to 0.490) | 0.000 (0.000 to 0.000) | 0.0 (0.0 to 0.0) | 70.076 (34.531 to 86.821) |
| P1, 1 CPU, 16 pods | p1 | 5 | 0.191 (0.189 to 0.195) | 0.000 (0.000 to 0.000) | 0.0 (0.0 to 0.0) | 4.308 (2.994 to 13.769) |
| P1, 1 CPU, 16 pods | off | 10 | 0.090 (0.085 to 0.096) | 0.000 (0.000 to 0.000) | 0.0 (0.0 to 0.0) | 4.299 (2.555 to 5.281) |

## Redis by arm

| case | arm | windows | Redis run delay (ms) | Redis CPU (s) | Redis commands |
|---|---|---|---|---|---|
| 1 CPU, 16 pods | on | 5 | 136.963 (105.557 to 155.938) | 0.535 (0.516 to 0.537) | 186989 (185391 to 189862) |
| 1 CPU, 16 pods | off | 10 | 43.361 (39.671 to 53.396) | 0.638 (0.590 to 0.738) | 186955 (185442 to 189879) |
| 1 CPU, 32 pods | on | 5 | 65.984 (62.998 to 81.314) | 0.520 (0.514 to 0.534) | 91663 (83042 to 94292) |
| 1 CPU, 32 pods | off | 10 | 76.716 (66.920 to 100.359) | 1.151 (1.053 to 1.353) | 711177 (705633 to 713619) |
| 2 CPUs, 32 pods | on | 5 | 294.914 (283.185 to 343.926) | 0.977 (0.954 to 1.027) | 709692 (701709 to 714213) |
| 2 CPUs, 32 pods | off | 10 | 76.546 (67.094 to 97.858) | 1.163 (1.118 to 1.219) | 710022 (701739 to 713850) |
| 2 CPUs, 64 pods | on | 5 | 481.510 (464.261 to 526.277) | 2.106 (2.064 to 2.154) | 2725121 (2713356 to 2742541) |
| 2 CPUs, 64 pods | off | 10 | 191.638 (173.751 to 209.608) | 2.702 (2.580 to 2.805) | 2725836 (2713421 to 2743646) |
| P1, 1 CPU, 16 pods | p1 | 5 | 49.202 (45.300 to 54.944) | 0.654 (0.604 to 0.668) | 189369 (185816 to 192667) |
| P1, 1 CPU, 16 pods | off | 10 | 43.134 (39.709 to 49.586) | 0.649 (0.607 to 0.701) | 189369 (185816 to 192667) |

## Rejections and the log

| case | arm | windows | stale rejections | prefix_cache_route lines per decision | other stderr lines | klog |
|---|---|---|---|---|---|---|
| 1 CPU, 16 pods | on | 5 | 0 (0 to 0) | 0.995 (0.995 to 0.995) | 1 (1 to 1) | stderr-file-tmpfs-no-reader |
| 1 CPU, 16 pods | off | 10 | 0 (0 to 0) | 0.995 (0.995 to 0.995) | 1 (1 to 1) | stderr-file-tmpfs-no-reader |
| 1 CPU, 32 pods | on | 5 | 0 (0 to 0) | 0.997 (0.997 to 0.997) | 1 (1 to 1) | stderr-file-tmpfs-no-reader |
| 1 CPU, 32 pods | off | 10 | 0 (0 to 0) | 0.997 (0.997 to 0.997) | 1 (1 to 1) | stderr-file-tmpfs-no-reader |
| 2 CPUs, 32 pods | on | 5 | 0 (0 to 0) | 0.997 (0.997 to 0.997) | 1 (1 to 1) | stderr-file-tmpfs-no-reader |
| 2 CPUs, 32 pods | off | 10 | 0 (0 to 0) | 0.997 (0.997 to 0.997) | 1 (1 to 1) | stderr-file-tmpfs-no-reader |
| 2 CPUs, 64 pods | on | 5 | 0 (0 to 0) | 0.999 (0.999 to 0.999) | 1 (1 to 1) | stderr-file-tmpfs-no-reader |
| 2 CPUs, 64 pods | off | 10 | 0 (0 to 0) | 0.999 (0.999 to 0.999) | 1 (1 to 1) | stderr-file-tmpfs-no-reader |
| P1, 1 CPU, 16 pods | p1 | 5 | 0 (0 to 0) | 0.995 (0.995 to 0.995) | 1 (1 to 1) | stderr-file-tmpfs-no-reader |
| P1, 1 CPU, 16 pods | off | 10 | 0 (0 to 0) | 0.995 (0.995 to 0.995) | 1 (1 to 1) | stderr-file-tmpfs-no-reader |

## Machine: CPU 0, other load on CPUs 1-3, page cache

| case | arm | windows | CPU 0 busy (of its ticks) | other CPU on CPUs 1-3 (cores) | steal on CPUs 1-3 (cores) | Dirty at 7.2 s (kB) | Dirty at end (kB) | Writeback at 7.2 s (kB) | Writeback at end (kB) | previous drain sync (ms) | warm-up sync (ms) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 CPU, 16 pods | on | 5 | 0.094 (0.091 to 0.100) | 0.014 (0.009 to 0.020) | 0.000 (0.000 to 0.000) | 12 (12 to 12) | 4 (0 to 176) | 0 (0 to 0) | 0 (0 to 0) | 10.277 (9.621 to 17.667) | 6.299 (5.842 to 7.139) |
| 1 CPU, 16 pods | off | 10 | 0.058 (0.050 to 0.071) | 0.010 (0.003 to 0.021) | 0.000 (0.000 to 0.000) | 12 (8 to 192) | 0 (0 to 164) | 0 (0 to 4) | 0 (0 to 0) | 10.115 (7.310 to 12.947) | 6.066 (4.791 to 6.355) |
| 1 CPU, 32 pods | on | 5 | 0.095 (0.091 to 0.099) | 0.106 (0.066 to 0.141) | 0.000 (0.000 to 0.000) | 12 (8 to 12) | 0 (0 to 4) | 0 (0 to 0) | 0 (0 to 0) | 10.162 (9.641 to 12.316) | 6.452 (5.487 to 7.063) |
| 1 CPU, 32 pods | off | 10 | 0.082 (0.074 to 0.097) | 0.013 (0.001 to 0.024) | 0.000 (0.000 to 0.000) | 12 (0 to 156) | 0 (0 to 4) | 0 (0 to 0) | 0 (0 to 0) | 10.522 (9.121 to 22.989) | 6.160 (5.886 to 6.783) |
| 2 CPUs, 32 pods | on | 5 | 0.112 (0.104 to 0.123) | 0.057 (0.044 to 0.068) | 0.000 (0.000 to 0.000) | 12 (12 to 156) | 0 (0 to 0) | 0 (0 to 0) | 0 (0 to 0) | 10.451 (10.138 to 12.590) | 7.172 (6.217 to 8.798) |
| 2 CPUs, 32 pods | off | 10 | 0.090 (0.082 to 0.105) | 0.028 (0.011 to 0.046) | 0.000 (0.000 to 0.000) | 86 (12 to 180) | 8 (0 to 452) | 0 (0 to 0) | 0 (0 to 0) | 10.457 (9.840 to 16.047) | 6.514 (5.604 to 7.650) |
| 2 CPUs, 64 pods | on | 5 | 0.159 (0.145 to 0.165) | 0.101 (0.016 to 0.130) | 0.000 (0.000 to 0.000) | 12 (12 to 16) | 0 (0 to 4) | 0 (0 to 0) | 0 (0 to 0) | 12.063 (10.023 to 13.917) | 6.066 (5.910 to 7.934) |
| 2 CPUs, 64 pods | off | 10 | 0.144 (0.130 to 0.158) | 0.033 (0.013 to 0.055) | 0.000 (0.000 to 0.000) | 12 (8 to 12) | 0 (0 to 172) | 0 (0 to 0) | 0 (0 to 0) | 12.645 (8.835 to 23.267) | 6.530 (5.921 to 8.710) |
| P1, 1 CPU, 16 pods | p1 | 5 | 0.096 (0.086 to 0.102) | 0.010 (-0.003 to 0.028) | 0.000 (0.000 to 0.000) | 12 (12 to 12) | 0 (0 to 424) | 0 (0 to 0) | 0 (0 to 0) | 11.228 (8.814 to 13.123) | 6.341 (6.124 to 7.433) |
| P1, 1 CPU, 16 pods | off | 10 | 0.056 (0.053 to 0.065) | 0.012 (0.001 to 0.026) | 0.000 (0.000 to 0.000) | 12 (8 to 12) | 2 (0 to 184) | 0 (0 to 0) | 0 (0 to 0) | 9.825 (7.799 to 20.520) | 6.704 (5.402 to 7.327) |

## Sender

| case | arm | windows | lag p99 (µs) | lag p99.9 (µs) | lag max (µs) | max send gap (ms) | max outstanding |
|---|---|---|---|---|---|---|---|
| 1 CPU, 16 pods | on | 5 | 62.2 (61.2 to 65.9) | 88.2 (84.7 to 96.8) | 441.0 (145.5 to 530.0) | 24.788 (21.398 to 25.767) | 36 (32 to 54) |
| 1 CPU, 16 pods | off | 10 | 66.9 (61.8 to 80.2) | 89.1 (79.6 to 120.2) | 309.3 (122.3 to 654.6) | 24.801 (21.373 to 25.810) | 20 (17 to 26) |
| 1 CPU, 32 pods | on | 5 | 56.0 (52.2 to 58.8) | 81.7 (72.9 to 89.4) | 262.1 (129.3 to 610.2) | 13.592 (12.309 to 16.547) | 127 (122 to 152) |
| 1 CPU, 32 pods | off | 10 | 54.6 (50.5 to 68.2) | 77.2 (68.4 to 99.8) | 506.6 (97.8 to 733.8) | 13.584 (12.314 to 16.557) | 117 (105 to 125) |
| 2 CPUs, 32 pods | on | 5 | 52.7 (48.4 to 59.3) | 72.1 (65.7 to 92.7) | 244.8 (118.8 to 457.4) | 13.728 (12.881 to 15.580) | 40 (37 to 48) |
| 2 CPUs, 32 pods | off | 10 | 54.0 (51.4 to 57.8) | 75.5 (70.4 to 87.2) | 354.0 (138.4 to 704.9) | 13.740 (12.893 to 15.595) | 30 (28 to 35) |
| 2 CPUs, 64 pods | on | 5 | 49.8 (45.7 to 52.0) | 74.4 (70.1 to 83.0) | 532.4 (206.4 to 708.2) | 7.449 (7.027 to 8.403) | 125 (108 to 152) |
| 2 CPUs, 64 pods | off | 10 | 49.3 (46.2 to 52.6) | 72.9 (67.4 to 81.6) | 301.0 (129.7 to 575.4) | 7.462 (7.053 to 8.444) | 100 (87 to 146) |
| P1, 1 CPU, 16 pods | p1 | 5 | 64.7 (63.9 to 68.9) | 86.9 (79.9 to 95.3) | 241.1 (120.7 to 582.9) | 28.390 (23.116 to 36.187) | 21 (19 to 23) |
| P1, 1 CPU, 16 pods | off | 10 | 65.8 (63.3 to 73.2) | 88.5 (81.6 to 100.5) | 229.3 (106.5 to 712.0) | 28.388 (23.101 to 36.207) | 22 (16 to 29) |

## Runner read blocks (recorded only)

- block A outside [7.0, 7.2] s: 0 of 75 windows; block B outside its band: 0 of 75

## Voids, stops and re-runs

- none

Notes:
- L = t_ack - t_send on the sender's clock; nearest-rank percentiles per window; p99.9 per window only where every window has n >= 20,000.
- Medians over an even number of windows (the off arm: 10) are the mean of the two middle values; S3-N's medians are over 5 rounds.
- Self-check windows are kept out of every table.
- GC: the harness adds about one small allocation per message (its go statement, as grpc-go's per stream; RF_GO_ALLOCS of TestRFRouteLoopHelpers), the same in both arms; its own live bytes (prompt pool, stamps, buffers) are in the GC table.
