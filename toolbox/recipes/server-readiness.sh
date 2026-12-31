#!/bin/sh
# server-readiness: is a server ready? One page of read-backs from files collected on it: what it
# listens on, what starts at boot, the configuration its programs really use, its certificates, DNS.
#
#   recipes/server-readiness.sh FOLDER
#   MIN_DAYS=21 LOCAL_MX_NAMES=mail.example.org recipes/server-readiness.sh collected/
#
# FOLDER holds what you collected; each step runs only when its files are there:
#   inventory.jsonl + allow.txt    listen-audit: the sockets against the allow file
#   inventory.jsonl                boot-drift: what runs now against what starts at boot
#   NAME.txt + NAME.expect         config-expect (postconf.txt + postconf.expect)
#   NAME-LABEL.txt + NAME.expect   config-expect --label LABEL (sshd-deploy.txt + sshd.expect)
#   tls-*.txt                      tls-chain-check (MIN_DAYS, default 14; NOW: the time to count from)
#   dns.txt + dns.expect           dns-expect (with local-mail.txt, LOCAL_MX_NAMES is needed)
# BOOT_IGNORE: name globs boot-drift leaves out (space-separated). PYTHON: the Python to use.
# Exit codes: 0 every step clean; 1 a step found something; 2 bad command line; 4 bad input, no
# Python, a step that failed another way, or nothing to check. Pieces: listen-audit, boot-drift,
# config-expect, tls-chain-check, dns-expect. Read-only. Walkthrough: recipes/server-readiness.md
set -u  # lint: allow strict-mode every step runs and reports; the worst exit code is kept
HERE=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
# -u: unbuffered, so each piece's summary line (standard error) lands after its findings.
run_piece() { piece=$1; shift; "$PYTHON" -u "$HERE/components/$piece.py" "$@" 2>&1; }

case "${1:-}" in -h|--help) sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;; esac
if [ $# -ne 1 ]; then echo "usage: server-readiness.sh FOLDER" >&2; exit 2; fi
DIR=${1%/}
[ -d "$DIR" ] || { echo "server-readiness: $DIR is not a folder" >&2; exit 4; }
MIN_DAYS=${MIN_DAYS:-14}

if [ -z "$PYTHON" ] || ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo "server-readiness: no Python found (python3 or python on PATH, or PYTHON=/path/to/python3)" >&2
    exit 4
fi

WORST=0
STEPS=0
NL='
'
SUMMARY=""
# Keep the worst exit code: 4 (bad input) over 2 (usage), 2 over 1 (found), 1 over 0; and one
# summary line per step.
note() {
    # Any other non-zero code (127 no program, 126, 137 killed, 3) counts as bad input: 4.
    case "$1" in 0) ;; 2) [ "$WORST" -eq 4 ] || WORST=2 ;; 1) [ "$WORST" -ne 0 ] || WORST=1 ;; *) WORST=4 ;; esac
    case "$1" in 0) word="clean" ;; 1) word="FOUND" ;; *) word="ERROR (exit $1)" ;; esac
    STEPS=$((STEPS + 1))
    SUMMARY="$SUMMARY  $word  $2$NL"
}
skip() { SUMMARY="$SUMMARY  skipped  $1$NL"; }

echo "server readiness: $DIR"

if [ -r "$DIR/inventory.jsonl" ] && [ -r "$DIR/allow.txt" ]; then
    echo "== listen-audit: inventory.jsonl against allow.txt"
    code=0; run_piece listen-audit --allow "$DIR/allow.txt" --format text < "$DIR/inventory.jsonl" || code=$?
    note "$code" "listen-audit"
else
    skip "listen-audit (needs inventory.jsonl and allow.txt)"
fi

# boot-drift with --ignore GLOB for each word of BOOT_IGNORE (in a function, so "$@" is its own list;
# set -f while splitting, so a glob is never matched against the files in the current folder).
boot_step() {
    set --
    set -f
    for glob in ${BOOT_IGNORE:-}; do set -- "$@" --ignore "$glob"; done
    set +f
    echo "== boot-drift: inventory.jsonl"
    code=0; run_piece boot-drift --format text "$@" < "$DIR/inventory.jsonl" || code=$?
    note "$code" "boot-drift"
}
if [ -r "$DIR/inventory.jsonl" ]; then
    boot_step
else
    skip "boot-drift (needs inventory.jsonl)"
fi

# config-expect for each NAME.txt with NAME.expect (one without [sections]), or NAME-LABEL.txt with
# NAME.expect.
for file in "$DIR"/*.txt; do
    [ -e "$file" ] || continue
    base=${file##*/}
    name=${base%.txt}
    case "$name" in allow|dns|local-mail|tls-*) continue ;; esac
    prefix=${name%%-*}
    label=${name#*-}
    if [ -r "$DIR/$name.expect" ] && grep -q '^[[:space:]]*\[[^]]\{1,\}\][[:space:]]*$' "$DIR/$name.expect"; then
        # Sections need a label, and a plain NAME.txt names none.
        skip "$base (expect file has sections: name the file $name-LABEL.txt)"
    elif [ -r "$DIR/$name.expect" ]; then
        echo "== config-expect: $base against $name.expect"
        code=0; run_piece config-expect --expect "$DIR/$name.expect" --format text "$file" || code=$?
        note "$code" "config-expect $base"
    elif [ "$prefix" != "$name" ] && [ -r "$DIR/$prefix.expect" ]; then
        echo "== config-expect: $base against $prefix.expect [$label]"
        code=0; run_piece config-expect --expect "$DIR/$prefix.expect" --label "$label" --format text "$file" || code=$?
        note "$code" "config-expect $base"
    elif [ "$prefix" != "$name" ]; then
        skip "$base (no $name.expect or $prefix.expect)"
    else
        skip "$base (no $name.expect)"
    fi
done

# tls-chain-check on every tls-*.txt at once (in a function, so "$@" is its own list of files).
tls_step() {
    set --
    for file in "$DIR"/tls-*.txt; do [ -e "$file" ] && set -- "$@" "$file"; done
    if [ $# -eq 0 ]; then skip "tls-chain-check (no tls-*.txt)"; return; fi
    echo "== tls-chain-check: $# file(s), --min-days $MIN_DAYS"
    code=0
    if [ -n "${NOW:-}" ]; then
        run_piece tls-chain-check --min-days "$MIN_DAYS" --now "$NOW" --format text "$@" || code=$?
    else
        run_piece tls-chain-check --min-days "$MIN_DAYS" --format text "$@" || code=$?
    fi
    note "$code" "tls-chain-check"
}
tls_step

if [ -r "$DIR/dns.txt" ] && [ -r "$DIR/dns.expect" ]; then
    echo "== dns-expect: dns.txt against dns.expect"
    code=0
    if [ -r "$DIR/local-mail.txt" ]; then
        run_piece dns-expect --expect "$DIR/dns.expect" --local-mail "$DIR/local-mail.txt" \
            --local-mx-names "${LOCAL_MX_NAMES:-}" --format text "$DIR/dns.txt" || code=$?
    else
        run_piece dns-expect --expect "$DIR/dns.expect" --format text "$DIR/dns.txt" || code=$?
    fi
    note "$code" "dns-expect"
else
    skip "dns-expect (needs dns.txt and dns.expect)"
fi

echo "== summary"
printf '%s' "$SUMMARY"
if [ "$STEPS" -eq 0 ]; then
    echo "server-readiness: nothing to check in $DIR" >&2
    exit 4
fi
exit "$WORST"
