<sub>[Toolbox](../README.md) › Pull requests</sub>

# pr-retarget

**Point a pull request at another base branch, optionally only when it is still on the one you
expect. A dry run unless you add `--apply`.**

## Why it exists

In a stack of pull requests, each one's base is the branch below it. When the bottom one is merged,
the next one must point at the main branch before its CI runs again: otherwise the run tests it
against a branch that is already merged, and a workflow limited to pull requests into the main
branch does not run at all. GitHub retargets by itself only when the merged branch is deleted. The
`--from` check keeps a script from retargeting a pull request that someone already moved.

## Usage

```text
python toolbox/components/pr-retarget.py NUMBER --base BRANCH [--from BRANCH] [--repo OWNER/NAME]
    [--format jsonl|text] [--apply]
```

| Option | What it does |
|---|---|
| `--base BRANCH` | The new base. |
| `--from BRANCH` | Refuse unless the current base is this branch. |
| `--apply` | Really change the base (`PATCH repos/OWNER/NAME/pulls/N`). |

One record: `number`, `old_base`, `new_base`, `action` (`would-retarget`, `retargeted`, `already`,
`refused`), `reason`, `dry_run`.

## Examples

See the pull request that added this piece for a real dry run. A refusal, in the text format:

```text
$ python toolbox/components/pr-retarget.py 8 --base main --from feature-b --apply --format text
#8: refused feature-a -> main, its base is feature-a, not feature-b
```

## What it touches

- Reads: the pull request. Changes, only with `--apply`: its base branch. Calls: `gh`.

## Exit codes

`0` retargeted, would retarget, or already there; `1` refused (closed, or not on `--from`); `2` bad
command line; `4` `gh` failed (GitHub refuses a base that does not exist).

## Limits

- Changing the base does not start a `pull_request` run by itself (the event type is `edited`,
  which most workflows do not listen to). Push after retargeting, as the
  [stacked-merge](../flows/stacked-merge.md) flow does.
