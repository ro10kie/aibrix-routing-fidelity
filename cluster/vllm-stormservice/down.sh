#!/usr/bin/env bash
# Undo cluster/vllm-stormservice/up.sh: delete the StormService and scale the
# engine Deployment of cluster/vllm back to two replicas.
set -euo pipefail

CLUSTER_NAME="${CLUSTER_NAME:-aibrix-rf}"
K="kubectl --context kind-${CLUSTER_NAME}"

$K -n default delete stormservice vllm-smollm2-ss --ignore-not-found --wait=true
$K -n default wait --for=delete pod -l app=vllm-smollm2-ss --timeout=5m || true
$K -n default scale deployment/vllm-smollm2 --replicas=2
$K -n default rollout status --timeout=20m deployment/vllm-smollm2
