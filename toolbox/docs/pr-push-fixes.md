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

Real dry runs on an open pull request of this repository (its name replaced by `owner/repo`). Its own
checkout has nothing new:

```text
$ python toolbox/components/pr-push-fixes.py 4 --repo owner/repo --worktree . --format text
#4: not pushed: nothing to push: the worktree is at the pull request's head
```

A clone of the pull request's head with one fix commit on top (never pushed):

```text
$ python toolbox/components/pr-push-fixes.py 4 --repo owner/repo --worktree ../demo-fix --format text
#4: would push 1 commit(s) onto owner/repo:toolbox-b3-pr-intake (f1b5750bb561..9ae9856ea21d)
  9ae9856ea21d Docs: one more blank line (a demonstration fix, never pushed)
Add --apply to push.
$ python toolbox/components/pr-push-fixes.py 4 --repo owner/repo --worktree ../demo-fix
{"number": 4, "head_repo": "owner/repo", "branch": "toolbox-b3-pr-intake", "pr_head": "f1b5750bb56169a3fb8f52b3b0515553e294c034", "maintainer_can_modify": false, "new_head": "9ae9856ea21d7a0ac641227454291218eb4f8038", "commits": [{"sha": "9ae9856ea21d7a0ac641227454291218eb4f8038", "subject": "Docs: one more blank line (a demonstration fix, never pushed)"}], "action": "would-push", "reason": null}
```

The branch is in the same repository, so `maintainer_can_modify: false` does not matter. For a fork
with edits not allowed, the record says `"action": "refused"` and why (from the tests):
`the contributor did not allow edits by maintainers: ask them to tick "Allow edits by maintainers",
or open your own pull request with their commits`.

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
