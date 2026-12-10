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
# Env:   OUT (runs/rf-scrape-bundle.tar.gz, or runs/rf-scrape-bundle-session.tar.gz
#        for a session; runs/ is git-ignored)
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
MAIN8=20865462     # main, as the run directories name it
DEFAULT_STEPS="m1-payload m2-sample m2-payload"

usage() {
  echo "usage: bench/make-scrape-bundle.sh m1|m2 [payload path]" >&2
  echo "       bench/make-scrape-bundle.sh m3" >&2
  echo "       bench/make-scrape-bundle.sh session <payload path> [--m2-encoding plain] [--steps \"$DEFAULT_STEPS\"]" >&2
  exit 2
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
if [ "$M" = m3 ]; then
  BUNDLE="${BUNDLE}verdict script: $VERDICT $(git cat-file blob "HEAD:$VERDICT" | sha256_stdin)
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
echo "measurement: $M, payload: ${PAYLOAD:-none}"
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

Stop the VM when the download is done:

gcloud compute instances stop $INSTANCE --zone=$ZONE

After the last run (no further M1, M2, M3 or payload run), delete it:

gcloud compute instances delete $INSTANCE --zone=$ZONE
EOF
