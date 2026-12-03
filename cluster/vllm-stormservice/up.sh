#!/usr/bin/env bash
# Replace the engine Deployment of cluster/vllm with the same two engines
# managed by an in-place-updating StormService (stormservice.yaml).
#
# An in-place update completes only when the container's image ID changes
# (pkg/controller/roleset/inplace_update.go in AIBrix), so the fault needs a
# second image with the same contents and a different ID: IMAGE_B is IMAGE_A
# with one extra label, built locally.
#
# Usage: cluster/vllm-stormservice/up.sh     (cluster/vllm-stormservice/down.sh undoes it)
# Env:   CLUSTER_NAME (default: aibrix-rf)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLUSTER_NAME="${CLUSTER_NAME:-aibrix-rf}"
K="kubectl --context kind-${CLUSTER_NAME}"
IMAGE_A="vllm/vllm-openai-cpu:v0.34.0-arm64"
IMAGE_B="aibrix-rf/vllm-openai-cpu:v0.34.0-arm64-relabel"

log() { printf '\n==> %s\n' "$*"; }

log "Building $IMAGE_B (= $IMAGE_A plus one label) and loading it into the cluster"
if ! docker exec "${CLUSTER_NAME}-control-plane" crictl inspecti "docker.io/$IMAGE_B" >/dev/null 2>&1; then
  printf 'FROM %s\nLABEL aibrix-rf.variant=relabel\n' "$IMAGE_A" | docker build -t "$IMAGE_B" -
  kind load docker-image --name "$CLUSTER_NAME" "$IMAGE_B"
else
  echo "already in the node"
fi

log "Scaling the engine Deployment to 0, so the gateway sees only the StormService engines"
$K -n default scale deployment/vllm-smollm2 --replicas=0
$K -n default wait --for=delete pod -l app=vllm-smollm2 --timeout=5m

log "Deploying the StormService"
$K apply -f "$HERE/stormservice.yaml"
for _ in $(seq 1 60); do
  [ "$($K -n default get pods -l app=vllm-smollm2-ss -o name | wc -l)" -ge 2 ] && break
  sleep 5
done
$K -n default wait --for=condition=Ready pod -l app=vllm-smollm2-ss --timeout=20m
$K -n default get pods -l app=vllm-smollm2-ss -o wide
