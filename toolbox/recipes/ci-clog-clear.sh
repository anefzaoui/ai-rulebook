#!/bin/sh
# ci-clog-clear: how clogged are the runners, and by what? Counts the unfinished runs (queued,
# running, waiting), lists the runs nobody needs any more (of merged or closed pull requests, of
# replaced heads), and cancels those. A dry run unless --apply comes first.
#
#   recipes/ci-clog-clear.sh                          the counts, and what it would cancel
#   recipes/ci-clog-clear.sh --apply                  cancel them, then count again
#   recipes/ci-clog-clear.sh --keep merge-train       never touch that branch's runs either
#   DEFAULT_BRANCH=trunk recipes/ci-clog-clear.sh     the main branch's name (default main)
#
# Never cancelled: runs of open pull requests' current heads, and every run a pull request did not
# start (pushes, schedules, manual starts: the main branch's own runs); ci-stale-runs never picks
# them. The main branch's name is passed as --keep as well, so no run on a branch of that name is
# ever picked, even one from a fork.
# Environment (optional): REPO=owner/name, DEFAULT_BRANCH=main.
# Pieces: ci-queue, then the cancel-stale recipe (ci-queue | ci-stale-runs | ci-cancel).
# Walkthrough: recipes/ci-clog-clear.md
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
run_piece() { name=$1; shift; "$PYTHON" "$HERE/components/$name.py" "$@"; }

APPLY=""
if [ "${1:-}" = "--apply" ]; then APPLY="--apply"; shift; fi

echo "== 1. the queue: unfinished runs, by status and by branch"
run_piece ci-queue --format text ${REPO:+--repo "$REPO"}

echo "== 2. runs nobody needs (merged or closed pull requests, replaced heads)"
sh "$HERE/recipes/cancel-stale.sh" $APPLY --keep "${DEFAULT_BRANCH:-main}" "$@"

if [ -n "$APPLY" ]; then
    echo "== 3. the queue after cancelling"
    run_piece ci-queue --format text ${REPO:+--repo "$REPO"}
fi
