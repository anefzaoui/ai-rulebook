<sub>[Toolbox](../README.md) › Pull requests</sub>

# pr-push

**Push a worktree's commit to a pull request's own branch, never forced. A pull request from a fork
gets the push in the fork, only if its author lets maintainers edit it. A dry run unless you add
`--apply`.**

## Why it exists

A merge line that syncs pull requests with the main branch has to push each sync to the pull
request's branch, and some of those branches live in forks. Doing it by hand went wrong both ways: a
sync pushed to the base repository made a second branch nobody reviewed, and a force-push to "fix" a
rejected push threw away the author's newest commit. This push goes to the right place, only adds
commits on top of the pull request's head, and says so when it cannot.

## Usage

```text
python toolbox/components/pr-push.py NUMBER --worktree DIR [--remote NAME] [--push-url TEMPLATE]
    [--repo OWNER/NAME] [--format jsonl|text] [--apply]
```

| Option | What it does |
|---|---|
| `NUMBER` | The pull request. |
| `--worktree DIR` | The checkout whose `HEAD` is pushed. |
| `--remote NAME` | The remote of the base repository, for branches that live there (default `origin`). |
| `--push-url TEMPLATE` | A fork's URL, `{repo}` standing for `OWNER/NAME` (default `https://github.com/{repo}.git`). |
| `--apply` | Really push. Without it, the piece says where and what it would push. |

The checks, in order: the pull request is open; the destination (its own repository, or a fork that
allows edits by maintainers); the worktree's `HEAD` contains the pull request's current head (a
fast-forward). Then, with `--apply`, a plain `git push DESTINATION HEAD:refs/heads/BRANCH`: if the
branch moved in the meantime, git refuses, and so does the piece.

One record: `number`, `branch`, `head_repo`, `to`, `old_head`, `new_head`, `action`
(`would-push`, `pushed`, `up-to-date`, `refused`), `reason`, `dry_run`.

## Examples

See the pull request that added this piece for a real dry run against that pull request. The
shapes, from the tests:

```text
{"number": 7, "branch": "topic", "head_repo": "owner/repo", "to": "origin", "old_head": "...", "new_head": "...", "action": "would-push", "reason": null, "dry_run": true}
{"number": 7, ..., "action": "refused", "reason": "it comes from the fork someone/repo, which does not allow edits by maintainers"}
{"number": 7, ..., "action": "refused", "reason": "HEAD does not contain the pull request's head 2b1f...: it moved, or the worktree was made from another commit (never forced)"}
```

## What it touches

- Reads: the pull request (`gh api repos/OWNER/NAME/pulls/N`), the worktree's history.
- Changes, only with `--apply`: the pull request's branch (commits pushed on top).
- Calls: `gh`, `git`. Network: `gh`, and `git push` with `--apply`.

## Exit codes

`0` pushed, would push, or already there; `1` refused; `2` bad command line; `4` `gh` or `git` failed.

## Limits

- Pushing to a fork needs your credentials to work for that URL (`gh auth setup-git`, or a
  `--push-url` with SSH).
- A fork's branch protection, if any, still applies; GitHub's refusal comes back as a refusal.
