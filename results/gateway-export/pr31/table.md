# The gateway's export of engine histograms, base and head (gwexport-5)

Made by `uv run python -m harness.gatewayexport table --session runs/gwexport-5 --out results/gateway-export/pr31` from the four readings of the session. docs/design.md, section 5.20.

- base: `aibrix/gateway-plugins:f4472fdc6749159811c6ee3bad5faaf55b25edc7`
- head: `aibrix/gateway-plugins:e40889efbc0a4fcd15f2a2de94c073a58532cfc0`
- cluster: kube context kind-aibrix-rf; node: kubelet v1.32.0, Debian GNU/Linux 12 (bookworm), containerd://1.7.24, arm64; engines: Deployment vllm-smollm2 (default), model smollm2-135m, image vllm/vllm-openai-cpu:v0.34.0-arm64
- harness: commit 8adeb4d53fd027f5f7ebd9b254771e1f8941df8e in every record of the session (the four readings and settle.json), none with uncommitted changes in harness/ or cluster/
- requests between S0 and S1: 20, 20 with status 200, max_tokens 16, routing strategy random; served by vllm-smollm2-6fc94bf85b-g7kpp 11, vllm-smollm2-6fc94bf85b-xghnh 9; engines unchanged for 10 s after 10.5 s

| state | image | read at (UTC) | running image ID | histogram lines per engine pod | percentile lines per engine pod |
|---|---|---|---|---|---|
| S0 | base | 2026-12-22T20:56:01.290+00:00 | sha256:f31c31b23ce06b1541ce1906896d15010e6f38632a9d49a88d2e8e941ef68048 | vllm-smollm2-6fc94bf85b-g7kpp 235, vllm-smollm2-6fc94bf85b-xghnh 235 | vllm-smollm2-6fc94bf85b-g7kpp 0, vllm-smollm2-6fc94bf85b-xghnh 0 |
| S0 | head | 2026-12-22T20:56:23.355+00:00 | sha256:771fc7aa00c4751c5ff9f1d0e82a1d7ca999c2f0721d7e2695643f48a37aaf33 | vllm-smollm2-6fc94bf85b-g7kpp 235, vllm-smollm2-6fc94bf85b-xghnh 235 | vllm-smollm2-6fc94bf85b-g7kpp 0, vllm-smollm2-6fc94bf85b-xghnh 0 |
| S1 | head | 2026-12-22T20:57:07.232+00:00 | sha256:771fc7aa00c4751c5ff9f1d0e82a1d7ca999c2f0721d7e2695643f48a37aaf33 | vllm-smollm2-6fc94bf85b-g7kpp 241, vllm-smollm2-6fc94bf85b-xghnh 241 | vllm-smollm2-6fc94bf85b-g7kpp 36, vllm-smollm2-6fc94bf85b-xghnh 36 |
| S1 | base | 2026-12-22T20:57:24.572+00:00 | sha256:f31c31b23ce06b1541ce1906896d15010e6f38632a9d49a88d2e8e941ef68048 | vllm-smollm2-6fc94bf85b-g7kpp 241, vllm-smollm2-6fc94bf85b-xghnh 241 | vllm-smollm2-6fc94bf85b-g7kpp 36, vllm-smollm2-6fc94bf85b-xghnh 36 |

| state | valid | differences between base and head | problems |
|---|---|---|---|
| S0 | yes | 0 | none |
| S1 | yes | 0 | none |

Notes:
- A reading is the gateway's /metrics page read through the API server's pod proxy, once two reads 2 s apart gave the same reduction with lines for both engine pods. The reduction keeps the sample lines of each histogram family and of its _p50, _p90 and _p99 gauges whose `pod` label is an engine pod, with `gateway_pod` set to GATEWAY_POD, sorted.
- A difference is a line that one arm's reduction has and the other lacks, in the same state.
- The reductions are placed beside this table; the pages stay in the session directory under runs/.

**Evidence passes**: both states valid and no difference in either: yes.
