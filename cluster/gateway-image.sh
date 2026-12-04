#!/usr/bin/env bash
# Run the gateway from a given aibrix/gateway-plugins image tag: the two arms
# of docs/design.md, section 5.7 run the images built from the base and from
# the head of the #3728 pull request on the same cluster.
#
# Build the image first, in the AIBrix checkout at the commit to run, so that
# it is tagged with that commit and not as nightly:
#   make -C ../aibrix docker-build-gateway-plugins IS_MAIN_BRANCH=false
#
# Apply the gateway overlay (for example cluster/aibrix-kvsync-blend-v5)
# before this script, not after: an overlay sets the image back to :nightly,
# as config/default does.
#
# Usage: cluster/gateway-image.sh <tag>      for example the commit's full SHA
# Env:   CLUSTER_NAME (default: aibrix-rf)
set -euo pipefail

TAG="${1:?usage: cluster/gateway-image.sh <tag>}"
CLUSTER_NAME="${CLUSTER_NAME:-aibrix-rf}"
K="kubectl --context kind-${CLUSTER_NAME}"
IMAGE="aibrix/gateway-plugins:${TAG}"

docker image inspect "$IMAGE" >/dev/null 2>&1 || { echo "error: $IMAGE is not in local Docker" >&2; exit 1; }
echo "==> Loading $IMAGE into the cluster"
kind load docker-image --name "$CLUSTER_NAME" "$IMAGE"
echo "==> Setting the gateway's image"
$K -n aibrix-system set image deployment/aibrix-gateway-plugins "gateway-plugin=${IMAGE}"
$K -n aibrix-system rollout status --timeout=5m deployment/aibrix-gateway-plugins
echo "==> Running gateway pod"
$K -n aibrix-system get pods -l app=gateway-plugins \
  -o jsonpath='{range .items[*]}{.metadata.name} {.spec.containers[0].image} {.status.containerStatuses[0].imageID}{"\n"}{end}'
echo "Local image ID: $(docker image inspect "$IMAGE" --format '{{.Id}}')"
