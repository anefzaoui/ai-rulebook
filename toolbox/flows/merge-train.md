<sub>[Toolbox](../README.md) › Flows</sub>

# merge-train

**Test several reviewed pull requests together in one CI run, then merge each one on its own at its
tested head, with its stamp. It holds the [merge line](merge-line.md) and waits for it to be free;
when all went well it gives the line back, and when a step failed it keeps the line held for a
person. A dry run unless you add `--apply`.**

## Why it exists

Merging many reviewed pull requests one at a time costs a CI round each, and every merge moves the
base under the next. A train tests them together once. Its rules come from real trains:

- The merge step was once handed the list of candidates instead of the list the train held, and
  would have merged pull requests no run had tested. So it merges only what
  [train-holds](../docs/train-holds.md) confirms, each at its own head.
- A train and a merge line once merged at the same time onto a base neither had tested. So the train
  first holds the line (its hold file), then takes the line's lock.
- A project's pre-check (a lint script) was copied out of the main branch into another folder and run
  against the train from there; one of its rules looks for a sibling tool next to itself, found
  nothing, and stopped a good train. So the pre-check runs inside the train's own tree.
- When that step failed, the held pull requests went straight back into the line, which nearly
  started a parallel merge. So a failure keeps the hold, with its reason, until a person decides.

## What it runs

The cars: the pull requests you name (`NUMBER` or `NUMBER@SHA`), or every entry of the line's queue
not done yet ([queue-next](../docs/queue-next.md) `--all`). A car without a stamp is left out.

1. Hold: creates the hold file, so a running merge line takes no new entry and exits. (A hold file
   that was already there is left alone and kept.)
2. Wait for the line: [lock-take](../docs/lock-take.md) `merge-line --wait`, the lock the line holds
   while it runs. A held line exits at once (between entries) and frees it.
3. Build: [train-build](../docs/train-build.md) `--apply`, one branch from the cars' heads, pushed;
   conflicting cars are left out. The record goes to `STAMPS/train.jsonl`.
4. Pre-check (with `--pre-check`): your command, run in a temporary worktree of the train's head with
   that tree as its working folder. If the train changed the check's own files (`--pre-check-file`),
   the base branch's copy is put into the tree for the run, then the train's is restored: a pull
   request cannot change the check that judges it.
5. CI: [ci-wait](../docs/ci-wait.md) on the train's head.
6. Merge: for each car [train-holds](../docs/train-holds.md) confirms,
   [merge-at-commit](../docs/merge-at-commit.md) at its own head, then
   [comment-stamp](../docs/comment-stamp.md) with "Tested together with the other pull requests of
   branch BRANCH at HEAD." Merged cars are added to the done file.
7. Always: [lock-release](../docs/lock-take.md). Then, if every step went well, the cars not merged
   (left out for conflicts) are put back (they stay in the queue, not done) and the hold file the
   train created is removed. If a step failed (pre-check, CI, a refused merge, an error), the hold
   file stays, with the reason and the cars not merged written in it, and nothing goes back into
   the line by itself.

Without `--apply`: builds the train and throws it away, runs the pre-check on that head (it only
checks), and reports which cars it would hold. No hold, no lock, nothing pushed, nothing written.

## Usage

```text
python toolbox/flows/merge-train.py NUMBER[@SHA] ... --branch NAME --stamps DIR [options] [--apply]
python toolbox/flows/merge-train.py --queue FILE --done FILE --hold FILE --branch NAME --stamps DIR [options] [--apply]
```

Run it inside a clean checkout of the repository (train-build needs one).

| Option | What it does |
|---|---|
| `NUMBER[@SHA]` | The cars, in merge order. Give `@SHA` (the reviewed head) so a late push leaves the car out. |
| `--queue FILE --done FILE` | Or take the cars from the merge line's queue. |
| `--hold FILE` | The merge line's hold file. Required with `--queue`: the line must stay held if a step fails. |
| `--branch NAME` | The train branch, rebuilt each time (train-build refuses main, master and trunk). |
| `--stamps DIR` | One stamp per car, `NUMBER.md`; the train record is written here too. |
| `--log FILE` | Also append every event to this file. |
| `--pre-check COMMAND` | A check to run in the train's tree before CI, split like a shell would but run without one. `{python}` is the Python running the flow. |
| `--pre-check-file PATH` | The files the check is made of (repeat; a folder ends in `/`). Required with `--pre-check`. |
| `--lock-wait SECONDS`, `--lock-dir DIR` | Waiting for the line (default 3600 s), and the locks folder. |
| `--base NAME` | The base branch (default `main`). |
| `--keep-both PATTERN` | One more append-only file pattern for train-build (repeat). |
| `--method` | `squash` (default), `merge` or `rebase`. |
| `--allow-red-file FILE`, `--ci-args TEXT` | Passed to ci-wait (see [ci-verdict](../docs/ci-verdict.md)). |
| `--repo OWNER/NAME` | The GitHub repository (default: the current folder's). |

Events, one JSON line each: `started`, `held`, `lock-taken`, `train-built`, `pre-check`, `ci`,
`merged`, `not-merged`, `lock-released`, `put-back`, `released-hold`, `kept-hold`, `lock-busy`,
`skipped`, `dry-run`.

## Walkthrough

A real dry run, in a throwaway clone of this repository, with its one pull request (already merged)
as the only car:

```text
$ python toolbox/flows/merge-train.py 1 --branch demo-train --stamps stamps --repo owner/repo
{"time": "2026-12-09T01:52:15Z", "flow": "merge-train", "event": "dry-run", "cars": [1], "would_hold": [], "left_out": [{"number": 1, "reason": "not open"}], "note": "the train was built and thrown away; nothing was pushed, held or merged"}
```

A train whose CI is red, from the tests (the pieces that reach GitHub are faked, the files are
real; the `time` fields are left out and the temporary folder is shortened to `tmp/`). Car 3
conflicted and was left out; the line stays held, and the hold file says why:

```text
{"flow": "merge-train", "event": "started", "cars": [1, 2, 3]}
{"flow": "merge-train", "event": "held", "hold": "tmp/line.hold"}
{"flow": "merge-train", "event": "lock-taken"}
{"flow": "merge-train", "event": "train-built", "head": "dddddddddddddddddddddddddddddddddddddddd", "held": [1, 2], "record": "tmp/stamps/train.jsonl", "left_out": [3]}
{"flow": "merge-train", "event": "ci", "head": "dddddddddddddddddddddddddddddddddddddddd", "green": false, "exit_code": 1}
{"flow": "merge-train", "event": "lock-released"}
{"flow": "merge-train", "event": "kept-hold", "hold": "tmp/line.hold", "reason": "CI is not green on the train head dddddddddddd", "numbers": [1, 2, 3]}
$ cat tmp/line.hold
held by merge-train merge-train: CI is not green on the train head dddddddddddd.
Not merged: #1, #2, #3.
Delete this file, then start the merge line again.
```

The `--apply` run was not made against a real repository for this page: it merges other people's
pull requests. The pre-check runs for real in the tests, on a temporary repository: inside the
train's tree, with the base branch's copy when the train changed the check.

## What it touches

- Reads: the queue, done and stamp files; the pull requests, the train branch and its CI.
- Changes, only with `--apply`: the hold file (removed at the end, or kept with the reason); the
  lock (taken, then given back); the train branch (force-pushed by train-build); a temporary
  worktree for the pre-check (removed); merges and stamp comments; the done file, the log and
  `STAMPS/train.jsonl`.
- Calls: lock-take, lock-release, queue-next, train-build, ci-wait, train-holds, merge-at-commit,
  comment-stamp (`git` and `gh` through them); `git worktree` and your pre-check command.

## Exit codes

`0` every car the train held was merged (or the dry run passed), `1` the pre-check or CI failed, a
car was not merged, or the train held nothing, `2` bad command line, `3` the line's lock stayed taken
for `--lock-wait` seconds (the hold the train made is removed: nothing was started), `4` a piece
failed (the hold stays).

## Limits

- One train at a time per locks folder, the same lock as the merge line.
- A kept hold waits for a person. The merge line, if it runs, exits at once (`held-exit`); start it
  again once the hold is gone. After a train that went well, the cars it put back wait for the next
  start of the line too.
