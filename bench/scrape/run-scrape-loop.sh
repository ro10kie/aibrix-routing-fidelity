#!/usr/bin/env bash
# M2 of docs/design.md, section 5.17: the gateway's metric refresh loop against
# the number of pods, on the rented linux/amd64 machine (amendment E1).
#
# - Run by bench/vm/bootstrap.sh m2, which has already checked the machine
#   (x86_64, 4 CPUs, 1 thread per core), installed go1.22.6 and fetched the
#   AIBrix commit. On the laptop it runs only as a smoke (SMOKE=1): a few pods
#   for a few seconds, no pinning on macOS, and nothing from it is a result.
# - Exports the commit with `git archive` under its module path, and copies in
#   bench/scrape/loop_test.go (as pkg/cache/zz_rf_scrape_loop_test.go) and the
#   fake engine (bench/scrape/fakeengine, as rf-fake-engine/). AIBrix's own
#   code is not changed.
# - Builds the pkg/cache test binary and the fake engine with go1.22.6 and
#   -trimpath (on macOS linked by Apple's linker, section 5.15, amendment B1),
#   then runs the fake engine's unit tests and TestRFScrapeLoopHelpers.
# - Pins itself and the fake engine to CPUs 0-1 and each test case to CPUs 2-3
#   (Linux only), for GOMAXPROCS 1 and 2 alike.
# - Waits up to 10 minutes for an idle machine (1-minute load at most 0.5, no
#   apt or dpkg process), then goes on either way and records which it was.
# - Runs ROUNDS rounds; each runs every case once, GOMAXPROCS 1 and 2 × pods
#   8 ... 256: a 5 s warm-up, then a 15 s window. Each case prints one JSON
#   line (fields in loop_test.go, rfResult) and one RF_AGES line, the record
#   ages with the number of reads behind them, which this script copies into
#   its log (stderr) as each case ends.
# - Takes about 12 cases × 5 rounds × 21 s ≈ 21 minutes, plus the build.
# - Writes into OUT ($OUT_PARENT/m2-<commit[:8]>[-<payload base name>]):
#   - meta.txt: the commit, the payload, the toolchain, the machine (copied
#     from MACHINE_FILE), the settings, and before each case its time and load;
#   - raw.jsonl: one line per case and round;
#   - startup-log.txt: what the test binary logged in the first case;
#   - engine-log.txt: what the fake engine logged (normally nothing);
#   - lscpu.txt: a copy of LSCPU_FILE.
#   The table is made on the laptop: uv run python -m harness.scrapeloop table <OUT>.
#
# Env (set by bench/vm/bootstrap.sh when it runs a measurement):
#   AIBRIX         a git directory holding the commit (bare on the machine; ../aibrix in a smoke)
#   COMMITS        one full commit hash; outside a smoke it must be main 20865462
#   OUT_PARENT     where OUT is made; OUT must not exist yet
#   WORK           scratch space; this script uses WORK/m2 and leaves it there
#   HARNESS_COMMIT the repository commit the bundle was made from
#   PAYLOAD        empty: upstream's pkg/metrics/testdata/vllm_metrics.txt; else a payload file
#   PAYLOAD_NAME   the payload's repository path (required with PAYLOAD)
#   MACHINE_FILE, LSCPU_FILE  the machine's description (optional in a smoke)
#   RF_COMMON      bench/vm/common.sh, for rf_state and rf_wait_idle (a smoke defaults to it)
#   IDENTITY_CHECK bench/vm/bootstrap.sh, called with --identity-check after the build (empty: skipped)
#   AIBRIX_RF_SAMPLE_JITTER  1 (default): each read at a random offset inside its 100 ms
#                  slot; 0: at the start of each slot. Read before AIBRIX_* are unset.
#   M2_ENGINE_ENCODING  plain (default): the fake engine never compresses, as
#                  the vLLM engine M4 measured did not; gzip: it answers the
#                  gateway's request for gzip with the copy compressed once at
#                  start. Amendment E5: quoted numbers use plain, and
#                  harness/scrapeimport.py refuses to place a gzip run; gzip is
#                  for runs that are not quoted. Recorded in meta.txt and in
#                  every line of raw.jsonl.
#   SMOKE          1 allows macOS and these overrides: PODS (4), PROCS (1), ROUNDS (1),
#                  WARMUP (1s), WINDOW (2s)
#
# M2 of a pull request (docs/design.md 5.24, R4-H, on 5.17's method), when
# M2_ROLES is set (by bench/vm/bootstrap.sh m2 from a pull-request BUNDLE
# only; without it everything above holds as it was):
# - Three commits, COMMITS="<base> <variant> <head>", each exported with
#   `git archive` into its own tree ($WORK/m2/src-<commit[:8]>), with the loop
#   test copied in, and built into its own binary
#   ($WORK/m2/bin/cache-<commit[:8]>.test). The fake engine is built once,
#   from the base's export; its unit tests and each binary's
#   TestRFScrapeLoopHelpers run before any case.
# - The fake engine serves a workload (its -workload flag) on 100, 500 or
#   1,000 ports: idle (the payload), replay (the capture's load phase in real
#   time, from the frames file, which this script decompresses with xz on the
#   machine) or completing (two bodies, alternated). Each workload's engine is
#   started once before the cases as a check, and anew for each round,
#   interval and workload block.
# - Cases: GOMAXPROCS 2; intervals 50 and 1000 ms
#   (AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS, and AIBRIX_RF_EXPECT_INTERVAL_MS
#   for the test's check); workloads idle, replay, completing; pods 100, 500,
#   1000; a 5 s warm-up, except at 1000 ms a 30 s one with 500 pods and a
#   60 s one with 1000 pods, in which every pod is scraped first (5.24, R4-M
#   (b)); a 15 s window; 5 rounds. Order: rounds outermost,
#   then interval, then workload, then pods, then the commits: base variant
#   head in odd rounds, head variant base in even ones. The seed is the one
#   above, so the three commits of a case share it.
# - Takes 5 rounds × 2 intervals × 3 workloads × 3 pod counts × 3 commits =
#   270 cases × about 21 s ≈ 95 minutes, plus 25 s more for each of the 45
#   cases at 1000 ms with 500 pods and 55 s more for each of the 45 with 1000
#   pods (60 minutes), plus 30 engine starts: about 160 minutes in all; and
#   before them the three builds and the checks, about 6 minutes. A case's
#   time limit is 3 minutes (-test.timeout), for the longest case of about
#   80 s.
# - Writes into OUT ($OUT_PARENT/m2-scale-<base[:8]>) the same five files;
#   raw.jsonl holds one line per case (loop_test.go, rfPRResult), and meta.txt
#   the three commits with their roles, the frames, the workloads and one line
#   before each case.
# Its inputs, beside those above (PAYLOAD and PAYLOAD_NAME are required):
#   M2_ROLES       exactly "base variant head", the roles of COMMITS in order
#   M2_HEAD_SOURCE where the variant and the head came from, as their
#                  "aibrix variant:" and "aibrix head:" lines say it (outside a
#                  smoke; a smoke writes its own source text for all three)
#   M2_FRAMES      the capture's load.jsonl.xz (one JSON object a line, the
#                  response under "body")
#   M2_FRAMES_NAME its repository path
#   M2_ENGINE_ENCODING  plain only
#   SMOKE          1 allows macOS and these overrides: PODS (8), INTERVALS
#                  (50 1000), WORKLOADS (idle replay completing), ROUNDS (1),
#                  WARMUP (1s; a duration for every case, whole seconds such
#                  as 2s if the run is to be imported, or "rule" for the run's
#                  rule above), WINDOW (2s); GOMAXPROCS stays 2. A smoke's
#                  commits come from a local repository, as above (a smoke of
#                  three trees makes a scratch repository whose commits they
#                  are).
#
# Exit codes: 0 done; 1 a failure; 2 a precondition or input check failed.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
MAIN=20865462417ca930ba112fea19ce46ed590b743e
AIBRIX_URL=https://github.com/vllm-project/aibrix.git
TOOLCHAIN=go1.22.6
MODULE=github.com/vllm-project/aibrix
BASE_PORT=18000   # pod ports 18000 ... 18255 (18999 for a pull request), below Linux's ephemeral range (32768-60999)
CONTROL_PORT=17999
TEST_CPUS=2-3
ENGINE_CPUS=0-1
IDLE_MAX_S=600

SMOKE="${SMOKE:-0}"
# The sampling switch (random offset or slot start), under the AIBRIX_ name the
# test reads. It is read here because every AIBRIX_* variable is unset below.
SAMPLE_JITTER="${AIBRIX_RF_SAMPLE_JITTER:-1}"
# The fake engine's encoding switch (see the header).
ENCODING="${M2_ENGINE_ENCODING:-plain}"
# Pull-request mode (see the header): set, even empty, M2_ROLES selects it.
PRMODE=0
[ -z "${M2_ROLES+x}" ] || PRMODE=1

stop() { echo "run-scrape-loop: $2" >&2; exit "$1"; }

# --- settings ---------------------------------------------------------------
if [ "$PRMODE" = 1 ]; then
  # Fixed by 5.24, R4-H, and the warm-up by R4-M (b); not overridable outside
  # a smoke. GOMAXPROCS is 2 in a smoke too.
  if [ "$SMOKE" = 1 ]; then
    PODS="${PODS:-8}"; INTERVALS="${INTERVALS:-50 1000}"; WORKLOADS="${WORKLOADS:-idle replay completing}"
    ROUNDS="${ROUNDS:-1}"; WARMUP="${WARMUP:-1s}"; WINDOW="${WINDOW:-2s}"
  else
    PODS="100 500 1000"; INTERVALS="50 1000"; WORKLOADS="idle replay completing"
    ROUNDS=5; WARMUP=rule; WINDOW=15s
  fi
  # The warm-up rule of 5.24, R4-M (b): at 1000 ms the queue lets a tick
  # start only about 110 to 130 scrapes, so with 500 and 1000 pods the warm-up
  # is long enough for every pod to be scraped first. harness/scrapeimport.py
  # checks each record's warmup_s against the settings line below.
  warmup_of() {  # $1 the interval in ms, $2 the pods
    if [ "$WARMUP" != rule ]; then echo "$WARMUP"
    elif [ "$1" = 1000 ] && [ "$2" = 500 ]; then echo 30s
    elif [ "$1" = 1000 ] && [ "$2" = 1000 ]; then echo 60s
    else echo 5s; fi
  }
  if [ "$WARMUP" = rule ]; then
    WARMUP_TEXT="warm-up 5s, but at 1000 ms 30s with 500 pods and 60s with 1000 pods (R4-M (b))"
  else
    WARMUP_TEXT="warm-up $WARMUP"
  fi
  PROCS=2
  [ "$M2_ROLES" = "base variant head" ] || stop 2 "M2_ROLES must be 'base variant head'"
  [ "$ENCODING" = plain ] || stop 2 "M2 of a pull request runs with M2_ENGINE_ENCODING=plain only"
  [[ "$ROUNDS" =~ ^[1-9][0-9]*$ ]] || stop 2 "ROUNDS must be a positive number"
  [ -n "${PODS//[[:space:]]/}" ] && [ -n "${INTERVALS//[[:space:]]/}" ] && [ -n "${WORKLOADS//[[:space:]]/}" ] \
    || stop 2 "PODS, INTERVALS and WORKLOADS must not be empty"
  # The pod ports are BASE_PORT ... BASE_PORT + 999 at most.
  for n in $PODS; do
    [[ "$n" =~ ^[1-9][0-9]*$ ]] && [ "$n" -le 1000 ] || stop 2 "PODS must be numbers from 1 to 1000"
  done
  for iv in $INTERVALS; do
    case "$iv" in 50|1000) ;; *) stop 2 "INTERVALS must be 50 or 1000 (ms)" ;; esac
  done
  for wl in $WORKLOADS; do
    case "$wl" in idle|replay|completing) ;; *) stop 2 "WORKLOADS must be idle, replay or completing" ;; esac
  done
elif [ "$SMOKE" = 1 ]; then
  PODS="${PODS:-4}"; PROCS="${PROCS:-1}"; ROUNDS="${ROUNDS:-1}"
  WARMUP="${WARMUP:-1s}"; WINDOW="${WINDOW:-2s}"
else
  # Fixed by 5.17; not overridable outside a smoke.
  PODS="8 16 32 64 128 256"; PROCS="1 2"; ROUNDS=5; WARMUP=5s; WINDOW=15s
fi
case "$SAMPLE_JITTER" in 0|1) ;; *) stop 2 "AIBRIX_RF_SAMPLE_JITTER must be 0 or 1" ;; esac
case "$ENCODING" in gzip|plain) ;; *) stop 2 "M2_ENGINE_ENCODING must be gzip or plain" ;; esac
MAXPODS=0
for n in $PODS; do [ "$n" -le "$MAXPODS" ] || MAXPODS="$n"; done

# --- preflight --------------------------------------------------------------
OS="$(uname -s)"
if [ "$SMOKE" = 1 ]; then
  case "$OS" in Linux|Darwin) ;; *) stop 2 "unsupported OS $OS" ;; esac
  RF_COMMON="${RF_COMMON:-$HERE/../vm/common.sh}"
else
  [ "$OS" = Linux ] && [ "$(uname -m)" = x86_64 ] || stop 2 "outside a smoke this runs on linux/amd64 only"
fi
for v in AIBRIX COMMITS OUT_PARENT WORK HARNESS_COMMIT RF_COMMON; do
  [ -n "${!v:-}" ] || stop 2 "$v is not set"
done
if [ "$SMOKE" != 1 ]; then
  [ -n "${MACHINE_FILE:-}" ] && [ -n "${LSCPU_FILE:-}" ] || stop 2 "MACHINE_FILE and LSCPU_FILE are not set"
fi
MACHINE_FILE="${MACHINE_FILE:-}"; LSCPU_FILE="${LSCPU_FILE:-}"
IDENTITY_CHECK="${IDENTITY_CHECK:-}"; PAYLOAD="${PAYLOAD:-}"; PAYLOAD_NAME="${PAYLOAD_NAME:-}"

read -r -a commit_list <<< "$COMMITS"
if [ "$PRMODE" = 1 ]; then
  # The base, the variant and the head, in this order; their run's directory
  # and their trees are named after their first 8 characters.
  [ "${#commit_list[@]}" = 3 ] || stop 2 "COMMITS must name three commits (base variant head) for M2 of a pull request"
  for c in "${commit_list[@]}"; do
    [[ "$c" =~ ^[0-9a-f]{40}$ ]] || stop 2 "COMMITS must be full 40-character hashes"
  done
  [ "${commit_list[0]:0:8}" != "${commit_list[1]:0:8}" ] && [ "${commit_list[0]:0:8}" != "${commit_list[2]:0:8}" ] \
    && [ "${commit_list[1]:0:8}" != "${commit_list[2]:0:8}" ] || stop 2 "the three commits must differ in their first 8 characters"
  C="${commit_list[0]}"
else
  [ "${#commit_list[@]}" = 1 ] || stop 2 "COMMITS must name one commit for M2"
  C="${commit_list[0]}"
  [[ "$C" =~ ^[0-9a-f]{40}$ ]] || stop 2 "COMMITS must be a full 40-character hash"
  [ "$SMOKE" = 1 ] || [ "$C" = "$MAIN" ] || stop 2 "M2 runs at main $MAIN only"
fi

# The output directory is named after the commit, and after the payload if one
# is given. A pull request's is named after its base, and needs the payload,
# the frames and the variant's and head's source text.
SUFFIX=""
if [ "$PRMODE" = 1 ]; then
  M2_FRAMES="${M2_FRAMES:-}"; M2_FRAMES_NAME="${M2_FRAMES_NAME:-}"; M2_HEAD_SOURCE="${M2_HEAD_SOURCE:-}"
  [ -n "$PAYLOAD" ] && [ -n "$PAYLOAD_NAME" ] || stop 2 "M2 of a pull request needs PAYLOAD and PAYLOAD_NAME"
  [ -s "$PAYLOAD" ] || stop 2 "the payload file is missing or empty"
  [ -n "$M2_FRAMES" ] && [ -n "$M2_FRAMES_NAME" ] || stop 2 "M2 of a pull request needs M2_FRAMES and M2_FRAMES_NAME"
  [ -s "$M2_FRAMES" ] || stop 2 "the frames file is missing or empty"
  [ -n "$M2_HEAD_SOURCE" ] || stop 2 "M2_ROLES needs M2_HEAD_SOURCE, the variant's and the head's source text"
  command -v xz >/dev/null || stop 2 "xz is missing (the frames are decompressed here)"
elif [ -n "$PAYLOAD" ]; then
  [ -n "$PAYLOAD_NAME" ] || stop 2 "PAYLOAD_NAME is not set"
  [ -s "$PAYLOAD" ] || stop 2 "the payload file is missing or empty"
  base="$(basename "$PAYLOAD_NAME")"
  SUFFIX="-${base%.txt}"
fi
OUT="$OUT_PARENT/m2-${C:0:8}$SUFFIX"
[ "$PRMODE" = 0 ] || OUT="$OUT_PARENT/m2-scale-${C:0:8}"
[ ! -e "$OUT" ] || stop 2 "$(basename "$OUT") exists already"
W="$WORK/m2"
[ ! -e "$W" ] || stop 2 "WORK/m2 exists already"
mkdir -p "$OUT_PARENT" "$W/bin"
mkdir "$OUT"

# shellcheck source=/dev/null
. "$RF_COMMON"   # rf_state and rf_wait_idle

if [ "$OS" = Linux ]; then
  command -v taskset >/dev/null || stop 2 "taskset is missing"
  if [ "$SMOKE" = 1 ]; then
    # Outside a smoke the bootstrap has checked these; the pinning needs them.
    [ "$(getconf _NPROCESSORS_ONLN)" = 4 ] || stop 2 "pinning needs exactly 4 CPUs online"
    for cpu in 0 1 2 3; do
      [ "$(cat "/sys/devices/system/cpu/cpu$cpu/topology/thread_siblings_list")" = "$cpu" ] \
        || stop 2 "CPU $cpu shares its core with another thread"
    done
  fi
fi

sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }

# The engine is stopped on any exit.
ENGINE_PID=""
cleanup() {
  if [ -n "$ENGINE_PID" ]; then kill "$ENGINE_PID" 2>/dev/null || true; wait "$ENGINE_PID" 2>/dev/null || true; fi
}
trap cleanup EXIT

# Variables that would change what is measured are recorded by name only, then
# unset: upstream's defaults are measured, and the runner sets what the case
# needs itself.
UNSET_NAMES="$(env | sed -n 's/^\(AIBRIX_[A-Za-z0-9_]*\)=.*/\1/p' | tr '\n' ' ')"
for v in GOGC GOMEMLIMIT GODEBUG GOMAXPROCS GOAMD64 GOEXPERIMENT; do
  [ -z "${!v+x}" ] || UNSET_NAMES="$UNSET_NAMES$v "
done
for v in $UNSET_NAMES; do unset "$v"; done

export GOTOOLCHAIN=$TOOLCHAIN
GO_VERSION="$(go version)"
if [ "$SMOKE" = 1 ]; then
  case "$GO_VERSION" in "go version go1.22.6 "*) ;; *) stop 2 "go is not go1.22.6: $GO_VERSION" ;; esac
else
  [ "$GO_VERSION" = "go version go1.22.6 linux/amd64" ] || stop 2 "go is not go1.22.6 linux/amd64: $GO_VERSION"
fi

# === M2 of a pull request (docs/design.md 5.24, R4-H) =========================
# Runs in pull-request mode only and ends with "exit 0"; the M2 run as it was
# continues after this block, unchanged. The steps are those of M2 below, for
# three commits, and for a fake engine that serves a workload.
if [ "$PRMODE" = 1 ]; then
  ROLE_LIST=(base variant head)
  BASE_SRC="$W/src-${C:0:8}/$MODULE"
  src_of() { echo "$W/src-${1:0:8}/$MODULE"; }
  bin_of() { echo "$W/bin/cache-${1:0:8}.test"; }

  # --- export: each commit into its own tree, with the loop test
  for i in 0 1 2; do
    c="${commit_list[$i]}"
    s="$(src_of "$c")"
    echo "== $(date -u +%H:%M:%SZ) export ${ROLE_LIST[$i]} ${c:0:8}" >&2
    [ "$(git -C "$AIBRIX" rev-parse -q --verify "$c^{commit}" || true)" = "$c" ] || stop 2 "AIBRIX lacks $c"
    mkdir -p "$s"
    git -C "$AIBRIX" archive "$c" | tar -x -C "$s"
    # The two functions the test relies on, in every commit it is built in.
    grep -q '^func initMetricsCache(' "$s/pkg/cache/cache_init.go" || stop 2 "no initMetricsCache in $c"
    grep -q '^func newReadyMetricsPod(' "$s/pkg/cache/cache_metrics_test.go" || stop 2 "no newReadyMetricsPod in $c"
    [ ! -e "$s/pkg/cache/zz_rf_scrape_loop_test.go" ] && [ ! -e "$s/rf-fake-engine" ] \
      || stop 2 "the export of $c already has the added files"
    cp "$HERE/loop_test.go" "$s/pkg/cache/zz_rf_scrape_loop_test.go"
  done
  # The fake engine is built from the base's tree only.
  mkdir "$BASE_SRC/rf-fake-engine"
  cp "$HERE/fakeengine/main.go" "$HERE/fakeengine/main_test.go" "$BASE_SRC/rf-fake-engine/"

  PAYLOAD_FILE="$PAYLOAD"
  PAYLOAD_SHA="$(sha256 "$PAYLOAD_FILE")"
  # The frames: decompressed here, so that the engine needs no decompressor.
  FRAMES_FILE="$W/frames.jsonl"
  xz -dc "$M2_FRAMES" > "$FRAMES_FILE" || stop 2 "the frames file could not be decompressed"
  [ -s "$FRAMES_FILE" ] || stop 2 "the frames file holds nothing"
  FRAMES_LINES="$(wc -l < "$FRAMES_FILE" | tr -d ' ')"

  # --- build and pre-checks
  echo "== $(date -u +%H:%M:%SZ) build" >&2
  LDFLAGS=""
  # go1.22.6's own linker writes no LC_UUID load command, and dyld on macOS
  # refuses such binaries; Apple's linker (external linking) writes one.
  [ "$OS" != Darwin ] || LDFLAGS=-linkmode=external
  pr_build() {  # $1: the tree; $2: log name; the rest: the go command's arguments
    local src="$1" log="$W/$2.log"; shift 2
    if ! (cd "$src" && go "$@") > "$log" 2>&1; then
      tail -n 30 "$log" >&2; stop 1 "failed: go $(basename "$log" .log)"
    fi
  }
  for c in "${commit_list[@]}"; do
    pr_build "$(src_of "$c")" "build-test-${c:0:8}" test -c -trimpath ${LDFLAGS:+-ldflags=$LDFLAGS} -o "$(bin_of "$c")" ./pkg/cache/
  done
  pr_build "$BASE_SRC" build-engine build -trimpath ${LDFLAGS:+-ldflags=$LDFLAGS} -o "$W/bin/fake-engine" ./rf-fake-engine/
  for c in "${commit_list[@]}" engine; do
    if [ "$c" = engine ]; then f="$W/bin/fake-engine"; else f="$(bin_of "$c")"; fi
    case "$(go version "$f")" in *": go1.22.6") ;; *) stop 2 "$(basename "$f") was not built by go1.22.6" ;; esac
  done
  pr_build "$BASE_SRC" test-engine test -count=1 ${LDFLAGS:+-ldflags=$LDFLAGS} ./rf-fake-engine/
  for c in "${commit_list[@]}"; do
    if ! (cd "$(src_of "$c")/pkg/cache" && "$(bin_of "$c")" -test.run '^TestRFScrapeLoopHelpers$' -test.count 1) \
        > "$W/helpers-${c:0:8}.log" 2>&1; then
      tail -n 30 "$W/helpers-${c:0:8}.log" >&2; stop 1 "TestRFScrapeLoopHelpers failed at ${c:0:8}"
    fi
  done

  # The machine's identity strings must not be in what is measured or kept:
  # every binary, the payload and the decompressed frames.
  if [ -n "$IDENTITY_CHECK" ]; then
    files=()
    for c in "${commit_list[@]}"; do files+=("$(bin_of "$c")"); done
    files+=("$W/bin/fake-engine" "$PAYLOAD_FILE" "$FRAMES_FILE")
    [ -z "$MACHINE_FILE" ] || files+=("$MACHINE_FILE")
    [ -z "$LSCPU_FILE" ] || files+=("$LSCPU_FILE")
    bash "$IDENTITY_CHECK" --identity-check "${files[@]}" || exit 2
  fi

  # --- pinning and the fake engine
  PIN_ENGINE=""; PIN_TEST=""; EXPECT_CPUS=""
  if [ "$OS" = Linux ]; then
    taskset -pc "$ENGINE_CPUS" $$ > /dev/null
    PIN_ENGINE="taskset -c $ENGINE_CPUS"
    PIN_TEST="taskset -c $TEST_CPUS"
    EXPECT_CPUS="$TEST_CPUS"
  fi
  # start_engine <workload> <ports>: starts the fake engine, waits for its
  # ready line and checks it; sets ENGINE_PID and READY_DETAIL. The ready
  # line: ready <ports> <payload bytes> <gzip bytes> <payload sha256>
  # <encoding> <workload> <detail>, the detail "-" for idle, frames=<n> for
  # replay, changed=<families> for completing.
  start_engine() {
    local wl="$1" ports="$2" r_ports r_sha r_encoding r_workload r_detail extra=()
    [ "$wl" != replay ] || extra=(-frames "$FRAMES_FILE")
    $PIN_ENGINE "$W/bin/fake-engine" -payload "$PAYLOAD_FILE" -base-port "$BASE_PORT" -ports "$ports" \
      -control-port "$CONTROL_PORT" -encoding "$ENCODING" -workload "$wl" ${extra[@]+"${extra[@]}"} \
      > "$W/engine.out" 2>> "$OUT/engine-log.txt" &
    ENGINE_PID=$!
    # Up to 30 s: the replay engine reads and checks every frame first.
    for _ in $(seq 1 300); do
      grep -q '^ready ' "$W/engine.out" && break
      kill -0 "$ENGINE_PID" 2>/dev/null || break
      sleep 0.1
    done
    grep -q '^ready ' "$W/engine.out" || { cat "$OUT/engine-log.txt" >&2; stop 1 "the fake engine did not start ($wl)"; }
    read -r _ r_ports _ _ r_sha r_encoding r_workload r_detail < "$W/engine.out"
    [ "$r_ports" = "$ports" ] && [ "$r_sha" = "$PAYLOAD_SHA" ] && [ "$r_encoding" = "$ENCODING" ] \
      && [ "$r_workload" = "$wl" ] || stop 1 "the fake engine serves another payload, port count, encoding or workload"
    case "$wl:$r_detail" in
      idle:-) ;;
      "replay:frames=$FRAMES_LINES") ;;
      completing:changed=?*) ;;
      *) stop 1 "the fake engine's ready line has an unexpected detail for $wl: $r_detail" ;;
    esac
    READY_DETAIL="$r_detail"
    if [ "$OS" = Linux ]; then
      [ "$(sed -n 's/^Cpus_allowed_list:[[:space:]]*//p' "/proc/$ENGINE_PID/status")" = "$ENGINE_CPUS" ] \
        || stop 1 "the fake engine is not on CPUs $ENGINE_CPUS"
    fi
  }
  stop_engine() {
    kill "$ENGINE_PID"
    wait "$ENGINE_PID" || true
    ENGINE_PID=""
  }
  # Each workload once on one port, before any case: the engine takes the
  # payload and the frames, and says which families completing changes.
  CHANGED="(completing not run)"
  for wl in $WORKLOADS; do
    echo "== $(date -u +%H:%M:%SZ) fake engine check: $wl" >&2
    start_engine "$wl" 1
    [ "$wl" != completing ] || CHANGED="${READY_DETAIL#changed=}"
    stop_engine
  done

  # --- meta.txt
  META="$OUT/meta.txt"
  if [ "$SMOKE" = 1 ]; then
    SOURCE="exported from a local clone with git archive (smoke)"; VSOURCE="$SOURCE"
  else
    SOURCE="fetched from $AIBRIX_URL (depth 1), exported with git archive"; VSOURCE="$M2_HEAD_SOURCE"
  fi
  if [ "$SAMPLE_JITTER" = 1 ]; then
    WHEN="at a uniform random offset inside the slot (AIBRIX_RF_SAMPLE_JITTER=1; seed per case = round × 10000 + GOMAXPROCS × 1000 + pods, in raw.jsonl)"
  else
    WHEN="at the start of each slot (AIBRIX_RF_SAMPLE_JITTER=0)"
  fi
  if [ "$OS" = Linux ]; then
    PINNING="the test on CPUs $TEST_CPUS for every GOMAXPROCS (taskset -c, checked in the test); the fake engine and this runner on CPUs $ENGINE_CPUS; no CPU quota (the shipped gateway's cgroup limit of 1 CPU is not emulated)"
  else
    PINNING="none (macOS cannot pin)"
  fi
  {
    echo "measurement: M2 of a pull request, docs/design.md 5.24 R4-H and 5.17"
    echo "aibrix base: ${commit_list[0]}, $SOURCE"
    echo "aibrix variant: ${commit_list[1]}, $VSOURCE"
    echo "aibrix head: ${commit_list[2]}, $VSOURCE"
    echo "added: pkg/cache/zz_rf_scrape_loop_test.go (sha256 $(sha256 "$HERE/loop_test.go")), rf-fake-engine/main.go (sha256 $(sha256 "$HERE/fakeengine/main.go")), rf-fake-engine/main_test.go (sha256 $(sha256 "$HERE/fakeengine/main_test.go"))"
    echo "harness: $HARNESS_COMMIT"
    echo "payload: $PAYLOAD_NAME, $(wc -c < "$PAYLOAD_FILE" | tr -d ' ') bytes, $(wc -l < "$PAYLOAD_FILE" | tr -d ' ') lines, sha256 $PAYLOAD_SHA"
    echo "frames: $M2_FRAMES_NAME, $(wc -c < "$M2_FRAMES" | tr -d ' ') bytes (xz, sha256 $(sha256 "$M2_FRAMES")), $FRAMES_LINES lines decompressed (sha256 $(sha256 "$FRAMES_FILE"))"
    echo "workloads: idle: the payload on every request of every port; replay: the frames in real time, pod i at time t after the engine's start gets frame (floor(t / 50 ms) + (i × 743) mod $FRAMES_LINES) mod $FRAMES_LINES; completing: each pod's requests get the payload and the payload with every value of the families of the pull request's request_end pattern grown by 1, in turn, the families changed: $CHANGED"
    echo "go: $GO_VERSION; GOTOOLCHAIN=$GOTOOLCHAIN, GOFLAGS=${GOFLAGS:-}, CGO_ENABLED=$(go env CGO_ENABLED), -trimpath${LDFLAGS:+, -ldflags=$LDFLAGS}"
    for i in 0 1 2; do
      echo "binary ${ROLE_LIST[$i]}: ${commit_list[$i]:0:8} go1.22.6, sha256 $(sha256 "$(bin_of "${commit_list[$i]}")")"
    done
    echo "fake engine: go1.22.6, sha256 $(sha256 "$W/bin/fake-engine")"
    if [ -n "$MACHINE_FILE" ]; then cat "$MACHINE_FILE"; else echo "machine: (smoke; not recorded)"; fi
    echo "unset variables: ${UNSET_NAMES:-none}"
    [ "$SMOKE" != 1 ] || echo "smoke: yes, not a result"
    echo "served: the workload's bodies as one engine's /metrics on $MAXPODS ports, one per pod; never compressed, although the gateway's client asks for gzip; no delay; the engine started anew for each round, interval and workload"
    echo "engine encoding: $ENCODING (M2_ENGINE_ENCODING; amendment E5: quoted numbers use plain)"
    echo "pinning: $PINNING"
    echo "settings: intervals $INTERVALS ms (AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS, asserted by the test), 10 workers, queue 100, fetch timeout 5 s (asserted by the test); pods $PODS; GOMAXPROCS $PROCS; $WARMUP_TEXT; window $WINDOW; rounds $ROUNDS; order: rounds outermost, then interval, then workload, then pods, then the commits, base variant head in odd rounds and head variant base in even ones"
    echo "sampling: every pod's KV-cache usage record (vllm:kv_cache_usage_perc, read under the payload's model name; written with the scrape's time on every successful scrape), once in each 100 ms slot of the window, $WHEN; age at the time of the read; nearest-rank percentiles"
    echo "cpu: getrusage(RUSAGE_SELF) of the test process, user + system, over the window; includes the workers, the scheduler, the HTTP client, GC, the sampler and the window's count reads; excludes the fake engine"
    echo "scrapes: completed = responses the fake engine finished writing - the increase of the gateway's aibrix_pod_metrics_fetch_failures_total; a second over count_window_s, the time between the engine's two count reads, which encloses the CPU window"
    echo "engine cpu: getrusage of the fake engine's process over the window; recorded, no threshold"
    echo "other load: /proc/stat busy (user+nice+system+irq+softirq) and steal ticks of the test's CPUs over the window, all processes; recorded, no threshold"
    echo "clock ticks: $(getconf CLK_TCK) a second (getconf CLK_TCK)"
    echo "allocations: runtime.MemStats TotalAlloc and Mallocs of the test process over the window, read just outside the CPU readings; for a scrape: the window's bytes, objects and CPU a second over the completed scrapes a second (each over its own window); they include the sampler and each tick's work, as the CPU does"
    echo "heap: after the window's last reading, runtime.GC() then runtime.MemStats HeapAlloc and HeapInuse; outside the CPU window; the refresh loop still runs, so it includes what the workers allocated since the collection began"
  } > "$META"
  [ -z "$LSCPU_FILE" ] || cp "$LSCPU_FILE" "$OUT/lscpu.txt"

  # --- idle: wait up to IDLE_MAX_S, then go on either way and record which
  if [ "$SMOKE" = 1 ]; then
    echo "idle: not waited for (smoke)" >> "$META"
  else
    echo "== $(date -u +%H:%M:%SZ) waiting up to ${IDLE_MAX_S}s for an idle machine" >&2
    rc=0
    rf_wait_idle "$IDLE_MAX_S" > "$W/idle.log" 2>&1 || rc=$?
    case "$rc" in
      0) echo "idle: ok" >> "$META" ;;
      1) echo "idle: not reached ($(rf_state || echo 'state unreadable'))" >> "$META" ;;
      *) cat "$W/idle.log" >&2
         echo "idle: not reached (the state could not be read; rf_wait_idle exit $rc)" >> "$META" ;;
    esac
  fi

  # --- the cases: rounds, intervals, workloads, pods, commits
  : > "$OUT/raw.jsonl"
  first=1
  for r in $(seq 1 "$ROUNDS"); do
    # The commits' order: base variant head in odd rounds, turned round in even ones.
    if [ $((r % 2)) = 1 ]; then order="0 1 2"; else order="2 1 0"; fi
    for iv in $INTERVALS; do
      for wl in $WORKLOADS; do
        echo "== $(date -u +%H:%M:%SZ) fake engine, $MAXPODS ports, $wl" >&2
        start_engine "$wl" "$MAXPODS"
        for n in $PODS; do
          for i in $order; do
            c="${commit_list[$i]}"; role="${ROLE_LIST[$i]}"
            what="round $r, interval $iv ms, $wl, $n pods, $role ${c:0:8}"
            echo "round $r interval $iv workload $wl pods $n $role: $(rf_state || echo 'state unreadable')" >> "$META"
            echo "== $(date -u +%H:%M:%SZ) round $r of $ROUNDS, interval $iv ms, $wl, $n pods, $role ${c:0:8}, warm-up $(warmup_of "$iv" "$n")" >&2
            log="$W/case.err"
            [ "$first" != 1 ] || log="$OUT/startup-log.txt"
            first=0
            if ! (cd "$(src_of "$c")/pkg/cache" && env GOMAXPROCS="$PROCS" AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS="$iv" \
                  AIBRIX_RF_EXPECT_INTERVAL_MS="$iv" \
                  AIBRIX_RF_SCRAPE_LOOP=1 AIBRIX_RF_ROUND="$r" AIBRIX_RF_PODS="$n" \
                  AIBRIX_RF_ENGINE_BASE_PORT="$BASE_PORT" AIBRIX_RF_ENGINE_CONTROL="127.0.0.1:$CONTROL_PORT" \
                  AIBRIX_RF_WARMUP="$(warmup_of "$iv" "$n")" AIBRIX_RF_WINDOW="$WINDOW" \
                  AIBRIX_RF_SAMPLE_JITTER="$SAMPLE_JITTER" AIBRIX_RF_SAMPLE_SEED=$(( r * 10000 + PROCS * 1000 + n )) \
                  AIBRIX_RF_EXPECT_GOMAXPROCS="$PROCS" AIBRIX_RF_EXPECT_CPUS="$EXPECT_CPUS" \
                  AIBRIX_RF_EXPECT_ENCODING="$ENCODING" \
                  AIBRIX_RF_WORKLOAD="$wl" AIBRIX_RF_ROLE="$role" AIBRIX_RF_COMMIT="$c" \
                  $PIN_TEST "$(bin_of "$c")" -test.run '^TestRFScrapeLoop$' -test.v -test.count 1 -test.timeout 3m) \
                  > "$W/case.out" 2> "$log"; then
              tail -n 30 "$W/case.out" >&2; tail -n 10 "$log" >&2; stop 1 "$what failed"
            fi
            [ "$(grep -c '^RF_SCRAPE_LOOP ' "$W/case.out" || true)" = 1 ] \
              && [ "$(grep -c '^RF_AGES ' "$W/case.out" || true)" = 1 ] \
              || { tail -n 30 "$W/case.out" >&2; stop 1 "$what: expected one result line and one RF_AGES line"; }
            # The line is the case's: its interval, and its role, commit and
            # workload, which rfPRResult writes one after another.
            line="$(sed -n 's/^RF_SCRAPE_LOOP //p' "$W/case.out")"
            case "$line" in
              *"\"interval_ms\":$iv,"*"\"role\":\"$role\",\"commit\":\"$c\",\"workload\":\"$wl\","*) ;;
              *) stop 1 "$what: the result line names another interval, role, commit or workload" ;;
            esac
            # The ages and the number of reads behind them, into the run's log.
            sed -n 's/^RF_AGES /== /p' "$W/case.out" >&2
            kill -0 "$ENGINE_PID" 2>/dev/null || stop 1 "the fake engine is gone"
            echo "$line" >> "$OUT/raw.jsonl"
            echo "== $(date -u +%H:%M:%SZ) $what: its result line" >&2
          done
        done
        stop_engine
      done
    done
  done

  cases=$(( ROUNDS * $(echo "$INTERVALS" | wc -w) * $(echo "$WORKLOADS" | wc -w) * $(echo "$PODS" | wc -w) * 3 ))
  [ "$(wc -l < "$OUT/raw.jsonl" | tr -d ' ')" = "$cases" ] || stop 1 "raw.jsonl does not hold $cases lines"
  echo "done: $(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$META"

  if [ "$SMOKE" = 1 ]; then
    echo "smoke output (not a result):" >&2
    cat "$OUT/raw.jsonl" >&2
  fi
  exit 0
fi

# --- export -----------------------------------------------------------------
echo "== $(date -u +%H:%M:%SZ) export ${C:0:8}" >&2
[ "$(git -C "$AIBRIX" rev-parse -q --verify "$C^{commit}" || true)" = "$C" ] || stop 2 "AIBRIX lacks $C"
SRC="$W/src/$MODULE"
mkdir -p "$SRC"
git -C "$AIBRIX" archive "$C" | tar -x -C "$SRC"
# The two functions the test relies on; a later commit could rename them.
grep -q '^func initMetricsCache(' "$SRC/pkg/cache/cache_init.go" || stop 2 "no initMetricsCache in $C"
grep -q '^func newReadyMetricsPod(' "$SRC/pkg/cache/cache_metrics_test.go" || stop 2 "no newReadyMetricsPod in $C"
[ ! -e "$SRC/pkg/cache/zz_rf_scrape_loop_test.go" ] && [ ! -e "$SRC/rf-fake-engine" ] || stop 2 "the export already has the added files"
cp "$HERE/loop_test.go" "$SRC/pkg/cache/zz_rf_scrape_loop_test.go"
mkdir "$SRC/rf-fake-engine"
cp "$HERE/fakeengine/main.go" "$HERE/fakeengine/main_test.go" "$SRC/rf-fake-engine/"

if [ -z "$PAYLOAD" ]; then
  PAYLOAD_FILE="$SRC/pkg/metrics/testdata/vllm_metrics.txt"
  PAYLOAD_LABEL="upstream sample pkg/metrics/testdata/vllm_metrics.txt"
else
  PAYLOAD_FILE="$PAYLOAD"
  PAYLOAD_LABEL="$PAYLOAD_NAME"
fi
[ -s "$PAYLOAD_FILE" ] || stop 2 "the payload is missing or empty"
PAYLOAD_SHA="$(sha256 "$PAYLOAD_FILE")"

# --- build and pre-checks ----------------------------------------------------
echo "== $(date -u +%H:%M:%SZ) build" >&2
LDFLAGS=""
# go1.22.6's own linker writes no LC_UUID load command, and dyld on macOS
# refuses such binaries; Apple's linker (external linking) writes one.
[ "$OS" != Darwin ] || LDFLAGS=-linkmode=external
build() {  # $1: log name; the rest: the go command's arguments
  local log="$W/$1.log"; shift
  if ! (cd "$SRC" && go "$@") > "$log" 2>&1; then
    tail -n 30 "$log" >&2; stop 1 "failed: go $1"
  fi
}
build build-test test -c -trimpath ${LDFLAGS:+-ldflags=$LDFLAGS} -o "$W/bin/cache.test" ./pkg/cache/
build build-engine build -trimpath ${LDFLAGS:+-ldflags=$LDFLAGS} -o "$W/bin/fake-engine" ./rf-fake-engine/
for bin in cache.test fake-engine; do
  case "$(go version "$W/bin/$bin")" in *": go1.22.6") ;; *) stop 2 "$bin was not built by go1.22.6" ;; esac
done
build test-engine test -count=1 ${LDFLAGS:+-ldflags=$LDFLAGS} ./rf-fake-engine/
if ! (cd "$SRC/pkg/cache" && "$W/bin/cache.test" -test.run '^TestRFScrapeLoopHelpers$' -test.count 1) > "$W/helpers.log" 2>&1; then
  tail -n 30 "$W/helpers.log" >&2; stop 1 "TestRFScrapeLoopHelpers failed"
fi

# The machine's identity strings must not be in what is measured or kept.
if [ -n "$IDENTITY_CHECK" ]; then
  files=("$W/bin/cache.test" "$W/bin/fake-engine" "$PAYLOAD_FILE")
  [ -z "$MACHINE_FILE" ] || files+=("$MACHINE_FILE")
  [ -z "$LSCPU_FILE" ] || files+=("$LSCPU_FILE")
  bash "$IDENTITY_CHECK" --identity-check "${files[@]}" || exit 2
fi

# --- pinning and the fake engine ----------------------------------------------
# After the build, so the build used all four CPUs. From here this script, and
# everything it starts without its own pinning, stays off the test's CPUs.
PIN_ENGINE=""; PIN_TEST=""; EXPECT_CPUS=""
if [ "$OS" = Linux ]; then
  taskset -pc "$ENGINE_CPUS" $$ > /dev/null
  PIN_ENGINE="taskset -c $ENGINE_CPUS"
  PIN_TEST="taskset -c $TEST_CPUS"
  EXPECT_CPUS="$TEST_CPUS"
fi

echo "== $(date -u +%H:%M:%SZ) fake engine, $MAXPODS ports" >&2
$PIN_ENGINE "$W/bin/fake-engine" -payload "$PAYLOAD_FILE" -base-port "$BASE_PORT" -ports "$MAXPODS" \
  -control-port "$CONTROL_PORT" -encoding "$ENCODING" > "$W/engine.out" 2> "$OUT/engine-log.txt" &
ENGINE_PID=$!
for _ in $(seq 1 100); do
  grep -q '^ready ' "$W/engine.out" && break
  kill -0 "$ENGINE_PID" 2>/dev/null || break
  sleep 0.1
done
grep -q '^ready ' "$W/engine.out" || { cat "$OUT/engine-log.txt" >&2; stop 1 "the fake engine did not start"; }
# The ready line: ready <ports> <payload bytes> <gzip bytes> <payload sha256> <encoding>
read -r _ ready_ports _ GZIP_BYTES ready_sha ready_encoding < "$W/engine.out"
[ "$ready_ports" = "$MAXPODS" ] && [ "$ready_sha" = "$PAYLOAD_SHA" ] && [ "$ready_encoding" = "$ENCODING" ] \
  || stop 1 "the fake engine serves another payload, port count or encoding"
if [ "$OS" = Linux ]; then
  [ "$(sed -n 's/^Cpus_allowed_list:[[:space:]]*//p' "/proc/$ENGINE_PID/status")" = "$ENGINE_CPUS" ] \
    || stop 1 "the fake engine is not on CPUs $ENGINE_CPUS"
fi

# --- meta.txt ---------------------------------------------------------------
META="$OUT/meta.txt"
if [ "$SMOKE" = 1 ]; then SOURCE="exported from a local clone with git archive (smoke)"
else SOURCE="fetched from $AIBRIX_URL (depth 1), exported with git archive"; fi
if [ "$SAMPLE_JITTER" = 1 ]; then
  WHEN="at a uniform random offset inside the slot (AIBRIX_RF_SAMPLE_JITTER=1; seed per case = round × 10000 + GOMAXPROCS × 1000 + pods, in raw.jsonl)"
else
  WHEN="at the start of each slot (AIBRIX_RF_SAMPLE_JITTER=0)"
fi
if [ "$OS" = Linux ]; then
  PINNING="the test on CPUs $TEST_CPUS for every GOMAXPROCS (taskset -c, checked in the test); the fake engine and this runner on CPUs $ENGINE_CPUS; no CPU quota (the shipped gateway's cgroup limit of 1 CPU is not emulated)"
else
  PINNING="none (macOS cannot pin)"
fi
{
  echo "measurement: M2, docs/design.md 5.17"
  echo "aibrix: $C, $SOURCE; added pkg/cache/zz_rf_scrape_loop_test.go (sha256 $(sha256 "$HERE/loop_test.go")), rf-fake-engine/main.go (sha256 $(sha256 "$HERE/fakeengine/main.go")), rf-fake-engine/main_test.go (sha256 $(sha256 "$HERE/fakeengine/main_test.go"))"
  echo "harness: $HARNESS_COMMIT"
  echo "payload: $PAYLOAD_LABEL, $(wc -c < "$PAYLOAD_FILE" | tr -d ' ') bytes, $(wc -l < "$PAYLOAD_FILE" | tr -d ' ') lines, sha256 $PAYLOAD_SHA"
  echo "go: $GO_VERSION; GOTOOLCHAIN=$GOTOOLCHAIN, GOFLAGS=${GOFLAGS:-}, CGO_ENABLED=$(go env CGO_ENABLED), -trimpath${LDFLAGS:+, -ldflags=$LDFLAGS}"
  echo "binary: ${C:0:8} go1.22.6, sha256 $(sha256 "$W/bin/cache.test"); fake engine go1.22.6, sha256 $(sha256 "$W/bin/fake-engine")"
  if [ -n "$MACHINE_FILE" ]; then cat "$MACHINE_FILE"; else echo "machine: (smoke; not recorded)"; fi
  echo "unset variables: ${UNSET_NAMES:-none}"
  [ "$SMOKE" != 1 ] || echo "smoke: yes, not a result"
  if [ "$ENCODING" = gzip ]; then
    echo "served: the payload as one engine's /metrics on $MAXPODS ports, one per pod; gzip ($GZIP_BYTES bytes, compressed once at start) to clients that ask for it, as the gateway's client does; no delay"
  else
    echo "served: the payload as one engine's /metrics on $MAXPODS ports, one per pod; never compressed, although the gateway's client asks for gzip; no delay"
  fi
  echo "engine encoding: $ENCODING (M2_ENGINE_ENCODING; amendment E5: quoted numbers use plain)"
  echo "pinning: $PINNING"
  echo "settings: interval 50 ms (AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS=50), 10 workers, queue 100, fetch timeout 5 s (asserted by the test); pods $PODS; GOMAXPROCS $PROCS; warm-up $WARMUP; window $WINDOW; rounds $ROUNDS; order: rounds outermost, then GOMAXPROCS, then pods"
  echo "sampling: every pod's KV-cache usage record (vllm:kv_cache_usage_perc, read under the payload's model name; written with the scrape's time on every successful scrape), once in each 100 ms slot of the window, $WHEN; age at the time of the read; nearest-rank percentiles"
  echo "cpu: getrusage(RUSAGE_SELF) of the test process, user + system, over the window; includes the workers, the scheduler, the HTTP client, GC, the sampler and the window's count reads; excludes the fake engine"
  echo "scrapes: completed = responses the fake engine finished writing - the increase of the gateway's aibrix_pod_metrics_fetch_failures_total; a second over count_window_s, the time between the engine's two count reads, which encloses the CPU window"
  echo "engine cpu: getrusage of the fake engine's process over the window; recorded, no threshold"
  echo "other load: /proc/stat busy (user+nice+system+irq+softirq) and steal ticks of the test's CPUs over the window, all processes; recorded, no threshold"
  echo "clock ticks: $(getconf CLK_TCK) a second (getconf CLK_TCK)"
} > "$META"
[ -z "$LSCPU_FILE" ] || cp "$LSCPU_FILE" "$OUT/lscpu.txt"

# --- idle: wait up to IDLE_MAX_S, then go on either way and record which -------
if [ "$SMOKE" = 1 ]; then
  echo "idle: not waited for (smoke)" >> "$META"
else
  echo "== $(date -u +%H:%M:%SZ) waiting up to ${IDLE_MAX_S}s for an idle machine" >&2
  # rf_wait_idle returns 0 when idle, 1 when not idle in time, and 2 when the
  # state cannot be read (bench/vm/common.sh). None of them stops the run: the
  # line records which it was, worded as in the M1 runner.
  rc=0
  rf_wait_idle "$IDLE_MAX_S" > "$W/idle.log" 2>&1 || rc=$?
  case "$rc" in
    0) echo "idle: ok" >> "$META" ;;
    1) echo "idle: not reached ($(rf_state || echo 'state unreadable'))" >> "$META" ;;
    *) cat "$W/idle.log" >&2
       echo "idle: not reached (the state could not be read; rf_wait_idle exit $rc)" >> "$META" ;;
  esac
fi

# --- the cases ---------------------------------------------------------------
# The test reads its payload from the fake engine, and klog writes to stderr;
# the first case's stderr is kept as the record of the settings the run used.
first=1
for r in $(seq 1 "$ROUNDS"); do
  for p in $PROCS; do
    for n in $PODS; do
      echo "round $r gomaxprocs $p pods $n: $(rf_state || echo 'state unreadable')" >> "$META"
      echo "== $(date -u +%H:%M:%SZ) round $r of $ROUNDS, GOMAXPROCS $p, $n pods" >&2
      log="$W/case.err"
      [ "$first" != 1 ] || log="$OUT/startup-log.txt"
      first=0
      if ! (cd "$SRC/pkg/cache" && env GOMAXPROCS="$p" AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS=50 \
            AIBRIX_RF_SCRAPE_LOOP=1 AIBRIX_RF_ROUND="$r" AIBRIX_RF_PODS="$n" \
            AIBRIX_RF_ENGINE_BASE_PORT="$BASE_PORT" AIBRIX_RF_ENGINE_CONTROL="127.0.0.1:$CONTROL_PORT" \
            AIBRIX_RF_WARMUP="$WARMUP" AIBRIX_RF_WINDOW="$WINDOW" \
            AIBRIX_RF_SAMPLE_JITTER="$SAMPLE_JITTER" AIBRIX_RF_SAMPLE_SEED=$(( r * 10000 + p * 1000 + n )) \
            AIBRIX_RF_EXPECT_GOMAXPROCS="$p" AIBRIX_RF_EXPECT_CPUS="$EXPECT_CPUS" \
            AIBRIX_RF_EXPECT_ENCODING="$ENCODING" \
            $PIN_TEST "$W/bin/cache.test" -test.run '^TestRFScrapeLoop$' -test.v -test.count 1 -test.timeout 2m) \
            > "$W/case.out" 2> "$log"; then
        tail -n 30 "$W/case.out" >&2; tail -n 10 "$log" >&2; stop 1 "round $r, GOMAXPROCS $p, $n pods failed"
      fi
      [ "$(grep -c '^RF_SCRAPE_LOOP ' "$W/case.out" || true)" = 1 ] \
        && [ "$(grep -c '^RF_AGES ' "$W/case.out" || true)" = 1 ] \
        || { tail -n 30 "$W/case.out" >&2; stop 1 "round $r, GOMAXPROCS $p, $n pods: expected one result line and one RF_AGES line"; }
      # The ages and the number of reads behind them, into the run's log.
      sed -n 's/^RF_AGES /== /p' "$W/case.out" >&2
      kill -0 "$ENGINE_PID" 2>/dev/null || stop 1 "the fake engine is gone"
      sed -n 's/^RF_SCRAPE_LOOP //p' "$W/case.out" >> "$OUT/raw.jsonl"
    done
  done
done

cases=$(( ROUNDS * $(echo "$PROCS" | wc -w) * $(echo "$PODS" | wc -w) ))
[ "$(wc -l < "$OUT/raw.jsonl" | tr -d ' ')" = "$cases" ] || stop 1 "raw.jsonl does not hold $cases lines"
echo "done: $(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$META"

kill "$ENGINE_PID"
wait "$ENGINE_PID" || true
ENGINE_PID=""

if [ "$SMOKE" = 1 ]; then
  echo "smoke output (not a result):" >&2
  cat "$OUT/raw.jsonl" >&2
fi
