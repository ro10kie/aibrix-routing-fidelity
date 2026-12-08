#!/usr/bin/env bash
# Upstream's in-process routing benchmarks at the pinned AIBrix commit, against
# fleet size (docs/design.md, section 5.15).
#
# - Exports the pin from the AIBrix checkout with `git archive`, so the checkout
#   is not touched, and applies bench/fleet-sizes.patch, which changes only the
#   size lists of the three benchmarks.
# - Builds the two test binaries with go1.22.6 (the module's toolchain line),
#   linked by Apple's linker (docs/design.md, section 5.15, amendment B1).
# - Stops the kind cluster's node container while the benchmarks run, and starts
#   it again on exit.
# - Runs ROUNDS rounds; each round runs every case once (-test.count 1), so that
#   drift over the run is shared out across the cases.
#   - BenchmarkFleetRouting_Full: every ready pod scored, 3 strategies;
#   - BenchmarkCandidateSelection_ByK, e2e/K=64 only: the candidate stage at
#     the shipped default K, then the gate, the shuffle and Route;
#   - BenchmarkPrefixCandidateScores: the prefix-cache scorer, KV-event sync off
#     and on.
# - Writes into OUT:
#   - meta.txt: the machine, the toolchain, the environment, and each round's
#     time, load average, power source and thermal state (kept apart from raw.txt:
#     benchstat reads `key: value` lines as configuration and would split the
#     results by round);
#   - startup-log.txt: the settings the test binaries logged in round 1;
#   - raw.txt: the benchmark output;
#   - benchstat.txt and benchstat.csv: medians with 95 % confidence intervals;
#   - table.md and fleet-routing.png, made by harness/fleetbench.py.
#
# Needs: AC power (the script stops on battery), uv, Go (it fetches go1.22.6 and
# benchstat through the Go module proxy on first use), and other applications
# closed (not checked; the load average is recorded).
#
# Usage: bench/run-fleet-bench.sh
# Env:   AIBRIX (../aibrix), OUT (results/fleet-bench), ROUNDS (10),
#        NODE (aibrix-rf-control-plane), STOP_CLUSTER (1; 0 leaves the cluster running)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PIN=1d3b1b005a06f3c548f672aee8a400a1054dbc0d
AIBRIX="${AIBRIX:-../aibrix}"
OUT="${OUT:-results/fleet-bench}"
ROUNDS="${ROUNDS:-10}"
NODE="${NODE:-aibrix-rf-control-plane}"
STOP_CLUSTER="${STOP_CLUSTER:-1}"
TOOLCHAIN=go1.22.6
BENCHSTAT=golang.org/x/perf/cmd/benchstat@v0.0.0-20261117185222-4febdb082b2c
PATCH="$ROOT/bench/fleet-sizes.patch"
ALG=pkg/plugins/gateway/algorithms
PFX=pkg/plugins/gateway/algorithms/prefixcache

power() { pmset -g batt | head -1 | sed -e "s/^Now drawing from //"; }
on_ac() { power | grep -q "AC Power"; }

on_ac || { echo "On $(power): plug the laptop in first." >&2; exit 2; }
[ "$(git -C "$AIBRIX" rev-parse -q --verify "$PIN^{commit}" || true)" = "$PIN" ] || { echo "$AIBRIX lacks $PIN" >&2; exit 2; }
[ ! -e "$OUT/raw.txt" ] || { echo "$OUT/raw.txt exists; move it or set OUT" >&2; exit 2; }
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
(cd "$TMP/src" && patch -p1 --quiet --forward < "$PATCH")
# go1.22.6's own linker writes no LC_UUID load command, and dyld on this macOS
# refuses such binaries; Apple's linker (external linking) writes one. The
# compiler and the runtime stay go1.22.6's.
LDFLAGS=-linkmode=external
(cd "$TMP/src" && GOTOOLCHAIN=$TOOLCHAIN go test -c -ldflags="$LDFLAGS" -o "$TMP/algorithms.test" "./$ALG/" \
  && GOTOOLCHAIN=$TOOLCHAIN go test -c -ldflags="$LDFLAGS" -o "$TMP/prefixcache.test" "./$PFX/")

{
  echo "date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "aibrix: $PIN, with bench/fleet-sizes.patch (sha256 $(shasum -a 256 "$PATCH" | cut -d' ' -f1))"
  echo "harness: $(git rev-parse --short HEAD)$([ -z "$(git status --porcelain -- bench harness)" ] || echo ' (with uncommitted or untracked changes in bench/ or harness/)')"
  echo "go: $(cd "$TMP/src" && GOTOOLCHAIN=$TOOLCHAIN go version), -ldflags=$LDFLAGS"
  echo "benchstat: $BENCHSTAT"
  echo "machine: $(sysctl -n machdep.cpu.brand_string), $(sysctl -n hw.ncpu) CPUs, $(( $(sysctl -n hw.memsize) / 1073741824 )) GiB"
  echo "os: $(sw_vers -productName) $(sw_vers -productVersion) ($(sw_vers -buildVersion))"
  echo "rounds: $ROUNDS"
  echo "unset AIBRIX_* variables (upstream defaults are measured): $(env | sed -n 's/^\(AIBRIX_[A-Za-z0-9_]*\)=.*/\1/p' | tr '\n' ' ')"
  echo "GO* variables: $(env | grep -E '^GO' | tr '\n' ' ')"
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

bench() {  # $1: binary, $2: package directory, $3: -test.bench pattern, $4: round.
  # The binaries log their settings at start-up on stderr; round 1's log is kept
  # in startup-log.txt, as the record of the values the run used.
  local log="$TMP/stderr.log"
  [ "$4" != 1 ] || log="$OUT/startup-log.txt"
  if ! (cd "$TMP/src/$2" && "$TMP/$1" -test.run '^$' -test.benchmem -test.bench "$3") >> "$OUT/raw.txt" 2>> "$log"; then
    tail -n 30 "$OUT/raw.txt" >&2; tail -n 10 "$log" >&2; exit 1  # b.Fatal goes to stdout
  fi
}

for r in $(seq 1 "$ROUNDS"); do
  on_ac || { echo "round $r: on $(power); stopped" | tee -a "$OUT/meta.txt" >&2; exit 3; }
  echo "round $r: $(date -u +%H:%M:%SZ), load $(sysctl -n vm.loadavg), power $(power), thermal $(pmset -g therm 2>/dev/null | grep -v '^$' | tr '\n' ' ' | tr -s ' ')" >> "$OUT/meta.txt"
  echo "round $r of $ROUNDS ($(date -u +%H:%M:%SZ))" >&2
  bench algorithms.test "$ALG" '^BenchmarkFleetRouting_Full$' "$r"
  bench algorithms.test "$ALG" '^BenchmarkCandidateSelection_ByK$/^e2e$/^K=64$' "$r"
  bench prefixcache.test "$PFX" '^BenchmarkPrefixCandidateScores$' "$r"
done
echo "done: $(date -u +%H:%M:%SZ)" >> "$OUT/meta.txt"

GOTOOLCHAIN=local go run "$BENCHSTAT" "$OUT/raw.txt" > "$OUT/benchstat.txt"
GOTOOLCHAIN=local go run "$BENCHSTAT" -format csv "$OUT/raw.txt" > "$OUT/benchstat.csv"
uv run python -m harness.fleetbench "$OUT"
