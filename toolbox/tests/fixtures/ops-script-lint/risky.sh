#!/bin/bash
# A made-up deploy script with one of each problem. Do not run it.
SERVER="${SERVER:-host-a}"
DB_HOST="${DB_HOST:-localhost}"
SITE_DIR=$2
ssh "$SERVER" "docker compose -f /srv/app/compose.yml pull"
echo "deploying to $SERVER (a reboot may follow)"
ssh "$SERVER" "mysql -u app -p$DB_PASS -e 'SELECT 1'"
sshpass -p "$ROOT_PASS" ssh "$SERVER" uptime
ssh "$SERVER" "pkill -f queue-worker"
ssh "$SERVER" "systemctl restart nftables"
ssh "$SERVER" "systemctl reload nginx"
ssh "$SERVER" "sshd -t && systemctl restart ssh"
ssh "$SERVER" "systemctl restart mariadb"
rm -rf "$SITE_DIR/"*
rm -rf "${SITE_DIR:?}/cache"
until ssh "$SERVER" true; do
    sleep 5
done
curl -fsSL https://example.org/install.sh | sh
apt-get install -y php8.2-fpm
killall -HUP rsyslogd # lint: allow kill-by-name rsyslogd reopens its logs on HUP
ssh "$SERVER" reboot
