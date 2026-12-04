#!/usr/bin/env bash
# The KV event sync guide tells vLLM users to pass five flags that vLLM 0.34.0
# does not have.
#
# The guide (docs/source/features/scaling-performance/kv-event-sync.rst,
# "vLLM Configuration"; step 3 of "Quick Start" repeats the first four) passes
#   --enable-kv-cache-events --kv-events-publisher=zmq
#   --kv-events-endpoint=tcp://*:5557 --kv-events-replay-endpoint=tcp://*:5558
#   --kv-events-buffer-steps=10000
# vLLM 0.34.0 has one KV-event argument, --kv-events-config, which takes the same
# settings as JSON (vllm/engine/arg_utils.py, vllm/config/kv_events.py).
#
# Starts two pods from the vLLM image, one after the other, that differ only in
# those arguments and in their names (pod name, --served-model-name and model
# label):
#   guide    the five flags
#   control  --kv-events-config with the same five settings
# and reports how each one ends: its exit code and last log lines, or its
# readiness, its listening ZMQ ports (5557 events, 5558 replay) and the
# gateway's subscription to it. Each pod has the kv-events-enabled label and a
# model name of its own, so the gateway subscribes to it without routing any
# other model's requests to it.
#
# Needs: the image and model of cluster/vllm/vllm.yaml on the node (the model in
# the node's /var/lib/hf-cache), and memory for one more engine; on the laptop
# cluster, scale deploy/vllm-smollm2 to one replica first and back to two
# afterwards (the script does not scale anything). The subscription line
# needs the AIBrix gateway with KV-event sync on; without it the line is absent.
#
# Usage: repro.sh
# Env:   KCTX (kubectl context, default: current), NS (default),
#        IMAGE (vllm/vllm-openai-cpu:v0.34.0-arm64),
#        MODEL (HuggingFaceTB/SmolLM2-135M-Instruct)
set -euo pipefail

NS="${NS:-default}"
IMAGE="${IMAGE:-vllm/vllm-openai-cpu:v0.34.0-arm64}"
MODEL="${MODEL:-HuggingFaceTB/SmolLM2-135M-Instruct}"
K=(kubectl ${KCTX:+--context "$KCTX"})

kv_args() {  # $1 = variant
  case "$1" in
    guide) cat <<'YAML'
        - --enable-kv-cache-events
        - --kv-events-publisher=zmq
        - --kv-events-endpoint=tcp://*:5557
        - --kv-events-replay-endpoint=tcp://*:5558
        - --kv-events-buffer-steps=10000
YAML
      ;;
    control) cat <<'YAML'
        - '--kv-events-config={"enable_kv_cache_events":true,"publisher":"zmq","endpoint":"tcp://*:5557","replay_endpoint":"tcp://*:5558","buffer_steps":10000}'
YAML
      ;;
  esac
}

manifest() {  # $1 = variant; the engine container of cluster/vllm/vllm.yaml with other KV-event arguments
  cat <<YAML
apiVersion: v1
kind: Pod
metadata:
  name: kv-flags-$1
  namespace: $NS
  labels:
    app: kv-flags
    model.aibrix.ai/name: kv-flags-$1
    model.aibrix.ai/port: "8000"
    model.aibrix.ai/engine: vllm
    model.aibrix.ai/kv-events-enabled: "true"
spec:
  restartPolicy: Never
  terminationGracePeriodSeconds: 5
  containers:
    - name: vllm
      image: $IMAGE
      imagePullPolicy: IfNotPresent
      args:
        - $MODEL
        - --served-model-name=kv-flags-$1
        - --port=8000
        - --max-model-len=2048
        - '--compilation-config={"mode":0}'
$(kv_args "$1")
      env:
        - name: HF_HOME
          value: /hf-cache
        - name: VLLM_CPU_KVCACHE_SPACE
          value: "1"
      ports:
        - containerPort: 8000
        - containerPort: 5557
        - containerPort: 5558
      readinessProbe:
        httpGet:
          path: /health
          port: 8000
        periodSeconds: 5
      resources:
        requests:
          cpu: "1"
          memory: 1Gi
        limits:
          memory: 4Gi
      volumeMounts:
        - name: hf-cache
          mountPath: /hf-cache
        - name: shm
          mountPath: /dev/shm
  volumes:
    - name: hf-cache
      hostPath:
        path: /var/lib/hf-cache
        type: DirectoryOrCreate
    - name: shm
      emptyDir:
        medium: Memory
        sizeLimit: 1Gi
YAML
}

cleanup() { for v in guide control; do "${K[@]}" -n "$NS" delete pod "kv-flags-$v" --ignore-not-found --wait=false >/dev/null; done; }
trap cleanup EXIT

ended() {  # $1 = pod; prints "phase exit-code" once it has stopped, or nothing
  "${K[@]}" -n "$NS" get pod "$1" \
    -o jsonpath='{.status.phase} {.status.containerStatuses[0].state.terminated.exitCode}' \
    | awk '$1 == "Failed" || $1 == "Succeeded"'
}

echo "== guide: the five flags"
manifest guide | "${K[@]}" apply -f - >/dev/null
end=""
for _ in $(seq 1 90); do end="$(ended kv-flags-guide)"; [ -n "$end" ] && break; sleep 2; done
read -r phase code <<<"${end:-running? n/a}"
echo "   pod phase $phase, exit code $code; last log lines:"
"${K[@]}" -n "$NS" logs kv-flags-guide 2>&1 | tail -2 | sed 's/^/     /'
"${K[@]}" -n "$NS" delete pod kv-flags-guide --wait=true >/dev/null

echo
echo "== control: --kv-events-config"
started="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
manifest control | "${K[@]}" apply -f - >/dev/null
ready=no
for _ in $(seq 1 120); do
  [ "$("${K[@]}" -n "$NS" get pod kv-flags-control -o jsonpath='{.status.containerStatuses[0].ready}')" = true ] && { ready=yes; break; }
  [ -n "$(ended kv-flags-control)" ] && break
  sleep 5
done
echo "   ready: $ready; $(ended kv-flags-control | awk '{print "stopped: phase " $1 ", exit code " $2}')"
if [ "$ready" = yes ]; then
  # LISTEN sockets (state 0A) on 5557 (0x15B5) and 5558 (0x15B6)
  ports="$("${K[@]}" -n "$NS" exec kv-flags-control -c vllm -- cat /proc/net/tcp /proc/net/tcp6 \
    | awk '$4 == "0A" && $2 ~ /:15B5$/ {e = "5557"} $4 == "0A" && $2 ~ /:15B6$/ {r = "5558"} END {print e, r}')"
  echo "   listening: ${ports:-none}"
  sleep 5
  # The subscription, and the replay request the gateway sends on subscribing (port 5558).
  sub="$("${K[@]}" -n aibrix-system logs deploy/aibrix-gateway-plugins -c gateway-plugin --since-time="$started" \
    | grep -E "Subscribed to KV events for pod $NS/kv-flags-control|Replayed .* for $NS/kv-flags-control" \
    | sed -E 's/^[IWEF][0-9]{4} [0-9:.]+ +[0-9]+ /     /' || true)"
  echo "   gateway:"
  echo "${sub:-     <no subscription line>}"
else
  "${K[@]}" -n "$NS" logs kv-flags-control 2>&1 | tail -5 | sed 's/^/     /'
fi
