<sub>[Toolbox](../README.md) › Recipes</sub>

# merge-line

**Merge a queue of reviewed pull requests one at a time, each through
[merge-pinned](merge-pinned.md), with one lock so two merge lines never run at once. A dry run unless
`--apply` comes first.**

## Why it exists

Two agents were each told "merge the ready pull requests". Both started on the same list. One merged
a pull request; the other, a minute later, merged the next one onto a base its CI had never seen,
and the base went red for an hour. Another time a merge line stopped at the first refusal and the
rest of the queue sat for a night. This recipe gives the queue one owner at a time (a lock), handles
the entries in order, and goes on past a refusal after saying so.

## What it runs

1. [lock-take](../docs/lock-take.md) `merge-line --wait 3600`: wait up to an hour if another merge
   line holds the lock. (Only with `--apply`.)
2. Over and over: [queue-next](../docs/queue-next.md) gives the first entry of the queue file not
   yet in the done file; [merge-pinned](merge-pinned.md) `--apply` merges it; the entry is added to
   the done file, merged or not.
3. [lock-release](../docs/lock-take.md) when the queue is finished, and also when the recipe stops
   on an error (a shell `trap`).

Without `--apply`, it runs merge-pinned's dry run on the first entry only, takes no lock and writes
nothing.

## Usage

```text
recipes/merge-line.sh QUEUE_FILE DONE_FILE STAMP_DIR            dry run of the first entry
recipes/merge-line.sh --apply QUEUE_FILE DONE_FILE STAMP_DIR    the whole queue
```

| Setting | What it does |
|---|---|
| `QUEUE_FILE` | One `NUMBER FULL_SHA` line per pull request, in merge order. Lines starting with `#` are ignored. You may append to it while the line runs. |
| `DONE_FILE` | The entries already handled. The recipe appends to it; delete a line to let that entry run again. |
| `STAMP_DIR` | One stamp per pull request, `NUMBER.md`. An entry with no stamp is skipped and marked done. |
| `REPO`, `METHOD`, `ALLOW_RED`, `CI_ARGS` | Passed on to merge-pinned (see its table). |

## Walkthrough

A queue of two pull requests of a public repository (names replaced by `owner/repo`), and an empty
done file:

```text
$ cat queue.txt
# merge order
15294 d43363f1b4a2b52cfd3e808bf922d883910c8eda
15288 2501ebef7da982c91056544cc5264193fc7913e0
```

A real dry run. It names the entry it would start with and runs merge-pinned's dry run on it:

```text
$ REPO=owner/repo ALLOW_RED=allow-red.txt CI_ARGS="--timeout 60 --settle 5" recipes/merge-line.sh queue.txt done.txt stamps
Dry run of the first entry only (15294 d43363f1b4a2b52cfd3e808bf922d883910c8eda); nothing is merged or marked done.
1. Is #15294 still at the reviewed commit?
#15294 open: still at its pin (pinned d43363f1b4a2, now d43363f1b4a2)
2. Is the stamp ready to post? (checked before merging, so a bad stamp stops everything)
3. Is CI green on that commit? (waits while it runs)
ci-wait d43363f1b4a2: green
ci-wait d43363f1b4a2: green
GREEN on d43363f1b4a2
  allowed: PR Triaging / (the whole run: startup_failure): fails to start on every pull request of this repository; not about this change
4. Merge at that commit.
#15294: would squash-merge at d43363f1b4a2. Add --apply to merge.
{"number": 15294, "sha": "d43363f1b4a2b52cfd3e808bf922d883910c8eda", "method": "squash", "merged": false, "dry_run": true}
5. Post the stamp.
#15294: would post this comment (add --apply to post it):
---
Merged at d43363f1b4a2.

Verified: read the diff in full; the unit tests ran in CI on this commit.
Not verified: Windows by hand.
---
```

With `--apply`, each entry prints `== #NUMBER at SHA`, then merge-pinned's steps. When merge-pinned
stops (CI red, head moved), the line says "#NUMBER was not merged (see above); marked done so the
line goes on. Look at it by hand." and goes to the next entry. At the end: "the queue is finished".

While it runs, `lock-status merge-line` in another terminal shows who holds the line and since when.

## What it touches

- Reads: the queue, done and stamp files; through merge-pinned, the pull requests and their CI.
- Changes, only with `--apply`: the lock folder (taken, then released); the done file (appended);
  through merge-pinned, merges and stamp comments.
- Calls: `gh`, through merge-pinned's pieces.

## Exit codes

`0` the queue is finished (or the dry run passed), `2` bad command line, `3` another merge line
still held the lock after an hour (nothing was done). With `--apply`, a refusal of one entry does not
change the exit code; read the output. In a dry run, merge-pinned's exit code is passed on.

## Limits

- One lock per machine (the lock folder is in the system's temporary folder by default). Two
  machines merging the same repository need a shared lock folder, or one owner.
- "Marked done" means "handled", not "merged". Read the output, or check the pull requests, before
  telling anyone they were merged.
- It waits for CI one pull request at a time. For many small ones, [merge-train](merge-train.md) uses
  one CI run for all of them.
