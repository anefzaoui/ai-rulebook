#!/bin/sh
# ci-triage: why is CI red on this commit? The verdict, then each failed job's error lines, then a
# first sort into infrastructure and real failures. Read-only.
#
#   recipes/ci-triage.sh <sha>
#   REPO=owner/repo recipes/ci-triage.sh <sha>
#
# Pieces: ci-runs-for-commit, ci-verdict, ci-failed-jobs, ci-log-errors, ci-is-infra.
# Walkthrough: recipes/ci-triage.md
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
run_piece() { name=$1; shift; "$PYTHON" "$HERE/components/$name.py" "$@"; }

if [ $# -ne 1 ]; then echo "usage: ci-triage.sh SHA" >&2; exit 2; fi
RUNS=$(run_piece ci-runs-for-commit "$1" ${REPO:+--repo "$REPO"}) || exit 4

echo "== verdict"
echo "$RUNS" | run_piece ci-verdict --format text ${REPO:+--repo "$REPO"}

echo "== each failed job: infrastructure or real?, with its error lines"
echo "$RUNS" | run_piece ci-failed-jobs ${REPO:+--repo "$REPO"} |
    run_piece ci-log-errors ${REPO:+--repo "$REPO"} |
    run_piece ci-is-infra --format text
