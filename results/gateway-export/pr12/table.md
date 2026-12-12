# The gateway's export of engine histograms, base and head (gwexport-2)

Made by `uv run python -m harness.gatewayexport table --session runs/gwexport-2 --out results/gateway-export/pr12` from the four readings of the session. docs/design.md, section 5.20.

- base: `aibrix/gateway-plugins:5303a54b2313f5675293acd38f96fe4b133ec461`
- head: `aibrix/gateway-plugins:f93b23110d03f2b8586793c7b5279025b2214fb0`
- cluster: kube context kind-aibrix-rf; node: kubelet v1.32.0, Debian GNU/Linux 12 (bookworm), containerd://1.7.24, arm64; engines: Deployment vllm-smollm2 (default), model smollm2-135m, image vllm/vllm-openai-cpu:v0.34.0-arm64
- harness: commit 57108f229636688e1e04fc0fba411645027b4ed2 in every record of the session (the four readings and settle.json), none with uncommitted changes in harness/ or cluster/
- requests between S0 and S1: 20, 20 with status 200, max_tokens 16, routing strategy random; served by vllm-smollm2-6fc94bf85b-5q9v8 10, vllm-smollm2-6fc94bf85b-qb6f9 10; engines unchanged for 10 s after 10.5 s

| state | image | read at (UTC) | running image ID | histogram lines per engine pod | percentile lines per engine pod |
|---|---|---|---|---|---|
| S0 | base | 2026-12-12T14:03:47.818+00:00 | sha256:55062669466f0715a39dfb469fad951da734269c939fd3cbd49addc1b19b37d4 | vllm-smollm2-6fc94bf85b-5q9v8 235, vllm-smollm2-6fc94bf85b-qb6f9 235 | vllm-smollm2-6fc94bf85b-5q9v8 0, vllm-smollm2-6fc94bf85b-qb6f9 0 |
| S0 | head | 2026-12-12T14:04:08.663+00:00 | sha256:1008049221333221db33452f9573a46b3f3fa9a94ddaeeb45027674e42ef5891 | vllm-smollm2-6fc94bf85b-5q9v8 235, vllm-smollm2-6fc94bf85b-qb6f9 235 | vllm-smollm2-6fc94bf85b-5q9v8 0, vllm-smollm2-6fc94bf85b-qb6f9 0 |
| S1 | head | 2026-12-12T14:04:43.479+00:00 | sha256:1008049221333221db33452f9573a46b3f3fa9a94ddaeeb45027674e42ef5891 | vllm-smollm2-6fc94bf85b-5q9v8 241, vllm-smollm2-6fc94bf85b-qb6f9 241 | vllm-smollm2-6fc94bf85b-5q9v8 36, vllm-smollm2-6fc94bf85b-qb6f9 36 |
| S1 | base | 2026-12-12T14:04:59.858+00:00 | sha256:55062669466f0715a39dfb469fad951da734269c939fd3cbd49addc1b19b37d4 | vllm-smollm2-6fc94bf85b-5q9v8 241, vllm-smollm2-6fc94bf85b-qb6f9 241 | vllm-smollm2-6fc94bf85b-5q9v8 36, vllm-smollm2-6fc94bf85b-qb6f9 36 |

| state | valid | differences between base and head | problems |
|---|---|---|---|
| S0 | yes | 0 | none |
| S1 | yes | 0 | none |

Notes:
- A reading is the gateway's /metrics page read through the API server's pod proxy, once two reads 2 s apart gave the same reduction with lines for both engine pods. The reduction keeps the sample lines of each histogram family and of its _p50, _p90 and _p99 gauges whose `pod` label is an engine pod, with `gateway_pod` set to GATEWAY_POD, sorted.
- A difference is a line that one arm's reduction has and the other lacks, in the same state.
- The reductions are placed beside this table; the pages stay in the session directory under runs/.

**Evidence passes**: both states valid and no difference in either: yes.
