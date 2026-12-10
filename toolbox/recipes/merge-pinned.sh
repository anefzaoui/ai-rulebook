#!/bin/sh
# merge-pinned: merge one pull request at the commit that was reviewed, only after CI is green on
# that commit, and post its "Verified: / Not verified:" stamp. A dry run unless --apply comes first.
#
#   recipes/merge-pinned.sh 123 <full sha> stamp-123.md            dry run: every check, no merge
#   recipes/merge-pinned.sh --apply 123 <full sha> stamp-123.md     merge and post the stamp
#
# Environment (optional): REPO=owner/name; METHOD=squash|merge|rebase;
# ALLOW_RED=file of "NAME=REASON" lines (failures allowed, with their reasons; see ci-verdict);
# CI_ARGS='--expect CI --timeout 3600', more ci-wait options (split on spaces);
# APPROVE=1: with --apply, approve the runs of exactly that commit that wait for approval, at every
# look of the CI wait (runs made by a push just before only appear then). Never in a dry run.
# Pieces: heads-moved, ci-wait, comment-stamp, merge-at-commit. Walkthrough: recipes/merge-pinned.md
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
run_piece() { name=$1; shift; "$PYTHON" "$HERE/components/$name.py" "$@"; }

APPLY=""
if [ "${1:-}" = "--apply" ]; then APPLY="--apply"; shift; fi
if [ $# -ne 3 ]; then echo "usage: merge-pinned.sh [--apply] NUMBER SHA STAMP_FILE" >&2; exit 2; fi
NUMBER=$1 SHA=$2 STAMP=$3

echo "1. Is #$NUMBER still at the reviewed commit?"
echo "$NUMBER $SHA" | run_piece heads-moved --format text ${REPO:+--repo "$REPO"}

echo "2. Is the stamp ready to post? (checked before merging, so a bad stamp stops everything)"
run_piece comment-stamp "$NUMBER" --stamp "$STAMP" ${REPO:+--repo "$REPO"} > /dev/null

echo "3. Is CI green on that commit? (waits while it runs)"
# shellcheck disable=SC2086  # CI_ARGS is split into separate options on purpose
run_piece ci-wait "$SHA" --format text ${REPO:+--repo "$REPO"} ${ALLOW_RED:+--allow-red-file "$ALLOW_RED"} \
    ${APPLY:+${APPROVE:+--approve}} ${CI_ARGS:-}

echo "4. Merge at that commit."
run_piece merge-at-commit "$NUMBER" --sha "$SHA" --method "${METHOD:-squash}" ${REPO:+--repo "$REPO"} $APPLY

echo "5. Post the stamp."
run_piece comment-stamp "$NUMBER" --stamp "$STAMP" --merged-at "$SHA" ${REPO:+--repo "$REPO"} $APPLY
