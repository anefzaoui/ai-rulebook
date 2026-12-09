<sub>[Toolbox](../README.md) › Git</sub>

# pr-sync

**Bring a pull request's branch up to date by merging the main branch into it, in a worktree you
name. Conflicts in append-only files (changelogs, roadmaps) are resolved by keeping both sides; any
other conflict is refused and nothing changes. A dry run unless you add `--apply`.**

## Why it exists

A merge script did two jobs: sync a pull request with the main branch, then merge it. One night only
the first job was needed, and it had to be cut out of the script by hand. Syncing is its own job: it
is how a stale pull request gets a fresh CI run on today's base, and how a changelog conflict is
fixed without a person, while a conflict in code still goes to one.

## Usage

```text
python toolbox/components/pr-sync.py --worktree DIR [--base REF] [--fetch] [--allow PATTERN ...] [--apply] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `--worktree DIR` | The checkout of the pull request's branch. Must be on a branch, with no uncommitted changes to tracked files and no merge in progress. Nothing outside it is touched. |
| `--base REF` | What to merge in. Default `origin/main`. |
| `--fetch` | Fetch the base first (`git fetch REMOTE BRANCH`; the base must be `REMOTE/BRANCH`). This updates the remote-tracking branch even in a dry run: the only change a dry run makes, and only when asked. |
| `--allow PATTERN` | One more file-name pattern that counts as append-only (repeat). Built in: names starting with CHANGELOG, CHANGES, HISTORY, NEWS or ROADMAP (the same rule as [keep-both-sides](keep-both-sides.md), from `lib/appendonly.py`). |
| `--apply` | Merge, resolve, commit. Without it, the piece only says what it would do. |

Steps: is the branch behind the base? If not, `up-to-date`. Which files would conflict? Asked of
`git merge-tree`, which touches no file. Any conflict outside an append-only file: `refused`, with or
without `--apply`. Otherwise, with `--apply`: `git merge` at the base commit seen a moment ago,
[keep-both-sides](keep-both-sides.md) on the conflicted files, a check that no conflict is left and
that the conflicts are exactly the ones foreseen (if not, the merge is aborted), and the merge commit.
It never pushes: run the [pre-push](../recipes/pre-push.md) recipe, then push yourself.

One record: `worktree`, `branch`, `base`, `base_sha`, `head`, `behind` (commits), `conflicts`,
`keep_both`, `refused`, `action` (`up-to-date`, `would-merge`, `merged` or `refused`), `new_head`,
`dry_run`, and `reason` when refused.

## Examples

Real runs on a throwaway clone of this repository, with two demo branches made three commits behind
`origin/main` (the worktree path is shortened). A branch that edits a line next to one `origin/main`
changed:

```text
$ python toolbox/components/pr-sync.py --worktree /work/demo-clone
{"worktree": "/work/demo-clone", "branch": "demo-conflict", "base": "origin/main", "base_sha": "124a2d9c65a9dd033b34558eec72cbae0ba58d58", "head": "edcd2affa3b25cc777d1257ae8e48c3bc4af2f81", "behind": 3, "conflicts": ["agents/roles/triager.md"], "keep_both": [], "refused": ["agents/roles/triager.md"], "action": "refused", "new_head": null, "dry_run": true, "reason": "a conflict that is not in an append-only file needs a person"}
$ python toolbox/components/pr-sync.py --worktree /work/demo-clone --apply --format text
demo-conflict: refused, a conflict that is not in an append-only file needs a person (agents/roles/triager.md)
$ echo $?
1
$ git log --oneline -1
edcd2af demo: an edit main also touches
```

A branch with a clean change, then the same with `--apply`, then once more:

```text
$ python toolbox/components/pr-sync.py --worktree . --format text
demo-clean: would merge origin/main (124a2d9c65a9, 3 commit(s) behind). Add --apply to merge.
$ python toolbox/components/pr-sync.py --worktree . --apply --format text
demo-clean: merged origin/main (124a2d9c65a9); new head 344793e237a9
$ git log --oneline -2
344793e Merge origin/main (124a2d9c65a9) into demo-clean
fff05f6 demo: a clean change
$ python toolbox/components/pr-sync.py --worktree . --format text
demo-clean: already contains origin/main (124a2d9c65a9)
```

With `--config` (resolvers, take-theirs files) and `--no-commit`, a caller such as the merge-line
flow can run its own steps between the merge and the commit. The record then says
`"action": "merged-not-committed"`, with `"resolvers": {"name": [files]}` and `"take_theirs": [...]`.
A code conflict reads `"reason": "code conflict, left for a human: ..."`.

## What it touches

- Reads: the worktree's history.
- Changes, only with `--apply`: the worktree's branch (one merge commit) and files. With `--fetch`:
  the base's remote-tracking branch.
- Calls: `git` (`merge-tree --write-tree` needs git 2.38 or newer) and keep-both-sides. Network only
  with `--fetch`.

## Exit codes

`0` up to date, merged, or would merge; `1` refused (a conflict outside an append-only file, a
worktree that is not ready); `2` bad command line; `4` git failed, or the merge did not go as
foreseen (it was aborted; nothing changed).

## Limits

- After a merge, generated files may be stale: [regenerate-after-merge](regenerate-after-merge.md)
  is the next step.
- It runs the commit hooks of the repository, as any `git commit` does.
