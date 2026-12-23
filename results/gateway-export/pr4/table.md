# The gateway's export of engine histograms, base and head (gwexport-6)

Made by `uv run python -m harness.gatewayexport table --session runs/gwexport-6 --out results/gateway-export/pr4` from the four readings of the session. docs/design.md, section 5.20.

- base: `aibrix/gateway-plugins:09b0f6207b56b8d3468fd4688e9707cfc94afde7`
- head: `aibrix/gateway-plugins:f7cc36a868a730cb57480c80c3d28d2b079ac8e4`
- cluster: kube context kind-aibrix-rf; node: kubelet v1.32.0, Debian GNU/Linux 12 (bookworm), containerd://1.7.24, arm64; engines: Deployment vllm-smollm2 (default), model smollm2-135m, image vllm/vllm-openai-cpu:v0.34.0-arm64
- harness: commit 1f177647260e6005f764743468a3908374c0d728 in every record of the session (the four readings and settle.json), none with uncommitted changes in harness/ or cluster/
- requests between S0 and S1: 20, 20 with status 200, max_tokens 16, routing strategy random; served by vllm-smollm2-6fc94bf85b-v88hn 14, vllm-smollm2-6fc94bf85b-xzdxg 6; engines unchanged for 10 s after 10.6 s

| state | image | read at (UTC) | running image ID | histogram lines per engine pod | percentile lines per engine pod |
|---|---|---|---|---|---|
| S0 | base | 2026-12-23T21:05:34.194+00:00 | sha256:4204c85eba566751f2297f3fcb9b0f5237579013ba5eca391fe395661cdd6670 | vllm-smollm2-6fc94bf85b-v88hn 235, vllm-smollm2-6fc94bf85b-xzdxg 235 | vllm-smollm2-6fc94bf85b-v88hn 0, vllm-smollm2-6fc94bf85b-xzdxg 0 |
| S0 | head | 2026-12-23T21:05:56.231+00:00 | sha256:4bad41224bee0e7d8c368f7365158a51503673a6758003a815464943006fb030 | vllm-smollm2-6fc94bf85b-v88hn 235, vllm-smollm2-6fc94bf85b-xzdxg 235 | vllm-smollm2-6fc94bf85b-v88hn 0, vllm-smollm2-6fc94bf85b-xzdxg 0 |
| S1 | head | 2026-12-23T21:06:42.046+00:00 | sha256:4bad41224bee0e7d8c368f7365158a51503673a6758003a815464943006fb030 | vllm-smollm2-6fc94bf85b-v88hn 241, vllm-smollm2-6fc94bf85b-xzdxg 241 | vllm-smollm2-6fc94bf85b-v88hn 36, vllm-smollm2-6fc94bf85b-xzdxg 36 |
| S1 | base | 2026-12-23T21:06:59.392+00:00 | sha256:4204c85eba566751f2297f3fcb9b0f5237579013ba5eca391fe395661cdd6670 | vllm-smollm2-6fc94bf85b-v88hn 241, vllm-smollm2-6fc94bf85b-xzdxg 241 | vllm-smollm2-6fc94bf85b-v88hn 36, vllm-smollm2-6fc94bf85b-xzdxg 36 |

| state | valid | differences between base and head | problems |
|---|---|---|---|
| S0 | yes | 0 | none |
| S1 | yes | 0 | none |

Notes:
- A reading is the gateway's /metrics page read through the API server's pod proxy, once two reads 2 s apart gave the same reduction with lines for both engine pods. The reduction keeps the sample lines of each histogram family and of its _p50, _p90 and _p99 gauges whose `pod` label is an engine pod, with `gateway_pod` set to GATEWAY_POD, sorted.
- A difference is a line that one arm's reduction has and the other lacks, in the same state.
- The reductions are placed beside this table; the pages stay in the session directory under runs/.

**Evidence passes**: both states valid and no difference in either: yes.
