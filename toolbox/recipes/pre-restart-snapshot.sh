#!/bin/sh
# pre-restart-snapshot: before a restart or a reboot, a dated snapshot of what runs on a server and
# what will come back: the load per user and program, the long runners (old shells and loops, tmux
# sessions, transient timers) and boot drift, from files collected there beforehand.
#
#   recipes/pre-restart-snapshot.sh snap/
#   recipes/pre-restart-snapshot.sh snap/ --out snap/snapshot.txt            dry run: prints, writes nothing
#   recipes/pre-restart-snapshot.sh snap/ --out snap/snapshot.txt --apply    also writes the file (never over one)
#   TAKEN=2026-12-31T09:00+00:00 OLDER=12h TOP=5 recipes/pre-restart-snapshot.sh snap/
#
# The folder: ps.txt (needed: ps -eo user:32,pid,pcpu,rss,etimes,comm --no-headers); tmux.txt,
# timers.txt and inventory.jsonl (host-inventory --only units,pm2,containers), each used when there.
# Settings: TOP (default 10), OLDER (default 24h), NAMES (long-runners --names), BOOT_IGNORE
# (space-separated globs), TAKEN (when the files were taken; default now), PYTHON.
# Exit codes: 0 no long runner and no drift; 1 a long runner or a drift (or --out names a file that
# exists: refused); 2 bad command line; 4 bad input, no Python, or a step that failed another way.
# Pieces: load-by-owner, long-runners, boot-drift. Read-only; --apply writes the --out file only.
# Walkthrough: recipes/pre-restart-snapshot.md
set -u  # lint: allow strict-mode every step runs and reports; the worst exit code is kept
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
run_piece() { name=$1; shift; "$PYTHON" "$HERE/components/$name.py" "$@"; }
usage() { echo "usage: pre-restart-snapshot.sh DIR [--out FILE [--apply]]" >&2; exit 2; }

case "${1:-}" in -h|--help) sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;; ""|-*) usage ;; esac
DIR=$1
shift
OUT=""
APPLY=0
while [ $# -gt 0 ]; do
    case "$1" in
        --out) [ $# -ge 2 ] || usage; OUT=$2; shift 2 ;;
        --apply) APPLY=1; shift ;;
        *) echo "pre-restart-snapshot: unknown option $1" >&2; usage ;;
    esac
done
[ "$APPLY" -eq 0 ] || [ -n "$OUT" ] || { echo "pre-restart-snapshot: --apply writes the --out file; name one" >&2; exit 2; }
if [ -z "$PYTHON" ] || ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo "pre-restart-snapshot: no Python found (python3 or python on PATH, or PYTHON=/path/to/python3)" >&2
    exit 4
fi
[ -r "$DIR/ps.txt" ] || { echo "pre-restart-snapshot: cannot read $DIR/ps.txt (ps -eo user:32,pid,pcpu,rss,etimes,comm --no-headers)" >&2; exit 4; }
if [ -n "$OUT" ] && [ -e "$OUT" ]; then
    echo "pre-restart-snapshot: refused: $OUT exists (a snapshot is never written over)" >&2
    exit 1
fi
TOP=${TOP:-10}
OLDER=${OLDER:-24h}


WORST=0
# Keep the worst exit code: 4 (bad input) over 2 (usage), 2 over 1 (found), 1 over 0. Any other
# non-zero code (127 no program, 126, 137 killed, 3) counts as bad input: 4.
note() { case "$1" in 0) ;; 2) [ "$WORST" -eq 4 ] || WORST=2 ;; 1) [ "$WORST" -ne 0 ] || WORST=1 ;; *) WORST=4 ;; esac; }

boot_drift() {
    # --ignore GLOB for each word of BOOT_IGNORE; set -f while splitting, so a glob is never matched
    # against the files in the current folder.
    set --
    set -f
    for glob in ${BOOT_IGNORE:-}; do set -- "$@" --ignore "$glob"; done
    set +f
    code=0; run_piece boot-drift --format text "$@" < "$DIR/inventory.jsonl" 2>&1 || code=$?
    note "$code"
}

long_runners() {
    # Optional files and settings become options only when present (set -- keeps each one a word).
    set -- --ps "$DIR/ps.txt" --older "$OLDER" --format text
    if [ -r "$DIR/tmux.txt" ]; then set -- "$@" --tmux "$DIR/tmux.txt"; fi
    if [ -r "$DIR/timers.txt" ]; then set -- "$@" --timers "$DIR/timers.txt"; fi
    if [ -n "${NAMES:-}" ]; then set -- "$@" --names "$NAMES"; fi
    if [ -n "${TAKEN:-}" ]; then set -- "$@" --now "$TAKEN"; fi
    code=0; run_piece long-runners "$@" 2>&1 || code=$?
    note "$code"
}

snapshot() {
    echo "== pre-restart snapshot of $DIR, made $(date -u '+%Y-%m-%dT%H:%M:%SZ')${TAKEN:+, files taken $TAKEN}"
    echo "== load per user and program (load-by-owner)"
    code=0; run_piece load-by-owner --ps "$DIR/ps.txt" --top "$TOP" --format text 2>&1 || code=$?
    note "$code"
    echo "== long runners (long-runners)"
    long_runners
    echo "== what comes back at boot (boot-drift)"
    if [ -r "$DIR/inventory.jsonl" ]; then
        boot_drift
    else
        echo "not checked: no inventory.jsonl (host-inventory --only units,pm2,containers)"
    fi
    echo "== before the restart"
    echo "Whatever runs above that no service, pm2 app or container starts (a render in a tmux session,"
    echo "a loop in a shell) is cut off by a reboot and stays down. Name each one and ask whose it is."
}

if [ "$APPLY" -eq 1 ]; then
    set -C  # never write over a file, also one that appeared since the check above
    snapshot > "$OUT" || { echo "pre-restart-snapshot: cannot write $OUT" >&2; exit 4; }
    cat "$OUT"
    echo "pre-restart-snapshot: written to $OUT" >&2
else
    snapshot
    if [ -n "$OUT" ]; then echo "pre-restart-snapshot: dry run: would write $OUT (add --apply)" >&2; fi
fi
exit "$WORST"
