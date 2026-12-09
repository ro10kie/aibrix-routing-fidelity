#!/usr/bin/env bash
# M4 of docs/design.md, section 5.17: how much of a scrape changes between
# scrapes, from a capture made by bench/capture_metrics.py. Runs on the laptop:
# it compiles AIBrix's own code and prints names, hashes and byte counts, and
# nothing in it is timed.
#
# - Checks the capture's files against capture.json.
# - Exports COMMIT from the AIBrix checkout with `git archive`, so the checkout
#   is not touched, and copies the three Go test files of bench/scrapechange/
#   into it (pkg/cache and pkg/metrics, with a zz_rf_ prefix).
# - With go1.22.6 (the module's toolchain line):
#   - runs the synthetic tests of the line-to-family assignment;
#   - writes the metric names the worker asks for
#     ((*Store).getAllAvailableMetrics);
#   - runs the assignment on upstream's sample payload. At the default COMMIT
#     it stops unless 25 families are present and 35,751 bytes are kept (the
#     values found when the protocol was written); at another commit it records
#     them only;
#   - runs the assignment on every captured body of each phase, idle and load.
#     The family set is rawFamiliesToParse for those names, engine vLLM,
#     preferOmni true, as the worker calls it.
# - harness/scrapechange.py then checks the reports against the bodies, stores
#   them with their slots, and writes the table. It checks every file it
#   writes for local paths and this machine's user and host names first, and
#   writes nothing if it finds one (local_paths).
#
# Writes into OUT: meta.txt, families.json, family-lines-idle.jsonl.xz,
# family-lines-load.jsonl.xz and table.md. The table can be made again from
# these and the capture alone, without Go:
#   uv run python -m harness.scrapechange table <CAPTURE> <OUT> [--m1-run <M1_RUN>]
#
# Needs: uv, Go (it fetches go1.22.6 through the Go module proxy on first use),
# the AIBrix checkout with COMMIT, and a capture (its own go-ahead).
#
# Usage: bench/run-scrape-change.sh
# Env:   COMMIT  (20865462417ca930ba112fea19ce46ed590b743e; a full hash)
#        AIBRIX  (../aibrix)
#        CAPTURE (bench/testdata/vllm-0.34-cpu-metrics; relative to the repository)
#        OUT     (results/scrape/m4-<COMMIT[:8]>; relative, under results/, new or empty)
#        M1_RUN  (optional: M1's run on payload-load.txt at COMMIT, for example
#                 results/scrape/m1-20865462-payload-load; without it the table
#                 says the item 3 estimate waits for it)
#
# Exit status: 0 done; 1 another failure; 2 a precondition or input check failed.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
MAIN=20865462417ca930ba112fea19ce46ed590b743e
COMMIT="${COMMIT:-$MAIN}"
AIBRIX="${AIBRIX:-../aibrix}"
CAPTURE="${CAPTURE:-bench/testdata/vllm-0.34-cpu-metrics}"
OUT="${OUT:-results/scrape/m4-${COMMIT:0:8}}"
M1_RUN="${M1_RUN:-}"
TOOLCHAIN=go1.22.6
# Upstream's sample at MAIN: families present and bytes the filter keeps.
SAMPLE_PRESENT=25
SAMPLE_KEPT=35751

stop() { echo "$1" >&2; exit "${2:-2}"; }

# --- Guards: nothing is written before they pass ---------------------------------
case "$OUT" in
  results/*) ;;
  *) stop "OUT must be a relative path under results/: $OUT" ;;
esac
case "$OUT/$CAPTURE/$M1_RUN" in
  *..*) stop "OUT, CAPTURE and M1_RUN must not contain '..'" ;;
esac
case "$CAPTURE" in
  /*) stop "CAPTURE must be a relative path inside the repository" ;;
esac
if [ -e "$OUT" ] && [ -n "$(ls -A "$OUT")" ]; then
  stop "$OUT exists and is not empty; move it or set OUT"
fi
if [ -n "$M1_RUN" ]; then
  case "$M1_RUN" in /*) stop "M1_RUN must be a relative path inside the repository" ;; esac
  [ -d "$M1_RUN" ] || stop "$M1_RUN is not a directory"
fi
[ "$(git -C "$AIBRIX" rev-parse -q --verify "$COMMIT^{commit}" || true)" = "$COMMIT" ] \
  || stop "$AIBRIX lacks $COMMIT (a full hash is needed); fetch the commit into the fork first"
uv run python -m harness.scrapechange check-capture "$CAPTURE" || stop "the capture's files do not check out"

# --- The toolchain ------------------------------------------------------------------
export GOTOOLCHAIN=$TOOLCHAIN
unset GOFLAGS
# Upstream defaults are measured: no AIBRIX_* setting reaches the tests.
for v in $(env | sed -n 's/^\(AIBRIX_[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$v"; done
GOV="$(go version)"
case "$GOV" in
  *" $TOOLCHAIN "*) ;;
  *) stop "expected $TOOLCHAIN, got: $GOV" ;;
esac
# -trimpath keeps local paths out of the binaries. On macOS, go1.22.6's own
# linker writes no LC_UUID load command and dyld refuses such binaries, so
# Apple's linker is used (docs/design.md, section 5.15, amendment B1).
GOTEST=(go test -count=1 -trimpath)
if [ "$(uname -s)" = Darwin ]; then
  GOTEST+=(-ldflags=-linkmode=external)
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# --- The export, with the three test files ---------------------------------------------
mkdir "$TMP/src"
git -C "$AIBRIX" archive "$COMMIT" | tar -x -C "$TMP/src"
cp bench/scrapechange/names_test.go "$TMP/src/pkg/cache/zz_rf_names_test.go"
cp bench/scrapechange/familylines_test.go "$TMP/src/pkg/metrics/zz_rf_familylines_test.go"
cp bench/scrapechange/familylines_synthetic_test.go "$TMP/src/pkg/metrics/zz_rf_familylines_synthetic_test.go"

gotest() {  # $1: log name; the rest: go test arguments after the fixed flags.
  # Paths given to the tests through the environment are absolute: go test
  # runs each test in its package's directory.
  local log="$TMP/$1.log"
  shift
  if ! (cd "$TMP/src" && "${GOTEST[@]}" -v "$@") > "$log" 2>&1; then
    tail -n 30 "$log" >&2
    stop "go test failed ($log)" 1
  fi
}
passed() {  # $1: log name, $2: test name. A skipped test does not count.
  grep -q -- "^--- PASS: $2 " "$TMP/$1.log" || { tail -n 30 "$TMP/$1.log" >&2; stop "$2 did not pass" 1; }
}

echo "== synthetic tests of the assignment" >&2
gotest synthetic -run '^TestRFFamilyLines(Synthetic|OneBucketChanges)$' ./pkg/metrics/
passed synthetic TestRFFamilyLinesSynthetic
passed synthetic TestRFFamilyLinesOneBucketChanges

echo "== the metric names a worker scrape asks for" >&2
AIBRIX_RF_METRIC_NAMES_OUT="$TMP/names.json" gotest names -run '^TestRFPrintScrapeMetricNames$' ./pkg/cache/
passed names TestRFPrintScrapeMetricNames
[ -s "$TMP/names.json" ] || stop "names.json is empty" 1

family_lines() {  # $1: name; reads $TMP/$1.bin, writes $TMP/$1-lines.jsonl.
  AIBRIX_RF_METRIC_NAMES="$TMP/names.json" AIBRIX_RF_BODIES="$TMP/$1.bin" AIBRIX_RF_OUT="$TMP/$1-lines.jsonl" \
    gotest "$1" -run '^TestRFFamilyLines$' ./pkg/metrics/
  passed "$1" TestRFFamilyLines
}

echo "== upstream's sample" >&2
uv run python -m harness.scrapechange bodies --raw "$TMP/src/pkg/metrics/testdata/vllm_metrics.txt" "$TMP/sample.bin"
family_lines sample
if [ "$COMMIT" = "$MAIN" ]; then
  uv run python -m harness.scrapechange sample "$TMP/sample-lines.jsonl" --expect "$SAMPLE_PRESENT" "$SAMPLE_KEPT"
else
  uv run python -m harness.scrapechange sample "$TMP/sample-lines.jsonl"
fi

for phase in idle load; do
  echo "== $phase phase" >&2
  uv run python -m harness.scrapechange bodies "$CAPTURE/$phase.jsonl.xz" "$TMP/$phase.bin"
  family_lines "$phase"
done

HARNESS="$(git rev-parse HEAD)$([ -z "$(git status --porcelain -- bench harness)" ] || echo ' (with uncommitted or untracked changes in bench/ or harness/)')"
uv run python -m harness.scrapechange store "$TMP" "$OUT" --capture "$CAPTURE" --commit "$COMMIT" \
  --go "$GOV; ${GOTEST[*]}" --harness "$HARNESS"
if [ -n "$M1_RUN" ]; then
  uv run python -m harness.scrapechange table "$CAPTURE" "$OUT" --m1-run "$M1_RUN"
else
  uv run python -m harness.scrapechange table "$CAPTURE" "$OUT"
fi
echo "done: $(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$OUT/meta.txt"
echo "wrote $OUT" >&2
