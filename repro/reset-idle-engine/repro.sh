#!/usr/bin/env bash
# A vLLM engine whose prefix cache is reset while it is awake and idle keeps its
# old prefixes in the gateway's KV-sync index until it serves a request.
#
# vLLM queues AllBlocksCleared at the reset but publishes KV events only after
# a scheduler step, which an idle engine does not run. The gateway purges a
# pod's prefixes on that event (#2287, #2385) and, as a backstop, when the
# engine's sleep-state metric shows it went to sleep (#2735). A reset of an
# awake engine reaches neither until a request makes the engine run a step, so
# the gateway routes that request on the old entries.
#
# One new prompt is sent twice through the gateway. The prefix cache of the pod
# that served it (A) is reset with POST /reset_prefix_cache. About 13 s later
# (14 s with MODE=control, whose request takes a moment), with no request
# through the gateway in between, the same prompt is sent once more (request 3),
# and about 6 s after that once again (request 4: request 3's scores are read
# first, after a 2 s wait, then 3 s pass).
#   MODE=stale    nothing else happens in between.
#   MODE=control  10 s after the reset, one unrelated request is sent straight
#                 to A's engine, not through the gateway. By reading vLLM, it
#                 makes A run a scheduler step, which publishes AllBlocksCleared.
# For each request the script prints the pod it went to, the engine's
# cached_tokens, and the router's prefix-cache and load-balance raw scores per pod.
#
# Expected at AIBrix 1d3b1b00:
#   stale    request 3 scores A 100 although A's cache was reset; if it goes to
#            A, its cached_tokens are 0. Request 4 scores whichever pod served
#            request 3 100, now with matching cached_tokens.
#   control  request 3 scores A 0.
#
# Needs:
#   - KV-event sync on, the remote tokenizer, auto-blend at its defaults, and the
#     gateway at -vmodule=router=4 (it logs each pod's prefix-cache score);
#   - two vLLM pods of one model, labelled model.aibrix.ai/kv-events-enabled=true,
#     run with --enable-prompt-tokens-details and VLLM_SERVER_DEV_MODE=1 (which
#     serves /reset_prefix_cache), with python3 in the engine container.
#
# Usage: MODE=stale|control repro.sh
# Env:   KCTX (kubectl context, default: current), NS (default), CONTAINER (vllm),
#        MODEL (smollm2-135m), ENGINE_PORT (the engine's port in its pod, 8000)
set -euo pipefail

MODE="${MODE:-stale}"
case "$MODE" in stale|control) ;; *) echo "MODE must be stale or control" >&2; exit 2 ;; esac
NS="${NS:-default}"
CONTAINER="${CONTAINER:-vllm}"
MODEL="${MODEL:-smollm2-135m}"
ENGINE_PORT="${ENGINE_PORT:-8000}"
K=(kubectl ${KCTX:+--context "$KCTX"})
PORT=18890
START="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
TMP="$(mktemp -d)"

# A new prompt on every run, several full 128-token KV blocks long with SmolLM2.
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

send() {  # one request through the gateway; prints "<target-pod> <request-id> <cached_tokens>"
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

scores() {  # per pod, the router's raw scores for a request ID: "<pod>=<prefix-cache>/<load-balance> ..."
  sleep 2  # let the gateway write its log lines
  gateway_log | awk -v rid="$1" '
    index($0, "routing decision for request [" rid "]") { out = ""; on = 1; next }
    on && /^  \[/ {
      match($0, /Pod: [^ ]+/); pod = substr($0, RSTART + 5, RLENGTH - 5)
      pc = "none"; lb = "none"
      if (match($0, /prefix-cache\(raw:[^,]+/)) pc = substr($0, RSTART + 17, RLENGTH - 17)
      if (match($0, /load-balance\(raw:[^,]+/)) lb = substr($0, RSTART + 17, RLENGTH - 17)
      out = out pod "=" pc "/" lb " "
      next
    }
    { on = 0 }
    END { print out }'
}

prefix_score() {  # the prefix-cache part of one pod's entry in a scores() line
  printf '%s\n' $1 | awk -F'[=/]' -v p="$2" '$1 == p {print $2}'
}

in_engine() {  # POST JSON to a path of an engine pod's own server, from inside the pod
  "${K[@]}" -n "$NS" exec "$1" -c "$CONTAINER" -- python3 -c '
import sys, urllib.request
req = urllib.request.Request("http://127.0.0.1:" + sys.argv[1] + sys.argv[2], data=sys.argv[3].encode(), method="POST",
                             headers={"Content-Type": "application/json"})
print(urllib.request.urlopen(req, timeout=120).read().decode()[:200])' "$ENGINE_PORT" "$2" "$3"
}

echo "0. Gateway: $("${K[@]}" -n aibrix-system get pods -l app=gateway-plugins \
  -o jsonpath='{range .items[*]}{.status.containerStatuses[0].image} {.status.containerStatuses[0].imageID}{" "}{end}'); mode $MODE"

echo "1. Send a new prompt twice ($(date -u +%T)Z)"
out="$(send)"; read -r first rid1 cached1 <<< "$out"
echo "   request 1: routed to $first; cached_tokens $cached1; raw scores per pod (prefix-cache/load-balance): $(scores "$rid1")"
out="$(send)"; read -r pod rid2 cached2 <<< "$out"
echo "   request 2: routed to $pod; cached_tokens $cached2; raw scores per pod: $(scores "$rid2")"
if [ "$pod" != "$first" ] || [ "$cached2" = 0 ] || [ "$cached2" = n/a ]; then
  echo "RESULT: inconclusive. Request 2 did not reuse request 1's prefix on the same pod."
  exit 1
fi

reset="$(in_engine "$pod" /reset_prefix_cache '' || true)"
echo "2. Reset the prefix cache of $pod ($(date -u +%T)Z): $reset"
case "$reset" in
  *'"success":true'*) ;;
  *) echo "RESULT: inconclusive. The reset did not succeed (is VLLM_SERVER_DEV_MODE=1 set on the engine?)."; exit 1 ;;
esac
sleep 10
if [ "$MODE" = control ]; then
  other='{"model":"'"$MODEL"'","max_tokens":4,"temperature":0,"messages":[{"role":"user","content":"Say hello."}]}'
  reply="$(in_engine "$pod" /v1/chat/completions "$other" || true)"
  case "$reply" in
    *chat.completion*) echo "   control: one request straight to $pod's engine ($(date -u +%T)Z) succeeded" ;;
    *) echo "RESULT: inconclusive. The control's request to $pod failed: ${reply:0:120}"; exit 1 ;;
  esac
fi
sleep 3

echo "3. Send the same prompt again ($(date -u +%T)Z)"
out="$(send)"; read -r target rid3 cached3 <<< "$out"
s3="$(scores "$rid3")"
echo "   request 3: routed to $target; cached_tokens $cached3; raw scores per pod: $s3"
sleep 3
echo "4. Send it once more ($(date -u +%T)Z)"
out="$(send)"; read -r target4 rid4 cached4 <<< "$out"
echo "   request 4: routed to $target4; cached_tokens $cached4; raw scores per pod: $(scores "$rid4")"

score="$(prefix_score "$s3" "$pod")"
if [ -z "$score" ] || [ "$score" = none ] || [ "$score" = N/A ]; then
  echo "RESULT: inconclusive. The router's record of request 3 has no prefix-cache score for $pod (is the gateway at -vmodule=router=4, with auto-blend on?)"
elif [ "$target" = "$pod" ] && [ "$cached3" != 0 ]; then
  echo "RESULT: inconclusive. Request 3 went to $pod and reused $cached3 tokens, so its cache was not empty."
elif awk -v x="$score" 'BEGIN { exit !(x + 0 > 0) }'; then
  echo "RESULT: stale entries. The router scored $pod $score on request 3, for a prompt whose cache was reset (request 3 went to $target, cached_tokens $cached3)."
else
  echo "RESULT: no stale entries. The router scored $pod $score on request 3 (request 3 went to $target, cached_tokens $cached3)."
fi
