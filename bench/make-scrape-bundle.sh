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
#   - the payload, if one is given (a tracked file, for example M4's capture).
# - Adds two generated files:
#   - BUNDLE: the repository commit, the measurement and the payload;
#   - SHA256SUMS: the checksum of each file as committed, which the machine
#     checks before it runs anything and the import checks against git.
# - Checks the archive: exactly the expected members, and none of the
#   laptop's personal values ($HOME, the git e-mail, the user name, the short
#   host name) in any file.
# - Prints the commands the owner types (this script runs none of them).
#
# Usage: bench/make-scrape-bundle.sh m1|m2 [payload path]
# Env:   OUT (runs/rf-scrape-bundle.tar.gz; runs/ is git-ignored)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
OUT="${OUT:-runs/rf-scrape-bundle.tar.gz}"
PREFIX=rf-scrape-bundle
# The rented VM, as created by the owner. Only used in the printed commands.
INSTANCE=scrape-bench
ZONE=us-central1-a

usage() {
  echo "usage: bench/make-scrape-bundle.sh m1|m2 [payload path]" >&2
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

[ "$#" -ge 1 ] && [ "$#" -le 2 ] || usage
M="$1"
PAYLOAD="${2:-}"

FILES=(bench/vm/bootstrap.sh bench/vm/common.sh)
case "$M" in
  m1) FILES+=(bench/run-scrape-bench.sh) ;;
  m2) FILES+=(bench/scrape/run-scrape-loop.sh bench/scrape/loop_test.go
    bench/scrape/fakeengine/main.go bench/scrape/fakeengine/main_test.go) ;;
  *) usage ;;
esac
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

After the last run (no further M1, M2 or payload run), delete it:

gcloud compute instances delete $INSTANCE --zone=$ZONE
EOF
