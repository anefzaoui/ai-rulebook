<sub>[Toolbox](../README.md) › Servers</sub>

# wait-until

**Run one command again and again until it shows the state you wait for: its output matches, it
exits 0, or a line is gone. Never longer than `--timeout`, and one record at the end that says what
was seen.**

## Why it exists

One session wrote 29 "wait for ..." loops by hand, each a little different, and four
`sleep N; ssh ...` calls were blocked by the harness. A guessed sleep is wrong both ways: too short
and the next step runs early, too long and time is lost, and neither says what was true at the end.
The rulebook's common rule is to wait on a state, not on a process name or a clock: the site answers
200, the server accepts SSH, the queue is empty. This piece does that the same way every time, with a
hard time limit, and leaves one short record instead of a scroll of loop output.

## What it runs

Only the command you give it after `--`, as a list of arguments, never through a shell, exactly as
[flaky-test-hunt](../flows/flaky-test-hunt.md) runs its test command. Pipes, `&&`, globs and `$VAR`
mean nothing here: put them in a script and give it the script. The command runs with standard input
closed, so it cannot sit waiting for a password, and it does whatever it does: give it a read-only
check.

The piece itself opens no network connection. When the command is `curl` or `ssh`, the network is
the command's, chosen by the operator who wrote it, not this piece's.

## Usage

```text
python toolbox/components/wait-until.py --timeout DURATION (--match REGEX | --until-exit-0 | --until-absent REGEX)
    [--every SECONDS] [--attempt-timeout DURATION] [--stderr] [--cwd DIR] [--format jsonl|text] -- COMMAND [ARG ...]
```

| Option | What it does |
|---|---|
| `--timeout DURATION` | Required. How long to wait in all: seconds (`90`) or `30s`, `10m`, `2h`, `1h30m`. One last attempt is made at the deadline, so the wait ends at most one `--attempt-timeout` after it. |
| `--match REGEX` | Done when the output matches (a Python regex searched in the whole output; `^` and `$` match at each line) and the command exited 0. |
| `--until-exit-0` | Done when the command exits 0. Errors are tried again. |
| `--until-absent REGEX` | Done when the output does not match (true at once if it never did) and the command exited 0. |
| `--stderr` | Look at standard error too, with `--match` or `--until-absent`. |
| `--every SECONDS` | Time between attempts (default 10). The last pause is cut short to end at the deadline. |
| `--attempt-timeout DURATION` | Stop one attempt after this long (default `60s`). A stopped attempt gave no answer: it counts as "not yet" and is tried again, whatever the goal. |
| `--cwd DIR` | Where the command runs. A folder that does not exist is a bad command line (exit `2`). |
| `--format` | `jsonl` (default): the record. `text`: one line. |

Exactly one goal is required. Progress goes to standard error, one line per attempt (its number,
exit code, match or not, seconds), never the output.

The record:

| Field | What it holds |
|---|---|
| `done` | `true` when the goal was met. |
| `attempts` | How many times the command ran. |
| `seconds` | From the first attempt to the end. |
| `last_exit` | The last attempt's exit code; `null` when it was stopped or could not start. |
| `matched` | Whether the last output matched the regex; `null` with `--until-exit-0` or after a stopped attempt. |
| `last_line` | The line that matched, or else the last non-blank line it looked at (standard error's when the command printed nothing else), cut to 200 characters. |
| `reason` | `matched`, `exited 0`, `no longer matches`, `timed out after N s`, why it stopped on an error, or why the command could not start. |

The whole output is never printed, and neither is the environment. A command that prints a secret on
its last line would still put it in `last_line`: point it at a check that prints states, not
credentials.

### Why an error is not retried

With `--match` or `--until-absent`, a command that exits with an error stops the wait at once (exit
`4`). An error there usually means the check itself is broken: a typo in a unit name, a host name that
does not resolve, permission denied, "command not found" on the far side. Asking the same broken
question for two hours turns a mistake you could fix in a minute into a time-out that looks like
"the server is slow". When failing until ready *is* the signal (`curl -f` against a site that still
returns 502, `ssh` to a server that is still booting), say so with `--until-exit-0`, and the errors
are the "not yet" you wait through.

## Examples

A site that should come back with a 200 after a deploy, with a command the operator chose (real run;
`curl -f` turns any 4xx or 5xx into an error, so `--until-exit-0` is the goal):

```text
$ python3 -I toolbox/components/wait-until.py --timeout 2m --every 10 --until-exit-0 -- curl -fsS -o /dev/null https://example.org/
wait-until: attempt 1, exit 0, 0 s
{"done": true, "attempts": 1, "seconds": 0.2, "last_exit": 0, "matched": null, "last_line": "", "reason": "exited 0"}
$ echo $?
0
```

The same against a page that keeps answering 404, with a short limit: the error line is kept,
the output is not.

```text
$ python3 -I toolbox/components/wait-until.py --timeout 4s --every 2 --until-exit-0 --format text -- curl -fsS -o /dev/null https://example.org/no-such-page
wait-until: attempt 1, exit 56, 1 s
wait-until: attempt 2, exit 56, 3 s
wait-until: attempt 3, exit 56, 4 s
TIMED OUT after 3 attempt(s), 4.2 s; last exit 56; last line: curl: (56) The requested URL returned error: 404
$ echo $?
3
```

A server that should accept SSH again after a provider's maintenance. `BatchMode=yes` makes ssh fail
instead of asking for a password, `ConnectTimeout=5` keeps one attempt short; exit 255 ("connection
refused", "timed out") is the "not yet" it waits through:

```text
python3 -I toolbox/components/wait-until.py --timeout 15m --every 20 --until-exit-0 -- \
    ssh -o BatchMode=yes -o ConnectTimeout=5 host true
```

A service's status (here a stand-in script that says `activating` three times, then `active`; real
run):

```text
$ python3 -I toolbox/components/wait-until.py --timeout 1m --every 2 --match '^active$' -- python3 app-status.py
wait-until: attempt 1, exit 0, no match, 0 s
wait-until: attempt 2, exit 0, no match, 2 s
wait-until: attempt 3, exit 0, no match, 4 s
wait-until: attempt 4, exit 0, matches, 6 s
{"done": true, "attempts": 4, "seconds": 6.1, "last_exit": 0, "matched": true, "last_line": "active", "reason": "matched"}
```

For a real unit, wait on the exit code instead: `systemctl is-active` exits 3 while the unit is
`inactive` or `activating`, and with `--match` that error stops the wait at once. `--quiet` prints
nothing; exit 0 is the answer:

```text
python3 -I toolbox/components/wait-until.py --timeout 2m --until-exit-0 -- systemctl is-active --quiet app.service
```

A broken check stops at once instead of waiting out the hour:

```text
$ python3 -I toolbox/components/wait-until.py --timeout 1h --match '^active$' -- cat no-such-state-file
wait-until: attempt 1, exit 1, no match, 0 s
{"done": false, "attempts": 1, "seconds": 0.0, "last_exit": 1, "matched": false, "last_line": "cat: no-such-state-file: No such file or directory", "reason": "exited 1: an error is not retried unless the goal is --until-exit-0"}
$ echo $?
4
```

An attempt that hangs is stopped and tried again; the last attempt is made at the deadline (real run):

```text
$ python3 -I toolbox/components/wait-until.py --timeout 30s --every 5 --attempt-timeout 2s --until-exit-0 --format text -- python3 -c 'import time; print("connecting", flush=True); time.sleep(10)'
wait-until: attempt 1, stopped (attempt timeout), 2 s
wait-until: attempt 2, stopped (attempt timeout), 9 s
wait-until: attempt 3, stopped (attempt timeout), 16 s
wait-until: attempt 4, stopped (attempt timeout), 23 s
wait-until: attempt 5, stopped (attempt timeout), 30 s
TIMED OUT after 5 attempt(s), 30.1 s; last exit -; last line: connecting
```

Until the mail queue holds nothing for one domain (`mailq` exits 0 either way):

```text
python3 -I toolbox/components/wait-until.py --timeout 30m --every 60 --until-absent '@example\.org' -- mailq
```

## What it touches

- Reads and changes: nothing of its own.
- Calls: only the command after `--`, without a shell, with standard input closed. No network of its
  own; the command's network is the command's.

## Exit codes

`0` the goal was met, `2` bad command line (no `--`, no goal or two, a bad duration or regex, a
number that is not finite such as `--every nan`, a `--cwd` that is not a folder), `3` the
time ran out, `4` the command could not be started, or it exited with an error while the goal was not
`--until-exit-0`.

## Limits

- One command, one goal. Two states at once ("200 and the new version string") are one script that
  checks both, given as the command.
- Attempts are one after the other, `--every` seconds after the previous one ended, so a slow command
  makes the attempts sparser.
- It sees what the command prints. A state the command cannot print (a page that answers 200 with an
  error inside it) needs a command that looks deeper, for example `curl -sS URL` with
  `--match 'version 2\.4'`. Leave out `-f` there: with it, a `502` while the site is still down is an
  error, and an error stops a `--match` wait at once (a refused connection still does).
