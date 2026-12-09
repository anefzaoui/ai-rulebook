<sub>[Toolbox](../README.md) › Pull requests</sub>

# pr-push-fixes

**Push a maintainer's fix commits onto a contributor's pull request branch, only when the contributor
allows it, and only as a fast-forward of the head GitHub has now. A dry run unless you add
`--apply`.**

## Why it exists

A maintainer fixed two lines in a contributor's pull request by force-pushing a rebased branch: the
contributor's own new commit, pushed a minute before, was gone. Another time the push failed halfway
through a merge night because the contributor had not allowed edits. Checking the permission first
and pushing only on top of the head GitHub has keeps every contributor commit.

## Usage

```text
git fetch origin pull/NUMBER/head && git switch -c fix-NUMBER FETCH_HEAD      then commit your fixes
python toolbox/components/pr-push-fixes.py NUMBER --worktree DIR [--push-url URL] [--repo OWNER/NAME] [--apply] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `NUMBER` | The pull request. |
| `--worktree DIR` | A checkout of the pull request's head with your commits on top, nothing uncommitted. |
| `--push-url URL` | Where to push. Default `https://github.com/<head repo>.git` (your git credentials for GitHub); a remote name works too. |
| `--apply` | Push. Never with force: if the contributor pushed after the look-up, git refuses and nothing is lost. |

It refuses, in this order, when: the pull request is not open; the contributor's repository was
deleted; the branch is in another repository and "Allow edits by maintainers" is off; the worktree
has uncommitted changes; the pull request's head is not in the worktree (fetch it); the worktree's
`HEAD` does not build on that head; there is nothing new to push. A branch in the same repository
needs no permission.

One record: `number`, `head_repo`, `branch`, `pr_head`, `new_head`, `commits` (`sha`, `subject`),
`maintainer_can_modify`, `action` (`would-push`, `pushed`, `refused`), `reason`.

## Examples

WALKTHROUGH

## What it touches

- Reads: the pull request through `gh`; the worktree's history.
- Changes, only with `--apply`: the pull request's branch (one push, never forced).
- Calls: `gh`, `git`.

## Exit codes

`0` pushed (or would be); `1` refused (the record says why); `2` bad command line; `4` `gh` or `git`
failed (a push git rejected because the branch moved is one).

## Limits

- It pushes what the worktree has; it does not check the fixes. Review them like any other change.
- The [fix-and-merge](../recipes/fix-and-merge.md) recipe adds the comment and the merge-line entry.
