# The gateway's export of engine histograms, base and head (gwexport-4)

Made by `uv run python -m harness.gatewayexport table --session runs/gwexport-4 --out results/gateway-export/pr3` from the four readings of the session. docs/design.md, section 5.20.

- base: `aibrix/gateway-plugins:f4472fdc6749159811c6ee3bad5faaf55b25edc7`
- head: `aibrix/gateway-plugins:aa91798f1e363996c237402ae93eb55357263287`
- cluster: kube context kind-aibrix-rf; node: kubelet v1.32.0, Debian GNU/Linux 12 (bookworm), containerd://1.7.24, arm64; engines: Deployment vllm-smollm2 (default), model smollm2-135m, image vllm/vllm-openai-cpu:v0.34.0-arm64
- harness: commit c4a5ae0bad6042d1fc7bdb31082692988a3ceb2b in every record of the session (the four readings and settle.json), none with uncommitted changes in harness/ or cluster/
- requests between S0 and S1: 20, 20 with status 200, max_tokens 16, routing strategy random; served by vllm-smollm2-6fc94bf85b-5bpnw 10, vllm-smollm2-6fc94bf85b-tq28q 10; engines unchanged for 10 s after 10.5 s

| state | image | read at (UTC) | running image ID | histogram lines per engine pod | percentile lines per engine pod |
|---|---|---|---|---|---|
| S0 | base | 2026-12-22T01:56:16.089+00:00 | sha256:f31c31b23ce06b1541ce1906896d15010e6f38632a9d49a88d2e8e941ef68048 | vllm-smollm2-6fc94bf85b-5bpnw 235, vllm-smollm2-6fc94bf85b-tq28q 235 | vllm-smollm2-6fc94bf85b-5bpnw 0, vllm-smollm2-6fc94bf85b-tq28q 0 |
| S0 | head | 2026-12-22T01:56:36.177+00:00 | sha256:9d7ebea65bb5e1f15650e1a802c220407adf671ec8702f55026873d97448250b | vllm-smollm2-6fc94bf85b-5bpnw 235, vllm-smollm2-6fc94bf85b-tq28q 235 | vllm-smollm2-6fc94bf85b-5bpnw 0, vllm-smollm2-6fc94bf85b-tq28q 0 |
| S1 | head | 2026-12-22T01:57:15.145+00:00 | sha256:9d7ebea65bb5e1f15650e1a802c220407adf671ec8702f55026873d97448250b | vllm-smollm2-6fc94bf85b-5bpnw 241, vllm-smollm2-6fc94bf85b-tq28q 241 | vllm-smollm2-6fc94bf85b-5bpnw 36, vllm-smollm2-6fc94bf85b-tq28q 36 |
| S1 | base | 2026-12-22T01:57:32.300+00:00 | sha256:f31c31b23ce06b1541ce1906896d15010e6f38632a9d49a88d2e8e941ef68048 | vllm-smollm2-6fc94bf85b-5bpnw 241, vllm-smollm2-6fc94bf85b-tq28q 241 | vllm-smollm2-6fc94bf85b-5bpnw 36, vllm-smollm2-6fc94bf85b-tq28q 36 |

| state | valid | differences between base and head | problems |
|---|---|---|---|
| S0 | yes | 0 | none |
| S1 | yes | 0 | none |

Notes:
- A reading is the gateway's /metrics page read through the API server's pod proxy, once two reads 2 s apart gave the same reduction with lines for both engine pods. The reduction keeps the sample lines of each histogram family and of its _p50, _p90 and _p99 gauges whose `pod` label is an engine pod, with `gateway_pod` set to GATEWAY_POD, sorted.
- A difference is a line that one arm's reduction has and the other lacks, in the same state.
- The reductions are placed beside this table; the pages stay in the session directory under runs/.

**Evidence passes**: both states valid and no difference in either: yes.
