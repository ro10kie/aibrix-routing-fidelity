#!/usr/bin/env bash
# Steps for reviewers of the fix for #3728: an engine container that restarts
# in place keeps its old prefixes in the gateway's KV-sync index.
#
# One new prompt is sent twice. The engine container of the pod that served it
# is stopped with crictl; the kubelet starts it again in the same pod, with the
# same IP. Then the same prompt is sent once more. For each request the script
# prints the pod it went to, the engine's cached_tokens and the router's
# prefix-cache score for each pod, then the gateway's log lines about the
# restarted pod and the three requests.
#
# Expected:
#   main     Request 3 goes to the restarted pod, scored 100, with
#            cached_tokens 0. No Unsubscribed or Subscribed line for the pod;
#            "KV event publisher <pod> restarted; resetting sequence and cached
#            view" only after request 3.
#   the fix  "Unsubscribed from KV events for pod <pod>" while the pod is
#            NotReady, then "Subscribed to KV events for pod <pod>" and
#            "Replayed N event batches from seq 0 for <pod>" once it is Ready.
#            On request 3 the restarted pod is scored 0.
#
# Needs:
#   - the cluster setup of #3728: KV-event sync on, the remote tokenizer;
#     auto-blend at its defaults, and the gateway started with -vmodule=router=4,
#     so that it logs each pod's prefix-cache score per request;
#   - two vLLM pods of one model, labelled model.aibrix.ai/kv-events-enabled=true
#     and run with --enable-prompt-tokens-details;
#   - a kind cluster: its nodes are Docker containers that run crictl.
#
# Usage: reviewer.sh
# Env:   KCTX (kubectl context, default: current), NS (default), CONTAINER (vllm),
#        MODEL (smollm2-135m)
set -euo pipefail

NS="${NS:-default}"
CONTAINER="${CONTAINER:-vllm}"
MODEL="${MODEL:-smollm2-135m}"
K=(kubectl ${KCTX:+--context "$KCTX"})
PORT=18889
START="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
TMP="$(mktemp -d)"

# A new prompt on every run, several full KV blocks long (more than 768 tokens with SmolLM2:
# request 2 reuses six full 128-token blocks).
PROMPT="Run $(date -u +%s)-$RANDOM. $(for i in $(seq 1 45); do printf 'Note %d: record %d is filed under shelf %d. ' "$i" "$((i * 37))" "$((i * 11))"; done)"
BODY="{\"model\":\"$MODEL\",\"max_tokens\":8,\"temperature\":0,\"messages\":[{\"role\":\"system\",\"content\":\"$PROMPT\"},{\"role\":\"user\",\"content\":\"Which shelf holds record 74?\"}]}"

svc="$("${K[@]}" -n envoy-gateway-system get svc -l gateway.envoyproxy.io/owning-gateway-name=aibrix-eg -o jsonpath='{.items[0].metadata.name}')"
"${K[@]}" -n envoy-gateway-system port-forward "svc/$svc" "$PORT:80" >/dev/null 2>&1 &
pf=$!
trap 'kill $pf 2>/dev/null || true; wait $pf 2>/dev/null || true; rm -rf "$TMP"' EXIT
for _ in $(seq 1 30); do curl -s -o /dev/null "http://127.0.0.1:$PORT/" && break; sleep 0.5; done

gateway_log() {
  "${K[@]}" -n aibrix-system logs deploy/aibrix-gateway-plugins -c gateway-plugin --since-time="$START"
}

send() {  # one request; prints "<target-pod> <request-id> <cached_tokens>"
  local code pod rid cached
  code="$(curl -s -D "$TMP/h" -o "$TMP/b" -w '%{http_code}' "http://127.0.0.1:$PORT/v1/chat/completions" \
    -H 'Content-Type: application/json' -H 'routing-strategy: prefix-cache' -d "$BODY")"
  if [ "$code" != 200 ]; then
    echo "request failed with HTTP $code: $(head -c 300 "$TMP/b")" >&2
    return 1
  fi
  pod="$(tr -d '\r' < "$TMP/h" | awk -F': ' 'tolower($1)=="target-pod"{print $2}')"
  rid="$(tr -d '\r' < "$TMP/h" | awk -F': ' 'tolower($1)=="request-id"{print $2}')"
  cached="$(grep -o '"cached_tokens":[0-9]*' "$TMP/b" | cut -d: -f2 || true)"
  echo "$pod $rid ${cached:-n/a}"
}

scores() {  # the router's prefix-cache score per pod for a request ID: "<pod>=<score> ..."
  sleep 2  # let the gateway write its log lines
  gateway_log | awk -v rid="$1" '
    index($0, "routing decision for request [" rid "]") { out = ""; on = 1; next }
    on && /^  \[/ {
      match($0, /Pod: [^ ]+/); pod = substr($0, RSTART + 5, RLENGTH - 5)
      match($0, /prefix-cache\(raw:[^,]+/); out = out pod "=" substr($0, RSTART + 17, RLENGTH - 17) " "
      next
    }
    { on = 0 }
    END { print out }'
}

echo "0. Gateway: $("${K[@]}" -n aibrix-system get pods -l app=gateway-plugins \
  -o jsonpath='{range .items[*]}{.status.containerStatuses[0].image} {.status.containerStatuses[0].imageID}{" "}{end}')"

echo "1. Send a new prompt twice ($(date -u +%T)Z)"
out="$(send)"; read -r first rid1 cached1 <<< "$out"
echo "   request 1: routed to $first; cached_tokens $cached1; prefix-cache score per pod: $(scores "$rid1")"
out="$(send)"; read -r pod rid2 cached2 <<< "$out"
echo "   request 2: routed to $pod; cached_tokens $cached2; prefix-cache score per pod: $(scores "$rid2")"

state() {
  "${K[@]}" -n "$NS" get pod "$pod" \
    -o jsonpath="{.status.podIP} restartCount={.status.containerStatuses[?(@.name=='$CONTAINER')].restartCount}"
}
cid="$("${K[@]}" -n "$NS" get pod "$pod" -o jsonpath="{.status.containerStatuses[?(@.name=='$CONTAINER')].containerID}")"
node="$("${K[@]}" -n "$NS" get pod "$pod" -o jsonpath='{.spec.nodeName}')"
echo "2. Stop the $CONTAINER container of $pod with crictl on node $node ($(date -u +%T)Z); before: $(state)"
# crictl's connection timeout defaults to 2 s, which a busy node can outlast.
docker exec "$node" crictl --timeout 60s stop "${cid#*://}" >/dev/null
"${K[@]}" -n "$NS" wait --for=condition=Ready=false "pod/$pod" --timeout=60s >/dev/null
echo "   NotReady at $(date -u +%T)Z"
"${K[@]}" -n "$NS" wait --for=condition=Ready "pod/$pod" --timeout=600s >/dev/null
echo "   Ready at $(date -u +%T)Z; after: $(state)"
sleep 5

echo "3. Send the same prompt again ($(date -u +%T)Z)"
out="$(send)"; read -r target rid3 cached3 <<< "$out"
s3="$(scores "$rid3")"
echo "   request 3: routed to $target; cached_tokens $cached3; prefix-cache score per pod: $s3"
sleep 5  # on main, the restarted engine's first event batch follows this request

echo "4. The gateway's log lines about $pod and the three requests"
gateway_log | grep -E "(Unsubscribed from|Subscribed to) KV events for pod [^ ]*/$pod( |\$)|Replayed [0-9]+ event batches from seq -?[0-9]+ for [^ ]*/$pod\$|KV event publisher [^ ]*/$pod restarted|routing decision for request \[($rid1|$rid2|$rid3)\]" \
  | cut -c1-200 | sed 's/^/   /' || true

score="$(printf '%s\n' $s3 | awk -F= -v p="$pod" '$1 == p {print $2}')"
if [ -z "$score" ]; then
  echo "RESULT: the router's record of request 3 has no prefix-cache score for $pod (is the gateway at -vmodule=router=4, with auto-blend on?)"
elif awk -v x="$score" 'BEGIN { exit !(x + 0 > 0) }'; then
  echo "RESULT: stale entries. The router scored the restarted pod $pod $score on request 3, for a prompt its engine no longer holds (request 3 went to $target, cached_tokens $cached3)."
else
  echo "RESULT: no stale entries. The router scored the restarted pod $pod $score on request 3 (request 3 went to $target, cached_tokens $cached3)."
fi
