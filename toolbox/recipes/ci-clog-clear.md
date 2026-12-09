<sub>[Toolbox](../README.md) › Recipes</sub>

# ci-clog-clear

**How clogged are the runners, and by what? Counts the unfinished runs (queued, running, waiting),
lists the runs nobody needs any more (of merged or closed pull requests, of replaced heads), and
cancels those with `--apply`. Never a run of an open pull request's current head, never the main
branch's.**

## Why it exists

After a busy day of merges, the runners held dozens of runs for pull requests already merged and
for commits already replaced, for hours, while the run the next merge needed waited behind them.
The first thing to see is the size of the clog (how many runs wait for a runner, how many hold
one); then which of them can go. It is a recipe, not a flow: it does not wait and keeps no state.
The choosing and the cancelling are the [cancel-stale](cancel-stale.md) recipe's, unchanged; this
adds the counts around it and keeps the main branch out of reach by name.

## What it runs

1. [ci-queue](../docs/ci-queue.md) `--format text`: the unfinished runs, counted by status, then by
   branch.
2. [cancel-stale](cancel-stale.md) with `--keep <main branch>`: ci-queue | ci-stale-runs |
   ci-cancel. [ci-stale-runs](../docs/ci-stale-runs.md) picks only `pull_request` runs whose pull
   request is merged or closed, or has a newer head; pushes, schedules and manual starts (the main
   branch's own runs) are never picked, and neither is a run on a branch named like the main branch.
3. With `--apply`, ci-queue again: the queue after cancelling.

## Usage

```text
recipes/ci-clog-clear.sh                          the counts, and what it would cancel
recipes/ci-clog-clear.sh --apply                  cancel them, then count again
recipes/ci-clog-clear.sh --keep merge-train       never touch that branch's runs either
DEFAULT_BRANCH=trunk recipes/ci-clog-clear.sh     the main branch's name (default main)
```

| Setting | What it does |
|---|---|
| `--apply` | First argument only. Without it, nothing is cancelled. |
| `--keep BRANCH` | More branches whose runs are never picked (passed to ci-stale-runs). |
| `REPO` | `owner/name` (default: the current folder's repository). |
| `DEFAULT_BRANCH` | The main branch's name (default `main`). |

## Walkthrough

A real dry run on this repository (no CI workflow, so an empty queue):

```text
$ REPO=owner/repo sh toolbox/recipes/ci-clog-clear.sh
== 1. the queue: unfinished runs, by status and by branch
0 unfinished run(s) on 0 branch(es)
== 2. runs nobody needs (merged or closed pull requests, replaced heads)
nothing to cancel
```

On a busy repository the first line reads like `14 unfinished run(s) on 6 branch(es): 3 in_progress,
11 queued`, and step 2 lists each run it would cancel with its reason (see the
[cancel-stale walkthrough](cancel-stale.md#walkthrough)).

## What it touches

- Reads: the repository's unfinished runs and its open pull requests.
- Changes, only with `--apply`: cancels the runs listed in step 2.
- Calls: `gh`, through the pieces.

## Exit codes

`0` done (also "nothing to cancel"), `2` bad command line, `4` `gh` failed.

## Limits

- The counts of step 1 and the list of step 2 come from two queries a few seconds apart; a run may
  change status in between.
- Cancelling needs write access to the repository's Actions. A run cancelled by mistake can be
  started again with `gh run rerun`.
