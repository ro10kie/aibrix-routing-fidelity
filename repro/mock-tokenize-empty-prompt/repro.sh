#!/usr/bin/env bash
# The mocked vLLM app (development/app/app.py) answers HTTP 400 to the empty
# prompt that the gateway's remote-tokenizer health probe sends
# (remoteTokenizerImpl.IsHealthy, pkg/utils/tokenizer/remote_tokenizer.go). A
# gateway with the remote tokenizer on therefore finds the mock unhealthy and
# tokenizes with its local tokenizer instead. vLLM answers the same request
# with HTTP 200 and no tokens, as the probe's comment expects.
#
# 1. Sends the probe's request body to /tokenize of a mock pod and, as the
#    control, of a vLLM pod; then a non-empty prompt to the mock.
# 2. Sends a prefix-cache request for the mock's model through the gateway, which
#    makes the gateway create a remote tokenizer for that model and probe it,
#    and prints the gateway's lines about that tokenizer. After a failed probe
#    the gateway probes again only on a request that comes one health-check
#    period (30 s by default) later, so the request is resent once after 31 s
#    if no line appears. The vLLM model is not checked this way: a successful
#    creation is logged only at verbosity 3, and the tokenizer may already exist.
#
# Needs a cluster with:
#   - the mocked vLLM app serving MOCK_MODEL on port 8000 (aibrix/vllm-mock), and
#     a vLLM engine serving VLLM_MODEL on port 8000;
#   - the AIBrix gateway plugins with AIBRIX_PREFIX_CACHE_USE_REMOTE_TOKENIZER=true.
#
# Usage: repro.sh
# Env:   KCTX (kubectl context, default: current), NS (default),
#        MOCK_MODEL (llama2-7b), VLLM_MODEL (smollm2-135m)
set -euo pipefail

NS="${NS:-default}"
MOCK_MODEL="${MOCK_MODEL:-llama2-7b}"
VLLM_MODEL="${VLLM_MODEL:-smollm2-135m}"
K=(kubectl ${KCTX:+--context "$KCTX"})
GW_PORT=18888
MOCK_PORT=18890
VLLM_PORT=18891

pod_of_model() {  # $1 = model; the first running pod labelled with it
  "${K[@]}" -n "$NS" get pods -l "model.aibrix.ai/name=$1" --field-selector=status.phase=Running \
    -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}' | sort | head -1
}
mock="$(pod_of_model "$MOCK_MODEL")"
vllm="$(pod_of_model "$VLLM_MODEL")"
[ -n "$mock" ] && [ -n "$vllm" ] || { echo "need a running pod for $MOCK_MODEL and for $VLLM_MODEL" >&2; exit 2; }

svc="$("${K[@]}" -n envoy-gateway-system get svc -l gateway.envoyproxy.io/owning-gateway-name=aibrix-eg -o jsonpath='{.items[0].metadata.name}')"
"${K[@]}" -n envoy-gateway-system port-forward "svc/$svc" "$GW_PORT:80" >/dev/null 2>&1 &
pf_gw=$!
"${K[@]}" -n "$NS" port-forward "pod/$mock" "$MOCK_PORT:8000" >/dev/null 2>&1 &
pf_mock=$!
"${K[@]}" -n "$NS" port-forward "pod/$vllm" "$VLLM_PORT:8000" >/dev/null 2>&1 &
pf_vllm=$!
trap 'kill $pf_gw $pf_mock $pf_vllm 2>/dev/null || true' EXIT
for _ in $(seq 1 30); do
  curl -s -o /dev/null "http://127.0.0.1:$GW_PORT/" && curl -s -o /dev/null "http://127.0.0.1:$MOCK_PORT/" \
    && curl -s -o /dev/null "http://127.0.0.1:$VLLM_PORT/health" && break
  sleep 0.5
done

tokenize() {  # $1 = local port, $2 = body; prints "<HTTP status> <body>"
  curl -s -w '\n%{http_code}' "http://127.0.0.1:$1/tokenize" -H 'Content-Type: application/json' -d "$2" \
    | awk '{lines[NR] = $0} END {printf "%s ", lines[NR]; for (i = 1; i < NR; i++) printf "%s", lines[i]; print ""}'
}
# The body IsHealthy sends: an empty completion prompt, add_special_tokens and
# return_token_strs false (vllmAdapter.PrepareTokenizeRequest, vllmTokenizeCompletionRequest).
probe() { printf '{"model":"%s","prompt":"","add_special_tokens":false,"return_token_strs":false}' "$1"; }

# JSON bodies go through variables: bash 3.2 brace-expands a quoted "{...,...}"
# written inside $(...) within double quotes.
probe_mock="$(probe "$MOCK_MODEL")"
probe_vllm="$(probe "$VLLM_MODEL")"
nonempty="{\"model\":\"$MOCK_MODEL\",\"prompt\":\"hello world\",\"add_special_tokens\":false}"
echo "1. The gateway's health-probe request, sent to /tokenize directly"
echo "   mock $mock ($MOCK_MODEL): $(tokenize "$MOCK_PORT" "$probe_mock")"
echo "   vLLM $vllm ($VLLM_MODEL): $(tokenize "$VLLM_PORT" "$probe_vllm")"
echo "   mock, non-empty prompt: $(tokenize "$MOCK_PORT" "$nonempty")"

echo
echo "2. A prefix-cache request for $MOCK_MODEL through the gateway, and the gateway's lines about its tokenizer"
gwlog_since() { "${K[@]}" -n aibrix-system logs deploy/aibrix-gateway-plugins -c gateway-plugin --since-time="$1"; }
via_gateway() {  # $1 = model; prints the HTTP status and the target pod
  local body="{\"model\":\"$1\",\"max_tokens\":4,\"messages\":[{\"role\":\"user\",\"content\":\"Say hi.\"}]}"
  curl -s -D - -o /dev/null "http://127.0.0.1:$GW_PORT/v1/chat/completions" \
    -H 'Content-Type: application/json' -H 'routing-strategy: prefix-cache' -d "$body" \
    | tr -d '\r' | awk -F': ' 'NR==1{s=$0} tolower($1)=="target-pod"{t=$2} END{print s, "target-pod:", t}'
}
lines=""
for attempt in 1 2; do
  since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "   attempt $attempt: $(via_gateway "$MOCK_MODEL")"
  sleep 2
  lines="$(gwlog_since "$since" | grep -i -E "tokenizer for model $MOCK_MODEL( |:|$)" || true)"
  [ -n "$lines" ] && break
  [ "$attempt" = 1 ] && sleep 31
done
echo "   gateway lines about the $MOCK_MODEL tokenizer: ${lines:-<none>}" | sed -E 's/[IWEF][0-9]{4} [0-9:.]+ +[0-9]+ //g'
