<sub>[Toolbox](../README.md) › Flows</sub>

# merge-line

**A merge queue that runs for hours: it merges reviewed pull requests one at a time, each through the
[merge-pinned](../recipes/merge-pinned.md) recipe, from a queue file you can append to while it runs.
A hold file pauses it; it exits when it has been idle long enough. A dry run unless you add
`--apply`.**

## Why it exists

Two agents were each told "merge the ready pull requests". Both started on the same list. One merged
a pull request; the other, a minute later, merged the next one onto a base its CI had never seen, and
the base went red for an hour. Another time a merge line stopped at the first refusal and the rest of
the queue sat for a night. And a line that never ends holds its lock forever, so nothing else can
merge. This flow gives the queue one owner at a time (a lock), reads the queue from a data file,
goes on past a refusal after saying so, can be paused without killing it, and exits when there is
nothing left to do.

## What it runs

1. [lock-take](../docs/lock-take.md) `merge-line --wait`: one merge line (or merge train) per
   machine. Only with `--apply`.
2. Over and over:
   - if the hold file exists, no new entry is taken (event `paused`, then `resumed`);
   - otherwise [queue-next](../docs/queue-next.md) gives the first entry not in the done file, and
     [merge-pinned](../recipes/merge-pinned.md) `--apply` merges it (head still at its pin, stamp
     ready, CI green on that commit, merge at that commit, stamp posted). The entry is added to the
     done file, merged or not;
   - with nothing to do (queue finished, or held), it looks again every `--poll` seconds until it has
     been idle `--idle-exit` seconds, then exits.
3. [lock-release](../docs/lock-take.md), also after an error or Ctrl+C.

Without `--apply`, it runs merge-pinned's dry run on the first entry only, takes no lock and writes
nothing.

## Usage

```text
python toolbox/flows/merge-line.py --queue FILE --done FILE --stamps DIR [--hold FILE] [--log FILE]
    [--idle-exit SECONDS] [--poll SECONDS] [--lock-wait SECONDS] [--lock-dir DIR]
    [--repo OWNER/NAME] [--method squash|merge|rebase] [--allow-red-file FILE] [--ci-args TEXT]
    [--shell PATH] [--apply]
```

| Option | What it does |
|---|---|
| `--queue FILE` | One `NUMBER FULL_SHA` line per pull request, in merge order; `#` lines are skipped. Append to it while the line runs. |
| `--done FILE` | The entries handled so far; the flow appends to it. Delete a line to run that entry again. |
| `--stamps DIR` | One stamp per pull request, `NUMBER.md`. An entry with no stamp is skipped and marked done. |
| `--hold FILE` | The pause file. While it exists, the line takes no new entry; the merge in progress finishes. |
| `--log FILE` | Also append every event to this file. |
| `--idle-exit SECONDS` | Exit after this long with nothing to do. Default `0`: as soon as the queue is finished. A held line counts as idle, so a long hold ends the line and frees its lock; a [merge train](merge-train.md) waiting for the lock relies on that. |
| `--poll SECONDS` | How often an idle line looks again (default 30). |
| `--lock-wait SECONDS` | How long to wait for another holder of the lock (default 3600). |
| `--lock-dir DIR` | The locks folder (default: lock-take's, in the system's temporary folder). |
| `--repo`, `--method`, `--allow-red-file`, `--ci-args` | Passed to merge-pinned as `REPO`, `METHOD`, `ALLOW_RED` and `CI_ARGS`. |
| `--shell PATH` | The POSIX shell that runs the recipe (default `sh`; on Windows, Git for Windows' one). |

Events, one JSON line each on standard output: `started`, `lock-taken`, `paused`, `resumed`,
`merging`, `merged`, `not-merged`, `skipped`, `idle-exit`, `lock-released`, `lock-busy`, `dry-run`.
Each has `time` (UTC), `flow` and `event`, and the entry's `number` and `head` where there is one.
merge-pinned's own output goes to standard error.

## Walkthrough

A real dry run on this repository, with its one (already merged) pull request in the queue:

```text
$ cat queue.txt
# merge order
1 28678d39e778bd1cb8f793a139962335fb63d2f5
$ python toolbox/flows/merge-line.py --queue queue.txt --done queue.done --stamps stamps --repo owner/repo
1. Is #1 still at the reviewed commit?
#1 merged: still at its pin (pinned 28678d39e778, now 28678d39e778)
{"time": "2026-12-09T01:51:55Z", "flow": "merge-line", "event": "dry-run", "number": 1, "head": "28678d39e778bd1cb8f793a139962335fb63d2f5", "exit_code": 1, "note": "merge-pinned's dry run; nothing was merged or marked done"}
```

merge-pinned stopped at its first step (the pull request is no longer open), so the dry run reports
exit code 1, and nothing was written.

A real `--apply` run on an empty queue, with its own locks folder: it takes the lock, waits three
seconds for entries, exits, and gives the lock back.

```text
$ python toolbox/flows/merge-line.py --queue empty-queue.txt --done queue.done --stamps stamps --lock-dir locks --hold line.hold --idle-exit 3 --poll 1 --log line.log --apply
{"time": "2026-12-09T01:52:05Z", "flow": "merge-line", "event": "started", "queue": "empty-queue.txt"}
{"time": "2026-12-09T01:52:05Z", "flow": "merge-line", "event": "lock-taken"}
{"time": "2026-12-09T01:52:08Z", "flow": "merge-line", "event": "idle-exit", "idle_seconds": 3, "held": false}
{"time": "2026-12-09T01:52:08Z", "flow": "merge-line", "event": "lock-released"}
```

While a line runs, `touch line.hold` pauses it after the merge in progress, and `lock-status
merge-line` in another terminal shows who holds the line and since when.

## What it touches

- Reads: the queue, done and stamp files; through merge-pinned, the pull requests and their CI.
- Changes, only with `--apply`: the lock folder (taken, then released); the done file and the log
  (appended); through merge-pinned, merges and stamp comments.
- Calls: lock-take, queue-next, lock-release, the merge-pinned recipe (`gh` through its pieces).

## Exit codes

`0` finished (or the dry run passed), `2` bad command line, `3` the lock stayed taken for
`--lock-wait` seconds (nothing was done), `4` a piece failed. In a dry run, merge-pinned's exit code.
A refusal of one entry does not change the exit code: read the events.

## Limits

- One lock per locks folder. Two machines merging the same repository need a shared folder, or one
  owner.
- "Marked done" means "handled", not "merged". Read the `merged` and `not-merged` events before
  telling anyone what was merged.
- It waits for CI one pull request at a time. For many small ones, [merge-train](merge-train.md) uses
  one CI run for all of them.
