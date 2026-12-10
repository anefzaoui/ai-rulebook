#!/bin/sh
# checks-before-coding: the review checks a task will trigger, from the files it will touch, before
# anyone writes code: ready to paste into the brief as its {REVIEW_CHECKS}.
#
#   MAP=review-map.json recipes/checks-before-coding.sh src/update/ 'installer/**' docs/guide.md
#   MAP_FROM_BASE=tools/review-map.json BASE=origin/main recipes/checks-before-coding.sh 'src/net/*.rs'
#
# Each argument is a path or a glob. A glob or folder is expanded with `git ls-files` in the current
# checkout; a path that does not exist yet (a new file) is kept as it is. The checklist comes from
# the review file as the base branch has it (review-checks), never from a working copy.
# Pieces: git ls-files | review-checks --format text. Read-only. Walkthrough: recipes/checks-before-coding.md
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}

run_piece() { name=$1; shift; "$PYTHON" "$HERE/components/$name.py" "$@"; }

if [ $# -eq 0 ]; then
    echo "usage: checks-before-coding.sh PATH_OR_GLOB ... (with MAP=FILE or MAP_FROM_BASE=PATH)" >&2
    exit 2
fi
if [ -z "${MAP:-}" ] && [ -z "${MAP_FROM_BASE:-}" ]; then
    echo "checks-before-coding: set MAP=FILE or MAP_FROM_BASE=PATH (review-checks' path-to-section map)" >&2
    exit 2
fi

# One {"path": ...} record per file, the way pr-files writes them (backslashes and quotes escaped).
as_records() {
    for spec in "$@"; do
        listed=$(git ls-files -- ":(glob)$spec" 2>/dev/null || true)
        [ -z "$listed" ] && listed=$(git ls-files -- "$spec" 2>/dev/null || true)
        [ -z "$listed" ] && listed=$spec
        printf '%s\n' "$listed"
    done | sort -u | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/^/{"path": "/' -e 's/$/"}/'
}

as_records "$@" |
    run_piece review-checks --format text \
        ${MAP:+--config "$MAP"} ${MAP_FROM_BASE:+--config-from-base "$MAP_FROM_BASE"} \
        ${REVIEW:+--review "$REVIEW"} ${BASE:+--base "$BASE"} ${REPO:+--repo "$REPO"}
