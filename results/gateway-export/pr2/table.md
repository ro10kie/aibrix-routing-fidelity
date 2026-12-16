# The gateway's export of engine histograms, base and head (gwexport-3)

Made by `uv run python -m harness.gatewayexport table --session runs/gwexport-3 --out results/gateway-export/pr2` from the four readings of the session. docs/design.md, section 5.20.

- base: `aibrix/gateway-plugins:b443880fe78b324b023374cc6543d393eb4802c9`
- head: `aibrix/gateway-plugins:018cc67346b573861aedc3d65bfbb12af8f8137c`
- cluster: kube context kind-aibrix-rf; node: kubelet v1.32.0, Debian GNU/Linux 12 (bookworm), containerd://1.7.24, arm64; engines: Deployment vllm-smollm2 (default), model smollm2-135m, image vllm/vllm-openai-cpu:v0.34.0-arm64
- harness: commit 3eed539de1ff10b4656510cd4f453c00ab6dbf75 in every record of the session (the four readings and settle.json), none with uncommitted changes in harness/ or cluster/
- requests between S0 and S1: 20, 20 with status 200, max_tokens 16, routing strategy random; served by vllm-smollm2-785666dbb9-4rfbr 11, vllm-smollm2-dp2-6b5ddc8c6f-rkrwc 9; engines unchanged for 10 s after 10.6 s

| state | image | read at (UTC) | running image ID | histogram lines per engine pod | percentile lines per engine pod |
|---|---|---|---|---|---|
| S0 | base | 2026-12-16T03:28:10.605+00:00 | sha256:99f4b1de74f8716e20488fbfe358523fa19b3abfc86ba3c24d3da160b440c1ed | vllm-smollm2-785666dbb9-4rfbr 235, vllm-smollm2-dp2-6b5ddc8c6f-rkrwc 235 | vllm-smollm2-785666dbb9-4rfbr 0, vllm-smollm2-dp2-6b5ddc8c6f-rkrwc 0 |
| S0 | head | 2026-12-16T03:28:29.682+00:00 | sha256:c5e3cc0613a971ec4f7ca3b000d03310fd49aaaee0d178674f7d16a6ecd8982b | vllm-smollm2-785666dbb9-4rfbr 235, vllm-smollm2-dp2-6b5ddc8c6f-rkrwc 235 | vllm-smollm2-785666dbb9-4rfbr 0, vllm-smollm2-dp2-6b5ddc8c6f-rkrwc 0 |
| S1 | head | 2026-12-16T03:29:06.089+00:00 | sha256:c5e3cc0613a971ec4f7ca3b000d03310fd49aaaee0d178674f7d16a6ecd8982b | vllm-smollm2-785666dbb9-4rfbr 241, vllm-smollm2-dp2-6b5ddc8c6f-rkrwc 241 | vllm-smollm2-785666dbb9-4rfbr 36, vllm-smollm2-dp2-6b5ddc8c6f-rkrwc 36 |
| S1 | base | 2026-12-16T03:29:24.769+00:00 | sha256:99f4b1de74f8716e20488fbfe358523fa19b3abfc86ba3c24d3da160b440c1ed | vllm-smollm2-785666dbb9-4rfbr 241, vllm-smollm2-dp2-6b5ddc8c6f-rkrwc 241 | vllm-smollm2-785666dbb9-4rfbr 36, vllm-smollm2-dp2-6b5ddc8c6f-rkrwc 36 |

| state | valid | differences between base and head | problems |
|---|---|---|---|
| S0 | yes | 0 | none |
| S1 | yes | 0 | none |

Notes:
- A reading is the gateway's /metrics page read through the API server's pod proxy, once two reads 2 s apart gave the same reduction with lines for both engine pods. The reduction keeps the sample lines of each histogram family and of its _p50, _p90 and _p99 gauges whose `pod` label is an engine pod, with `gateway_pod` set to GATEWAY_POD, sorted.
- A difference is a line that one arm's reduction has and the other lacks, in the same state.
- The reductions are placed beside this table; the pages stay in the session directory under runs/.

**Evidence passes**: both states valid and no difference in either: yes.
