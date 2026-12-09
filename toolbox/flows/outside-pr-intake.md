<sub>[Toolbox](../README.md) › Flows</sub>

# outside-pr-intake

**Take in a contributor's pull request the same way every time: size it, list the review checks its
diff triggers (from the default branch's review file), pin the commit to review, and, once a person
has reviewed that commit, approve its CI runs for that commit only, wait for the CI verdict and draft
the stamp. It never merges. A dry run unless you add `--apply`.**

## Why it exists

Contributors' pull requests were taken in by hand, a little differently each time. One review used
the checklist from the pull request's own branch, which had dropped a check. One approval clicked
"approve all waiting runs" and so ran a commit pushed after the review with the repository's CI
rights. One stamp was written before CI had finished. The flow ties every step to the commit pinned
at intake, takes the checks from the default branch, and stops before the merge: merging stays a
person's decision, through [merge-pinned](../recipes/merge-pinned.md).

It runs in two stages because a person reviews between them; the pinned head in
`OUT/NUMBER-intake.json` is the state that carries over.

## What it runs

Stage 1, intake:

1. [pr-head](../docs/pr-head.md): state and head. That head is the one to review.
2. [pr-files](../docs/pr-files.md) | [files-by-kind](../docs/files-by-kind.md): the shape, how much
   is code to read line by line.
3. [review-checks](../docs/review-checks.md): the review file's sections its files trigger, read
   from the default branch through the map in `--checks-config`.
4. With `--apply`: `OUT/NUMBER-checklist.md` (head, shape, checks, the stage 2 command) and
   `OUT/NUMBER-intake.json` (the pinned head). Without it, the checklist goes to standard error.

Stage 2, `--approve-reviewed SHA`, after the review:

5. Refused unless `SHA` is the head pinned at intake and still the pull request's head
   ([heads-moved](../docs/heads-moved.md)). A later push needs a new intake.
6. [ci-approve-for-commit](../docs/ci-approve-for-commit.md) `SHA`: approves the runs waiting on that
   commit only (with `--apply`; a dry run lists them).
7. The CI verdict on `SHA`: [ci-wait](../docs/ci-wait.md) with `--apply`; one look
   ([ci-runs-for-commit](../docs/ci-runs-for-commit.md) | [ci-verdict](../docs/ci-verdict.md)) in a
   dry run.
8. [stamp-from-pr-body](../docs/stamp-from-pr-body.md): `OUT/NUMBER-stamp.md`, a draft for a person to
   edit. The last event names the merge-pinned command.

## Usage

```text
python toolbox/flows/outside-pr-intake.py NUMBER --out DIR (--checks-config FILE | --checks-config-from-base PATH) [--base REF] [--kinds FILE] [--repo OWNER/NAME] [--log FILE] [--apply]
python toolbox/flows/outside-pr-intake.py NUMBER --out DIR (--checks-config ...) --approve-reviewed SHA [--timeout S] [--interval S] [--expect WORKFLOW] [--allow-red-file FILE] [--apply]
```

| Option | What it does |
|---|---|
| `--out DIR` | Where the checklist, the pinned head and the stamp draft go (your run folder). |
| `--checks-config FILE` / `--checks-config-from-base PATH` | review-checks' map of paths to review sections. |
| `--base REF` | Read the `-from-base` files with `git` from `REF` in the current checkout instead of through GitHub. |
| `--kinds FILE` | files-by-kind's own patterns. |
| `--approve-reviewed SHA` | Stage 2: the full commit the reviewer read. |
| `--timeout`, `--interval`, `--expect`, `--allow-red-file` | Passed to ci-wait (and ci-verdict). |
| `--log FILE` | Also append every event to this file (with `--apply`). |
| `--apply` | Write the files; in stage 2, approve the CI runs and wait for the verdict. |

Events: `pull-request`, `shape`, `checks`, `checklist`, `refused`, `head-moved`, `ci-approval`,
`ci-verdict`, `stamp-draft`, `handed-over`.

## Walkthrough

WALKTHROUGH

## What it touches

- Reads: the pull request, its files, CI runs and description (through `gh`); the review file and map.
- Changes, only with `--apply`: the three files in `--out` and the log; in stage 2, approves the CI
  runs waiting on the reviewed commit. Never merges, never comments.
- Calls: the pieces above (`gh` and `git` through them).

## Exit codes

`0` intake done, or CI green on the reviewed commit; `1` refused (head moved, not the pinned head, a
review section missing from the review file) or CI red; `2` bad command line; `3` CI still pending (or
the wait timed out); `4` a piece failed.

## Limits

- The review itself is a person's (or a reviewing agent's) job; the flow only makes sure it is of the
  right commit against the right checks.
- Contributors' code runs only in CI: the flow never checks it out or runs it.
