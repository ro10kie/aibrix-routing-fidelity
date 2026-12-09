#!/usr/bin/env bash
# Line-level reports (`go tool pprof -list`) of the committed profiles in
# results/profiles/ (docs/design.md, section 5.16, C5).
#
# - Exports the pin from the AIBrix checkout with `git archive`, applies
#   bench/fleet-sizes.patch and copies bench/ingest/ingest_bench_test.go into
#   pkg/kvevent, as bench/run-profiles.sh did for the profiled binaries. The
#   export is laid out under its module path, which is how the profiles name
#   their files (`-trimpath`); third-party files come from the Go module cache.
# - Runs no benchmark: it reads the .pprof files only.
# - For each case it lists the functions the hot spots of section 5.16 rest
#   on, under the case's own focus (the `focus=` of its .cpu.focus.txt), with
#   `-relative_percentages`, so the totals are C1's denominator.
# - Writes <case>.cpu.list.txt (CPU) and <case>.mem.list.txt (allocated
#   bytes), and list-meta.txt with the functions each report lists. A pattern
#   names more functions than any one case has (least-request runs no prefix
#   matching), so an alternative that matches nothing is not an error; the
#   names in list-meta.txt show what was listed. Stops if a list matched
#   nothing at all, if a source file was not found, or if an output names a
#   local path.
#
# Usage: bench/list-profiles.sh
# Env:   AIBRIX (../aibrix), OUT (results/profiles)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
AIBRIX="${AIBRIX:-$ROOT/../aibrix}"
OUT="${OUT:-$ROOT/results/profiles}"
PIN=1d3b1b005a06f3c548f672aee8a400a1054dbc0d
TOOLCHAIN=go1.22.6
MODULE=github.com/vllm-project/aibrix

[ "$(git -C "$AIBRIX" rev-parse -q --verify "$PIN^{commit}" || true)" = "$PIN" ] || { echo "$AIBRIX lacks $PIN" >&2; exit 2; }
MODCACHE="$(go env GOMODCACHE)"  # for third-party frames; the patterns list AIBrix code only

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/src/$MODULE"
git -C "$AIBRIX" archive "$PIN" | tar -x -C "$TMP/src/$MODULE"
(cd "$TMP/src/$MODULE" && patch -p1 --quiet --forward < "$ROOT/bench/fleet-sizes.patch")
cp "$ROOT/bench/ingest/ingest_bench_test.go" "$TMP/src/$MODULE/pkg/kvevent/"

# What each kind of case lists: the hot spots and the functions judged, or
# left unjudged, next to them (WORKLOG.md, 2026-12-08, "The two profiles").
L_ROUTE='utils\.GeneratePodKey$|cache\.\(\*Store\)\.(runningRequestsWithLocalFallback|GetMetricRecordByPod|GetMetricRecordByPodModel|GetPodsReadySince)$|routeutil\.RequestCounts$|prefixCacheRouter\.(PostRouteUpdate|matchPrefix)$|\(\*PrefixHashTable\)\.AddPrefix$|\(\*loadBalanceRouter\)\.(kvFreeFraction|capacities|capacityEstimate)$|algorithms\.ApplyLoadImbalanceGate$'
L_SCORE='prefixcacheindexer\.(matchPods|getPrefixHashes)$|\(\*PrefixHashTable\)\.MatchPrefix$|\(\*SyncPrefixHashTable\)\.MatchPrefix$|prefixcache\.matchPrefixWithKeySet$'
L_DECODE='kvcache\.(DecodeEventBatch|decodeEventArray|decodeBatchArray|parseEventMap|parseEventArray|parseBlockStored|convertTokenIDs)$'
L_PASS="$L_DECODE"'|kvevent\.\(\*eventHandler\)\.HandleEvent$|syncprefixcacheindexer\.\(\*SyncPrefixHashTable\)\.ProcessBlockStored$|kvevent_test\.\(\*ingestPath\)\.pass$'
L_STORE='syncprefixcacheindexer\.\(\*SyncPrefixHashTable\)\.ProcessBlockStored$'

CASES=(
  "route-full-least-request-N64|$L_ROUTE"
  "route-full-prefix-cache-N64|$L_ROUTE"
  "route-full-least-request-N4096|$L_ROUTE"
  "route-full-prefix-cache-N4096|$L_ROUTE"
  "route-k64-least-request-N4096|$L_ROUTE"
  "route-k64-prefix-cache-N4096|$L_ROUTE"
  "scorer-kvsync-false-N32|$L_SCORE"
  "scorer-kvsync-true-N32|$L_SCORE"
  "ingest-decode|$L_DECODE"
  "ingest-decode-handle|$L_PASS"
  "index-process-block-stored|$L_STORE"
)

pp() { GOTOOLCHAIN=$TOOLCHAIN go tool pprof "$@"; }

{
  echo "command: bench/list-profiles.sh"
  echo "started: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "aibrix: $PIN, with bench/fleet-sizes.patch and bench/ingest/ingest_bench_test.go in pkg/kvevent"
  echo "toolchain: $TOOLCHAIN ($(GOTOOLCHAIN=$TOOLCHAIN go version))"
  echo "harness: $(git -C "$ROOT" rev-parse --short HEAD)$([ -z "$(git -C "$ROOT" status --porcelain -- bench harness)" ] || echo ' (with uncommitted or untracked changes in bench/ or harness/)')"
} > "$TMP/list-meta.txt"

for c in "${CASES[@]}"; do
  name="${c%%|*}"; re="${c#*|}"  # the regexes contain "|" themselves
  [ -f "$OUT/$name.cpu.focus.txt" ] || { echo "$name: $OUT/$name.cpu.focus.txt is missing" >&2; exit 1; }
  focus="$(sed -n 's/^ *focus=//p' "$OUT/$name.cpu.focus.txt" | head -1)"
  [ -n "$focus" ] || { echo "$name: no focus in $name.cpu.focus.txt" >&2; exit 1; }
  for kind in cpu mem; do
    extra=()
    [ "$kind" = mem ] && extra=(-sample_index=alloc_space)
    out="$TMP/$name.$kind.list.txt"
    if ! pp -list "$re" -focus "$focus" -relative_percentages ${extra[@]+"${extra[@]}"} \
        -source_path "$TMP/src:$MODCACHE" "$OUT/$name.$kind.pprof" > "$out" 2> "$TMP/err"; then
      cat "$TMP/err" >&2; echo "$name ($kind): pprof failed" >&2; exit 1
    fi
    grep -q '^ROUTINE ' "$out" || { cat "$TMP/err" >&2; echo "$name ($kind): no function matched" >&2; exit 1; }
    if grep -q -i -e 'could not find' -e 'no such file' -e 'no source information' "$out" "$TMP/err"; then
      grep -h -i -e 'could not find' -e 'no such file' -e 'no source information' "$out" "$TMP/err" >&2
      echo "$name ($kind): source missing" >&2; exit 1
    fi
    echo "$name.$kind: $(sed -n 's/^ROUTINE =* \(.*\) in .*/\1/p' "$out" | sed "s|^$MODULE/||" | paste -sd ',' - | sed 's/,/, /g')" >> "$TMP/list-meta.txt"
  done
done

# The outputs go into the repository: they must name no local path.
if grep -l -e "$TMP" -e "$MODCACHE" -e '/Users/' -e '/var/folders/' -e '/private/' "$TMP"/*.txt; then
  echo "an output names a local path; nothing copied" >&2; exit 1
fi
cp "$TMP"/*.list.txt "$TMP/list-meta.txt" "$OUT/"
echo "wrote $(ls "$TMP"/*.list.txt | wc -l | tr -d ' ') reports and list-meta.txt to $OUT"
