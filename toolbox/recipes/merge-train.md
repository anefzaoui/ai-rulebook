<sub>[Toolbox](../README.md) › Recipes</sub>

# merge-train

**Test several reviewed pull requests together in one CI run, then merge each one on its own, at its
pinned head, with its stamp. A dry run unless `--apply` comes first.**

## Why it exists

Ten small pull requests were ready. Merged one by one, each waited for its own CI run on the new
base: most of a day of runner time, and the base kept moving under the ones still waiting. Merged
as one big pull request, they would lose their own history and their own stamps. A train does both:
one CI run on all of them together, then ten separate merges. The danger is in the details. A merge
step once used the list of candidates instead of the list the train really held, and would have
merged pull requests no run had tested. This recipe hands the train's own record from step to step,
and checks each pull request again right before merging it.

## What it runs

| Step | Piece | What happens |
|---|---|---|
| 1 | [train-build](../docs/train-build.md) | Merges each pull request's head onto the base in a temporary worktree, in order. Conflicts only in changelog-like files are resolved by keeping both sides; any other conflict leaves that pull request out. With `--apply`, pushes the result to the train branch. The record goes to `STAMP_DIR/train.jsonl`. |
| 2 | [ci-wait](../docs/ci-wait.md) | Waits for CI on the train's head (the last line of the record). Red or out of time stops the recipe. |
| 3 | [train-holds](../docs/train-holds.md) | For each pull request the train holds: still open, still at the head the train used, and the train branch not moved since. |
| 4 | [merge-at-commit](../docs/merge-at-commit.md), then [comment-stamp](../docs/comment-stamp.md) | Each one merged at its own head, and its stamp posted with a note naming the train. A pull request GitHub refuses stays open for a person; the others go on. |

Without `--apply` the recipe stops after step 1: the train is built and thrown away, nothing is
pushed, and the record shows what it would hold.

## Usage

Run it inside a clean checkout of the repository whose `origin` is the GitHub repository.

```text
recipes/merge-train.sh BRANCH STAMP_DIR NUMBER[@SHA] ...            dry run: build only
recipes/merge-train.sh --apply BRANCH STAMP_DIR NUMBER[@SHA] ...    the whole train
```

| Setting | What it does |
|---|---|
| `BRANCH` | The train branch, rebuilt from scratch each time. Never the base or a common long-lived branch name (train-build refuses those). |
| `STAMP_DIR` | A folder with one stamp per pull request, `NUMBER.md`. The recipe writes `train.jsonl` and `holds.txt` there. |
| `NUMBER[@SHA]` | The pull requests, in merge order. Give `@SHA` (the head you reviewed) for each: a pull request whose head moved is then left out instead of merged. |
| `REPO` | `owner/name` (default: the current folder's repository). |
| `BASE` | The base branch (default `main`). |
| `METHOD` | `squash` (default), `merge` or `rebase`, for each merge. |
| `ALLOW_RED` | A file of `NAME=REASON` lines: failures on the train's CI that may stay red, with their reasons (see [ci-verdict](../docs/ci-verdict.md)). |
| `CI_ARGS` | More [ci-wait](../docs/ci-wait.md) options, split on spaces, such as `--timeout 7200`. |

## Walkthrough

A real dry run, in a fresh partial clone of a public repository whose base branch is `trunk`, with
three open pull requests (names replaced by `owner/repo`):

```text
$ REPO=owner/repo BASE=trunk recipes/merge-train.sh try-train stamps 15294 15288 15296
1. Build the train from the pull requests' heads (conflicting ones are left out).
#15294: in
#15288: in
#15296: in
train e65e5e44b6a8 holds [15294, 15288, 15296]; would push to try-train
Dry run: the train was built and thrown away; nothing was pushed. See stamps/train.jsonl.
With --apply: push it, wait for CI on its head, then merge each pull request it holds.
```

The record it left, one line per pull request and one for the train:

```text
$ cat stamps/train.jsonl
{"number": 15294, "head": "d43363f1b4a2b52cfd3e808bf922d883910c8eda", "held": true, "reason": "merged in"}
{"number": 15288, "head": "2501ebef7da982c91056544cc5264193fc7913e0", "held": true, "reason": "merged in"}
{"number": 15296, "head": "b3d052e0b190981459043914c02e6a135f9876e8", "held": true, "reason": "merged in"}
{"train": "try-train", "base": "trunk", "base_sha": "73e7b01ed3b25f7d21842031e42cee8583410bf3", "head": "e65e5e44b6a85a982fca50a9b57f975981aaf63b", "held": [15294, 15288, 15296], "pushed": false}
```

For a real train, pin each head you reviewed, so a late push is caught at step 1:

```text
$ recipes/merge-train.sh --apply merge-train stamps 15294@d43363f1b4a2 15288@2501ebef7da9 15296@b3d052e0b190
```

Then step 2 waits for CI on the train head it pushed, step 3 writes
`stamps/holds.txt` (one `NUMBER HEAD TRAIN_HEAD` line per pull request still good to merge), and
step 4 merges each one and posts its stamp with a line such as "Tested together with the other pull
requests of branch merge-train at e65e5e44b6a8."

The `--apply` run was not made for this page: it merges other people's pull requests. Its pieces
are covered by tests on local repositories, and train-holds' own doc shows its checks.

## What it touches

- Reads: each pull request, its head commit (fetched by `refs/pull/N/head`, no local branch made),
  the train's CI runs, the stamp files.
- Changes: a temporary worktree, removed at the end. Only with `--apply`: force-pushes the train
  branch, merges the pull requests the train holds, posts one comment on each.
- Calls: `git` and `gh`, through the pieces.

## Exit codes

`0` done (in a dry run: the train was built), `1` a check said no (CI red on the train), `2` bad
command line, `3` CI still pending when `--timeout` ran out, `4` `gh` or `git` failed. A pull request
left out, or refused at merge time, does not stop the others; it is listed and stays open.

## Limits

- The train tests the pull requests together on the base as it was when the train was built. If
  something else is merged into the base while the train's CI runs, the merges land on a base the
  train never tested. Run trains when nothing else merges, or build a new train.
- Only changelog-like files are resolved automatically. Any other conflict leaves the pull request
  out; it needs a person, or a rebase by its author.
- One train at a time per branch name. Two trains pushing the same branch overwrite each other.
