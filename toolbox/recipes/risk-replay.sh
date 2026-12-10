#!/bin/sh
# risk-replay: run the risk tiers over the pull requests merged lately and print the split: how many
# would have been high, low or undecided, each high one with its reasons, and, from the outcome
# log, how many bad outcomes (reverts, follow-up fixes, bugs, main red) fell in each tier.
#
#   CONFIG=risk.json LOG=outcomes.jsonl recipes/risk-replay.sh
#   CONFIG=risk.json recipes/risk-replay.sh --since 2026-11-10      (no log yet: outcome-log first)
#   CONFIG=risk.json LOG=outcomes.jsonl LAST=50 recipes/risk-replay.sh
#
# Each pull request is judged on its merge commit's diff in this checkout (fetch the main branch
# first): no GitHub call per pull request. LAST=N keeps the newest N records of the log.
# Pieces: outcome-log (or the log file) | risk-tier --records --format summary. Read-only.
# Walkthrough: recipes/risk-replay.md
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}

run_piece() { name=$1; shift; "$PYTHON" "$HERE/components/$name.py" "$@"; }

if [ -z "${CONFIG:-}" ]; then
    echo "risk-replay: set CONFIG=risk.json (risk-tier's config)" >&2
    exit 2
fi

records() {
    if [ -n "${LOG:-}" ]; then
        if [ -n "${LAST:-}" ]; then tail -n "$LAST" "$LOG"; else cat "$LOG"; fi
    else
        run_piece outcome-log "$@" ${REPO:+--repo "$REPO"}
    fi
}

# risk-tier exits 1 when a change is high and 3 when one is undecided: that is the answer, not a failure.
records "$@" | run_piece risk-tier --records --config "$CONFIG" --format summary ||
    { code=$?; [ "$code" -eq 1 ] || [ "$code" -eq 3 ]; }
