<sub>[Toolbox](../README.md) › Recipes</sub>

# pre-restart-snapshot

**Before restarting a service or rebooting a server: a dated snapshot of what runs there and what
will come back. The load per user and program, the long runners (old shells and loops, tmux
sessions, transient timers) and boot drift, from files collected on the server beforehand.**

## Why it exists

A reboot the owner ordered cut off a render that nobody had named: it ran by hand in a tmux
session, no service started it, and after the reboot it was simply gone, hours of work with it. The
lesson was "check what will come back before restarting", and that is three questions:

1. **What runs now, and whose is it?** The load per user and per program says what is busy (a
   render, one site's PHP pool, four Node processes).
2. **What did someone start by hand?** A shell loop from an earlier session, a tmux session, a
   transient timer: none of them comes back after a reboot, and each has an owner to ask first.
3. **What comes back by itself, and what does not?** Boot drift: an app that runs but is not saved
   in pm2, a service that runs but is disabled.

One snapshot answers all three, with its date, so the owner can decide before anything restarts,
and the file can be kept to compare with after.

## What it runs

```text
load-by-owner --ps DIR/ps.txt --top TOP --format text
long-runners --ps DIR/ps.txt [--tmux DIR/tmux.txt] [--timers DIR/timers.txt] --older OLDER [--names NAMES] [--now TAKEN] --format text
boot-drift --format text [--ignore GLOB ...] < DIR/inventory.jsonl
```

1. [load-by-owner](../docs/load-by-owner.md): CPU and memory per user and per program.
2. [long-runners](../docs/long-runners.md): what was started by hand and is older than `OLDER`.
3. [boot-drift](../docs/boot-drift.md): what runs now against what starts at boot (only with
   `inventory.jsonl`).

Each step's standard error is kept in the snapshot, in order (summaries, "not checked" notes).

## Usage

First collect the files from the server into one folder (read-only commands; the inventory runs
over ssh on standard input, as in [host-inventory](../docs/host-inventory.md)):

```text
mkdir snap
ssh host-a ps -eo user:32,pid,pcpu,rss,etimes,comm --no-headers > snap/ps.txt
ssh host-a "tmux ls -F '#{session_created} #{session_attached} #{session_name}'" > snap/tmux.txt
ssh host-a "systemctl show -p Id,Unit,ActiveState,ActiveEnterTimestamp --timestamp=unix '*.timer'" > snap/timers.txt
ssh host-a sudo python3 -I - --only units,pm2,containers --pm2-user <apps-user> < toolbox/components/host-inventory.py > snap/inventory.jsonl
```

`ps.txt` is needed; the other three are used when they are there. Take `tmux.txt` as each user who
runs tmux (one file per run of the recipe), and note the time you took the files.

Then:

```text
recipes/pre-restart-snapshot.sh snap/
TAKEN=2026-12-31T09:00+00:00 recipes/pre-restart-snapshot.sh snap/ --out snap/snapshot.txt --apply
OLDER=12h NAMES='bash|tmux|blender|python3' BOOT_IGNORE='e2scrub*' recipes/pre-restart-snapshot.sh snap/
```

| Setting | What it does |
|---|---|
| `DIR` | The folder with `ps.txt` and, optionally, `tmux.txt`, `timers.txt`, `inventory.jsonl`. |
| `--out FILE` | Where to keep the snapshot. Without `--apply`: printed only, and standard error says it would write FILE. |
| `--apply` | With `--out`: also write the file. Never over an existing one (refused, exit `1`), so an earlier snapshot is never lost. |
| `TOP` | The users and programs shown (default 10). |
| `OLDER` | The age from which a long runner is listed (default `24h`). |
| `NAMES` | long-runners' `--names`: what counts as hand-started, instead of its default kinds. |
| `BOOT_IGNORE` | Space-separated name globs boot-drift leaves out (one-shot jobs). |
| `TAKEN` | When the files were taken (ISO 8601 with offset), for tmux and timer ages. Default: now. |
| `PYTHON` | The Python to use (default: `python3`, else `python`). |

## Walkthrough

Real output on the test fixtures (`toolbox/tests/fixtures/pre-restart-snapshot/`: a made-up 12-core
server, taken at 2026-12-31 09:00 UTC):

```text
$ cd toolbox/tests/fixtures/pre-restart-snapshot
$ TAKEN=2026-12-31T09:00:00+00:00 TOP=3 sh ../../../recipes/pre-restart-snapshot.sh . --out snapshot.txt
== pre-restart snapshot of ., made 2026-12-31T03:30:29Z, files taken 2026-12-31T09:00:00+00:00
== load per user and program (load-by-owner)
users (top 3 of 7, by CPU)
   cpu%  rss MB  processes  user
  390.0  2855.6          6  ops
  187.6   378.3          4  site-a
   24.2  2397.5          5  app-user
programs (top 3 of 15, by CPU)
   cpu%  rss MB  processes  program     users
  390.0  2832.0          1  blender     ops
  188.3   537.0          7  php-fpm8.3  root, site-a, site-b
   22.1  2290.0          4  node        app-user
28 process(es) of 7 user(s): CPU 613.4% (100% = one core), resident memory 6687.3 MB (shared pages counted in each process)
== long runners (long-runners)
long runners, at least 24h old:
     age  kind     user  name
  15d 0h  timer    -     run-r3f9c2a7d.timer (starts run-r3f9c2a7d.service)
  15d 0h  process  ops   bash (pid 4242)
  15d 0h  tmux     -     ops (attached)
   3d 0h  process  ops   bash (pid 5002)
   3d 0h  process  ops   tmux: server (pid 5001)
   3d 0h  tmux     -     render
6 long runner(s) at least 24h old (checked: 28 process(es), 3 tmux session(s), 3 timer(s))
2 tmux sessions attached at once (ops, ops-2): more than one person or agent at work
== what comes back at boot (boot-drift)
boot drift on host-a
unit webhook.service: now active, at boot does not start: runs now, but is disabled: it does not start at boot
pm2 app-user/worker: now online, at boot not restored: online, but not in pm2's saved list: after a reboot it is gone (pm2 save)
2 mismatch(es) between what runs now and what starts at boot (checked: units 5, pm2 2)
not checked: containers (no records)
== before the restart
Whatever runs above that no service, pm2 app or container starts (a render in a tmux session,
a loop in a shell) is cut off by a reboot and stays down. Name each one and ask whose it is.
pre-restart-snapshot: dry run: would write snapshot.txt (add --apply)
$ echo $?
1
```

What the owner learns before saying "reboot":

- **A render is running.** `blender`, run by `ops`, takes four cores and almost 3 GB, in the tmux
  session `render` (three days old). No unit, pm2 app or container starts it: a reboot ends it and
  nothing brings it back. Ask `ops` first.
- **Something from two weeks ago is still running.** A shell, a tmux session and a transient timer,
  all 15 days old: an earlier session's loop. And two sessions are attached right now: someone else
  may be working on this server.
- **Two things would not come back by themselves.** `webhook.service` runs but is disabled, and the
  pm2 app `worker` is not saved: after a reboot both are down until someone starts them
  (`systemctl enable`, `pm2 save`), and that someone should decide before, not after.

## What it touches

- Reads: the files in the folder.
- Changes: nothing, unless `--apply`: then it writes the `--out` file, and only if it does not exist.
  Calls: nothing beyond the three pieces; no network, no ssh (the files are taken before, by you).
  It never restarts, stops or kills anything.

## Exit codes

`0` no long runner and no boot drift; `1` a long runner or a drift to look at (or `--out` names a
file that exists: refused); `2` bad command line (no folder, `--apply` without `--out`, an unknown
option, a bad setting); `4` bad input (no `ps.txt`, or a file a piece cannot read), no Python
found, or a step that failed any other way (a code other than 0, 1, 2 or 4). The worst code of the
three steps wins.

## Limits

- It is a picture of the moment the files were taken. Take them right before the restart, not the
  day before.
- "What comes back" is read from configuration, not proven by a boot; see
  [boot-drift](../docs/boot-drift.md#limits). A process that no unit, pm2 app or container starts
  does not come back: the snapshot lists the busy ones and the hand-started ones, not every one.
- `ps`'s `%CPU` is the average over each process's life; see
  [load-by-owner](../docs/load-by-owner.md#limits).
