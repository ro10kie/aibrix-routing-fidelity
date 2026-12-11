# Summary: wrong-route

Written by `uv run python -m harness.wrapup summary wrong-route` from the run files below (git-ignored, under `runs/`); `summary.json` holds the same data. Do not edit by hand.

`WORKLOG.md@<commit>:<line>` is that line of `WORKLOG.md` as of the commit (`git show <commit>:WORKLOG.md`); new entries go on top and move the lines of later versions.

**Finding:** On an idle engine, a request routed to a pod without its prefix waits for the prefix's prefill: its median TTFT exceeds the cached case's, and the excess grows a little faster than linearly with the prefix length (engine only, no gateway in the path)

## Headline numbers

- L4: median of the per-pair differences in TTFT, a cold request (prefix not cached) minus a warm one with the same tokens, at 512 and 8,192 tokens of prefix (95% CIs 102 to 107 ms; 2,420 to 2,463 ms; 30 pairs each) (value: 104 ms → 2.44 s; runs: 1; source: `harness.ttft.summarize(load('runs/ttft/20261208T010700Z-ttft-L4.json')), L=512 and 8192: diff_p50, diff_ci95`; WORKLOG.md@45a5a84:1746)
- A100-80GB: median of the per-pair differences in TTFT, a cold request (prefix not cached) minus a warm one with the same tokens, at 512 and 8,192 tokens of prefix (95% CIs 27 to 27 ms; 596 to 597 ms; 30 pairs each) (value: 27 ms → 0.60 s; runs: 1; source: `harness.ttft.summarize(load('runs/ttft/20261208T010720Z-ttft-A100-80GB.json')), L=512 and 8192: diff_p50, diff_ci95`; WORKLOG.md@45a5a84:1747)
- requests per run, all with status 200; both runs valid by harness.ttft.validity (value: 475; runs: 2; source: `harness.ttft.validity(run, run['gpu_label']), run['preflight_problems'] and run['aborted'] on both runs; len(run['requests'])`; WORKLOG.md@45a5a84:1721)

## Derived numbers

- Each doubling of L multiplies the median per-pair cold-minus-warm TTFT difference by 2.1 to 2.5 on both GPUs (method: diff_p50 of each length divided by that of the length before, from harness.ttft.summarize, both runs; WORKLOG.md@45a5a84:1748)
- The A100's median per-pair cold-minus-warm TTFT difference is 0.24 to 0.29 of the L4's at every length (method: A100 diff_p50 divided by L4 diff_p50 at each length, from harness.ttft.summarize; WORKLOG.md@45a5a84:1749)
- The client's median TTFT exceeds the engine's own (vLLM per-request metrics) by 5 to 28 ms (method: cold_p50 * 1000 - engine_ttft_ms_cold_p50 and the same for warm, from harness.ttft.summarize, every GPU and length; WORKLOG.md@45a5a84:1751)
- For warm requests on the A100 that gap is 26 to 47 % of the client's median TTFT (method: (warm_p50 * 1000 - engine_ttft_ms_warm_p50) / (warm_p50 * 1000), from harness.ttft.summarize, A100 run; WORKLOG.md@45a5a84:1751)
- In every timed request (600) the first chunk with a choice came before the first non-empty text, by at most 0.19 ms; TTFT is taken from the first (method: max of first_text_s - ttft_s over the cold and warm requests of both runs; WORKLOG.md@45a5a84:1756)
- Modal's billed cost (GPU, CPU, memory and network): L4 run, A100 run, the two runs stopped at the preflight before any request, and the total: $0.53, $0.68, $0.26, $1.47 (method: sum of 'cost' over the rows of runs/ttft/billing/20261208-report.json whose object_id is a run file's app_id, per run; WORKLOG.md@45a5a84:1769-1772)

## Where the run files differ from WORKLOG.md

- No AIBrix commit: the experiment has no gateway (the client runs in the engine's container against localhost), and neither the run files nor WORKLOG name one.
- Harness commit not recorded in the run files (no 'harness' key), as WORKLOG.md@45a5a84:1719 says. It says the runs started 4.5 minutes after 5f5df16; the run files' started_utc and the commit's time give 4 min 26 s (L4), 4 min 46 s (A100-80GB).
- WORKLOG.md@45a5a84:1753 says the A100 ran 'at about 280 of 300 W'. Its nvidia-smi power readings (before and after each length) are 272 to 287 W, except 100.54 W (before L=4096).
- The costs are not in the run files: they come from Modal's billing export runs/ttft/billing/20261208-report.json (WORKLOG.md@45a5a84:1774).

## Provenance

- Runs: 2
- AIBrix (the gateway that ran): none listed (see the differences above)
- Harness: not recorded in the run files
- Hardware: NVIDIA L4 (driver 620.70.06, 23034 MiB, power limit 72.00 W) and NVIDIA A100 80GB PCIe (driver 620.70.06, 81920 MiB, power limit 300.00 W), one engine per Modal container (8 CPU and 32768 MiB requested); vllm/vllm-openai:v0.34.0, Qwen/Qwen2.5-7B-Instruct; no gateway (source: the run files' gpu (nvidia-smi), cpu, memory_mib, image and model fields)

## Run files

| file | bytes | sha256 |
|---|---:|---|
| `runs/ttft/20261208T010700Z-ttft-L4.json` | 367,720 | `75c6fd7f31f8ec18eac4059bca13e1c8091cb90a412f9c4f3e1a895547df1047` |
| `runs/ttft/20261208T010720Z-ttft-A100-80GB.json` | 369,144 | `a9c7b5c7340ba54fe3c119b4a1074c62aec530834cb7bb447906d2a732c971a0` |
| `runs/ttft/20261208T005243Z-ttft-L4.json` | 9,439 | `f51f223e672dd3d7c185250b21e588a60e43b2377c7750f489eeaac0fece2a74` |
| `runs/ttft/20261208T005539Z-ttft-A100-80GB.json` | 9,465 | `76d60a28c3c12d97be17b0c9c4bc996c40e8a453955b6c8010a89ab16e8180ae` |
| `runs/ttft/billing/20261208-report.json` | 36,292 | `9d3e0feca1fbaacf4e27fbfc9af7b177c3c259c380681cca12f204db2fb4fa9c` |

## Command

```
uv run python -m harness.wrapup summary wrong-route
```
