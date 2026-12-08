<sub>[Toolbox](../README.md) › Recipes</sub>

# cancel-stale

**Cancel the CI runs nobody needs any more: runs for commits a pull request has replaced, and runs
for pull requests that were merged or closed. A dry run unless `--apply` comes first.**

## Why it exists

An agent pushed five fixes to its pull request in an hour. Each push started the full CI matrix, and
GitHub ran all five to the end, though only the last could ever be merged. The merge queue's own run
waited behind them for most of an afternoon. GitHub can cancel older runs by itself (`concurrency`
in the workflow), but many workflows don't set it, and you may not own them. This recipe finds the
runs whose result can no longer matter and cancels them, after showing you the list.

## What it runs

```text
ci-queue  |  ci-stale-runs [--keep BRANCH ...]  |  ci-cancel [--apply]
```

1. [ci-queue](../docs/ci-queue.md) lists every run that is queued, waiting or in progress.
2. [ci-stale-runs](../docs/ci-stale-runs.md) keeps only `pull_request` runs whose pull request now
   has another head, or is no longer open, and gives the reason for each. Pushes to branches,
   scheduled runs and anything on a `--keep` branch are never picked.
3. [ci-cancel](../docs/ci-cancel.md) prints what it would cancel; with `--apply` it cancels them.

## Usage

```text
recipes/cancel-stale.sh                         dry run: lists what it would cancel
recipes/cancel-stale.sh --keep merge-train      never touch that branch's runs
recipes/cancel-stale.sh --apply                 cancel them
```

| Setting | What it does |
|---|---|
| `--apply` | First argument only. Without it, nothing is cancelled. |
| `--keep BRANCH` | Passed to ci-stale-runs; may be given more than once. |
| `REPO` | `owner/name` (default: the current folder's repository). |

## Walkthrough

A real dry run on a busy public repository (its name replaced by `owner/repo`, and the branch names
by neutral ones):

```text
$ REPO=owner/repo recipes/cancel-stale.sh
would cancel run 47899713451 Code Scanning on feature-auth-cmd: replaced: #15253 is now at 5dba1e4d1352
would cancel run 47899713679 Code Scanning on feature-identity-store: replaced: #15252 is now at 93100a995e86
would cancel run 47899708158 Unit and Integration Tests on feature-authresolve: replaced: #15248 is now at b569a028134e
3 run(s) would be cancelled. Add --apply to cancel them.
```

Three runs were still going for commits their pull requests had already replaced. Their results
can't change anything: a merge reads CI on the current head. With `--apply` the same three would be
cancelled and listed as such.

The `--apply` run was not made for this page: the repository is someone else's. ci-cancel's
`--apply` is covered by tests with a faked `gh`.

## What it touches

- Reads: the repository's unfinished runs, and each one's pull request.
- Changes, only with `--apply`: cancels the runs listed.
- Calls: `gh`, through the pieces.

## Exit codes

`0` done (including "nothing to cancel"), `2` bad command line, `4` `gh` failed. A run that finished
between the list and the cancel is reported as such and skipped; it is not an error.

## Limits

- Only `pull_request` runs are judged. A push run on a branch with no pull request is left alone:
  it may be someone's check before opening one.
- Cancelling needs write access to the repository's Actions.
- A run cancelled by mistake can be started again from its page, or with `gh run rerun`.
