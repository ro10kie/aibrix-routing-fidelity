#!/usr/bin/env bash
# A StormService role with updateStrategy InPlaceIfPossible recreates its pods on
# an image-only change when the template leaves a field to Kubernetes defaulting
# that the controller's comparison does not normalize
# (normalizePodForInPlaceComparison, pkg/controller/roleset/inplace_update.go).
# The API server fills such a field in on the pod, the StormService template
# keeps it unset, and the comparison sees a non-image change.
#
# Two such fields, each with a control that spells the default out:
#   noapi      env POD_IP from fieldRef {fieldPath: status.podIP}; the API server
#              adds fieldRef.apiVersion "v1" on the pod
#   api        the same with apiVersion: v1 spelled out (control)
#   probe      a readinessProbe (exec true) that sets only periodSeconds; the API
#              server adds timeoutSeconds 1, successThreshold 1 and
#              failureThreshold 3 on the pod
#   probefull  the same probe with those three spelled out (control)
# All four get the same image-only change. Expected from the controller's own
# comment (normalizePodSpecRuntimeFields: such defaults "should not force an
# otherwise image-only update to recreate the pod") and the docs ("Pod in-place
# update eligibility"): every pod is updated in place (same name, UID and IP).
#
# Needs: the AIBrix controller manager with the StormService CRDs, and two
# images that both have `sleep` and `true` (defaults: images already on the
# local kind node; elsewhere for example IMAGE_A=busybox:1.36 IMAGE_B=busybox:1.37).
#
# Usage: repro.sh   (bash 3.2 or later)
# Env:   KCTX (kubectl context, default: current), NS (default), IMAGE_A, IMAGE_B
set -euo pipefail

NS="${NS:-default}"
IMAGE_A="${IMAGE_A:-busybox:stable}"
IMAGE_B="${IMAGE_B:-docker.io/aibrix/vllm-mock:nightly}"
K=(kubectl ${KCTX:+--context "$KCTX"} -n "$NS")
VARIANTS=(noapi api probe probefull)

extra() {  # $1 = variant; the container fields that differ between variants
  case "$1" in
    noapi|api)
      cat <<'YAML'
                  env:
                    - name: POD_IP
                      valueFrom:
                        fieldRef:
                          fieldPath: status.podIP
YAML
      [ "$1" = api ] && echo "                          apiVersion: v1"
      ;;
    probe|probefull)
      cat <<'YAML'
                  readinessProbe:
                    exec:
                      command: ["true"]
                    periodSeconds: 5
YAML
      if [ "$1" = probefull ]; then
        echo "                    timeoutSeconds: 1"
        echo "                    successThreshold: 1"
        echo "                    failureThreshold: 3"
      fi
      ;;
  esac
  return 0
}

manifest() {  # $1 = variant
  cat <<YAML
apiVersion: orchestration.aibrix.ai/v1alpha1
kind: StormService
metadata:
  name: inplace-fallback-$1
spec:
  replicas: 1
  selector:
    matchLabels:
      app: inplace-fallback-$1
  updateStrategy:
    type: InPlaceUpdate
  template:
    metadata:
      labels:
        app: inplace-fallback-$1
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
$(extra "$1")
YAML
}

cleanup() { for v in "${VARIANTS[@]}"; do "${K[@]}" delete stormservice "inplace-fallback-$v" --ignore-not-found --wait=true >/dev/null; done; }
trap cleanup EXIT

pod_of() {  # $1 = variant; prints "name uid ip image restarts ready imageID" of its one pod not being deleted
  "${K[@]}" get pods -l "storm-service-name=inplace-fallback-$1" \
    -o jsonpath='{range .items[*]}{.metadata.name} {.metadata.uid} {.status.podIP} {.spec.containers[0].image} {.status.containerStatuses[0].restartCount} {.status.containerStatuses[0].ready} {.status.containerStatuses[0].imageID} {.metadata.deletionTimestamp}{"\n"}{end}' \
    | awk 'NF == 7 {print; exit}'
}

wait_for() {  # $1 = variant, $2 = image, $3 = imageID to move away from (optional)
  # Waits until the pod's spec has the image and a ready container runs another
  # image than $3. Right after the patch the spec already names the new image
  # while the old container is still running and ready, so the spec alone is
  # not enough.
  for _ in $(seq 1 90); do
    read -r _ _ _ image _ ready id _ <<<"$(pod_of "$1") x x x x x x x"
    [ "$image" = "$2" ] && [ "$ready" = true ] && [ "$id" != "${3:-}" ] && return 0
    sleep 2
  done
  echo "timed out waiting for inplace-fallback-$1 on $2" >&2; return 1
}

for v in "${VARIANTS[@]}"; do manifest "$v" | "${K[@]}" apply -f - >/dev/null; done
for v in "${VARIANTS[@]}"; do wait_for "$v" "$IMAGE_A"; done
before=()
for v in "${VARIANTS[@]}"; do before+=("$(pod_of "$v")"); done

started="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
for v in "${VARIANTS[@]}"; do
  "${K[@]}" patch stormservice "inplace-fallback-$v" --type=json \
    -p "[{\"op\":\"replace\",\"path\":\"/spec/template/spec/roles/0/template/spec/containers/0/image\",\"value\":\"$IMAGE_B\"}]" >/dev/null
done
i=0
for v in "${VARIANTS[@]}"; do
  read -r _ _ _ _ _ _ id0 <<<"${before[$i]}"
  wait_for "$v" "$IMAGE_B" "$id0"
  i=$((i + 1))
done

printf '%-10s %-8s %-8s %-8s %-9s %s\n' variant same-pod same-uid same-ip restarts "pod before -> after"
i=0
for v in "${VARIANTS[@]}"; do
  read -r n0 u0 i0 _ r0 _ <<<"${before[$i]}"
  read -r n1 u1 i1 _ r1 _ <<<"$(pod_of "$v")"
  printf '%-10s %-8s %-8s %-8s %-9s %s -> %s\n' "$v" "$([ "$n0" = "$n1" ] && echo yes || echo no)" \
    "$([ "$u0" = "$u1" ] && echo yes || echo no)" "$([ "$i0" = "$i1" ] && echo yes || echo no)" \
    "$r0->$r1" "$n0" "$n1"
  i=$((i + 1))
done
echo
echo "RoleSet events since $started:"
"${K[@]}" get events --field-selector involvedObject.kind=RoleSet \
  -o jsonpath='{range .items[*]}{.lastTimestamp} {.reason} {.message}{"\n"}{end}' \
  | awk -v t="$started" '$1 >= t && /inplace-fallback/' | sort
