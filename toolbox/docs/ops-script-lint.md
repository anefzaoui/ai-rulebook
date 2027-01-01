<sub>[Toolbox](../README.md) › Servers</sub>

# ops-script-lint

**A narrow lint for shell scripts that change servers: the patterns that broke real ones, each with
a rule id and a reason. It reports where and which rule, never the matched text.**

## Why it exists

One project's own server scripts, read after the fact: a target helper defaulted to the first
server, and a forgotten variable sent a site script to production. Four scripts put passwords inside
remote command strings, where `ps` on both machines shows them. Two restarted nftables, whose
`flush ruleset` wiped the rules Docker and fail2ban had added. `pkill -f` inside SSH matched the SSH
session's own command line and cut it, twice. Each of these is visible in a few lines of the script,
before it runs. The kit's guard sees one command at a time as an agent runs it; this lint reads the
whole file, so it can tell a firewall restart that is followed by restarts of Docker and fail2ban
from one that is not.

## Usage

```text
python toolbox/components/ops-script-lint.py FILE|FOLDER [...] [--format jsonl|text]
python toolbox/components/ops-script-lint.py --git-files       [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `FILE ...` | These files, whatever their names. A folder: the shell scripts inside it (`.sh`, `.bash`, or a `#!` line naming sh, bash, dash, ksh or zsh). |
| `--git-files` | Every shell script git tracks in the current folder. |
| `--format` | `jsonl` (default): `{"path", "line", "rule", "severity", "why"}` per finding. `text`: `path:line: severity rule: why`. |

Always one summary line on standard error: `nothing found (24 file(s), 1712 line(s) scanned)`, or
`4 finding(s), 1 note(s) (...)`.

## The rules

| Rule | Severity | What it finds |
|---|---|---|
| `strict-mode` | warning | A script with a `#!` line and no `set -e` (`set -euo pipefail`, `set -o errexit`, `#!/bin/bash -e`) within its first 10 lines of code. A library with no `#!` line is sourced by a script that sets it, so it is not checked. |
| `default-target` | error | A variable with `TARGET`, `HOST` or `SERVER` (or their plurals) as a whole word of its name, the words split by `_`, given a default (`${SERVER:-host-a}`, `TARGET=${1:-host-a}`, `: "${DEPLOY_HOST:=host-a}"`), or a helper named that way (`run_on_host`, `deploy-target`) whose first argument has a default. A forgotten argument then goes to the default machine. Loopback and empty defaults are fine; `${SERVER:?which server?}` is the fix. Not targets: a word inside another (`VHOST`, `HOSTNAME`); a name ending in `_DIR`, `_PATH`, `_FILE`, `_NAME`, `_KEY`, `_TYPE`, `_PORT`, `_URL` or `_USER`, a property of the machine rather than the machine (`TARGET_DIR`, `SERVER_NAME`, `HOST_KEY_TYPE`); and the host of a service the app talks to, a name starting with `DB_`, `MYSQL_`, `PG_`, `REDIS_`, `SMTP_`, `MAIL_` and the like (`DB_HOST=${DB_HOST:-db}`). That default is usually local or a Compose service name, and a wrong one fails to connect; it does not send the script's own commands to another machine. |
| `secret-in-remote-command` | error | A password-like variable (`*_PASS`, `*_PASSWORD`, `*_TOKEN`, `*_SECRET`, ...), a `password=` literal or an `IDENTIFIED BY '...'` inside an ssh command string; a password stuck to `-p` (after mysql and its relatives, or a password-like variable); `--password=...`; `sshpass -p`. All of these are visible in `ps` and logs. |
| `kill-by-name` | error with `pkill -f`, else warning | `pkill`, `killall`. `-f` matches whole command lines: the SSH session and shell running the script can match too. |
| `firewall-restart` | error, or note | A restart, reload or start of nftables, firewalld or netfilter-persistent, `nft -f`, `nft flush ruleset`, `firewall-cmd --reload`, with no restart of docker and of fail2ban after it in the script. The lint cannot see the host, so the script says what it runs: a missing restart of one the script names anywhere in its code (`docker compose`, `fail2ban-client`, ...) is an error; when the missing ones are never named, a note (the host may run neither). `nft -c` (check only) is fine. ufw is not checked: `ufw reload` and `ufw enable` rebuild only ufw's own chains, so Docker's and fail2ban's rules stay (the kit's guard lets `ufw reload` through for the same reason). |
| `restart-without-configtest` | error for ssh, warning for others, note for mariadb | A restart or reload of sshd/ssh, apache2/httpd, nginx or postfix with no matching config test before it in the script (`sshd -t`, `apache2ctl configtest`, `nginx -t`, `postfix check`). mariadb and mysql have no config test: a note to read the log right after. |
| `reboot` | warning | `reboot`, `shutdown` (not `shutdown -c`), `poweroff`, `halt`, `systemctl reboot`, `init 0`/`init 6`. A remote machine may not come back without a person at the console. |
| `rm-unset-var` | error | `rm -r` on `"$V/..."` without `${V:?}`: an empty `V` makes it a path from `/`. |
| `unbounded-wait` | warning | A `while`/`until` loop that sleeps with no counter or time limit (`$((n+1))`, `-lt`, `timeout`, `SECONDS`, a variable named like tries or deadline). `while read` loops end with their input and are fine. |
| `curl-pipe-sh` | error | A download piped into a shell: `curl ... \| sh`, `wget -O- ... \| sudo bash`, `bash -c "$(curl ...)"`, `bash <(curl ...)`. |
| `hardcoded-version` | note | `php8.2`, `/etc/php/8.2`, `python3.11`, `postgresql-15`, `openjdk-17`, `setup_18.x`, `mariadb-10.6`: breaks on the next release of the system. |

Notes are printed and counted but do not make the exit code `1`.

How it reads a script: a command continued with `\` or an open quote is one command, and its
findings carry the physical line. Comments are not code (`${#x}` and `$#` are not comments). The
words of `echo`, `printf`, `grep`, `sed`, `awk`, `test` and of logging helpers (`log_*`, `warn`,
`die`, `info`, ...) are text, not commands. A quoted string is read as commands when it follows
`ssh`, `-c` or `eval`, or begins with a command word (`systemctl`, `pkill`, `rm`, ...), so
`remote 'pkill -f queue'` through a helper is seen. A here-document fed to a shell (`ssh host bash
<<'EOF'`) is code; one fed to anything else (`cat > file <<EOF`) is data and skipped.

## Silencing a line

```sh
killall -HUP rsyslogd   # lint: allow kill-by-name rsyslogd reopens its logs on HUP
pkill -f w; reboot      # lint: allow kill-by-name,reboot a lab machine, on its console
```

`# lint: allow RULE reason` silences that rule on that line only. The reason is required: an allow
comment without one does not count, and the finding says so. `strict-mode` belongs to the whole file:
its allow comment may be anywhere in the first 20 lines.

## Examples

Real output, on the fixture scripts in `toolbox/tests/fixtures/ops-script-lint/` (made up, never
run):

```text
$ python toolbox/components/ops-script-lint.py risky.sh --format text
risky.sh:1: warning strict-mode: no `set -euo pipefail` (or set -e) near the top: a step that fails does not stop the ones after it
risky.sh:3: error default-target: a target machine with a default: a forgotten argument or variable sends this to the default one; require it with ${NAME:?which machine?}
risky.sh:8: error secret-in-remote-command: a password stuck to -p is visible in `ps` and shell history; use an option file (--defaults-extra-file) or the client's own config
risky.sh:9: error secret-in-remote-command: sshpass -p puts the password on the command line, in `ps` for every user; use keys, or sshpass -f FILE
risky.sh:10: error kill-by-name: pkill -f matches whole command lines: the SSH session and shell running this script can match too and be killed
risky.sh:11: error firewall-restart: a firewall restart or reload ('flush ruleset') wipes the rules Docker and fail2ban added, and this script uses docker; no restart of docker after it (nor of fail2ban, if this host runs it)
risky.sh:12: warning restart-without-configtest: no `nginx -t` before this restart or reload: a broken config takes the service down
risky.sh:14: note restart-without-configtest: mariadb has no config test: a bad option keeps it down; check `journalctl -u mariadb` (or its error log) right after
risky.sh:15: error rm-unset-var: rm -r on "$VAR/...": if VAR is empty or unset this is a path from /; write ${VAR:?} to stop instead
risky.sh:17: warning unbounded-wait: a loop that sleeps with no counter or time limit waits forever when the thing it waits for never comes; count the tries or use timeout
risky.sh:20: error curl-pipe-sh: runs whatever the download returns, unseen and unpinned; download to a file, check it, then run it
risky.sh:21: note hardcoded-version: a fixed version breaks on the next release of the system; read it from the system (the installed package or binary) instead
risky.sh:23: warning reboot: reboots or powers off the machine: on a remote one it may not come back without a person at the console; leave it to a person
11 finding(s), 2 note(s) (1 file(s), 23 line(s) scanned)
$ echo $?
1
```

```text
$ python toolbox/components/ops-script-lint.py careful.sh --format text
nothing found (1 file(s), 22 line(s) scanned)
```

## What it touches

- Reads: the files you name, or `git ls-files` and the files it lists. Changes nothing.
- Calls: `git` (only with `--git-files`). No network. Never runs the scripts.
- Never reads environment variables, and never prints any part of a script's text: a line may hold
  a password.

## Exit codes

`0` nothing found (notes allowed), `1` a finding, `2` bad command line, `4` git failed or a file is
unreadable: then nothing was scanned.

## Limits

- It knows patterns, not intent. A restart helper with an unusual name, a password in a variable
  named `X`, or a command assembled at run time pass unseen.
- It reads the script, not the host: a firewall restart in a script that never names Docker or
  fail2ban is only a note, even on a host that runs them. Read the notes of scripts for such hosts.
- "Before" and "after" are positions in the file, not the order the script runs in: a config test
  in a function defined earlier counts, even if that function is never called.
- A password inside a here-document fed to ssh travels on standard input, not the command line, and
  is not reported (a `-p"$X"` inside one still is).
- Shell parsing is close, not exact: nested `$(...)` inside quotes, `case` patterns spread over
  lines and arithmetic shifts (`<<` inside `$(( ))`) can confuse it. Silence a false alarm with a
  reason, and report it.
