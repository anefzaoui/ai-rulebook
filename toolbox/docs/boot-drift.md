<sub>[Toolbox](../README.md) › Servers</sub>

# boot-drift

**What runs on a server now against what will start when it boots, read from its saved state:
services (with the sockets and timers that start them), pm2 apps, containers and the boot units of
pm2 and Docker. No reboot needed.**

## Why it exists

The owner's rule is never to reboot a production server to prove that it starts. So the proof has
to come from state, and the state drifts quietly:

- An app copied to a new server was never started or saved in its process manager. After its DNS
  moved, it served errors for weeks; nothing in a quick look said so.
- Old containers kept an always-restart policy after their replacements went live. The next reboot
  would have revived the old versions next to the new ones.
- A process manager was started by hand, so its boot unit stayed inactive. Everything ran, until a
  reboot would have brought back nothing.
- On the old server after a move, a service that moved away was stopped but still enabled: a
  reboot there starts it again, against the same database or mailboxes.

Each of these is one line here. What is not drift stays out: on current Ubuntu `ssh.service` is
disabled and `ssh.socket` starts it, and a check that read services alone would call that drift
and invite the wrong fix (enabling `ssh.service`, which fights the socket for port 22).

## Usage

```text
ssh host-a sudo python3 -I - --only units,pm2,containers --pm2-user <apps-user> < toolbox/components/host-inventory.py | python toolbox/components/boot-drift.py --format text
python toolbox/components/boot-drift.py [--ignore GLOB ...] [--format jsonl|text] < inventory.jsonl
python toolbox/components/boot-drift.py --units FILE --unit-files FILE --pm2-jlist FILE --pm2-dump FILE [--pm2-user USER] --docker-inspect FILE
```

| Option | What it does |
|---|---|
| (standard input) | [host-inventory](host-inventory.md) records; the kinds `units`, `unit-triggers`, `pm2` and `containers` are read, the rest skipped. |
| `--units FILE` `--unit-files FILE` | Saved outputs of `systemctl list-units --type=service,socket,timer --all --no-legend --plain` and `systemctl list-unit-files --type=service,socket,timer --no-legend` (both together). From these files a socket or timer counts for the service of its own name only (there is no `unit-triggers` record). |
| `--pm2-jlist FILE` `--pm2-dump FILE` | Saved output of `pm2 jlist` and a copy of pm2's saved list (`dump.pm2`), both together; only names and statuses are read. `--pm2-user USER` says whose (default `root`), for the boot unit `pm2-USER.service`. |
| `--docker-inspect FILE` | Saved output of `docker inspect $(docker ps -aq)`. |
| `--ignore GLOB` | Leave out the names that match (can repeat): one-shot jobs that ran and exited, say. |
| `--format` | `jsonl` (default) or `text`. |

With any of the files, standard input is not read. The files are read by host-inventory's own
readers (loaded from the file next to this one), so a saved output and a live run say the same.

## What it reports

Each record: `what` (`unit`, `pm2`, `container`, `boot unit`), `name`, `running` (the state now),
`at_boot` (`starts`, `does not start`, `restored`, `not restored`, `may start`) and `why`.

| What | Mismatch |
|---|---|
| unit | A service, socket or timer that runs, but is `disabled`, `masked`, or enabled only until the next reboot (`enabled-runtime`). A service that is not enabled itself but that an enabled socket or timer starts is fine: on Ubuntu 22.10 and later `ssh.service` is `disabled` and `ssh.socket` starts it, so enabling `ssh.service` would be wrong. The socket or timer counts when it has the service's name (`ssh.socket`, `certbot.timer`) or its `unit-triggers` record names the service. A `masked` service never starts, socket or not. |
| unit | A service, socket or timer that is stopped or failed, but `enabled`: a reboot starts it again. On an old server this is a service that moved away; it is also a one-shot job that ran and exited (use `--ignore` for those). |
| pm2 | `online` but not in the saved list: after a reboot it is gone (`pm2 save` fixes it). |
| pm2 | In the saved list but not online (stopped, errored, or not running at all): at boot pm2 restores its saved list, which can start it again. |
| container | Runs with restart policy `no`: it stays down after a reboot. |
| container | Stopped with `always`: a reboot starts it again. |
| container | Stopped with `unless-stopped`: **may** start. Docker keeps such a container down at boot only when it was stopped by hand (`docker stop`, which it remembers); one that exited by itself is started again. Most stopped `unless-stopped` containers were stopped by hand (one that exits by itself is restarted at once), but `docker inspect` does not say which, so this is "may". To be sure, remove the container or set its policy to `no` (`docker update --restart no NAME`). |
| boot unit | `pm2-USER.service` or `docker.service` not enabled (or not there at all, `pm2 startup` never run) while it has apps or always/unless-stopped containers to bring back. |
| boot unit | `pm2-USER.service` enabled while that user's pm2 has no app running or saved: enabled at boot with nothing to start, typically a user whose apps moved away. Disable it if nothing belongs there. A `pm2-USER.service` of a user whose pm2 was not read (no pm2 records for USER) is judged like any other service, and standard error says so: take its records with host-inventory `--pm2-user USER`. |
| boot unit | Enabled but inactive while pm2 (or Docker) runs: it was started by hand, outside its unit. Whether the unit itself starts is not proven; `systemctl status` and the unit's log say more, without a reboot. |

A kind with no records is not checked; standard error says so (`not checked: containers (no
records)`). The services pm2's and Docker's boot units are judged with what they start, not twice.

## Examples

Real output on the test fixtures: host-inventory run with `systemctl`, `pm2` and `docker`
answered from the recorded outputs in `toolbox/tests/fixtures/host-inventory/` (see
[its examples](host-inventory.md#examples)), then piped here:

```text
$ host-inventory.py --label host-a --only units,pm2,containers --pm2-user app-user | python3 -I toolbox/components/boot-drift.py --format text
boot drift on host-a
unit old-sync.timer: now inactive, at boot starts: stopped now, but enabled: a reboot starts it again (one that moved to another server, or a one-shot job that ran and exited)
unit old-worker.service: now inactive, at boot starts: stopped now, but enabled: a reboot starts it again (one that moved to another server, or a one-shot job that ran and exited)
unit webhook.service: now active, at boot does not start: runs now, but is disabled: it does not start at boot
pm2 app-user/app-2: now online, at boot not restored: online, but not in pm2's saved list: after a reboot it is gone (pm2 save)
pm2 app-user/app-3: now stopped, at boot restored: saved while stopped: at boot pm2 restores its saved list, which can start it again
pm2 app-user/app-4: now absent, at boot restored: in pm2's saved list but not running now: a reboot starts it again
container app-web-old: now exited, at boot starts: stopped now, restart policy "always": a reboot starts it again
container one-off: now running, at boot does not start: runs now with restart policy "no": it stays down after a reboot
boot unit pm2-app-user.service: now inactive, at boot starts: enabled, but inactive while pm2 of app-user runs: it was started by hand, outside its boot unit; check that the unit itself starts (systemctl status), without a reboot
9 mismatch(es) between what runs now and what starts at boot (checked: units 15, pm2 4, containers 3)
$ echo $?
1
```

`ssh.service` runs and is `disabled`, but the enabled `ssh.socket` starts it: not listed.

The same as records (the first two):

```text
{"what": "unit", "name": "old-sync.timer", "running": "inactive", "at_boot": "starts", "why": "stopped now, but enabled: a reboot starts it again (one that moved to another server, or a one-shot job that ran and exited)"}
{"what": "unit", "name": "old-worker.service", "running": "inactive", "at_boot": "starts", "why": "stopped now, but enabled: a reboot starts it again (one that moved to another server, or a one-shot job that ran and exited)"}
```

From a saved `docker inspect` alone, in the fixtures folder:

```text
$ python3 -I ../../../components/boot-drift.py --docker-inspect docker-inspect.json --format text
container app-web-old: now exited, at boot starts: stopped now, restart policy "always": a reboot starts it again
container one-off: now running, at boot does not start: runs now with restart policy "no": it stays down after a reboot
2 mismatch(es) between what runs now and what starts at boot (checked: containers 3)
not checked: units (no records)
not checked: pm2 (no records)
not checked: docker.service (no units record)
```

## What it touches

- Reads: standard input, or the files named.
- Changes: nothing. Calls: nothing. No network. It never reboots, restarts or starts anything; the
  fixes (`pm2 save`, `systemctl enable`, `docker update --restart`) are yours to choose.

## Exit codes

`0` what runs now is what starts at boot; `1` a mismatch; `2` bad command line (`--units` without
`--unit-files`, `--pm2-jlist` without `--pm2-dump`); `4` bad input (not JSON, an unreadable file,
or no units, pm2 or containers records at all).

## Limits

- It reads the configuration that decides a boot, not the boot itself: a unit that is enabled but
  fails on start, a missing mount or a full disk show only at the boot. It narrows what a reboot
  can surprise you with; it does not replace a test boot on a machine where one is allowed.
- `on-failure` containers are not judged: Docker does not document whether a reboot counts as a
  failure for them.
- Services, sockets and timers; not paths, mounts or other unit types. A `static` service is not
  reported; a `disabled` one that runs because another unit pulls it in (`Wants=`, a path unit)
  is, as not starting at boot: `systemctl list-dependencies --reverse NAME` shows who starts it.
  From saved files (`--units`), a socket or timer counts only for the service of its own name.
- `docker.service` is judged on its own: an enabled `docker.socket` starts Docker only on the
  first call, not at boot, so containers would not come back.
- pm2's saved list is what `pm2 resurrect` restores; a boot unit made with another
  `pm2 startup --service-name` is not recognized.
