# M2: the metric refresh loop against pods (m2-20865462)

Made by `uv run python -m harness.scrapeloop table results/scrape/m2-20865462` from raw.jsonl and meta.txt. docs/design.md, section 5.17.

- measurement: M2, docs/design.md 5.17
- aibrix: 20865462417ca930ba112fea19ce46ed590b743e, fetched from https://github.com/vllm-project/aibrix.git (depth 1), exported with git archive; added pkg/cache/zz_rf_scrape_loop_test.go (sha256 d09ff8ec4eaea1d57ae07b664c931f264309761f4dd7362a70d606ac3c4fbe0d), rf-fake-engine/main.go (sha256 1fa64ef2fad8fc43608296f97b33938fd77ea981f403006ae17786f9ba92bc9e), rf-fake-engine/main_test.go (sha256 843e0d36982567cc6b613a3682560ee2222d7b5434800666ea3b5807a9ff262e)
- harness: ed317945e30181a1b2811c39ab7ed0d2afb430be
- payload: upstream sample pkg/metrics/testdata/vllm_metrics.txt, 62725 bytes, 657 lines, sha256 b6120c7923c6d6cba6116b0c49f2bd28e42812e3a5fc44ce3e352a28c2baf9d5
- served: the payload as one engine's /metrics on 256 ports, one per pod; never compressed, although the gateway's client asks for gzip; no delay
- engine encoding: plain (M2_ENGINE_ENCODING; amendment E5: quoted numbers use plain)
- go: go version go1.22.6 linux/amd64; GOTOOLCHAIN=go1.22.6, GOFLAGS=-modcacherw, CGO_ENABLED=0, -trimpath
- machine: Intel(R) Xeon(R) CPU @ 2.60GHz (family 6, model 106, stepping 6), 4 CPUs online, 1 thread(s) per core, 31.4 GiB
- os: Debian GNU/Linux 12 (bookworm)
- kernel: Linux 6.1.0-57-cloud-amd64 x86_64
- gce: n2-standard-8, us-central1-a, cpu platform Intel Ice Lake, image debian-cloud/debian-12-bookworm-v20261202
- pinning: the test on CPUs 2-3 for every GOMAXPROCS (taskset -c, checked in the test); the fake engine and this runner on CPUs 0-1; no CPU quota (the shipped gateway's cgroup limit of 1 CPU is not emulated)
- settings: interval 50 ms (AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS=50), 10 workers, queue 100, fetch timeout 5 s (asserted by the test); pods 8 16 32 64 128 256; GOMAXPROCS 1 2; warm-up 5s; window 15s; rounds 5; order: rounds outermost, then GOMAXPROCS, then pods
- sampling: every pod's KV-cache usage record (vllm:kv_cache_usage_perc, read under the payload's model name; written with the scrape's time on every successful scrape), once in each 100 ms slot of the window, at a uniform random offset inside the slot (AIBRIX_RF_SAMPLE_JITTER=1; seed per case = round × 10000 + GOMAXPROCS × 1000 + pods, in raw.jsonl); age at the time of the read; nearest-rank percentiles
- cpu: getrusage(RUSAGE_SELF) of the test process, user + system, over the window; includes the workers, the scheduler, the HTTP client, GC, the sampler and the window's count reads; excludes the fake engine
- scrapes: completed = responses the fake engine finished writing - the increase of the gateway's aibrix_pod_metrics_fetch_failures_total; a second over count_window_s, the time between the engine's two count reads, which encloses the CPU window
- engine cpu: getrusage of the fake engine's process over the window; recorded, no threshold
- other load: /proc/stat busy (user+nice+system+irq+softirq) and steal ticks of the test's CPUs over the window, all processes; recorded, no threshold
- idle: ok
- unset variables: none
- engine encoding of every round (raw.jsonl): plain

| GOMAXPROCS | pods | rounds | CPU (cores) | scrapes/s | of target | fetch failures | record age p50 (ms) | record age p99 (ms) | reads behind p50 and p99, a round | missing | late slots | engine CPU (cores) | test CPUs busy (cores) | test CPUs steal (cores) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 8 | 5 | 0.33 (0.30-0.36) | 160 (160-160) | 100.3% (100.3%-100.3%) | 0 (0-0) | 25.0 (23.9-26.3) | 54.6 (53.3-55.1) | 1200 (1200-1200) | 0 (0-0) | 0 (0-0) | 0.01 (0.01-0.01) | 0.33 (0.30-0.37) | 0.00 (0.00-0.00) |
| 1 | 16 | 5 | 0.64 (0.61-0.69) | 321 (321-321) | 100.2% (100.2%-100.2%) | 0 (0-0) | 25.4 (24.8-27.1) | 66.3 (64.4-67.1) | 2400 (2400-2400) | 0 (0-0) | 0 (0-0) | 0.03 (0.02-0.04) | 0.66 (0.60-0.69) | 0.00 (0.00-0.00) |
| 1 | 32 | 5 | 1.00 (1.00-1.00) | 504 (483-518) | 78.7% (75.5%-80.9%) | 0 (0-0) | 32.4 (31.4-34.0) | 92.0 (89.1-95.4) | 4800 (4800-4800) | 0 (0-0) | 0 (0-0) | 0.05 (0.04-0.07) | 1.01 (1.00-1.01) | 0.00 (0.00-0.00) |
| 1 | 64 | 5 | 1.00 (1.00-1.00) | 490 (458-504) | 38.2% (35.8%-39.3%) | 0 (0-0) | 64.7 (63.2-70.1) | 161.9 (156.4-166.8) | 9600 (9600-9600) | 0 (0-0) | 0 (0-0) | 0.05 (0.04-0.07) | 1.01 (1.01-1.02) | 0.00 (0.00-0.00) |
| 1 | 128 | 5 | 1.00 (1.00-1.00) | 459 (451-478) | 17.9% (17.6%-18.7%) | 0 (0-0) | 138.9 (133.3-141.8) | 374.6 (367.9-405.5) | 19200 (19200-19200) | 0 (0-0) | 0 (0-0) | 0.05 (0.04-0.06) | 1.01 (1.01-1.02) | 0.00 (0.00-0.00) |
| 1 | 256 | 5 | 1.00 (1.00-1.00) | 427 (414-448) | 8.3% (8.1%-8.8%) | 0 (0-0) | 306.9 (294.8-320.6) | 1657.1 (1504.2-2141.8) | 38400 (38400-38400) | 0 (0-0) | 0 (0-0) | 0.05 (0.04-0.05) | 1.01 (1.00-1.02) | 0.00 (0.00-0.00) |
| 2 | 8 | 5 | 0.35 (0.33-0.40) | 160 (160-160) | 100.3% (99.9%-100.3%) | 0 (0-0) | 24.0 (22.2-25.8) | 51.6 (50.8-53.3) | 1200 (1200-1200) | 0 (0-0) | 0 (0-0) | 0.01 (0.01-0.01) | 0.36 (0.34-0.39) | 0.00 (0.00-0.00) |
| 2 | 16 | 5 | 0.69 (0.64-0.76) | 321 (321-321) | 100.2% (100.2%-100.3%) | 0 (0-0) | 24.0 (21.5-25.2) | 58.2 (54.9-59.2) | 2400 (2400-2400) | 0 (0-0) | 0 (0-0) | 0.03 (0.02-0.03) | 0.67 (0.63-0.75) | 0.00 (0.00-0.00) |
| 2 | 32 | 5 | 1.34 (1.32-1.38) | 641 (641-641) | 100.2% (100.1%-100.2%) | 0 (0-0) | 25.5 (23.7-27.1) | 63.5 (63.0-65.3) | 4800 (4800-4800) | 0 (0-0) | 0 (0-0) | 0.05 (0.05-0.06) | 1.34 (1.31-1.37) | 0.00 (0.00-0.00) |
| 2 | 64 | 5 | 1.98 (1.98-1.98) | 969 (826-990) | 75.7% (64.5%-77.3%) | 0 (0-0) | 34.5 (32.9-39.8) | 96.8 (95.8-110.4) | 9600 (9600-9600) | 0 (0-0) | 0 (0-0) | 0.08 (0.06-0.12) | 1.98 (1.97-1.98) | 0.00 (0.00-0.00) |
| 2 | 128 | 5 | 1.99 (1.99-1.99) | 922 (818-963) | 36.0% (32.0%-37.6%) | 0 (0-0) | 70.4 (66.9-78.7) | 222.7 (216.9-257.2) | 19200 (19200-19200) | 0 (0-0) | 0 (0-0) | 0.09 (0.07-0.11) | 1.99 (1.99-1.99) | 0.00 (0.00-0.00) |
| 2 | 256 | 5 | 1.99 (1.99-1.99) | 890 (700-912) | 17.4% (13.7%-17.8%) | 0 (0-0) | 152.8 (150.3-189.8) | 943.6 (868.6-1151.5) | 38400 (38400-38400) | 0 (0-0) | 0 (0-0) | 0.08 (0.07-0.12) | 1.99 (1.99-1.99) | 0.00 (0.00-0.00) |

Notes:
- Each cell is the median over the rounds (5 per case), with the lowest and the highest in brackets. The median of an even number of rounds is the mean of the two middle values.
- CPU: user plus system time of the test process (getrusage) over the window, divided by the window. It includes the workers, the scheduler, the HTTP client, GC and the sampler, and excludes the fake engine, which is another process.
- scrapes/s: responses the fake engine finished writing, less the gateway's fetch failures, a second, over the time between the test's two reads of the engine's count, which encloses the CPU window. The target is 20 a pod (pods × 1000 / 50 ms).
- Record age: the age of each pod's KV-cache usage record when it was read, once in each 100 ms slot of the window; p50 and p99 by the nearest-rank rule over every read of the round. A pod with no record counts as missing; a slot the sampler reached only after it ended counts as late.
- reads behind p50 and p99, a round: the number of reads that found a record in one round, the N of both of that round's percentiles (the median over the rounds, with the lowest and the highest). Each round's own figures are in the second table.
- engine CPU: the fake engine's user plus system time over the window.
- test CPUs busy and steal: /proc/stat ticks of the CPUs the test ran on, by every process (the test included), over the window; n/a where they were not read.

## Record ages per round, with the reads behind them

| GOMAXPROCS | pods | round | record age p50 (ms) | record age p99 (ms) | reads behind both | missing | late slots |
|---|---|---|---|---|---|---|---|
| 1 | 8 | 1 | 23.9 | 54.7 | 1200 | 0 | 0 of 150 |
| 1 | 8 | 2 | 25.2 | 53.3 | 1200 | 0 | 0 of 150 |
| 1 | 8 | 3 | 24.4 | 54.6 | 1200 | 0 | 0 of 150 |
| 1 | 8 | 4 | 26.3 | 53.6 | 1200 | 0 | 0 of 150 |
| 1 | 8 | 5 | 25.0 | 55.1 | 1200 | 0 | 0 of 150 |
| 1 | 16 | 1 | 25.6 | 66.8 | 2400 | 0 | 0 of 150 |
| 1 | 16 | 2 | 27.1 | 67.1 | 2400 | 0 | 0 of 150 |
| 1 | 16 | 3 | 24.8 | 66.3 | 2400 | 0 | 0 of 150 |
| 1 | 16 | 4 | 25.4 | 64.8 | 2400 | 0 | 0 of 150 |
| 1 | 16 | 5 | 25.2 | 64.4 | 2400 | 0 | 0 of 150 |
| 1 | 32 | 1 | 34.0 | 95.4 | 4800 | 0 | 0 of 150 |
| 1 | 32 | 2 | 33.8 | 93.3 | 4800 | 0 | 0 of 150 |
| 1 | 32 | 3 | 32.4 | 92.0 | 4800 | 0 | 0 of 150 |
| 1 | 32 | 4 | 32.2 | 90.4 | 4800 | 0 | 0 of 150 |
| 1 | 32 | 5 | 31.4 | 89.1 | 4800 | 0 | 0 of 150 |
| 1 | 64 | 1 | 64.6 | 161.9 | 9600 | 0 | 0 of 150 |
| 1 | 64 | 2 | 70.1 | 166.8 | 9600 | 0 | 0 of 150 |
| 1 | 64 | 3 | 65.1 | 162.6 | 9600 | 0 | 0 of 150 |
| 1 | 64 | 4 | 64.7 | 159.0 | 9600 | 0 | 0 of 150 |
| 1 | 64 | 5 | 63.2 | 156.4 | 9600 | 0 | 0 of 150 |
| 1 | 128 | 1 | 138.9 | 367.9 | 19200 | 0 | 0 of 150 |
| 1 | 128 | 2 | 141.4 | 405.5 | 19200 | 0 | 0 of 150 |
| 1 | 128 | 3 | 138.0 | 373.4 | 19200 | 0 | 0 of 150 |
| 1 | 128 | 4 | 141.8 | 374.6 | 19200 | 0 | 0 of 150 |
| 1 | 128 | 5 | 133.3 | 388.3 | 19200 | 0 | 0 of 150 |
| 1 | 256 | 1 | 306.9 | 1586.6 | 38400 | 0 | 0 of 150 |
| 1 | 256 | 2 | 320.6 | 1668.0 | 38400 | 0 | 0 of 150 |
| 1 | 256 | 3 | 308.9 | 1657.1 | 38400 | 0 | 0 of 150 |
| 1 | 256 | 4 | 303.9 | 2141.8 | 38400 | 0 | 0 of 150 |
| 1 | 256 | 5 | 294.8 | 1504.2 | 38400 | 0 | 0 of 150 |
| 2 | 8 | 1 | 22.2 | 50.8 | 1200 | 0 | 0 of 150 |
| 2 | 8 | 2 | 22.4 | 51.6 | 1200 | 0 | 0 of 150 |
| 2 | 8 | 3 | 25.8 | 52.3 | 1200 | 0 | 0 of 150 |
| 2 | 8 | 4 | 24.7 | 50.9 | 1200 | 0 | 0 of 150 |
| 2 | 8 | 5 | 24.0 | 53.3 | 1200 | 0 | 0 of 150 |
| 2 | 16 | 1 | 24.7 | 58.2 | 2400 | 0 | 0 of 150 |
| 2 | 16 | 2 | 21.5 | 58.6 | 2400 | 0 | 0 of 150 |
| 2 | 16 | 3 | 23.5 | 59.2 | 2400 | 0 | 0 of 150 |
| 2 | 16 | 4 | 25.2 | 58.2 | 2400 | 0 | 0 of 150 |
| 2 | 16 | 5 | 24.0 | 54.9 | 2400 | 0 | 0 of 150 |
| 2 | 32 | 1 | 24.7 | 65.3 | 4800 | 0 | 0 of 150 |
| 2 | 32 | 2 | 25.7 | 63.5 | 4800 | 0 | 0 of 150 |
| 2 | 32 | 3 | 27.1 | 63.5 | 4800 | 0 | 0 of 150 |
| 2 | 32 | 4 | 23.7 | 65.0 | 4800 | 0 | 0 of 150 |
| 2 | 32 | 5 | 25.5 | 63.0 | 4800 | 0 | 0 of 150 |
| 2 | 64 | 1 | 39.8 | 110.4 | 9600 | 0 | 0 of 150 |
| 2 | 64 | 2 | 32.9 | 95.8 | 9600 | 0 | 0 of 150 |
| 2 | 64 | 3 | 38.9 | 109.7 | 9600 | 0 | 0 of 150 |
| 2 | 64 | 4 | 34.5 | 96.5 | 9600 | 0 | 0 of 150 |
| 2 | 64 | 5 | 34.0 | 96.8 | 9600 | 0 | 0 of 150 |
| 2 | 128 | 1 | 78.7 | 257.2 | 19200 | 0 | 0 of 150 |
| 2 | 128 | 2 | 72.6 | 227.5 | 19200 | 0 | 0 of 150 |
| 2 | 128 | 3 | 70.4 | 221.6 | 19200 | 0 | 0 of 150 |
| 2 | 128 | 4 | 66.9 | 216.9 | 19200 | 0 | 0 of 150 |
| 2 | 128 | 5 | 67.4 | 222.7 | 19200 | 0 | 0 of 150 |
| 2 | 256 | 1 | 189.8 | 943.6 | 38400 | 0 | 0 of 150 |
| 2 | 256 | 2 | 150.5 | 868.6 | 38400 | 0 | 0 of 150 |
| 2 | 256 | 3 | 155.1 | 1151.5 | 38400 | 0 | 0 of 150 |
| 2 | 256 | 4 | 150.3 | 997.1 | 38400 | 0 | 0 of 150 |
| 2 | 256 | 5 | 152.8 | 873.0 | 38400 | 0 | 0 of 150 |
