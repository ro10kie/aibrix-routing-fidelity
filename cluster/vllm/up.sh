#!/usr/bin/env bash
# Add two vLLM CPU engines that publish KV events to the cluster made by
# cluster/up.sh, and turn on KV-event sync in the gateway.
#
# Usage: cluster/vllm/up.sh
# Env:   CLUSTER_NAME (default: aibrix-rf)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLUSTER_NAME="${CLUSTER_NAME:-aibrix-rf}"
K="kubectl --context kind-${CLUSTER_NAME}"
IMAGE="vllm/vllm-openai-cpu:v0.34.0-arm64"

log() { printf '\n==> %s\n' "$*"; }

log "Loading $IMAGE into the cluster (pulled first if missing locally)"
if ! docker exec "${CLUSTER_NAME}-control-plane" crictl inspecti "docker.io/$IMAGE" >/dev/null 2>&1; then
  docker image inspect "$IMAGE" >/dev/null 2>&1 || docker pull "$IMAGE"
  kind load docker-image --name "$CLUSTER_NAME" "$IMAGE"
else
  echo "already in the node"
fi

log "Turning on KV-event sync and the remote tokenizer in the gateway"
# All three are required. Cache initialisation rejects KV sync unless the
# remote tokenizer is on and the tokenizer type is "remote"
# (pkg/cache/kv_event_manager_zmq.go); AIBrix's deployment sets the type to
# "character", and the KV-event-sync doc does not mention it. The tokenizer
# endpoint is discovered per pod (port 8000 of pods labelled as vLLM).
$K -n aibrix-system set env deployment/aibrix-gateway-plugins \
  AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED=true \
  AIBRIX_PREFIX_CACHE_USE_REMOTE_TOKENIZER=true \
  AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE=remote
$K -n aibrix-system rollout status --timeout=5m deployment/aibrix-gateway-plugins

log "Deploying vLLM engines (the first start downloads the model)"
$K apply -f "$HERE/vllm.yaml"
$K -n default rollout status --timeout=20m deployment/vllm-smollm2

$K -n default get pods -l app=vllm-smollm2 -o wide
