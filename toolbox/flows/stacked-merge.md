<sub>[Toolbox](../README.md) › Flows</sub>

# stacked-merge

**Merge a stack of pull requests (each one's branch built on the one below) bottom first, each at
its pinned head, without force-pushing anyone's branch. A dry run unless you add `--apply`.**

## Why it exists

A feature split into reviewable steps makes a stack: the second pull request is based on the first
one's branch, the third on the second's. When the bottom one was squash-merged, the next one's
branch still held the bottom's original commits. Its diff showed both changes, and merging the main
branch into it conflicted on every line both had touched, because git saw the squash commit and the
original commits as two different changes. The usual fix, a rebase and a force-push, rewrites the
author's branch under them, and anyone else's checkout of it.

This flow records instead a merge commit whose tree is the main branch plus the pull request's own
change. Git computes it with the lower pull request's pinned head as the merge base, so the
lower commits count as merged (they are, as the squash commit). The commit's first parent is the
pull request's pin, so the push is a fast-forward: nobody's work is replaced, and the pull request's
diff against the main branch is its own change again.

## What it runs

1. The stack check ([pr-head](../docs/pr-head.md)): each pull request open, at its pin, the bottom
   one based on the main branch and each other one on the branch below it; every one has a stamp.
2. With `--apply`, [lock-take](../docs/lock-take.md) `merge-line --wait`: no merge line or train
   merges meanwhile.
3. The bottom one: [ci-wait](../docs/ci-wait.md) on its pin,
   [merge-at-commit](../docs/merge-at-commit.md) there (squash by default),
   [comment-stamp](../docs/comment-stamp.md).
4. Each next one:
   1. `git fetch` the main branch (now with the squash commit of the one below);
   2. `git merge-tree --write-tree --merge-base=<the lower pin's merge base with this pin>` of the
      main branch and this pin; a conflict stops the stack here;
   3. `git commit-tree` with parents `<pin>` and `<main>`;
   4. [pr-retarget](../docs/pr-retarget.md) `--base main --from <branch below>`, then
      [pr-push-fixes](../docs/pr-push-fixes.md) of the merge commit (plain push, a fast-forward);
   5. waits until GitHub shows the new head, then ci-wait, merge-at-commit and comment-stamp on it,
      with a note: the reviewed head plus a merge of the main branch, nothing else.
5. [lock-release](../docs/lock-take.md#lock-release), also after an error. A step that fails stops
   the stack; the `stopped` event names what was merged and what was not.

Without `--apply`: step 1, then the whole stack is simulated locally. Each merge is computed with
`git merge-tree` onto a simulated main branch (commit objects nobody refers to; no branch moves), so
a conflict shows up before anything is merged.

## Usage

```text
python toolbox/flows/stacked-merge.py NUMBER@SHA [NUMBER@SHA ...] --stamps DIR [--base NAME]
    [--remote NAME] [--method squash|merge|rebase] [--log FILE] [--lock-wait SECONDS] [--lock-dir DIR]
    [--head-wait SECONDS] [--push-url URL] [--allow-red-file FILE] [--ci-args TEXT]
    [--repo OWNER/NAME] [--apply]
```

Run it inside a clean checkout of the repository: the fetches, the merge computation and the
temporary worktrees happen there.

| Option | What it does |
|---|---|
| `NUMBER@SHA ...` | The stack, bottom first, each at its reviewed full SHA. |
| `--stamps DIR` | One stamp per pull request, `NUMBER.md`. |
| `--base NAME` / `--remote NAME` | The main branch (default `main`) and its remote (default `origin`). |
| `--method` | How each one is merged (default `squash`). |
| `--head-wait SECONDS` | How long to wait for GitHub to show a pushed head (default 120). |
| `--push-url URL` | Where pr-push-fixes pushes (default: each pull request's own repository or fork on GitHub). |
| `--allow-red-file`, `--ci-args` | Passed to ci-wait. |
| `--lock-wait`, `--lock-dir`, `--log` | As in [merge-line](merge-line.md). |

Events: `checked`, `refused`, `simulated`, `dry-run`, `lock-taken`, `merged`, `synced`,
`not-merged`, `stopped`, `lock-released`, `lock-busy`.

## Walkthrough

A real dry run on this repository, with a one-pull-request "stack": the pull request that added
this flow, at its head (repository and branch names replaced by neutral ones):

```text
$ python toolbox/flows/stacked-merge.py 5@f31410f4dc278f1f46fd86b7fc24ea4f1589ce6c --stamps stamps --repo owner/repo
{"time": "2026-12-09T02:50:05Z", "flow": "stacked-merge", "event": "checked", "stack": [5], "branches": ["topic"]}
{"time": "2026-12-09T02:50:06Z", "flow": "stacked-merge", "event": "simulated", "number": 5, "clean": true, "conflicts": []}
{"time": "2026-12-09T02:50:06Z", "flow": "stacked-merge", "event": "dry-run", "stack": [5], "clean": true, "note": "simulated locally; nothing was pushed, retargeted or merged"}
```

Half an hour earlier, before that branch had merged the main branch (which had moved under it),
the same dry run found the conflict before anything happened:

```text
{"time": "2026-12-09T02:43:39Z", "flow": "stacked-merge", "event": "simulated", "number": 5, "clean": false, "conflicts": ["toolbox/README.md"]}
{"time": "2026-12-09T02:43:39Z", "flow": "stacked-merge", "event": "dry-run", "stack": [5], "clean": false, "note": "simulated locally; nothing was pushed, retargeted or merged"}
```

A real stack of three, with squash merges, a fast-forward push to each upper branch, and the case
where an upper pull request edits the very lines the bottom one changed (a plain merge of the main
branch conflicts there; this flow's merge does not), runs in its tests on temporary repositories,
with GitHub's side faked.

## What it touches

- Reads: the pull requests, the main branch and the pull requests' heads (`git fetch`), their CI.
- Changes, only with `--apply`: the lock; merges and stamp comments; each upper pull request's base
  (retargeted to the main branch) and a merge commit pushed on top of its branch; a temporary
  worktree per push (removed). Also in a dry run: fetched refs, and unreferenced commit objects of
  the simulation (`git gc` removes them).
- Calls: pr-head, lock-take, lock-release, ci-wait, merge-at-commit, comment-stamp, pr-retarget,
  pr-push-fixes; `git`.

## Exit codes

`0` every pull request merged (or the dry run found no problem), `1` the stack check failed, or a
conflict, a red CI, a refused merge or push stopped the stack, `2` bad command line, `3` the lock
stayed taken for `--lock-wait` seconds, `4` a piece failed.

## Limits

- The merge commit needs a committer identity in the checkout (`git config user.name` and
  `user.email`).
- `git merge-tree --merge-base` needs git 2.40 or newer.
- A pull request whose own change conflicts with what the main branch did meanwhile stops the stack:
  that conflict needs its author, as any other.
- One stack at a time, under the merge line's lock.
