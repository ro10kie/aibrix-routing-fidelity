# The gateway's export of engine histograms, base and head (gwexport-1)

Made by `uv run python -m harness.gatewayexport table --session runs/gwexport-1 --out results/gateway-export/pr1` from the four readings of the session. docs/design.md, section 5.20.

- base: `aibrix/gateway-plugins:5303a54b2313f5675293acd38f96fe4b133ec461`
- head: `aibrix/gateway-plugins:90497457395ef514bed06d8055111b3731be59b7`
- cluster: kube context kind-aibrix-rf; node: kubelet v1.32.0, Debian GNU/Linux 12 (bookworm), containerd://1.7.24, arm64; engines: Deployment vllm-smollm2 (default), model smollm2-135m, image vllm/vllm-openai-cpu:v0.34.0-arm64
- harness: commit cdc9303526a3034ff16db28e42c8e74451e75d76 in every record of the session (the four readings and settle.json), none with uncommitted changes in harness/ or cluster/
- requests between S0 and S1: 20, 20 with status 200, max_tokens 16, routing strategy random; served by vllm-smollm2-6fc94bf85b-6m8lh 10, vllm-smollm2-6fc94bf85b-c22xp 10; engines unchanged for 10 s after 10.5 s

| state | image | read at (UTC) | running image ID | histogram lines per engine pod | percentile lines per engine pod |
|---|---|---|---|---|---|
| S0 | base | 2026-12-11T02:09:58.642+00:00 | sha256:55062669466f0715a39dfb469fad951da734269c939fd3cbd49addc1b19b37d4 | vllm-smollm2-6fc94bf85b-6m8lh 235, vllm-smollm2-6fc94bf85b-c22xp 235 | vllm-smollm2-6fc94bf85b-6m8lh 0, vllm-smollm2-6fc94bf85b-c22xp 0 |
| S0 | head | 2026-12-11T02:10:20.810+00:00 | sha256:13e388ffaa9a961039e5495ee3bbf8d0bfd93b566c470b7e829050c6e9b3b2cf | vllm-smollm2-6fc94bf85b-6m8lh 235, vllm-smollm2-6fc94bf85b-c22xp 235 | vllm-smollm2-6fc94bf85b-6m8lh 0, vllm-smollm2-6fc94bf85b-c22xp 0 |
| S1 | head | 2026-12-11T02:11:02.803+00:00 | sha256:13e388ffaa9a961039e5495ee3bbf8d0bfd93b566c470b7e829050c6e9b3b2cf | vllm-smollm2-6fc94bf85b-6m8lh 241, vllm-smollm2-6fc94bf85b-c22xp 241 | vllm-smollm2-6fc94bf85b-6m8lh 36, vllm-smollm2-6fc94bf85b-c22xp 36 |
| S1 | base | 2026-12-11T02:11:19.886+00:00 | sha256:55062669466f0715a39dfb469fad951da734269c939fd3cbd49addc1b19b37d4 | vllm-smollm2-6fc94bf85b-6m8lh 241, vllm-smollm2-6fc94bf85b-c22xp 241 | vllm-smollm2-6fc94bf85b-6m8lh 36, vllm-smollm2-6fc94bf85b-c22xp 36 |

| state | valid | differences between base and head | problems |
|---|---|---|---|
| S0 | yes | 0 | none |
| S1 | yes | 0 | none |

Notes:
- A reading is the gateway's /metrics page read through the API server's pod proxy, once two reads 2 s apart gave the same reduction with lines for both engine pods. The reduction keeps the sample lines of each histogram family and of its _p50, _p90 and _p99 gauges whose `pod` label is an engine pod, with `gateway_pod` set to GATEWAY_POD, sorted.
- A difference is a line that one arm's reduction has and the other lacks, in the same state.
- The reductions are placed beside this table; the pages stay in the session directory under runs/.

**Evidence passes**: both states valid and no difference in either: yes.
