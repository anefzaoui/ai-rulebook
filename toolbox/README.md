# Toolbox

Small, plain scripts for the mechanical parts of agent work: sizing a change, waiting for CI,
merging at a pinned commit, scanning for secrets. A script does these the same way every time, in a
second, and costs no model reading. Each one is short enough to read before you run it.

## The promise

Every piece here keeps these rules. If one doesn't, that is a bug.

1. **Plain code.** One file per piece, plus a small shared [lib/](lib/) of helpers. Python 3.9 or
   newer, standard library only. No pip, no downloads, no minified or generated code, no `eval` or
   `exec`, no `shell=True`, no encoded blobs. Recipes are short POSIX `sh` files.
2. **Read-only by default.** Anything that changes state (merges, comments, cancels, approves,
   pushes, writes files, takes locks) prints exactly what it would do, and acts only with `--apply`.
   Its `--help` and its doc say so.
3. **Network only through `git` and `gh`.** Never raw HTTP, never telemetry. Each doc says what the
   piece calls.
4. **No secrets out.** No piece reads, prints or logs secrets or environment variables. The secret
   scanner reports file, line and the kind of match, never the value.
5. **Readable.** Each piece has a docstring (what, why, usage, examples, what it touches), comments
   on every step that isn't obvious, short functions, clear names and a working `--help`.
6. **Tested.** Each piece has tests in [tests/](tests/): `unittest`, no network, `gh` faked, `git`
   only on temporary local repositories.

## Start here: three recipes

A recipe chains pieces into one job. Each has a walkthrough with real output.

- **[pr-shape](recipes/pr-shape.md)**: before reviewing, see how much of a change is code to read
  line by line, and how much is tests, docs, lock files or generated output.
  `recipes/pr-shape.sh 123`
- **[merge-pinned](recipes/merge-pinned.md)**: merge one pull request at the commit that was
  reviewed, after CI is green on that commit, with its "Verified:" stamp. Dry run by default.
  `recipes/merge-pinned.sh 123 <full sha> stamp-123.md`
- **[pre-push](recipes/pre-push.md)**: before pushing, scan what the branch adds for secrets,
  private words and invisible characters. `recipes/pre-push.sh`

The other recipes: [merge-train](recipes/merge-train.md) (test several pull requests in one CI run,
merge each at its head), [merge-line](recipes/merge-line.md) (a merge queue, one at a time, with a
lock), [cancel-stale](recipes/cancel-stale.md) (cancel CI runs nobody needs) and
[ci-triage](recipes/ci-triage.md) (why is CI red, with the error lines sorted).

## How pieces fit together

Pieces talk JSON Lines: one JSON object per line on standard output, read by the next piece on
standard input. Add `--format text` to the last piece for a human summary.

```text
python toolbox/ci-runs-for-commit.py <sha> | python toolbox/ci-verdict.py --format text
python toolbox/pr-files.py 123 | python toolbox/files-by-kind.py --format text
```

`--repo OWNER/NAME` picks the GitHub repository; without it, `gh` uses the one the current folder
belongs to. Every piece has `--help`.

Exit codes are the same everywhere:

| Code | Meaning |
|---|---|
| `0` | Done; yes; green; nothing found. |
| `1` | No: a check failed, something was found, a refusal. |
| `2` | Bad command line. |
| `3` | Not yet: still pending, or the time ran out. |
| `4` | Failed: `gh` or `git` returned an error, or the input was bad. |

## The pieces

"Changes" lists what a piece does with `--apply`. Without `--apply`, every piece changes nothing.

### Pull requests

| Piece | What it does | Reads / changes | Calls |
|---|---|---|---|
| [pr-files](docs/pr-files.md) | The files a pull request (or a git range) changes, with lines added and deleted. | reads | `gh` or `git` |
| [files-by-kind](docs/files-by-kind.md) | Sorts changed files by kind (code, tests, CI, translations, generated, ...) and the check each needs. | reads | none |
| [pr-head](docs/pr-head.md) | The facts a merge depends on: state, draft, head, base, mergeable. | reads | `gh` |
| [heads-moved](docs/heads-moved.md) | Which pull requests are no longer at the commit that was reviewed? | reads | `gh` |
| [pr-wait-state](docs/pr-wait-state.md) | Waits until a pull request is merged, closed, or no longer open. | reads | `gh` |

### CI

| Piece | What it does | Reads / changes | Calls |
|---|---|---|---|
| [ci-runs-for-commit](docs/ci-runs-for-commit.md) | The GitHub Actions runs of one commit, the latest of each workflow. | reads | `gh` |
| [ci-verdict](docs/ci-verdict.md) | Green, red, pending or none, with allowed failures and their reasons. | reads | `gh` |
| [ci-wait](docs/ci-wait.md) | Waits until a commit's CI is decided; green only when seen twice. | reads | `gh` |
| [ci-failed-jobs](docs/ci-failed-jobs.md) | The jobs that failed, and the steps they failed in. | reads | `gh` |
| [ci-log-errors](docs/ci-log-errors.md) | The error lines of a job's log, without the rest. | reads | `gh` |
| [ci-is-infra](docs/ci-is-infra.md) | Does a failure look like a broken runner or network, or like a real failure? | reads | none |
| [ci-rerun-once](docs/ci-rerun-once.md) | Reruns a run's failed jobs, only if it was never rerun before. | changes: reruns | `gh` |
| [ci-job-times](docs/ci-job-times.md) | Where a run's time goes, job by job and step by step. | reads | `gh` |
| [ci-queue](docs/ci-queue.md) | Every run of a repository that has not finished. | reads | `gh` |
| [ci-stale-runs](docs/ci-stale-runs.md) | Picks the unfinished pull request runs nobody needs any more. | reads | `gh` |
| [ci-cancel](docs/ci-cancel.md) | Cancels the runs it is given. | changes: cancels | `gh` |
| [ci-approve-for-commit](docs/ci-approve-for-commit.md) | Approves the runs waiting for approval on exactly one commit. | changes: approves | `gh` |

### Merging

| Piece | What it does | Reads / changes | Calls |
|---|---|---|---|
| [merge-at-commit](docs/merge-at-commit.md) | Merges a pull request only at the exact commit that was reviewed. | changes: merges | `gh` |
| [comment-stamp](docs/comment-stamp.md) | Posts a "Verified: / Not verified:" stamp, after scanning it. | changes: comments | `gh` |
| [stamp-from-pr-body](docs/stamp-from-pr-body.md) | Drafts a stamp from a pull request's own "Verified:" lines. | reads | `gh` |
| [train-build](docs/train-build.md) | Builds one branch from several pull requests' heads; leaves out conflicts. | changes: pushes the train branch | `git`, `gh` |
| [train-holds](docs/train-holds.md) | From a train's record, the pull requests that may be merged on its strength. | reads | `gh` |
| [queue-next](docs/queue-next.md) | The next entry of a merge queue file not yet marked done. | reads | none |
| [close-superseded](docs/close-superseded.md) | Closes a pull request once the one that replaced it is merged. | changes: closes, comments | `gh` |
| [merge-commit-is-clean](docs/merge-commit-is-clean.md) | Is a merge commit exactly git's own merge of its parents? | reads | `git` |

### Git

| Piece | What it does | Reads / changes | Calls |
|---|---|---|---|
| [keep-both-sides](docs/keep-both-sides.md) | Resolves conflicts in append-only files (changelogs, roadmaps) by keeping both sides. | changes: writes the files | none |

### Safety

| Piece | What it does | Reads / changes | Calls |
|---|---|---|---|
| [scan-for-secrets](docs/scan-for-secrets.md) | Finds likely secrets and private words; never prints them. | reads | `git` (optional) |
| [scan-control-chars](docs/scan-control-chars.md) | Finds invisible characters that change what text means or how it shows. | reads | `git` (optional) |

### Agents and briefs

| Piece | What it does | Reads / changes | Calls |
|---|---|---|---|
| [lock-take](docs/lock-take.md) | Takes a named lock that agents and scripts on one machine share. | changes: the lock folder | none |
| [lock-release](docs/lock-take.md#lock-release) | Gives a lock back; needs the holder's id. | changes: the lock folder | none |
| [lock-status](docs/lock-take.md#lock-status) | Who holds which lock, since when, and why. | reads | none |

## Running the tests

From the repository's root, with any Python 3.9 or newer:

```text
python -m unittest discover -s toolbox/tests -v
```

The tests need no network and no GitHub account: `gh` is replaced by recorded answers, and `git`
runs only on temporary repositories the tests create and delete.

## Adding a piece

Copy the shape of a small one ([pr-head](pr-head.py) is a good start): a docstring with what, why,
usage, reads, changes, calls and exit codes; `lib/common.py` for `gh` calls and records; a doc in
[docs/](docs/) with real output; tests in [tests/](tests/). Keep it to one job. If two jobs share a
pipe, they are two pieces and a recipe.
