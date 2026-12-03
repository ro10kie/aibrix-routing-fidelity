#!/usr/bin/env bash
# Engine restart inside the same pod: the gateway routes the next request for a
# warm prefix to the restarted engine, whose KV cache is empty.
#
# Needs a cluster with:
#   - AIBrix gateway plugins with KV-event sync on:
#       AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED=true
#       AIBRIX_PREFIX_CACHE_USE_REMOTE_TOKENIZER=true
#       AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE=remote
#     and, so that the routing decision follows the prefix match alone and is
#     logged per pod, auto-blend off and router logging at verbosity 4:
#       AIBRIX_ROUTING_AUTO_BLEND_LOAD_BALANCE_WEIGHT=0
#       AIBRIX_ROUTING_AUTO_BLEND_PREFIX_CACHE_LOAD_BALANCE_WEIGHT=0
#       args: -vmodule=router=4
#   - two or more vLLM pods of one model with KV events published on :5557 and
#     replay on :5558, labelled model.aibrix.ai/kv-events-enabled=true.
#
# Usage: repro.sh
# Env:   KCTX (kubectl context, default: current), NS (default), SELECTOR
#        (app=vllm-smollm2), CONTAINER (vllm), MODEL (smollm2-135m),
#        RESTART: how the engine container is made to restart in place:
#          pid1         kill PID 1, the vLLM API server (default)
#          engine-core  SIGKILL only the engine core process, as a crash of the
#                       engine would. vLLM's API server then exits on its own
#                       (terminate_if_errored in vllm/entrypoints/launchers/
#                       launcher.py, unless VLLM_KEEP_ALIVE_ON_ENGINE_DEATH=1),
#                       and the kubelet restarts the container.
set -euo pipefail

NS="${NS:-default}"
SELECTOR="${SELECTOR:-app=vllm-smollm2}"
CONTAINER="${CONTAINER:-vllm}"
MODEL="${MODEL:-smollm2-135m}"
RESTART="${RESTART:-pid1}"
K=(kubectl ${KCTX:+--context "$KCTX"})
PORT=18888

# A system prompt of several full KV blocks (about 700 tokens with SmolLM2).
PROMPT="$(for i in $(seq 1 45); do printf 'Note %d: record %d is filed under shelf %d. ' "$i" "$((i * 37))" "$((i * 11))"; done)"
BODY="{\"model\":\"$MODEL\",\"max_tokens\":8,\"temperature\":0,\"messages\":[{\"role\":\"system\",\"content\":\"$PROMPT\"},{\"role\":\"user\",\"content\":\"Which shelf holds record 74?\"}]}"

svc="$("${K[@]}" -n envoy-gateway-system get svc -l gateway.envoyproxy.io/owning-gateway-name=aibrix-eg -o jsonpath='{.items[0].metadata.name}')"
"${K[@]}" -n envoy-gateway-system port-forward "svc/$svc" "$PORT:80" >/dev/null 2>&1 &
pf=$!
trap 'kill $pf 2>/dev/null || true' EXIT
for _ in $(seq 1 30); do curl -s -o /dev/null "http://127.0.0.1:$PORT/" && break; sleep 0.5; done

send() {  # prints "<target-pod> <request-id>"
  curl -s -D - -o /dev/null "http://127.0.0.1:$PORT/v1/chat/completions" \
    -H 'Content-Type: application/json' -H 'routing-strategy: prefix-cache' -d "$BODY" \
    | tr -d '\r' | awk -F': ' 'tolower($1)=="target-pod"{t=$2} tolower($1)=="request-id"{r=$2} END{print t, r}'
}
hits() {  # vllm:prefix_cache_hits_total of a pod, in tokens
  "${K[@]}" get --raw "/api/v1/namespaces/$NS/pods/$1:8000/proxy/metrics" \
    | awk '/^vllm:prefix_cache_hits_total/{s+=$2} END{printf "%d\n", s}'
}
gateway_match() {  # the prefix-cache router's log line for a request ID
  "${K[@]}" -n aibrix-system logs deploy/aibrix-gateway-plugins -c gateway-plugin --since=5m \
    | grep "request_id=\"$1\"" | grep -o 'matched_pods=[^ ]*' | tail -1
}

echo "1. Warm a shared prefix (same request twice)"
read -r pod1 _ < <(send)
read -r pod rid < <(send)
echo "   routed to $pod1, then $pod; gateway: $(gateway_match "$rid")"

before="$("${K[@]}" -n "$NS" get pod "$pod" -o jsonpath="{.status.podIP} {.status.containerStatuses[?(@.name=='$CONTAINER')].restartCount}")"
case "$RESTART" in
  pid1)        how="kill PID 1";                 cmd=(kill 1) ;;
  engine-core) how="SIGKILL the engine core";    cmd=(pkill -9 -f "VLLM::EngineCore") ;;
  *) echo "unknown RESTART=$RESTART" >&2; exit 2 ;;
esac
echo "2. Restart the engine container of $pod in place ($how); IP and restartCount before: $before"
"${K[@]}" -n "$NS" exec "$pod" -c "$CONTAINER" -- "${cmd[@]}"
"${K[@]}" -n "$NS" wait --for=condition=Ready=false "pod/$pod" --timeout=60s >/dev/null
"${K[@]}" -n "$NS" wait --for=condition=Ready "pod/$pod" --timeout=300s >/dev/null
after="$("${K[@]}" -n "$NS" get pod "$pod" -o jsonpath="{.status.podIP} {.status.containerStatuses[?(@.name=='$CONTAINER')].restartCount}")"
echo "   Ready again; IP and restartCount after: $after"
sleep 5

echo "3. Send the same request again"
h0="$(hits "$pod")"
read -r target rid < <(send)
h1="$(hits "$pod")"
echo "   routed to $target; gateway: $(gateway_match "$rid")"
echo "   prefix-cache hit tokens on $pod for this request: $((h1 - h0))"
if [ "$target" = "$pod" ] && [ "$((h1 - h0))" -eq 0 ]; then
  echo "RESULT: routed to the restarted engine on its old prefix entries; the engine reused nothing."
else
  echo "RESULT: not reproduced in this run (see the lines above)."
fi
