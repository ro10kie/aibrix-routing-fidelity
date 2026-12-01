#!/usr/bin/env bash
# Send one chat request through the AIBrix gateway to the mocked engines and
# print which pod served it.
#
# Usage: cluster/smoke.sh
# Env:   CLUSTER_NAME (default: aibrix-rf), LOCAL_PORT (default: 8888)
set -euo pipefail

CLUSTER_NAME="${CLUSTER_NAME:-aibrix-rf}"
LOCAL_PORT="${LOCAL_PORT:-8888}"
K="kubectl --context kind-${CLUSTER_NAME}"

# Envoy Gateway names the proxy Service with a hash suffix, so find it by label.
svc="$($K -n envoy-gateway-system get svc \
  -l gateway.envoyproxy.io/owning-gateway-name=aibrix-eg \
  -o jsonpath='{.items[0].metadata.name}')"
[ -n "$svc" ] || { echo "error: gateway Service not found" >&2; exit 1; }

$K -n envoy-gateway-system port-forward "svc/$svc" "${LOCAL_PORT}:80" >/dev/null 2>&1 &
pf=$!
trap 'kill $pf 2>/dev/null || true' EXIT
for _ in $(seq 1 30); do
  curl -s -o /dev/null "http://127.0.0.1:${LOCAL_PORT}/" && break
  sleep 0.5
done

curl -sS -D - "http://127.0.0.1:${LOCAL_PORT}/v1/chat/completions" \
  -H 'Content-Type: application/json' \
  -H 'routing-strategy: prefix-cache' \
  -d '{"model": "llama2-7b", "messages": [{"role": "user", "content": "hello"}], "max_tokens": 8}'
echo
