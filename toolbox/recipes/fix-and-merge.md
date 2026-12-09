<sub>[Toolbox](../README.md) › Recipes</sub>

# fix-and-merge

**A maintainer's fixes onto a contributor's pull request, then into the merge line: push the fix
commits onto the contributor's branch (only when they allow maintainers to edit it; never forced),
post a comment saying what changed and why, and queue the pull request at its new head for the
[merge-line](../flows/merge-line.md) flow. A dry run unless `--apply` comes first.**

## Why it exists

A good contribution needs two small fixes, and asking for them costs the contributor a round trip and
the project a day. Fixing them yourself is quicker, but done by hand it went wrong three ways: a
force-push that lost the contributor's newest commit, fixes pushed with no word on why, and a merge
of the head from before the fixes. This recipe pushes only on top of the head GitHub has, says what
changed in a scanned comment, and queues the exact new head, so the merge line merges what CI tested.

It is a recipe, not a flow: it takes seconds, waits for nothing and keeps no state of its own (the
waiting is the merge line's job).

## What it runs

| Step | Piece | Stops the recipe when |
|---|---|---|
| 1 | [comment-post](../docs/comment-post.md) (check only) | the comment file is empty, or holds a likely secret or an invisible character |
| 2 | [pr-push-fixes](../docs/pr-push-fixes.md) | the contributor does not allow edits, the head moved, nothing to push, or git refuses the push |
| 3 | [comment-post](../docs/comment-post.md) `--note` | (it posts the comment, with the new head) |
| 4 | the queue file | (it appends `NUMBER NEW_HEAD`, unless that line is there already) |

The comment is checked before the push, so a comment that cannot be posted stops everything. Without
`--apply`, steps 2 to 4 print what they would do.

## Usage

```text
recipes/fix-and-merge.sh NUMBER WORKTREE CHANGES_FILE QUEUE_FILE            dry run
recipes/fix-and-merge.sh --apply NUMBER WORKTREE CHANGES_FILE QUEUE_FILE
```

| Setting | What it does |
|---|---|
| `NUMBER` | The pull request. |
| `WORKTREE` | A checkout of the pull request's head with your fix commits on top. |
| `CHANGES_FILE` | The comment: what you changed and why. |
| `QUEUE_FILE` | The merge line's queue (`NUMBER SHA` per line). |
| `REPO` | `owner/name` (default: the current folder's repository). |
| `PUSH_URL` | Where to push (see pr-push-fixes). |

The merge line then needs the pull request's stamp in its stamps folder (`STAMPS/NUMBER.md`), and
merges once CI is green on the new head.

## Walkthrough

A real dry run on an open pull request of this repository (its name replaced by `owner/repo`), with a
clone of its head and one fix commit on top (never pushed):

```text
$ cat changes-4.md
Thanks for this. I added one blank line at the end of the claims-list page so it ends like the others; nothing else changed.
$ REPO=owner/repo sh toolbox/recipes/fix-and-merge.sh 4 ../demo-fix changes-4.md queue.txt
1. Is the comment ready to post? (checked before pushing, so a bad comment stops everything)
2. Push the fixes onto the contributor's branch (only if they allow edits; never forced).
#4: would push 1 commit(s) onto owner/repo:toolbox-b3-pr-intake (f1b5750bb561..9ae9856ea21d)
  9ae9856ea21d Docs: one more blank line (a demonstration fix, never pushed)
Add --apply to push.
3. Post the comment.
#4: would post this comment (add --apply to post it):
---
Thanks for this. I added one blank line at the end of the claims-list page so it ends like the others; nothing else changed.

Pushed onto this branch by a maintainer; the head is now 9ae9856ea21d7a0ac641227454291218eb4f8038.
---
4. Queue it for the merge line at the new head.
would append to queue.txt: 4 9ae9856ea21d7a0ac641227454291218eb4f8038 (add --apply)
The merge line merges it once CI is green on 9ae9856ea21d7a0ac641227454291218eb4f8038, with its stamp (STAMPS/4.md).
$ echo $?
0
```

## What it touches

- Reads: the pull request, the worktree, the comment file, the queue file.
- Changes, only with `--apply`: the contributor's branch (one push, never forced), one comment, one
  line appended to the queue file.
- Calls: `gh` and `git`, through the pieces; `git rev-parse` for the new head.

## Exit codes

`0` done (or the dry run passed every check); `1` refused (bad comment, no permission, head moved,
nothing to push); `2` bad command line; `4` `gh` or `git` failed.

## Limits

- It does not merge. The merge line does, through [merge-pinned](merge-pinned.md).
- When the contributor does not allow edits, the recipe stops at step 2 and says so: ask them, or open
  your own pull request with their commits.
