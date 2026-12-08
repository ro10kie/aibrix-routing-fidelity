#!/usr/bin/env bash
# CPU and memory profiles of the routing path and the KV-event ingestion path
# at the pinned AIBrix commit (docs/design.md, section 5.16).
#
# - Exports the pin from the AIBrix checkout with `git archive`, applies
#   bench/fleet-sizes.patch (section 5.15), and copies
#   bench/ingest/ingest_bench_test.go into pkg/kvevent.
# - Builds four test binaries with go1.22.6, linked by Apple's linker (section
#   5.15, amendment B1), with -trimpath so that the profiles name no local
#   paths; the pkg/kvevent one with the zmq build tag, which needs libzmq
#   (pkg-config libzmq).
# - Runs TestIngestCapturedBatches first: the captured data must reach the index.
# - Stops the kind cluster's node container while the profiles run, and starts
#   it again on exit.
# - Profiles one benchmark case at a time with -test.cpuprofile and
#   -test.memprofile, for BENCHTIME (20s) each, and stops if a CPU profile holds
#   less than 10 s of samples (1,000 at 100 Hz). A profile covers the whole
#   process: the benchmark's set-up, the runtime's own threads and GC as well as
#   the timed operation. So each case names the function the operation calls
#   (FOCUS), and rule 1's share is taken relative to the samples under it
#   (amendment C1).
# - Writes into OUT, for each case:
#   - <case>.cpu.pprof, <case>.mem.pprof: the profiles (self-contained);
#   - <case>.bench.txt: the benchmark's output;
#   - <case>.cpu.txt: `go tool pprof -top -cum`, shares of all samples;
#   - <case>.cpu.focus.txt: the same under FOCUS, with -relative_percentages;
#   - <case>.mem.txt and <case>.mem.focus.txt: the same for allocated bytes
#     (`-sample_index=alloc_space`);
#   and meta.txt with the machine, the toolchain, and each case's time, load
#   average and power source.
#
# Needs: AC power, Go, libzmq, and the captured batches
# (bench/testdata/vllm-0.34-cpu.bin, from bench/capture_kv_batches.py).
#
# Line-level reports (`-list`) need the sources: export the pin again and pass
# `-source_path <export>` to go tool pprof.
#
# Usage: bench/run-profiles.sh
# Env:   AIBRIX (../aibrix), OUT (results/profiles), BENCHTIME (20s),
#        BATCHES (bench/testdata/vllm-0.34-cpu.bin), NODE (aibrix-rf-control-plane),
#        STOP_CLUSTER (1)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PIN=1d3b1b005a06f3c548f672aee8a400a1054dbc0d
AIBRIX="${AIBRIX:-../aibrix}"
OUT="${OUT:-results/profiles}"
BENCHTIME="${BENCHTIME:-20s}"
BATCHES="${BATCHES:-bench/testdata/vllm-0.34-cpu.bin}"
case "$BATCHES" in /*) ;; *) BATCHES="$ROOT/$BATCHES" ;; esac
NODE="${NODE:-aibrix-rf-control-plane}"
STOP_CLUSTER="${STOP_CLUSTER:-1}"
TOOLCHAIN=go1.22.6
LDFLAGS=-linkmode=external
ALG=pkg/plugins/gateway/algorithms
PFX=pkg/plugins/gateway/algorithms/prefixcache
SYN=pkg/utils/syncprefixcacheindexer
KVE=pkg/kvevent

# The functions each timed operation calls, as pprof names them.
F_ROUTE='algorithms\.routeFleetOnce$'
F_STAGE='algorithms\.routeFleetCandidatesOnce$'
F_SCORE='prefixcache\.prefixCacheRouter\.ScoreAll$'  # a value receiver
F_DECODE='kvcache\.DecodeEventBatch$'
F_PASS='kvevent_test\.\(\*ingestPath\)\.pass$'
F_STORE='syncprefixcacheindexer\.\(\*SyncPrefixHashTable\)\.ProcessBlockStored$'

# name|binary|package directory|-test.bench pattern|FOCUS
CASES=(
  "route-full-least-request-N64|algorithms.test|$ALG|^BenchmarkFleetRouting_Full\$/^N=64\$/^least-request\$|$F_ROUTE"
  "route-full-prefix-cache-N64|algorithms.test|$ALG|^BenchmarkFleetRouting_Full\$/^N=64\$/^prefix-cache\$|$F_ROUTE"
  "route-full-least-request-N4096|algorithms.test|$ALG|^BenchmarkFleetRouting_Full\$/^N=4096\$/^least-request\$|$F_ROUTE"
  "route-full-prefix-cache-N4096|algorithms.test|$ALG|^BenchmarkFleetRouting_Full\$/^N=4096\$/^prefix-cache\$|$F_ROUTE"
  "route-k64-least-request-N4096|algorithms.test|$ALG|^BenchmarkCandidateSelection_ByK\$/^e2e\$/^K=64\$/^N=4096\$/^least-request\$|$F_STAGE"
  "route-k64-prefix-cache-N4096|algorithms.test|$ALG|^BenchmarkCandidateSelection_ByK\$/^e2e\$/^K=64\$/^N=4096\$/^prefix-cache\$|$F_STAGE"
  "scorer-kvsync-false-N32|prefixcache.test|$PFX|^BenchmarkPrefixCandidateScores\$/^kvSync=false\$/^N=32\$/^full-score\$|$F_SCORE"
  "scorer-kvsync-true-N32|prefixcache.test|$PFX|^BenchmarkPrefixCandidateScores\$/^kvSync=true\$/^N=32\$/^full-score\$|$F_SCORE"
  "ingest-decode|kvevent.test|$KVE|^BenchmarkIngestCapturedBatches\$/^decode\$|$F_DECODE"
  "ingest-decode-handle|kvevent.test|$KVE|^BenchmarkIngestCapturedBatches\$/^decode-handle\$|$F_PASS"
  "index-process-block-stored|syncprefixcacheindexer.test|$SYN|^BenchmarkProcessBlockStored\$/^1Proc_10Blocks\$|$F_STORE"
)

power() { pmset -g batt | head -1 | sed -e "s/^Now drawing from //"; }
on_ac() { power | grep -q "AC Power"; }

on_ac || { echo "On $(power): plug the laptop in first." >&2; exit 2; }
[ "$(git -C "$AIBRIX" rev-parse -q --verify "$PIN^{commit}" || true)" = "$PIN" ] || { echo "$AIBRIX lacks $PIN" >&2; exit 2; }
[ -s "$BATCHES" ] || { echo "no batches at $BATCHES; run bench/capture_kv_batches.py first" >&2; exit 2; }
pkg-config --exists libzmq || { echo "libzmq not found (pkg-config libzmq)" >&2; exit 2; }
[ ! -e "$OUT/meta.txt" ] || { echo "$OUT/meta.txt exists; move it or set OUT" >&2; exit 2; }
mkdir -p "$OUT"

TMP="$(mktemp -d)"
STOPPED=0
cleanup() {
  rm -rf "$TMP"
  if [ "$STOPPED" = 1 ]; then
    docker start "$NODE" >/dev/null && echo "Started $NODE again; its pods take a few minutes to come back." >&2
  fi
}
trap cleanup EXIT

mkdir "$TMP/src"
git -C "$AIBRIX" archive "$PIN" | tar -x -C "$TMP/src"
(cd "$TMP/src" && patch -p1 --quiet --forward < "$ROOT/bench/fleet-sizes.patch")
cp "$ROOT/bench/ingest/ingest_bench_test.go" "$TMP/src/$KVE/"
build() {  # $1: binary name, $2: package directory, $3...: extra go test flags
  local name=$1 dir=$2; shift 2
  (cd "$TMP/src" && GOTOOLCHAIN=$TOOLCHAIN go test -c -trimpath -ldflags="$LDFLAGS" "$@" -o "$TMP/$name" "./$dir/")
}
build algorithms.test "$ALG"
build prefixcache.test "$PFX"
build syncprefixcacheindexer.test "$SYN"
build kvevent.test "$KVE" -tags zmq
(cd "$TMP/src/$KVE" && AIBRIX_RF_KV_BATCHES="$BATCHES" "$TMP/kvevent.test" -test.run '^TestIngestCapturedBatches$' -test.v) \
  > "$TMP/reach.txt" 2>&1 || { tail -n 20 "$TMP/reach.txt" >&2; echo "the captured batches do not reach the index" >&2; exit 2; }

{
  echo "date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "aibrix: $PIN, with bench/fleet-sizes.patch and bench/ingest/ingest_bench_test.go in $KVE"
  echo "harness: $(git rev-parse --short HEAD)$([ -z "$(git status --porcelain -- bench harness)" ] || echo ' (with uncommitted or untracked changes in bench/ or harness/)')"
  echo "go: $(cd "$TMP/src" && GOTOOLCHAIN=$TOOLCHAIN go version), -ldflags=$LDFLAGS; libzmq $(pkg-config --modversion libzmq)"
  echo "batches: ${BATCHES#"$ROOT"/} (sha256 $(shasum -a 256 "$BATCHES" | cut -d' ' -f1))"
  echo "machine: $(sysctl -n machdep.cpu.brand_string), $(sysctl -n hw.ncpu) CPUs, $(( $(sysctl -n hw.memsize) / 1073741824 )) GiB"
  echo "os: $(sw_vers -productName) $(sw_vers -productVersion) ($(sw_vers -buildVersion))"
  echo "benchtime: $BENCHTIME"
  echo "reach check: $(grep -o '[0-9]* batches, .*' "$TMP/reach.txt" | head -1)"
  echo "unset AIBRIX_* variables: $(env | sed -n 's/^\(AIBRIX_[A-Za-z0-9_]*\)=.*/\1/p' | tr '\n' ' ')"
} > "$OUT/meta.txt"
for v in $(env | sed -n 's/^\(AIBRIX_[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$v"; done

if [ "$STOP_CLUSTER" = 1 ] && [ "$(docker inspect -f '{{.State.Running}}' "$NODE" 2>/dev/null || true)" = true ]; then
  STOPPED=1
  docker stop "$NODE" >/dev/null
  echo "cluster: $NODE stopped at $(date -u +%H:%M:%SZ)" >> "$OUT/meta.txt"
  sleep 10
else
  echo "cluster: left as it was (STOP_CLUSTER=$STOP_CLUSTER)" >> "$OUT/meta.txt"
fi

for c in "${CASES[@]}"; do
  IFS='|' read -r name bin dir pattern focus <<< "$c"
  on_ac || { echo "$name: on $(power); stopped" | tee -a "$OUT/meta.txt" >&2; exit 3; }
  echo "$name: $(date -u +%H:%M:%SZ), load $(sysctl -n vm.loadavg), power $(power)" >> "$OUT/meta.txt"
  echo "$name ($(date -u +%H:%M:%SZ))" >&2
  if ! (cd "$TMP/src/$dir" && AIBRIX_RF_KV_BATCHES="$BATCHES" "$TMP/$bin" -test.run '^$' -test.benchmem \
        -test.bench "$pattern" -test.benchtime "$BENCHTIME" \
        -test.cpuprofile "$TMP/$name.cpu.pprof" -test.memprofile "$TMP/$name.mem.pprof") \
        > "$OUT/$name.bench.txt" 2> "$TMP/$name.stderr"; then
    tail -n 30 "$OUT/$name.bench.txt" >&2; tail -n 10 "$TMP/$name.stderr" >&2; exit 1
  fi
  [ "$(grep -c ' ns/op' "$OUT/$name.bench.txt" || true)" = 1 ] || { echo "$name: not exactly one case ran ($pattern)" >&2; exit 1; }
  cp "$TMP/$name.cpu.pprof" "$TMP/$name.mem.pprof" "$OUT/"
  pp() { GOTOOLCHAIN=$TOOLCHAIN go tool pprof -top -cum -nodecount=60 "$@" 2>/dev/null; }
  pp "$OUT/$name.cpu.pprof" > "$OUT/$name.cpu.txt"
  pp -focus "$focus" -relative_percentages "$OUT/$name.cpu.pprof" > "$OUT/$name.cpu.focus.txt"
  pp -sample_index=alloc_space "$OUT/$name.mem.pprof" > "$OUT/$name.mem.txt"
  pp -sample_index=alloc_space -focus "$focus" -relative_percentages "$OUT/$name.mem.pprof" > "$OUT/$name.mem.focus.txt"
  # "Duration: 20.12s, Total samples = 18.53s (92.08%)": at 100 Hz, 10 s of samples is 1,000.
  secs="$(sed -n 's/.*Total samples = \([0-9.]*\)\(m\{0,1\}s\).*/\1 \2/p' "$OUT/$name.cpu.txt" | head -1)"
  awk -v v="${secs% *}" -v u="${secs#* }" 'BEGIN { exit !((u == "ms" ? v / 1000 : v) >= 10) }' \
    || { echo "$name: only $secs of CPU samples; raise BENCHTIME" | tee -a "$OUT/meta.txt" >&2; exit 1; }
  # pprof prints "Showing nodes" even when the focus matches nothing; its
  # total is then 0 ("Total samples = 0 ").
  [ -s "$OUT/$name.cpu.focus.txt" ] && ! grep -Eq 'Total samples = 0( |$)' "$OUT/$name.cpu.focus.txt" \
    || { echo "$name: FOCUS $focus matched nothing" >&2; exit 1; }
done
echo "done: $(date -u +%H:%M:%SZ)" >> "$OUT/meta.txt"
# The profiles go into the repository: they must name no local path. Their
# mappings name the profiled binary under TMP, a per-user directory (macOS
# reports it under /private).
uv run python -m harness.pprofscrub "/private$TMP" "<tmp>" "$OUT"/*.pprof > /dev/null
uv run python -m harness.pprofscrub "$TMP" "<tmp>" "$OUT"/*.pprof > /dev/null
for f in "$OUT"/*.pprof; do
  if gzip -dc "$f" | LC_ALL=C grep -a -q -e "/Users/" -e "/var/folders/"; then
    echo "$f names a local path; do not commit it" >&2; exit 1
  fi
done
if grep -l -e "/Users/" -e "/var/folders/" "$OUT"/*.txt; then
  echo "a report names a local path; do not commit it" >&2; exit 1
fi
