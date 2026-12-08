#!/usr/bin/env bash
# When the TCP connection behind the gateway's KV-event subscription ends at the
# engine's side without the gateway being told, the gateway keeps the dead
# connection and receives no more KV events from that engine.
#
# By reading AIBrix 1d3b1b00: the gateway's SUB socket (pkg/cache/kvcache/
# zmq_client.go) sets no ZMQ heartbeat and no TCP keepalive, and a SUB socket
# sends nothing after its subscription. Its Go client recreates the socket only
# when polling or receiving fails, which a silent peer does not cause. vLLM's publisher
# (vllm/distributed/kv_events.py, 0.34.0) sets none either.
#
# The script cuts the connection at the engine's side with one iptables rule in
# the engine pod's network namespace, entered from the node:
#   MODE=halfopen  OUTPUT -p tcp -d <gateway IP> --sport 5557 -j REJECT --reject-with tcp-reset
#                  The engine's next send to the gateway is answered with a reset
#                  inside the engine's own namespace, so the publisher drops the
#                  subscriber. No packet reaches the gateway.
#   MODE=control   INPUT -p tcp -s <gateway IP> --dport 5557 -j REJECT --reject-with tcp-reset
#                  The gateway's acknowledgement of the engine's next send is
#                  answered with a reset, so the gateway's connection is closed
#                  and libzmq connects again once the rule is gone.
#
# Or, as a real cluster can, with a network partition between the gateway pod
# and the engine pod that outlasts the engine's TCP retransmission timeout
# (docs/design.md, section 5.14). In A's namespace, both ways:
#   INPUT -s <gateway IP> -j DROP   and   OUTPUT -d <gateway IP> -j DROP
# While the partition holds, A's engine publishes prompt 2's events; they are
# not acknowledged, and its TCP retransmits them. The two modes differ only in
# A's net.ipv4.tcp_retries2, which is per network namespace (Linux,
# net/ipv4/sysctl_net_ipv4.c):
#   MODE=partition          RETRIES2 (5) in A's namespace. The engine's TCP gives
#                           up during the partition (no earlier than 12.6 s after
#                           the first unacknowledged send, by tcp_model_timeout in
#                           net/ipv4/tcp_timer.c) and closes
#                           its end without a packet to the gateway.
#   MODE=partition-control  tcp_retries2 left as it is (15). The engine's TCP keeps
#                           retransmitting and delivers after the lift.
# The partition holds for HOLD_S (60) seconds; HOLD_S=until-closed holds it until
# A's end of the connection closes, at most MAX_HOLD_S (1200), for a run at the
# default tcp_retries2 (MODE=partition RETRIES2=15 HOLD_S=until-closed). A's
# tcp_retries2 is set back after the lift, and on any exit.
#
# Steps, with engine pod A (the first of the selector) and a new prompt each time:
#   1. prompt 1 straight to A's engine, then through the gateway: A should score
#      100 (KV-event sync works);
#   2. the rule goes in; prompt 2 straight to A (its KV events are sent while
#      the rule holds); the rule comes out. In the partition modes: the
#      partition, prompt 2, the hold, the lift, then a wait of up to 90 s for the
#      gateway to process a batch from A;
#   3. prompt 3 straight to A, then through the gateway;
#   4. WAIT_S later, prompt 4 straight to A, then through the gateway.
# Each direct request is sent twice; the second one's cached_tokens show that
# A's engine holds the prompt. For steps 3 and 4 the script prints A's
# prefix-cache raw score, where the request went and its cached_tokens, and the
# gateway's TCP connections to A's port 5557 as each end sees them. At the end
# it counts the event batches from A that the gateway logged as processed
# after the rule went in.
#
# Expected at AIBrix 1d3b1b00:
#   halfopen  A scores 0 in steps 3 and 4, although its engine holds prompts 3
#             and 4. The gateway's end keeps the connection it had before the
#             rule; A's end has none. The gateway processes no batch from A
#             after the rule, and logs no `Missed` line for A.
#   control   A scores 100 in steps 3 and 4. The gateway's end closes while the
#             rule holds and connects again on a new port after it. If the
#             gateway read prompt 2's events before the reset reached it, no
#             batch is missing and no `Missed` line follows (so in the runs of
#             2026-12-08); otherwise `Missed` and then `Replayed`.
#   partition          As halfopen. A's end has no connection at the lift (else
#                      inconclusive: its TCP had not given up), and the gateway's
#                      end stays as it was in step 0.
#   partition-control  As control, with the gateway's end unchanged: A's end
#                      still has the connection at the lift, and the gateway
#                      processes prompt 2's batch within 90 s of it (else
#                      inconclusive).
#
# Needs:
#   - KV-event sync on, the remote tokenizer, auto-blend at its defaults, and the
#     gateway at -vmodule=router=4,zmq_client=5 (it logs each pod's prefix-cache
#     score, and each event batch it processes);
#   - one gateway replica, started after the engines, with no run of this
#     script since: a half-open subscription does not recover by itself. Before
#     each run: kubectl -n aibrix-system rollout restart deployment/aibrix-gateway-plugins;
#   - two vLLM pods of one model, labelled model.aibrix.ai/kv-events-enabled=true,
#     run with --enable-prompt-tokens-details, with python3 in the engine container;
#   - a kind cluster: the node is a Docker container with nsenter, iptables, ss,
#     sysctl and crictl (kindest/node has them).
#
# Usage: MODE=halfopen|control|partition|partition-control repro.sh
# Env:   KCTX (kubectl context, default: current), NODE (kind node container,
#        aibrix-rf-control-plane), NS (default), SELECTOR (app=vllm-smollm2),
#        CONTAINER (vllm), MODEL (smollm2-135m), ENGINE_PORT (8000), WAIT_S (120);
#        for the partition modes HOLD_S (60, or until-closed), MAX_HOLD_S (1200),
#        and for MODE=partition RETRIES2 (5)
set -euo pipefail

MODE="${MODE:-halfopen}"
case "$MODE" in halfopen|control|partition|partition-control) ;;
  *) echo "MODE must be halfopen, control, partition or partition-control" >&2; exit 2 ;; esac
HOLD_S="${HOLD_S:-60}"
MAX_HOLD_S="${MAX_HOLD_S:-1200}"
RETRIES2="${RETRIES2:-5}"
LIFT_WAIT_S=90
case "$HOLD_S" in
  until-closed) [ "$MODE" = partition ] || { echo "HOLD_S=until-closed is for MODE=partition only" >&2; exit 2; } ;;
  *[!0-9]*|"") echo "HOLD_S must be a number of seconds or until-closed" >&2; exit 2 ;;
esac
NODE="${NODE:-aibrix-rf-control-plane}"
NS="${NS:-default}"
SELECTOR="${SELECTOR:-app=vllm-smollm2}"
CONTAINER="${CONTAINER:-vllm}"
MODEL="${MODEL:-smollm2-135m}"
ENGINE_PORT="${ENGINE_PORT:-8000}"
WAIT_S="${WAIT_S:-120}"
K=(kubectl ${KCTX:+--context "$KCTX"})
PORT=18891
START="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
TMP="$(mktemp -d)"
RULES=()    # the iptables rules in A's namespace, each as one string
ORIG_R2=""  # A's tcp_retries2 before the run, once it has been changed
AT_LIFT=""  # partition modes: A's end of the connection when the partition is lifted
LIFT_N=0    # partition modes: batches from A processed in the wait after the lift

on_node() { docker exec "$NODE" sh -c "$1"; }
netns_pid() {  # the sandbox PID of a pod, to enter its network namespace
  local sb
  sb="$(on_node "crictl pods --name '^$1\$' --namespace '^$2\$' --state ready -q")"
  on_node "crictl inspectp -o go-template --template '{{.info.pid}}' $sb"
}

A="$("${K[@]}" -n "$NS" get pods -l "$SELECTOR" -o jsonpath='{.items[0].metadata.name}')"
A_IP="$("${K[@]}" -n "$NS" get pod "$A" -o jsonpath='{.status.podIP}')"
GW="$("${K[@]}" -n aibrix-system get pods -l app=gateway-plugins -o jsonpath='{.items[0].metadata.name}')"
GW_IP="$("${K[@]}" -n aibrix-system get pod "$GW" -o jsonpath='{.status.podIP}')"
A_PID="$(netns_pid "$A" "$NS")"
GW_PID="$(netns_pid "$GW" aibrix-system)"

svc="$("${K[@]}" -n envoy-gateway-system get svc -l gateway.envoyproxy.io/owning-gateway-name=aibrix-eg -o jsonpath='{.items[0].metadata.name}')"
"${K[@]}" -n envoy-gateway-system port-forward "svc/$svc" "$PORT:80" >/dev/null 2>&1 &
pf=$!
add_rule() { RULES+=("$1"); on_node "nsenter -n -t $A_PID iptables -I $1"; }  # recorded first, so cleanup deletes it whatever happens
del_rules() {  # $1 = strict: stop at the first failure
  [ ${#RULES[@]} -gt 0 ] || return 0
  local r
  for r in "${RULES[@]}"; do
    if ! on_node "nsenter -n -t $A_PID iptables -D $r"; then
      if [ "${1:-}" = strict ]; then return 1; fi
    fi
  done
  RULES=()
}
listed_rules() {  # A's -A rules, or "none"; fails, printing "unknown", if iptables cannot list them
  local out
  out="$(on_node "nsenter -n -t $A_PID iptables -S")" || { echo "unknown (iptables -S failed)"; return 1; }
  grep -- '-A ' <<< "$out" || echo none
}
r2_of() { on_node "nsenter -n -t $1 cat /proc/sys/net/ipv4/tcp_retries2"; }  # $1: a sandbox PID
restore_r2() {
  [ -n "$ORIG_R2" ] || return 0
  on_node "nsenter -n -t $A_PID sysctl -qw net.ipv4.tcp_retries2=$ORIG_R2" && ORIG_R2=""
}
cleanup() {
  del_rules || true
  restore_r2 || echo "WARNING: could not set A's tcp_retries2 back to $ORIG_R2. Run: docker exec $NODE nsenter -n -t $A_PID sysctl -w net.ipv4.tcp_retries2=$ORIG_R2" >&2
  kill $pf 2>/dev/null || true; wait $pf 2>/dev/null || true; rm -rf "$TMP"
}
trap cleanup EXIT
for _ in $(seq 1 30); do curl -s -o /dev/null "http://127.0.0.1:$PORT/" && break; sleep 0.5; done

body() {  # a chat request for a new prompt of several full KV blocks; $1 names it
  local p
  p="Prompt $1 of run $START-$$. $(for i in $(seq 1 45); do printf 'Note %d: record %d is filed under shelf %d. ' "$i" "$((i * 37))" "$((i * 11))"; done)"
  echo "{\"model\":\"$MODEL\",\"max_tokens\":8,\"temperature\":0,\"messages\":[{\"role\":\"system\",\"content\":\"$p\"},{\"role\":\"user\",\"content\":\"Which shelf holds record 74?\"}]}"
}

gateway_log() {
  "${K[@]}" -n aibrix-system logs "$GW" -c gateway-plugin --since-time="$START"
}

send() {  # one request through the gateway; prints "<target-pod> <request-id> <cached_tokens>"
  local code pod rid cached
  code="$(curl -s -D "$TMP/h" -o "$TMP/b" -w '%{http_code}' "http://127.0.0.1:$PORT/v1/chat/completions" \
    -H 'Content-Type: application/json' -H 'routing-strategy: prefix-cache' -d "$1")"
  if [ "$code" != 200 ]; then
    echo "request failed with HTTP $code: $(head -c 300 "$TMP/b")" >&2
    return 1
  fi
  pod="$(tr -d '\r' < "$TMP/h" | awk -F': ' 'tolower($1)=="target-pod"{print $2}')"
  rid="$(tr -d '\r' < "$TMP/h" | awk -F': ' 'tolower($1)=="request-id"{print $2}')"
  cached="$(grep -o '"cached_tokens":[0-9]*' "$TMP/b" | cut -d: -f2 || true)"
  echo "$pod $rid ${cached:-n/a}"
}

a_score() {  # A's prefix-cache raw score in the router's record of a request ID
  sleep 2  # let the gateway write its log lines
  gateway_log | awk -v rid="$1" -v a="$A" '
    index($0, "routing decision for request [" rid "]") { on = 1; next }
    on && /^  \[/ {
      if (index($0, "Pod: " a " ") && match($0, /prefix-cache\(raw:[^,]+/)) s = substr($0, RSTART + 17, RLENGTH - 17)
      next
    }
    { on = 0 }
    END { print (s == "" ? "none" : s) }'
}

direct() {  # the request straight to A's engine twice, from inside its pod; prints "ok <second cached_tokens>"
  "${K[@]}" -n "$NS" exec "$A" -c "$CONTAINER" -- python3 -c '
import json, sys, urllib.request
def once():
    req = urllib.request.Request("http://127.0.0.1:" + sys.argv[1] + "/v1/chat/completions", data=sys.argv[2].encode(),
                                 method="POST", headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=120).read())
once()
usage = once().get("usage") or {}
print("ok", (usage.get("prompt_tokens_details") or {}).get("cached_tokens"))' "$ENGINE_PORT" "$1"
}

gw_end() {  # the gateway's end of its connections to A:5557: "<state> <local address> ..."
  on_node "nsenter -n -t $GW_PID ss -tan" | awk -v ip="$A_IP" '$5 ~ ("(^|:)" ip "\\]?:5557$") {printf "%s %s ", $1, $4}'
}
a_end() {  # A's end of the gateway's connections to its port 5557: "<state> <peer address> ..."
  on_node "nsenter -n -t $A_PID ss -tan" | awk -v ip="$GW_IP" '$4 ~ /:5557$/ && $5 ~ ("^" ip ":") {printf "%s %s ", $1, $5}'
}
conns() {  # the gateway's connections to A:5557, from each end: "gateway: <state local> ... | engine: ..."
  local g e
  g="$(gw_end)"; e="$(a_end)"
  echo "gateway: ${g:-none} | engine: ${e:-none}"
}
processed_since() {  # event batches from A the gateway logged as processed after line $1 of its log
  gateway_log | tail -n +"$(($1 + 1))" | grep -c "Processed event batch [0-9]* from $NS/$A " || true
}

step() {  # $1: step number; a new prompt straight to A, then through the gateway
  local b out pod rid cached s
  local d held
  b="$(body "$1")"
  d="$(direct "$b")"; read -r d held <<< "$d"
  [ "$d" = ok ] || { echo "RESULT: inconclusive. The direct request to $A failed."; exit 1; }
  sleep 3
  out="$(send "$b")"; read -r pod rid cached <<< "$out"
  s="$(a_score "$rid")"
  echo "   prompt $1 straight to $A twice (second: cached_tokens $held), then through the gateway: $A scored $s; went to $pod, cached_tokens $cached"
  echo "$s" > "$TMP/score$1"
  echo "$held" > "$TMP/held$1"
}

gw_restarts() { "${K[@]}" -n aibrix-system get pod "$GW" -o jsonpath='{.status.containerStatuses[0].restartCount}'; }
a_restarts() { "${K[@]}" -n "$NS" get pod "$A" -o jsonpath="{.status.containerStatuses[?(@.name==\"$CONTAINER\")].restartCount}"; }
GW_RESTARTS="$(gw_restarts)"
A_RESTARTS="$(a_restarts)"
echo "0. Gateway $GW ($GW_IP): $("${K[@]}" -n aibrix-system get pod "$GW" -o jsonpath='{.status.containerStatuses[0].image} {.status.containerStatuses[0].imageID}'), restarts $GW_RESTARTS; engine A $A ($A_IP), restarts $A_RESTARTS; mode $MODE"
rules0="$(listed_rules)" || { echo "RESULT: inconclusive. Could not list the rules in A's namespace."; exit 1; }
[ "$rules0" = none ] || { echo "RESULT: inconclusive. A's namespace has rules left from an earlier run: $rules0"; exit 1; }
c0="$(conns)"
echo "   connections to A:5557: $c0"
case "$c0" in
  "gateway: ESTAB"*"| engine: ESTAB"*) ;;
  "gateway: ESTAB"*) echo "RESULT: inconclusive. The gateway's end is open and A's is not: a half-open subscription from an earlier run. Restart the gateway first."; exit 1 ;;
  *) echo "RESULT: inconclusive. The gateway has no connection to A:5557."; exit 1 ;;
esac
GW_END0="$(gw_end)"

echo "1. KV-event sync works ($(date -u +%T)Z)"
step 1
is_num() { awk -v x="$1" -v want="$2" 'BEGIN { exit !(x ~ /^[0-9.]+$/ && x + 0 == want) }'; }
is_num "$(cat "$TMP/score1")" 100 || { echo "RESULT: inconclusive. A did not score 100 before the rule; KV-event sync is not working."; exit 1; }
# The counts below rest on the gateway's per-batch lines: step 1's batch must be among them.
[ "$(processed_since 0)" -gt 0 ] || { echo "RESULT: inconclusive. The gateway logged no processed batch from A in step 1 (is it at -vmodule=zmq_client=5?)"; exit 1; }

case "$MODE" in
  halfopen|control)
    if [ "$MODE" = halfopen ]; then
      add_rule "OUTPUT -p tcp -d $GW_IP --sport 5557 -j REJECT --reject-with tcp-reset"
    else
      add_rule "INPUT -p tcp -s $GW_IP --dport 5557 -j REJECT --reject-with tcp-reset"
    fi
    echo "2. Rule in A's namespace ($(date -u +%T)Z): $(listed_rules)"
    RULE_LINES="$(gateway_log | wc -l)"
    b2="$(body 2)"
    d2="$(direct "$b2")"
    [ "${d2%% *}" = ok ] || { echo "RESULT: inconclusive. The direct request to $A failed."; exit 1; }
    sleep 3
    echo "   prompt 2 straight to $A; connections to A:5557: $(conns)"
    del_rules strict
    echo "   rule removed ($(date -u +%T)Z); rules left: $(listed_rules)"
    sleep 5
    echo "   connections to A:5557: $(conns)"
    ;;
  partition|partition-control)
    node_r2="$(on_node 'cat /proc/sys/net/ipv4/tcp_retries2')"
    a_r2="$(r2_of "$A_PID")"
    if [ "$a_r2" != "$node_r2" ]; then
      echo "RESULT: inconclusive. A's tcp_retries2 is $a_r2, not the node's $node_r2: left over from an earlier run?"; exit 1
    fi
    if [ "$MODE" = partition ]; then
      ORIG_R2="$a_r2"
      on_node "nsenter -n -t $A_PID sysctl -qw net.ipv4.tcp_retries2=$RETRIES2"
    fi
    echo "2. tcp_retries2: A $(r2_of "$A_PID") (was $a_r2), node $(on_node 'cat /proc/sys/net/ipv4/tcp_retries2') (was $node_r2)"
    if [ "$(on_node 'cat /proc/sys/net/ipv4/tcp_retries2')" != "$node_r2" ]; then
      echo "RESULT: inconclusive. Setting A's tcp_retries2 changed the node's."; exit 1
    fi
    if [ "$MODE" = partition ] && [ "$(r2_of "$A_PID")" != "$RETRIES2" ]; then
      echo "RESULT: inconclusive. A's tcp_retries2 is not $RETRIES2."; exit 1
    fi
    RULE_LINES="$(gateway_log | wc -l)"
    p0="$(date +%s)"
    add_rule "INPUT -s $GW_IP -j DROP"
    add_rule "OUTPUT -d $GW_IP -j DROP"
    echo "   partition in A's namespace ($(date -u +%T)Z): $(listed_rules)"
    b2="$(body 2)"
    d2="$(direct "$b2")"
    [ "${d2%% *}" = ok ] || { echo "RESULT: inconclusive. The direct request to $A failed."; exit 1; }
    echo "   prompt 2 straight to $A (second: cached_tokens ${d2#ok }), $(( $(date +%s) - p0 )) s in; connections to A:5557: $(conns)"
    if [ "$HOLD_S" = until-closed ]; then
      while :; do
        e="$(a_end)"  # outside the loop's condition, so a failure of ss stops the script
        if [ -z "$e" ] || [ $(( $(date +%s) - p0 )) -ge "$MAX_HOLD_S" ]; then break; fi
        sleep 5
      done
    else
      left=$(( p0 + HOLD_S - $(date +%s) ))
      if [ "$left" -gt 0 ]; then sleep "$left"; fi
    fi
    AT_LIFT="$(a_end)"
    echo "   at the lift, $(( $(date +%s) - p0 )) s in: connections to A:5557: $(conns)"
    del_rules strict
    echo "   partition removed ($(date -u +%T)Z); rules left: $(listed_rules)"
    restore_r2
    echo "   A's tcp_retries2 now $(r2_of "$A_PID")"
    l0="$(date +%s)"; LIFT_N=0
    while [ $(( $(date +%s) - l0 )) -lt "$LIFT_WAIT_S" ]; do
      LIFT_N="$(processed_since "$RULE_LINES")"
      [ "$LIFT_N" -gt 0 ] && break
      sleep 5
    done
    [ "$LIFT_N" -gt 0 ] || LIFT_N="$(processed_since "$RULE_LINES")"  # a batch in the last poll's interval
    if [ "$LIFT_N" -gt 0 ]; then
      echo "   the gateway processed a batch from A $(( $(date +%s) - l0 )) s or less after the lift"
    else
      echo "   the gateway processed no batch from A in the $LIFT_WAIT_S s after the lift"
    fi
    echo "   connections to A:5557: $(conns)"
    ;;
esac

echo "3. After the rule ($(date -u +%T)Z)"
step 3
echo "   connections to A:5557: $(conns)"

echo "4. $WAIT_S s later"
sleep "$WAIT_S"
step 4
echo "   connections to A:5557: $(conns)"

log_now="$(gateway_log)"
lines="$(printf '%s\n' "$log_now" | grep -E "(Missed [0-9]+ events|Replayed [0-9]+ event batches|could not be replayed|Attempting to reconnect).*$NS/$A" || true)"
echo "5. Gateway lines about A's event stream since the start:"
echo "${lines:-   none}" | sed 's/^/   /'
processed="$(printf '%s\n' "$log_now" | tail -n +"$((RULE_LINES + 1))" | grep -c "Processed event batch [0-9]* from $NS/$A " || true)"
echo "   event batches from A that the gateway processed after the rule went in: $processed"
GW_END_LAST="$(gw_end)"
echo "   the gateway's end in step 0: ${GW_END0:-none}; now: ${GW_END_LAST:-none}"
if [ "$(gw_restarts)" != "$GW_RESTARTS" ]; then
  echo "RESULT: inconclusive. The gateway's container restarted during the run."; exit 1
fi
if [ "$(a_restarts)" != "$A_RESTARTS" ]; then
  echo "RESULT: inconclusive. A's engine container restarted during the run."; exit 1
fi
if [ "$MODE" = partition ] && [ -n "$AT_LIFT" ]; then
  echo "RESULT: inconclusive. A's end still had the connection at the lift: its TCP had not given up."; exit 1
fi
if [ "$MODE" = partition-control ] && [ -z "$AT_LIFT" ]; then
  echo "RESULT: inconclusive. A's end had lost the connection at the lift."; exit 1
fi
if [ "$MODE" = partition-control ] && [ "$LIFT_N" = 0 ]; then
  echo "RESULT: inconclusive. The gateway processed no batch from A in the $LIFT_WAIT_S s after the lift."; exit 1
fi

s3="$(cat "$TMP/score3")"; s4="$(cat "$TMP/score4")"
h3="$(cat "$TMP/held3")"; h4="$(cat "$TMP/held4")"
if [ "$s3" = none ] || [ "$s4" = none ] || [ "$s3" = N/A ] || [ "$s4" = N/A ]; then
  echo "RESULT: inconclusive. A router record lacks A's prefix-cache score (is the gateway at -vmodule=router=4, with auto-blend on?)"
elif is_num "$s3" 100 && is_num "$s4" 100; then
  echo "RESULT: events received. A scored 100 after the rule, in steps 3 and 4."
elif ! { awk -v x="$h3" 'BEGIN { exit !(x + 0 > 0) }' && awk -v x="$h4" 'BEGIN { exit !(x + 0 > 0) }'; }; then
  echo "RESULT: inconclusive. A's engine did not reuse prompt 3 or 4 on its second direct request (cached_tokens $h3, $h4)."
elif is_num "$s3" 0 && is_num "$s4" 0 && [ "$processed" = 0 ] && [ "$MODE" = partition ] \
    && { [ -n "$lines" ] || [ "$GW_END_LAST" != "$GW_END0" ]; }; then
  echo "RESULT: mixed. A scored 0 in steps 3 and 4 and the gateway processed no batch from A, but the gateway's end changed or it logged lines about A's event stream."
elif is_num "$s3" 0 && is_num "$s4" 0 && [ "$processed" = 0 ]; then
  echo "RESULT: no events received. A scored 0 in steps 3 and 4, $WAIT_S s apart, for prompts its engine holds, and the gateway processed no batch from A after the rule."
else
  echo "RESULT: mixed. A scored $s3 in step 3 and $s4 in step 4."
fi
