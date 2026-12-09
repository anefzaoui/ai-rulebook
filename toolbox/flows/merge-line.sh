#!/bin/sh
# merge-line: merge a queue of reviewed pull requests one at a time, each through merge-pinned,
# with one machine-wide lock so two merge lines never run at once. A dry run unless --apply is first.
#
#   recipes/merge-line.sh QUEUE_FILE DONE_FILE STAMP_DIR            dry run of the first entry
#   recipes/merge-line.sh --apply QUEUE_FILE DONE_FILE STAMP_DIR    the whole queue
#
# QUEUE_FILE: "NUMBER SHA" per line, in merge order; append to it while the line runs.
# DONE_FILE: the entries handled so far (this recipe appends to it). STAMP_DIR/NUMBER.md: the stamps.
# Pieces: lock-take, queue-next, merge-pinned (recipe), lock-release. Walkthrough: recipes/merge-line.md
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
run_piece() { name=$1; shift; "$PYTHON" "$HERE/components/$name.py" "$@"; }

APPLY=""
if [ "${1:-}" = "--apply" ]; then APPLY="--apply"; shift; fi
if [ $# -ne 3 ]; then echo "usage: merge-line.sh [--apply] QUEUE_FILE DONE_FILE STAMP_DIR" >&2; exit 2; fi
QUEUE=$1 DONE=$2 STAMPS=$3

if [ -z "$APPLY" ]; then
    NEXT=$(run_piece queue-next "$QUEUE" --done "$DONE" --format text) || { echo "the queue is finished"; exit 0; }
    echo "Dry run of the first entry only ($NEXT); nothing is merged or marked done."
    # shellcheck disable=SC2086  # NEXT is "NUMBER SHA": two arguments on purpose
    "$HERE/recipes/merge-pinned.sh" $NEXT "$STAMPS/${NEXT%% *}.md"
    exit 0
fi

# One merge line per machine: wait up to an hour for another one to finish.
LOCK_ID=$(run_piece lock-take merge-line --wait 3600 --note "merge-line on $QUEUE" --format text --apply)
trap 'run_piece lock-release merge-line --id "$LOCK_ID" --apply' EXIT

while NEXT=$(run_piece queue-next "$QUEUE" --done "$DONE" --format text); do
    NUMBER=${NEXT%% *} SHA=${NEXT#* }
    echo "== #$NUMBER at $(echo "$SHA" | cut -c1-12)"
    if [ ! -f "$STAMPS/$NUMBER.md" ]; then
        echo "#$NUMBER has no stamp in $STAMPS: skipped"
    elif ! "$HERE/recipes/merge-pinned.sh" --apply "$NUMBER" "$SHA" "$STAMPS/$NUMBER.md"; then
        echo "#$NUMBER was not merged (see above); marked done so the line goes on. Look at it by hand."
    fi
    echo "$NEXT" >> "$DONE"
done
echo "the queue is finished"
