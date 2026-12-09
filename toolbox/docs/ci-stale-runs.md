<sub>[Toolbox](../README.md) › CI</sub>

# ci-stale-runs

**Pick the unfinished pull request runs nobody needs any more: their commit was replaced by a newer
push, or their pull request is merged or closed.**

## Why it exists

The queue on a busy day (see [ci-queue](ci-queue.md)) held runs for commits no one would merge.
Cancelling them by hand is slow; cancelling "everything except what I need" by a quick script once
took down a scheduled run on the main branch and a combined test branch's run, which then had to wait
for a whole new round. Picking stale runs is mechanical, but it has to be careful about what it never
touches. This piece only picks; [ci-cancel](ci-cancel.md) acts, and only with `--apply`.

## Usage

```text
<unfinished run records> | python toolbox/components/ci-stale-runs.py [--keep BRANCH ...] [--repo OWNER/NAME] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| (standard input) | Unfinished run records, from [ci-queue](ci-queue.md). |
| `--keep BRANCH` | Never pick runs of this branch (repeat for several): a combined test branch, a release branch. |
| `--repo OWNER/NAME` | The GitHub repository (to list its open pull requests). |
| `--format` | `jsonl` (default): each picked run record with a `"reason"`. `text`: one line per run. |

A run is picked when:
- it was started by the `pull_request` event, and
- its branch is not kept, and
- either its pull request's head is now another commit ("replaced"), or its branch (in its own
  repository; a fork's branch is a different branch) has no open pull request ("merged or closed").

Runs of every other event (push, schedule, manual starts, `pull_request_target`, releases) are never
picked: their branch and commit are the repository's own.

## Examples

Real output from a public repository (branch names replaced; nothing was cancelled):

```text
$ python toolbox/components/ci-queue.py --repo owner/repo | python toolbox/components/ci-stale-runs.py --repo owner/repo --format text
run 47899713451 Code Scanning on topic-c (e494211b501d): replaced: #15253 is now at 5dba1e4d1352
run 47899713679 Code Scanning on topic-b (1792db52f6f8): replaced: #15252 is now at 93100a995e86
run 47899708158 Unit and Integration Tests on topic-a (a979f793f49b): replaced: #15248 is now at b569a028134e
```

## What it touches

- Reads: standard input and the open pull requests (`GET repos/OWNER/NAME/pulls?state=open`, every
  page). Changes nothing. Calls: `gh`.

## Exit codes

`0` done (whether or not anything was picked), `2` bad command line, `4` `gh` failed or bad input.

## Limits

- A branch with an open pull request whose run tests the current head is never stale, even if the
  pull request is a draft no one will look at today.
