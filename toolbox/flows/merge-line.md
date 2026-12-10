<sub>[Toolbox](../README.md) › Flows</sub>

# merge-line

**A merge queue that runs for hours: it merges reviewed pull requests one at a time, each through the
[merge-pinned](../recipes/merge-pinned.md) recipe, from a queue file you can append to while it runs.
A hold file ends it after the merge in progress, freeing its lock; it exits when it has been idle
long enough. A dry run unless you add `--apply`.**

## Why it exists

Two agents were each told "merge the ready pull requests". Both started on the same list. One merged
a pull request; the other, a minute later, merged the next one onto a base its CI had never seen, and
the base went red for an hour. Another time a merge line stopped at the first refusal and the rest of
the queue sat for a night. And a line that never ends holds its lock forever, so nothing else can
merge. This flow gives the queue one owner at a time (a lock), reads the queue from a data file,
goes on past a refusal after saying so, can be held without killing it, and exits when there is
nothing left to do. A held line once waited for its hold to go with the lock still taken, so the
merge train that had held it waited half an hour for that very lock; a held line now exits at once.
Later, many pull requests in the queue were behind the main branch, with their
generated translation files out of date; syncing each one by hand, in the middle of the line, was
the step most often forgotten or done on the wrong branch. The sync step does it the same way each
time.

## What it runs

1. [lock-take](../docs/lock-take.md) `merge-line --wait`: one merge line (or merge train) per
   machine. Only with `--apply`.
2. Over and over:
   - if the hold file exists, no new entry is taken and the line exits at once (event
     `held-exit`), giving the lock back. The hold is looked at between entries, so no entry is in
     progress then; a merge in progress when the file appears finishes first. Start the line again
     once the hold is gone (a line started while it exists exits at once too);
   - otherwise [queue-next](../docs/queue-next.md) gives the first entry not in the done file, and
     [merge-pinned](../recipes/merge-pinned.md) `--apply` merges it (head still at its pin, stamp
     ready, CI green on that commit, merge at that commit, stamp posted). The entry is added to the
     done file, merged or not;
   - with nothing to do (queue finished), it looks again every `--poll` seconds until it has been
     idle `--idle-exit` seconds, then exits. An idle line sees a new hold file at its next look, so
     it frees the lock within `--poll` seconds.
3. [lock-release](../docs/lock-take.md), also after an error or Ctrl+C.

Without `--apply`, it runs merge-pinned's dry run on the first entry only, takes no lock and writes
nothing.

## The sync step (`--sync CONFIG`)

Off unless you give a config. Before merging an entry that is still at its pin, the line checks
whether the pull request already contains the main branch (`git merge-base --is-ancestor`, after a
fetch). If it does: `sync-not-needed`, and the entry is merged at its pin as usual. If it is behind
(or conflicting):

1. [pr-sync](../docs/pr-sync.md) merges the main branch into it, in a temporary worktree of its pin.
   Append-only files (a changelog, a roadmap, and the patterns in `keep_both`) keep both sides; any
   other conflict stops this entry (`sync-refused`, with the files), and the line goes on.
2. [regenerate-after-merge](../docs/regenerate-after-merge.md) runs the project's generators (only
   their base branch's copy), and what they wrote is committed. Generated files that conflict can be
   listed in `keep_both` too: the generator then rewrites them.
3. [pr-push-fixes](../docs/pr-push-fixes.md) pushes the result to the pull request's branch: in its
   own repository, or in its fork when the fork lets maintainers edit (otherwise `sync-refused`).
   Never forced: the push only adds commits on top of the pin, and a push git rejects (the branch
   moved meanwhile) stops this entry, not the line.
4. The line waits until GitHub shows the new head (`synced`), then merge-pinned waits for CI on that
   new head and merges at it. The events name the new head; the done file keeps the queue's line.

What is merged is the reviewed pin plus a merge of the main branch and regenerated files, nothing
else. The temporary worktree and its branch are removed in every case. In a dry run the sync merge
is made in the temporary worktree and thrown away with it; regenerate-after-merge and pr-push-fixes
run their dry runs on it (`sync-dry-run`: which files keep both sides, which generators would run,
which commits would be pushed where). The fetch is the only change it makes.

The config, a JSON file kept outside any branch:

```json
{"base": "origin/main",
 "keep_both": ["credits.md", "locales/*.po"],
 "regenerate_config": "regen.json",
 "head_wait": 120}
```

| Key | What it is |
|---|---|
| `base` | What to merge in, `REMOTE/BRANCH` (default `origin/main`); fetched before each sync. The remote is also where same-repository branches are pushed. |
| `keep_both` | More append-only patterns for pr-sync (optional). |
| `regenerate_config` | regenerate-after-merge's config, a file you trust (optional), or |
| `regenerate_config_from_base` | that config as the base branch has it (a path in the repository). |
| `push_url` | Where to push, for every entry: a URL or a remote name (optional; default: each pull request's own repository or fork on GitHub, pr-push-fixes' default). |
| `head_wait` | Seconds to wait for GitHub to show the pushed head (default 120). |

With `--sync`, run the line inside a clean checkout of the repository: the worktrees are made from it.

## The config mode (`--config LINE.json COMMAND`)

A whole project's line from one config file, kept outside any branch, so nothing project-specific
lives in the toolbox: the queue file, the stamps, the log, the sync hooks and the merged-tree check
are all named there. The full list of keys is in `merge-line.py --help`.

| Command | What it does |
|---|---|
| `plan` | The dry run: for each queued pull request, what the line would do now (stack wait, sync and why, how each conflict would be resolved, the hooks, the check, CI at its head, the merge). |
| `run --apply` | The line itself: one pull request at a time, the queue read top-down at every step. |
| `rehearse N` | The sync, the hooks and the merged-tree check for real in this checkout, kept on a local branch `merge-line-try-N`; nothing is pushed. |
| `list`, `add N [SHA] [--top \| --after M] [--urgent]`, `remove N`, `top N`, `move N POSITION` | Read or edit the queue while the line runs (each edit replaces the file in one step). |
| `pin N SHA` | Pin an entry to a head after its stamp was renewed for that head (after `RE-CHECK NEEDED`). |
| `status` | The lock, held (`paused`) or stopping, the entry in progress, the queue, the log's last lines. |
| `pause`, `resume`, `stop` | The hold file (the line exits after the entry in progress, `held-exit`, and frees its lock; `resume` removes the file, then start the line again), and the stop file (exit after it, `stopped`). |

What it fixes, each from a real night of merges:

- **Stacks in any order.** A pull request whose base branch is another pull request's branch, or
  whose description says "builds on #N" / "stacked on #N", waits while that one is open; the next
  entry goes first. Once the one below is merged, it is synced the way
  [stacked-merge](stacked-merge.md) does it (one shared `lib/stack.py`): the merge base is the
  lower one's squash commit on main, so its commits are not merged a second time; then it is
  retargeted and merged.
- **Semantic conflicts before CI.** Two pull requests can merge cleanly in git and still break each
  other (a type changed in one, a test of the other still uses the old shape). With `sync.check`,
  the merged tree (main plus the pull request) is checked locally before any push or CI round; red
  stops that entry with the first error's `file:line`. With `"sync_in": "checkout"`, the sync and
  the check run in the checkout the line runs in, so its warm build cache is used.
- **Hooks between the merge and the commit.** Conflict resolvers (a changelog that moved to one
  file per entry), and generated files that take the main branch's side and are then regenerated
  with the main branch's own tool (`from_base` hooks: the pull request's copy never runs).
- **Code conflicts never stop the line:** "CODE CONFLICT (files), left for a human", then the next.
- **Approval while it waits.** With `"approve_runs": true`, merge-pinned's CI wait approves the
  runs of exactly the head it waits on, at every look ([ci-wait](../docs/ci-wait.md) `--approve`).
  An outside contributor's pull request synced by the line gets a new head whose runs only exist
  after the push and wait for approval; approving once, before the wait, found nothing to approve
  and the line waited forty minutes on runs nobody approved. Runs of older heads are never approved.
- **A CI wait that runs out of time is not a failure.** `"ci_wait_minutes"` sets the limit per try
  (default: ci-wait's 90). When it runs out with CI not red and the pull request still open at that
  head, the line says `CI wait timed out after N min at <head>, looking once more` and runs
  merge-pinned once more on the same head; ci-wait itself also takes one last look past its limit.
  Only then: `not merged: CI wait timed out after N min; still running: CI / android`, naming the
  jobs, not "merge-pinned exit code 3".
- **A head that moved while CI ran is superseded, not failed.** When merge-pinned does not merge, the
  line first asks whether the commit it waited on is still the pull request's head. A bot once
  pushed to a branch during the line's sync: the newer head cancelled the older runs, the summary
  job failed, and the line logged `CI FAIL` for a change nothing was wrong with. Now a moved head
  gives `#N superseded: head moved <old> -> <new>` (with the verdict at the old head), never `FAIL`.
  The new head is never merged unchecked: with `carry_over` on, the queue is read again at once and
  the same carry-over check as for any moved head decides (`CARRIED OVER` and merged at that exact
  head, or `RE-CHECK NEEDED` and left queued). With `carry_over` off, no verified head, or a stacked
  pull request, it is `RE-CHECK NEEDED` and the entry leaves the queue: verify the new head, then
  `add N SHA`. A head that keeps moving goes round at most `rounds` times.
- **A log of words** a monitor can grep: `start`, `exit`, `MERGED`, `FAIL`, `CONFLICT`, `stopped`,
  `refused`, `RED`, `not merged`, `idle`, `CARRIED OVER`, `RE-CHECK NEEDED`, `main RED`, `URGENT`,
  `CI wait timed out`, `superseded`.

Four more checks around each merge, each off until the config turns it on:

| Key | What it does |
|---|---|
| `"carry_over": {"on": true, "ignore": [...]}` | The stamp was verified at one head (the queue line's pin, or a `Head: <sha>` line in the stamp) and the pull request is at another now, or the line's own sync made one. [carry-over](../docs/carry-over.md) compares its own change before and after, leaving out the `ignore` files (generated, append-only). The same: `CARRIED OVER`, a line saying so is added to the stamp, the merge is pinned to that exact new head. Any difference: `RE-CHECK NEEDED`, it is not merged; it stays queued until `pin N SHA` names the head the renewed stamp covers. Re-checking only when a change's intent or shape changed, not after every sync. |
| `"main_red": {"wait": true, "exclude_workflows": [...]}` | Before each pass, main's own CI ([ci-first-red](../docs/ci-first-red.md), the named scheduled or probe workflows left out). Red from a real failure (not every failed job infrastructure, `flow.triage_run`): `main RED, waiting`, no sync and no merge until it is green (`main green again`). Branches never fix main; the fix goes in as its own change. Red from infrastructure only is logged and not waited on (`"infra_waits": true` waits anyway). |
| `"urgent": {"label": "urgent", "relax": [...]}` | An entry marked `urgent` in the queue (`add N --urgent`) or carrying the label. Each check named in `relax` is skipped for it: `order` (taken first), `main_red` (goes while main is red: it may be the fix), `merged_tree_check`, `carry_over`. Every use is logged (`URGENT`) and listed by [daily-numbers](../docs/daily-numbers.md) for a look afterwards. A security fix uses it with the project's usual vague public wording. |
| `"risk_config": "risk.json"` | [risk-tier](../docs/risk-tier.md) on each entry taken; the tier and the reasons go into the log (`risk`). |

A real `plan` on a project's queue (trimmed; paths shortened):

```text
{"event": "plan", "number": 2906, "stacked_on": 2885, "stack": "#2885 is merged: main plus this
 pull request's own change (stacked-merge's merge)", "conflicts": {"code": []}, "sync": ["stacked:
 the one below is merged"], "would": "sync, push, wait for CI, squash-merge at the synced head (main
 merged in); merged-tree check first; stamp from stamps/2906.md"}
{"event": "plan", "number": 2937, "stamp": true, "conflicts": {"resolvers": {"changelog-entries":
 ["CHANGELOG.md"]}, "keep_both": ["ROADMAP.md"], "code": []}, "sync": ["it conflicts with main",
 "main changed translation catalogs"], "hooks": ["adopt-changelog", "po-export"], "check": "cargo
 check --workspace --tests --quiet", "ci_at_head": "red", "would": "sync, push, wait for CI,
 squash-merge at the synced head (main merged in); merged-tree check first; stamp from stamps/2937.md"}
```

And `rehearse 2937` on the same queue, in the project's warm checkout (nothing pushed):

```text
{"event": "hook", "number": 2937, "hook": "adopt-changelog", "result": "ran"}
{"event": "hook", "number": 2937, "hook": "po-export", "result": "ran"}
{"event": "check-green", "number": 2937, "merged_tree": "6adf4704b73d..."}
{"event": "rehearsed", "number": 2937, "branch": "merge-line-try-2937", ...}
```

## Usage

```text
python toolbox/flows/merge-line.py --queue FILE --done FILE --stamps DIR [--hold FILE] [--log FILE]
    [--idle-exit SECONDS] [--poll SECONDS] [--lock-wait SECONDS] [--lock-dir DIR]
    [--repo OWNER/NAME] [--method squash|merge|rebase] [--allow-red-file FILE] [--ci-args TEXT]
    [--shell PATH] [--sync CONFIG] [--apply]
```

| Option | What it does |
|---|---|
| `--queue FILE` | One `NUMBER FULL_SHA` line per pull request, in merge order; `#` lines are skipped. Append to it while the line runs. |
| `--done FILE` | The entries handled so far; the flow appends to it. Delete a line to run that entry again. |
| `--stamps DIR` | One stamp per pull request, `NUMBER.md`. An entry with no stamp is skipped and marked done. |
| `--hold FILE` | The hold file. While it exists, the line takes no new entry and exits (`held-exit`), freeing its lock; the merge in progress finishes first. |
| `--log FILE` | Also append every event to this file. |
| `--idle-exit SECONDS` | Exit after this long with nothing to do. Default `0`: as soon as the queue is finished. A held line does not wait for it: it exits at once and frees its lock, which a [merge train](merge-train.md) waiting for the lock relies on. |
| `--poll SECONDS` | How often an idle line looks again (default 30). |
| `--lock-wait SECONDS` | How long to wait for another holder of the lock (default 3600). |
| `--lock-dir DIR` | The locks folder (default: lock-take's, in the system's temporary folder). |
| `--repo`, `--method`, `--allow-red-file`, `--ci-args` | Passed to merge-pinned as `REPO`, `METHOD`, `ALLOW_RED` and `CI_ARGS`. |
| `--shell PATH` | The POSIX shell that runs the recipe (default `sh`; on Windows, Git for Windows' one). |
| `--sync CONFIG` | Turn the sync step on (see above). |

Events, one JSON line each on standard output: `started`, `lock-taken`, `held-exit`, `merging`, `merged`, `not-merged`, `skipped`, `idle-exit`, `lock-released`, `lock-busy`, `dry-run`;
with `--sync`: `sync-not-needed`, `synced`, `sync-refused`, `sync-dry-run`.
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
{"time": "2026-12-10T18:35:00Z", "flow": "merge-line", "event": "started", "queue": "empty-queue.txt"}
{"time": "2026-12-10T18:35:01Z", "flow": "merge-line", "event": "lock-taken"}
{"time": "2026-12-10T18:35:04Z", "flow": "merge-line", "event": "idle-exit", "idle_seconds": 3}
{"time": "2026-12-10T18:35:04Z", "flow": "merge-line", "event": "lock-released"}
```

While a line runs, `touch line.hold` ends it after the merge in progress, and `lock-status
merge-line` in another terminal shows who holds the line and since when. A real run: a line started
to wait 30 minutes for entries (`--idle-exit 1800 --poll 5`); a merge train's hold file appeared
after 3 seconds, and the train's `lock-take merge-line --wait 120` got the lock 10 seconds later,
not 30 minutes:

```text
{"time": "2026-12-10T18:35:11Z", "flow": "merge-line", "event": "started", "queue": "empty-queue.txt"}
{"time": "2026-12-10T18:35:11Z", "flow": "merge-line", "event": "lock-taken"}
{"time": "2026-12-10T18:35:16Z", "flow": "merge-line", "event": "held-exit", "hold": "line.hold", "note": "the hold file exists: the line exits and frees its lock; start it again once the hold is gone"}
{"time": "2026-12-10T18:35:16Z", "flow": "merge-line", "event": "lock-released"}
```

A real dry run with `--sync`, on an open pull request that already contained the main branch (this
repository has no CI, so merge-pinned's CI wait ends "none", exit code 3, and nothing is merged):

```text
$ cat sync.json
{"base": "origin/main", "head_wait": 30}
$ python toolbox/flows/merge-line.py --queue queue.txt --done queue.done --stamps stamps --repo owner/repo --sync sync.json --ci-args "--timeout 20 --interval 10 --settle 5"
{"time": "2026-12-09T02:50:15Z", "flow": "merge-line", "event": "sync-not-needed", "number": 5, "head": "f31410f4dc278f1f46fd86b7fc24ea4f1589ce6c", "base_sha": "3fbac3313690d86017afd1000103f1b7e7f250f5"}
1. Is #5 still at the reviewed commit?
#5 open: still at its pin (pinned f31410f4dc27, now f31410f4dc27)
2. Is the stamp ready to post? (checked before merging, so a bad stamp stops everything)
3. Is CI green on that commit? (waits while it runs)
ci-wait f31410f4dc27: none
ci-wait f31410f4dc27: none
NONE on f31410f4dc27
{"time": "2026-12-09T02:50:27Z", "flow": "merge-line", "event": "dry-run", "number": 5, "head": "f31410f4dc278f1f46fd86b7fc24ea4f1589ce6c", "exit_code": 3, "note": "merge-pinned's dry run; nothing was merged or marked done"}
```

A pull request behind the main branch (a changelog conflict kept both ways, a generated catalogue
regenerated, the push, the merge at the new head), a code conflict refused, a fork that refuses
edits and a push git rejects run in the tests, with real git on temporary repositories.

## What it touches

- Reads: the queue, done and stamp files; through merge-pinned, the pull requests and their CI.
- Changes, only with `--apply`: the lock folder (taken, then released); the done file and the log
  (appended); through merge-pinned, merges and stamp comments.
- Calls: lock-take, queue-next, lock-release, the merge-pinned recipe (`gh` through its pieces).
- With `--sync`: also pr-head, pr-sync, regenerate-after-merge, pr-push-fixes and `git` (fetch, temporary
  worktrees and branches, removed); changes, only with `--apply`, the pull requests' branches (sync
  commits pushed on top), and in every mode the fetched remote-tracking branch.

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
