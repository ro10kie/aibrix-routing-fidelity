# M2: the metric refresh loop against pods (m2-20865462-payload-load)

Made by `uv run python -m harness.scrapeloop table results/scrape/m2-20865462-payload-load` from raw.jsonl and meta.txt. docs/design.md, section 5.17.

- measurement: M2, docs/design.md 5.17
- aibrix: 20865462417ca930ba112fea19ce46ed590b743e, fetched from https://github.com/vllm-project/aibrix.git (depth 1), exported with git archive; added pkg/cache/zz_rf_scrape_loop_test.go (sha256 d09ff8ec4eaea1d57ae07b664c931f264309761f4dd7362a70d606ac3c4fbe0d), rf-fake-engine/main.go (sha256 1fa64ef2fad8fc43608296f97b33938fd77ea981f403006ae17786f9ba92bc9e), rf-fake-engine/main_test.go (sha256 843e0d36982567cc6b613a3682560ee2222d7b5434800666ea3b5807a9ff262e)
- harness: ed317945e30181a1b2811c39ab7ed0d2afb430be
- payload: bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt, 56615 bytes, 638 lines, sha256 93afe208bf86f5073766df5bddca3501ad45dc457e3768f1d4165011aaab551c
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
| 1 | 8 | 5 | 0.32 (0.30-0.33) | 160 (160-160) | 100.3% (100.2%-100.3%) | 0 (0-0) | 25.0 (23.8-26.4) | 53.8 (52.8-54.9) | 1200 (1200-1200) | 0 (0-0) | 0 (0-0) | 0.01 (0.01-0.01) | 0.32 (0.31-0.33) | 0.00 (0.00-0.00) |
| 1 | 16 | 5 | 0.63 (0.61-0.69) | 321 (321-321) | 100.2% (100.2%-100.2%) | 0 (0-0) | 24.3 (22.0-25.6) | 67.7 (63.7-71.2) | 2400 (2400-2400) | 0 (0-0) | 0 (0-0) | 0.03 (0.02-0.04) | 0.64 (0.62-0.71) | 0.00 (0.00-0.00) |
| 1 | 32 | 5 | 1.00 (1.00-1.00) | 508 (485-518) | 79.3% (75.8%-80.9%) | 0 (0-0) | 32.6 (31.3-33.1) | 92.1 (89.1-96.0) | 4800 (4800-4800) | 0 (0-0) | 0 (0-0) | 0.06 (0.05-0.07) | 1.01 (1.01-1.03) | 0.00 (0.00-0.00) |
| 1 | 64 | 5 | 1.00 (1.00-1.00) | 485 (424-501) | 37.9% (33.1%-39.1%) | 0 (0-0) | 66.4 (65.2-75.1) | 160.9 (154.7-188.4) | 9600 (9600-9600) | 0 (0-0) | 0 (0-0) | 0.07 (0.06-0.09) | 1.01 (1.01-1.02) | 0.00 (0.00-0.00) |
| 1 | 128 | 5 | 1.00 (1.00-1.00) | 423 (381-471) | 16.5% (14.9%-18.4%) | 0 (0-0) | 150.6 (135.8-167.8) | 410.7 (370.4-454.5) | 19200 (19200-19200) | 0 (0-0) | 0 (0-0) | 0.08 (0.06-0.09) | 1.01 (1.01-1.04) | 0.00 (0.00-0.00) |
| 1 | 256 | 5 | 1.00 (1.00-1.00) | 430 (405-448) | 8.4% (7.9%-8.7%) | 0 (0-0) | 304.2 (295.8-329.7) | 1817.9 (1474.1-2584.9) | 38400 (38400-38400) | 0 (0-0) | 0 (0-0) | 0.06 (0.05-0.06) | 1.02 (1.00-1.03) | 0.00 (0.00-0.00) |
| 2 | 8 | 5 | 0.33 (0.33-0.39) | 160 (160-160) | 100.3% (100.3%-100.3%) | 0 (0-0) | 25.4 (22.4-26.6) | 51.8 (50.5-53.4) | 1200 (1200-1200) | 0 (0-0) | 0 (0-0) | 0.01 (0.01-0.01) | 0.33 (0.33-0.37) | 0.00 (0.00-0.00) |
| 2 | 16 | 5 | 0.67 (0.64-0.75) | 321 (320-321) | 100.2% (100.0%-100.3%) | 0 (0-0) | 23.3 (21.0-25.5) | 58.1 (56.4-59.1) | 2400 (2400-2400) | 0 (0-0) | 0 (0-0) | 0.03 (0.02-0.03) | 0.67 (0.66-0.73) | 0.00 (0.00-0.00) |
| 2 | 32 | 5 | 1.32 (1.30-1.53) | 641 (641-641) | 100.1% (100.1%-100.2%) | 0 (0-0) | 25.4 (23.4-26.2) | 64.9 (63.5-67.3) | 4800 (4800-4800) | 0 (0-0) | 0 (0-0) | 0.05 (0.05-0.08) | 1.32 (1.29-1.52) | 0.00 (0.00-0.00) |
| 2 | 64 | 5 | 1.98 (1.98-1.98) | 935 (889-985) | 73.1% (69.5%-77.0%) | 0 (0-0) | 35.2 (33.4-37.2) | 100.3 (97.1-104.6) | 9600 (9600-9600) | 0 (0-0) | 0 (0-0) | 0.10 (0.08-0.12) | 1.97 (1.97-1.97) | 0.00 (0.00-0.00) |
| 2 | 128 | 5 | 1.99 (1.99-1.99) | 861 (801-936) | 33.6% (31.3%-36.5%) | 0 (0-0) | 75.0 (68.5-80.4) | 231.8 (215.9-252.3) | 19200 (19200-19200) | 0 (0-0) | 0 (0-0) | 0.11 (0.08-0.13) | 1.99 (1.98-1.99) | 0.00 (0.00-0.00) |
| 2 | 256 | 5 | 1.99 (1.99-1.99) | 833 (739-881) | 16.3% (14.4%-17.2%) | 0 (0-0) | 163.3 (152.1-182.9) | 1011.7 (982.3-1244.5) | 38400 (38400-38400) | 0 (0-0) | 0 (0-0) | 0.10 (0.08-0.12) | 1.99 (1.99-1.99) | 0.00 (0.00-0.00) |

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
| 1 | 8 | 1 | 23.8 | 54.9 | 1200 | 0 | 0 of 150 |
| 1 | 8 | 2 | 25.0 | 52.8 | 1200 | 0 | 0 of 150 |
| 1 | 8 | 3 | 24.1 | 53.8 | 1200 | 0 | 0 of 150 |
| 1 | 8 | 4 | 26.4 | 54.3 | 1200 | 0 | 0 of 150 |
| 1 | 8 | 5 | 25.6 | 53.5 | 1200 | 0 | 0 of 150 |
| 1 | 16 | 1 | 23.9 | 67.7 | 2400 | 0 | 0 of 150 |
| 1 | 16 | 2 | 22.0 | 66.3 | 2400 | 0 | 0 of 150 |
| 1 | 16 | 3 | 24.7 | 63.7 | 2400 | 0 | 0 of 150 |
| 1 | 16 | 4 | 24.3 | 71.2 | 2400 | 0 | 0 of 150 |
| 1 | 16 | 5 | 25.6 | 70.7 | 2400 | 0 | 0 of 150 |
| 1 | 32 | 1 | 31.8 | 92.1 | 4800 | 0 | 0 of 150 |
| 1 | 32 | 2 | 32.6 | 92.6 | 4800 | 0 | 0 of 150 |
| 1 | 32 | 3 | 31.3 | 90.6 | 4800 | 0 | 0 of 150 |
| 1 | 32 | 4 | 32.6 | 96.0 | 4800 | 0 | 0 of 150 |
| 1 | 32 | 5 | 33.1 | 89.1 | 4800 | 0 | 0 of 150 |
| 1 | 64 | 1 | 71.9 | 171.5 | 9600 | 0 | 0 of 150 |
| 1 | 64 | 2 | 65.2 | 154.7 | 9600 | 0 | 0 of 150 |
| 1 | 64 | 3 | 75.1 | 188.4 | 9600 | 0 | 0 of 150 |
| 1 | 64 | 4 | 66.4 | 160.9 | 9600 | 0 | 0 of 150 |
| 1 | 64 | 5 | 65.5 | 159.1 | 9600 | 0 | 0 of 150 |
| 1 | 128 | 1 | 159.4 | 410.7 | 19200 | 0 | 0 of 150 |
| 1 | 128 | 2 | 139.5 | 407.2 | 19200 | 0 | 0 of 150 |
| 1 | 128 | 3 | 167.8 | 454.5 | 19200 | 0 | 0 of 150 |
| 1 | 128 | 4 | 135.8 | 370.4 | 19200 | 0 | 0 of 150 |
| 1 | 128 | 5 | 150.6 | 420.8 | 19200 | 0 | 0 of 150 |
| 1 | 256 | 1 | 304.2 | 1595.8 | 38400 | 0 | 0 of 150 |
| 1 | 256 | 2 | 303.6 | 2584.9 | 38400 | 0 | 0 of 150 |
| 1 | 256 | 3 | 329.7 | 2050.6 | 38400 | 0 | 0 of 150 |
| 1 | 256 | 4 | 295.8 | 1474.1 | 38400 | 0 | 0 of 150 |
| 1 | 256 | 5 | 322.6 | 1817.9 | 38400 | 0 | 0 of 150 |
| 2 | 8 | 1 | 24.0 | 52.8 | 1200 | 0 | 0 of 150 |
| 2 | 8 | 2 | 22.4 | 51.8 | 1200 | 0 | 0 of 150 |
| 2 | 8 | 3 | 25.8 | 51.7 | 1200 | 0 | 0 of 150 |
| 2 | 8 | 4 | 25.4 | 50.5 | 1200 | 0 | 0 of 150 |
| 2 | 8 | 5 | 26.6 | 53.4 | 1200 | 0 | 0 of 150 |
| 2 | 16 | 1 | 24.8 | 59.1 | 2400 | 0 | 0 of 150 |
| 2 | 16 | 2 | 21.0 | 58.7 | 2400 | 0 | 0 of 150 |
| 2 | 16 | 3 | 22.5 | 57.5 | 2400 | 0 | 0 of 150 |
| 2 | 16 | 4 | 25.5 | 56.4 | 2400 | 0 | 0 of 150 |
| 2 | 16 | 5 | 23.3 | 58.1 | 2400 | 0 | 0 of 150 |
| 2 | 32 | 1 | 24.1 | 63.5 | 4800 | 0 | 0 of 150 |
| 2 | 32 | 2 | 26.2 | 64.9 | 4800 | 0 | 0 of 150 |
| 2 | 32 | 3 | 25.5 | 67.3 | 4800 | 0 | 0 of 150 |
| 2 | 32 | 4 | 23.4 | 65.0 | 4800 | 0 | 0 of 150 |
| 2 | 32 | 5 | 25.4 | 63.8 | 4800 | 0 | 0 of 150 |
| 2 | 64 | 1 | 35.2 | 100.5 | 9600 | 0 | 0 of 150 |
| 2 | 64 | 2 | 35.8 | 100.3 | 9600 | 0 | 0 of 150 |
| 2 | 64 | 3 | 37.2 | 104.6 | 9600 | 0 | 0 of 150 |
| 2 | 64 | 4 | 34.2 | 98.4 | 9600 | 0 | 0 of 150 |
| 2 | 64 | 5 | 33.4 | 97.1 | 9600 | 0 | 0 of 150 |
| 2 | 128 | 1 | 73.0 | 231.8 | 19200 | 0 | 0 of 150 |
| 2 | 128 | 2 | 80.4 | 250.1 | 19200 | 0 | 0 of 150 |
| 2 | 128 | 3 | 68.5 | 215.9 | 19200 | 0 | 0 of 150 |
| 2 | 128 | 4 | 77.7 | 252.3 | 19200 | 0 | 0 of 150 |
| 2 | 128 | 5 | 75.0 | 223.0 | 19200 | 0 | 0 of 150 |
| 2 | 256 | 1 | 163.3 | 993.5 | 38400 | 0 | 0 of 150 |
| 2 | 256 | 2 | 182.9 | 1244.5 | 38400 | 0 | 0 of 150 |
| 2 | 256 | 3 | 165.5 | 1100.5 | 38400 | 0 | 0 of 150 |
| 2 | 256 | 4 | 161.2 | 982.3 | 38400 | 0 | 0 of 150 |
| 2 | 256 | 5 | 152.1 | 1011.7 | 38400 | 0 | 0 of 150 |
