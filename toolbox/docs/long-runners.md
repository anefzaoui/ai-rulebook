<sub>[Toolbox](../README.md) › Servers</sub>

# long-runners

**What someone started by hand on a server and left running: old shells and loops, tmux sessions,
transient timers, by age, from saved `ps`, `tmux` and `systemctl` outputs. A check: exit `1` when
one is older than `--older`.**

## Why it exists

- A monitoring loop that an earlier agent session started on a production server ran for 15 days
  after that session ended. Nothing listed it: it was a shell running `curl` and `sleep` in a loop,
  not a service.
- Two operator sessions stayed alive on one server at once, each unaware of the other's changes.

Neither shows in a list of services, pm2 apps or containers. Both show here: a 15-day-old `bash`, a
tmux session created two weeks ago, two sessions attached at the same time. Services that run for
months on purpose (nginx, a database) are not listed; things people start by hand are.

## Usage

```text
ssh host-a ps -eo user:32,pid,pcpu,rss,etimes,comm --no-headers > ps.txt
ssh host-a "tmux ls -F '#{session_created} #{session_attached} #{session_name}'" > tmux.txt
ssh host-a "systemctl show -p Id,Unit,ActiveState,ActiveEnterTimestamp --timestamp=unix '*.timer'" > timers.txt
python toolbox/components/long-runners.py --ps ps.txt --tmux tmux.txt --timers timers.txt --now 2026-12-31T09:00+00:00 --format text
ssh host-a ps -eo user:32,pid,pcpu,rss,etimes,comm --no-headers | python toolbox/components/long-runners.py --older 7d
```

| Option | What it does |
|---|---|
| `--ps FILE` | The saved `ps` text (`-`: standard input, also the default when neither `--tmux` nor `--timers` is given). `etimes` is each process's age in seconds, as of when `ps` ran. |
| `--tmux FILE` | `tmux ls -F '#{session_created} #{session_attached} #{session_name}'` (the creation time as a number: best), or plain `tmux ls`. "no server running" means no sessions. `tmux ls` lists one user's sessions: `--tmux-user USER` says whose. |
| `--timers FILE` | `systemctl show -p Id,Unit,ActiveState,ActiveEnterTimestamp '*.timer'`, with or without `--timestamp=unix` (each timer's start, so its age; inactive timers are skipped), or `systemctl list-timers --all --no-pager` (no start time: see below). |
| `--older DURATION` | At least this old to be listed: `30m`, `24h`, `7d`, `1w2d`, or seconds. Default `24h`; `0` lists everything that counts. |
| `--names REGEX` | Count the records whose name matches (searched), instead of the default kinds. `--names .` counts everything. |
| `--ignore REGEX` | Leave out the records whose name matches (can repeat). |
| `--now TIME` | When the files were taken: ISO 8601 with its offset, or `@SECONDS`. Default: this machine's clock. Without an offset, the server's own wall-clock time (plain `tmux ls` and zone names like `CET` are compared with it). |
| `--format` | `jsonl` (default) or `text`. |

### What counts

Without `--names`:

| Kind | Counts |
|---|---|
| process | A shell or a piece of a loop, by name: `sh`, `bash`, `dash`, `zsh`, `ksh`, `fish`, `csh`, `tcsh`, `sleep`, `watch`, `tail`, `timeout`, `nohup`, `screen`, `tmux`, `tmux: server`, `ssh` (a tunnel), `mosh-server`, `script`. Not `sshd`, not a daemon. |
| tmux | Every session. |
| timer | A transient timer: `run-*.timer`, the names `systemd-run --on-calendar` and `--on-unit-active` give. Not the distribution's timers (`logrotate.timer`). |

A long-lived program that is not in the list (`python3 monitor.py`, a render) is found with
`--names` (`--names 'python3|blender|ffmpeg'`). A shell that a service runs on purpose is left out
with `--ignore`.

## What it reports

One record per long runner, the oldest first: `kind` (`process`, `tmux`, `timer`), `key` (the
process name, session name or timer unit), `age_seconds`, `user` (`null` when the input does not
say), and `pid` (process), `attached` (tmux) or `activates` (timer, the service it starts).

Standard error gets the summary (`N long runner(s) at least 24h old (checked: ...)`; in text mode
it is the last line of standard output) and, when more than one tmux session is attached at once,
a note naming them.

A timer from `list-timers` has no start time, so its age is `null` ("unknown" in text). If it
counts, it is listed and makes the exit code `1`: it cannot be shown to be young. A timer with no
next run (`-` or `n/a` in `NEXT`) will not fire again and is skipped. Use `systemctl show` to get
real ages.

## Examples

Real output on the test fixtures (`toolbox/tests/fixtures/pre-restart-snapshot/`: a made-up server
taken at 2026-12-31 09:00 UTC):

```text
$ cd toolbox/tests/fixtures/pre-restart-snapshot
$ python3 -I ../../../components/long-runners.py --ps ps.txt --tmux tmux.txt --timers timers.txt --now 2026-12-31T09:00:00+00:00 --format text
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
$ echo $?
1
```

What the operator learns: a transient timer and a shell, both 15 days old (left from a session two
weeks ago); a tmux session as old, still attached, while a second one
(`ops-2`, two hours old) is attached too; and a three-day-old session called `render`. The young
`sleep` (42 seconds) and the two-hour-old shell are not listed. Who started them, and whether they
may stop, is for their owner to say; this piece stops nothing.

By name, for programs that are not shells:

```text
$ python3 -I ../../../components/long-runners.py --ps ps.txt --names 'blender|node' --older 2d
{"kind": "process", "key": "node", "age_seconds": 1209600, "user": "app-user", "pid": 3010}
{"kind": "process", "key": "node", "age_seconds": 1209600, "user": "app-user", "pid": 3011}
{"kind": "process", "key": "node", "age_seconds": 1209600, "user": "app-user", "pid": 3012}
{"kind": "process", "key": "node", "age_seconds": 1209600, "user": "app-user", "pid": 3013}
{"kind": "process", "key": "blender", "age_seconds": 259200, "user": "ops", "pid": 5010}
5 long runner(s) at least 2d old (checked: 28 process(es))
```

## What it touches

- Reads: standard input or the files named.
- Changes: nothing. Calls: nothing. No network. It never runs `ps`, `tmux` or `systemctl` itself,
  never reads command lines (a `ps` line that looks like one, longer than a process name with
  spaces or holding ` -`, `=` or ` /`, is refused, and not printed), and never
  stops or kills anything.

## Exit codes

`0` no long runner; `1` a long runner; `2` bad command line (a bad `--older`, `--now` or regex, two
inputs on standard input); `4` bad input (a line that cannot be read, an unreadable file, or no
process, session or timer at all).

## Limits

- Ages from `ps` are as of when `ps` ran; tmux and timer ages are measured against `--now`. For
  files taken earlier, pass the time they were taken, with the server's offset.
- Names only, by design: a `bash` that runs a loop and a `bash` someone left at a prompt look the
  same. Both are worth a question before a restart.
- `tmux ls` sees only the sessions of the user who runs it (and of one socket). Take it per user.
- A loop started under `nohup`, `setsid` or `screen` shows as its shell or its tool, by name;
  one written in another language (`python3`, `node`) needs `--names`.
