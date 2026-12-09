#!/bin/sh
# fix-and-merge: a maintainer's fixes onto a contributor's pull request, then into the merge line.
# Pushes the fix commits onto the contributor's branch (only when they allow maintainers to edit
# it; never forced), posts a comment saying what changed and why, and queues the pull request at
# its new head for the merge-line flow. A dry run unless --apply comes first.
#
#   recipes/fix-and-merge.sh 123 ../pr-123 changes-123.md queue.txt            dry run
#   recipes/fix-and-merge.sh --apply 123 ../pr-123 changes-123.md queue.txt
#
# WORKTREE: a checkout of the pull request's head with your fix commits on top.
# CHANGES_FILE: the comment, what you changed and why (Markdown).
# QUEUE_FILE: the merge line's queue ("NUMBER SHA" lines); the flow merges once CI is green on SHA.
# Environment (optional): REPO=owner/name; PUSH_URL=where to push (see pr-push-fixes).
# Pieces: comment-post, pr-push-fixes. Walkthrough: recipes/fix-and-merge.md
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
run_piece() { name=$1; shift; "$PYTHON" "$HERE/components/$name.py" "$@"; }

APPLY=""
if [ "${1:-}" = "--apply" ]; then APPLY="--apply"; shift; fi
if [ $# -ne 4 ]; then echo "usage: fix-and-merge.sh [--apply] NUMBER WORKTREE CHANGES_FILE QUEUE_FILE" >&2; exit 2; fi
NUMBER=$1 WORKTREE=$2 CHANGES=$3 QUEUE=$4

echo "1. Is the comment ready to post? (checked before pushing, so a bad comment stops everything)"
run_piece comment-post "$NUMBER" --body "$CHANGES" ${REPO:+--repo "$REPO"} > /dev/null ||
    { run_piece comment-post "$NUMBER" --body "$CHANGES" ${REPO:+--repo "$REPO"}; exit 1; }

echo "2. Push the fixes onto the contributor's branch (only if they allow edits; never forced)."
run_piece pr-push-fixes "$NUMBER" --worktree "$WORKTREE" --format text ${REPO:+--repo "$REPO"} ${PUSH_URL:+--push-url "$PUSH_URL"} $APPLY
HEAD_SHA=$(git -C "$WORKTREE" rev-parse HEAD)

echo "3. Post the comment."
run_piece comment-post "$NUMBER" --body "$CHANGES" ${REPO:+--repo "$REPO"} $APPLY \
    --note "Pushed onto this branch by a maintainer; the head is now $HEAD_SHA."

echo "4. Queue it for the merge line at the new head."
LINE="$NUMBER $HEAD_SHA"
if [ -f "$QUEUE" ] && grep -qx "$LINE" "$QUEUE"; then
    echo "already queued: $LINE"
elif [ -n "$APPLY" ]; then
    echo "$LINE" >> "$QUEUE"
    echo "queued in $QUEUE: $LINE"
else
    echo "would append to $QUEUE: $LINE (add --apply)"
fi
echo "The merge line merges it once CI is green on $HEAD_SHA, with its stamp (STAMPS/$NUMBER.md)."
