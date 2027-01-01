#!/bin/sh
# migration-parity: has the new server everything the old one had, and will each start what it
# should at its next boot? Compares two host-inventory files, then checks both for boot drift.
#
#   recipes/migration-parity.sh old.jsonl new.jsonl
#   recipes/migration-parity.sh old.jsonl new.jsonl --rule bytes=within:2% --ignore '*.log'
#   BOOT_IGNORE='e2scrub_reap.service apt-*' recipes/migration-parity.sh old.jsonl new.jsonl
#
# Arguments after the two files go to parity-diff. BOOT_IGNORE: name globs boot-drift leaves out
# (space-separated). Boot drift is checked on the old server (a service that moved away but still
# starts there at boot) and on the new one (an app that runs but would not come back).
# Exit codes: 0 equal and no drift; 1 a difference or a drift; 2 bad command line; 4 bad input.
# Pieces: parity-diff, boot-drift. Read-only. Walkthrough: recipes/migration-parity.md
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
run_piece() { name=$1; shift; "$PYTHON" "$HERE/components/$name.py" "$@"; }

case "${1:-}" in -h|--help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;; esac
if [ $# -lt 2 ]; then echo "usage: migration-parity.sh OLD NEW [parity-diff options]" >&2; exit 2; fi
OLD=$1 NEW=$2
shift 2
for file in "$OLD" "$NEW"; do
    [ -r "$file" ] || { echo "migration-parity: cannot read $file" >&2; exit 4; }
done

# The boot-drift options, built once: --ignore GLOB for each word of BOOT_IGNORE (no globbing here).
set -f
IGNORES=""
for glob in ${BOOT_IGNORE:-}; do IGNORES="$IGNORES --ignore $glob"; done

WORST=0
# Keep the worst exit code: 4 (bad input) and 2 (usage) over 1 (found), 1 over 0.
note() { case "$1" in 4) WORST=4 ;; 2) [ "$WORST" -eq 4 ] || WORST=2 ;; 1) [ "$WORST" -ne 0 ] || WORST=1 ;; esac; }

echo "== parity: $OLD against $NEW"
code=0; run_piece parity-diff "$OLD" "$NEW" --format text "$@" || code=$?
note "$code"

echo "== boot drift on the old server ($OLD)"
# shellcheck disable=SC2086  # IGNORES is meant to split into words
code=0; run_piece boot-drift --format text $IGNORES < "$OLD" || code=$?
note "$code"

echo "== boot drift on the new server ($NEW)"
# shellcheck disable=SC2086
code=0; run_piece boot-drift --format text $IGNORES < "$NEW" || code=$?
note "$code"

exit "$WORST"
