#!/usr/bin/env bash
# Run the engine-restart reproduction test against an AIBrix checkout, inside
# Docker (the test needs libzmq). Exits non-zero while the defect is present.
# TEST_RUN, a `go test -run` pattern, runs other tests of pkg/kvevent instead;
# TEST_RUN=. runs the whole package.
#
# Usage: [TEST_RUN=<pattern>] repro/engine-restart-window/run-unit-test.sh [path-to-aibrix]   (default ../aibrix)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AIBRIX_DIR="${1:-$HERE/../../../aibrix}"
echo "AIBrix checkout: $AIBRIX_DIR at $(git -C "$AIBRIX_DIR" rev-parse --short=12 HEAD)"
LOG="$(mktemp)"
trap 'rm -f "$LOG"' EXIT
set +e
DOCKER_BUILDKIT=1 docker build --progress=plain --build-arg "RUN_ID=$(date +%s)" \
  --build-arg "TEST_RUN=${TEST_RUN:-TestReproEngineRestartInPlacePurgesPrefixes}" \
  -f "$HERE/go-test.Dockerfile" --build-context "repro=$HERE" "$AIBRIX_DIR" >"$LOG" 2>&1
status=$?
set -e
# Show the go test output, or the tail of the build log if the build failed before it.
if grep -q "=== RUN" "$LOG"; then
  grep -E -- "=== RUN|--- (PASS|FAIL)|_test\.go:[0-9]+:|^#[0-9]+ [0-9.]+ (ok|FAIL|PASS)" "$LOG" | sed -E 's/^#[0-9]+ [0-9.]+ //' | sed -E 's/^ +//'
  # grep -c exits 1 when it counts nothing; that must not end the script here.
  echo "go module downloads: $(grep -c "go: downloading" "$LOG" || true)"
else
  tail -40 "$LOG"
fi
echo "exit status: $status"
exit "$status"
