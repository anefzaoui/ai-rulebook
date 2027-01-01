#!/bin/sh
# A made-up script that keeps every rule.
set -eu

SERVER="${1:?which server? (host-a or host-b)}"
attempts=0
until ssh "$SERVER" true; do
    attempts=$((attempts + 1))
    [ "$attempts" -lt 30 ] || { echo "no answer from $SERVER" >&2; exit 1; }
    sleep 2
done
ssh "$SERVER" 'nginx -t && systemctl reload nginx'
ssh "$SERVER" 'systemctl restart nftables && systemctl restart docker fail2ban'
ssh "$SERVER" 'mysql --defaults-extra-file=/root/.my.cnf -e "SELECT 1"' < /dev/null
ssh "$SERVER" bash -s <<'REMOTE'
set -eu
cd "${SITE_DIR:?}"
REMOTE
cat > /tmp/notes.txt <<NOTES
reboot is never done by this script; pkill -f neither.
NOTES
echo "done: no reboot, no pkill"
