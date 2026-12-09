#!/bin/sh
# dependency-bump-intake: for a bot's dependency pull request, everything that moved in its lock
# files (package, old -> new), the project's own platform check run on its head, and a changelog
# line ready to paste. Changes nothing but git's fetched refs; the check runs in a temporary
# worktree that is removed afterwards.
#
#   recipes/dependency-bump-intake.sh 123 check.json
#   recipes/dependency-bump-intake.sh 123 -                     no check, only the list and the line
#   REPO=owner/repo REMOTE=origin BASE=main recipes/dependency-bump-intake.sh 123 check.json
#
# check.json (keep it outside any branch): {"check": {"command": [...], "check_files": [...]}},
# for example an import-list check that the built program calls no system function the oldest
# supported system lacks. See check-in-tree: the base branch's copy of the check runs.
# Run it inside a checkout of the repository. Exits 1 if the check failed, 0 otherwise.
# Pieces: pr-head, lockfile-changes, check-in-tree. Walkthrough: recipes/dependency-bump-intake.md
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
run_piece() { name=$1; shift; "$PYTHON" "$HERE/components/$name.py" "$@"; }

if [ $# -ne 2 ]; then echo "usage: dependency-bump-intake.sh NUMBER CHECK_CONFIG|-" >&2; exit 2; fi
NUMBER=$1 CONFIG=$2 REMOTE=${REMOTE:-origin} BASE=${BASE:-main}

echo "== 1. the pull request"
run_piece pr-head "$NUMBER" --format text ${REPO:+--repo "$REPO"} || exit 4

# Its head and the base, as commits here. The lock files are compared from where the pull request
# left the base, so the base's own later bumps are not counted as this one's.
git fetch --quiet "$REMOTE" "refs/pull/$NUMBER/head" || exit 4
HEAD_SHA=$(git rev-parse FETCH_HEAD) || exit 4
git fetch --quiet "$REMOTE" "$BASE" || exit 4
BASE_SHA=$(git rev-parse "$REMOTE/$BASE") || exit 4
FROM=$(git merge-base "$BASE_SHA" "$HEAD_SHA") || exit 4

echo "== 2. what moved in the lock files ($(echo "$FROM" | cut -c1-12)..$(echo "$HEAD_SHA" | cut -c1-12))"
run_piece lockfile-changes "$FROM" "$HEAD_SHA" --format text || exit 4

status=0
if [ "$CONFIG" = "-" ]; then
    echo "== 3. the platform check: none given"
else
    echo "== 3. the platform check, on the head, with the base's copy of the check"
    run_piece check-in-tree "$HEAD_SHA" --base "$BASE_SHA" --config "$CONFIG" --format text
    case $? in 0) ;; 1) status=1 ;; *) exit 4 ;; esac
fi

echo "== 4. the changelog line"
run_piece lockfile-changes "$FROM" "$HEAD_SHA" --format changelog --number "$NUMBER" || exit 4
exit $status
