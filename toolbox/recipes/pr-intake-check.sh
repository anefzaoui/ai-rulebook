#!/bin/sh
# pr-intake-check: before a pull request goes to review or to the merge line, the four mechanical
# facts about it, in one go. Read-only: the CI approval step is a dry run.
#
#   recipes/pr-intake-check.sh 123 <full sha>          the commit you reviewed (or are about to)
#   REPO=owner/repo recipes/pr-intake-check.sh 123 <full sha>
#
# 1. its shape (pr-shape: how much is code to read), 2. is it still at that commit (heads-moved),
# 3. which CI runs wait for approval on exactly that commit (ci-approve-for-commit, dry run),
# 4. the CI verdict on that commit (ci-runs-for-commit | ci-verdict).
# Exits 1 if the head moved or CI is red, 3 if CI is still pending, 0 when all is clear.
# Pieces: pr-files, files-by-kind, heads-moved, ci-approve-for-commit, ci-runs-for-commit, ci-verdict.
# Walkthrough: recipes/pr-intake-check.md
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
run_piece() { name=$1; shift; "$PYTHON" "$HERE/components/$name.py" "$@"; }

if [ $# -ne 2 ]; then echo "usage: pr-intake-check.sh NUMBER SHA" >&2; exit 2; fi
NUMBER=$1 SHA=$2
status=0

echo "== 1. shape"
sh "$HERE/recipes/pr-shape.sh" "$NUMBER" || exit 4

echo "== 2. still at $(echo "$SHA" | cut -c1-12)?"
echo "$NUMBER $SHA" | run_piece heads-moved --format text ${REPO:+--repo "$REPO"} || status=1

echo "== 3. CI runs waiting for approval on that commit (dry run: nothing is approved)"
run_piece ci-approve-for-commit "$SHA" ${REPO:+--repo "$REPO"} || exit 4

echo "== 4. CI verdict on that commit"
RUNS=$(run_piece ci-runs-for-commit "$SHA" ${REPO:+--repo "$REPO"}) || exit 4
echo "$RUNS" | run_piece ci-verdict --format text ${REPO:+--repo "$REPO"}
verdict=$?
case $verdict in 2|4) exit 4 ;; esac
if [ $verdict -eq 1 ]; then status=1; elif [ $verdict -eq 3 ] && [ $status -eq 0 ]; then status=3; fi
exit $status
