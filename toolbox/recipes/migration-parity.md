<sub>[Toolbox](../README.md) › Recipes</sub>

# migration-parity

**After moving a server: has the new one everything the old one had, item by item, and will each
of them start what it should at its next boot?**

## Why it exists

A migration has two ways to look finished and not be. The copy can be incomplete behind matching
totals: thousands of mail messages in dropped subfolders, a bulk restore that said OK and skipped
data. And the running state can be right today and wrong after the next reboot: an app copied to
the new server but never saved in its process manager (it served errors for weeks once its DNS
moved), old containers on the old server with an always-restart policy, a service that moved away
but is still enabled where it was. Rebooting a production server to find out is not allowed, so
both answers come from two inventories, in a few seconds.

## What it runs

```text
parity-diff OLD NEW --format text      every item that is missing, short or different
boot-drift --format text < OLD         what the old server would start at its next boot
boot-drift --format text < NEW         what the new server would not bring back
```

1. [parity-diff](../docs/parity-diff.md) compares the two [host-inventory](../docs/host-inventory.md)
   files item by item, with the rules and ignores you pass.
2. [boot-drift](../docs/boot-drift.md) on the old server's inventory: a moved service still enabled
   there, an old container that would wake up, a pm2 app still in the saved list.
3. boot-drift on the new server's inventory: an app that runs but is not saved, a service that runs
   but is disabled, a boot unit that was never enabled.

Both servers are checked, not only the old one: the old server can revive what moved away, and
the worst real case (the app that was never saved) is on the new side.

## Usage

First take both inventories (the piece runs on each server, sent over ssh on standard input):

```text
ssh host-a sudo python3 -I - --only units,sockets,pm2,containers --pm2-user <apps-user> --maildir /var/vmail --files /var/www < toolbox/components/host-inventory.py > old.jsonl
ssh host-b sudo python3 -I - --only units,sockets,pm2,containers --pm2-user <apps-user> --maildir /var/vmail --files /var/www < toolbox/components/host-inventory.py > new.jsonl
```

`<apps-user>` is the user the pm2 apps run as (repeat `--pm2-user` for several). Under `sudo`
host-inventory refuses `pm2` without it, rather than read root's pm2 and report both sides clean.

Then:

```text
recipes/migration-parity.sh old.jsonl new.jsonl
recipes/migration-parity.sh old.jsonl new.jsonl --rule bytes=within:2% --rule sockets=at-least
BOOT_IGNORE='e2scrub_reap.service apt-*' recipes/migration-parity.sh old.jsonl new.jsonl
```

| Setting | What it does |
|---|---|
| `OLD NEW` | The two inventory files. |
| anything after them | Passed to parity-diff: `--rule`, `--ignore`, `--map`. |
| `BOOT_IGNORE` | Space-separated name globs boot-drift leaves out on both servers (one-shot jobs that ran and exited). |
| `PYTHON` | The Python to use (default: `python3`, else `python`). |

## Walkthrough

Real output on the test fixtures (`toolbox/tests/fixtures/parity-diff/`: two made-up servers,
host-a the old and host-b the new):

```text
$ cd toolbox/tests/fixtures/parity-diff
$ sh ../../../recipes/migration-parity.sh old.jsonl new.jsonl --rule bytes=within:1%
== parity: old.jsonl against new.jsonl
old host-a (23 items), new host-b (19 items)
missing  container-ports  app-web  old 127.0.0.1:8080->80/tcp  new -
missing  containers       app-web  old exited always  new -
missing  containers       boot:docker.service  old active enabled  new -
differs  maildir          /var/vmail/example.org/user-1  old 4  new 8  (+4)
missing  maildir          /var/vmail/example.org/user-1/.Archive.2024  old 4  new -
differs  pm2              app-user/app-1  old stopped saved  new online not-saved
short    rows             mysql:shop.orders  old 1520  new 1498  (-22)
extra    sockets          tcp 127.0.0.1:9100  old -  new node_exporter
differs  units            app-worker.service  old inactive enabled  new active enabled
missing  units            docker.service  old active enabled  new -
12 items equal, 10 differ (2 within the rules)
== boot drift on the old server (old.jsonl)
boot drift on host-a
unit app-worker.service: now inactive, at boot starts: stopped now, but enabled: a reboot starts it again (one that moved to another server, or a one-shot job that ran and exited)
pm2 app-user/app-1: now stopped, at boot restored: saved while stopped: at boot pm2 restores its saved list, which can start it again
container app-web: now exited, at boot starts: stopped now, restart policy "always": a reboot starts it again
3 mismatch(es) between what runs now and what starts at boot (checked: units 4, pm2 1, containers 1)
== boot drift on the new server (new.jsonl)
boot drift on host-b
pm2 app-user/app-1: now online, at boot not restored: online, but not in pm2's saved list: after a reboot it is gone (pm2 save)
1 mismatch(es) between what runs now and what starts at boot (checked: units 3, pm2 1)
not checked: containers (no records)
$ echo $?
1
```

What the operator learns, in order:

- **The copy is incomplete.** The mail total (10 on both sides) matched and is not listed; the
  archive folder of user-1 is missing on host-b, its messages flattened into the inbox. Twenty-two
  orders are short. Neither would have shown in a comparison of totals.
- **The old server would fight back at its next reboot.** The worker that moved to host-b is still
  enabled on host-a and would start there again; app-1 is still in host-a's pm2 saved list; the old
  container `app-web` has `always` and would come back. Each wants `systemctl disable`, `pm2 delete`
  and `pm2 save`, or `docker rm`, on host-a.
- **The new server would lose app-1 at its next reboot**: it runs, but nobody ran `pm2 save`.

The rest of the parity list is expected after this move (Docker and its container are not needed on
host-b; the worker runs there now; a monitoring exporter is new). Make that explicit with
`--ignore` or `--rule ...=at-least`, so the next run is short and every line in it means something.

## What it touches

- Reads: the two inventory files.
- Changes: nothing. Calls: nothing beyond the two pieces; no network, no ssh (the inventories are
  taken before, by you).

## Exit codes

`0` the inventories are equal (inside the rules) and neither server drifts; `1` a difference or a
drift; `2` bad command line (fewer than two files, a bad `--rule`); `4` bad input (a file that
cannot be read or holds no inventory). The worst code of the three steps wins.

## Limits

- It compares counts and states, not contents; see [parity-diff](../docs/parity-diff.md#limits).
- An inventory that host-inventory took with errors (exit `4`) lacks the kinds that failed, and the
  recipe cannot know that: check the exit code of each inventory run.
- Boot drift is read from configuration, not proven by a boot; see
  [boot-drift](../docs/boot-drift.md#limits).
