<sub>[Toolbox](../README.md) › CI</sub>

# ci-cancel

**Cancel the CI runs it is given. A dry run unless you add `--apply`.**

## Why it exists

Cancelling is the one step of queue cleaning that changes something, so it is a piece of its own
that does only that, prints every run it touches with the reason it was picked, and waits for an
explicit `--apply`. The choice of what to cancel stays with [ci-stale-runs](ci-stale-runs.md) (or
your own selection), and you can read that list before anything happens.

## Usage

```text
<run records> | python toolbox/components/ci-cancel.py [--apply] [--repo OWNER/NAME]
python toolbox/components/ci-cancel.py --run ID [--run ID ...] [--apply] [--repo OWNER/NAME]
```

| Option | What it does |
|---|---|
| (standard input) | Run records, usually from [ci-stale-runs](ci-stale-runs.md). A `"reason"` field is printed with each run. |
| `--run ID` | A run id instead (repeat for several). |
| `--apply` | Really cancel. Without it, the piece prints what it would cancel and changes nothing. |
| `--repo OWNER/NAME` | The GitHub repository. |

A run that already finished is skipped and said so. So is a run that finishes between the list and
the cancel: GitHub refuses to cancel it, ci-cancel looks at the run again, and reports "it finished
before it could be cancelled" instead of failing. Any other refusal (no access, say) stops with exit
code 4.

**Careful:** it cancels whatever it is given. `ci-queue.py | ci-cancel.py --apply` would cancel every
unfinished run of the repository. Keep a selecting piece in between.

## Examples

Real dry run against a public repository (branch names replaced; nothing was cancelled):

```text
$ python toolbox/components/ci-queue.py --repo owner/repo | python toolbox/components/ci-stale-runs.py --repo owner/repo | python toolbox/components/ci-cancel.py --repo owner/repo
would cancel run 47899713451 Code Scanning on topic-c: replaced: #15253 is now at 5dba1e4d1352
would cancel run 47899713679 Code Scanning on topic-b: replaced: #15252 is now at 93100a995e86
would cancel run 47899708158 Unit and Integration Tests on topic-a: replaced: #15248 is now at b569a028134e
3 run(s) would be cancelled. Add --apply to cancel them.
```

With `--apply`, each line reads `cancelled run ...` instead.

## What it touches

- Reads: standard input, or each `--run`.
- Changes, only with `--apply`: `POST repos/OWNER/NAME/actions/runs/ID/cancel` for each unfinished
  run. Needs write access to the repository's Actions.
- Calls: `gh`.

## Exit codes

`0` done, `2` bad command line, `4` `gh` failed or bad input.

## Limits

- A cancel is asynchronous: GitHub may take a few seconds to stop the run.
- A cancelled run can be started again from GitHub's page; it is not lost.
