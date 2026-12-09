#!/bin/sh
# pr-shape: size a change by kind of file, before anyone reads it.
#
#   recipes/pr-shape.sh 123                      a pull request of the current folder's repository
#   recipes/pr-shape.sh --git origin/main...HEAD a git range
#   REPO=owner/repo KINDS=kinds.json recipes/pr-shape.sh 123
#
# Files marked linguist-generated or linguist-vendored in ./.gitattributes count as such.
# Pieces: pr-files | files-by-kind. Read-only. Walkthrough: recipes/pr-shape.md
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}

# Run one piece of the toolbox by name, with the rest of the arguments.
run_piece() { name=$1; shift; "$PYTHON" "$HERE/components/$name.py" "$@"; }

run_piece pr-files "$@" ${REPO:+--repo "$REPO"} |
    run_piece files-by-kind --format text --repo-root . ${KINDS:+--config "$KINDS"}
