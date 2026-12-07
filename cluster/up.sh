#!/usr/bin/env bash
# Create a local kind cluster and install AIBrix (pinned commit) plus the
# mocked vLLM engines.
#
# Usage: cluster/up.sh
# Env:   AIBRIX_DIR       path to the AIBrix checkout (default: ../aibrix)
#        CLUSTER_NAME     kind cluster name (default: aibrix-rf)
#        KIND_NODE_IMAGE  node image (default: v1.32.0, the version of every run
#                         since 2026-11-30; upstream's installation tests now
#                         use v1.34.11)
#        SKIP_BUILD=1     reuse images already built locally
#        AIBRIX_COMMIT    the commit the checkout must be at (default: the pin
#                         below); 1ec8682d404d builds the cluster of the
#                         #3728 verification arms, after cluster/down.sh
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
AIBRIX_DIR="${AIBRIX_DIR:-$REPO/../aibrix}"
# Upstream main on 2026-12-07, which contains the #3728 fix (docs/design.md,
# section 5.9, P1). Earlier pins: 5eb34877ee63 until 2026-12-04, then
# 1ec8682d404d, the base of the #3728 pull request (section 5.7).
AIBRIX_COMMIT="${AIBRIX_COMMIT:-1d3b1b005a06}"
CLUSTER_NAME="${CLUSTER_NAME:-aibrix-rf}"
KIND_NODE_IMAGE="${KIND_NODE_IMAGE:-kindest/node:v1.32.0}"
KCTX="kind-${CLUSTER_NAME}"
K="kubectl --context ${KCTX}"
IMAGES=(aibrix/controller-manager:nightly aibrix/gateway-plugins:nightly aibrix/vllm-mock:nightly)

log() { printf '\n==> %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

log "Checking prerequisites"
for t in docker kind kubectl make; do
  command -v "$t" >/dev/null || die "$t not found"
done
docker info >/dev/null 2>&1 || die "Docker is not running (start Docker Desktop)"
[ -d "$AIBRIX_DIR/.git" ] || die "AIBrix checkout not found at $AIBRIX_DIR"
head="$(git -C "$AIBRIX_DIR" rev-parse HEAD)"
case "$head" in
  "$AIBRIX_COMMIT"*) ;;
  *) die "AIBrix checkout is at $head, expected $AIBRIX_COMMIT" ;;
esac
[ -z "$(git -C "$AIBRIX_DIR" status --porcelain)" ] || die "AIBrix checkout has local changes"

log "Creating kind cluster '$CLUSTER_NAME' ($KIND_NODE_IMAGE)"
if kind get clusters | grep -qx "$CLUSTER_NAME"; then
  echo "cluster exists, reusing it"
else
  kind create cluster --name "$CLUSTER_NAME" --image "$KIND_NODE_IMAGE" --config "$HERE/kind-config.yaml"
fi

if [ "${SKIP_BUILD:-}" != "1" ]; then
  log "Building images from $AIBRIX_DIR at $AIBRIX_COMMIT"
  # The AIBrix Makefile tags each image with the commit and with :nightly.
  make -C "$AIBRIX_DIR" docker-build-controller-manager docker-build-gateway-plugins
  docker build -t aibrix/vllm-mock:nightly -f "$AIBRIX_DIR/development/app/Dockerfile" "$AIBRIX_DIR/development/app"
else
  # :nightly must be the images of the commit checked above, not of another pin.
  full="$(git -C "$AIBRIX_DIR" rev-parse HEAD)"
  for repo in aibrix/controller-manager aibrix/gateway-plugins; do
    want="$(docker image inspect --format '{{.Id}}' "$repo:$full" 2>/dev/null)" \
      || die "SKIP_BUILD=1 but $repo:$full is not built"
    [ "$want" = "$(docker image inspect --format '{{.Id}}' "$repo:nightly" 2>/dev/null)" ] \
      || die "SKIP_BUILD=1 but $repo:nightly is not $repo:$full"
  done
fi

log "Loading images into the cluster"
kind load docker-image --name "$CLUSTER_NAME" "${IMAGES[@]}"

log "Installing dependencies (Envoy Gateway, Ray CRDs) and AIBrix CRDs"
$K apply -k "$AIBRIX_DIR/config/dependency" --server-side
$K apply -k "$AIBRIX_DIR/config/crd" --server-side
$K -n envoy-gateway-system wait --for=condition=Available --timeout=5m deployment/envoy-gateway

log "Installing AIBrix control plane"
$K apply -k "$HERE/aibrix" --server-side
# rollout status, not the Available condition: gateway-plugins runs one
# replica with maxUnavailable=1, so it reports Available with no ready pod.
for d in aibrix-redis-master aibrix-controller-manager aibrix-gateway-plugins; do
  $K -n aibrix-system rollout status --timeout=5m "deployment/$d"
done

log "Waiting for the Envoy proxy that Envoy Gateway creates for the AIBrix gateway"
sel="gateway.envoyproxy.io/owning-gateway-name=aibrix-eg"
for _ in $(seq 1 60); do
  [ -n "$($K -n envoy-gateway-system get deploy -l "$sel" -o name)" ] && break
  sleep 2
done
$K -n envoy-gateway-system rollout status --timeout=5m "$($K -n envoy-gateway-system get deploy -l "$sel" -o name)"

log "Installing mocked vLLM engines"
$K apply -k "$HERE/mock"
$K -n default rollout status --timeout=5m deployment/mock-llama2-7b

log "Done"
$K get pods -A -o wide
echo
echo "Next: cluster/smoke.sh sends one request through the gateway."
