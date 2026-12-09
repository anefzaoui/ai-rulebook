#!/bin/sh
# cancel-stale: cancel the CI runs nobody needs any more (replaced commits, merged or closed pull
# requests), to free the runners. A dry run unless --apply comes first.
#
#   recipes/cancel-stale.sh                         dry run: lists what it would cancel
#   recipes/cancel-stale.sh --keep merge-train      never touch that branch's runs
#   recipes/cancel-stale.sh --apply                 cancel them
#
# Environment (optional): REPO=owner/name.
# Pieces: ci-queue | ci-stale-runs | ci-cancel. Walkthrough: recipes/cancel-stale.md
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
run_piece() { name=$1; shift; "$PYTHON" "$HERE/components/$name.py" "$@"; }

APPLY=""
if [ "${1:-}" = "--apply" ]; then APPLY="--apply"; shift; fi

# Any other arguments (--keep BRANCH ...) go to ci-stale-runs.
run_piece ci-queue ${REPO:+--repo "$REPO"} |
    run_piece ci-stale-runs "$@" ${REPO:+--repo "$REPO"} |
    run_piece ci-cancel ${REPO:+--repo "$REPO"} $APPLY
