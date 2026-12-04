#!/usr/bin/env bash
# KV-event sync stays off when the gateway is set up as the KV event sync guide
# says, while the prefix-cache router still runs in KV-sync mode.
#
# The guide's Quick Start (docs/source/features/scaling-performance/
# kv-event-sync.rst) sets AIBRIX_PREFIX_CACHE_USE_REMOTE_TOKENIZER=true and
# AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED=true. Cache initialisation also
# requires AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE=remote (validateKVEventConfiguration,
# pkg/cache/kv_event_manager_zmq.go), which the shipped gateway manifest sets to
# "character". The prefix-cache router decides from the first two variables
# alone (NewPrefixCacheRouterWithOptions,
# pkg/plugins/gateway/algorithms/prefixcache/router.go).
#
# Two variants on the same engines, one after the other. They differ only in
# AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE:
#   guide    character (the value in config/gateway/gateway-plugin/gateway-plugin.yaml)
#   control  remote
# For each variant the script:
#   1. sets the variable and restarts the gateway, so its prefix index starts
#      empty, and prints the gateway's KV-event start-up lines and the number of
#      engines it subscribed to;
#   2. sends a chat request straight to engine A, not through the gateway. This
#      stands in for a request that another gateway replica routed;
#   3. sends the same request through the gateway (routing-strategy:
#      prefix-cache) and reads the gateway's prefix match per pod from its log;
#   4. sends it straight to A again: A's cached tokens show that A holds the
#      prompt.
# The prompt's first line names the run and the variant, so no engine holds it
# before step 2.
#
# Needs a cluster with:
#   - the AIBrix gateway plugins, built with -tags=zmq, with
#       AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED=true
#       AIBRIX_PREFIX_CACHE_USE_REMOTE_TOKENIZER=true
#     and, so that each routing decision is logged with every pod's prefix
#     match, auto-blend off and router logging at verbosity 4:
#       AIBRIX_ROUTING_AUTO_BLEND_LOAD_BALANCE_WEIGHT=0
#       AIBRIX_ROUTING_AUTO_BLEND_PREFIX_CACHE_LOAD_BALANCE_WEIGHT=0
#       args: -vmodule=router=4
#   - two or more vLLM pods of one model that publish KV events on :5557 and
#     replay on :5558, labelled model.aibrix.ai/kv-events-enabled=true and run
#     with --enable-prompt-tokens-details.
# The gateway is restarted once per variant, and once more at the end unless it
# started with AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE=remote; it is left with the
# tokenizer type it had before.
#
# Usage: repro.sh
# Env:   KCTX (kubectl context, default: current), NS (default), SELECTOR
#        (app=vllm-smollm2), MODEL (smollm2-135m)
set -euo pipefail

NS="${NS:-default}"
SELECTOR="${SELECTOR:-app=vllm-smollm2}"
MODEL="${MODEL:-smollm2-135m}"
K=(kubectl ${KCTX:+--context "$KCTX"})
VAR=AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE
GW_PORT=18888
ENGINE_PORT=18889
RUN="$(date -u +%Y%m%dT%H%M%SZ)"

# A system prompt of several full KV blocks (about 700 tokens with SmolLM2).
NOTES="$(for i in $(seq 1 45); do printf 'Note %d: record %d is filed under shelf %d. ' "$i" "$((i * 37))" "$((i * 11))"; done)"

engines=($("${K[@]}" -n "$NS" get pods -l "$SELECTOR" \
  -o jsonpath='{range .items[*]}{.metadata.name} {.status.containerStatuses[0].ready} {.metadata.deletionTimestamp}{"\n"}{end}' \
  | awk 'NF == 2 && $2 == "true" {print $1}' | sort))
[ "${#engines[@]}" -ge 2 ] || { echo "need two or more Ready engine pods matching $SELECTOR" >&2; exit 2; }
A="${engines[0]}"
orig="$("${K[@]}" -n aibrix-system get deploy aibrix-gateway-plugins \
  -o jsonpath="{.spec.template.spec.containers[?(@.name=='gateway-plugin')].env[?(@.name=='$VAR')].value}")"

restart_gateway() {  # $1 = tokenizer type, or "" to unset it
  if [ -n "$1" ]; then
    "${K[@]}" -n aibrix-system set env deploy/aibrix-gateway-plugins -c gateway-plugin "$VAR=$1" >/dev/null
  else
    "${K[@]}" -n aibrix-system set env deploy/aibrix-gateway-plugins -c gateway-plugin "$VAR-" >/dev/null
  fi
  "${K[@]}" -n aibrix-system rollout restart deploy/aibrix-gateway-plugins >/dev/null
  "${K[@]}" -n aibrix-system rollout status deploy/aibrix-gateway-plugins --timeout=5m >/dev/null
}

svc="$("${K[@]}" -n envoy-gateway-system get svc -l gateway.envoyproxy.io/owning-gateway-name=aibrix-eg -o jsonpath='{.items[0].metadata.name}')"
"${K[@]}" -n envoy-gateway-system port-forward "svc/$svc" "$GW_PORT:80" >/dev/null 2>&1 &
pf_gw=$!
"${K[@]}" -n "$NS" port-forward "pod/$A" "$ENGINE_PORT:8000" >/dev/null 2>&1 &
pf_a=$!
cleanup() {
  kill "$pf_gw" "$pf_a" 2>/dev/null || true
  now="$("${K[@]}" -n aibrix-system get deploy aibrix-gateway-plugins \
    -o jsonpath="{.spec.template.spec.containers[?(@.name=='gateway-plugin')].env[?(@.name=='$VAR')].value}")"
  if [ "$now" != "$orig" ]; then
    echo "restoring $VAR=${orig:-<unset>} on the gateway"
    restart_gateway "$orig"
  fi
}
trap cleanup EXIT
for _ in $(seq 1 30); do
  curl -s -o /dev/null "http://127.0.0.1:$GW_PORT/" && curl -s -o /dev/null "http://127.0.0.1:$ENGINE_PORT/health" && break
  sleep 0.5
done

gateway_pod() {  # the gateway pod that is not being deleted
  "${K[@]}" -n aibrix-system get pods -l app=gateway-plugins \
    -o jsonpath='{range .items[*]}{.metadata.name} {.metadata.deletionTimestamp}{"\n"}{end}' | awk 'NF == 1 {print $1; exit}'
}
gwlog() { "${K[@]}" -n aibrix-system logs "$gwpod" -c gateway-plugin; }

wait_gateway_serves() {  # a request with another strategy, so the prefix index is not used
  local ping="{\"model\":\"$MODEL\",\"max_tokens\":1,\"messages\":[{\"role\":\"user\",\"content\":\"ping\"}]}"
  for _ in $(seq 1 60); do
    [ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$GW_PORT/v1/chat/completions" \
      -H 'Content-Type: application/json' -H 'routing-strategy: random' -d "$ping" || true)" = 200 ] && return 0
    sleep 1
  done
  echo "the gateway did not serve a request within 60 s" >&2; return 1
}

usage_of() {  # reads a response body; prints "prompt_tokens cached_tokens"
  local b; b="$(cat)"
  printf '%s %s\n' "$(grep -o '"prompt_tokens":[0-9]*' <<<"$b" | head -1 | cut -d: -f2)" \
    "$(grep -o '"cached_tokens":[0-9]*' <<<"$b" | head -1 | cut -d: -f2)"
}
direct() {  # $1 = body; straight to engine A
  curl -s "http://127.0.0.1:$ENGINE_PORT/v1/chat/completions" -H 'Content-Type: application/json' -d "$1" | usage_of
}
via_gateway() {  # $1 = body; prints "target-pod request-id prompt_tokens cached_tokens"
  local out hdr
  out="$(curl -s -D - "http://127.0.0.1:$GW_PORT/v1/chat/completions" \
    -H 'Content-Type: application/json' -H 'routing-strategy: prefix-cache' -d "$1" | tr -d '\r')"
  hdr="$(awk -F': ' 'tolower($1)=="target-pod"{t=$2} tolower($1)=="request-id"{r=$2} END{print t, r}' <<<"$out")"
  printf '%s %s\n' "$hdr" "$(usage_of <<<"$out")"
}
gateway_match() {  # the prefix-cache router's record for a request ID
  gwlog | grep "request_id=\"$1\"" | grep -E 'prefix_cache_(matched_pods|fallback_least_request_count|skip_matched_pods)' \
    | tail -1 | grep -o 'matched_pods=[^ ]*' || echo "matched_pods=<no record>"
}

summary=()
run_variant() {  # $1 = variant, $2 = tokenizer type
  local v="$1" type="$2" subs body p0 c0 target rid pt ct p2 c2 match gA
  echo
  echo "== $v: $VAR=$type"
  restart_gateway "$type"
  gwpod="$(gateway_pod)"
  wait_gateway_serves
  for _ in $(seq 1 60); do
    subs="$(gwlog | grep -c 'Subscribed to KV events for pod' || true)"
    [ "$subs" -ge "${#engines[@]}" ] && break
    sleep 1
  done
  echo "1. gateway pod $gwpod, its KV-event start-up lines:"
  gwlog | grep -E 'KV event|initialize cache|prefix_cache_configurations' \
    | sed -E 's/^[IWEF][0-9]{4} [0-9:.]+ +[0-9]+ /     /'
  echo "   subscribed to $subs of ${#engines[@]} engines (waited up to 60 s)"

  body="{\"model\":\"$MODEL\",\"max_tokens\":8,\"temperature\":0,\"messages\":[{\"role\":\"system\",\"content\":\"Run $RUN, variant $v. $NOTES\"},{\"role\":\"user\",\"content\":\"Which shelf holds record 74?\"}]}"
  read -r p0 c0 < <(direct "$body")
  echo "2. straight to $A: prompt_tokens=$p0 cached_tokens=$c0"
  sleep 2
  read -r target rid pt ct < <(via_gateway "$body")
  match="$(gateway_match "$rid")"
  echo "3. through the gateway: routed to $target, cached_tokens=$ct; gateway $match"
  read -r p2 c2 < <(direct "$body")
  echo "4. straight to $A again: cached_tokens=$c2"

  # No routing record (for example one Ready engine, or no -vmodule=router=4)
  # must not read as a match of 0.
  if [ "$match" = "matched_pods=<no record>" ]; then
    gA="n/a"
    echo "RESULT $v: no routing record for this request; the gateway's view of $A is unknown."
  else
    gA="$(grep -o "\"$NS/$A\":[0-9]*" <<<"$match" | cut -d: -f2 || true)"
    gA="${gA:-0}"
    echo "RESULT $v: the gateway's prefix match for $A is $gA%; $A holds $c2 of the prompt's $p2 tokens."
  fi
  summary+=("$v $type $subs/${#engines[@]} $gA $c2 $target $ct")
}

run_variant guide character
run_variant control remote

echo
printf '%-8s %-14s %-13s %-22s %-17s %-30s %s\n' variant tokenizer_type subscriptions "gateway match for A %" "A cached tokens" "routed to" "cached tokens there"
for row in "${summary[@]}"; do
  read -r v t s g c tg ct <<<"$row"
  printf '%-8s %-14s %-13s %-22s %-17s %-30s %s\n' "$v" "$t" "$s" "$g" "$c" "$tg" "$ct"
done
echo "A = $A; run $RUN"
