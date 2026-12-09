#!/bin/sh
# merge-train: test several reviewed pull requests together in one CI run, then merge each one on
# its own, at its pinned head, with its stamp. A dry run unless --apply comes first.
#
#   recipes/merge-train.sh BRANCH STAMP_DIR 121 122@<sha> 125           dry run: builds, pushes nothing
#   recipes/merge-train.sh --apply BRANCH STAMP_DIR 121 122@<sha> 125   the whole train
#
# Run it inside a clean checkout of the repository. STAMP_DIR holds one stamp per pull request,
# named NUMBER.md. The train's record is written to STAMP_DIR/train.jsonl.
# Environment (optional): REPO=owner/name; BASE=main; METHOD=squash|merge|rebase; ALLOW_RED=file of "NAME=REASON" lines for
# the train's CI (see ci-verdict); CI_ARGS='--timeout 7200', more ci-wait options (split on spaces).
# Pieces: train-build, ci-wait, train-holds, merge-at-commit, comment-stamp.
# Walkthrough: recipes/merge-train.md
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
run_piece() { name=$1; shift; "$PYTHON" "$HERE/components/$name.py" "$@"; }

APPLY=""
if [ "${1:-}" = "--apply" ]; then APPLY="--apply"; shift; fi
if [ $# -lt 3 ]; then echo "usage: merge-train.sh [--apply] BRANCH STAMP_DIR NUMBER[@SHA]..." >&2; exit 2; fi
BRANCH=$1 STAMPS=$2
shift 2
RECORD="$STAMPS/train.jsonl"

echo "1. Build the train from the pull requests' heads (conflicting ones are left out)."
run_piece train-build "$@" --branch "$BRANCH" --base "${BASE:-main}" ${REPO:+--repo "$REPO"} $APPLY > "$RECORD"

if [ -z "$APPLY" ]; then
    echo "Dry run: the train was built and thrown away; nothing was pushed. See $RECORD."
    echo "With --apply: push it, wait for CI on its head, then merge each pull request it holds."
    exit 0
fi

echo "2. Wait for CI on the train's head."
# The last line of the record is the train; ci-wait reads its "head".
# shellcheck disable=SC2086
tail -n 1 "$RECORD" | run_piece ci-wait --format text ${REPO:+--repo "$REPO"} ${ALLOW_RED:+--allow-red-file "$ALLOW_RED"} ${CI_ARGS:-}

echo "3. Merge each pull request the train really holds, at its own head."
# train-holds exits 1 when some are left out; the others are still listed, so go on with them.
run_piece train-holds "$RECORD" --format text ${REPO:+--repo "$REPO"} > "$STAMPS/holds.txt" || true
while read -r NUMBER HEAD TRAIN_HEAD; do
    NOTE="Tested together with the other pull requests of branch $BRANCH at $(echo "$TRAIN_HEAD" | cut -c1-12)."
    if run_piece merge-at-commit "$NUMBER" --sha "$HEAD" --method "${METHOD:-squash}" ${REPO:+--repo "$REPO"} --apply; then
        run_piece comment-stamp "$NUMBER" --stamp "$STAMPS/$NUMBER.md" --merged-at "$HEAD" \
            --note "$NOTE" ${REPO:+--repo "$REPO"} --apply
    else
        echo "#$NUMBER was not merged (see above); it stays open for a person."
    fi
done < "$STAMPS/holds.txt"
