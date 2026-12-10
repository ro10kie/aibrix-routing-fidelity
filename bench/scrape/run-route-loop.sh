#!/usr/bin/env bash
# M3 of docs/design.md, section 5.18: routing latency while the metric loop
# runs, on the rented linux/amd64 machine.
#
# - Run by bench/vm/bootstrap.sh m3, which has already checked the machine
#   (x86_64, 4 CPUs, 1 thread per core), installed go1.22.6 and redis-server
#   and fetched the AIBrix commit. A smoke (SMOKE=1) runs in a laptop
#   container only (Linux on any architecture, CPUs 0-3 online), and nothing
#   from it is a result.
# - Exports the commit with `git archive` under its module path, and copies in
#   bench/scrape/routeloop_test.go (as pkg/plugins/gateway/zz_rf_route_loop_test.go),
#   the sender (bench/scrape/routesender, as rf-route-sender/) and the fake
#   engine (bench/scrape/routeengine, as rf-route-engine/). AIBrix's own code
#   is not changed.
# - Builds the gateway test binary, the sender and the engine with go1.22.6
#   and -trimpath, then runs the sender's and the engine's unit tests and
#   TestRFRouteLoopHelpers.
# - Layout (S3-G (b), S3-H (a)): each test process runs on CPUs 1-3 (taskset)
#   inside a transient scope rf-m3-<window> with CPUQuota=100% or 200% and
#   CPUQuotaPeriodSec=100ms, as the user; this runner, the sender (at
#   SCHED_FIFO 50), the fake engine and Redis run on CPU 0.
# - Session order (5.18, "How it runs"): the probes V1, V2, V4, V5; the
#   self-check's short round (4 pods, 1 CPU, 5 s); the trap's clean-up once;
#   an idle wait of up to 10 minutes; P1's gate round; the main rounds; P1's
#   rounds 2-5; one re-run of each voided cell-round. The order of the three
#   windows of a cell-round comes from bench/scrape/route-order.txt.
# - One window (5.18, "A window"): warm-up [t0, t0+5 s] (off and p1 arms: the
#   engine closes the window's ports at t0+5 s); guard reads at t0+7.05 s and
#   t0+(7.2+C+0.05) s; counted interval [t0+7.2, t0+7.2+C) s; drain, then
#   sync. In the warm-up, after the K1 checks, one more sync writes the
#   window's start-up journal entries to disk. From the first guard read
#   (t0+7.05 s) until the drain this runner writes only to tmpfs and forks
#   only sleep and redis-cli.
# - Takes about 75 windows × 52 s ≈ 65 minutes, plus the build, the
#   self-check, the idle wait and the re-runs.
# - Writes into OUT ($OUT_PARENT/m3-<commit[:8]>): meta.txt, lscpu.txt,
#   order.txt, probes.txt, checks.txt, raw-test.jsonl, raw-sender.jsonl,
#   raw-runner.jsonl, startup/<window>.txt (the test's stderr through
#   RF_SETUP), startup/<window>.tail.txt (its last 200 lines; stopped or voided
#   windows only), stamps/<window>.csv.gz, engine-log.txt, redis.txt,
#   runner-log.txt. The table is made on the laptop:
#   uv run python -m harness.routeloop table <OUT>.
#
# Env (set by bench/vm/bootstrap.sh when it runs a measurement):
#   AIBRIX         a git directory holding the commit (bare on the machine)
#   COMMITS        one full commit hash; outside a smoke it must be main 20865462
#   OUT_PARENT     where OUT is made; OUT must not exist yet
#   WORK           scratch space; this script uses WORK/m3 and leaves it there
#   HARNESS_COMMIT the repository commit the bundle was made from
#   MACHINE_FILE, LSCPU_FILE  the machine's description (not used in a smoke)
#   RF_COMMON      bench/vm/common.sh, for rf_state and rf_wait_idle (a smoke defaults to it)
#   IDENTITY_CHECK bench/vm/bootstrap.sh, called with --identity-check after the build (not used in a smoke)
#   SMOKE          1 allows any Linux architecture and any commit, and these
#                  overrides only: CELLS ("1:4 2:8", <cpus>:<pods> separated by
#                  spaces, at most 4), ROUNDS (1), P1_ROUNDS (1), COUNT_S (5).
#                  The rate per pod, the timeline, the quotas, the CPU layout,
#                  FIFO 50, Redis, the settings, the thresholds and the
#                  self-check are those of the run.
# There is no payload variable: M3 serves upstream's sample from the export.
#
# Exit codes: 0 done; 1 a stop (K1-K8, a self-check failure after the probes,
# a harness failure); 2 a precondition or input check (C1-C7, V1, V2, V4).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MAIN=20865462417ca930ba112fea19ce46ed590b743e
AIBRIX_URL=https://github.com/vllm-project/aibrix.git
TOOLCHAIN=go1.22.6
MODULE=github.com/vllm-project/aibrix
LISTEN=127.0.0.1:17990
BASE_PORT=18000      # pod i on 18000+i, below Linux's ephemeral range (32768-60999)
ENGINE_PORTS=64
CONTROL_PORT=17999
CONTROL="127.0.0.1:$CONTROL_PORT"
REDIS_PORT=6379
TEST_CPUS=1-3
SIDE_CPU=0           # this runner, the sender, the engine and Redis
SHM=/dev/shm/rf-m3   # tmpfs; made here, removed by the trap
IDLE_MAX_S=600
RATE_PER_POD=16      # decisions a second per pod (S3-D (a)); no-ops at half that
COUNT_S_RUN=40       # the counted interval of a main or P1 window, in seconds
COUNT_S_SELFCHECK=5
ORDER_SEED=20261209
QUOTA_PERIOD=100000  # CPUQuotaPeriodSec=100ms, in µs as cpu.max writes it

# The gateway settings of every arm (gateway-plugin.yaml:99-120 and 5.18,
# I3 of the code design). Nothing else is passed: the test runs under env -i.
GATEWAY_ENV=(
  REDIS_HOST=127.0.0.1
  REDIS_PORT=6379
  AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS=50
  AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE=character
  AIBRIX_PREFIX_CACHE_BLOCK_SIZE=128
  AIBRIX_LOAD_BALANCE_IMBALANCE_MIN_GAP=16
  AIBRIX_PREFIX_CACHE_STANDARD_DEVIATION_FACTOR=2
  AIBRIX_PREFILL_REQUEST_TIMEOUT=60
  AIBRIX_STATESYNC_ENABLED=false
  AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED=false
  AIBRIX_PREFIX_CACHE_USE_REMOTE_TOKENIZER=false
  AIBRIX_LOAD_BALANCE_CAPACITY_WARMUP=0
)
# What the off and p1 arms add (S3-I (b)): warm-up records stay fresh.
OFF_ENV=(AIBRIX_ROUTING_METRIC_STALE_THRESHOLD_MS=600000)

# K1's start-up texts (I8 of the code design), in order. The first is
# automaxprocs's, matched after its 20-character log date; the others are
# klog's, matched after the klog header (up to and including the first "] ").
# The second depends on the arm.
K1_MAXPROCS_FMT='maxprocs: Updating GOMAXPROCS=%s: determined from CPU quota'
K1_FRESH_ON='KV routing freshness threshold=5.05s source=default refresh=50ms fetch_timeout=5s'
K1_FRESH_OFF='KV routing freshness threshold=10m0s source=env refresh=50ms fetch_timeout=5s'
K1_KLOG_TEXTS=(
  'set AIBRIX_POD_METRICS_WORKER_COUNT: 10, using default value'
  'set AIBRIX_POD_METRICS_JOB_QUEUE_SIZE: 100, using default value'
  'set AIBRIX_LOAD_BALANCE_CAPACITY_WARMUP: 0, load-balance capacity warm-up disabled'
  'Connected to Redis: PONG'
  'Initializing running-requests liveness heartbeat'
  '"pod blacklist disabled; set AIBRIX_POD_BLACKLIST_ENABLED=true to enable" env="AIBRIX_POD_BLACKLIST_ENABLED"'
)
# The keys of the test's RF_SETUP line, in order (I8).
SETUP_KEYS=(window case round cpus pods arm position seed hello_seed count_s cgroup cpu_max cpu_max_burst
  gomaxprocs num_cpu cpus_allowed uid euid aibrix_env strategy stale_threshold_ms payload_sha256
  payload_encoding payload_model prompt_pool_sha256 prompts redis blacklist_enabled klog
  stderr_path clock_pair_gap_ns go listen)
# The keys of RF_PROBE and RF_SPIN, in order (I8).
PROBE_KEYS=(cgroup cpu_max cpu_max_burst gomaxprocs num_cpu cpus_allowed uid euid)
SPIN_KEYS=(seconds cores nr_periods nr_throttled throttled_usec run_delay_ns)
# The window checks, in the order of checks.txt (I10); K8 is P1's gate.
K_NAMES=(K1 K2 K3 K4 K5 K6 K7 K9 K10 K11 K12)
# raw-runner.jsonl: one object per window, keys in this order (I10); equal to
# harness.routeloop.RUNNER_FIELDS.
RUNNER_FIELDS=(window arm t0_real_ns k1_done_rel_ns
  a_start_rel_ns a_end_rel_ns b_start_rel_ns b_end_rel_ns
  band_a_ok band_b_ok
  mem_a_rel_ns dirty_kb_a writeback_kb_a
  mem_b_rel_ns dirty_kb_b writeback_kb_b
  scope_usage_usec scope_nr_periods scope_nr_throttled scope_throttled_usec
  test_run_delay_ns clk_tck
  cpu0_busy_ticks cpu0_total_ticks cpu123_busy_ticks cpu123_steal_ticks
  redis_cpu_user_s redis_cpu_sys_s redis_commands redis_run_delay_ns
  closed_at_rel_ns prefix_cache_route_lines other_stderr_lines sync_ns warmup_sync_ns)

# State, set as the run goes.
OUT=""; W=""; SRC=""; PKG_DIR=""
OUT_MADE=0; SHM_MADE=0
ENGINE_PID=""; REDIS_PID=""; SENDER_PID=""; TEST_JOB=""
UID_N=""; GID_N=""
PAYLOAD_FILE=""; PAYLOAD_SHA=""; POOL_SHA=""; POOL_SEED=""
AIBRIX_ENV_ON=""; AIBRIX_ENV_OFF=""
LAST_SYNC_NS=0
RERUNS=()

# --- small helpers (no fork; also sourced by tests/test_scrape_vm.py) ---------

stop() {  # stop <exit code> <reason>
  # Into the progress log too, so that runner-log.txt holds the reason after
  # the lines before it (the trap flushes it).
  [ "$SHM_MADE" != 1 ] || say "stop: $2"
  echo "run-route-loop: stop: $2" >&2
  exit "$1"
}

# say <text>: one progress line. Once the tmpfs directory exists it goes to
# $SHM/runner.log only, which flush_log copies to runner-log.txt and stderr
# in each drain; before that, to stderr.
say() {
  if [ "$SHM_MADE" = 1 ]; then
    printf '== %s\n' "$1" >> "$SHM/runner.log"
  else
    printf '== %s\n' "$1" >&2
  fi
}

# K6 (stop): CPU 0 busy more than 0.8 of a core, in /proc/stat ticks between
# blocks A and B. Returns 0 if the window stops.
k6_stops() {  # k6_stops <cpu0 busy ticks> <cpu0 total ticks>
  [ $((10 * $1)) -gt $((8 * $2)) ]
}

# The cross-window K12 (void the cell-round): the on window's sender lag p99
# more than 20 µs above the larger of its two off windows'. Returns 0 if void.
k12x_voids() {  # k12x_voids <on lag p99 ns> <off1> <off2>
  local hi="$2"
  [ "$3" -le "$hi" ] || hi="$3"
  [ $(($1 - hi)) -gt 20000 ]
}

# P1's gate (5.5 step 4 of the code design): 2·p1 − off1 − off2 ≥ 4000000,
# that is d_1 = p1 − (off1 + off2)/2 ≥ 2 ms, on decision p99 in ns. The gate
# line's d1_ns is this integer, twice d_1, so that nothing is rounded
# (harness/routeloop.py recomputes the same).
gate_2d1() {  # gate_2d1 <p1 dec p99> <off1> <off2>
  echo $((2 * $1 - $2 - $3))
}
gate_passes() {  # gate_passes <p1 dec p99> <off1> <off2>
  [ "$(gate_2d1 "$1" "$2" "$3")" -ge 4000000 ]
}

# A guard band flag: the block started at or after lo and ended at or before
# hi (ms after t0). Prints true or false.
band_ok() {  # band_ok <start rel ns> <end rel ns> <lo ms> <hi ms>
  if [ "$1" -ge $(($3 * 1000000)) ] && [ "$2" -le $(($4 * 1000000)) ]; then echo true; else echo false; fi
}

# no_quota <cgroup directory>: C6 for one cgroup. Its cpu.max starts with
# max, or there is no cpu.max: the cpu controller is not enabled there, so no
# quota applies (systemd enables it only for a unit that needs it, such as a
# scope with CPUQuota). A cpu.max that exists but cannot be read fails.
no_quota() {
  local q
  [ -e "$1/cpu.max" ] || return 0
  q="$(cat "$1/cpu.max" 2> /dev/null)" || return 1
  case "$q" in max*) return 0 ;; *) return 1 ;; esac
}

# A decimal with up to 4 places ("1.0123") in ten-thousandths (10123).
ten_thousandths() {
  local i="${1%%.*}" f="0"
  [ "$i" != "$1" ] && f="${1#*.}"
  f="${f}0000"
  echo $((10#$i * 10000 + 10#${f:0:4}))
}

# V4: cores (RF_SPIN's %.4f) within [lo, hi], in ten-thousandths of a core.
cores_within() {  # cores_within <cores> <lo> <hi>
  local c
  c="$(ten_thousandths "$1")"
  [ "$c" -ge "$2" ] && [ "$c" -le "$3" ]
}

# V4: throttled in at least 90 % of periods.
throttled_enough() {  # throttled_enough <nr_periods> <nr_throttled>
  [ "$1" -gt 0 ] && [ $((10 * $2)) -ge $((9 * $1)) ]
}

# Redis INFO's "0.123456" (seconds) as whole µs, and back.
micros_of() {  # micros_of <seconds text> <variable>
  local i="${1%%.*}" f="0"
  [ "$i" != "$1" ] && f="${1#*.}"
  f="${f}000000"
  printf -v "$2" '%d' $((10#$i * 1000000 + 10#${f:0:6}))
}
fmt_micros() {  # fmt_micros <µs>: seconds with 6 places; -1.0 if unknown (negative)
  if [ "$1" -lt 0 ]; then echo "-1.0"; else printf '%d.%06d\n' $(($1 / 1000000)) $(($1 % 1000000)); fi
}

# delta <b> <a>: b − a, or -1 if either is unknown (-1).
delta() {
  if [ "$1" -lt 0 ] || [ "$2" -lt 0 ]; then echo -1; else echo $(($1 - $2)); fi
}

# cpu_list_has <list like 0-3,5> <cpu>
cpu_list_has() {
  local part lo hi
  local IFS=,
  for part in $1; do
    lo="${part%-*}"; hi="${part#*-}"
    [ "$2" -ge "$lo" ] && [ "$2" -le "$hi" ] && return 0
  done
  return 1
}

# The seed of a cell-round (5.18 "For the implementation"; I2).
case_code() {
  case "$1" in main) echo 0 ;; p1) echo 1 ;; selfcheck) echo 2 ;; *) return 1 ;; esac
}
cell_seed() {  # cell_seed <case> <round> <cpus> <pods>
  local code
  code="$(case_code "$1")" || return 1
  echo $((100000 * code + $2 * 10000 + $3 * 1000 + $4))
}

# The arm of window k of a cell-round: on (p1 for case p1) at the cell-round's
# position, else off.
window_arm() {  # window_arm <case> <position> <k>
  if [ "$3" != "$2" ]; then echo off; elif [ "$1" = p1 ]; then echo p1; else echo on; fi
}

# k1_texts <cpus> <arm>: I8's eight start-up texts for this window, one a line.
k1_texts() {
  # shellcheck disable=SC2059  # the format is the constant above
  printf "$K1_MAXPROCS_FMT\n" "$1"
  if [ "$2" = on ]; then echo "$K1_FRESH_ON"; else echo "$K1_FRESH_OFF"; fi
  printf '%s\n' "${K1_KLOG_TEXTS[@]}"
}

# k1_missing <stderr lines through RF_SETUP> <cpus> <arm>: prints each of
# k1_texts that no line before RF_SETUP matches; returns 1 if any is missing.
# automaxprocs's line is matched after its 20-character date
# ("2026/12/09 21:25:48 "), klog's after the header up to and including the
# first "] " ("I1209 21:25:48.740298   87905 metric_record.go:70] ").
k1_missing() {
  local file="$1" line text i n=0 missing=0
  local -a want=() found=()
  while IFS= read -r line; do want+=("$line"); found+=(0); n=$((n + 1)); done <<< "$(k1_texts "$2" "$3")"
  local date_re='^[0-9]{4}/[0-9]{2}/[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} '
  local klog_re='^[IWEF][0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]+ +[0-9]+ [^ ]+\] '
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in "RF_SETUP "*) break ;; esac
    if [[ "$line" =~ $date_re ]]; then
      [ "${line:20}" != "${want[0]}" ] || found[0]=1
    elif [[ "$line" =~ $klog_re ]]; then
      text="${line#*\] }"
      i=1
      while [ "$i" -lt "$n" ]; do
        [ "$text" != "${want[$i]}" ] || found[$i]=1
        i=$((i + 1))
      done
    fi
  done < "$file"
  i=0
  while [ "$i" -lt "$n" ]; do
    if [ "${found[$i]}" = 0 ]; then echo "${want[$i]}"; missing=1; fi
    i=$((i + 1))
  done
  [ "$missing" = 0 ]
}

# parse_kv <prefix> <expected keys...> < "<k=v k=v ...>": sets <prefix>_<key>
# for each pair. Returns 1, printing why, unless the keys are exactly the
# expected ones in that order.
parse_kv() {
  local prefix="$1" text pair k v i=0
  shift
  local -a pairs=()
  IFS= read -r text || true
  read -r -a pairs <<< "$text"
  if [ "${#pairs[@]}" != "$#" ]; then
    echo "${#pairs[@]} fields, expected $#"
    return 1
  fi
  for pair in "${pairs[@]}"; do
    k="${pair%%=*}"; v="${pair#*=}"
    if [ "$k" = "$pair" ] || [ "$k" != "$1" ]; then
      echo "field $((i + 1)) is '$k', expected '$1'"
      return 1
    fi
    printf -v "${prefix}_$k" '%s' "$v"
    shift
    i=$((i + 1))
  done
}

# json_value <json> <key>: the value of a number or boolean field.
json_value() {
  local re="\"$2\":(-?[0-9]+|true|false)"
  [[ "$1" =~ $re ]] || return 1
  echo "${BASH_REMATCH[1]}"
}

# runner_json: raw-runner.jsonl's object from the R_<field> variables, keys
# in RUNNER_FIELDS order. Strings (window, arm) are written quoted.
runner_json() {
  local f v out="{" sep=""
  for f in "${RUNNER_FIELDS[@]}"; do
    v="R_$f"
    case "$f" in window | arm) v="\"${!v}\"" ;; *) v="${!v}" ;; esac
    out="$out$sep\"$f\":$v"
    sep=","
  done
  echo "$out}"
}

# alive <pid>: the process exists and is not a zombie (a child of ours that
# exited stays a zombie until waited for; sudo's process is root's, so kill -0
# cannot tell).
alive() {
  local s
  { read -r s < "/proc/$1/stat"; } 2> /dev/null || return 1
  s="${s##*) }"
  case "${s:0:1}" in Z | X) return 1 ;; esac
}

# now_rel <variable>: ns since t0 on the wall clock (EPOCHREALTIME, µs).
now_rel() {
  local now="${EPOCHREALTIME/./}"
  printf -v "$1" '%d' $((10#$now * 1000 - T0_REAL_NS))
}

# sleep_until <ms after t0>: on the wall clock; forks only sleep.
sleep_until() {
  local now="${EPOCHREALTIME/./}" d
  d=$((T0_REAL_NS / 1000 + $1 * 1000 - 10#$now))
  [ "$d" -gt 0 ] || return 0
  printf -v d '%d.%06d' $((d / 1000000)) $((d % 1000000))
  sleep "$d"
}

sha256() { if command -v sha256sum > /dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }

# --- units, logs, the trap ----------------------------------------------------

# The rf-m3-* units systemd knows of (any state), one name a line.
units_left() {
  systemctl list-units --all --plain --no-legend 'rf-m3-*' 2> /dev/null |
    awk '{ for (i = 1; i <= NF; i++) if ($i ~ /^rf-m3-/) { print $i; break } }'
}

# wait_no_units <seconds>: a scope is collected shortly after its last
# process exits; wait up to this long for none to be left. Returns 1 if some are.
wait_no_units() {
  local i=0 left
  while :; do
    left="$(units_left)" || left="(systemctl failed)"
    [ -n "$left" ] || return 0
    [ "$i" -lt $(($1 * 10)) ] || return 1
    sleep 0.1
    i=$((i + 1))
  done
}

# Stops and resets every rf-m3-* unit.
clean_units() {
  local u
  for u in $(units_left || true); do
    sudo -n systemctl stop "$u" > /dev/null 2>&1 || true
    sudo -n systemctl reset-failed "$u" > /dev/null 2>&1 || true
  done
}

# Copies $SHM/runner.log to runner-log.txt and stderr, then empties it.
flush_log() {
  [ "$SHM_MADE" = 1 ] && [ -s "$SHM/runner.log" ] || return 0
  [ "$OUT_MADE" != 1 ] || cat "$SHM/runner.log" >> "$OUT/runner-log.txt"
  cat "$SHM/runner.log" >&2
  : > "$SHM/runner.log"
}

# keep_stderr_file <file>: the window's start-up lines and its last 200 lines
# into startup/, then the file is removed (a stopped window, from the trap).
keep_stderr_file() {
  local f="$1" id
  id="${f#/dev/shm/rf-m3-}"
  id="${id%.log}"
  if [ "$OUT_MADE" = 1 ]; then
    [ -e "$OUT/startup/$id.txt" ] || sed '/^RF_SETUP /q' "$f" > "$OUT/startup/$id.txt"
    tail -n 200 "$f" > "$OUT/startup/$id.tail.txt"
  fi
  rm -f "$f"
}

# cleanup all|units: the trap's clean-up. "units" (the self-check's call)
# leaves the engine, Redis and the tmpfs directory running.
cleanup() {
  local mode="$1" f left
  if [ -n "$SENDER_PID" ]; then kill "$SENDER_PID" 2> /dev/null || true; wait "$SENDER_PID" 2> /dev/null || true; SENDER_PID=""; fi
  for f in $(units_left || true); do
    case "$f" in *.scope) sudo -n systemctl stop "$f" > /dev/null 2>&1 || true ;; esac
  done
  # The test's job is its sudo, outside the scope. It exits once the scope's
  # process has, but a stopped sudo never does (sudo stops itself when its
  # command is stopped), so the trap waits for it at most 10 s.
  if [ -n "$TEST_JOB" ]; then
    for f in $(seq 1 100); do alive "$TEST_JOB" || break; sleep 0.1; done
    if alive "$TEST_JOB"; then say "clean-up: the test's sudo ($TEST_JOB) is still there after 10 s; not waited for"
    else wait "$TEST_JOB" 2> /dev/null || true; fi
    TEST_JOB=""
  fi
  if [ "$mode" = all ]; then
    if [ -n "$ENGINE_PID" ]; then kill "$ENGINE_PID" 2> /dev/null || true; wait "$ENGINE_PID" 2> /dev/null || true; ENGINE_PID=""; fi
    if [ -n "$REDIS_PID" ]; then
      if [ "$OUT_MADE" = 1 ] && alive "$REDIS_PID"; then
        { echo "== INFO at the end"; redis-cli -p "$REDIS_PORT" INFO 2>&1 | tr -d '\r'; } >> "$OUT/redis.txt" || true
      fi
      kill "$REDIS_PID" 2> /dev/null || true; wait "$REDIS_PID" 2> /dev/null || true; REDIS_PID=""
    fi
  fi
  for f in /dev/shm/rf-m3-*.log; do
    [ -e "$f" ] || continue
    keep_stderr_file "$f"
  done
  if [ "$mode" = all ] && [ "$SHM_MADE" = 1 ] && [ "$OUT_MADE" = 1 ]; then
    [ ! -s "$SHM/engine.log" ] || cp "$SHM/engine.log" "$OUT/engine-log.txt"
    [ -e "$OUT/engine-log.txt" ] || : > "$OUT/engine-log.txt"
    if [ -e "$SHM/redis.log" ]; then { echo "== redis-server's log"; cat "$SHM/redis.log"; } >> "$OUT/redis.txt"; fi
  fi
  clean_units
  left="$(units_left || echo '(systemctl failed)')"
  if [ -z "$left" ]; then say "clean-up: no rf-m3-* unit left (C4 holds)"; else say "clean-up: units left: $(echo $left)"; fi
  if [ "$mode" = all ]; then
    flush_log
    [ "$SHM_MADE" != 1 ] || rm -rf "$SHM"
    SHM_MADE=0
  fi
}

on_exit() {
  local rc="$1"
  trap '' TERM INT  # a second TERM or INT must not cut the clean-up short
  set +e
  trap - EXIT
  cleanup all
  exit "$rc"
}

# --- inputs -------------------------------------------------------------------

# The plan: one entry per cell-round, "<case> <round> <cpus> <pods> <position> <count_s>".
PLAN=()

# check_inputs: everything that needs no machine state. Sets SMOKE, C, the
# smoke overrides, ORDER_LINES. Exits 2 before anything is made.
check_inputs() {
  SMOKE="${SMOKE:-0}"
  case "$SMOKE" in 0 | 1) ;; *) stop 2 "SMOKE must be 0 or 1" ;; esac
  for v in AIBRIX COMMITS OUT_PARENT WORK HARNESS_COMMIT RF_COMMON; do
    if [ "$v" = RF_COMMON ] && [ "$SMOKE" = 1 ]; then continue; fi
    [ -n "${!v:-}" ] || stop 2 "$v is not set"
  done
  if [ "$SMOKE" = 1 ]; then
    RF_COMMON="${RF_COMMON:-$HERE/../vm/common.sh}"
    # Not used in a smoke (5.6 of the code design).
    MACHINE_FILE=""; LSCPU_FILE=""; IDENTITY_CHECK=""
    CELLS="${CELLS:-1:4 2:8}"; ROUNDS="${ROUNDS:-1}"; P1_ROUNDS="${P1_ROUNDS:-1}"; COUNT_S="${COUNT_S:-5}"
    local cell n=0
    for cell in $CELLS; do
      [[ "$cell" =~ ^([12]):([1-9][0-9]?)$ ]] && [ "${BASH_REMATCH[2]}" -le "$ENGINE_PORTS" ] \
        || stop 2 "CELLS: '$cell' is not <cpus>:<pods> with cpus 1 or 2 and pods 1-$ENGINE_PORTS"
      n=$((n + 1))
    done
    [ "$n" -ge 1 ] && [ "$n" -le 4 ] || stop 2 "CELLS must name 1 to 4 cells"
    [[ "$ROUNDS" =~ ^[1-5]$ ]] || stop 2 "ROUNDS must be 1-5"
    [[ "$P1_ROUNDS" =~ ^[1-5]$ ]] || stop 2 "P1_ROUNDS must be 1-5"
    [[ "$COUNT_S" =~ ^[1-9][0-9]?$ ]] && [ "$COUNT_S" -le "$COUNT_S_RUN" ] || stop 2 "COUNT_S must be 1-$COUNT_S_RUN"
  else
    [ -n "${MACHINE_FILE:-}" ] && [ -n "${LSCPU_FILE:-}" ] || stop 2 "MACHINE_FILE and LSCPU_FILE are not set"
    IDENTITY_CHECK="${IDENTITY_CHECK:-}"
    COUNT_S="$COUNT_S_RUN"
  fi
  local commit_list
  read -r -a commit_list <<< "$COMMITS"
  [ "${#commit_list[@]}" = 1 ] || stop 2 "COMMITS must name one commit for M3"
  C="${commit_list[0]}"
  [[ "$C" =~ ^[0-9a-f]{40}$ ]] || stop 2 "COMMITS must be a full 40-character hash"
  [ "$SMOKE" = 1 ] || [ "$C" = "$MAIN" ] || stop 2 "M3 runs at main $MAIN only"
  # The verdict script the bundle was made with (bench/make-scrape-bundle.sh
  # writes "verdict script: harness/routeloop.py <sha256>" into BUNDLE).
  VERDICT=""
  if [ "$SMOKE" != 1 ]; then
    VERDICT="$(sed -n 's/^verdict script: //p' "$HERE/../../BUNDLE" 2> /dev/null | head -n 1)"
    [[ "$VERDICT" =~ ^harness/routeloop\.py\ [0-9a-f]{64}$ ]] || stop 2 "BUNDLE has no 'verdict script: harness/routeloop.py <sha256>' line"
  fi
  read_order "$HERE/route-order.txt"
  make_plan
}

# read_order <file>: route-order.txt (made by harness/routeloop.py order):
# "# order seed 20261209", then 26 lines "<case> <round> <cpus> <pods>
# <position>" in session order. Anything else stops (exit 2).
ORDER_LINES=()
expected_order() {
  local r
  echo "selfcheck 1 1 4"
  echo "p1 1 1 16"
  for r in 1 2 3 4 5; do
    echo "main $r 1 16"; echo "main $r 1 32"; echo "main $r 2 32"; echo "main $r 2 64"
  done
  for r in 2 3 4 5; do echo "p1 $r 1 16"; done
}
read_order() {
  local file="$1" line first="" i=0
  local -a want=()
  [ -f "$file" ] || stop 2 "the order file $(basename "$file") is missing"
  while IFS= read -r line; do want+=("$line"); done <<< "$(expected_order)"
  ORDER_LINES=()
  while IFS= read -r line || [ -n "$line" ]; do
    if [ -z "$first" ]; then first="$line"; continue; fi
    ORDER_LINES+=("$line")
  done < "$file"
  [ "$first" = "# order seed $ORDER_SEED" ] || stop 2 "the order file does not start with '# order seed $ORDER_SEED'"
  [ "${#ORDER_LINES[@]}" = "${#want[@]}" ] || stop 2 "the order file has ${#ORDER_LINES[@]} lines, expected ${#want[@]}"
  while [ "$i" -lt "${#want[@]}" ]; do
    line="${ORDER_LINES[$i]}"
    [[ "$line" =~ ^(.*)\ ([123])$ ]] && [ "${BASH_REMATCH[1]}" = "${want[$i]}" ] \
      || stop 2 "order file line $((i + 2)) is '$line', expected '${want[$i]} <1-3>'"
    i=$((i + 1))
  done
}

# order_position <case> <round> <cpus> <pods>: the position in the order file.
order_position() {
  local line
  for line in "${ORDER_LINES[@]}"; do
    case "$line" in "$1 $2 $3 $4 "?) echo "${line##* }"; return 0 ;; esac
  done
  return 1
}

# make_plan: PLAN in session order. The self-check (its short round) and the
# gate round come first, P1's rounds 2-5 last. A smoke takes its cells from
# CELLS, and the j-th smoke cell of round r the position of the j-th main
# line of round r (I2).
make_plan() {
  local line c r cpus pods pos j cell
  PLAN=()
  for line in "${ORDER_LINES[@]}"; do
    read -r c r cpus pods pos <<< "$line"
    case "$c" in
      selfcheck) PLAN+=("$line $COUNT_S_SELFCHECK") ;;
      p1)
        if [ "$SMOKE" != 1 ] || [ "$r" -le "$P1_ROUNDS" ]; then PLAN+=("$line $COUNT_S"); fi ;;
      main)
        if [ "$SMOKE" != 1 ]; then PLAN+=("$line $COUNT_S"); continue; fi
        # In a smoke the first main line of a round stands for the round.
        [ "$cpus $pods" = "1 16" ] && [ "$r" -le "$ROUNDS" ] || continue
        j=0
        for cell in $CELLS; do
          pos="$(main_position "$r" "$j")"
          PLAN+=("main $r ${cell%%:*} ${cell#*:} $pos $COUNT_S")
          j=$((j + 1))
        done ;;
    esac
  done
}
main_position() {  # main_position <round> <j>: the j-th (0-based) main line's position
  local line c r cpus pods pos j=0
  for line in "${ORDER_LINES[@]}"; do
    read -r c r cpus pods pos <<< "$line"
    [ "$c" = main ] && [ "$r" = "$1" ] || continue
    if [ "$j" = "$2" ]; then echo "$pos"; return 0; fi
    j=$((j + 1))
  done
  return 1
}

# --- set-up -------------------------------------------------------------------

preflight() {
  local cpu
  if [ "$SMOKE" = 1 ]; then
    [ "$(uname -s)" = Linux ] || stop 2 "a smoke runs on Linux only (a laptop container)"
    for cpu in 0 1 2 3; do
      cpu_list_has "$(sed -n 's/^Cpus_allowed_list:[[:space:]]*//p' /proc/self/status)" "$cpu" \
        || stop 2 "CPU $cpu is not available; the layout needs CPUs 0-3"
    done
  else
    [ "$(uname -s) $(uname -m)" = "Linux x86_64" ] || stop 2 "outside a smoke this runs on linux/amd64 only"
  fi
  [ -n "${EPOCHREALTIME:-}" ] || stop 2 "bash 5 is needed (EPOCHREALTIME)"
  [ "$(id -u)" != 0 ] || stop 2 "run this as a user, not as root: the test runs with the runner's uid"
  # C1-C3 (exit 2).
  [ "$(stat -f -c %T /sys/fs/cgroup)" = cgroup2fs ] || stop 2 "C1: /sys/fs/cgroup is not cgroup v2"
  grep -qw cpu /sys/fs/cgroup/cgroup.controllers || stop 2 "C2: the cpu controller is not in /sys/fs/cgroup/cgroup.controllers"
  for t in taskset chrt systemctl redis-server redis-cli curl gzip sync awk sed; do
    command -v "$t" > /dev/null || stop 2 "C3: the command $t is missing"
  done
  sudo -n true 2> /dev/null || stop 2 "C3: no passwordless sudo"
  sudo -n systemd-run --version > /dev/null 2>&1 || stop 2 "C3: sudo -n systemd-run --version failed"
  systemctl --version > /dev/null 2>&1 || stop 2 "C3: systemctl --version failed"
  sudo -n chrt -f 50 true 2> /dev/null || stop 2 "C3: sudo -n chrt -f 50 true failed"
  [ "$(stat -f -c %T /dev/shm)" = tmpfs ] || stop 2 "/dev/shm is not tmpfs"
}

setup() {
  local left v f
  OUT="$OUT_PARENT/m3-${C:0:8}"
  W="$WORK/m3"
  [ ! -e "$OUT" ] || stop 2 "$(basename "$OUT") exists already"
  [ ! -e "$W" ] || stop 2 "WORK/m3 exists already"
  [ ! -e "$SHM" ] || stop 2 "$SHM exists already"
  for f in /dev/shm/rf-m3-*.log; do [ ! -e "$f" ] || stop 2 "$f exists already"; done
  preflight
  # C4: no rf-m3-* unit; C5: recorded; C6: the expected parent has no quota
  # (completed over every ancestor of an actual scope after V1).
  left="$(units_left)" || stop 2 "C4: systemctl list-units failed"
  [ -z "$left" ] || stop 2 "C4: rf-m3-* units exist: $(echo $left)"
  CFS_SLICE_US="$(cat /proc/sys/kernel/sched_cfs_bandwidth_slice_us 2> /dev/null || echo unreadable)"
  no_quota /sys/fs/cgroup/system.slice || stop 2 "C6: /sys/fs/cgroup/system.slice/cpu.max does not start with max"

  mkdir -p "$OUT_PARENT" "$W/bin"
  mkdir "$OUT" "$OUT/startup" "$OUT/stamps"
  OUT_MADE=1
  mkdir -m 700 "$SHM" "$SHM/redis"
  SHM_MADE=1
  : > "$SHM/runner.log"
  trap 'on_exit $?' EXIT
  trap 'exit 143' TERM
  trap 'exit 130' INT
  UID_N="$(id -u)"; GID_N="$(id -g)"
  CLK_TCK="$(getconf CLK_TCK)"
  cp "$HERE/route-order.txt" "$OUT/order.txt"

  # shellcheck source=/dev/null
  . "$RF_COMMON"   # rf_state and rf_wait_idle

  # Variables that would change what is measured are recorded by name only,
  # then unset. The test and the sender run under env -i anyway.
  UNSET_NAMES="$(env | sed -n 's/^\(AIBRIX_[A-Za-z0-9_]*\)=.*/\1/p' | tr '\n' ' ')"
  for v in GOGC GOMEMLIMIT GODEBUG GOMAXPROCS GOAMD64 GOEXPERIMENT; do
    [ -z "${!v+x}" ] || UNSET_NAMES="$UNSET_NAMES$v "
  done
  for v in $UNSET_NAMES; do unset "$v"; done

  export GOTOOLCHAIN=$TOOLCHAIN
  GO_VERSION="$(go version)"
  if [ "$SMOKE" = 1 ]; then
    case "$GO_VERSION" in "go version go1.22.6 linux/"*) ;; *) stop 2 "go is not go1.22.6 linux: $GO_VERSION" ;; esac
  else
    [ "$GO_VERSION" = "go version go1.22.6 linux/amd64" ] || stop 2 "go is not go1.22.6 linux/amd64: $GO_VERSION"
  fi

  start_redis
  export_source
  build
  # The machine's identity strings must not be in what is measured or kept.
  if [ -n "$IDENTITY_CHECK" ]; then
    bash "$IDENTITY_CHECK" --identity-check "$W/bin/gateway.test" "$W/bin/route-sender" "$W/bin/route-engine" \
      "$PAYLOAD_FILE" "$MACHINE_FILE" "$LSCPU_FILE" || exit 2
  fi
  # After the build, so that it used every CPU. From here this runner, and
  # everything it starts without its own pinning, stays on CPU 0.
  taskset -pc "$SIDE_CPU" $$ > /dev/null
  start_engine
  write_meta
  flush_log
}

# Redis (S3-P (b)): Debian's service stopped; ours on CPU 0, on loopback, no
# persistence, its files on tmpfs. Started by its absolute path: Redis records
# its executable's path in INFO, resolved against the working directory if
# relative. No key is ever read (snapshot keys carry the host name).
start_redis() {
  local bin load i
  say "$(date -u +%H:%M:%SZ) redis"
  load="$(systemctl show -p LoadState --value redis-server.service 2> /dev/null || true)"
  if [ -n "$load" ] && [ "$load" != not-found ]; then
    sudo -n systemctl stop redis-server.service || stop 2 "C7: sudo -n systemctl stop redis-server.service failed"
  fi
  bin="$(command -v redis-server)"
  REDIS_ARGS="--port $REDIS_PORT --bind 127.0.0.1 --save '' --appendonly no --daemonize no --dir <tmpfs> --logfile ''"
  # 9>&-: bootstrap's run lock (fd 9) stays with the runner, not with Redis,
  # the engine or the sender (also below).
  taskset -c "$SIDE_CPU" "$bin" --port "$REDIS_PORT" --bind 127.0.0.1 --save '' --appendonly no --daemonize no \
    --dir "$SHM/redis" --logfile '' 9>&- > "$SHM/redis.log" 2>&1 &
  REDIS_PID=$!
  for i in $(seq 1 50); do
    [ "$(redis-cli -p "$REDIS_PORT" ping 2> /dev/null || true)" != PONG ] || break
    sleep 0.1
  done
  [ "$(redis-cli -p "$REDIS_PORT" ping 2> /dev/null || true)" = PONG ] || stop 2 "C7: redis-cli ping did not answer PONG within 5 s"
  alive "$REDIS_PID" || stop 2 "C7: our redis-server exited (is the port taken?)"
  [ "$(redis-cli -p "$REDIS_PORT" INFO server | tr -d '\r' | sed -n 's/^process_id://p')" = "$REDIS_PID" ] \
    || stop 2 "C7: the Redis on port $REDIS_PORT is not the one started here"
  [ "$(sed -n 's/^Cpus_allowed_list:[[:space:]]*//p' "/proc/$REDIS_PID/status")" = "$SIDE_CPU" ] \
    || stop 1 "redis-server is not on CPU $SIDE_CPU"
  REDIS_VERSION="$(redis-server --version)"
  {
    echo "== redis-server --version"; echo "$REDIS_VERSION"
    echo "== arguments"; echo "$REDIS_ARGS"
    echo "== CONFIG GET save"; redis-cli -p "$REDIS_PORT" CONFIG GET save | tr -d '\r'
    echo "== CONFIG GET appendonly"; redis-cli -p "$REDIS_PORT" CONFIG GET appendonly | tr -d '\r'
    echo "== INFO at the start"; redis-cli -p "$REDIS_PORT" INFO | tr -d '\r'
  } > "$OUT/redis.txt"
}

export_source() {
  local f fn
  say "$(date -u +%H:%M:%SZ) export ${C:0:8}"
  [ "$(git -C "$AIBRIX" rev-parse -q --verify "$C^{commit}" || true)" = "$C" ] || stop 2 "AIBRIX lacks $C"
  SRC="$W/src/$MODULE"
  PKG_DIR="$SRC/pkg/plugins/gateway"
  mkdir -p "$SRC"
  git -C "$AIBRIX" archive "$C" | tar -x -C "$SRC"
  # The functions the test relies on; a later commit could rename them.
  for fn in NewServerWithOptions validateModelAvailability selectTargetPod initMetricsCache RoutingMetricStaleThreshold; do
    grep -rqE "^func (\([^)]*\) )?$fn\(" "$SRC/pkg" || stop 2 "no $fn in $C"
  done
  [ ! -e "$PKG_DIR/zz_rf_route_loop_test.go" ] && [ ! -e "$SRC/rf-route-sender" ] && [ ! -e "$SRC/rf-route-engine" ] \
    || stop 2 "the export already has the added files"
  cp "$HERE/routeloop_test.go" "$PKG_DIR/zz_rf_route_loop_test.go"
  mkdir "$SRC/rf-route-sender" "$SRC/rf-route-engine"
  cp "$HERE"/routesender/*.go "$SRC/rf-route-sender/"
  cp "$HERE"/routeengine/*.go "$SRC/rf-route-engine/"
  PAYLOAD_FILE="$SRC/pkg/metrics/testdata/vllm_metrics.txt"
  [ -s "$PAYLOAD_FILE" ] || stop 2 "the payload is missing or empty"
  PAYLOAD_SHA="$(sha256 "$PAYLOAD_FILE")"
  # The prompt pool's seed and sha256 as the test pins them (K1 compares).
  f="$HERE/routeloop_test.go"
  POOL_SHA="$(sed -n 's/.*rfPromptPoolSHA256[[:space:]]*=[[:space:]]*"\([0-9a-f]\{64\}\)".*/\1/p' "$f" | head -n 1)"
  POOL_SEED="$(sed -n 's/.*rfPromptSeed[[:space:]]*=[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$f" | head -n 1)"
  [ -n "$POOL_SHA" ] && [ -n "$POOL_SEED" ] || stop 2 "routeloop_test.go pins no rfPromptPoolSHA256 or rfPromptSeed"
  AIBRIX_ENV_ON="$(aibrix_env on)"
  AIBRIX_ENV_OFF="$(aibrix_env off)"
}

# aibrix_env <arm>: the AIBRIX_* settings the test must see, sorted, joined
# by "," (RF_SETUP's aibrix_env).
aibrix_env() {
  local -a all=("${GATEWAY_ENV[@]}")
  [ "$1" = on ] || all+=("${OFF_ENV[@]}")
  printf '%s\n' "${all[@]}" | grep '^AIBRIX_' | LC_ALL=C sort | paste -sd, -
}

build() {
  local bin
  say "$(date -u +%H:%M:%SZ) build"
  flush_log
  go_step() {  # go_step <log name> <go arguments...>
    local log="$W/$1.log"; shift
    if ! (cd "$SRC" && go "$@") > "$log" 2>&1; then
      tail -n 30 "$log" >&2; stop 1 "failed: go $*"
    fi
  }
  go_step build-test test -c -trimpath -o "$W/bin/gateway.test" ./pkg/plugins/gateway/
  go_step build-sender build -trimpath -o "$W/bin/route-sender" ./rf-route-sender/
  go_step build-engine build -trimpath -o "$W/bin/route-engine" ./rf-route-engine/
  for bin in gateway.test route-sender route-engine; do
    case "$(go version "$W/bin/$bin")" in *": go1.22.6") ;; *) stop 2 "$bin was not built by go1.22.6" ;; esac
  done
  go_step test-sender-engine test -count=1 ./rf-route-engine/ ./rf-route-sender/
  if ! (cd "$PKG_DIR" && "$W/bin/gateway.test" -test.run '^TestRFRouteLoopHelpers$' -test.count 1) > "$W/helpers.log" 2>&1; then
    tail -n 30 "$W/helpers.log" >&2; stop 1 "TestRFRouteLoopHelpers failed"
  fi
}

start_engine() {
  local i ports bytes gz sha enc
  say "$(date -u +%H:%M:%SZ) fake engine, $ENGINE_PORTS ports"
  taskset -c "$SIDE_CPU" "$W/bin/route-engine" -payload "$PAYLOAD_FILE" -ports "$ENGINE_PORTS" -base-port "$BASE_PORT" \
    -control-port "$CONTROL_PORT" -encoding plain 9>&- > "$SHM/engine.log" 2>&1 &
  ENGINE_PID=$!
  for i in $(seq 1 100); do
    grep -q '^ready ' "$SHM/engine.log" && break
    alive "$ENGINE_PID" || break
    sleep 0.1
  done
  grep -q '^ready ' "$SHM/engine.log" || { cat "$SHM/engine.log" >&2; stop 1 "the fake engine did not start"; }
  # ready <ports> <payload bytes> <gzip bytes> <payload sha256> <encoding>
  read -r _ ports bytes gz sha enc <<< "$(grep -m 1 '^ready ' "$SHM/engine.log")"
  [ "$ports" = "$ENGINE_PORTS" ] && [ "$sha" = "$PAYLOAD_SHA" ] && [ "$enc" = plain ] \
    || stop 1 "the fake engine serves another payload, port count or encoding"
  [ "$(sed -n 's/^Cpus_allowed_list:[[:space:]]*//p' "/proc/$ENGINE_PID/status")" = "$SIDE_CPU" ] \
    || stop 1 "the fake engine is not on CPU $SIDE_CPU"
}

# --- meta.txt ---------------------------------------------------------------
write_meta() {
  local META="$OUT/meta.txt" source verdict f added="" states="" drv gov journal
  if [ "$SMOKE" = 1 ]; then source="exported from a local clone with git archive (smoke)"
  else source="fetched from $AIBRIX_URL (depth 1), exported with git archive"; fi
  # The verdict script's sha256, as BUNDLE records it (in a smoke: the
  # working tree's file).
  verdict="$VERDICT at $HARNESS_COMMIT"  # the bundle's commit, at which it is committed unchanged
  if [ "$SMOKE" = 1 ]; then
    f="$HERE/../../harness/routeloop.py"
    if [ -f "$f" ]; then verdict="harness/routeloop.py $(sha256 "$f") (smoke: the working tree's file)"
    else verdict="(smoke: harness/routeloop.py not found)"; fi
  fi
  for f in "$SRC"/rf-route-sender/*.go "$SRC"/rf-route-engine/*.go; do
    added="$added, ${f#"$SRC"/} (sha256 $(sha256 "$f"))"
  done
  drv="$(cat /sys/devices/system/cpu/cpuidle/current_driver 2> /dev/null || echo none)"
  gov="$(cat /sys/devices/system/cpu/cpuidle/current_governor 2> /dev/null ||
    cat /sys/devices/system/cpu/cpuidle/current_governor_ro 2> /dev/null || echo none)"
  for f in /sys/devices/system/cpu/cpu1/cpuidle/state*/name; do
    [ -r "$f" ] && states="$states $(cat "$f")"
  done
  if [ -d /var/log/journal ]; then
    journal="/var/log/journal exists: journald writes to disk; sudo, systemd-run and the scope starts write journal entries before t0, whose pages show only in Dirty and Writeback"
  else
    journal="/var/log/journal does not exist: journald keeps its entries in memory (/run/log/journal)"
  fi
  {
    echo "measurement: M3, docs/design.md 5.18"
    echo "aibrix: $C, $source; added pkg/plugins/gateway/zz_rf_route_loop_test.go (sha256 $(sha256 "$HERE/routeloop_test.go"))$added"
    echo "harness: $HARNESS_COMMIT"
    echo "verdict script: $verdict"
    echo "payload: upstream sample pkg/metrics/testdata/vllm_metrics.txt, $(wc -c < "$PAYLOAD_FILE" | tr -d ' ') bytes, $(wc -l < "$PAYLOAD_FILE" | tr -d ' ') lines, sha256 $PAYLOAD_SHA"
    echo "go: $GO_VERSION; GOTOOLCHAIN=$GOTOOLCHAIN, GOFLAGS=${GOFLAGS:-}, CGO_ENABLED=$(go env CGO_ENABLED), -trimpath"
    echo "binary: ${C:0:8} gateway.test go1.22.6, sha256 $(sha256 "$W/bin/gateway.test"); route-sender go1.22.6, sha256 $(sha256 "$W/bin/route-sender"); route-engine go1.22.6, sha256 $(sha256 "$W/bin/route-engine")"
    if [ -n "$MACHINE_FILE" ]; then cat "$MACHINE_FILE"; else echo "machine: (smoke; not recorded)"; fi
    echo "unset variables: ${UNSET_NAMES:-none}"
    [ "$SMOKE" != 1 ] || echo "smoke: yes, not a result"
    echo "engine encoding: plain (the payload is never compressed, although the gateway's client asks for gzip)"
    echo "served: the payload as one engine's /metrics on $ENGINE_PORTS ports, pod i on port $BASE_PORT+i; a window's pods are the first <pods> ports; no delay; in the off and p1 arms the engine closes the window's ports at t0+5 s (POST /close) and the runner reopens them in the drain"
    echo "cpuidle: driver $drv, governor $gov, cpu1 states:${states:- none}"
    echo "clock source: $(cat /sys/devices/system/clocksource/clocksource0/current_clocksource 2> /dev/null || echo unreadable)"
    echo "layout: the test on CPUs $TEST_CPUS (taskset -c $TEST_CPUS) inside a transient scope rf-m3-<window> (systemd-run --scope) with CPUQuota=100% or 200% and CPUQuotaPeriodSec=100ms, as the user (uid $UID_N, not 0); GOMAXPROCS from automaxprocs; the sender at SCHED_FIFO 50 (sudo -n chrt -f -a -p 50), the fake engine, Redis and this runner on CPU $SIDE_CPU"
    echo "cfs bandwidth slice us: $CFS_SLICE_US"
    echo "redis: $REDIS_VERSION; arguments $REDIS_ARGS; on CPU $SIDE_CPU as the user; Debian's redis-server.service stopped; FLUSHALL before every window"
    echo "settings: every arm: ${GATEWAY_ENV[*]}; off and p1 add ${OFF_ENV[*]}; no other AIBRIX_* variable; not set: GOMAXPROCS, GOGC, GODEBUG, GOMEMLIMIT, POD_NAME; strategy prefix-cache (auto-blended prefix-cache:5,load-balance:4); blacklist off (blacklist.Enabled = false)"
    echo "rate: open-loop Poisson, decisions at $RATE_PER_POD a second per pod (256, 512, 1024 at 16, 32, 64 pods) and no-op messages at half that, one schedule per cell-round seed; judged t_ack - t_send"
    echo "timeline: t0 = the test's ready signal; warm-up to t0+5 s (off and p1: ports closed at t0+5 s); P1's spinner from t0+7.0 s; guard reads at t0+7.05 s and t0+(7.2+C+0.05) s; counted interval [t0+7.2, t0+7.2+C) s, C = $COUNT_S s (self-check $COUNT_S_SELFCHECK s); guard band to t0+(7.2+C+0.2) s; drain up to t0+(7.2+C+5.2) s, then sync; one more sync in the warm-up after the K1 checks (warmup_sync_ns)"
    echo "seeds: 100000 x case code (main 0, p1 1, selfcheck 2) + round x 10000 + CPUs x 1000 + pods; the three windows of a cell-round and its re-run share one"
    echo "order: seed $ORDER_SEED, order.txt sha256 $(sha256 "$OUT/order.txt") (bench/scrape/route-order.txt)"
    echo "klog: stderr to /dev/shm/rf-m3-<window>.log on tmpfs, no reader; start-up lines kept, file removed after each window"
    echo "prompt pool: seed $POOL_SEED, 4096 prompts, sha256 $POOL_SHA"
    echo "journal: $journal"
    echo "kv critical free: the sample's vllm:kv_cache_usage_perc 0.9655 is above 1 - 0.10, so loadBalanceScore is +Inf for every pod and normalizes to 0 in the blend (load_balance.go:215-235): load-balance reads every record but never changes the choice, and a stale record routes as a fresh one"
    echo "clock ticks: $CLK_TCK a second (getconf CLK_TCK)"
  } > "$META"
  [ -z "$LSCPU_FILE" ] || cp "$LSCPU_FILE" "$OUT/lscpu.txt"
}

# --- probes (the opening self-check) ------------------------------------------

# run_probe <name> <cpus> <test> <env...>: one probe test in scope
# rf-m3-<name>, started as a window's test is. Sets PROBE_RC; its stdout and
# stderr are $SHM/<name>.out and .err.
run_probe() {
  local name="$1" cpus="$2" test="$3" job rc=0
  shift 3
  say "$(date -u +%H:%M:%SZ) probe $name: $test at CPUQuota=${cpus}00%"
  (cd "$PKG_DIR" && exec sudo -n systemd-run --scope --quiet --unit="rf-m3-$name" --uid="$UID_N" --gid="$GID_N" \
    -p CPUQuota="${cpus}00%" -p CPUQuotaPeriodSec=100ms -- \
    env -i PATH=/usr/bin:/bin TMPDIR="$SHM" "$@" \
    taskset -c "$TEST_CPUS" "$W/bin/gateway.test" -test.run "^$test\$" -test.count 1 -test.timeout 3m) \
    > "$SHM/$name.out" 2> "$SHM/$name.err" &
  job=$!
  TEST_JOB=$job
  wait "$job" || rc=$?
  TEST_JOB=""
  PROBE_RC=$rc
  wait_no_units 5 || stop 2 "C4: a unit is left after probe $name: $(units_left | tr '\n' ' ')"
  {
    echo "$name: rf-m3-$name, CPUQuota=${cpus}00%, CPUQuotaPeriodSec=100ms, exit $rc"
    sed -n '/^RF_\(PROBE\|SPIN\) /p' "$SHM/$name.out"
    grep 'maxprocs: ' "$SHM/$name.err" || echo "(no automaxprocs line)"
  } >> "$OUT/probes.txt"
}

# probe_tail <name>: the probe's last output into probes.txt, before a stop
# on its exit code or its line (the tmpfs files go with the trap).
probe_tail() {
  {
    echo "== $1: the last 30 lines of its stdout"
    tail -n 30 "$SHM/$1.out" 2> /dev/null || true
    echo "== $1: the last 30 lines of its stderr"
    tail -n 30 "$SHM/$1.err" 2> /dev/null || true
  } >> "$OUT/probes.txt"
}

# The single RF_<kind> line of a probe's stdout, without its prefix.
probe_line() {  # probe_line <name> <PROBE|SPIN>
  local n
  n="$(grep -c "^RF_$2 " "$SHM/$1.out" || true)"
  [ "$n" = 1 ] || return 1
  sed -n "s/^RF_$2 //p" "$SHM/$1.out"
}

# V1, V2 (exit 2): a Q scope at 1 and 2 CPUs: the scope's cgroup, cpu.max,
# cpu.max.burst 0, automaxprocs setting GOMAXPROCS, CPUs 1-3, uid not 0; and
# C6 completed over every ancestor of the scope's cgroup.
probe_v() {  # probe_v <V1|V2> <cpus>
  local v="$1" cpus="$2" name line why dir
  name="$(echo "$v" | tr 'V' 'v')"
  run_probe "$name" "$cpus" TestRFRouteProbe RF_ROUTE_PROBE=1
  [ "$PROBE_RC" = 0 ] || { probe_tail "$name"; stop 2 "$v: TestRFRouteProbe exited $PROBE_RC"; }
  line="$(probe_line "$name" PROBE)" || { probe_tail "$name"; stop 2 "$v: not exactly one RF_PROBE line"; }
  why="$(parse_kv P "${PROBE_KEYS[@]}" <<< "$line")" || stop 2 "$v: RF_PROBE: $why"
  parse_kv P "${PROBE_KEYS[@]}" <<< "$line" > /dev/null
  # The probe exits within a second, before systemd can be asked reliably for
  # the scope's ControlGroup; its cgroup must be the scope named here.
  case "$P_cgroup" in */"rf-m3-$name.scope") ;; *) stop 2 "$v: cgroup $P_cgroup is not rf-m3-$name.scope" ;; esac
  [ "$P_cpu_max" = "$((cpus * QUOTA_PERIOD))_$QUOTA_PERIOD" ] || stop 2 "$v: cpu.max $P_cpu_max"
  [ "$P_cpu_max_burst" = 0 ] || stop 2 "$v: cpu.max.burst $P_cpu_max_burst"
  [ "$P_gomaxprocs" = "$cpus" ] || stop 2 "$v: GOMAXPROCS $P_gomaxprocs"
  [ "$P_cpus_allowed" = "$TEST_CPUS" ] || stop 2 "$v: CPUs $P_cpus_allowed"
  [ "$P_uid" = "$UID_N" ] && [ "$P_euid" = "$UID_N" ] && [ "$P_uid" != 0 ] || stop 2 "$v: uid $P_uid euid $P_euid"
  grep -qx "[0-9/]\{10\} [0-9:]\{8\} $(printf "$K1_MAXPROCS_FMT" "$cpus")" "$SHM/$name.err" \
    || stop 2 "$v: no automaxprocs line setting GOMAXPROCS=$cpus"
  # C6 completed: no ancestor of the scope below /sys/fs/cgroup has a quota.
  dir="${P_cgroup%/*}"
  while [ -n "$dir" ] && [ "$dir" != / ]; do
    no_quota "/sys/fs/cgroup$dir" || stop 2 "C6: /sys/fs/cgroup$dir/cpu.max does not start with max"
    dir="${dir%/*}"
  done
  echo "$v: ok (cgroup, cpu.max, cpu.max.burst, GOMAXPROCS $cpus by automaxprocs, CPUs $TEST_CPUS, uid; C6 over the ancestors)" >> "$OUT/probes.txt"
}

# V4 (exit 2) and V5 (recorded): three spinners at GOMAXPROCS=3 for 3 s in a
# Q scope: 1.00 ± 0.05 or 2.00 ± 0.05 cores, throttled in at least 90 % of
# periods; at 100 % the run delay grew at least 1 s.
probe_spin() {  # probe_spin <name> <cpus>
  local name="$1" cpus="$2" line why
  run_probe "$name" "$cpus" TestRFRouteSpin RF_ROUTE_SPIN=1 RF_ROUTE_SPIN_S=3 RF_ROUTE_SPIN_THREADS=3 GOMAXPROCS=3
  [ "$PROBE_RC" = 0 ] || { probe_tail "$name"; stop 2 "V4: TestRFRouteSpin exited $PROBE_RC ($name)"; }
  line="$(probe_line "$name" SPIN)" || { probe_tail "$name"; stop 2 "V4: not exactly one RF_SPIN line ($name)"; }
  why="$(parse_kv S "${SPIN_KEYS[@]}" <<< "$line")" || stop 2 "V4: RF_SPIN: $why"
  parse_kv S "${SPIN_KEYS[@]}" <<< "$line" > /dev/null
  cores_within "$S_cores" $((cpus * 10000 - 500)) $((cpus * 10000 + 500)) \
    || stop 2 "V4: $S_cores cores at CPUQuota=${cpus}00% ($name)"
  throttled_enough "$S_nr_periods" "$S_nr_throttled" \
    || stop 2 "V4: throttled in $S_nr_throttled of $S_nr_periods periods ($name)"
  echo "V4 ($name): ok ($S_cores cores, throttled in $S_nr_throttled of $S_nr_periods periods)" >> "$OUT/probes.txt"
  if [ "$cpus" = 1 ]; then
    if [ "$S_run_delay_ns" -ge 1000000000 ]; then
      echo "V5 ($name): run delay grew $S_run_delay_ns ns, at least 1 s (recorded only)" >> "$OUT/probes.txt"
    else
      echo "V5 ($name): run delay grew $S_run_delay_ns ns, LESS than 1 s (recorded only)" >> "$OUT/probes.txt"
    fi
  fi
}

# --- one window ---------------------------------------------------------------

# Per-window state: W<K> (ok, void, stop, or - while not evaluated), the
# reasons, and what the cell-round needs. A check that a stop left
# unevaluated is written - in checks.txt.
window_line() {  # window_line <result>
  local k v line="window $ID arm=$W_ARM"
  for k in "${K_NAMES[@]}"; do
    v="W$k"
    line="$line $k=${!v}"
  done
  echo "$line result=$1 reason=${W_REASONS:-none}" >> "$OUT/checks.txt"
}
add_reason() {
  W_REASONS="${W_REASONS:+$W_REASONS; }$1"
}
# wstop <K> <reason>: the window stops the session (exit 1).
wstop() {
  printf -v "W$1" '%s' stop
  add_reason "$1: $2"
  window_line stop
  stop 1 "$1 in $ID: $2"
}
wvoid() {
  printf -v "W$1" '%s' void
  add_reason "$1: $2"
}
wok() {
  local v="W$1"
  [ "${!v}" != - ] || printf -v "W$1" '%s' ok
}

# read_block <A|B>: the runner's guard read (builtins and redis-cli only):
# the scope's cpu.stat, Σ field 2 of the test's tasks' schedstat, /proc/stat
# cpu0-cpu3, Redis INFO, Redis's schedstat. -1 where a file cannot be read.
read_block() {
  local p="$1" k v a b c name user nice system idle iowait irq softirq steal guest gnice rest busy sum
  local usage=-1 nrp=-1 nrt=-1 thr=-1 rdelay=-1 cpu0b=-1 cpu0t=-1 c123b=0 c123s=0 rus=-1 rsy=-1 rcmd=-1 rsched=-1
  now_rel "${p}_start"
  { while read -r k v; do
      case "$k" in usage_usec) usage=$v ;; nr_periods) nrp=$v ;; nr_throttled) nrt=$v ;; throttled_usec) thr=$v ;; esac
    done < "$SCOPE_DIR/cpu.stat"; } 2> /dev/null || true
  if [ -d "/proc/$TEST_PID/task" ]; then
    sum=0
    for k in "/proc/$TEST_PID/task/"*/schedstat; do
      { read -r a b c < "$k"; } 2> /dev/null && sum=$((sum + b))
    done
    rdelay=$sum
  fi
  while read -r name user nice system idle iowait irq softirq steal guest gnice rest; do
    case "$name" in
      cpu0 | cpu1 | cpu2 | cpu3)
        busy=$((user + nice + system + irq + softirq + steal + guest + gnice))
        if [ "$name" = cpu0 ]; then
          cpu0b=$busy; cpu0t=$((busy + idle + iowait))
        else
          c123b=$((c123b + busy)); c123s=$((c123s + steal))
        fi
        [ "$name" != cpu3 ] || break ;;
    esac
  done < /proc/stat
  if redis-cli -p "$REDIS_PORT" INFO > "$SHM/info.$p" 2> /dev/null; then
    while IFS=: read -r k v; do
      v="${v%$'\r'}"
      case "$k" in
        used_cpu_user) micros_of "$v" rus ;;
        used_cpu_sys) micros_of "$v" rsy ;;
        total_commands_processed) rcmd=$v ;;
      esac
    done < "$SHM/info.$p"
  fi
  { read -r a b c < "/proc/$REDIS_PID/schedstat" && rsched=$b; } 2> /dev/null || true
  printf -v "${p}_usage" '%s' "$usage"; printf -v "${p}_nrp" '%s' "$nrp"
  printf -v "${p}_nrt" '%s' "$nrt"; printf -v "${p}_thr" '%s' "$thr"
  printf -v "${p}_rdelay" '%s' "$rdelay"
  printf -v "${p}_cpu0b" '%s' "$cpu0b"; printf -v "${p}_cpu0t" '%s' "$cpu0t"
  printf -v "${p}_c123b" '%s' "$c123b"; printf -v "${p}_c123s" '%s' "$c123s"
  printf -v "${p}_rus" '%s' "$rus"; printf -v "${p}_rsy" '%s' "$rsy"
  printf -v "${p}_rcmd" '%s' "$rcmd"; printf -v "${p}_rsched" '%s' "$rsched"
  now_rel "${p}_end"
}

# read_mem <a|b>: Dirty and Writeback (kB) from /proc/meminfo, with the time.
read_mem() {
  local p="$1" k v u d=-1 w=-1
  now_rel "mem_${p}_rel"
  while read -r k v u; do
    case "$k" in Dirty:) d=$v ;; Writeback:) w=$v ;; esac
  done < /proc/meminfo
  printf -v "dirty_$p" '%s' "$d"; printf -v "writeback_$p" '%s' "$w"
}

# run_window <id> <case> <round> <cpus> <pods> <arm> <position> <seed> <count_s>
# Runs one window and its drain up to the sync (5.2 steps 1-14 of the code
# design); the caller syncs (drain_sync) after the cell-round's own lines.
# Sets WIN_RESULT (ok or void), WIN_LAG_P99, WIN_DEC_P99. A stop exits.
run_window() {
  ID="$1"; local case="$2" round="$3" cpus="$4" pods="$5" arm="$6" position="$7" seed="$8" count="$9"
  local log="/dev/shm/rf-m3-$ID.log" out="$SHM/$ID.out" i k line exe left ws we
  local -a arm_env=() rf_env=() procs=()
  W_ARM="$arm"; W_ROUND="$round"; W_POSITION="$position"; W_REASONS=""
  for k in "${K_NAMES[@]}"; do printf -v "W$k" '%s' -; done
  local end_ms=$((7200 + count * 1000))
  say "$(date -u +%H:%M:%SZ) window $ID: arm $arm, seed $seed, $pods pods, CPUQuota=${cpus}00%, $count s"

  # 1. Before t0: no unit left, Redis emptied, the ports open.
  left="$(units_left)" || stop 2 "C4 before $ID: systemctl list-units failed"
  [ -z "$left" ] || stop 2 "C4 before $ID: units exist: $(echo $left)"
  [ "$(redis-cli -p "$REDIS_PORT" FLUSHALL 2> /dev/null | tr -d '\r')" = OK ] || wstop K4 "redis-cli FLUSHALL failed"
  curl -fsS "http://$CONTROL/stats" -o "$SHM/stats" 2> /dev/null || wstop K4 "the engine's /stats did not answer"
  [ "$(json_value "$(cat "$SHM/stats")" closed || true)" = false ] || wstop K1 "the engine's ports are closed before t0"
  for k in "$log" "$out" "$SHM/$ID.sender.out" "$SHM/$ID.sender.err" "$SHM/$ID.stamps.csv"; do
    [ ! -e "$k" ] || stop 1 "harness: $k exists before $ID"
  done
  [ "$arm" = on ] || arm_env=("${OFF_ENV[@]}")
  rf_env=(RF_ROUTE_LOOP=1 RF_ROUTE_CASE="$case" RF_ROUTE_ROUND="$round" RF_ROUTE_CPUS="$cpus"
    RF_ROUTE_PODS="$pods" RF_ROUTE_ARM="$arm" RF_ROUTE_POSITION="$position" RF_ROUTE_WINDOW="$ID"
    RF_ROUTE_SEED="$seed" RF_ROUTE_COUNT_S="$count" RF_ROUTE_LISTEN="$LISTEN"
    RF_ROUTE_ENGINE_BASE_PORT="$BASE_PORT" RF_ROUTE_ENGINE_CONTROL="$CONTROL"
    RF_ROUTE_WORKDIR="$SHM" RF_ROUTE_EXPECT_CPUS="$TEST_CPUS")

  # 2. The test, in its scope, as the user, stderr to the tmpfs file.
  (cd "$PKG_DIR" && exec sudo -n systemd-run --scope --quiet --unit="rf-m3-$ID" --uid="$UID_N" --gid="$GID_N" \
    -p CPUQuota="${cpus}00%" -p CPUQuotaPeriodSec=100ms -- \
    env -i PATH=/usr/bin:/bin TMPDIR="$SHM" "${GATEWAY_ENV[@]}" ${arm_env[@]+"${arm_env[@]}"} "${rf_env[@]}" \
    taskset -c "$TEST_CPUS" "$W/bin/gateway.test" -test.run '^TestRFRouteLoop$' -test.count 1 -test.timeout 3m) \
    > "$out" 2> "$log" &
  TEST_JOB=$!

  # 3. The test's PID: the one process of the scope, once it is gateway.test.
  TEST_PID=""; SCOPE_CG=""
  for i in $(seq 1 200); do
    [ -n "$SCOPE_CG" ] || SCOPE_CG="$(systemctl show -P ControlGroup "rf-m3-$ID.scope" 2> /dev/null || true)"
    if [ -n "$SCOPE_CG" ] && [ -r "/sys/fs/cgroup$SCOPE_CG/cgroup.procs" ]; then
      mapfile -t procs < "/sys/fs/cgroup$SCOPE_CG/cgroup.procs" 2> /dev/null || procs=()
      if [ "${#procs[@]}" = 1 ]; then
        exe="$(readlink "/proc/${procs[0]}/exe" 2> /dev/null || true)"
        if [ "${exe##*/}" = gateway.test ]; then TEST_PID="${procs[0]}"; break; fi
      fi
    fi
    alive "$TEST_JOB" || break
    sleep 0.05
  done
  [ -n "$TEST_PID" ] || wstop K1 "no single gateway.test process in scope rf-m3-$ID within 10 s"
  SCOPE_DIR="/sys/fs/cgroup$SCOPE_CG"

  # 4. The sender, on CPU 0, at SCHED_FIFO 50.
  taskset -c "$SIDE_CPU" env -i GOGC=off GOMAXPROCS=2 PATH=/usr/bin:/bin "$W/bin/route-sender" \
    -listen "$LISTEN" -window "$ID" -seed "$seed" -rate $((RATE_PER_POD * pods)) -count-s "$count" \
    -out "$SHM/$ID.stamps.csv" 9>&- > "$SHM/$ID.sender.out" 2> "$SHM/$ID.sender.err" &
  SENDER_PID=$!
  # chrt -a sets the threads one by one, so a thread cloned during that walk
  # by one not yet set would stay SCHED_OTHER; the second call, still before
  # RF_READY, sets it. Step 6 checks every thread (K1).
  sudo -n chrt -f -a -p 50 "$SENDER_PID" || wstop K1 "sudo -n chrt -f -a -p 50 on the sender failed"
  sudo -n chrt -f -a -p 50 "$SENDER_PID" || wstop K1 "sudo -n chrt -f -a -p 50 on the sender failed (second call)"

  # 5. RF_READY (60 s); an RF_SETUP_FAIL line is K1.
  T0_MONO=""; T0_REAL_NS=""
  for i in $(seq 1 1200); do
    while IFS= read -r line; do
      case "$line" in
        "RF_SETUP_FAIL"*) tail -n 20 "$log" >&2; tail -n 20 "$SHM/$ID.sender.err" >&2; wstop K1 "$line" ;;
        "RF_READY "*)
          [[ "$line" =~ ^RF_READY\ t0_mono_ns=([0-9]+)\ t0_real_ns=([0-9]+)$ ]] || wstop K3 "bad line: $line"
          T0_MONO="${BASH_REMATCH[1]}"; T0_REAL_NS="${BASH_REMATCH[2]}" ;;
      esac
    done < "$out"
    [ -z "$T0_MONO" ] || break
    if ! alive "$TEST_JOB"; then
      tail -n 20 "$log" >&2; tail -n 20 "$SHM/$ID.sender.err" >&2
      wstop K3 "the test exited before RF_READY"
    fi
    sleep 0.05
  done
  [ -n "$T0_MONO" ] || wstop K3 "no RF_READY within 60 s"
  if [ "$arm" != on ]; then
    curl -fsS -X POST "http://$CONTROL/close?at=$((T0_MONO + 5000000000))&ports=$pods" -o "$SHM/close.out" 2> /dev/null \
      || wstop K1 "POST /close failed"
  fi

  # 6. K1, the runner's part: every sender thread at SCHED_FIFO 50; the
  #    test's fd 2 is the file on tmpfs.
  for k in "/proc/$SENDER_PID/task/"*; do
    line="$(LC_ALL=C chrt -p "${k##*/}" 2> /dev/null | tr '\n' ' ' || true)"
    case "$line" in
      *"policy: SCHED_FIFO "*"priority: 50 "*) ;;
      *) wstop K1 "sender thread ${k##*/} is not SCHED_FIFO 50: $line" ;;
    esac
  done
  [ "$(readlink "/proc/$TEST_PID/fd/2" || true)" = "$log" ] || wstop K1 "the test's fd 2 is not $log"
  [ "$(stat -f -c %T /dev/shm)" = tmpfs ] || wstop K1 "/dev/shm is not tmpfs"
  now_rel R_k1_done_rel_ns
  # The journal entries of this window's start-up (sudo, systemd-run, chrt)
  # to disk now, in the warm-up, not by writeback inside the window; timed.
  ws="${EPOCHREALTIME/./}"
  sync
  we="${EPOCHREALTIME/./}"
  R_warmup_sync_ns=$(((10#$we - 10#$ws) * 1000))

  # From here until the test and the sender exit: builtins, sleep and
  # redis-cli only; files on tmpfs only.
  sleep_until 7050
  read_block A
  sleep_until 7200
  read_mem a
  sleep_until "$end_ms"
  read_mem b
  sleep_until $((end_ms + 50))
  read_block B

  # 7. Wait for the test and the sender (until t0+7.2+C+5.2+20 s).
  while alive "$TEST_JOB" || alive "$SENDER_PID"; do
    now_rel k
    if [ "$k" -gt $(((end_ms + 25200) * 1000000)) ]; then
      sudo -n systemctl stop "rf-m3-$ID.scope" > /dev/null 2>&1 || true
      kill "$SENDER_PID" 2> /dev/null || true
      wstop K3 "the test or the sender did not exit by t0+$(((end_ms + 25200) / 1000)) s"
    fi
    sleep 0.1
  done
  TEST_RC=0; wait "$TEST_JOB" || TEST_RC=$?
  TEST_JOB=""
  SENDER_RC=0; wait "$SENDER_PID" || SENDER_RC=$?
  SENDER_PID=""

  # --- the drain: disk writes from here ---
  drain "$case" "$cpus" "$pods" "$arm" "$seed" "$count" "$log" "$out"
}

# drain: 5.2 steps 8-14 of the code design.
drain() {
  local case="$1" cpus="$2" pods="$3" arm="$4" seed="$5" count="$6" log="$7" out="$8"
  local stats closed_at n line json sjson checks why miss expect k v
  # 8. Off and p1: the close time, then reopen the ports.
  R_closed_at_rel_ns=-1
  if [ "$arm" != on ]; then
    curl -fsS "http://$CONTROL/stats" -o "$SHM/stats" 2> /dev/null || wstop K4 "the engine's /stats did not answer"
    stats="$(cat "$SHM/stats")"
    [ "$(json_value "$stats" closed || true)" = true ] || wstop K1 "the engine's ports were not closed"
    closed_at="$(json_value "$stats" closed_at_ns || true)"
    [ -n "$closed_at" ] && [ "$closed_at" -gt 0 ] || wstop K1 "the engine reports no closed_at_ns"
    R_closed_at_rel_ns=$((closed_at - T0_MONO))
    curl -fsS -X POST "http://$CONTROL/open" -o "$SHM/open.out" 2> /dev/null || wstop K4 "POST /open failed"
    # D23: the close ended within [5.000, 5.100] s of t0.
    [ "$R_closed_at_rel_ns" -ge 5000000000 ] && [ "$R_closed_at_rel_ns" -le 5100000000 ] \
      || wstop K1 "the engine's ports closed at t0+$R_closed_at_rel_ns ns, outside [5.000, 5.100] s"
  fi

  # 9. K3: one result line and one check line each; both exit 0.
  for k in RF_ROUTE_LOOP RF_CHECKS; do
    n="$(grep -c "^$k " "$out" || true)"
    [ "$n" = 1 ] || { tail -n 30 "$out" >&2; tail -n 20 "$log" >&2; wstop K3 "$n $k lines from the test (exit $TEST_RC)"; }
  done
  [ "$TEST_RC" = 0 ] || { tail -n 30 "$out" >&2; wstop K3 "the test exited $TEST_RC"; }
  for k in RF_SENDER RF_SENDER_CHECKS; do
    n="$(grep -c "^$k " "$SHM/$ID.sender.out" || true)"
    [ "$n" = 1 ] || { tail -n 20 "$SHM/$ID.sender.err" >&2; wstop K3 "$n $k lines from the sender (exit $SENDER_RC)"; }
  done
  [ "$SENDER_RC" = 0 ] || { tail -n 20 "$SHM/$ID.sender.err" >&2; wstop K3 "the sender exited $SENDER_RC"; }
  [ -s "$SHM/$ID.stamps.csv" ] || wstop K3 "the sender wrote no stamp file"
  json="$(sed -n 's/^RF_ROUTE_LOOP //p' "$out")"
  sjson="$(sed -n 's/^RF_SENDER //p' "$SHM/$ID.sender.out")"
  case "$json" in "{\"window\":\"$ID\","*) ;; *) wstop K3 "RF_ROUTE_LOOP names another window" ;; esac
  case "$sjson" in "{\"window\":\"$ID\","*) ;; *) wstop K3 "RF_SENDER names another window" ;; esac
  why="$(parse_kv T k2 k4 k7 k9 k10 k11 <<< "$(sed -n 's/^RF_CHECKS //p' "$out")")" || wstop K3 "RF_CHECKS: $why"
  parse_kv T k2 k4 k7 k9 k10 k11 <<< "$(sed -n 's/^RF_CHECKS //p' "$out")" > /dev/null
  why="$(parse_kv SND k11 k12 lag_p99_ns dec_p99_ns <<< "$(sed -n 's/^RF_SENDER_CHECKS //p' "$SHM/$ID.sender.out")")" \
    || wstop K3 "RF_SENDER_CHECKS: $why"
  parse_kv SND k11 k12 lag_p99_ns dec_p99_ns <<< "$(sed -n 's/^RF_SENDER_CHECKS //p' "$SHM/$ID.sender.out")" > /dev/null
  for v in "$T_k2" "$T_k4" "$T_k7"; do case "$v" in ok | stop) ;; *) wstop K3 "RF_CHECKS: '$v' is not ok or stop" ;; esac; done
  for v in "$T_k9" "$T_k10" "$T_k11" "$SND_k11" "$SND_k12"; do case "$v" in ok | void) ;; *) wstop K3 "check value '$v' is not ok or void" ;; esac; done
  [[ "$SND_lag_p99_ns" =~ ^[0-9]+$ ]] && [[ "$SND_dec_p99_ns" =~ ^[0-9]+$ ]] || wstop K3 "RF_SENDER_CHECKS: p99 values not integers"
  SND_overload="$(json_value "$sjson" overload || true)"
  SND_lag_p999="$(json_value "$sjson" lag_p999_ns || true)"
  [ -n "$SND_overload" ] && [ -n "$SND_lag_p999" ] || wstop K3 "RF_SENDER lacks overload or lag_p999_ns"
  wok K3
  checks="$(sed -n 's/.*"checks":\({[^}]*}\).*/\1/p' <<< "$json")"
  [ "$T_k2" = ok ] || wstop K2 "test: $checks"
  wok K2
  [ "$T_k7" = ok ] || wstop K7 "test: $checks"
  wok K7

  # 10. K4: the engine and Redis alive; the test's part (on: no fetch failure).
  alive "$ENGINE_PID" && curl -fsS "http://$CONTROL/stats" -o "$SHM/stats" 2> /dev/null || wstop K4 "the fake engine is gone"
  [ "$(redis-cli -p "$REDIS_PORT" ping 2> /dev/null | tr -d '\r')" = PONG ] || wstop K4 "Redis does not answer"
  [ "$T_k4" = ok ] || wstop K4 "test: $checks"
  wok K4

  # 11. K5: no scope left (systemd collects an empty scope shortly after).
  if ! wait_no_units 5; then
    clean_units
    wstop K5 "a unit was left after the window"
  fi
  wok K5

  # 13 (before 12, so that a stopped window's stderr file is still there for
  # the trap). K6: CPU 0 busy more than 0.8 of a core.
  R_cpu0_busy_ticks="$(delta "$B_cpu0b" "$A_cpu0b")"
  R_cpu0_total_ticks="$(delta "$B_cpu0t" "$A_cpu0t")"
  if k6_stops "$R_cpu0_busy_ticks" "$R_cpu0_total_ticks"; then
    wstop K6 "CPU 0 busy $R_cpu0_busy_ticks of $R_cpu0_total_ticks ticks"
  fi
  wok K6

  # The voids: K9, K10, K11 (test and sender), K12 (sender; in the
  # self-check only its overload part, its p99.9 part is recorded).
  [ "$T_k9" = ok ] || wvoid K9 "test: $checks"
  [ "$T_k10" = ok ] || wvoid K10 "test: $checks"
  [ "$T_k11" = ok ] || wvoid K11 "test: $checks"
  [ "$SND_k11" = ok ] || wvoid K11 "sender: k11 void"
  if [ "$case" = selfcheck ]; then
    [ "$SND_overload" = false ] || wvoid K12 "sender: overload"
    [ "$SND_k12" = ok ] || add_reason "K12 p99.9 part recorded only in the self-check: sender lag p99.9 $SND_lag_p999 ns"
  else
    [ "$SND_k12" = ok ] || wvoid K12 "sender: overload $SND_overload, lag p99.9 $SND_lag_p999 ns"
  fi
  for k in K9 K10 K11 K12; do wok "$k"; done

  # 12. The stderr file: lines through RF_SETUP kept; K1 on them; lines
  #     counted; a voided window's last 200 lines kept; the file removed.
  sed '/^RF_SETUP /q' "$log" > "$OUT/startup/$ID.txt"
  read -r R_prefix_cache_route_lines R_other_stderr_lines <<< \
    "$(awk 'f { if (/prefix_cache_route/) p++; else o++ } /^RF_SETUP / { f = 1 } END { print p + 0, o + 0 }' "$log")"
  why=""
  n="$(grep -c '^RF_SETUP ' "$log" || true)"
  if [ "$n" != 1 ]; then
    why="$n RF_SETUP lines"
  elif ! miss="$(k1_missing "$OUT/startup/$ID.txt" "$cpus" "$arm")"; then
    why="start-up lines missing: $(echo "$miss" | paste -sd '|' -)"
  else
    why="$(setup_mismatch "$(sed -n 's/^RF_SETUP //p' "$OUT/startup/$ID.txt")" "$case" "$cpus" "$pods" "$arm" "$seed" "$count")" || true
  fi
  if [ -n "$why" ] || [ "$(window_result)" = void ]; then
    tail -n 200 "$log" > "$OUT/startup/$ID.tail.txt"
  fi
  rm -f "$log"
  [ -z "$why" ] || wstop K1 "$why"
  wok K1

  # 14. The raw lines, the window's check line, the stamps; the log.
  WIN_RESULT="$(window_result)"
  WIN_LAG_P99="$SND_lag_p99_ns"; WIN_DEC_P99="$SND_dec_p99_ns"
  runner_values "$arm"
  echo "$json" >> "$OUT/raw-test.jsonl"
  echo "$sjson" >> "$OUT/raw-sender.jsonl"
  runner_json >> "$OUT/raw-runner.jsonl"
  window_line "$WIN_RESULT"
  gzip -n -c "$SHM/$ID.stamps.csv" > "$OUT/stamps/$ID.csv.gz"
  rm -f "$out" "$SHM/$ID.sender.out" "$SHM/$ID.sender.err" "$SHM/$ID.stamps.csv" "$SHM/endpoints-$ID.yaml" \
    "$SHM/info.A" "$SHM/info.B" "$SHM/close.out" "$SHM/open.out" "$SHM/stats"
  say "$(date -u +%H:%M:%SZ) window $ID: $WIN_RESULT (${W_REASONS:-no reason}); sender lag p99 $SND_lag_p99_ns ns, decision p99 $SND_dec_p99_ns ns"
}

window_result() {
  local k v
  for k in K9 K10 K11 K12; do
    v="W$k"
    [ "${!v}" != void ] || { echo void; return 0; }
  done
  echo ok
}

# setup_mismatch <RF_SETUP fields> <case> <cpus> <pods> <arm> <seed> <count_s>:
# K1 on the RF_SETUP line (5.3 of the code design). Prints the first
# difference; returns 1 if there is one.
setup_mismatch() {
  local line="$1" case="$2" cpus="$3" pods="$4" arm="$5" seed="$6" count="$7" why key want got
  why="$(parse_kv U "${SETUP_KEYS[@]}" <<< "$line")" || { echo "RF_SETUP: $why"; return 1; }
  parse_kv U "${SETUP_KEYS[@]}" <<< "$line" > /dev/null
  local env="$AIBRIX_ENV_OFF" stale=600000
  if [ "$arm" = on ]; then env="$AIBRIX_ENV_ON"; stale=5050; fi
  for key in "window=$ID" "case=$case" "round=$W_ROUND" "cpus=$cpus" "pods=$pods" "arm=$arm" "position=$W_POSITION" "seed=$seed" "hello_seed=$seed" \
    "count_s=$count" "cgroup=$SCOPE_CG" "cpu_max=$((cpus * QUOTA_PERIOD))_$QUOTA_PERIOD" "cpu_max_burst=0" \
    "gomaxprocs=$cpus" "cpus_allowed=$TEST_CPUS" "uid=$UID_N" "euid=$UID_N" "aibrix_env=$env" \
    "strategy=prefix-cache" "stale_threshold_ms=$stale" "payload_sha256=$PAYLOAD_SHA" "payload_encoding=plain" \
    "prompt_pool_sha256=$POOL_SHA" "prompts=4096" "redis=127.0.0.1:$REDIS_PORT" "blacklist_enabled=false" \
    "klog=stderr-file-tmpfs-no-reader" "stderr_path=/dev/shm/rf-m3-$ID.log" "go=go1.22.6" "listen=$LISTEN"; do
    want="${key#*=}"; key="${key%%=*}"
    got="U_$key"
    [ "${!got}" = "$want" ] || { echo "RF_SETUP $key=${!got}, expected $want"; return 1; }
  done
  [ "$U_uid" != 0 ] || { echo "RF_SETUP uid=0"; return 1; }
  [ -n "$U_payload_model" ] || { echo "RF_SETUP payload_model is empty"; return 1; }
}

# runner_values <arm>: the R_<field> values of raw-runner.jsonl.
runner_values() {
  R_window="$ID"; R_arm="$1"; R_t0_real_ns="$T0_REAL_NS"
  R_a_start_rel_ns="$A_start"; R_a_end_rel_ns="$A_end"; R_b_start_rel_ns="$B_start"; R_b_end_rel_ns="$B_end"
  R_band_a_ok="$(band_ok "$A_start" "$A_end" 7000 7200)"
  R_band_b_ok="$(band_ok "$B_start" "$B_end" "$W_END_MS" $((W_END_MS + 200)))"
  R_mem_a_rel_ns="$mem_a_rel"; R_dirty_kb_a="$dirty_a"; R_writeback_kb_a="$writeback_a"
  R_mem_b_rel_ns="$mem_b_rel"; R_dirty_kb_b="$dirty_b"; R_writeback_kb_b="$writeback_b"
  R_scope_usage_usec="$(delta "$B_usage" "$A_usage")"
  R_scope_nr_periods="$(delta "$B_nrp" "$A_nrp")"
  R_scope_nr_throttled="$(delta "$B_nrt" "$A_nrt")"
  R_scope_throttled_usec="$(delta "$B_thr" "$A_thr")"
  R_test_run_delay_ns="$(delta "$B_rdelay" "$A_rdelay")"
  R_clk_tck="$CLK_TCK"
  R_cpu123_busy_ticks="$(delta "$B_c123b" "$A_c123b")"
  R_cpu123_steal_ticks="$(delta "$B_c123s" "$A_c123s")"
  R_redis_cpu_user_s="$(fmt_micros "$(delta "$B_rus" "$A_rus")")"
  R_redis_cpu_sys_s="$(fmt_micros "$(delta "$B_rsy" "$A_rsy")")"
  R_redis_commands="$(delta "$B_rcmd" "$A_rcmd")"
  R_redis_run_delay_ns="$(delta "$B_rsched" "$A_rsched")"
  R_sync_ns="$LAST_SYNC_NS"
}

# drain_sync: the end of a drain: the log to disk, then sync, timed (the next
# window's sync_ns; the last one goes to meta.txt).
drain_sync() {
  local s e
  flush_log
  s="${EPOCHREALTIME/./}"
  sync
  e="${EPOCHREALTIME/./}"
  LAST_SYNC_NS=$(((10#$e - 10#$s) * 1000))
}

# --- cell-rounds --------------------------------------------------------------

# run_cell_round <case> <round> <cpus> <pods> <position> <count_s> [rerun]:
# the cell-round's three windows in time order, then its cell line (and for
# P1's round 1 the gate). Sets CELL_RESULT (ok or void) and CELL_DEC (the
# three windows' decision p99) and CELL_ARMS.
run_cell_round() {
  local case="$1" round="$2" cpus="$3" pods="$4" position="$5" count="$6" suffix="${7:+-rerun}"
  local cr="$case-r$round-c$cpus-p$pods" seed k arm on_lag="" results="" k12x=ok reason
  local -a off_lags=()
  seed="$(cell_seed "$case" "$round" "$cpus" "$pods")"
  W_END_MS=$((7200 + count * 1000))
  CELL_DEC=(); CELL_ARMS=(); CELL_RESULT=ok
  for k in 1 2 3; do
    arm="$(window_arm "$case" "$position" "$k")"
    run_window "$cr-w$k$suffix" "$case" "$round" "$cpus" "$pods" "$arm" "$position" "$seed" "$count"
    results="$results $WIN_RESULT"
    CELL_DEC+=("$WIN_DEC_P99"); CELL_ARMS+=("$arm")
    if [ "$arm" = off ]; then off_lags+=("$WIN_LAG_P99"); else on_lag="$WIN_LAG_P99"; fi
    [ "$WIN_RESULT" = ok ] || CELL_RESULT=void
    if [ "$case" = selfcheck ] && [ "$WIN_RESULT" != ok ]; then
      flush_log
      stop 1 "self-check: window $ID void ($W_REASONS)"
    fi
    [ "$k" = 3 ] || drain_sync
  done
  reason="windows:$results"
  if [ "$case" = p1 ]; then
    reason="$reason; the cross-window K12 is not applied to P1"
  elif k12x_voids "$on_lag" "${off_lags[0]}" "${off_lags[1]}"; then
    k12x=void; CELL_RESULT=void
    reason="$reason; K12x: on-arm lag p99 $on_lag ns, off ${off_lags[0]} and ${off_lags[1]} ns"
  fi
  echo "cell $cr$suffix K12x=$k12x result=$CELL_RESULT reason=$reason" >> "$OUT/checks.txt"
  say "$(date -u +%H:%M:%SZ) cell $cr$suffix: $CELL_RESULT"
  if [ "$case" = selfcheck ] && [ "$CELL_RESULT" != ok ]; then
    flush_log
    stop 1 "self-check: cell-round $cr void ($reason)"
  fi
  CELL_ID="$cr$suffix"
}

# The gate's line from the last cell-round (P1 round 1). Prints pass, fail
# or void.
gate_line() {
  local i p1="" offs=() d1 result
  for i in 0 1 2; do
    if [ "${CELL_ARMS[$i]}" = p1 ]; then p1="${CELL_DEC[$i]}"; else offs+=("${CELL_DEC[$i]}"); fi
  done
  d1="$(gate_2d1 "$p1" "${offs[0]}" "${offs[1]}")"
  if [ "$CELL_RESULT" != ok ]; then result=void
  elif gate_passes "$p1" "${offs[0]}" "${offs[1]}"; then result=pass
  else result=fail; fi
  echo "gate $CELL_ID d1_ns=$d1 result=$result" >> "$OUT/checks.txt"
  say "$(date -u +%H:%M:%SZ) P1's gate $CELL_ID: 2 d_1 = $d1 ns, $result"
  echo "$result"
}

# --- the session ----------------------------------------------------------------
session() {
  local entry c r cpus pods pos count result rc
  # 1. The probes (exit 2 on failure).
  : > "$OUT/probes.txt"
  probe_v V1 1
  probe_v V2 2
  probe_spin v4a 1
  probe_spin v4b 2
  flush_log

  # 2. The self-check's short round (any failure or void stops, exit 1),
  #    then the trap's clean-up once, and C4 again.
  read -r c r cpus pods pos count <<< "${PLAN[0]}"
  [ "$c" = selfcheck ] || stop 1 "harness: the plan does not start with the self-check"
  run_cell_round "$c" "$r" "$cpus" "$pods" "$pos" "$count"
  drain_sync
  cleanup units
  wait_no_units 5 || stop 2 "C4 after the self-check: $(units_left | tr '\n' ' ')"
  flush_log

  # 3. The idle wait, recorded.
  if [ "$SMOKE" = 1 ]; then
    echo "idle: not waited for (smoke)" >> "$OUT/meta.txt"
  else
    say "$(date -u +%H:%M:%SZ) waiting up to ${IDLE_MAX_S}s for an idle machine"
    flush_log
    rc=0
    rf_wait_idle "$IDLE_MAX_S" > "$W/idle.log" 2>&1 || rc=$?
    case "$rc" in
      0) echo "idle: ok" >> "$OUT/meta.txt" ;;
      1) echo "idle: not reached ($(rf_state || echo 'state unreadable'))" >> "$OUT/meta.txt" ;;
      *) cat "$W/idle.log" >&2
         echo "idle: not reached (the state could not be read; rf_wait_idle exit $rc)" >> "$OUT/meta.txt" ;;
    esac
  fi
  sync

  # 4. P1's gate round; a void is re-run at once, once (D11).
  read -r c r cpus pods pos count <<< "${PLAN[1]}"
  [ "$c $r" = "p1 1" ] || stop 1 "harness: the plan's second cell-round is not P1's gate round"
  run_cell_round "$c" "$r" "$cpus" "$pods" "$pos" "$count"
  result="$(gate_line)"
  drain_sync
  if [ "$result" = void ]; then
    run_cell_round "$c" "$r" "$cpus" "$pods" "$pos" "$count" rerun
    result="$(gate_line)"
    drain_sync
  fi
  # K8 is a gate that failed: only that counts as P1's gate failing (5.18,
  # "If it fails"). A gate void twice (K9-K12) stops too, as a harness fault,
  # not K8: it allows the one repeat after a fix and does not end M3.
  case "$result" in
    pass) ;;
    fail) stop 1 "K8 in $CELL_ID: P1's gate failed (2 x p1 - off1 - off2 must be at least 4000000 ns)" ;;
    *) stop 1 "P1's gate void twice, the last in $CELL_ID (K9-K12 voids; not K8): see checks.txt" ;;
  esac

  # 5, 6. The main rounds, then P1's rounds 2-5, in the plan's order.
  for entry in "${PLAN[@]:2}"; do
    read -r c r cpus pods pos count <<< "$entry"
    run_cell_round "$c" "$r" "$cpus" "$pods" "$pos" "$count"
    drain_sync
    [ "$CELL_RESULT" = ok ] || RERUNS+=("$entry")
  done

  # 7. One re-run of each voided cell-round, whole, same seed and positions.
  for entry in ${RERUNS[@]+"${RERUNS[@]}"}; do
    read -r c r cpus pods pos count <<< "$entry"
    run_cell_round "$c" "$r" "$cpus" "$pods" "$pos" "$count" rerun
    drain_sync
  done

  # 8. Done.
  echo "last sync ns: $LAST_SYNC_NS" >> "$OUT/meta.txt"
  echo "done: $(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$OUT/meta.txt"
}

main() {
  export LC_ALL=C
  check_inputs
  setup
  session
  say "$(date -u +%H:%M:%SZ) done"
  if [ "$SMOKE" = 1 ]; then
    flush_log
    echo "smoke output (not a result): $OUT" >&2
    cat "$OUT/checks.txt" >&2
  fi
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  main "$@"
fi
