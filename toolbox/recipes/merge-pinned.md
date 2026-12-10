<sub>[Toolbox](../README.md) › Recipes</sub>

# merge-pinned

**Merge one pull request at the exact commit that was reviewed, only after CI is green on that
commit, and post its "Verified: / Not verified:" stamp. A dry run unless `--apply` comes first.**

## Why it exists

A pull request was reviewed and approved. While CI ran, its author pushed one more commit, "a small
fix". The merge script asked GitHub "is CI green on this pull request?", got yes for the new head,
and merged a commit nobody had read. Another time a script merged first and wrote the verification
note after; the note failed a check, and the merge was left with no record of how it was verified.
This recipe ties every step to one commit: the head must still be the reviewed SHA, CI must be green
on that SHA, GitHub is asked to merge only if the head is still that SHA, and the stamp is checked
before anything is merged.

## What it runs

| Step | Piece | Stops the recipe when |
|---|---|---|
| 1 | [heads-moved](../docs/heads-moved.md) | the pull request is no longer open, or its head is not the pinned SHA |
| 2 | [comment-stamp](../docs/comment-stamp.md) (check only) | the stamp has no `Verified:` line, or holds a secret or an invisible character |
| 3 | [ci-wait](../docs/ci-wait.md) | CI is red on the SHA, or still pending when the time runs out |
| 4 | [merge-at-commit](../docs/merge-at-commit.md) | the pull request is a draft, closed, already merged, or GitHub refuses |
| 5 | [comment-stamp](../docs/comment-stamp.md) `--merged-at` | (it posts the stamp, naming the commit that was merged) |

The stamp is checked at step 2 and posted at step 5, so a stamp that cannot be posted stops the
merge, not the other way round. Without `--apply`, steps 4 and 5 print what they would do.

## Usage

```text
recipes/merge-pinned.sh NUMBER FULL_SHA STAMP_FILE            dry run: every check, no merge
recipes/merge-pinned.sh --apply NUMBER FULL_SHA STAMP_FILE    merge and post the stamp
```

| Setting | What it does |
|---|---|
| `NUMBER` | The pull request. |
| `FULL_SHA` | The reviewed commit, all 40 characters (GitHub's commit filter does not take short ones). |
| `STAMP_FILE` | A text file with a `Verified:` line and, if anything was not verified, a `Not verified:` line. [stamp-from-pr-body](../docs/stamp-from-pr-body.md) drafts one from the pull request's description. |
| `REPO` | `owner/name` (default: the current folder's repository). |
| `METHOD` | `squash` (default), `merge` or `rebase`. |
| `ALLOW_RED` | A file of `NAME=REASON` lines: failures that may stay red, each with its reason (see [ci-verdict](../docs/ci-verdict.md)). The reasons are printed with the verdict. |
| `CI_ARGS` | More [ci-wait](../docs/ci-wait.md) options, split on spaces, such as `--expect CI --timeout 3600`. |
| `APPROVE` | `1`: with `--apply`, step 3 approves the runs of exactly that SHA that wait for a maintainer's approval, at every look (ci-wait `--approve`). Runs made by a push just before (a sync) only appear during the wait, so approving once beforehand is not enough. Never in a dry run. |

## Walkthrough

Real dry runs on a public repository's pull request (its name replaced by `owner/repo`). The stamp
file:

```text
$ cat stamp-15294.md
Verified: read the diff in full; the unit tests ran in CI on this commit.
Not verified: Windows by hand.
```

First try. CI is red on the commit, so the recipe stops at step 3 and nothing else happens:

```text
$ REPO=owner/repo CI_ARGS="--timeout 60 --settle 5" recipes/merge-pinned.sh 15294 d43363f1b4a2b52cfd3e808bf922d883910c8eda stamp-15294.md
1. Is #15294 still at the reviewed commit?
#15294 open: still at its pin (pinned d43363f1b4a2, now d43363f1b4a2)
2. Is the stamp ready to post? (checked before merging, so a bad stamp stops everything)
3. Is CI green on that commit? (waits while it runs)
ci-wait d43363f1b4a2: red
RED on d43363f1b4a2
  failed:  PR Triaging / (the whole run: startup_failure) (run 48076696768)
$ echo $?
1
```

The red run is a bot workflow that fails to start on every pull request of that repository; it says
nothing about this change. That is a judgement, so it is written down with its reason, in a file:

```text
$ cat allow-red.txt
PR Triaging=fails to start on every pull request of this repository; not about this change
```

Second try, with that file. CI is now green (seen twice, five seconds apart), the reason is printed
with the verdict, and steps 4 and 5 show what `--apply` would do:

```text
$ REPO=owner/repo ALLOW_RED=allow-red.txt CI_ARGS="--timeout 60 --settle 5" recipes/merge-pinned.sh 15294 d43363f1b4a2b52cfd3e808bf922d883910c8eda stamp-15294.md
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
$ echo $?
0
```

With `--apply` first, the same steps run, step 4 asks GitHub to merge only if the head is still
`d43363f…`, and step 5 posts the comment. "Merged at" names the reviewed head, the commit the
stamp is about.

## What it touches

- Reads: the pull request, the commit's CI runs and jobs, the stamp file.
- Changes, only with `--apply`: merges the pull request; posts one comment on it.
- Calls: `gh`, through the pieces. Nothing else.

## Exit codes

The exit code of the first step that stopped it: `0` all done (or the dry run passed every check),
`1` a check said no (head moved, bad stamp, CI red, merge refused), `2` bad command line, `3` CI
still pending when `--timeout` ran out, `4` `gh` failed.

## Limits

- It does not read the diff or judge the review. It only makes sure the merge is of what was
  reviewed.
- If the stamp cannot be posted after a merge that succeeded (a network failure at step 5), the
  merge stays; post the stamp again with `comment-stamp --apply`.
- One pull request at a time. For a queue, use the [merge-line](../flows/merge-line.md) flow; to test several
  together in one CI run, use the [merge-train](../flows/merge-train.md) flow.

## Also called stamp-and-merge

"Stamp and merge" (one command: the stamped head has not moved, CI is green at that head, merge at
that commit, post the stamp) is this recipe; there is no second copy. Two differences from a
straight "check, merge, stamp" list, both on purpose:

- The stamp is checked (step 2) before CI and the merge, and posted (step 5) after. A stamp that
  cannot be posted stops the merge instead of leaving a merge with no record.
- Step 3 waits for CI to be decided (green seen twice) instead of taking one look, so a run still
  queued is never read as green.

Write the stamp from a filled claims list with [claims-check](../docs/claims-check.md)
`--format stamp`, or from the pull request's own lines with
[stamp-from-pr-body](../docs/stamp-from-pr-body.md). The
[outside-pr-intake](../flows/outside-pr-intake.md) flow drafts one and names this recipe as the
next step.
