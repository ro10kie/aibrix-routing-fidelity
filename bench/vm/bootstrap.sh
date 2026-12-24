#!/usr/bin/env bash
# The rented machine's side of the scrape-path measurements (docs/design.md,
# section 5.17, amendment E1). It is uploaded inside the bundle that
# bench/make-scrape-bundle.sh makes, and run on a GCP n2-standard-8 VM
# (Debian 12, x86_64, --threads-per-core=1).
#
# - `bootstrap.sh m1` (or m2, m3, or session) starts a run detached from the SSH
#   session, so a dropped window does not stop it, and follows its log. Each
#   run gets its own directory, /opt/scrape-bench/runs/<UTC stamp>-<m>, and
#   runs from a copy of the bundle there, so re-extracting the upload cannot
#   touch it.
# - The detached child (`--child <m> <run dir>`) checks the bundle and the
#   machine, stops Debian's apt timers and unattended upgrades for this boot
#   (and records that in machine.txt), installs what is missing (git, curl,
#   Go 1.22.6 with its sha256 checked), fetches AIBrix at the fixed commits
#   from the public repository, and calls the measurement's runner:
#   - m1: bench/run-scrape-bench.sh;
#   - m2: bench/scrape/run-scrape-loop.sh;
#   - m3: bench/scrape/run-route-loop.sh (docs/design.md 5.18), which also
#     needs redis-server (installed here) and passwordless sudo for
#     systemd-run, systemctl and chrt. M3 runs alone: a session cannot hold it.
# - A session bundle (BUNDLE says "measurements: session") lists several
#   steps, one "step: <m> <payload path or none>" line each. The child does
#   the checks, the installs, the fetch and the reading of the identity
#   strings once, then calls one runner per step, in the listed order, each
#   with its own work directory ($RUN/work-<n>) and its own run directory in
#   the result (the runner names it: m1-20865462-<payload>, m2-20865462,
#   m2-20865462-<payload>). Each runner waits for an idle machine itself. A
#   step that fails stops the steps after it: the archive is then -FAILED,
#   and STATUS names the failed step and the steps that did not run.
# - A pull-request bundle (docs/design.md 5.19, P1-D (a)) is an m1 bundle on
#   upstream's sample whose BUNDLE also carries "pull request: pr<n>",
#   "base: <commit>", "head: <commit>", "head url: <URL>" and optionally
#   "head ref: refs/...". M1 then compares the base, fetched from the public
#   repository, with the head, fetched from the head url (by the ref if one
#   is given, for example refs/pull/<N>/head of a draft in upstream, else by
#   its hash), in place of the pin and main; the runner labels them with
#   "role: base" and "role: head" in meta.txt. A fork's URL names a GitHub
#   account, so it stays in BUNDLE and on the console: the head's meta.txt
#   then says only where to find it (HEAD_SOURCE, see head_source). BUNDLE is
#   scanned for the machine's identity strings before the fetch, so that a
#   hit there stops the run before the timed work, not at the final scan.
#   STATUS repeats the pull request's name, base and head. A pull request's
#   BUNDLE may also say "second benchmark: <file> <name>" (docs/design.md
#   5.23, P3-B (b)): the M1 runner then runs that benchmark of the head's
#   file too, at both commits (M1_SECOND_BENCH_FILE, M1_SECOND_BENCH). It may
#   also say "head benchmark: <file> <name>" (docs/design.md 5.24, P4-E):
#   the M1 runner then runs that benchmark at the head only
#   (M1_HEAD_BENCH_FILE, M1_HEAD_BENCH).
# - A pull request's M2 (docs/design.md 5.24, R4-H) is an m2 bundle whose
#   BUNDLE carries, after "payload: <payload>", "frames: <path>" (the
#   capture's load.jsonl.xz, bundled) and "m2 encoding: plain", then the
#   pull-request lines with "variant: <commit>" between "base:" and "head:".
#   The base is fetched from upstream, the head from the head url (by the ref
#   if one is given, else by its hash) and the variant from the head url by
#   its hash. The M2 runner then measures the three commits, labelled base,
#   variant and head (M2_ROLES, M2_HEAD_SOURCE, M2_FRAMES, M2_FRAMES_NAME),
#   into m2-scale-<base[:8]>; xz-utils is installed if xz is missing. STATUS
#   repeats the pull request's name, base, variant and head.
# - On exit, success or not, it scans every result file for this machine's
#   identity strings (user, home, host, instance, project, IPs), after
#   masking this run's own paths and names in a copy (mask_own_text), writes
#   STATUS and SHA256SUMS, and packs one archive into /opt/scrape-bench/out:
#   - rf-scrape-<m>[-<payload>]-<stamp>.tar.gz when the run and the scan
#     passed (<m> is m1, m2, m3 or session);
#   - the same name ending in -FAILED.tar.gz otherwise.
#   The archive is written under a ".partial-" name and renamed at the very
#   end, so a half-written archive never carries a final name.
# - `bootstrap.sh status` says whether the latest run is running, finished
#   ok, FAILED (and at which step), or died without writing STATUS. For a
#   session it also lists the steps, what each is, its rough duration, and
#   which one runs now.
# - `bootstrap.sh --identity-check <file>...` is called back by the runners
#   right after their build: it stops early (exit 2) if an identity string
#   occurs in the test binaries or the payload, before any timed work.
#
# The identity strings are only ever held in shell variables; nothing here
# prints them, and the script never uses `set -x`.
#
# Exit codes: 0 done; 1 other failure; 2 a precondition or input check
# failed; 3 fewer than 2,000 CPU samples under the focus (from the M1
# runner). Runner settings such as M1_ORDER pass through the environment.
#
# Usage: bash rf-scrape-bundle/bench/vm/bootstrap.sh m1|m2|m3|session|status
set -euo pipefail

# Constants (docs/design.md 5.17 and its amendment E1).
RF=/opt/scrape-bench                                  # work directory; names no user
PIN=1d3b1b005a06f3c548f672aee8a400a1054dbc0d          # the pinned AIBrix commit
MAIN=20865462417ca930ba112fea19ce46ed590b743e         # upstream main of 2026-12-09
AIBRIX_URL=https://github.com/vllm-project/aibrix.git
# Where a pull request's head came from, if from a fork, as its meta.txt
# "aibrix:" line says it (after "<head>, "); see head_source.
# harness/scrapeimport.py checks the same text.
HEAD_SOURCE="fetched from the pull request's fork (head url in bundle/BUNDLE) (depth 1), exported with git archive"
GO_URL=https://go.dev/dl/go1.22.6.linux-amd64.tar.gz
# From https://go.dev/dl/?mode=json&include=all (checked 2026-12-09; 68,973,343 bytes).
GO_SHA256=999805bed7d9039ec3da1a53bfbcafc13e367da52aa823cb60b68ba22d44c616
GO_WANT="go version go1.22.6 linux/amd64"
MD=http://metadata.google.internal/computeMetadata/v1  # GCE metadata server
MIN_FREE_GB=5
ZONE_HINT=us-central1-a                               # only used in printed commands
INSTANCE_HINT=scrape-bench                            # the VM's name; only used in printed commands
# The bundle's own names (bench/make-scrape-bundle.sh): its files, as
# repository paths and as file names, its directory, the result directory,
# and the upload's name. The privacy scan masks them, and the work directory
# $RF with every path under it, before it searches (mask_own_text).
OWN_NAMES=(
  bench/run-scrape-bench.sh bench/scrape/run-scrape-loop.sh bench/make-scrape-bundle.sh
  bench/vm/bootstrap.sh bench/vm/common.sh bench/scrape/loop_test.go
  bench/scrape/fakeengine/main.go bench/scrape/fakeengine/main_test.go
  bench/scrape/run-route-loop.sh bench/scrape/routeloop_test.go bench/scrape/route-order.txt
  bench/scrape/routesender/main.go bench/scrape/routesender/clock_linux.go
  bench/scrape/routesender/clock_other.go bench/scrape/routesender/main_test.go
  bench/scrape/routeengine/main.go bench/scrape/routeengine/main_test.go
  run-scrape-bench.sh run-scrape-loop.sh make-scrape-bundle.sh bootstrap.sh common.sh
  run-route-loop.sh routeloop_test.go route-order.txt clock_linux.go clock_other.go
  rf-scrape-bundle.tar.gz rf-scrape-bundle-session.tar.gz rf-scrape-bundle rf-scrape-result
)
# Debian's background package jobs, stopped before the run (stop_apt_units).
# The timers first, so that nothing new starts while the services stop.
APT_UNITS=(apt-daily.timer apt-daily-upgrade.timer apt-daily.service apt-daily-upgrade.service unattended-upgrades.service)
# Rough durations on the n2-standard-8 machine, in minutes. They are only
# printed (the plan of a session, and status); nothing waits on them.
# bench/make-scrape-bundle.sh prints the same numbers.
SETUP_MIN=5        # checks, packages, Go and AIBrix, on a bare image
IDLE_MAX_MIN=10    # each runner waits at most this long for an idle machine
IDLE_LAST_MIN=3    # how long that wait took last time
M1_PAYLOAD_MIN=3   # M1 on a payload at main only
M2_MIN=22          # M2's cases (12 cases x 5 rounds x about 21 s)
M2_BUILD_MIN=2     # M2's build and pre-checks
M3_MIN=87          # M3 (5.18): the self-check 5, the idle wait up to 10, 75 windows 65, re-runs 7
M3_BUILD_MIN=15    # M3's packages, checks, build and helper tests: with SETUP_MIN, 5.18's set-up of 20
M2PR_MIN=160       # a pull request's M2 (5.24, R4-H): 270 cases x about 21 s, 60 min more for the warm-ups at 1 s (R4-M (b)), and 30 engine starts
M2PR_BUILD_MIN=6   # its three builds and pre-checks

# State of one run, set by run_child (and by the tests).
M=""             # m1, m2, m3 or session
RUN=""           # the run directory
STAGE=""         # the directory that is packed: $RUN/rf-scrape-result
B=""             # the bundle copy the child runs from
STEP=none        # the current step, for STATUS
STARTED=""
STOP_REASON=""
HARNESS_COMMIT=""
PAYLOAD=""       # the payload's repository path, or empty
COMMITS=""       # the AIBrix commits of this run, separated by spaces
STEPS=()         # the steps, "<m> <payload path or none>" each; one for m1, m2 or m3
STEP_INDEX=0     # the session step that runs now (1, 2, ...); 0 before the first
M2_ENCODING=""   # a session's "m2 encoding:" (gzip or plain); empty otherwise
APT_STOP="not tried"  # what stop_apt_units did; the "apt units:" line of machine.txt
PR_NAME=""       # a pull-request bundle's "pull request:" (pr<n>); empty otherwise
PR_BASE=""       # its "base:" commit
PR_HEAD=""       # its "head:" commit
PR_HEAD_URL=""   # its "head url:", the repository the head is fetched from
PR_HEAD_REF=""   # its optional "head ref:", the ref there that points at the head
PR_SECOND_FILE=""  # its optional "second benchmark:": the benchmark's file in the head
PR_SECOND_NAME=""  # and its name
PR_HEAD_BENCH_FILE=""  # its optional "head benchmark:": the file of a benchmark at the head only
PR_HEAD_BENCH_NAME=""  # and its name
PR_VARIANT=""    # a pull request's M2: its "variant:" commit (empty for M1)
PR_FRAMES=""     # and its "frames:", the bundled frames file's repository path

# The identity strings: kind, how to match it ("word" or "fixed"), value.
ID_KIND=()
ID_MODE=()
ID_VALUE=()
IDS_LOADED=0

usage() {
  echo "usage: bootstrap.sh m1|m2|m3|session|status" >&2
  exit 2
}

# ---------------------------------------------------------------- helpers

# The part after the last "/". The metadata server answers machine type and
# zone as projects/<project number>/machineTypes/<type>; only <type> is kept,
# because the project number is private.
last_part() {
  echo "${1##*/}"
}

# The image as it may be recorded: debian-cloud/<name> for Google's public
# Debian images, and nothing else (a private image's path names a project).
image_label() {
  case "$1" in
    projects/debian-cloud/global/images/?*) echo "debian-cloud/${1##*/}" ;;
    *) echo "(not a public debian-cloud image; name omitted)" ;;
  esac
}

# The value of "<key>: " in a key: value file, first match only.
file_value() {
  local v
  v="$(sed -n "s/^$1: //p" "$2" 2>/dev/null || true)"
  echo "${v%%$'\n'*}"
}

# The value of "<key>:" in lscpu's output (saved in a file).
lscpu_value() {
  local v
  v="$(sed -n "s/^$2:[[:space:]]*//p" "$1")"
  echo "${v%%$'\n'*}"
}

# A field of /etc/os-release, without quotes.
os_value() {
  local v
  v="$(sed -n "s/^$1=//p" /etc/os-release)"
  v="${v%%$'\n'*}"
  v="${v#\"}"
  echo "${v%\"}"
}

# The meaning of an exit code (docs/design.md 5.17, the shared exit codes), as
# the machine's runners use them. Exit 4 (a cross-check) and a count that
# differs (3) come from the laptop's import only, never from this machine.
exit_meaning() {
  case "$1" in
    0) echo "done" ;;
    2) echo "a precondition or input check failed" ;;
    3) echo "fewer than 2,000 CPU samples under the focus" ;;
    *) echo "other failure" ;;
  esac
}

# The payload's short name: its base name without .txt.
payload_base() {
  local p="${1##*/}"
  echo "${p%.txt}"
}

# Reads one value from the GCE metadata server.
md() {
  curl -fsS --max-time 5 -H 'Metadata-Flavor: Google' "$MD/$1"
}

# Starts a step: remembered for STATUS, printed, and logged in steps.txt.
step() {
  STEP="$1"
  echo "== $(date -u +%H:%M:%SZ) $1"
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $1" >> "$STAGE/steps.txt"
}

# Stops the run with an exit code and a reason; the EXIT trap packs.
stop() {
  STOP_REASON="$2"
  echo "stop: $2" >&2
  exit "$1"
}

# ---------------------------------------------------------- the bundle

# True if the bundle's BUNDLE file lists measurement $2.
bundle_lists() {
  local v
  [ -f "$1/BUNDLE" ] || return 1
  v="$(file_value measurements "$1/BUNDLE")"
  case " $v " in
    *" $2 "*) return 0 ;;
    *) return 1 ;;
  esac
}

# verify_bundle <bundle dir> <m>: every file matches SHA256SUMS, there is no
# file that SHA256SUMS does not list, and BUNDLE lists the measurement.
# Prints the reason and returns 1 otherwise.
verify_bundle() {
  local dir="$1" m="$2" listed present
  if [ ! -f "$dir/BUNDLE" ] || [ ! -f "$dir/SHA256SUMS" ]; then
    echo "BUNDLE or SHA256SUMS is missing"
    return 1
  fi
  if [ "$(file_value bundle "$dir/BUNDLE")" != rf-scrape ]; then
    echo "BUNDLE does not start with 'bundle: rf-scrape'"
    return 1
  fi
  # sha256sum's own report goes to stderr, so that the caller's message
  # stays one line.
  if ! (cd "$dir" && sha256sum --check --strict --quiet SHA256SUMS >&2); then
    echo "a file differs from SHA256SUMS"
    return 1
  fi
  listed="$(sed 's/^[0-9a-f]*  //' "$dir/SHA256SUMS" | LC_ALL=C sort)"
  present="$(cd "$dir" && find . -type f ! -path ./BUNDLE ! -path ./SHA256SUMS | sed 's|^\./||' | LC_ALL=C sort)"
  if [ "$listed" != "$present" ]; then
    echo "the bundle holds files that SHA256SUMS does not list (or lacks some)"
    return 1
  fi
  if ! bundle_lists "$dir" "$m"; then
    echo "this bundle was not made for $m (BUNDLE: $(file_value measurements "$dir/BUNDLE"))"
    return 1
  fi
}

# check_pull_request <BUNDLE file>: reads a pull-request bundle's four lines
# and its optional "head ref:" into PR_NAME, PR_BASE, PR_HEAD, PR_HEAD_URL and
# PR_HEAD_REF (and its optional "second benchmark:" and "head benchmark:"
# into PR_SECOND_* and PR_HEAD_BENCH_*; for a pull request's M2 its
# "variant:" and "frames:" into PR_VARIANT and PR_FRAMES), and stops (exit 2)
# on lines that bench/make-scrape-bundle.sh would not write. A bundle without
# any of them leaves them empty. The rules are the maker's and the importer's: the run
# directories are m1-<commit[:8]>, so base and head must differ in their
# first 8 characters;
# the URL is a plain https GitHub repository, so it carries no credentials,
# query or path of its own; the ref is a plain refs/ name, as git takes it.
check_pull_request() {
  local LC_ALL=C
  local f="$1" k n present=0 name base head url ref="" has_ref has_second second="" second_file="" second_name=""
  local has_headb headb="" headb_file="" headb_name="" has_variant has_frames variant="" frames=""
  local frames_re='^([A-Za-z0-9][A-Za-z0-9_.-]*/)*[A-Za-z0-9][A-Za-z0-9_.-]*\.jsonl\.xz$'
  local url_re='^https://github\.com/[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$' ref_re='^refs/[A-Za-z0-9._/-]+$'
  local second_re='^(([A-Za-z0-9][A-Za-z0-9_.-]*/)+[A-Za-z0-9][A-Za-z0-9_.-]*_test\.go) (Benchmark[A-Za-z0-9_]+)$'
  for k in "pull request" base head "head url"; do
    n="$(grep -c "^$k:" "$f" || true)"
    [ "$n" -le 1 ] || stop 2 "BUNDLE has $n '$k:' lines"
    present=$((present + n))
  done
  has_ref="$(grep -c "^head ref:" "$f" || true)"
  [ "$has_ref" -le 1 ] || stop 2 "BUNDLE has $has_ref 'head ref:' lines"
  has_second="$(grep -c "^second benchmark:" "$f" || true)"
  [ "$has_second" -le 1 ] || stop 2 "BUNDLE has $has_second 'second benchmark:' lines"
  has_headb="$(grep -c "^head benchmark:" "$f" || true)"
  [ "$has_headb" -le 1 ] || stop 2 "BUNDLE has $has_headb 'head benchmark:' lines"
  has_variant="$(grep -c "^variant:" "$f" || true)"
  [ "$has_variant" -le 1 ] || stop 2 "BUNDLE has $has_variant 'variant:' lines"
  has_frames="$(grep -c "^frames:" "$f" || true)"
  [ "$has_frames" -le 1 ] || stop 2 "BUNDLE has $has_frames 'frames:' lines"
  if [ "$present" = 0 ]; then
    [ "$has_ref" = 0 ] || stop 2 "BUNDLE has a 'head ref:' line but no pull request"
    [ "$has_second" = 0 ] || stop 2 "BUNDLE has a 'second benchmark:' line but no pull request"
    [ "$has_headb" = 0 ] || stop 2 "BUNDLE has a 'head benchmark:' line but no pull request"
    [ "$has_variant" = 0 ] || stop 2 "BUNDLE has a 'variant:' line but no pull request"
    [ "$has_frames" = 0 ] || stop 2 "BUNDLE has a 'frames:' line but no pull request"
    return 0
  fi
  [ "$present" = 4 ] || stop 2 "BUNDLE has $present of the 4 pull-request lines (pull request, base, head, head url); a pull-request bundle needs all four"
  name="$(file_value "pull request" "$f")"
  base="$(file_value base "$f")"
  head="$(file_value head "$f")"
  url="$(file_value "head url" "$f")"
  [[ "$name" =~ ^pr[0-9]+$ ]] || stop 2 "BUNDLE's pull request is not pr<number>: $name"
  [[ "$base" =~ ^[0-9a-f]{40}$ ]] || stop 2 "BUNDLE's base is not a full 40-character commit: $base"
  [[ "$head" =~ ^[0-9a-f]{40}$ ]] || stop 2 "BUNDLE's head is not a full 40-character commit: $head"
  [ "$base" != "$head" ] || stop 2 "BUNDLE's base and head are the same commit"
  [ "${base:0:8}" != "${head:0:8}" ] ||
    stop 2 "BUNDLE's base and head both begin with ${base:0:8}: their run directories m1-${base:0:8} would be the same"
  # The pattern allows "." in the repository name, so ".." is refused apart.
  # The URL itself is not printed here: the reason goes into STATUS.
  if ! [[ "$url" =~ $url_re ]] || [[ "$url" == *..* ]]; then
    stop 2 "BUNDLE's head url is not https://github.com/<owner>/<repository>"
  fi
  # Nor the ref: a fork's branch may be named after its owner.
  if [ "$has_ref" = 1 ]; then
    ref="$(file_value "head ref" "$f")"
    if ! [[ "$ref" =~ $ref_re ]] || [[ "$ref" == *..* || "$ref" == *//* || "$ref" == */ || "$ref" == *. \
      || "$ref" == *.lock ]]; then
      stop 2 "BUNDLE's head ref is not refs/<name> (no '..' or '//', not ending in '/', '.' or '.lock')"
    fi
  fi
  # The second benchmark: a _test.go file by its repository path and a
  # benchmark's name, as bench/make-scrape-bundle.sh writes them.
  if [ "$has_second" = 1 ]; then
    second="$(file_value "second benchmark" "$f")"
    if ! [[ "$second" =~ $second_re ]] || [[ "$second" == *..* || "$second" == *//* ]]; then
      stop 2 "BUNDLE's second benchmark is not '<path>/<name>_test.go Benchmark<name>'"
    fi
    second_file="${BASH_REMATCH[1]}" second_name="${BASH_REMATCH[3]}"
  fi
  # The benchmark at the head only: the same form, another name.
  if [ "$has_headb" = 1 ]; then
    headb="$(file_value "head benchmark" "$f")"
    if ! [[ "$headb" =~ $second_re ]] || [[ "$headb" == *..* || "$headb" == *//* ]]; then
      stop 2 "BUNDLE's head benchmark is not '<path>/<name>_test.go Benchmark<name>'"
    fi
    headb_file="${BASH_REMATCH[1]}" headb_name="${BASH_REMATCH[3]}"
    [ "$headb_name" != "$second_name" ] || stop 2 "BUNDLE's head benchmark has the second benchmark's name"
  fi
  # A pull request's M2: the variant, a third commit fetched from the head
  # url, and the frames; M2 on the bundle's payload, plain, and no
  # benchmark of M1's. Its run directory is m2-scale-<base[:8]> and its trees
  # are named after each commit's first 8 characters.
  if [ "$has_variant" = 1 ] || [ "$has_frames" = 1 ]; then
    [ "$has_variant" = 1 ] && [ "$has_frames" = 1 ] || stop 2 "BUNDLE has a 'variant:' line or a 'frames:' line but not both"
    variant="$(file_value variant "$f")"
    frames="$(file_value frames "$f")"
    [[ "$variant" =~ ^[0-9a-f]{40}$ ]] || stop 2 "BUNDLE's variant is not a full 40-character commit: $variant"
    [ "$variant" != "$base" ] && [ "$variant" != "$head" ] || stop 2 "BUNDLE's variant is the base or the head"
    [ "${variant:0:8}" != "${base:0:8}" ] && [ "${variant:0:8}" != "${head:0:8}" ] ||
      stop 2 "BUNDLE's variant begins with the base's or the head's first 8 characters: their trees would be the same"
    if ! [[ "$frames" =~ $frames_re ]] || [[ "$frames" == *..* ]]; then
      stop 2 "BUNDLE's frames is not a repository path ending in .jsonl.xz"
    fi
    [ "$has_second" = 0 ] && [ "$has_headb" = 0 ] || stop 2 "a pull request's M2 bundle has no second benchmark or head benchmark"
    [ "$(file_value measurements "$f")" = m2 ] || stop 2 "a pull request's M2 bundle must say 'measurements: m2'"
    # The payload and the frames are the ones bench/make-scrape-bundle.sh
    # writes, which harness/scrapeimport.py requires.
    [ "$(file_value payload "$f")" = bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt ] ||
      stop 2 "a pull request's M2 bundle must say 'payload: bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt'"
    [ "$frames" = bench/testdata/vllm-0.34-cpu-metrics-2/load.jsonl.xz ] ||
      stop 2 "a pull request's M2 bundle must say 'frames: bench/testdata/vllm-0.34-cpu-metrics-2/load.jsonl.xz'"
    # The variant and the head come from the pull request's fork (the maker's rule).
    [ "$url" != "$AIBRIX_URL" ] || stop 2 "a pull request's M2 bundle takes its head url from a fork, not from upstream"
    [ "$(file_value "m2 encoding" "$f")" = plain ] || stop 2 "a pull request's M2 bundle must say 'm2 encoding: plain'"
    PR_NAME="$name" PR_BASE="$base" PR_HEAD="$head" PR_HEAD_URL="$url" PR_HEAD_REF="$ref"
    PR_VARIANT="$variant" PR_FRAMES="$frames"
    return 0
  fi
  [ "$(file_value measurements "$f")" = m1 ] || stop 2 "a pull-request bundle must say 'measurements: m1'"
  [ "$(file_value payload "$f")" = none ] || stop 2 "a pull-request bundle must say 'payload: none' (M1 on upstream's sample)"
  # Set only now, so that STATUS never repeats lines that were refused.
  PR_NAME="$name" PR_BASE="$base" PR_HEAD="$head" PR_HEAD_URL="$url" PR_HEAD_REF="$ref"
  PR_SECOND_FILE="$second_file" PR_SECOND_NAME="$second_name"
  PR_HEAD_BENCH_FILE="$headb_file" PR_HEAD_BENCH_NAME="$headb_name"
}

# head_source: where a pull request's head came from, as its meta.txt
# "aibrix:" line says it after "<head>, " (harness/scrapeimport.py's
# head_source is the same). Upstream is named with the ref, if any; a fork,
# whose URL and branch may name its owner, only as HEAD_SOURCE.
head_source() {
  if [ "$PR_HEAD_URL" != "$AIBRIX_URL" ]; then
    echo "$HEAD_SOURCE"
  elif [ -n "$PR_HEAD_REF" ]; then
    echo "fetched from $AIBRIX_URL as $PR_HEAD_REF (depth 1), exported with git archive"
  else
    echo "fetched from $AIBRIX_URL (depth 1), exported with git archive"
  fi
}

# ---------------------------------------------------------- the session

# read_steps <BUNDLE file>: the "step: <m> <payload path or none>" lines, in
# order, into STEPS (one "<m> <payload>" string each).
read_steps() {
  local line
  STEPS=()
  while IFS= read -r line; do
    [ -z "$line" ] || STEPS+=("$line")
  done <<< "$(sed -n 's/^step: //p' "$1")"
}

# The measurement and the payload of one STEPS entry. The payload is printed
# empty for "none" (upstream's sample).
step_m() {
  echo "${1%% *}"
}
step_payload() {
  local p="${1#* }"
  [ "$p" = none ] || echo "$p"
}

# A short name for a step: m1-<payload base>, m2-sample, m2-<payload base>.
step_label() {
  if [ -n "$2" ]; then
    echo "$1-$(payload_base "$2")"
  else
    echo "$1-sample"
  fi
}

# The AIBrix commits a step measures: M1 on upstream's sample compares the
# pin with main; everything else runs at main only.
step_commits() {
  if [ "$1" = m1 ] && [ -z "$2" ]; then
    echo "$PIN $MAIN"
  else
    echo "$MAIN"
  fi
}

# check_session_steps: reads a session's steps from the bundle copy and stops
# (exit 2) on a list that this script cannot run. The known steps are the
# ones bench/make-scrape-bundle.sh writes:
#   m1 <payload>   M1 on the bundle's payload, at main
#   m2 none        M2 on upstream's sample
#   m2 <payload>   M2 on the bundle's payload
# Any m2 step needs the engine encoding from BUNDLE ("m2 encoding:"). M3 is
# never a step (code design D21): it runs alone, as bootstrap.sh m3.
check_session_steps() {
  local s seen="|" has_m2=0
  [ -n "$PAYLOAD" ] || stop 2 "this session bundle names no payload"
  read_steps "$B/BUNDLE"
  [ "${#STEPS[@]}" -gt 0 ] || stop 2 "this session bundle lists no steps"
  for s in "${STEPS[@]}"; do
    # The quotes make the payload a literal string, not a pattern.
    case "$s" in
      "m1 $PAYLOAD" | "m2 none" | "m2 $PAYLOAD") ;;
      *) stop 2 "BUNDLE lists an unknown step: $s" ;;
    esac
    case "$seen" in
      *"|$s|"*) stop 2 "BUNDLE lists a step twice: $s" ;;
    esac
    seen="$seen$s|"
    [ "$(step_m "$s")" != m2 ] || has_m2=1
  done
  if [ "$has_m2" = 1 ]; then
    case "$M2_ENCODING" in
      gzip | plain) ;;
      *) stop 2 "BUNDLE has an m2 step but no 'm2 encoding: gzip' or 'm2 encoding: plain' line" ;;
    esac
  fi
}

# What a step is and roughly how long it takes, on one line.
step_text() {
  local m="$1" p="$2" c8="${MAIN:0:8}" wait base
  wait="an idle wait of up to $IDLE_MAX_MIN min (about $IDLE_LAST_MIN min last time)"
  base="$(payload_base "$p")"
  case "$m:${p:+payload}" in
    m1:payload)
      echo "M1 on the captured payload $base, at main $c8 only, into m1-$c8-$base: about $M1_PAYLOAD_MIN min, plus $wait" ;;
    m2:)
      echo "M2 on upstream's sample, engine encoding $M2_ENCODING, into m2-$c8: about $M2_BUILD_MIN min of build and $M2_MIN min of cases, plus $wait" ;;
    m2:payload)
      echo "M2 on the captured payload $base, engine encoding $M2_ENCODING, into m2-$c8-$base: about $M2_BUILD_MIN min of build and $M2_MIN min of cases, plus $wait" ;;
    *)
      # Not a step of a session (check_session_steps refuses it).
      echo "$m, payload ${p:-none}" ;;
  esac
}

# A number of minutes rounded to the nearest 5 ("about").
about5() {
  echo $((($1 + 2) / 5 * 5))
}

# session_plan [<current step>]: the setup, each step with what it is and
# how long it takes, and the whole session. With a current step (0 for the
# setup, n for step n, a number past the last step when done), each line
# also says whether it is done, running now, or not started.
session_plan() {
  local cur="${1:-}" i=0 n="${#STEPS[@]}" s m p work state
  work="$SETUP_MIN"
  state=""
  if [ -n "$cur" ]; then
    if [ "$cur" = 0 ]; then state=" (running now)"; else state=" (done)"; fi
  fi
  echo "  setup$state: machine checks, packages, Go 1.22.6, AIBrix fetched once for all steps: about $SETUP_MIN min on a bare image"
  for s in ${STEPS[@]+"${STEPS[@]}"}; do
    i=$((i + 1))
    m="$(step_m "$s")"
    p="$(step_payload "$s")"
    if [ "$m" = m1 ]; then
      work=$((work + M1_PAYLOAD_MIN))
    else
      work=$((work + M2_MIN + M2_BUILD_MIN))
    fi
    state=""
    if [ -n "$cur" ]; then
      if [ "$i" -lt "$cur" ]; then
        state=" (done)"
      elif [ "$i" = "$cur" ]; then
        state=" (RUNNING NOW)"
      else
        state=" (not started)"
      fi
    fi
    echo "  step $i of $n$state: $(step_text "$m" "$p")"
  done
  echo "  whole session: about $(about5 "$work") min, plus the idle wait in each step (about $(about5 $((work + n * IDLE_LAST_MIN)))" \
    "min in all if each wait takes about $IDLE_LAST_MIN min as last time; at most about $(about5 $((work + n * IDLE_MAX_MIN))) min)"
}

# The session's lines of STATUS, for finish: one line per step with its
# state (ok, FAILED, not run), then the failed step and the steps that did
# not run. $1 is the run's status (ok or failed).
session_status_lines() {
  local status="$1" i=0 s m p label state failed="" notrun=""
  if [ "${#STEPS[@]}" = 0 ]; then
    echo "failed step: setup ($STEP)"
    echo "not run: every step (the list of steps was not read)"
    return 0
  fi
  for s in "${STEPS[@]}"; do
    i=$((i + 1))
    m="$(step_m "$s")"
    p="$(step_payload "$s")"
    label="$(step_label "$m" "$p")"
    if [ "$status" = ok ] || [ "$STEP" = done ] || [ "$i" -lt "$STEP_INDEX" ]; then
      state=ok
    elif [ "$i" = "$STEP_INDEX" ]; then
      state=FAILED
      failed="$i $label"
    else
      state="not run"
      notrun="${notrun:+$notrun, }$i $label"
    fi
    echo "step $i: $label $state"
  done
  # A failure before the first step (STEP_INDEX 0) is in the setup.
  if [ "$status" != ok ] && [ -z "$failed" ] && [ "$STEP" != done ]; then
    failed="setup ($STEP)"
  fi
  echo "failed step: ${failed:-none}"
  echo "not run: ${notrun:-none}"
}

# ------------------------------------------------- privacy (identity strings)

add_identity() {
  ID_KIND+=("$1")
  ID_MODE+=("$2")
  ID_VALUE+=("$3")
}

# Reads this machine's identity strings into ID_* (never prints them).
# Returns 1 if the metadata server does not answer: the scan would then be
# incomplete. The external IP is optional (a VM may have none).
load_identity() {
  local v
  ID_KIND=()
  ID_MODE=()
  ID_VALUE=()
  IDS_LOADED=0
  add_identity user word "$(id -un)"
  add_identity home fixed "${HOME:-}"
  add_identity host word "$(hostname -s 2>/dev/null || true)"
  add_identity fqdn fixed "$(hostname -f 2>/dev/null || true)"
  v="$(md instance/name)" || return 1
  add_identity instance-name word "$v"
  v="$(md instance/id)" || return 1
  add_identity instance-id word "$v"
  v="$(md project/project-id)" || return 1
  add_identity project-id word "$v"
  v="$(md project/numeric-project-id)" || return 1
  add_identity project-number word "$v"
  v="$(md instance/network-interfaces/0/ip)" || return 1
  add_identity internal-ip fixed "$v"
  if v="$(md instance/network-interfaces/0/access-configs/0/external-ip 2>/dev/null)" && [ -n "$v" ]; then
    add_identity external-ip fixed "$v"
  fi
  IDS_LOADED=1
}

# The kinds whose value is shorter than 3 characters: too short to search
# for without matching everything, so they are skipped and named in STATUS.
skipped_kinds() {
  local i=0 out=""
  while [ "$i" -lt "${#ID_KIND[@]}" ]; do
    if [ "${#ID_VALUE[$i]}" -lt 3 ]; then
      out="${out:+$out, }${ID_KIND[$i]}"
    fi
    i=$((i + 1))
  done
  echo "${out:-none}"
}

# What mask_own_text masks, as one line for STATUS and the identity check.
masked_list() {
  echo "$RF and every path under it; ${OWN_NAMES[*]}; rf-scrape-m1|m2|m3|session[-<payload>]-<stamp>[-FAILED].tar.gz"
}

# mask_own_text <file> [profile]: prints the file with this run's own text
# replaced by "#", so that the privacy scan finds only text that the machine
# itself wrote. Why: the VM is named scrape-bench, so its host and instance
# names are whole words in "/opt/scrape-bench/..." and "run-scrape-bench.sh".
# Those are our own neutral names, not the machine's identity.
#
# With "profile", the file is a decompressed pprof profile: a protocol
# buffer whose text all sits in its string table (field 6; every other field
# holds numbers). Its strings are printed one per line first. In the raw
# bytes each string is followed directly by the next one's key byte, "2"
# (field 6, wire type 2), a digit: a whole-word match would then miss a name
# that is a string of its own. (harness/pprofscrub.py walks the same format.)
#
# What is masked (every masked character is fixed by these scripts, so a
# masked span never holds text the machine chose):
# 1. $RF (/opt/scrape-bench) with every path under it. This directory holds
#    only what these scripts and Go create; its paths name no user.
#    - Text (no NUL byte: logs, meta.txt, SHA256SUMS, a profile's strings):
#      the whole path, up to the first character that cannot stand in a path
#      or a part ".." (which would leave $RF).
#    - Binary data (a NUL byte: the test binaries of the identity check): a
#      path there need not be followed by a separator, so "up to the first
#      non-path character" could run on into the next string and hide it.
#      Only the test binaries' own paths are masked (a fixed pattern: run
#      stamp, m1|m2 with work/, or session with work-<n>/, commit; a pull
#      request's M2 binaries, cache-<commit[:8]>.test under work/m2/bin/; or
#      m3's three binaries under work/m3/bin/), then $RF itself, so that the
#      rest of any other path stays searched.
# 2. OWN_NAMES: the bundle's file names and paths, as whole tokens.
# 3. The archive names that finish() gives (rf-scrape-m1-<stamp>.tar.gz,
#    rf-scrape-m3-<stamp>.tar.gz, rf-scrape-session-<payload>-<stamp>.tar.gz ...).
# Everything else stays, so every identity kind is still searched in it: a
# personal user or instance name elsewhere is still found, and so is
# "scrape-bench" where the machine itself wrote it (for example a host name
# in a log line).
# A name counts as "ending" where no letter, digit, "_" or "-" follows, and no
# "." followed by one: so "/opt/scrape-bench-x" or "bootstrap.sh2" are not
# masked (they are not our names).
# perl reads bytes (no character decoding) and never changes the file itself:
# the masked copy goes to standard output. Exit status: 0, or non-zero if the
# file could not be read (or a profile could not be parsed).
mask_own_text() {
  RF_MASK_DIR="$RF" RF_MASK_NAMES="${OWN_NAMES[*]}" LC_ALL=C perl -e '
    use strict;
    use warnings;
    my ($file, $kind) = @ARGV;
    open(my $in, "<:raw", $file) or die "cannot read $file: $!\n";
    binmode(STDOUT, ":raw");
    my $t = do { local $/; <$in> };     # the whole file at once
    $t = "" unless defined $t;           # an empty file
    close($in);

    # A profile: its string table, one string per line.
    if (defined $kind && $kind eq "profile") {
      my ($i, @strings) = (0);
      # Reads one varint (7 bits a byte, low bits first) at $i.
      my $varint = sub {
        my ($v, $shift) = (0, 0);
        while (1) {
          die "the profile ends inside a number\n" if $i >= length($t);
          my $byte = ord(substr($t, $i++, 1));
          $v |= ($byte & 0x7f) << $shift;
          return $v unless $byte & 0x80;
          $shift += 7;
        }
      };
      while ($i < length($t)) {
        my $key = $varint->();
        my ($field, $wire) = ($key >> 3, $key & 7);
        if ($wire == 0) { $varint->() }       # a number
        elsif ($wire == 1) { $i += 8 }        # 8 fixed bytes
        elsif ($wire == 5) { $i += 4 }        # 4 fixed bytes
        elsif ($wire == 2) {                  # length, then bytes
          my $n = $varint->();
          die "the profile ends inside a field\n" if $i + $n > length($t);
          push(@strings, substr($t, $i, $n)) if $field == 6;
          $i += $n;
        }
        else { die "unsupported wire type $wire in the profile\n" }
      }
      $t = join("\n", @strings) . "\n";
    }

    my $rf = $ENV{RF_MASK_DIR};
    # An empty work directory would make step 1 mask every absolute path.
    die "the work directory is not set\n" unless defined $rf && length $rf;
    my $word = "A-Za-z0-9_";             # what grep -w counts as part of a word
    my $path = "A-Za-z0-9._+~\@!-";       # what may stand in one part of a path
    my $end = qr/(?![A-Za-z0-9_-]|\.[A-Za-z0-9_])/;   # the name ends here
    my $start = qr/(?<![$word])/;        # and starts here

    # 1. The work directory and the paths under it.
    if ($t =~ /\0/) {
      $t =~ s{\Q$rf\E/runs/[0-9]{8}T[0-9]{6}Z-(?:(?:m[12]/work|session/work-[0-9]+)/(?:bin/cache-[0-9a-f]{8}\.test|m2/bin/(?:cache(?:-[0-9a-f]{8})?\.test|fake-engine))|m3/work/m3/bin/(?:gateway\.test|route-sender|route-engine))}{#}g;
      $t =~ s{\Q$rf\E$end}{#}g;
    } else {
      # A part ".." would climb out of $RF, so the masked path stops before it.
      $t =~ s{\Q$rf\E$end(?:/(?!\.\.(?![$path]))[$path]*)*}{#}g;
    }
    # 2. The bundle names, longest first, so that a path is masked whole
    #    before its file name alone could match.
    my @names = sort { length($b) <=> length($a) } split(" ", $ENV{RF_MASK_NAMES});
    my $alt = join("|", map { quotemeta } @names);
    $t =~ s{$start(?:$alt)$end}{#}g;
    # 3. The archive names. The optional part is the payload file name.
    $t =~ s{${start}rf-scrape-(?:m[123]|session)(?:-[A-Za-z0-9._-]+?)?-[0-9]{8}T[0-9]{6}Z(?:-FAILED)?\.tar\.gz$end}{#}g;
    print $t;
  ' "$@"
}

# privacy_scan <file>...
# Prints "FOUND <kind> in <file>" for every identity string found in a file
# (the kind, never the string). Names are matched as whole words (so a user
# "scrape" is not found in "scrape_benchmark"); the home directory, the FQDN
# and the IPs as fixed strings.
# The search reads a copy in SCAN_DIR, never the file itself: a *.pprof is
# decompressed first (its content is gzipped) and read as its string table,
# a *.csv.gz (M3's stamps) is decompressed and read as text, and every file
# goes through mask_own_text. The files that are packed stay
# as they are.
# grep always reads a file, never a pipe: in a pipe under pipefail, an early
# exit of grep can kill the writer and turn a hit into an error.
# Returns 0 clean, 1 found, 2 a file could not be read ("ERROR reading <file>").
privacy_scan() {
  local f src kind target i v rc found=0 scan="${SCAN_DIR:-$RUN/scan}"
  mkdir -p "$scan"
  target="$scan/x"
  for f in "$@"; do
    src="$f"
    case "$f" in
      *.pprof)
        # An empty profile (a run stopped while writing it) has no content.
        [ -s "$f" ] || continue
        src="$scan/unzipped"
        if ! gzip -dc "$f" > "$src"; then
          echo "ERROR reading $f"
          return 2
        fi
        kind=profile
        ;;
      *.csv.gz)
        src="$scan/unzipped"
        if ! gzip -dc "$f" > "$src"; then
          echo "ERROR reading $f"
          return 2
        fi
        kind=""
        ;;
      *) kind="" ;;
    esac
    # $kind is not quoted on purpose: when it is empty, no argument is passed.
    if ! mask_own_text "$src" $kind > "$target"; then
      echo "ERROR reading $f"
      return 2
    fi
    i=0
    while [ "$i" -lt "${#ID_KIND[@]}" ]; do
      v="${ID_VALUE[$i]}"
      if [ "${#v}" -ge 3 ]; then
        rc=0
        if [ "${ID_MODE[$i]}" = word ]; then
          grep -a -q -w -F -e "$v" "$target" || rc=$?
        else
          grep -a -q -F -e "$v" "$target" || rc=$?
        fi
        case "$rc" in
          0) echo "FOUND ${ID_KIND[$i]} in $f"; found=1 ;;
          1) ;;
          *) echo "ERROR reading $f"; return 2 ;;
        esac
      fi
      i=$((i + 1))
    done
  done
  [ "$found" = 0 ] || return 1
}

# identity_check <file>...: the runners' early check (after the build, before
# any timed work). Exit 2 if an identity string occurs in the files.
identity_check() {
  local out rc=0
  [ "$#" -gt 0 ] || { echo "usage: bootstrap.sh --identity-check <file>..." >&2; exit 2; }
  if ! load_identity; then
    echo "identity check: the metadata server did not answer; cannot check" >&2
    exit 2
  fi
  SCAN_DIR="$(mktemp -d "${TMPDIR:-/tmp}/rf-identity.XXXXXX")"
  out="$(privacy_scan "$@")" || rc=$?
  rm -rf "$SCAN_DIR"
  if [ "$rc" = 0 ]; then
    echo "identity check: ok ($# files; skipped: $(skipped_kinds); masked first: $(masked_list))"
    return 0
  fi
  echo "$out" | sed 's/^/identity check: /' >&2
  if [ "$rc" = 1 ]; then
    echo "An identity string of this machine occurs in the test binaries, the payload or the machine files. Nothing was timed yet." >&2
    echo "This run's own paths and the bundle's names were masked before the search, so the string is in other text." >&2
    echo "Keep the VM (it is stopped between runs and deleted after the last one); take the kind named above back to the laptop and decide there what to change before the next run." >&2
  fi
  exit 2
}

# check_bundle_identity: a pull-request bundle's BUNDLE names the fork, and
# with it a GitHub account that may equal this machine's user name. BUNDLE is
# packed into the archive and scanned at the end; this scans it as soon as
# the identity strings are read, so that a hit stops the run before AIBrix is
# fetched or anything is timed. It prints only the kind, never the string.
check_bundle_identity() {
  local out rc=0
  SCAN_DIR="$RUN/scan-bundle"
  out="$(privacy_scan "$B/BUNDLE")" || rc=$?
  rm -rf "$SCAN_DIR"
  case "$rc" in
    0) echo "BUNDLE holds no identity string of this machine" ;;
    1)
      echo "$out" >&2
      stop 2 "an identity string of this machine occurs in BUNDLE (the pull request's lines); nothing was fetched or timed"
      ;;
    *) stop 2 "BUNDLE could not be scanned for the identity strings" ;;
  esac
}

# ------------------------------------------------------------- status

# True if the pid is alive and is a bootstrap.sh process (not a reused pid).
pid_is_ours() {
  kill -0 "$1" 2>/dev/null || return 1
  if [ -r "/proc/$1/cmdline" ]; then
    grep -a -q -F bootstrap.sh "/proc/$1/cmdline"
  else
    # No /proc (macOS, tests only): ask ps.
    case "$(ps -p "$1" -o command= 2>/dev/null || true)" in
      *bootstrap.sh*) return 0 ;;
      *) return 1 ;;
    esac
  fi
}

# The name of the last step in a steps.txt ("<UTC> <name>" lines).
last_step() {
  local line
  [ -s "$1" ] || { echo "none"; return 0; }
  line="$(sed -n '$p' "$1")"
  echo "${line#* }"
}

# Prints the outcome of a finished run from its STATUS, and the commands
# that fetch and import the archive (docs/design.md 5.17, the owner's commands).
print_outcome() {
  local f="$1/STATUS" st name step ex code meaning pr
  st="$(file_value status "$f")"
  name="$(file_value archive "$f")"
  step="$(file_value step "$f")"
  ex="$(file_value exit "$f")"
  code="${ex%% *}"
  meaning="${ex#* (}"
  meaning="${meaning%)}"
  # Read from STATUS, so that `bootstrap.sh status` says it too. A pull
  # request's archive has the same name as a pin/main M1 run's, so a failed
  # one is told apart only by this line.
  pr="$(file_value "pull request" "$f")"
  if [ -z "$name" ] || [ ! -f "$RF/out/$name" ]; then
    echo "$st at $step (exit $code, $meaning), but no archive was written (packing failed)."
    [ -z "$pr" ] || echo "  pull request: $pr"
    echo "Look at $RF/runs/latest/console.log"
    return 0
  fi
  if [ "$st" = ok ] && [ "${name%-FAILED.tar.gz}" = "$name" ]; then
    echo "finished ok: $RF/out/$name"
  elif [ "$st" = ok ]; then
    echo "FAILED in the privacy scan: $RF/out/$name"
    sed -n 's/^\(privacy: .*\)$/  \1/p' "$f"
  else
    echo "FAILED at $step (exit $code, $meaning): $RF/out/$name"
    sed -n 's/^\(reason: .*\)$/  \1/p' "$f"
  fi
  [ -z "$pr" ] || echo "  pull request: $pr"
  # A session: each step's state, the failed step and the steps not run
  # (single measurements have none of these lines).
  sed -n -e 's/^\(step [0-9][0-9]*: .*\)$/  \1/p' -e 's/^\(failed step: .*\)$/  \1/p' \
    -e 's/^\(not run: .*\)$/  \1/p' "$f"
  echo "Download it on the laptop:"
  echo "  gcloud compute scp $INSTANCE_HINT:$RF/out/$name runs/ --zone=$ZONE_HINT"
  if [ "${name%-FAILED.tar.gz}" = "$name" ]; then
    echo "  uv run python -m harness.scrapeimport runs/$name"
    [ -z "$pr" ] || echo "  (a pull request's archive: the import places its results under results/scrape/$pr/)"
  fi
  echo "Stop the VM when the download is done:"
  echo "  gcloud compute instances stop $INSTANCE_HINT --zone=$ZONE_HINT"
  echo "After the last run, delete it:"
  echo "  gcloud compute instances delete $INSTANCE_HINT --zone=$ZONE_HINT"
}

# session_progress <run dir> <current step name>: for a running session,
# the plan with the state of each step. Prints nothing for a single
# measurement. Reads the run's own bundle copy.
session_progress() {
  local b="$1/bundle/BUNDLE" now="$2" cur=0
  [ -f "$b" ] && [ "$(file_value measurements "$b")" = session ] || return 0
  PAYLOAD="$(file_value payload "$b")"
  M2_ENCODING="$(file_value "m2 encoding" "$b")"
  read_steps "$b"
  # Step names are run-<n>-<label> (run_session_steps); anything else is a
  # setup step, or done.
  case "$now" in
    run-[0-9]*) cur="${now#run-}"; cur="${cur%%-*}" ;;
    done) cur=$((${#STEPS[@]} + 1)) ;;
  esac
  session_plan "$cur"
}

# status: the state of the latest run (reads $RF/runs/latest only).
status() {
  local run="$RF/runs/latest" stage pid="" real
  if [ ! -e "$run" ]; then
    echo "no run yet"
    return 0
  fi
  stage="$run/rf-scrape-result"
  real="$(cd -P "$run" 2> /dev/null && pwd)" || real="$run"
  [ -s "$run/pid" ] && pid="$(cat "$run/pid")"
  if [ -n "$pid" ] && pid_is_ours "$pid"; then
    echo "running: step $(last_step "$stage/steps.txt"), started ${real##*/}"
    session_progress "$run" "$(last_step "$stage/steps.txt")"
    return 0
  fi
  if [ -f "$stage/STATUS" ]; then
    print_outcome "$stage"
    return 0
  fi
  echo "DIED: the process is gone and no STATUS was written (killed, out of memory, or the VM restarted). No archive. Last step: $(last_step "$stage/steps.txt"). Look at $RF/runs/latest/console.log"
}

# ------------------------------------------------------------- start

# start <m>: runs in the owner's SSH session. Starts the child detached and
# follows its log; closing the window stops only the following.
start() {
  local m="$1" b stamp run i
  b="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
  if ! bundle_lists "$b" "$m"; then
    echo "This bundle was not made for $m (see $b/BUNDLE)." >&2
    exit 2
  fi
  for i in flock setsid tail; do
    command -v "$i" > /dev/null || { echo "$i is missing" >&2; exit 2; }
  done
  # The work directory, owned by this user. The command names no user: it
  # uses the numeric ids.
  if [ ! -d "$RF" ] || [ ! -w "$RF" ]; then
    if ! sudo -n install -d -o "$(id -u)" -g "$(id -g)" -m 755 "$RF"; then
      echo "Creating $RF needs passwordless sudo." >&2
      exit 2
    fi
  fi
  mkdir -p "$RF/runs" "$RF/out"
  # Test the lock before creating anything for a new run. The child takes
  # the lock for the whole run, so a held lock means a run is active.
  exec 9> "$RF/lock"
  if ! flock -n 9; then
    echo "A run is active."
    status
    exec tail --pid="$(cat "$RF/runs/latest/pid")" -f "$RF/runs/latest/console.log"
  fi
  exec 9>&-
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  run="$RF/runs/$stamp-$m"
  mkdir "$run"
  # The child runs from this copy, so the upload can be re-extracted safely.
  cp -R "$b" "$run/bundle"
  ln -sfn "$run" "$RF/runs/latest"
  setsid nohup bash "$run/bundle/bench/vm/bootstrap.sh" --child "$m" "$run" \
    > "$run/console.log" 2>&1 < /dev/null &
  for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    [ -s "$run/pid" ] && break
    sleep 0.5
  done
  if [ ! -s "$run/pid" ]; then
    echo "The run did not start; see $run/console.log" >&2
    exit 1
  fi
  echo "Running detached. If this window closes the run goes on."
  echo "Status: bash rf-scrape-bundle/bench/vm/bootstrap.sh status"
  tail --pid="$(cat "$run/pid")" -n +1 -f "$run/console.log" || true
  status
}

# ------------------------------------------------------- the child's steps

check_bundle() {
  local why
  B="$RUN/bundle"
  if ! why="$(verify_bundle "$B" "$M")"; then
    stop 2 "the bundle is not intact: $why"
  fi
  HARNESS_COMMIT="$(file_value "repository commit" "$B/BUNDLE")"
  [[ "$HARNESS_COMMIT" =~ ^[0-9a-f]{40}$ ]] || stop 2 "BUNDLE has no repository commit"
  PAYLOAD="$(file_value payload "$B/BUNDLE")"
  [ "$PAYLOAD" != none ] || PAYLOAD=""
  if [ -n "$PAYLOAD" ] && [ ! -f "$B/$PAYLOAD" ]; then
    stop 2 "the payload named in BUNDLE is not in the bundle"
  fi
  check_pull_request "$B/BUNDLE"
  if [ -n "$PR_VARIANT" ]; then
    [ -f "$B/$PR_FRAMES" ] || stop 2 "the frames named in BUNDLE are not in the bundle"
    echo "pull request $PR_NAME: base $PR_BASE, variant $PR_VARIANT, head $PR_HEAD"
  else
    [ -z "$PR_NAME" ] || echo "pull request $PR_NAME: base $PR_BASE, head $PR_HEAD"
  fi
  [ -z "$PR_SECOND_NAME" ] || echo "second benchmark: $PR_SECOND_NAME in the head's $PR_SECOND_FILE, at both commits"
  [ -z "$PR_HEAD_BENCH_NAME" ] || echo "head benchmark: $PR_HEAD_BENCH_NAME in the head's $PR_HEAD_BENCH_FILE, at the head only"
  # A single measurement is one step. A session lists its steps in BUNDLE.
  if [ "$M" = session ]; then
    M2_ENCODING="$(file_value "m2 encoding" "$B/BUNDLE")"
    check_session_steps
    echo "session of ${#STEPS[@]} steps, one after another (rough times on the n2-standard-8 machine):"
    session_plan
  else
    STEPS=("$M ${PAYLOAD:-none}")
  fi
  mkdir "$STAGE/bundle"
  cp "$B/BUNDLE" "$B/SHA256SUMS" "$STAGE/bundle/"
}

# The machine 5.17 needs: x86_64 Linux, exactly 4 CPUs online with one thread
# per core (M1's -cpu=1,2,4; M2's two cores for the test and two for the
# engine), and room for Go, the module cache, the build cache and the exports.
check_machine() {
  local t n tpc avail
  [ "$(uname -s)" = Linux ] || stop 2 "not Linux"
  [ "$(uname -m)" = x86_64 ] || stop 2 "not x86_64 but $(uname -m)"
  for t in taskset lscpu flock setsid sha256sum tar gzip nproc df sed awk perl; do
    command -v "$t" > /dev/null || stop 2 "the command $t is missing"
  done
  n="$(nproc)"
  [ "$n" = 4 ] || stop 2 "$n CPUs online, not 4: create the VM as n2-standard-8 with --threads-per-core=1"
  LC_ALL=C lscpu > "$RUN/lscpu.check"
  tpc="$(lscpu_value "$RUN/lscpu.check" "Thread(s) per core")"
  [ "$tpc" = 1 ] || stop 2 "$tpc threads per core, not 1: create the VM with --threads-per-core=1"
  avail="$(df --output=avail -BG "$RF")"
  avail="${avail##*$'\n'}"
  avail="${avail//[^0-9]/}"
  if [ "${avail:-0}" -lt "$MIN_FREE_GB" ]; then
    stop 2 "only ${avail:-0} GB free in $RF; the run needs at least $MIN_FREE_GB GB (grow the root partition or the disk)"
  fi
  # Recorded, not checked (the owner's decision A6): the OS.
  if [ "$(os_value ID)" != debian ] || [ "$(os_value VERSION_ID)" != 12 ]; then
    echo "note: the OS is $(os_value PRETTY_NAME), not Debian 12 (recorded in machine.txt)"
  fi
}

# stop_apt_units: stops Debian's background package jobs for this boot.
# - apt-daily.timer starts apt-daily.service (apt-get update and downloads);
#   apt-daily-upgrade.timer starts apt-daily-upgrade.service, which runs
#   unattended-upgrade and installs upgrades. The timers fire after a
#   random delay, so either job could start during a timed round and take
#   CPU from it.
# - unattended-upgrades.service only keeps a small helper waiting for the
#   machine to shut down; it is stopped too, so that no process with an
#   unattended-upgrade name is left at all.
# - "stop" lasts until the next boot; nothing is disabled, since the VM is
#   deleted after the run.
# - A unit that this machine does not have is fine: it is recorded as
#   "not installed" and skipped.
# - systemctl stop waits until the unit has stopped. A job that is running
#   is asked to end (SIGTERM).
# Nothing here stops the run. The result goes into APT_STOP, one line that
# check_gce writes into machine.txt as "apt units: ..." and that the runners
# copy into every meta.txt. It starts with "stopped" when none of the
# installed units is running afterwards, and with "NOT all stopped" (or "not
# stopped") otherwise; then each unit with systemctl's exit status and the
# state that "systemctl is-active" reports after the stop.
# Independently of this, rf_state (bench/vm/common.sh) records the number of
# apt/dpkg processes at each round's start.
stop_apt_units() {
  local u load rc state parts="" running=0
  if ! command -v systemctl > /dev/null; then
    APT_STOP="not stopped (this machine has no systemctl)"
    echo "note: apt units $APT_STOP"
    return 0
  fi
  if ! sudo -n true 2> /dev/null; then
    APT_STOP="not stopped (no passwordless sudo)"
    echo "note: apt units $APT_STOP"
    return 0
  fi
  for u in "${APT_UNITS[@]}"; do
    # LoadState is "not-found" for a unit that is not installed. "|| true":
    # a failing query is treated like an installed unit, so it is tried.
    load="$(systemctl show -p LoadState --value "$u" 2> /dev/null || true)"
    if [ "$load" = not-found ]; then
      parts="$parts${parts:+; }$u not installed"
      continue
    fi
    rc=0
    sudo -n systemctl stop "$u" || rc=$?
    # is-active prints the state and exits non-zero for anything but
    # "active"; only the printed state is used.
    state="$(systemctl is-active "$u" 2> /dev/null || true)"
    state="${state:-unknown}"
    case "$state" in
      inactive | failed) ;;   # not running: "failed" is an earlier run that failed
      *) running=1 ;;         # active, activating, deactivating, reloading, unknown
    esac
    parts="$parts${parts:+; }$u stop exit $rc, now $state"
  done
  if [ "$running" = 0 ]; then
    APT_STOP="stopped for this boot ($parts)"
  else
    APT_STOP="NOT all stopped ($parts)"
  fi
  echo "apt units: $APT_STOP"
}

# Re-runs apt-get update while another apt holds its lock (unattended
# upgrades at first boot), for up to 600 s.
apt_update() {
  local start="$SECONDS" err="$RUN/apt-update.err"
  while :; do
    if sudo -n apt-get -o DPkg::Lock::Timeout=600 update 2> "$err"; then
      return 0
    fi
    cat "$err" >&2
    if grep -q 'Could not get lock' "$err" && [ $((SECONDS - start)) -lt 600 ]; then
      echo "apt is busy; trying again in 15 s"
      sleep 15
      continue
    fi
    stop 1 "apt-get update failed"
  done
}

install_packages() {
  local pkgs="" v
  command -v git > /dev/null || pkgs="$pkgs git"
  command -v curl > /dev/null || pkgs="$pkgs curl"
  [ -e /etc/ssl/certs/ca-certificates.crt ] || pkgs="$pkgs ca-certificates"
  command -v pgrep > /dev/null || pkgs="$pkgs procps"
  # M3 runs its own Redis (docs/design.md 5.18, S3-P (b)); the package also
  # brings redis-cli. Its version is recorded in tools.txt.
  if [ "$M" = m3 ]; then
    command -v redis-server > /dev/null || pkgs="$pkgs redis-server"
  fi
  # A pull request's M2 decompresses its frames on the machine.
  if [ -n "$PR_VARIANT" ]; then
    command -v xz > /dev/null || pkgs="$pkgs xz-utils"
  fi
  if [ -n "$pkgs" ]; then
    sudo -n true 2> /dev/null || stop 2 "installing$pkgs needs passwordless sudo"
    apt_update
    # $pkgs is split into words on purpose: one argument per package.
    # shellcheck disable=SC2086
    sudo -n env DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600 \
      install -y --no-install-recommends $pkgs || stop 1 "apt-get install failed"
  else
    echo "the packages this run needs are present"
  fi
  v="$(curl --version)"
  { git --version; echo "${v%%$'\n'*}"; } > "$STAGE/tools.txt"
  [ "$M" != m3 ] || redis-server --version >> "$STAGE/tools.txt"
  if [ -n "$PR_VARIANT" ]; then
    v="$(xz --version)"
    echo "${v%%$'\n'*}" >> "$STAGE/tools.txt"
  fi
}

# Records the machine (machine.txt, lscpu.txt) and reads the identity strings.
check_gce() {
  local mt zone platform image model fam mod stp tpc mem
  if ! mt="$(md instance/machine-type)"; then
    stop 2 "the metadata server did not answer; the privacy scan needs it"
  fi
  zone="$(md instance/zone)" || stop 2 "the metadata server did not answer (zone)"
  platform="$(md instance/cpu-platform)" || stop 2 "the metadata server did not answer (cpu-platform)"
  image="$(md instance/image)" || stop 2 "the metadata server did not answer (image)"
  mt="$(last_part "$mt")"
  zone="$(last_part "$zone")"
  image="$(image_label "$image")"
  LC_ALL=C lscpu > "$STAGE/lscpu.txt"
  model="$(lscpu_value "$STAGE/lscpu.txt" "Model name")"
  fam="$(lscpu_value "$STAGE/lscpu.txt" "CPU family")"
  mod="$(lscpu_value "$STAGE/lscpu.txt" "Model")"
  stp="$(lscpu_value "$STAGE/lscpu.txt" "Stepping")"
  tpc="$(lscpu_value "$STAGE/lscpu.txt" "Thread(s) per core")"
  mem="$(awk '/^MemTotal:/ { printf "%.1f", $2 / 1048576 }' /proc/meminfo)"
  # The kernel is uname -srm only: -a and -n would print the host name.
  {
    echo "machine: $model (family $fam, model $mod, stepping $stp), $(nproc) CPUs online, $tpc thread(s) per core, $mem GiB"
    echo "os: $(os_value PRETTY_NAME)"
    echo "kernel: $(uname -srm)"
    echo "gce: $mt, $zone, cpu platform $platform, image $image"
    echo "apt units: $APT_STOP"
  } > "$STAGE/machine.txt"
  cat "$STAGE/machine.txt"
  # Recorded, not checked (A6): the machine type.
  [ "$mt" = n2-standard-8 ] || echo "note: machine type $mt, not n2-standard-8 (recorded)"
  load_identity || stop 2 "the identity strings could not be read from the metadata server; the privacy scan would be incomplete"
  echo "identity strings read; skipped as too short: $(skipped_kinds)"
}

install_go() {
  local tgz="$RF/dl/go1.22.6.linux-amd64.tar.gz"
  if [ -x "$RF/go/bin/go" ] &&
    [ "$(GOTOOLCHAIN=local GOENV=off "$RF/go/bin/go" version 2> /dev/null || true)" = "$GO_WANT" ]; then
    echo "go1.22.6 is installed"
    return 0
  fi
  mkdir -p "$RF/dl"
  # A download kept from an earlier run is reused if its checksum is right.
  if [ ! -f "$tgz" ] || ! echo "$GO_SHA256  $tgz" | sha256sum --check --strict --quiet; then
    rm -f "$tgz"
    curl -fsSL --retry 3 -o "$tgz" "$GO_URL" || stop 1 "the Go download failed"
    if ! echo "$GO_SHA256  $tgz" | sha256sum --check --strict --quiet; then
      rm -f "$tgz"
      stop 1 "the Go download does not have the expected sha256"
    fi
  fi
  # The tarball's top directory is go/.
  rm -rf "$RF/go"
  tar -xzf "$tgz" -C "$RF"
}

# The environment of every later step and of the runners. GOTOOLCHAIN names
# the installed version, so the go command never downloads another one.
go_env() {
  export PATH="$RF/go/bin:/usr/sbin:/usr/bin:/sbin:/bin"
  export GOPATH="$RF/gopath" GOMODCACHE="$RF/gopath/pkg/mod" GOCACHE="$RF/gocache"
  # GOENV=off: do not read a go env file under $HOME. -modcacherw: the module
  # cache stays writable, so it can be deleted with rm -rf.
  export GOENV=off GOFLAGS=-modcacherw CGO_ENABLED=0 GOTOOLCHAIN=go1.22.6
  export GOPROXY=https://proxy.golang.org,direct GOSUMDB=sum.golang.org
  unset GOROOT GOBIN
  [ "$(go version)" = "$GO_WANT" ] || stop 2 "go version does not print '$GO_WANT'"
  echo "$GO_WANT"
}

fetch_aibrix() {
  local c got commits s
  # Every step needs main; M1 on upstream's sample needs the pin too, first.
  COMMITS="$MAIN"
  for s in "${STEPS[@]}"; do
    [ "$s" != "m1 none" ] || COMMITS="$PIN $MAIN"
  done
  # A pull request: its base, first (the pin's place), and its head. The
  # head is in a fork, or in upstream only under its ref (a draft's
  # refs/pull/<N>/head), until the pull request is merged.
  [ -z "$PR_NAME" ] || COMMITS="$PR_BASE $PR_HEAD"
  # A pull request's M2: the variant too, between them.
  [ -z "$PR_VARIANT" ] || COMMITS="$PR_BASE $PR_VARIANT $PR_HEAD"
  [ -d "$RF/aibrix.git" ] || git init -q --bare "$RF/aibrix.git"
  read -r -a commits <<< "$COMMITS"
  if [ -n "$PR_NAME" ]; then
    local where="the pull request's fork"
    [ "$PR_HEAD_URL" != "$AIBRIX_URL" ] || where=upstream
    GIT_TERMINAL_PROMPT=0 git -C "$RF/aibrix.git" fetch --quiet --depth 1 --no-tags "$AIBRIX_URL" "$PR_BASE" ||
      stop 1 "fetching the base from upstream failed"
    if [ -n "$PR_HEAD_REF" ]; then
      # The base's fetch set FETCH_HEAD before; this one replaces it. The
      # ref and the URL stay out of the reasons, which go into STATUS.
      GIT_TERMINAL_PROMPT=0 git -C "$RF/aibrix.git" fetch --quiet --depth 1 --no-tags "$PR_HEAD_URL" "$PR_HEAD_REF" ||
        stop 1 "fetching the head ref from $where failed (does BUNDLE's head ref exist at the head url?)"
      got="$(git -C "$RF/aibrix.git" rev-parse FETCH_HEAD || true)"
      [ "$got" = "$PR_HEAD" ] ||
        stop 2 "the head ref at the head url (BUNDLE) is ${got:-nothing}, not the head $PR_HEAD: make a new bundle after a push"
    else
      GIT_TERMINAL_PROMPT=0 git -C "$RF/aibrix.git" fetch --quiet --depth 1 --no-tags "$PR_HEAD_URL" "$PR_HEAD" ||
        stop 1 "fetching the head from $where failed (is the branch pushed at exactly this commit?)"
    fi
    # The variant, after the head's ref was checked: from the head url, by
    # its hash.
    if [ -n "$PR_VARIANT" ]; then
      GIT_TERMINAL_PROMPT=0 git -C "$RF/aibrix.git" fetch --quiet --depth 1 --no-tags "$PR_HEAD_URL" "$PR_VARIANT" ||
        stop 1 "fetching the variant from $where failed (is a branch pushed at exactly this commit?)"
    fi
  else
    GIT_TERMINAL_PROMPT=0 git -C "$RF/aibrix.git" fetch --quiet --depth 1 --no-tags "$AIBRIX_URL" "${commits[@]}" ||
      stop 1 "fetching AIBrix failed"
  fi
  for c in "${commits[@]}"; do
    got="$(git -C "$RF/aibrix.git" rev-parse --verify -q "$c^{commit}" || true)"
    [ "$got" = "$c" ] || stop 2 "AIBrix commit $c is not in the fetched repository"
  done
  if [ -n "$PR_VARIANT" ]; then
    echo "AIBrix: base $PR_BASE (upstream), variant $PR_VARIANT ($where), head $PR_HEAD ($where)"
  elif [ -n "$PR_NAME" ]; then
    echo "AIBrix: base $PR_BASE (upstream), head $PR_HEAD ($where)"
  else
    echo "AIBrix: $COMMITS"
  fi
}

# run_runner <m> <payload path or ""> <commits> <work dir> <m2 encoding or "">:
# one call of a measurement's runner, for all of its commits. Returns the
# runner's exit code.
run_runner() {
  local m="$1" name="$2" commits="$3" work="$4" enc="$5" runner
  case "$m" in
    m1) runner="$B/bench/run-scrape-bench.sh" ;;
    m2) runner="$B/bench/scrape/run-scrape-loop.sh" ;;
    m3) runner="$B/bench/scrape/run-route-loop.sh" ;;
  esac
  # M3 takes no payload: it serves upstream's sample from its export. Nor a
  # second benchmark or one at the head only, which are the M1 runner's.
  if [ "$m" = m3 ]; then
    unset M1_SECOND_BENCH_FILE M1_SECOND_BENCH M1_HEAD_BENCH_FILE M1_HEAD_BENCH
    AIBRIX="$RF/aibrix.git" COMMITS="$commits" OUT_PARENT="$STAGE" WORK="$work" \
      HARNESS_COMMIT="$HARNESS_COMMIT" \
      MACHINE_FILE="$STAGE/machine.txt" LSCPU_FILE="$STAGE/lscpu.txt" RF_COMMON="$B/bench/vm/common.sh" \
      IDENTITY_CHECK="$B/bench/vm/bootstrap.sh" \
      bash "$runner"
    return
  fi
  # In a subshell, so that the export below reaches this runner only.
  (
    # The M2 runner reads its engine encoding from M2_ENGINE_ENCODING. A
    # session sets it from BUNDLE; a single m2 run leaves it as it is (the
    # runner's default, plain, unless the caller's environment sets it). The
    # import on the laptop places only plain runs (amendment E5).
    [ -z "$enc" ] || export M2_ENGINE_ENCODING="$enc"
    # A pull request's M2: the three roles, the variant's and the head's
    # source text and the frames, from BUNDLE only, as M1's roles below.
    if [ "$m" = m2 ] && [ -n "$PR_VARIANT" ]; then
      export M2_ROLES="base variant head" M2_HEAD_SOURCE="$(head_source)" M2_FRAMES="$B/$PR_FRAMES" \
        M2_FRAMES_NAME="$PR_FRAMES" M2_ENGINE_ENCODING=plain
    else
      unset M2_ROLES M2_HEAD_SOURCE M2_FRAMES M2_FRAMES_NAME
    fi
    # The M1 runner labels the two commits of a pull request "base" and
    # "head" and writes the head's source text. They come from BUNDLE only:
    # a value in the caller's environment would relabel the pin and main.
    # (No AIBRIX_ prefix: the runner unsets those names.)
    if [ "$m" = m1 ] && [ -n "$PR_NAME" ]; then
      export M1_ROLES="base head" M1_HEAD_SOURCE="$(head_source)"
    else
      unset M1_ROLES M1_HEAD_SOURCE
    fi
    # The second benchmark, from BUNDLE only, for a pull request's M1.
    if [ "$m" = m1 ] && [ -n "$PR_NAME" ] && [ -n "$PR_SECOND_NAME" ]; then
      export M1_SECOND_BENCH_FILE="$PR_SECOND_FILE" M1_SECOND_BENCH="$PR_SECOND_NAME"
    else
      unset M1_SECOND_BENCH_FILE M1_SECOND_BENCH
    fi
    # The benchmark at the head only, likewise.
    if [ "$m" = m1 ] && [ -n "$PR_NAME" ] && [ -n "$PR_HEAD_BENCH_NAME" ]; then
      export M1_HEAD_BENCH_FILE="$PR_HEAD_BENCH_FILE" M1_HEAD_BENCH="$PR_HEAD_BENCH_NAME"
    else
      unset M1_HEAD_BENCH_FILE M1_HEAD_BENCH
    fi
    # WORK does not exist yet: the runner creates it (the M1 runner insists on
    # a new directory). The identity strings are not passed: the runner calls
    # back "bootstrap.sh --identity-check", which reads them again.
    # PAYLOAD_NAME comes from $name, not $PAYLOAD: bash performs these
    # assignments left to right, so a later one would see the new PAYLOAD.
    AIBRIX="$RF/aibrix.git" COMMITS="$commits" OUT_PARENT="$STAGE" WORK="$work" \
      HARNESS_COMMIT="$HARNESS_COMMIT" PAYLOAD="${name:+$B/$name}" PAYLOAD_NAME="$name" \
      MACHINE_FILE="$STAGE/machine.txt" LSCPU_FILE="$STAGE/lscpu.txt" RF_COMMON="$B/bench/vm/common.sh" \
      IDENTITY_CHECK="$B/bench/vm/bootstrap.sh" \
      bash "$runner"
  )
}

# A single measurement: one call of its runner. Its exit code passes through
# (set -e), and the EXIT trap records it.
run_measurement() {
  run_runner "$M" "$PAYLOAD" "$COMMITS" "$RUN/work" ""
}

# A session: one runner call per step, in the order of BUNDLE. Each step is a
# step of its own in steps.txt (run-<n>-<label>), has its own work directory,
# and writes its own run directory into the result. The first step that fails
# stops the run here: finish then marks it FAILED and the later steps "not
# run". The exit code is checked here rather than left to set -e, so that a
# failing step stops the loop wherever this function is called from.
run_session_steps() {
  local s m p label rc enc n="${#STEPS[@]}"
  STEP_INDEX=0
  for s in "${STEPS[@]}"; do
    STEP_INDEX=$((STEP_INDEX + 1))
    m="$(step_m "$s")"
    p="$(step_payload "$s")"
    label="$(step_label "$m" "$p")"
    step "run-$STEP_INDEX-$label"
    echo "step $STEP_INDEX of $n: $(step_text "$m" "$p")"
    # The engine encoding is for the M2 runner only.
    enc=""
    [ "$m" != m2 ] || enc="$M2_ENCODING"
    rc=0
    run_runner "$m" "$p" "$(step_commits "$m" "$p")" "$RUN/work-$STEP_INDEX" "$enc" || rc=$?
    if [ "$rc" != 0 ]; then
      stop "$rc" "step $STEP_INDEX of $n ($label) failed with exit $rc; the steps after it did not run"
    fi
  done
}

# run_child <m> <run dir>: the detached run, step by step.
run_child() {
  M="$1"
  RUN="$2"
  case "$M" in m1 | m2 | m3 | session) ;; *) usage ;; esac
  [ -d "$RUN" ] || usage
  export LC_ALL=C
  echo "$$" > "$RUN/pid"
  STAGE="$RUN/rf-scrape-result"
  # Created before the trap, so that even the earliest failure is packed.
  mkdir -p "$STAGE"
  STARTED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  trap 'finish $?' EXIT

  step lock
  exec 9> "$RF/lock"
  flock -n 9 || stop 2 "another run is active"
  step check-bundle
  check_bundle
  step check-machine
  check_machine
  step stop-apt-units
  stop_apt_units
  step install-packages
  install_packages
  step check-gce
  check_gce
  if [ -n "$PR_NAME" ]; then
    step check-bundle-identity
    check_bundle_identity
  fi
  step install-go
  install_go
  step go-env
  go_env
  step fetch-aibrix
  fetch_aibrix
  if [ "$M" = session ]; then
    run_session_steps
  else
    step "run-$M"
    [ -z "$PR_VARIANT" ] || echo "M2 of pull request $PR_NAME at 100, 500 and 1,000 pods: base ${PR_BASE:0:8}, variant ${PR_VARIANT:0:8}, head ${PR_HEAD:0:8}, into m2-scale-${PR_BASE:0:8}: about $M2PR_BUILD_MIN min of build and $M2PR_MIN min of cases, plus an idle wait of up to $IDLE_MAX_MIN min"
    [ "$M" != m3 ] || echo "M3, into m3-${MAIN:0:8}: about $M3_BUILD_MIN min of packages, checks, build and helper tests and $M3_MIN min of probes, windows and re-runs, including an idle wait of up to $IDLE_MAX_MIN min (5.18: the session at most about 1 h 50, about 1 h 40 if the machine is idle at once)"
    run_measurement
  fi
  step done
}

# ------------------------------------------------------- finish and pack

# The archive's name: rf-scrape-<m>[-<payload>]-<stamp>.tar.gz, or with
# -FAILED.tar.gz unless $1 is "ok". The stamp is the run directory's.
archive_name() {
  local base stamp
  base="${RUN##*/}"
  stamp="${base%-*}"
  local name="rf-scrape-$M${PAYLOAD:+-$(payload_base "$PAYLOAD")}-$stamp"
  if [ "$1" = ok ]; then
    echo "$name.tar.gz"
  else
    echo "$name-FAILED.tar.gz"
  fi
}

# Packs $RUN/rf-scrape-result into $1 with no user names or ids in the
# headers and no name or time in the gzip header.
pack_stage() {
  case "$(tar --version 2> /dev/null || true)" in
    *"GNU tar"*)
      tar --sort=name --owner=0 --group=0 --numeric-owner -C "$RUN" -cf - rf-scrape-result | gzip -n > "$1"
      ;;
    *)
      # bsdtar (macOS): only the tests pack here.
      COPYFILE_DISABLE=1 tar --uid 0 --gid 0 --uname '' --gname '' --no-xattrs \
        -C "$RUN" -cf - rf-scrape-result | gzip -n > "$1"
      ;;
  esac
}

# finish <exit code>: the EXIT trap. Scans, writes STATUS and SHA256SUMS,
# packs, and prints the outcome. set +e: packing must happen even if a
# command here fails.
finish() {
  local code="$1" ended status files f rc privacy="" console="" ok_privacy=1 name note=""
  local main_files=() console_files=()
  set +e
  trap - EXIT
  ended="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  status=failed
  if [ "$code" = 0 ] && [ "$STEP" = done ]; then
    status=ok
  fi
  # A fatal signal (SIGTERM from kill, or from the VM's shutdown) ends bash
  # without an exit code of its own: the trap's $? is the status of the last
  # command that completed, usually 0. STATUS would then say "exit: 0 (done)"
  # for a run that stopped at an earlier step.
  if [ "$code" = 0 ] && [ "$STEP" != done ]; then
    code=1
    STOP_REASON="${STOP_REASON:-the run stopped before its last step without an exit code (a signal, for example SIGTERM from kill or a VM shutdown)}"
  fi
  mkdir -p "$STAGE"
  [ ! -f "$RUN/console.log" ] || cp "$RUN/console.log" "$STAGE/console.log"

  # The identity strings, if the run stopped before check-gce read them.
  if [ "$IDS_LOADED" != 1 ] && ! load_identity > /dev/null 2>&1; then
    note="not checked (the identity strings could not be read)"
  fi

  # Every file of the archive. console.log, steps.txt and tools.txt are never
  # committed, so a hit there is reported but does not fail the run (A7).
  files="$(cd "$STAGE" && find . -type f ! -path ./STATUS ! -path ./SHA256SUMS | sed 's|^\./||' | LC_ALL=C sort)"
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    case "$f" in
      console.log | steps.txt | tools.txt) console_files+=("$f") ;;
      *) main_files+=("$f") ;;
    esac
  done <<< "$files"

  SCAN_DIR="$RUN/scan"
  if [ -n "$note" ]; then
    privacy="privacy: $note"
    console="console privacy: $note"
    ok_privacy=0
  else
    rc=0
    f="$(cd "$STAGE" && privacy_scan ${main_files[@]+"${main_files[@]}"})" || rc=$?
    if [ "$rc" = 0 ]; then
      privacy="privacy: ok"
    else
      privacy="$(echo "$f" | sed 's/^/privacy: /')"
      ok_privacy=0
    fi
    rc=0
    f="$(cd "$STAGE" && privacy_scan ${console_files[@]+"${console_files[@]}"})" || rc=$?
    if [ "$rc" = 0 ]; then
      console="console privacy: ok"
    else
      console="$(echo "$f" | sed 's/^/console privacy: /')"
    fi
  fi
  rm -rf "$SCAN_DIR"

  if [ "$status" = ok ] && [ "$ok_privacy" = 1 ]; then
    name="$(archive_name ok)"
  else
    name="$(archive_name failed)"
  fi

  # STATUS is written after the scan, because it holds the scan's result.
  # It holds no identity string: only kinds, file names and fixed texts.
  {
    echo "status: $status"
    echo "measurement: $M"
    echo "payload: ${PAYLOAD:-none}"
    if [ -n "$PR_NAME" ]; then
      echo "pull request: $PR_NAME"
      echo "base: $PR_BASE"
      [ -z "$PR_VARIANT" ] || echo "variant: $PR_VARIANT"
      echo "head: $PR_HEAD"
    fi
    echo "step: $STEP"
    echo "exit: $code ($(exit_meaning "$code"))"
    [ -z "$STOP_REASON" ] || echo "reason: $STOP_REASON"
    if [ "$M" = session ]; then
      echo "m2 encoding: ${M2_ENCODING:-none}"
      session_status_lines "$status"
    fi
    echo "bundle commit: ${HARNESS_COMMIT:-unknown}"
    echo "started: ${STARTED:-unknown}  ended: $ended"
    echo "$privacy"
    if [ -n "$note" ]; then
      echo "privacy skipped (shorter than 3 characters): n/a"
    else
      echo "privacy skipped (shorter than 3 characters): $(skipped_kinds)"
      echo "privacy masked before the search (this run's own names): $(masked_list)"
    fi
    echo "$console"
    echo "archive: $name"
  } > "$STAGE/STATUS"

  # Checksums of every file except SHA256SUMS itself, with relative names.
  (cd "$STAGE" && find . -type f ! -path ./SHA256SUMS | sed 's|^\./||' | LC_ALL=C sort |
    while IFS= read -r f; do sha256sum "$f"; done > SHA256SUMS)

  mkdir -p "$RF/out"
  if pack_stage "$RF/out/.partial-$name" && mv "$RF/out/.partial-$name" "$RF/out/$name"; then
    echo
    print_outcome "$STAGE"
  else
    rm -f "$RF/out/.partial-$name"
    echo
    echo "Packing failed: no archive. The files are in $STAGE"
  fi
}

main() {
  case "${1:-}" in
    m1 | m2 | m3 | session)
      [ "$#" = 1 ] || usage
      start "$1"
      ;;
    status)
      status
      ;;
    --child)
      [ "$#" = 3 ] || usage
      run_child "$2" "$3"
      ;;
    --identity-check)
      shift
      identity_check "$@"
      ;;
    *)
      usage
      ;;
  esac
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi
