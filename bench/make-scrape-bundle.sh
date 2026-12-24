#!/usr/bin/env bash
# Makes the one file that is uploaded to the rented machine for the
# scrape-path measurements (docs/design.md, section 5.17, amendment E1).
#
# - Takes only committed files from HEAD, so a bundle is always one commit of
#   this repository; it stops if a listed file is untracked or changed.
#   - always: bench/vm/bootstrap.sh and bench/vm/common.sh;
#   - m1: bench/run-scrape-bench.sh;
#   - m2: bench/scrape/run-scrape-loop.sh, bench/scrape/loop_test.go and the
#     fake engine, bench/scrape/fakeengine/{main,main_test}.go;
#   - m3 (docs/design.md 5.18): bench/scrape/run-route-loop.sh,
#     bench/scrape/routeloop_test.go, the sender bench/scrape/routesender/
#     {main,clock_linux,clock_other,main_test}.go, the engine
#     bench/scrape/routeengine/{main,main_test}.go and the window order
#     bench/scrape/route-order.txt; no payload (M3 serves upstream's sample);
#   - the payload, if one is given (a tracked file, for example M4's capture).
# - A pull-request bundle (docs/design.md 5.19, P1-D (a)) is M1 unchanged, on
#   upstream's sample, at a pull request's base and head instead of the pin
#   and main: M1's files, "measurements: m1", "payload: none", and the
#   pull request's name, the two commits, the head's URL and optionally a
#   ref as BUNDLE lines. The machine fetches the base from upstream and the
#   head from the head url: by the ref if one is given (for example
#   refs/pull/<N>/head in upstream, for a draft), else by its hash. Before it
#   writes anything, the maker checks, read-only, in the fork clone
#   (AIBRIX_REPO) that both commits exist there (the import exports them
#   from there) and that upstream's benchmark file and sample have, at both,
#   checksums that bench/run-scrape-bench.sh pins, the benchmark file's the
#   same at both (else the paid run would stop at the runner's input check).
#   With --second-bench <file> <benchmark> (docs/design.md 5.23, P3-B (b)),
#   the machine also runs that benchmark of the head's file at both commits:
#   BUNDLE then says "second benchmark: <file> <benchmark>" after the other
#   pull-request lines. The maker checks, read-only, that the head has the
#   file as a regular file that defines the benchmark, that the base has no
#   file at that path or the same one, and that the base has its directory.
#   The file may be in the package of upstream's benchmark file: the runner
#   builds that benchmark's binaries before it copies the file into the base.
#   With --head-bench <file> <benchmark> (docs/design.md 5.24, P4-E), after
#   --second-bench when both are given, the machine also runs that benchmark
#   of the head's file at the head only: BUNDLE then says "head benchmark:
#   <file> <benchmark>" last. The maker checks, read-only, that the head has
#   the file as a regular file that defines the benchmark, and that its name
#   is not the second benchmark's. Without them a pull-request bundle is what
#   it was.
# - A pull request's M2 (`m2pr`, docs/design.md 5.24, R4-H) is M2 at 100, 500
#   and 1,000 pods for three commits: the pull request's base, a variant and
#   its head. It holds M2's files, the capture's payload and its load phase
#   (bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt and
#   load.jsonl.xz, fixed), and BUNDLE says "measurements: m2", the payload,
#   "frames: <path>", "m2 encoding: plain", then the pull-request lines with
#   "variant: <hash>" between "base:" and "head:". The machine fetches the
#   base from upstream, the head from the head url (by the ref if one is
#   given, else by its hash) and the variant from the head url by its hash.
#   Before it writes anything, the maker checks, read-only, in the fork clone
#   (AIBRIX_REPO) that the three commits exist there and that each has the two
#   functions the loop test relies on (initMetricsCache in
#   pkg/cache/cache_init.go, newReadyMetricsPod in
#   pkg/cache/cache_metrics_test.go, as the runner greps them).
# - A session bundle holds several measurement steps, which the machine runs
#   one after another in one start (bench/vm/bootstrap.sh session). Its steps,
#   in order (the default; --steps picks some of them):
#   - m1-payload: M1 on the payload, at main only;
#   - m2-sample:  M2 on upstream's sample;
#   - m2-payload: M2 on the payload.
#   It holds the files of every measurement it uses, and the payload. M3 is
#   never a session step (it runs alone). A
#   session with an m2 step takes --m2-encoding (default plain, amendment E5): the fake engine's encoding
#   (bench/scrape/run-scrape-loop.sh, M2_ENGINE_ENCODING), recorded in BUNDLE
#   and, by the runner, in each M2 run's meta.txt. Only plain is accepted:
#   amendment E5 says quoted numbers use plain, and harness/scrapeimport.py
#   refuses a gzip run, so a gzip bundle would be a paid run that cannot be
#   placed.
# - Adds two generated files:
#   - BUNDLE: the repository commit, the measurement and the payload; for a
#     session also the encoding and one "step: <m> <payload or none>" line
#     per step, in order; for m3 also "verdict script: harness/routeloop.py
#     <sha256>", the committed verdict script the runner records in meta.txt
#     (it must be tracked and unchanged too, but is not in the bundle);
#     for a pull request also "pull request: <name>", "base: <hash>",
#     "head: <hash>", "head url: <url>" and, if given, "head ref: <ref>" and
#     "second benchmark: <file> <benchmark>" and "head benchmark: <file>
#     <benchmark>", in this order; for a pull request's M2 "payload:",
#     "frames:", "m2 encoding: plain", "pull request:", "base:", "variant:",
#     "head:", "head url:" and, if given, "head ref:", in this order;
#   - SHA256SUMS: the checksum of each file as committed, which the machine
#     checks before it runs anything and the import checks against git.
# - Checks the archive: exactly the expected members, and none of the
#   laptop's personal values ($HOME, the git e-mail, the user name, the short
#   host name) in any file.
# - Prints the commands the owner types (this script runs none of them).
#
# Usage: bench/make-scrape-bundle.sh m1|m2 [payload path]
#        bench/make-scrape-bundle.sh m3
#        bench/make-scrape-bundle.sh session <payload path> [--m2-encoding plain]
#                                    [--steps "m1-payload m2-sample m2-payload"]
#        bench/make-scrape-bundle.sh pr <name> <base> <head> <head url> [<head ref>]
#                                    [--second-bench <file> <benchmark>]
#                                    [--head-bench <file> <benchmark>]
#          name: pr<number>; base, head: full lowercase hashes;
#          head url: https://github.com/<owner>/<repository>[.git], and
#          upstream exactly as https://github.com/vllm-project/aibrix.git;
#          head ref: refs/..., which must point at the head;
#          --second-bench, last: a _test.go file's repository path in the
#          head and a benchmark's name in it, Benchmark<name>;
#          --head-bench, last, after --second-bench if both: the same, for a
#          benchmark at the head only, with another name
#        bench/make-scrape-bundle.sh m2pr <name> <base> <variant> <head> <head url> [<head ref>]
#          the same forms; the variant is a full hash too, fetched from the
#          head url by its hash; the three differ in their first 8 characters
# Env:   OUT (runs/rf-scrape-bundle.tar.gz, runs/rf-scrape-bundle-session.tar.gz
#        for a session, runs/rf-scrape-bundle-<name>.tar.gz for a pull request,
#        runs/rf-scrape-bundle-<name>-m2.tar.gz for a pull request's M2;
#        runs/ is git-ignored)
#        AIBRIX_REPO (../aibrix): the fork clone, for the pull request's checks
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PREFIX=rf-scrape-bundle
# The rented VM, as created by the owner. Only used in the printed commands.
INSTANCE=scrape-bench
ZONE=us-central1-a
# Rough durations on the n2-standard-8 machine, in minutes, for the printed
# plan of a session only. The same numbers as in bench/vm/bootstrap.sh.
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
MAIN8=20865462     # main, as the run directories name it
# Upstream, exactly as bench/vm/bootstrap.sh's AIBRIX_URL: the machine fetches
# a pull request's base from it, and bootstrap and the import compare a head
# url with this text to label the head as upstream's rather than a fork's.
UPSTREAM_URL=https://github.com/vllm-project/aibrix.git
DEFAULT_STEPS="m1-payload m2-sample m2-payload"
# A pull request's M2: the capture's payload and its load phase (fixed).
M2PR_PAYLOAD=bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt
M2PR_FRAMES=bench/testdata/vllm-0.34-cpu-metrics-2/load.jsonl.xz

usage() {
  echo "usage: bench/make-scrape-bundle.sh m1|m2 [payload path]" >&2
  echo "       bench/make-scrape-bundle.sh m3" >&2
  echo "       bench/make-scrape-bundle.sh session <payload path> [--m2-encoding plain] [--steps \"$DEFAULT_STEPS\"]" >&2
  echo "       bench/make-scrape-bundle.sh pr <name> <base> <head> <head url> [<head ref>] [--second-bench <file> <benchmark>] [--head-bench <file> <benchmark>]" >&2
  echo "       bench/make-scrape-bundle.sh m2pr <name> <base> <variant> <head> <head url> [<head ref>]" >&2
  exit 2
}

# The pull request's name, checked first: the default output file is named
# after it.
check_pr_name() {
  local LC_ALL=C
  local name_re='^pr[0-9]+$'
  [[ "$PR_NAME" =~ $name_re ]] || { echo "the name must be pr<number>, for example pr1" >&2; exit 2; }
}

# The pull request's other arguments, checked as bench/vm/bootstrap.sh and
# harness/scrapeimport.py check the BUNDLE lines, and more strictly where a
# shape they accept would fail only on the paid machine (the maker is the
# gate before it). The C locale keeps the ranges ASCII. Run directories are
# named m1-<first 8 characters>, so those must differ too. The URL is not
# printed back: it may carry what it must not.
check_pr() {
  local LC_ALL=C
  local hash_re='^[0-9a-f]{40}$' ref_re='^refs/[A-Za-z0-9._/-]+$'
  local url_re='^https://github\.com/[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$'
  local lower
  [[ "$PR_BASE" =~ $hash_re ]] || { echo "the base must be a full commit hash: 40 lowercase hex characters" >&2; exit 2; }
  [[ "$PR_HEAD" =~ $hash_re ]] || { echo "the head must be a full commit hash: 40 lowercase hex characters" >&2; exit 2; }
  [ "$PR_BASE" != "$PR_HEAD" ] || { echo "the base and the head are the same commit" >&2; exit 2; }
  [ "${PR_BASE:0:8}" != "${PR_HEAD:0:8}" ] \
    || { echo "the base and the head share their first 8 characters, which name the run directories" >&2; exit 2; }
  if ! [[ "$PR_HEAD_URL" =~ $url_re ]] || [[ "$PR_HEAD_URL" == *..* ]]; then
    echo "the head url must be https://github.com/<owner>/<repository> (optionally .git), with no query, credentials or '..'" >&2
    exit 2
  fi
  # GitHub has no repository named like this, so the fetch would fail.
  if [[ "${PR_HEAD_URL##*/}" == .* ]]; then
    echo "the head url's repository name must not begin with '.'" >&2
    exit 2
  fi
  # Upstream in any other spelling (GitHub ignores case and '.git') would be
  # labelled as the pull request's fork by bootstrap and the import, which
  # compare the exact text.
  lower="$(tr '[:upper:]' '[:lower:]' <<< "$PR_HEAD_URL")"
  if [ "$PR_HEAD_URL" != "$UPSTREAM_URL" ] \
    && { [ "$lower" = "$UPSTREAM_URL" ] || [ "$lower" = "${UPSTREAM_URL%.git}" ]; }; then
    echo "the head url names upstream: give it exactly as $UPSTREAM_URL" >&2
    exit 2
  fi
  if [ "$PR_HAS_REF" = 1 ]; then
    if ! [[ "$PR_HEAD_REF" =~ $ref_re ]] || [[ "$PR_HEAD_REF" == *..* || "$PR_HEAD_REF" == *//* \
      || "$PR_HEAD_REF" == */ || "$PR_HEAD_REF" == *. || "$PR_HEAD_REF" == *.lock ]]; then
      echo "the head ref must be refs/<name>, for example refs/pull/<N>/head: no '..' or '//', not ending in '/', '.' or '.lock'" >&2
      exit 2
    fi
    # git's own rules are per part (none may begin with '.' or end in
    # '.lock'); it needs no repository, and never the fork clone.
    if ! git check-ref-format "$PR_HEAD_REF"; then
      echo "the head ref is not a valid ref name (git check-ref-format refuses it): no part may begin with '.' or end in '.lock'" >&2
      exit 2
    fi
  fi
}

# The variant of a pull request's M2: a full hash, neither the base nor the
# head, and apart from both in its first 8 characters, which name its tree.
check_variant() {
  local LC_ALL=C
  local hash_re='^[0-9a-f]{40}$'
  [[ "$PR_VARIANT" =~ $hash_re ]] || { echo "the variant must be a full commit hash: 40 lowercase hex characters" >&2; exit 2; }
  [ "$PR_VARIANT" != "$PR_BASE" ] && [ "$PR_VARIANT" != "$PR_HEAD" ] \
    || { echo "the variant is the base or the head" >&2; exit 2; }
  [ "${PR_VARIANT:0:8}" != "${PR_BASE:0:8}" ] && [ "${PR_VARIANT:0:8}" != "${PR_HEAD:0:8}" ] \
    || { echo "the variant shares its first 8 characters with the base or the head, which name the trees" >&2; exit 2; }
}

# The second benchmark's arguments, as bench/vm/bootstrap.sh and
# harness/scrapeimport.py check its BUNDLE line: a _test.go file by its
# repository path, in a directory, every part beginning with a letter or a
# digit (so no '.', '..', '//', and no name the go tool ignores, which begins
# with '.' or '_'), no '..' inside a part either, and a benchmark's name.
check_second() {
  local LC_ALL=C
  local file_re='^([A-Za-z0-9][A-Za-z0-9_.-]*/)+[A-Za-z0-9][A-Za-z0-9_.-]*_test\.go$' name_re='^Benchmark[A-Za-z0-9_]+$'
  if ! [[ "$SECOND_FILE" =~ $file_re ]] || [[ "$SECOND_FILE" == *..* || "$SECOND_FILE" == *//* ]]; then
    echo "the second benchmark's file must be the repository path of a _test.go file in a package directory, each part beginning with a letter or a digit, for example pkg/metrics/x_test.go" >&2
    exit 2
  fi
  [[ "$SECOND_NAME" =~ $name_re ]] || { echo "the second benchmark's name must be Benchmark<name>" >&2; exit 2; }
}

# The arguments of the benchmark at the head only, of the same forms as the
# second benchmark's, and with another name: the two raw files are
# raw-<name>.txt in the head's run directory.
check_head_bench() {
  local LC_ALL=C
  local file_re='^([A-Za-z0-9][A-Za-z0-9_.-]*/)+[A-Za-z0-9][A-Za-z0-9_.-]*_test\.go$' name_re='^Benchmark[A-Za-z0-9_]+$'
  if ! [[ "$HB_FILE" =~ $file_re ]] || [[ "$HB_FILE" == *..* || "$HB_FILE" == *//* ]]; then
    echo "the head benchmark's file must be the repository path of a _test.go file in a package directory, each part beginning with a letter or a digit, for example pkg/metrics/x_test.go" >&2
    exit 2
  fi
  [[ "$HB_NAME" =~ $name_re ]] || { echo "the head benchmark's name must be Benchmark<name>" >&2; exit 2; }
  [ "$HB_NAME" != "$SECOND_NAME" ] || { echo "the head benchmark's name is the second benchmark's: their raw files would be the same" >&2; exit 2; }
}

# The sha256 of standard input, as hex (sha256sum on Linux and recent macOS,
# shasum elsewhere).
sha256_stdin() {
  local out
  if command -v sha256sum > /dev/null; then
    out="$(sha256sum)"
  else
    out="$(shasum -a 256)"
  fi
  echo "${out%% *}"
}

# A number of minutes rounded to the nearest 5 ("about").
about5() {
  echo $((($1 + 2) / 5 * 5))
}

# The arguments. A single measurement: m1|m2 [payload], or m3. A session: the
# payload, the engine encoding, and optionally the steps.
[ "$#" -ge 1 ] || usage
M="$1"
shift
PAYLOAD=""
ENCODING=""
PR_NAME=""
PR_HAS_REF=0
SECOND_FILE=""
SECOND_NAME=""
SECOND_GIVEN=0
HB_FILE=""
HB_NAME=""
HB_GIVEN=0
PR_VARIANT=""
FRAMES=""
STEP_NAMES="$DEFAULT_STEPS"
case "$M" in
  m1 | m2)
    [ "$#" -le 1 ] || usage
    PAYLOAD="${1:-}"
    ;;
  m3)
    # M3 serves upstream's sample from its export: no payload.
    [ "$#" = 0 ] || { echo "m3 takes no payload" >&2; usage; }
    ;;
  session)
    [ "$#" -ge 1 ] && [ -n "$1" ] || usage
    PAYLOAD="$1"
    shift
    while [ "$#" -gt 0 ]; do
      case "$1" in
        --m2-encoding) [ "$#" -ge 2 ] || usage; ENCODING="$2"; shift 2 ;;
        --steps) [ "$#" -ge 2 ] || usage; STEP_NAMES="$2"; shift 2 ;;
        *) usage ;;
      esac
    done
    ;;
  pr)
    # M1 on upstream's sample at two given commits: no payload. The ref is
    # optional; an empty one is refused, not taken as absent. A second
    # benchmark, if any, comes last, but for a benchmark at the head only,
    # which comes after it.
    if [ "$#" -ge 3 ] && [ "${*: -3:1}" = --head-bench ]; then
      HB_FILE="${*: -2:1}" HB_NAME="${*: -1:1}" HB_GIVEN=1
      set -- "${@:1:$(($# - 3))}"
    fi
    if [ "$#" -ge 3 ] && [ "${*: -3:1}" = --second-bench ]; then
      SECOND_FILE="${*: -2:1}" SECOND_NAME="${*: -1:1}" SECOND_GIVEN=1
      set -- "${@:1:$(($# - 3))}"
    fi
    [ "$#" = 4 ] || [ "$#" = 5 ] || usage
    PR_NAME="$1" PR_BASE="$2" PR_HEAD="$3" PR_HEAD_URL="$4" PR_HEAD_REF="${5:-}"
    [ "$#" = 4 ] || PR_HAS_REF=1
    check_pr_name
    # Before the other checks, so that a refused remake (after a new push,
    # say) leaves no older bundle at this path to be uploaded by mistake.
    OUT="${OUT:-runs/rf-scrape-bundle-$PR_NAME.tar.gz}"
    rm -f "$OUT"
    check_pr
    # Given, even empty, it is checked: an empty one is refused, not taken as absent.
    [ "$SECOND_GIVEN" = 0 ] || check_second
    [ "$HB_GIVEN" = 0 ] || check_head_bench
    M=m1
    ;;
  m2pr)
    # M2 at three given commits, on the fixed payload and frames. The ref is
    # optional, as for pr.
    [ "$#" = 5 ] || [ "$#" = 6 ] || usage
    PR_NAME="$1" PR_BASE="$2" PR_VARIANT="$3" PR_HEAD="$4" PR_HEAD_URL="$5" PR_HEAD_REF="${6:-}"
    [ "$#" = 5 ] || PR_HAS_REF=1
    check_pr_name
    # Before the other checks, as for pr.
    OUT="${OUT:-runs/rf-scrape-bundle-$PR_NAME-m2.tar.gz}"
    rm -f "$OUT"
    check_pr
    # The variant is fetched from the head url by its hash, and the variant's
    # and the head's meta.txt lines name the pull request's fork: so the head
    # url is a fork's, never upstream's.
    [ "$PR_HEAD_URL" != "$UPSTREAM_URL" ] || { echo "a pull request's M2 takes the variant and the head from the pull request's fork: the head url must not be upstream's" >&2; exit 2; }
    check_variant
    PAYLOAD="$M2PR_PAYLOAD"
    FRAMES="$M2PR_FRAMES"
    ENCODING=plain
    M=m2
    ;;
  *) usage ;;
esac
# The output file, unless OUT names one. A session bundle has its own name,
# so that it never overwrites a single-measurement bundle.
if [ -z "${OUT:-}" ]; then
  if [ "$M" = session ]; then
    OUT=runs/rf-scrape-bundle-session.tar.gz
  else
    OUT=runs/rf-scrape-bundle.tar.gz
  fi
fi

# A session's steps: the BUNDLE lines, what each step is, and which
# measurements it needs. A step name that is not known, or one that comes
# twice, stops here.
HAS_M1=0
HAS_M2=0
STEP_LINES=""   # "step: <m> <payload path or none>" lines, for BUNDLE
PLAN=""         # one printed line per step
WORK_MIN="$SETUP_MIN"   # the setup and the steps, without the idle waits
N=0
if [ "$M" = session ]; then
  BASE="$(basename "$PAYLOAD" .txt)"
  WAIT="an idle wait of up to $IDLE_MAX_MIN min (about $IDLE_LAST_MIN min last time)"
  SEEN=" "
  for s in $STEP_NAMES; do
    case "$SEEN" in
      *" $s "*) echo "step $s is listed twice" >&2; exit 2 ;;
    esac
    SEEN="$SEEN$s "
    N=$((N + 1))
    case "$s" in
      m3*)
        echo "$s: M3 is not a session step; make its bundle alone: bench/make-scrape-bundle.sh m3" >&2
        exit 2
        ;;
      m1-payload)
        HAS_M1=1
        line="m1 $PAYLOAD"
        text="M1 on the captured payload $BASE, at main $MAIN8 only, into m1-$MAIN8-$BASE: about $M1_PAYLOAD_MIN min, plus $WAIT"
        WORK_MIN=$((WORK_MIN + M1_PAYLOAD_MIN))
        ;;
      m2-sample)
        HAS_M2=1
        line="m2 none"
        text="M2 on upstream's sample, engine encoding ${ENCODING:-plain}, into m2-$MAIN8: about $M2_BUILD_MIN min of build and $M2_MIN min of cases, plus $WAIT"
        WORK_MIN=$((WORK_MIN + M2_MIN + M2_BUILD_MIN))
        ;;
      m2-payload)
        HAS_M2=1
        line="m2 $PAYLOAD"
        text="M2 on the captured payload $BASE, engine encoding ${ENCODING:-plain}, into m2-$MAIN8-$BASE: about $M2_BUILD_MIN min of build and $M2_MIN min of cases, plus $WAIT"
        WORK_MIN=$((WORK_MIN + M2_MIN + M2_BUILD_MIN))
        ;;
      *)
        echo "unknown step: $s (known steps: $DEFAULT_STEPS)" >&2
        exit 2
        ;;
    esac
    STEP_LINES="${STEP_LINES}step: $line"$'\n'
    PLAN="${PLAN}  step $N: $text"$'\n'
  done
  [ "$N" -gt 0 ] || { echo "a session needs at least one step" >&2; exit 2; }
  # The engine encoding: plain unless given (amendment E5), and refused when
  # given without an m2 step, so that BUNDLE never records an encoding that
  # no step used. Only plain: the import refuses to place a gzip run.
  if [ "$HAS_M2" = 1 ]; then
    ENCODING="${ENCODING:-plain}"
    case "$ENCODING" in
      plain) ;;
      gzip) echo "--m2-encoding gzip is refused: amendment E5 quotes M2 with plain only, and the import refuses a gzip run" >&2; exit 2 ;;
      *) echo "--m2-encoding must be plain, not $ENCODING" >&2; exit 2 ;;
    esac
  elif [ -n "$ENCODING" ]; then
    echo "--m2-encoding is given, but no step is an m2 step" >&2
    exit 2
  fi
fi

FILES=(bench/vm/bootstrap.sh bench/vm/common.sh)
case "$M" in
  m1) HAS_M1=1 ;;
  m2) HAS_M2=1 ;;
esac
[ "$HAS_M1" = 0 ] || FILES+=(bench/run-scrape-bench.sh)
[ "$HAS_M2" = 0 ] || FILES+=(bench/scrape/run-scrape-loop.sh bench/scrape/loop_test.go
  bench/scrape/fakeengine/main.go bench/scrape/fakeengine/main_test.go)
[ "$M" != m3 ] || FILES+=(bench/scrape/run-route-loop.sh bench/scrape/routeloop_test.go
  bench/scrape/routesender/main.go bench/scrape/routesender/clock_linux.go
  bench/scrape/routesender/clock_other.go bench/scrape/routesender/main_test.go
  bench/scrape/routeengine/main.go bench/scrape/routeengine/main_test.go
  bench/scrape/route-order.txt)
# M3's verdict script: committed and unchanged, recorded in BUNDLE, not bundled.
VERDICT=harness/routeloop.py
[ -z "$PAYLOAD" ] || FILES+=("$PAYLOAD")
[ -z "$FRAMES" ] || FILES+=("$FRAMES")

# Each file must be tracked under exactly this path (so no absolute path,
# "./" or ".." reaches BUNDLE) and unchanged since HEAD.
for f in "${FILES[@]}"; do
  if [ "$(git ls-files -- "$f")" != "$f" ]; then
    echo "$f is not a tracked file: commit these files first" >&2
    exit 2
  fi
done
if [ -n "$(git status --porcelain -- "${FILES[@]}")" ]; then
  echo "These files have uncommitted changes: commit these files first" >&2
  git status --short -- "${FILES[@]}" >&2
  exit 2
fi
if [ "$M" = m3 ]; then
  if [ "$(git ls-files -- "$VERDICT")" != "$VERDICT" ] || [ -n "$(git status --porcelain -- "$VERDICT")" ]; then
    echo "$VERDICT is not tracked or has uncommitted changes: commit it first" >&2
    exit 2
  fi
fi

# A pull request: both commits must be in the fork clone, and upstream's
# benchmark file and sample at both must have checksums that the bundled
# runner pins (read from it at HEAD, so the two cannot drift apart), the
# benchmark file's the same at both. Only git cat-file there: the clone is
# read-only to this script.
# A pull request's M2: the three commits in the fork clone, each with the two
# functions the loop test relies on. Only git cat-file there.
if [ -n "$PR_VARIANT" ]; then
  AIBRIX_REPO="${AIBRIX_REPO:-../aibrix}"
  [ -d "$AIBRIX_REPO" ] || { echo "$AIBRIX_REPO (AIBRIX_REPO) is not a directory: the fork clone is needed" >&2; exit 2; }
  for role in base variant head; do
    case "$role" in base) c="$PR_BASE" ;; variant) c="$PR_VARIANT" ;; head) c="$PR_HEAD" ;; esac
    if [ "$(git -C "$AIBRIX_REPO" cat-file -t "$c" 2> /dev/null)" != commit ]; then
      echo "the $role $c is not a commit in $AIBRIX_REPO (AIBRIX_REPO): the maker checks there that the loop test can be built at it" >&2
      exit 2
    fi
    for check in "pkg/cache/cache_init.go initMetricsCache" "pkg/cache/cache_metrics_test.go newReadyMetricsPod"; do
      f="${check% *}" fn="${check#* }"
      # grep reads all of its input (no -q): an early exit would fail the pipe.
      if ! git -C "$AIBRIX_REPO" cat-file blob "$c:$f" 2> /dev/null | LC_ALL=C grep -E "^func $fn\(" > /dev/null; then
        echo "the $role ${c:0:8} has no func $fn in $f: the loop test cannot be built there" >&2
        exit 2
      fi
    done
  done
elif [ -n "$PR_NAME" ]; then
  AIBRIX_REPO="${AIBRIX_REPO:-../aibrix}"
  [ -d "$AIBRIX_REPO" ] || { echo "$AIBRIX_REPO (AIBRIX_REPO) is not a directory: the fork clone is needed" >&2; exit 2; }
  RUNNER_TEXT="$(git cat-file blob HEAD:bench/run-scrape-bench.sh)"
  # The value of the runner's one NAME=value line for $1, in the form $2.
  pinned() {
    local v
    v="$(sed -n "s/^$1=//p" <<< "$RUNNER_TEXT")"
    if [ -z "$v" ] || [ "$(wc -l <<< "$v")" -ne 1 ] || ! LC_ALL=C grep -q -x -E "$2" <<< "$v"; then
      echo "bench/run-scrape-bench.sh at HEAD has no single $1= line in the expected form" >&2
      exit 2
    fi
    echo "$v"
  }
  # Each in its own assignment, so that a failed one stops the script.
  BENCH_PATH="$(pinned BENCH_FILE '[A-Za-z0-9._/-]+')"
  SAMPLE_PATH="$(pinned SAMPLE '[A-Za-z0-9._/-]+')"
  BENCH_SUM="$(pinned BENCH_FILE_SHA256 '[0-9a-f]{64}')"
  BENCH_SUM_3832="$(pinned BENCH_FILE_SHA256_3832 '[0-9a-f]{64}')"
  SAMPLE_SUM="$(pinned SAMPLE_SHA256 '[0-9a-f]{64}')"
  for role in base head; do
    if [ "$role" = base ]; then c="$PR_BASE"; else c="$PR_HEAD"; fi
    if [ "$(git -C "$AIBRIX_REPO" cat-file -t "$c" 2> /dev/null)" != commit ]; then
      if [ "$role" = base ]; then
        echo "the base $c is not a commit in $AIBRIX_REPO (AIBRIX_REPO): the import exports it from there; fetch upstream's main there first" >&2
      else
        echo "the head $c is not a commit in $AIBRIX_REPO (AIBRIX_REPO): the head must be committed in $AIBRIX_REPO and pushed to the fork" >&2
      fi
      exit 2
    fi
    for kind in "benchmark file" sample; do
      if [ "$kind" = sample ]; then f="$SAMPLE_PATH" want="$SAMPLE_SUM"; else f="$BENCH_PATH" want="$BENCH_SUM $BENCH_SUM_3832"; fi
      if ! git -C "$AIBRIX_REPO" cat-file -e "$c:$f" 2> /dev/null; then
        echo "the $role ${c:0:8} has no upstream $kind $f: the runner would stop at its input check" >&2
        exit 2
      fi
      # A path that is not a blob gives the sum of nothing, which no pin matches.
      got="$(git -C "$AIBRIX_REPO" cat-file blob "$c:$f" 2> /dev/null | sha256_stdin || true)"
      if [[ " $want " != *" $got "* ]]; then
        echo "the $role ${c:0:8} changes upstream's $kind $f: its sha256 is not one that bench/run-scrape-bench.sh pins, so the runner would stop at its input check" >&2
        exit 2
      fi
      if [ "$kind" = "benchmark file" ]; then
        if [ "$role" = base ]; then
          BASE_BENCH_SUM="$got"
        elif [ "$got" != "$BASE_BENCH_SUM" ]; then
          echo "the base ${PR_BASE:0:8} and the head ${c:0:8} have different pinned forms of upstream's $kind $f: the runner needs the same one at both, so it would stop at its input check" >&2
          exit 2
        fi
      fi
    done
  done
  # The second benchmark: a regular file of the head that defines it; at the
  # base no file at that path or the same one, and its directory.
  if [ -n "$SECOND_FILE" ]; then
    mode="$(git -C "$AIBRIX_REPO" ls-tree "$PR_HEAD" -- "$SECOND_FILE" 2> /dev/null | cut -d' ' -f1)"
    if [ "$mode" != 100644 ] && [ "$mode" != 100755 ]; then
      echo "the head ${PR_HEAD:0:8} has no regular file $SECOND_FILE (the second benchmark)" >&2
      exit 2
    fi
    # grep reads all of its input (no -q): an early exit would fail the pipe.
    if ! git -C "$AIBRIX_REPO" cat-file blob "$PR_HEAD:$SECOND_FILE" \
      | LC_ALL=C grep -E "^func $SECOND_NAME\(b \*testing\.B\) \{" > /dev/null; then
      echo "the head's $SECOND_FILE defines no func $SECOND_NAME(b *testing.B)" >&2
      exit 2
    fi
    SECOND_SUM="$(git -C "$AIBRIX_REPO" cat-file blob "$PR_HEAD:$SECOND_FILE" | sha256_stdin)"
    base_mode="$(git -C "$AIBRIX_REPO" ls-tree "$PR_BASE" -- "$SECOND_FILE" 2> /dev/null | cut -d' ' -f1)"
    if [ -n "$base_mode" ]; then
      if { [ "$base_mode" != 100644 ] && [ "$base_mode" != 100755 ]; } \
        || [ "$(git -C "$AIBRIX_REPO" cat-file blob "$PR_BASE:$SECOND_FILE" | sha256_stdin)" != "$SECOND_SUM" ]; then
        echo "the base ${PR_BASE:0:8} has another $SECOND_FILE than the head: the runner would stop, since both commits must run the same benchmark" >&2
        exit 2
      fi
    elif [ "$(git -C "$AIBRIX_REPO" cat-file -t "$PR_BASE:$(dirname "$SECOND_FILE")" 2> /dev/null)" != tree ]; then
      echo "the base ${PR_BASE:0:8} has no directory $(dirname "$SECOND_FILE") for the second benchmark" >&2
      exit 2
    fi
  fi
  # The benchmark at the head only: a regular file of the head that defines it.
  if [ -n "$HB_FILE" ]; then
    mode="$(git -C "$AIBRIX_REPO" ls-tree "$PR_HEAD" -- "$HB_FILE" 2> /dev/null | cut -d' ' -f1)"
    if [ "$mode" != 100644 ] && [ "$mode" != 100755 ]; then
      echo "the head ${PR_HEAD:0:8} has no regular file $HB_FILE (the benchmark at the head only)" >&2
      exit 2
    fi
    if ! git -C "$AIBRIX_REPO" cat-file blob "$PR_HEAD:$HB_FILE" \
      | LC_ALL=C grep -E "^func $HB_NAME\(b \*testing\.B\) \{" > /dev/null; then
      echo "the head's $HB_FILE defines no func $HB_NAME(b *testing.B)" >&2
      exit 2
    fi
    HB_SUM="$(git -C "$AIBRIX_REPO" cat-file blob "$PR_HEAD:$HB_FILE" | sha256_stdin)"
  fi
fi

COMMIT="$(git rev-parse HEAD)"

# Checksums of the committed content (not the working tree), in the format
# that `sha256sum --check` reads: "<hex>  <path>".
SUMS=""
for f in "${FILES[@]}"; do
  SUMS="$SUMS$(git cat-file blob "HEAD:$f" | sha256_stdin)  $f"$'\n'
done
BUNDLE="bundle: rf-scrape
repository commit: $COMMIT
measurements: $M
payload: ${PAYLOAD:-none}
"
if [ "$M" = session ]; then
  BUNDLE="${BUNDLE}m2 encoding: ${ENCODING:-none}
$STEP_LINES"
fi
if [ -n "$PR_VARIANT" ]; then
  BUNDLE="${BUNDLE}frames: $FRAMES
m2 encoding: $ENCODING
"
fi
if [ "$M" = m3 ]; then
  BUNDLE="${BUNDLE}verdict script: $VERDICT $(git cat-file blob "HEAD:$VERDICT" | sha256_stdin)
"
fi
if [ -n "$PR_NAME" ]; then
  BUNDLE="${BUNDLE}pull request: $PR_NAME
base: $PR_BASE
"
  [ -z "$PR_VARIANT" ] || BUNDLE="${BUNDLE}variant: $PR_VARIANT
"
  BUNDLE="${BUNDLE}head: $PR_HEAD
head url: $PR_HEAD_URL
"
  [ "$PR_HAS_REF" = 0 ] || BUNDLE="${BUNDLE}head ref: $PR_HEAD_REF
"
  [ -z "$SECOND_FILE" ] || BUNDLE="${BUNDLE}second benchmark: $SECOND_FILE $SECOND_NAME
"
  [ -z "$HB_FILE" ] || BUNDLE="${BUNDLE}head benchmark: $HB_FILE $HB_NAME
"
fi

mkdir -p "$(dirname "$OUT")"
rm -f "$OUT"
TMP="$(mktemp -d)"
# Unless every check below passed, the archive is deleted on exit.
CHECKED=0
trap '[ "$CHECKED" = 1 ] || rm -f "$OUT"; rm -rf "$TMP"' EXIT
fail() {
  echo "$1" >&2
  exit 2
}

# The virtual files' paths carry the prefix themselves (git puts them at the
# top level otherwise).
git archive --format=tar.gz --prefix="$PREFIX/" \
  --add-virtual-file="$PREFIX/BUNDLE:$BUNDLE" \
  --add-virtual-file="$PREFIX/SHA256SUMS:$SUMS" \
  -o "$OUT" HEAD -- "${FILES[@]}"

# 1. Exactly the expected members: the files, BUNDLE, SHA256SUMS, and the
#    directories above them (git archive writes directory entries).
for f in "${FILES[@]}" BUNDLE SHA256SUMS; do
  echo "$PREFIX/$f"
  d="$(dirname "$f")"
  while [ "$d" != . ]; do
    echo "$PREFIX/$d/"
    d="$(dirname "$d")"
  done
done > "$TMP/want.raw"
echo "$PREFIX/" >> "$TMP/want.raw"
LC_ALL=C sort -u "$TMP/want.raw" > "$TMP/want"
tar -tzf "$OUT" | LC_ALL=C sort > "$TMP/got"
cmp -s "$TMP/want" "$TMP/got" || fail "the archive's members are not the expected ones: $(diff "$TMP/want" "$TMP/got" | tr '\n' ' ')"

# 2. No personal value of this laptop in any file. Only personal values are
#    searched for, not generic prefixes such as /home/, which the scripts
#    may name. grep reads a file, not a pipe. Values shorter than 3
#    characters are skipped. The value itself is never printed.
tar -xzOf "$OUT" > "$TMP/all"
check() {
  local kind="$1" mode="$2" value="$3" rc=0
  [ "${#value}" -ge 3 ] || return 0
  if [ "$mode" = word ]; then
    grep -a -q -w -F -e "$value" "$TMP/all" || rc=$?
  else
    grep -a -q -F -e "$value" "$TMP/all" || rc=$?
  fi
  case "$rc" in
    0) fail "the bundle contains a personal value ($kind); remove it from the files and commit again" ;;
    1) ;;
    *) fail "could not read the extracted bundle" ;;
  esac
}
check home fixed "${HOME:-}"
check "git e-mail" fixed "$(git config user.email || true)"
check user word "$(id -un)"
check host word "$(hostname -s 2> /dev/null || true)"

CHECKED=1
SIZE="$(wc -c < "$OUT" | tr -d ' ')"
echo "Bundle: $OUT ($SIZE bytes)"
echo "sha256: $(sha256_stdin < "$OUT")"
echo "repository commit: $COMMIT"
if [ -n "$PR_VARIANT" ]; then
  echo "measurement: m2 (pull request $PR_NAME), payload: $PAYLOAD"
  echo "frames: $FRAMES"
  echo "m2 encoding: $ENCODING"
  echo "base: $PR_BASE"
  echo "variant: $PR_VARIANT"
  echo "head: $PR_HEAD"
  echo "head url: $PR_HEAD_URL"
  [ "$PR_HAS_REF" = 0 ] || echo "head ref: $PR_HEAD_REF"
  echo "run directory: m2-scale-${PR_BASE:0:8}"
  echo "M2 of the pull request at 100, 500 and 1,000 pods, base, variant and head (rough times on the"
  echo "n2-standard-8 machine): about $SETUP_MIN min of setup, $M2PR_BUILD_MIN min of build and $M2PR_MIN min of cases,"
  echo "plus an idle wait of up to $IDLE_MAX_MIN min: about $(about5 $((SETUP_MIN + M2PR_BUILD_MIN + M2PR_MIN + IDLE_LAST_MIN))) min in all if the wait takes about $IDLE_LAST_MIN min as last time."
  echo
  echo "Before the run: the base is an upstream commit (the machine fetches it"
  echo "by its hash from $UPSTREAM_URL)."
  echo "Before the run: the variant is pushed to the head url on a branch at"
  echo "exactly the variant (the machine fetches it by its hash)."
  if [ "$PR_HAS_REF" = 1 ]; then
    echo "Before the run: $PR_HEAD_REF at the head url points at exactly the head"
    echo "(the machine fetches the ref and stops if it is another commit)."
    echo "Check both on the laptop before starting the VM; this must print the head"
    echo "($PR_HEAD), and list a branch at the variant ($PR_VARIANT):"
    echo
    echo "git ls-remote $PR_HEAD_URL $PR_HEAD_REF"
    echo "git ls-remote $PR_HEAD_URL"
  else
    echo "Before the run: the pull request's branch is pushed to the head url at"
    echo "exactly the head (the machine fetches the head by its hash)."
    echo "Check both on the laptop before starting the VM; this must list a branch"
    echo "at the head ($PR_HEAD) and one at the variant ($PR_VARIANT):"
    echo
    echo "git ls-remote $PR_HEAD_URL"
  fi
  echo
  echo "After a new push, make a new bundle."
  echo "A second run under the same name needs results/scrape/$PR_NAME/m2-scale-${PR_BASE:0:8}/ moved away"
  echo "before its import (the import refuses an existing destination)."
elif [ -n "$PR_NAME" ]; then
  echo "measurement: m1 (pull request $PR_NAME), payload: none"
  echo "base: $PR_BASE"
  echo "head: $PR_HEAD"
  echo "head url: $PR_HEAD_URL"
  [ "$PR_HAS_REF" = 0 ] || echo "head ref: $PR_HEAD_REF"
  echo "run directories: m1-${PR_BASE:0:8} (base), m1-${PR_HEAD:0:8} (head)"
  if [ -n "$SECOND_FILE" ]; then
    echo "second benchmark: $SECOND_NAME in the head's $SECOND_FILE, at both commits, into raw-$SECOND_NAME.txt"
    echo "  in each run directory (sha256 $SECOND_SUM)"
  fi
  if [ -n "$HB_FILE" ]; then
    echo "head benchmark: $HB_NAME in the head's $HB_FILE, at the head only, into raw-$HB_NAME.txt"
    echo "  in m1-${PR_HEAD:0:8} (sha256 $HB_SUM)"
  fi
  echo
  echo "Before the run: the base is an upstream commit (the machine fetches it"
  echo "by its hash from $UPSTREAM_URL)."
  if [ "$PR_HAS_REF" = 1 ]; then
    echo "Before the run: $PR_HEAD_REF at the head url points at exactly the head"
    echo "(the machine fetches the ref and stops if it is another commit)."
    echo "Check it on the laptop before starting the VM; this must print the head"
    echo "($PR_HEAD):"
    echo
    echo "git ls-remote $PR_HEAD_URL $PR_HEAD_REF"
  else
    echo "Before the run: the pull request's branch is pushed to the head url at"
    echo "exactly the head (the machine fetches the head by its hash)."
    echo "Check it on the laptop before starting the VM; this must list the branch"
    echo "at the head ($PR_HEAD):"
    echo
    echo "git ls-remote $PR_HEAD_URL"
  fi
  echo
  echo "After a new push, make a new bundle."
  echo "A second run under the same name needs results/scrape/$PR_NAME/ moved away"
  echo "before its import (the import refuses an existing destination)."
  echo "For the import, both commits stay in the fork clone ($AIBRIX_REPO here;"
  echo "the import's --aibrix, default ../aibrix)."
else
  echo "measurement: $M, payload: ${PAYLOAD:-none}"
fi
if [ "$M" = session ]; then
  echo "m2 encoding: ${ENCODING:-none}"
  echo
  echo "The session's steps, run one after another by one start on the VM"
  echo "(rough times on the n2-standard-8 machine):"
  echo "  setup: machine checks, packages, Go 1.22.6, AIBrix fetched once for all steps: about $SETUP_MIN min on a bare image"
  printf '%s' "$PLAN"
  echo "  whole session: about $(about5 "$WORK_MIN") min, plus the idle wait in each step (about $(about5 $((WORK_MIN + N * IDLE_LAST_MIN)))" \
    "min in all if each wait takes about $IDLE_LAST_MIN min as last time; at most about $(about5 $((WORK_MIN + N * IDLE_MAX_MIN))) min)"
  echo "A step that fails stops the steps after it: the archive then ends in"
  echo "-FAILED.tar.gz, and its STATUS names the failed step and the steps that did not run."
fi
if [ "$M" = m3 ]; then
  echo "verdict script: $VERDICT (sha256 recorded in BUNDLE)"
  echo "M3, into m3-$MAIN8 (rough times on the n2-standard-8 machine, as 5.18): about $SETUP_MIN min of setup, $M3_BUILD_MIN min of packages, checks, build and helper tests"
  echo "and $M3_MIN min of probes, windows and re-runs, including an idle wait of up to $IDLE_MAX_MIN min: about $((SETUP_MIN + M3_BUILD_MIN + M3_MIN)) min in all,"
  echo "at most about 1 h 50 (about 1 h 40 if the machine is idle at once)."
fi
cat << EOF

The VM exists as $INSTANCE in $ZONE. It is stopped between runs. On the
laptop, start it, then send and start the run:

gcloud compute instances start $INSTANCE --zone=$ZONE
gcloud compute scp $OUT $INSTANCE:~/ --zone=$ZONE
gcloud compute ssh $INSTANCE --zone=$ZONE --command='rm -rf $PREFIX && tar -xzf $(basename "$OUT") && bash $PREFIX/bench/vm/bootstrap.sh $M'

If the window closes, the run goes on. Its state, at any time:

gcloud compute ssh $INSTANCE --zone=$ZONE --command='bash $PREFIX/bench/vm/bootstrap.sh status'

When status says "finished ok" (or FAILED), it prints the archive's name:

gcloud compute scp $INSTANCE:/opt/scrape-bench/out/<name printed by status> runs/ --zone=$ZONE
uv run python -m harness.scrapeimport runs/<name>
EOF
if [ -n "$PR_NAME" ]; then
  echo
  echo "The import places the pull request's runs under results/scrape/$PR_NAME/."
fi
cat << EOF

Stop the VM when the download is done:

gcloud compute instances stop $INSTANCE --zone=$ZONE

After the last run (no further M1, M2, M3 or payload run), delete it:

gcloud compute instances delete $INSTANCE --zone=$ZONE
EOF
