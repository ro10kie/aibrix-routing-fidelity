# The gateway's export of engine histograms, base and head (gwexport-7)

Made by `uv run python -m harness.gatewayexport table --session runs/gwexport-7 --out results/gateway-export/pr41` from the four readings of the session. docs/design.md, section 5.20.

- base: `aibrix/gateway-plugins:09b0f6207b56b8d3468fd4688e9707cfc94afde7`
- head: `aibrix/gateway-plugins:e87ba82174088d63d5817de3311adb169c6f65e7`
- cluster: kube context kind-aibrix-rf; node: kubelet v1.32.0, Debian GNU/Linux 12 (bookworm), containerd://1.7.24, arm64; engines: Deployment vllm-smollm2 (default), model smollm2-135m, image vllm/vllm-openai-cpu:v0.34.0-arm64
- harness: commit cc2d0c60597e3438588734410457f7f94656c429 in every record of the session (the four readings and settle.json), none with uncommitted changes in harness/ or cluster/
- requests between S0 and S1: 20, 20 with status 200, max_tokens 16, routing strategy random; served by vllm-smollm2-6fc94bf85b-mnbt4 11, vllm-smollm2-6fc94bf85b-rzgbj 9; engines unchanged for 10 s after 10.5 s

| state | image | read at (UTC) | running image ID | histogram lines per engine pod | percentile lines per engine pod |
|---|---|---|---|---|---|
| S0 | base | 2026-12-24T18:54:43.782+00:00 | sha256:4204c85eba566751f2297f3fcb9b0f5237579013ba5eca391fe395661cdd6670 | vllm-smollm2-6fc94bf85b-mnbt4 235, vllm-smollm2-6fc94bf85b-rzgbj 235 | vllm-smollm2-6fc94bf85b-mnbt4 0, vllm-smollm2-6fc94bf85b-rzgbj 0 |
| S0 | head | 2026-12-24T18:55:03.791+00:00 | sha256:d7bcd931594aee8aa21940c1edc29fe9686d30d52bdac7b4c43f71c1cab75c79 | vllm-smollm2-6fc94bf85b-mnbt4 235, vllm-smollm2-6fc94bf85b-rzgbj 235 | vllm-smollm2-6fc94bf85b-mnbt4 0, vllm-smollm2-6fc94bf85b-rzgbj 0 |
| S1 | head | 2026-12-24T18:55:43.920+00:00 | sha256:d7bcd931594aee8aa21940c1edc29fe9686d30d52bdac7b4c43f71c1cab75c79 | vllm-smollm2-6fc94bf85b-mnbt4 241, vllm-smollm2-6fc94bf85b-rzgbj 241 | vllm-smollm2-6fc94bf85b-mnbt4 36, vllm-smollm2-6fc94bf85b-rzgbj 36 |
| S1 | base | 2026-12-24T18:56:00.916+00:00 | sha256:4204c85eba566751f2297f3fcb9b0f5237579013ba5eca391fe395661cdd6670 | vllm-smollm2-6fc94bf85b-mnbt4 241, vllm-smollm2-6fc94bf85b-rzgbj 241 | vllm-smollm2-6fc94bf85b-mnbt4 36, vllm-smollm2-6fc94bf85b-rzgbj 36 |

| state | valid | differences between base and head | problems |
|---|---|---|---|
| S0 | yes | 0 | none |
| S1 | yes | 0 | none |

Notes:
- A reading is the gateway's /metrics page read through the API server's pod proxy, once two reads 2 s apart gave the same reduction with lines for both engine pods. The reduction keeps the sample lines of each histogram family and of its _p50, _p90 and _p99 gauges whose `pod` label is an engine pod, with `gateway_pod` set to GATEWAY_POD, sorted.
- A difference is a line that one arm's reduction has and the other lacks, in the same state.
- The reductions are placed beside this table; the pages stay in the session directory under runs/.

**Evidence passes**: both states valid and no difference in either: yes.
