#!/usr/bin/env bash
# A StormService role with updateStrategy InPlaceIfPossible recreates its pods on
# an image-only change when the template leaves a field to Kubernetes defaulting
# that the controller's comparison does not normalize. Here that field is
# fieldRef.apiVersion: the API server sets it to "v1" on the pod, the
# StormService template keeps it unset, and normalizePodForInPlaceComparison
# (pkg/controller/roleset/inplace_update.go) does not strip it.
#
# Two StormServices differ only in that one field:
#   noapi: env POD_IP from fieldRef {fieldPath: status.podIP}
#   api:   the same with apiVersion: v1 spelled out (the control)
# Both get the same image-only change. Expected by the docs ("Pod in-place
# update eligibility"): both pods are updated in place (same name, UID and IP).
#
# Needs: the AIBrix controller manager with the StormService CRDs, and two
# images that both have `sleep` (defaults: images already on the local kind node;
# elsewhere for example IMAGE_A=busybox:1.36 IMAGE_B=busybox:1.37).
#
# Usage: repro.sh   (bash 3.2 or later)
# Env:   KCTX (kubectl context, default: current), NS (default), IMAGE_A, IMAGE_B
set -euo pipefail

NS="${NS:-default}"
IMAGE_A="${IMAGE_A:-busybox:stable}"
IMAGE_B="${IMAGE_B:-docker.io/aibrix/vllm-mock:nightly}"
K=(kubectl ${KCTX:+--context "$KCTX"} -n "$NS")
VARIANTS=(noapi api)

manifest() {  # $1 = variant
  local apiv=""
  [ "$1" = api ] && apiv="                          apiVersion: v1"
  cat <<YAML
apiVersion: orchestration.aibrix.ai/v1alpha1
kind: StormService
metadata:
  name: inplace-fieldref-$1
spec:
  replicas: 1
  selector:
    matchLabels:
      app: inplace-fieldref-$1
  updateStrategy:
    type: InPlaceUpdate
  template:
    metadata:
      labels:
        app: inplace-fieldref-$1
    spec:
      updateStrategy: Parallel
      roles:
        - name: server
          replicas: 1
          updateStrategy:
            type: InPlaceIfPossible
            maxUnavailable: 1
            maxSurge: 0
          template:
            spec:
              terminationGracePeriodSeconds: 5
              containers:
                - name: server
                  image: $IMAGE_A
                  command: ["sleep", "3600"]
                  env:
                    - name: POD_IP
                      valueFrom:
                        fieldRef:
$apiv
                          fieldPath: status.podIP
YAML
}

cleanup() { for v in "${VARIANTS[@]}"; do "${K[@]}" delete stormservice "inplace-fieldref-$v" --ignore-not-found --wait=true >/dev/null; done; }
trap cleanup EXIT

pod_of() {  # $1 = variant; prints "name uid ip image restarts ready" of its one pod not being deleted
  "${K[@]}" get pods -l "storm-service-name=inplace-fieldref-$1" \
    -o jsonpath='{range .items[*]}{.metadata.name} {.metadata.uid} {.status.podIP} {.spec.containers[0].image} {.status.containerStatuses[0].restartCount} {.status.containerStatuses[0].ready} {.metadata.deletionTimestamp}{"\n"}{end}' \
    | awk 'NF == 6 {print; exit}'
}

wait_for() {  # $1 = variant, $2 = image; waits until its pod runs that image and is ready
  for _ in $(seq 1 90); do
    read -r _ _ _ image _ ready _ <<<"$(pod_of "$1") x x x x x x"
    [ "$image" = "$2" ] && [ "$ready" = true ] && return 0
    sleep 2
  done
  echo "timed out waiting for inplace-fieldref-$1 on $2" >&2; return 1
}

for v in "${VARIANTS[@]}"; do manifest "$v" | sed '/^$/d' | "${K[@]}" apply -f - >/dev/null; done
for v in "${VARIANTS[@]}"; do wait_for "$v" "$IMAGE_A"; done
before_noapi="$(pod_of noapi)"
before_api="$(pod_of api)"

started="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
for v in "${VARIANTS[@]}"; do
  "${K[@]}" patch stormservice "inplace-fieldref-$v" --type=json \
    -p "[{\"op\":\"replace\",\"path\":\"/spec/template/spec/roles/0/template/spec/containers/0/image\",\"value\":\"$IMAGE_B\"}]" >/dev/null
done
for v in "${VARIANTS[@]}"; do wait_for "$v" "$IMAGE_B"; done

printf '%-6s %-8s %-8s %-8s %-9s %s\n' variant same-pod same-uid same-ip restarts "pod before -> after"
for v in "${VARIANTS[@]}"; do
  eval "b=\$before_$v"
  read -r n0 u0 i0 _ r0 _ <<<"$b"
  read -r n1 u1 i1 _ r1 _ <<<"$(pod_of "$v")"
  printf '%-6s %-8s %-8s %-8s %-9s %s -> %s\n' "$v" "$([ "$n0" = "$n1" ] && echo yes || echo no)" \
    "$([ "$u0" = "$u1" ] && echo yes || echo no)" "$([ "$i0" = "$i1" ] && echo yes || echo no)" \
    "$r0->$r1" "$n0" "$n1"
done
echo
echo "RoleSet events since $started:"
"${K[@]}" get events --field-selector involvedObject.kind=RoleSet \
  -o jsonpath='{range .items[*]}{.lastTimestamp} {.reason} {.message}{"\n"}{end}' \
  | awk -v t="$started" '$1 >= t && /inplace-fieldref/' | sort
