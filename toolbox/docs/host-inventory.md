<sub>[Toolbox](../README.md) › Servers</sub>

# host-inventory

**Read-only facts about one server, one record per fact: files and bytes per folder, messages per
mail folder, exact rows per table, listening sockets, services (and the sockets and timers that
start them), pm2 apps, containers and Compose services. Run it on the old and the new server, then
compare the two with [parity-diff](parity-diff.md).**

## Why it exists

A migration is done when the new server holds and runs everything the old one did, and "it looks
fine" is not that proof. On real moves, a mail copy whose total looked right had dropped whole
subfolders (thousands of messages), and a bulk restore reported OK while it skipped data. Both
showed only when the same facts were counted the same way on both sides, folder by folder and
table by table. This piece does the counting; [parity-diff](parity-diff.md) does the comparing,
and [boot-drift](boot-drift.md) reads the same records to say what would start at the next boot.

## Usage

It runs **on the server**. It never connects anywhere itself: you send it there over ssh, on
standard input, and keep its output on your side.

```text
ssh host-a sudo python3 -I - --only units,sockets,pm2,containers --pm2-user <apps-user> < toolbox/components/host-inventory.py > old.jsonl
ssh host-a sudo python3 -I - --only rows --mysql-db all < toolbox/components/host-inventory.py >> old.jsonl
ssh host-a sudo python3 -I - --maildir /var/vmail --files /var/www < toolbox/components/host-inventory.py >> old.jsonl
```

The same three lines with `host-b` and `new.jsonl` give the other side. The file imports nothing
from the toolbox, so the server needs only Python 3.9 or newer; `sudo` lets it read every folder,
see which program holds a socket and run `psql` as `postgres`. It needs a sudo that asks no
password (or a root login), since standard input carries the script. Under `sudo` the piece runs
as root, so `pm2` needs `--pm2-user` with the user the apps run as: without it, it stops with exit
`2` rather than read root's pm2, which would look clean on both servers while the apps' own pm2 was
never read (`--pm2-user root` when the apps really are root's).

| Option | What it does |
|---|---|
| `--only KIND[,KIND]` | The kinds to collect: `files`, `maildir`, `rows`, `sockets`, `units`, `pm2`, `containers`, `compose`. |
| `--files DIR` | Count the files and bytes below DIR (adds `files`; can repeat). |
| `--maildir ROOT` | Count the messages of every mail folder below ROOT (adds `maildir`; can repeat). |
| `--compose DIR` | Read the Compose project in DIR (adds `compose`; can repeat). |
| `--mysql-db NAME\|all` | The MySQL or MariaDB databases for `rows` (`all`: every one but `mysql`, `sys`, `information_schema`, `performance_schema`). |
| `--mysql-defaults-file FILE` | Passed to `mysql` as `--defaults-extra-file` when root's own login is not enough. This piece never opens it. |
| `--pg-db NAME\|all` | The PostgreSQL databases for `rows` (`all`: every one that takes connections, templates left out). |
| `--pg-user USER` | The user `psql` runs as (default `postgres`). |
| `--pm2-user USER` | Whose pm2 to read (can repeat). Required for `pm2` when it runs as root (under `sudo`); otherwise the default is the user running it. |
| `--pm2-bin PATH` | The `pm2` program when it is not on root's PATH (an nvm install); a `node` in the same folder runs it. |
| `--label NAME` | The server's name in every record (default: its host name). |
| `--format` | `jsonl` (default) or `text`. |

## What it records

Every record is `{"label", "kind", "key", "value", "unit"}`: `value` is a number with its `unit`,
or a state with `unit` null.

| `--only` | Kind(s) | Key | Value |
|---|---|---|---|
| `files` | `files`, `bytes` | `DIR/NAME` per top-level folder, `DIR/.` for the files directly in DIR, `DIR` for the whole tree | files, bytes (regular files; links are not followed) |
| `maildir` | `maildir` | each mail folder (a folder with `cur/` or `new/`), `ROOT` for the total | messages in `cur/` and `new/` |
| `rows` | `tables`, `rows` | `mysql:DB` / `pg:DB`; `mysql:DB.TABLE` / `pg:DB.SCHEMA.TABLE` | tables; an exact `COUNT(*)` |
| `sockets` | `sockets` | `PROTO ADDRESS:PORT` | the names of the programs holding it |
| `units` | `units`, `unit-triggers` | `NAME.service`, `NAME.socket`, `NAME.timer`; for `unit-triggers` a socket or timer | `ACTIVE ENABLEMENT`, for example `active enabled`, `active disabled`, `inactive enabled`; for `unit-triggers` the units it starts, when they have another name than its own |
| `pm2` | `pm2` | `USER/APP`; `daemon:USER`; `boot:pm2-USER.service` | `STATUS saved` or `STATUS not-saved`; `running` or `not-running`; the boot unit's `ACTIVE ENABLEMENT` |
| `containers` | `containers`, `container-ports` | `NAME`; `boot:docker.service` | `STATE RESTART-POLICY`, for example `running always`; the published ports `HOSTIP:PORT->PORT/PROTO` (`*` for every address, `-` for none) |
| `compose` | `compose` | `PROJECT/SERVICE` | its published ports (`-` for none) |

Two kinds where one would do (`files` and `bytes`, `tables` and `rows`, `containers` and
`container-ports`) let parity-diff hold one exact and the other within a margin: the same files
can differ by a few bytes (a log that grew), never by a missing file.

Each mail folder is its own key, so a folder missing on one side shows even when the totals agree.
A user's inbox is the user's own folder (`.../user-1`); Maildir++ subfolders (`.Sent`,
`.Archive.2024`) are keys of their own.

`units` lists only the services, sockets and timers that run now or start at boot: an inactive
unit that is also disabled or static changes nothing either way and would only make the list long.
Sockets and timers are there because they start services: on Ubuntu 22.10 and later
`ssh.service` is `disabled` and the enabled `ssh.socket` starts it, and a timer starts its job.
[boot-drift](boot-drift.md) counts a service as starting at boot when an enabled socket or timer of
the same name starts it, or one whose `unit-triggers` record names it (`backup.timer` starting
`nightly-backup.service`; read with one `systemctl show --property=Id,Triggers` call, and recorded
only when the names differ). Templates
(`getty@.service`) are left out; their instances (`getty@tty1.service`) carry the template's
enablement. `pm2`: `absent` is an app in the saved list (`~USER/.pm2/dump.pm2`) that does not run.

## Examples

Real output of a run on the test fixtures (`toolbox/tests/fixtures/host-inventory/`), not on a real
server. Files and mail folders are counted for real:

```text
$ cd toolbox/tests/fixtures/host-inventory
$ python3 -I ../../../components/host-inventory.py --label host-a --maildir mail --files www --format text
files           www/site-a  2 files
bytes           www/site-a  16 bytes
files           www/site-b  1 files
bytes           www/site-b  9 bytes
files           www/.  1 files
bytes           www/.  3 bytes
files           www  4 files
bytes           www  28 bytes
maildir         mail/example.org/user-1  4 messages
maildir         mail/example.org/user-1/.Archive.2024  4 messages
maildir         mail/example.org/user-1/.Sent  2 messages
maildir         mail/example.org/user-2  1 messages
maildir         mail  11 messages
```

The same as records (the first three):

```text
{"label": "host-a", "kind": "maildir", "key": "mail/example.org/user-1", "value": 4, "unit": "messages"}
{"label": "host-a", "kind": "maildir", "key": "mail/example.org/user-1/.Archive.2024", "value": 4, "unit": "messages"}
{"label": "host-a", "kind": "maildir", "key": "mail/example.org/user-1/.Sent", "value": 2, "unit": "messages"}
```

The other kinds, with `ss`, `systemctl`, `pm2` and `docker` answered from the recorded outputs in
the same folder (`ss.txt`, `units.txt`, `unit-files.txt`, `triggers.txt`, `pm2-jlist.txt`, `dump.pm2`,
`docker-inspect.json`; this is what the tests run):

```text
$ host-inventory.py --label host-a --only sockets,units,pm2,containers --pm2-user app-user --format text
sockets         tcp 0.0.0.0:443  nginx
sockets         tcp 0.0.0.0:80  nginx
sockets         tcp 127.0.0.1:3000  node
sockets         tcp 127.0.0.1:3306  mariadbd
sockets         tcp 127.0.0.53%lo:53  systemd-resolve
sockets         tcp [::]:22  sshd
sockets         udp 127.0.0.53%lo:53  systemd-resolve
units           backup.timer  active enabled
units           certbot.timer  active enabled
units           cron.service  active enabled
units           docker.service  active enabled
units           getty@tty1.service  active enabled
units           mariadb.service  active enabled
units           nginx.service  active enabled
units           old-sync.timer  inactive enabled
units           old-worker.service  inactive enabled
units           pm2-app-user.service  inactive enabled
units           ssh.service  active disabled
units           ssh.socket  active enabled
units           systemd-journald.service  active static
units           systemd-journald.socket  active static
units           webhook.service  active disabled
unit-triggers   backup.timer  nightly-backup.service
pm2             daemon:app-user  running
pm2             app-user/app-1  online saved
pm2             app-user/app-2  online not-saved
pm2             app-user/app-3  stopped saved
pm2             app-user/app-4  absent saved
pm2             boot:pm2-app-user.service  inactive enabled
containers      app-web  running unless-stopped
container-ports app-web  127.0.0.1:8080->80/tcp
containers      app-web-old  exited always
container-ports app-web-old  *:8081->80/tcp
containers      one-off  running no
container-ports one-off  -
containers      boot:docker.service  active enabled
```

The recorded `pm2 jlist` starts with pm2's update banner and carries each app's environment and
script path; `docker inspect` carries environments and commands. None of it is in the output.

A kind whose program is missing (here `ss`, on a machine without it) fails alone:

```text
$ python3 -I toolbox/components/host-inventory.py --label host-a --only sockets
error: sockets: 'ss' was not found: is it installed and on PATH?
$ echo $?
4
```

## What it touches

- Reads: folder listings and file sizes (never contents); the outputs of `ss -ltnupH`,
  `systemctl list-unit-files` and `systemctl list-units` (`--type=service,socket,timer`),
  `systemctl show` (what the sockets and timers start; pm2's and docker's boot units),
  `mysql -N -B` (`SHOW DATABASES`, `SHOW FULL TABLES`, one `COUNT(*)` query per database, sent on
  standard input), `psql` (`pg_database`, `pg_tables`, the same counts), `pm2 jlist`,
  `docker ps -aq`, `docker inspect`, `docker compose config --format json`; pm2's saved list.
- Never: environment variables, file contents, process ids or command lines. `pm2 jlist`, pm2's
  saved list, `docker inspect` and `docker compose config` all hold environments (secrets often);
  only names, states, restart policies and ports are taken from them, and an error about them
  never quotes them.
- Changes: nothing. When pm2's daemon is not running (its pid file names no live process), `pm2`
  is not called, because `pm2 jlist` would start a daemon; the saved list alone is reported, every
  app `absent`.
- Calls: the programs above, and `sudo -n -u USER -H` to run `psql` or `pm2` as another user. No
  network.

## Exit codes

`0` every requested kind collected; `2` bad command line (no kind, `--only rows` without a
database, `--only maildir` without `--maildir`, `pm2` as root without `--pm2-user`); `4` a kind
failed. When `systemctl show` cannot say what the sockets and timers start, the units are still
printed, with one line on standard error, and the exit code stays `0`.

When a kind fails (its program is missing or fails, a folder could not be read), **the other kinds
are still collected and printed**, the failure is one line on standard error (`error: KIND: ...`),
and the exit code is `4`. A folder count that hit unreadable paths prints what it counted and fails,
because its numbers are too low. Partial facts are still worth comparing, but never silently: the
inventory file then lacks that kind, so check the exit code before you trust a clean parity-diff.

## Limits

- `COUNT(*)` reads every row: on big InnoDB tables it takes time and disk reads. It takes no locks,
  but run it outside the busiest hour.
- Sockets are named by their program's process name (`node`), not by the app; two node apps on two
  ports look alike apart from the port.
- `units` covers services, sockets and timers; not paths, mounts or other unit types.
- pm2 under a custom `PM2_HOME` is not found: the saved list is read from `~USER/.pm2/`.
- `compose` needs Compose v2 (`docker compose`); the old `docker-compose` has no `--format json`.
- Paths are keys: if the mail or the sites live under another folder on the new server, give
  parity-diff `--map OLD=NEW`.
