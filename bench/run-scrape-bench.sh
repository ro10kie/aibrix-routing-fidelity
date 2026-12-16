#!/usr/bin/env bash
# M1 of docs/design.md, section 5.17: one scrape of the gateway's metric worker,
# measured with upstream's BenchmarkPodMetricsScrape, unchanged, at each commit
# of COMMITS. Results come from the rented linux/amd64 machine only
# (amendment E1); bench/vm/bootstrap.sh starts this script there, after it has
# checked the machine, installed go1.22.6 and fetched the commits, and it packs
# what this script writes.
#
# - Exports each commit from AIBRIX with `git archive`.
# - Checks that upstream's benchmark file is one of the two the protocol
#   accepts, the same one at every commit, and the payload: upstream's
#   sample, or with PAYLOAD a captured payload copied over the sample (the
#   benchmark reads only that file).
# - Builds the pkg/cache test binary of each commit with go1.22.6 and -trimpath.
# - Calls the bootstrap's identity check on the binaries, the payloads and the
#   machine files, before any timed work.
# - Waits up to 10 minutes for an idle machine (1-minute load at most 0.5, no
#   apt or dpkg running), then goes on either way and records which.
# - Timing: ROUNDS rounds. Each run of a binary is -test.count 1 at GOMAXPROCS
#   1, 2 and 4 with -test.benchmem.
#   - M1_ORDER=interleaved (the default): every round runs every commit, odd
#     rounds in the order of COMMITS (the first commit, the pin or the base,
#     first) and even rounds reversed, so that drift on a shared machine falls
#     on both commits alike.
#   - M1_ORDER=sequential: all rounds of the first commit, then of the next.
# - Profiles, after all rounds, one per commit in the order of COMMITS: one run
#   at GOMAXPROCS 1 for PROFILE_TIME with CPU and memory profiles. go1.22.6's
#   pprof counts the CPU samples under the worker's focus into floor.txt, and
#   the run stops (exit 3) below 2,000.
# - benchstat, pprof's text and -list reports, the shares and the table are
#   made on the laptop by harness/scrapeimport.py, from the files below.
#
# Writes, per commit, OUT_PARENT/m1-<commit[:8]>[-<payload name>]/:
#   meta.txt (commit, with M1_ROLES its role, payload, toolchain, machine, and
#   the machine's state before each round and profile; kept apart from
#   raw.txt, because benchstat reads `key: value` lines as configuration),
#   lscpu.txt, raw.txt,
#   startup-log.txt (what the binary logged in round 1), bench-profile.txt,
#   profile-stderr.txt, floor.txt, cpu.pprof and mem.pprof.
#
# Env (bench/vm/bootstrap.sh sets these in its run step):
#   AIBRIX          git directory holding the commits (bare on the machine)
#   COMMITS         full commit hashes separated by spaces, the first commit
#                   (the pin, or the base) first; no commit and no 8-character
#                   prefix twice (the run directories are m1-<commit[:8]>)
#   OUT_PARENT      where the run directories are created
#   WORK            scratch directory for exports and binaries; must not exist
#   HARNESS_COMMIT  this repository's commit the bundle was made from
#   PAYLOAD         optional: a captured payload, used in place of the sample
#   PAYLOAD_NAME    the payload's repository path (needed with PAYLOAD)
#   MACHINE_FILE    the machine:, os:, kernel: and gce: lines for meta.txt
#   LSCPU_FILE      `lscpu` output, copied as lscpu.txt
#   RF_COMMON       file defining rf_state and rf_wait_idle (bench/vm/common.sh)
#   IDENTITY_CHECK  bench/vm/bootstrap.sh, called with --identity-check; empty
#                   skips the check
#   M1_ORDER        interleaved (default) or sequential
#   M1_ROLES        optional: "base head" for a pull request (docs/design.md
#                   5.19), with exactly 2 commits, the base first. meta.txt
#                   then has a "role:" line after its "aibrix:" line, and the
#                   head's "aibrix:" line ends in M1_HEAD_SOURCE. Unset or
#                   empty: the pin and main, as before.
#   M1_HEAD_SOURCE  with M1_ROLES: where the head came from, as its "aibrix:"
#                   line says it after "<commit>, " (from bench/vm/bootstrap.sh)
#   SMOKE           1: a development smoke of a few seconds, on Linux or macOS:
#                   1 round of -test.benchtime 100x, profiles of 2s, the floor
#                   recorded but not enforced, no idle wait; on macOS linked by
#                   Apple's linker (section 5.15, amendment B1). Nothing from a
#                   smoke is a result.
#
# Smoke on the laptop (output to a scratch directory, never results/):
#   SMOKE=1 AIBRIX=../aibrix WORK=<scratch>/w OUT_PARENT=<scratch>/o \
#   COMMITS="<pin> <main>" HARNESS_COMMIT=$(git rev-parse HEAD) \
#   MACHINE_FILE=<scratch>/machine.txt LSCPU_FILE=<scratch>/lscpu.txt \
#   bash bench/run-scrape-bench.sh
#
# Exit status: 0 done; 1 another failure; 2 a precondition or input check
# failed; 3 fewer than 2,000 CPU samples under the focus.
set -euo pipefail

# Fixed by the protocol. The checksums were taken at the pin (1d3b1b00) and at
# main (20865462), where both files are the same. Upstream's #3832 (fdc7b0eb)
# later added BenchmarkUpdatePodMetricsSaturated and an import of fmt to the
# benchmark file and left BenchmarkPodMetricsScrape, the one measured, as it
# was: BENCH_FILE_SHA256_3832 was taken at fdc7b0eb, where the sample is still
# the same. Either is accepted, but every commit of a run must have the same
# one (docs/design.md 5.22, P2-B).
SAMPLE=pkg/metrics/testdata/vllm_metrics.txt
SAMPLE_SHA256=b6120c7923c6d6cba6116b0c49f2bd28e42812e3a5fc44ce3e352a28c2baf9d5
BENCH_FILE=pkg/cache/pod_metrics_scrape_benchmark_test.go
BENCH_FILE_SHA256=b924210bec6a47e44374a928f2cc2441a244b8d918ffcf5dc12a37bc742e47c3
BENCH_FILE_SHA256_3832=d44e8daef9c7d307fade625572f5a4cd73e4d22bce4dbc0443cad223246b47bc
BENCH='^BenchmarkPodMetricsScrape$'
# The worker's own goroutine; the same literal as FOCUS in harness/scrapebench.py.
FOCUS='/pkg/cache\.\(\*Store\)\.worker$'
MIN_FOCUS_SAMPLES=2000
IDLE_WAIT_S=600

SMOKE="${SMOKE:-0}"
M1_ORDER="${M1_ORDER:-interleaved}"
RF_COMMON="${RF_COMMON:-$(cd "$(dirname "$0")" && pwd)/vm/common.sh}"
IDENTITY_CHECK="${IDENTITY_CHECK:-}"
PAYLOAD="${PAYLOAD:-}"
PAYLOAD_NAME="${PAYLOAD_NAME:-}"
M1_ROLES="${M1_ROLES:-}"
M1_HEAD_SOURCE="${M1_HEAD_SOURCE:-}"

fail() {  # $1: exit status; the rest: the reason
  local code="$1"
  shift
  echo "run-scrape-bench: $*" >&2
  exit "$code"
}

# --- preflight -----------------------------------------------------------------

for v in AIBRIX COMMITS OUT_PARENT WORK HARNESS_COMMIT MACHINE_FILE LSCPU_FILE; do
  [ -n "${!v:-}" ] || fail 2 "$v is not set"
done
case "$SMOKE" in 0|1) ;; *) fail 2 "SMOKE must be 0 or 1" ;; esac
case "$M1_ORDER" in interleaved|sequential) ;; *) fail 2 "M1_ORDER must be interleaved or sequential" ;; esac

if [ "$SMOKE" = 1 ]; then
  ROUNDS=1
  TIMING_BENCHTIME=100x
  PROFILE_TIME=2s
  BENCHTIME_TEXT="-test.benchtime 100x (smoke)"
else
  ROUNDS=10
  TIMING_BENCHTIME=""
  PROFILE_TIME=60s
  BENCHTIME_TEXT="default -test.benchtime (1s)"
fi

OS="$(uname -s)"
LDFLAGS=""
if [ "$SMOKE" = 1 ]; then
  case "$OS" in
    Linux) ;;
    # go1.22.6's own linker writes no LC_UUID load command, and dyld on this
    # macOS refuses such binaries; Apple's linker (external linking) writes one.
    Darwin) LDFLAGS=-linkmode=external ;;
    *) fail 2 "SMOKE=1 runs on Linux or macOS only" ;;
  esac
else
  [ "$OS" = Linux ] && [ "$(uname -m)" = x86_64 ] || fail 2 "results come from linux/amd64 only (set SMOKE=1 for a smoke)"
fi

# sha256 of a file: sha256sum on Linux, shasum on macOS.
sha256() {
  if command -v sha256sum > /dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1
}

read -r -a COMMIT_LIST <<< "$COMMITS"
[ "${#COMMIT_LIST[@]}" -ge 1 ] || fail 2 "COMMITS is empty"
# Each commit has its own run directory, m1-<commit[:8]>: a commit or a prefix
# named twice would share one.
SEEN=" "
for c in "${COMMIT_LIST[@]}"; do
  case "$SEEN" in
    *" $c "*) fail 2 "COMMITS names $c twice" ;;
    *" ${c:0:8}"*) fail 2 "COMMITS holds two commits that begin with ${c:0:8}; their run directories would be the same" ;;
  esac
  SEEN="$SEEN$c "
done
if [ -n "$M1_ROLES" ]; then
  [ "$M1_ROLES" = "base head" ] || fail 2 "M1_ROLES must be 'base head' (or unset)"
  [ "${#COMMIT_LIST[@]}" = 2 ] || fail 2 "M1_ROLES needs exactly 2 commits in COMMITS, the base first"
  [ -n "$M1_HEAD_SOURCE" ] || fail 2 "M1_ROLES needs M1_HEAD_SOURCE, the head's source text"
fi
for c in "${COMMIT_LIST[@]}"; do
  [[ "$c" =~ ^[0-9a-f]{40}$ ]] || fail 2 "COMMITS must hold full 40-character hashes: $c"
  [ "$(git -C "$AIBRIX" rev-parse -q --verify "$c^{commit}" || true)" = "$c" ] || fail 2 "AIBRIX lacks $c"
done

# The payload: upstream's sample, or a captured payload (owner item A18 names
# its run directory m1-<commit[:8]>-<payload file name without .txt>).
if [ -n "$PAYLOAD" ]; then
  [ -n "$PAYLOAD_NAME" ] || fail 2 "PAYLOAD needs PAYLOAD_NAME, its repository path"
  [ -s "$PAYLOAD" ] || fail 2 "PAYLOAD is missing or empty"
  SUFFIX="-$(basename "$PAYLOAD_NAME" .txt)"
  PAYLOAD_LABEL="$PAYLOAD_NAME"
else
  [ -z "$PAYLOAD_NAME" ] || fail 2 "PAYLOAD_NAME is set without PAYLOAD"
  SUFFIX=""
  PAYLOAD_LABEL="upstream sample $SAMPLE"
fi

for f in "$MACHINE_FILE" "$LSCPU_FILE"; do
  [ -s "$f" ] || fail 2 "$f is missing or empty"
done
for key in machine os kernel gce; do
  grep -q "^$key: " "$MACHINE_FILE" || fail 2 "MACHINE_FILE has no '$key:' line"
done

[ -f "$RF_COMMON" ] || fail 2 "RF_COMMON ($RF_COMMON) is missing"
# shellcheck source=vm/common.sh
. "$RF_COMMON"

[ ! -e "$WORK" ] || fail 2 "WORK exists; give a new directory"
mkdir -p "$WORK/src" "$WORK/bin" "$OUT_PARENT"
WORK="$(cd "$WORK" && pwd)"
OUT_PARENT="$(cd "$OUT_PARENT" && pwd)"

# Where each commit's files go. Absolute, because the binaries run from the
# export's pkg/cache and write their profiles here.
dir_of() { echo "$OUT_PARENT/m1-${1:0:8}$SUFFIX"; }
src_of() { echo "$WORK/src/${1:0:8}"; }
bin_of() { echo "$WORK/bin/cache-${1:0:8}.test"; }
meta() {  # $1: commit; the rest: one line for its meta.txt
  local c="$1"
  shift
  echo "$*" >> "$(dir_of "$c")/meta.txt"
}

for c in "${COMMIT_LIST[@]}"; do
  [ ! -e "$(dir_of "$c")" ] || fail 2 "$(basename "$(dir_of "$c")") exists in OUT_PARENT"
done
for c in "${COMMIT_LIST[@]}"; do mkdir "$(dir_of "$c")"; done

# Upstream defaults are measured: variables that would change AIBrix's settings
# or the Go runtime are unset, and only their names are recorded (a value can
# hold a local path).
UNSET_NAMES=""
for v in $(env | sed -n 's/^\(AIBRIX_[A-Za-z0-9_]*\)=.*/\1/p') GOGC GOMEMLIMIT GODEBUG GOMAXPROCS GOAMD64 GOEXPERIMENT; do
  if printenv "$v" > /dev/null; then
    UNSET_NAMES="$UNSET_NAMES $v"
    unset "$v"
  fi
done

# One toolchain, go1.22.6, the module's toolchain line. The bootstrap installs
# exactly that release; on the laptop the go command fetches it.
export GOTOOLCHAIN=go1.22.6
GO_VERSION="$(go version)"
if [ "$SMOKE" = 1 ]; then
  [[ "$GO_VERSION" == "go version go1.22.6 "* ]] || fail 2 "go is not go1.22.6: $GO_VERSION"
else
  [ "$GO_VERSION" = "go version go1.22.6 linux/amd64" ] || fail 2 "go is not go1.22.6 linux/amd64: $GO_VERSION"
fi

# --- export and check-sources ---------------------------------------------------

for c in "${COMMIT_LIST[@]}"; do
  src="$(src_of "$c")"
  mkdir "$src"
  git -C "$AIBRIX" archive "$c" | tar -x -C "$src"
  # A missing file gives an empty sum, which the check below refuses.
  bench_sum="$(sha256 "$src/$BENCH_FILE" || true)"
  [ "$bench_sum" = "$BENCH_FILE_SHA256" ] || [ "$bench_sum" = "$BENCH_FILE_SHA256_3832" ] \
    || fail 2 "upstream's benchmark changed at ${c:0:8} ($BENCH_FILE)"
  [ "$c" != "${COMMIT_LIST[0]}" ] || FIRST_BENCH_SUM="$bench_sum"
  [ "$bench_sum" = "$FIRST_BENCH_SUM" ] \
    || fail 2 "upstream's benchmark file at ${c:0:8} is not the one at ${COMMIT_LIST[0]:0:8}; every commit of a run must have the same one ($BENCH_FILE)"
  if [ -n "$PAYLOAD" ]; then
    cp "$PAYLOAD" "$src/$SAMPLE"
  else
    [ "$(sha256 "$src/$SAMPLE")" = "$SAMPLE_SHA256" ] || fail 2 "upstream's sample changed at ${c:0:8} ($SAMPLE)"
  fi
done
# The payload is the same file in every export now.
P_FILE="$(src_of "${COMMIT_LIST[0]}")/$SAMPLE"
P_BYTES="$(wc -c < "$P_FILE" | tr -d ' ')"
P_LINES="$(wc -l < "$P_FILE" | tr -d ' ')"
P_SHA="$(sha256 "$P_FILE")"

# --- build -----------------------------------------------------------------------

for c in "${COMMIT_LIST[@]}"; do
  bin="$(bin_of "$c")"
  log="$WORK/build-${c:0:8}.log"
  echo "building ${c:0:8} ($(date -u +%H:%M:%SZ))" >&2
  if ! (cd "$(src_of "$c")" && go test -c -trimpath ${LDFLAGS:+-ldflags=$LDFLAGS} -o "$bin" ./pkg/cache/) \
      > "$log" 2>&1; then
    tail -n 30 "$log" >&2
    fail 1 "the build of ${c:0:8} failed"
  fi
  # `go version <binary>` prints the toolchain that built it.
  [[ "$(go version "$bin")" == *": go1.22.6" ]] || fail 2 "${c:0:8}: the binary was not built by go1.22.6"
done

# --- identity check --------------------------------------------------------------

# The bootstrap looks for the machine's identity strings (user, host, project,
# addresses) in what will be packed, before any timed work, so that a hit costs
# minutes, not the run.
if [ -n "$IDENTITY_CHECK" ]; then
  checked=()
  for c in "${COMMIT_LIST[@]}"; do checked+=("$(bin_of "$c")" "$(src_of "$c")/$SAMPLE"); done
  bash "$IDENTITY_CHECK" --identity-check "${checked[@]}" "$MACHINE_FILE" "$LSCPU_FILE" \
    || fail 2 "the identity check failed (see above)"
fi

# --- meta.txt --------------------------------------------------------------------

c8s() {  # the short forms of the given commits, separated by spaces
  local out="" c
  for c in "$@"; do out="$out ${c:0:8}"; done
  echo "${out# }"
}
REVERSED=()
for ((i = ${#COMMIT_LIST[@]} - 1; i >= 0; i--)); do REVERSED+=("${COMMIT_LIST[$i]}"); done
if [ "${#COMMIT_LIST[@]}" = 1 ]; then
  ORDER_TEXT="one commit"
elif [ "$M1_ORDER" = interleaved ]; then
  ORDER_TEXT="interleaved (M1_ORDER=interleaved): every round runs every commit, odd rounds $(c8s "${COMMIT_LIST[@]}"), even rounds $(c8s "${REVERSED[@]}")"
else
  ORDER_TEXT="sequential (M1_ORDER=sequential): all rounds of one commit, then of the next, in the order $(c8s "${COMMIT_LIST[@]}")"
fi
if [ "$SMOKE" = 1 ]; then
  SOURCE_TEXT="from a local repository (smoke), exported with git archive"
  FLOOR_TEXT="floor $MIN_FOCUS_SAMPLES, recorded and not enforced (smoke)"
else
  SOURCE_TEXT="fetched from https://github.com/vllm-project/aibrix.git (depth 1), exported with git archive"
  FLOOR_TEXT="floor $MIN_FOCUS_SAMPLES"
fi

# With M1_ROLES, the commits' roles in their order (base, head).
ROLE_LIST=()
[ -z "$M1_ROLES" ] || read -r -a ROLE_LIST <<< "$M1_ROLES"

for i in "${!COMMIT_LIST[@]}"; do
  c="${COMMIT_LIST[$i]}"
  d="$(dir_of "$c")"
  bin="$(bin_of "$c")"
  role=""
  source_text="$SOURCE_TEXT"
  if [ -n "$M1_ROLES" ]; then
    role="${ROLE_LIST[$i]}"
    # A smoke's commits come from a local repository, the head's too.
    [ "$SMOKE" = 1 ] || [ "$role" != head ] || source_text="$M1_HEAD_SOURCE"
  fi
  {
    echo "measurement: M1, docs/design.md 5.17"
    echo "aibrix: $c, $source_text"
    [ -z "$role" ] || echo "role: $role"
    echo "harness: $HARNESS_COMMIT"
    echo "payload: $PAYLOAD_LABEL, $P_BYTES bytes, $P_LINES lines, sha256 $P_SHA"
    echo "go: $GO_VERSION; GOTOOLCHAIN=$GOTOOLCHAIN, GOFLAGS=$(go env GOFLAGS), CGO_ENABLED=$(go env CGO_ENABLED), -trimpath${LDFLAGS:+, -ldflags=$LDFLAGS}"
    echo "binary: ${c:0:8} $(go version "$bin" | sed 's/^.*: //'), sha256 $(sha256 "$bin")"
    cat "$MACHINE_FILE"
    echo "unset variables:${UNSET_NAMES:- none}"
    [ "$SMOKE" = 0 ] || echo "mode: smoke (SMOKE=1); not a result"
    echo "rounds: $ROUNDS; each: -test.count 1 -test.cpu 1,2,4 -test.benchmem, $BENCHTIME_TEXT; order $ORDER_TEXT"
    echo "profile: -test.cpu 1 -test.benchtime $PROFILE_TIME, -test.cpuprofile, -test.memprofile at the default rate (524288 B), after all rounds, in the order $(c8s "${COMMIT_LIST[@]}"); focus $FOCUS, -relative_percentages; $FLOOR_TEXT"
  } > "$d/meta.txt"
  cp "$LSCPU_FILE" "$d/lscpu.txt"
done

# --- idle ------------------------------------------------------------------------

# The machine's state on one line; a failure of rf_state is recorded, not fatal.
state() {
  local s
  if s="$(rf_state)"; then echo "$s"; else echo "state unavailable: ${s//$'\n'/ }"; fi
}

# After the builds the 1-minute load is near 4. Wait up to IDLE_WAIT_S for an
# idle machine, then go on either way and record which (owner item A4).
if [ "$SMOKE" = 1 ]; then
  IDLE="skipped (smoke)"
else
  echo "waiting up to ${IDLE_WAIT_S}s for an idle machine ($(date -u +%H:%M:%SZ))" >&2
  # rf_wait_idle: 0 idle; 1 not idle in time, with "not idle: <state>" as its
  # last line; 2 the state could not be read.
  rc=0
  out="$(rf_wait_idle "$IDLE_WAIT_S")" || rc=$?
  case "$rc" in
    0) IDLE=ok ;;
    1) last="${out##*$'\n'}"; IDLE="not reached (${last#not idle: })" ;;
    *) IDLE="not reached (the state could not be read; rf_wait_idle exit $rc)" ;;
  esac
fi
echo "idle: $IDLE" >&2
for c in "${COMMIT_LIST[@]}"; do meta "$c" "idle: $IDLE"; done

# --- rounds ----------------------------------------------------------------------

count_results() {  # the number of benchmark results in a file (0 if it is missing)
  [ -e "$1" ] || { echo 0; return; }
  grep -c ' ns/op' "$1" || true
}

timing() {  # $1: commit, $2: round, $3: the round's order as text
  local c="$1" r="$2" d log before after
  d="$(dir_of "$c")"
  meta "$c" "round $r: $(state); order $3"
  # The binary logs its settings at start-up on stderr; round 1's log is kept.
  log="$WORK/stderr.log"
  [ "$r" != 1 ] || log="$d/startup-log.txt"
  before="$(count_results "$d/raw.txt")"
  # The benchmark reads ../metrics/testdata/vllm_metrics.txt, so it runs from
  # the export's pkg/cache.
  if ! (cd "$(src_of "$c")/pkg/cache" && "$(bin_of "$c")" -test.run '^$' -test.bench "$BENCH" -test.benchmem \
        -test.count 1 -test.cpu 1,2,4 -test.timeout 10m ${TIMING_BENCHTIME:+-test.benchtime "$TIMING_BENCHTIME"}) \
        >> "$d/raw.txt" 2>> "$log"; then
    tail -n 30 "$d/raw.txt" >&2   # b.Fatal writes to stdout
    tail -n 10 "$log" >&2
    fail 1 "round $r, ${c:0:8}: the benchmark failed"
  fi
  after="$(count_results "$d/raw.txt")"
  [ $((after - before)) = 3 ] || fail 1 "round $r, ${c:0:8}: expected 3 results, got $((after - before))"
}

if [ "$M1_ORDER" = interleaved ]; then
  for r in $(seq 1 "$ROUNDS"); do
    echo "round $r of $ROUNDS ($(date -u +%H:%M:%SZ))" >&2
    if [ $((r % 2)) = 1 ]; then order=("${COMMIT_LIST[@]}"); else order=("${REVERSED[@]}"); fi
    for c in "${order[@]}"; do timing "$c" "$r" "$(c8s "${order[@]}")"; done
  done
else
  for c in "${COMMIT_LIST[@]}"; do
    for r in $(seq 1 "$ROUNDS"); do
      echo "${c:0:8}: round $r of $ROUNDS ($(date -u +%H:%M:%SZ))" >&2
      timing "$c" "$r" "$(c8s "$c") (sequential)"
    done
  done
fi

# --- profiles --------------------------------------------------------------------

for c in "${COMMIT_LIST[@]}"; do
  d="$(dir_of "$c")"
  echo "profile ${c:0:8}, $PROFILE_TIME ($(date -u +%H:%M:%SZ))" >&2
  meta "$c" "profile ${c:0:8}: $(state)"
  if ! (cd "$(src_of "$c")/pkg/cache" && "$(bin_of "$c")" -test.run '^$' -test.bench "$BENCH" -test.benchmem \
        -test.cpu 1 -test.benchtime "$PROFILE_TIME" -test.timeout 10m \
        -test.cpuprofile "$d/cpu.pprof" -test.memprofile "$d/mem.pprof") \
        > "$d/bench-profile.txt" 2> "$d/profile-stderr.txt"; then
    tail -n 30 "$d/bench-profile.txt" "$d/profile-stderr.txt" >&2
    fail 1 "profile ${c:0:8}: the benchmark failed"
  fi
  [ "$(count_results "$d/bench-profile.txt")" = 1 ] || fail 1 "profile ${c:0:8}: not exactly one result"
  [ -s "$d/cpu.pprof" ] && [ -s "$d/mem.pprof" ] || fail 1 "profile ${c:0:8}: a profile is missing or empty"

  # The floor. With -sample_index=samples and -relative_percentages, the
  # header's "Total samples" is the number of CPU samples under the focus. A
  # focus that matches nothing prints 0 with exit status 0, so the number is
  # checked, not the status.
  TZ=UTC go tool pprof -sample_index=samples -top -nodecount=1 -focus "$FOCUS" -relative_percentages \
    "$d/cpu.pprof" > "$d/floor.txt" 2>&1 || fail 1 "profile ${c:0:8}: pprof failed (see floor.txt)"
  n="$(sed -n 's/.*Total samples = \([0-9][0-9]*\).*/\1/p' "$d/floor.txt")"
  n="${n%%$'\n'*}"
  meta "$c" "profile focus samples (pprof): ${n:-0}"
  echo "profile ${c:0:8}: ${n:-0} CPU samples under the focus" >&2
  if [ "$SMOKE" = 0 ] && { [ -z "$n" ] || [ "$n" -lt "$MIN_FOCUS_SAMPLES" ]; }; then
    fail 3 "profile ${c:0:8}: ${n:-0} CPU samples under the focus, fewer than $MIN_FOCUS_SAMPLES"
  fi
done

for c in "${COMMIT_LIST[@]}"; do meta "$c" "done: $(date -u +%Y-%m-%dT%H:%M:%SZ)"; done
echo "done: $(for c in "${COMMIT_LIST[@]}"; do basename "$(dir_of "$c")"; done | paste -sd ' ' -)" >&2
[ "$SMOKE" = 0 ] || echo "smoke: not a result" >&2
