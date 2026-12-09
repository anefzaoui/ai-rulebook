#!/bin/sh
# pre-push: before a push, scan what the branch adds for secrets, private words and invisible
# characters. Read-only; exits 1 if anything is found.
#
#   recipes/pre-push.sh                                  the lines origin/main...HEAD adds
#   recipes/pre-push.sh origin/develop...HEAD
#   WORDS=~/private-words.txt recipes/pre-push.sh        your private words list too
#
# As a git hook: put "exec /path/to/toolbox/recipes/pre-push.sh" in .git/hooks/pre-push.
# Pieces: scan-for-secrets, scan-control-chars. Walkthrough: recipes/pre-push.md
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
run_piece() { name=$1; shift; "$PYTHON" "$HERE/components/$name.py" "$@"; }

# git passes the hook "remote name" and "URL" as arguments; only a range (with "..") is ours.
RANGE=origin/main...HEAD
case "${1:-}" in *..*) RANGE=$1 ;; esac

status=0
run_piece scan-for-secrets --diff "$RANGE" --format text ${WORDS:+--words "$WORDS"} || status=1
run_piece scan-control-chars --diff "$RANGE" --format text || status=1
if [ $status -ne 0 ]; then echo "pre-push: something was found in $RANGE; nothing was pushed by this check." >&2; fi
exit $status
