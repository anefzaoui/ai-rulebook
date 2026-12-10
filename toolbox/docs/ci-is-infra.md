<sub>[Toolbox](../README.md) › CI</sub>

# ci-is-infra

**Sort failed jobs: does each one look like a broken runner or network, or like a real failure?**

## Why it exists

The rule is "no rerun until green": rerunning a red job until it passes hides flaky tests and real
bugs behind a green tick. The one exception is a failure of the infrastructure (a download cut off
halfway, a package mirror answering 503, a runner that lost contact), which may be rerun once, said as
such. People and agents judged that case by case and unevenly: one rerun a real race condition
"because it looked like a timeout", another spent an hour debugging a full disk. The shapes of
infrastructure failures are few and stable, so a script sorts them first and a person confirms.

## Usage

```text
<job records with error lines> | python toolbox/components/ci-is-infra.py [--pattern "REGEX=NAME" ...] [--format jsonl|text]
```

It reads what [ci-log-errors](ci-log-errors.md) prints, and adds `"infra": true|false` and a
`"reason"` to each record.

| Option | What it does |
|---|---|
| `--pattern "REGEX=NAME"` | One more infrastructure shape of your own (repeat for several), such as your own mirror's timeout. |
| `--format` | `jsonl` (default) or `text` (`INFRA` or `REAL?` per job). |

Built-in shapes: download cut off (`Premature EOF`, `unexpected EOF`, connection reset); network
timeout; name resolution failure; rate limit (including `429`); server errors `500`, `502`, `503`,
`504`; runner lost (lost communication, shutdown signal); disk full. Matching ignores case. An
error line's `"before"` lines (the step's last lines above a generic `exit code 1`) are matched too,
and printed as `(above)` lines in the text format: a `curl: (56) Connection reset by peer` there is
the cause, the exit code only its echo.

## Examples

Real output for a public repository's failed test job (a real test failure):

```text
$ python toolbox/components/ci-failed-jobs.py --run 47585754134 --repo owner/repo | python toolbox/components/ci-log-errors.py --repo owner/repo --max 8 | python toolbox/components/ci-is-infra.py --format text
REAL? Unit and Integration Tests / build (windows-latest): no known infrastructure shape in its error lines
$ echo $?
1
```

If every job looks like infrastructure, hand them to [ci-rerun-once](ci-rerun-once.md):

```sh
... | python toolbox/components/ci-is-infra.py > infra.jsonl && python toolbox/components/ci-rerun-once.py < infra.jsonl
```

## What it touches

- Reads: standard input only. Changes nothing. Calls nothing. No network.

## Exit codes

`0` every failed job looks like infrastructure; `1` at least one looks real or unknown, or the input
held no job at all; `2` bad command line; `4` the input was not JSON Lines.

## Limits

- It is a first sort, not a ruling. A test that fails because a server it depends on times out
  looks like infrastructure and may be a real bug in your retry logic. Read the lines before you
  rerun anything.
- It only sees the lines [ci-log-errors](ci-log-errors.md) kept. If the infrastructure message is
  not among them, add its shape there too with `--pattern`.
- A run that failed as a whole, with no job and no log (a broken workflow file, a run GitHub refused
  to start), is never called infrastructure: it says "read the run page", because there is nothing
  to judge.
