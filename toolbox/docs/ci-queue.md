<sub>[Toolbox](../README.md) › CI</sub>

# ci-queue

**Every GitHub Actions run of a repository that has not finished yet.**

## Why it exists

On a busy merge day the runners, not the reviews, were the bottleneck: dozens of queued runs tested
commits that had been replaced by newer pushes, or pull requests already merged, while the run the
next merge needed waited behind them for most of an hour. You cannot clean what you cannot see. This
is the listing; [ci-stale-runs](ci-stale-runs.md) picks what to cancel from it.

## Usage

```text
python toolbox/components/ci-queue.py [--repo OWNER/NAME] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `--repo OWNER/NAME` | The GitHub repository. Default: the one the current folder's git remote points to. |
| `--format` | `jsonl` (default): one run record per run, the shape [ci-runs-for-commit](ci-runs-for-commit.md) uses. `text`: grouped by branch, busiest first, with counts per status and the run ids. |

"Not finished" means the status is queued, in_progress, waiting, pending or requested. Each status is
one query; a run that changes status between two queries is listed once.

## Examples

Real output from a public repository (branch names replaced):

```text
$ python toolbox/components/ci-queue.py --repo owner/repo --format text
3 unfinished run(s) on 3 branch(es): 3 queued
  topic-c: 1 queued; runs 47899713451
  topic-b: 1 queued; runs 47899713679
  topic-a: 1 queued; runs 47899708158
```

What to do with it: see the [cancel-stale recipe](../recipes/cancel-stale.md).

```sh
python toolbox/components/ci-queue.py | python toolbox/components/ci-stale-runs.py | python toolbox/components/ci-cancel.py
```

## What it touches

- Reads: `GET repos/OWNER/NAME/actions/runs?status=...` for each unfinished status (every page).
- Changes: nothing. Calls: `gh`.

## Exit codes

`0` done, `2` bad command line, `4` `gh` failed.

## Limits

- GitHub's run listing can lag a few seconds behind a push.
- A very busy repository with thousands of queued runs costs one API call per hundred runs.
