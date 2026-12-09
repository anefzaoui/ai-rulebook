<sub>[Toolbox](../README.md) › Recipes</sub>

# pr-intake-check

**Before a pull request goes to review or to the merge line: the four mechanical facts about it, in
one go. Read-only; the CI approval step is a dry run.**

## Why it exists

The same four questions came up for every pull request, asked by hand and in a different order each
time: how big is the real change, is it still at the commit we looked at, is CI waiting for someone
to approve it, and what does CI say. When one was skipped, a moved head or a run nobody approved
turned up at merge time instead. This recipe asks all four, the same way, in seconds.

## What it runs

1. The [pr-shape](pr-shape.md) recipe: how much of the change is code to read line by line.
2. [heads-moved](../docs/heads-moved.md): is the pull request open and still at the commit you give?
3. [ci-approve-for-commit](../docs/ci-approve-for-commit.md), as a dry run: which runs wait for
   approval on exactly that commit. Approving stays a separate, deliberate step.
4. [ci-runs-for-commit](../docs/ci-runs-for-commit.md) piped into
   [ci-verdict](../docs/ci-verdict.md): green, red, pending or none, on that commit.

## Usage

```text
toolbox/recipes/pr-intake-check.sh NUMBER FULL_SHA
REPO=owner/repo toolbox/recipes/pr-intake-check.sh NUMBER FULL_SHA
```

| Setting | What it does |
|---|---|
| `NUMBER` | The pull request. |
| `FULL_SHA` | The commit you reviewed, or are about to review (from [pr-head](../docs/pr-head.md)). |
| `REPO` | `owner/name` (default: the current folder's repository). |
| `KINDS` | Passed to pr-shape. |

## Walkthrough

A real run on this repository's one pull request (merged), the file list cut after the first line:

```text
$ REPO=owner/repo sh toolbox/recipes/pr-intake-check.sh 1 28678d39e778bd1cb8f793a139962335fb63d2f5
== 1. shape
125 files, 8566 lines changed; 5397 of them to read line by line
code by language: Python 3583, Shell 218
  code           43 files    3801 lines   -> read line by line: this is the review
  tests          30 files    1596 lines   -> read: would they fail if the feature broke?
  docs           51 files    3167 lines   -> read for accuracy and public-safe wording
  other           1 files       2 lines   -> look at what it is
      other: toolbox/.gitignore (+2/-0)
      ...
== 2. still at 28678d39e778?
#1 merged: still at its pin (pinned 28678d39e778, now 28678d39e778)
== 3. CI runs waiting for approval on that commit (dry run: nothing is approved)
nothing waits for approval on 28678d39e778
== 4. CI verdict on that commit
NONE: 0 run(s) on -
$ echo $?
1
```

Exit code 1: the pull request is no longer open (step 2). This repository runs no CI, so step 4
finds no run.

## What it touches

- Reads: the pull request, its files and its CI runs.
- Changes: nothing. Calls: `gh`, through the pieces.

## Exit codes

`0` all clear (open, at the commit, CI green); `1` the head moved, the pull request is not open, or
CI is red; `2` bad command line; `3` CI is pending or has no run (and nothing else is wrong); `4` a
piece failed.
