<sub>[Toolbox](../README.md) › CI</sub>

# ci-runs-for-commit

**The GitHub Actions runs of one commit: the latest run of each workflow.**

## Why it exists

Two opposite mistakes, both from reading CI state by eye. A merge script asked "are any checks
failing?" right after approving a contributor's workflows; only one workflow had created its jobs
yet, nothing was failing, and it merged while the rest were still queued. Another time a commit
looked red because an old run, cancelled when a newer run of the same workflow replaced it, was still
in the list. Listing runs per workflow, latest first, gives the true picture.
[ci-verdict](ci-verdict.md) then judges it.

## Usage

```text
python toolbox/components/ci-runs-for-commit.py SHA [--all] [--repo OWNER/NAME] [--format jsonl|text]
<records with a "head" field> | python toolbox/components/ci-runs-for-commit.py [--repo OWNER/NAME]
```

| Option | What it does |
|---|---|
| `SHA` | The commit. Without it, the `"head"` field of each record on standard input (what [pr-head](pr-head.md) prints). |
| `--all` | Every run, including older runs of a workflow that a newer run replaced. |
| `--repo OWNER/NAME` | The GitHub repository. Default: the one the current folder's git remote points to. |
| `--format` | `jsonl` (default) or `text`. |

Each record (the same shape every CI piece uses): `id`, `sha`, `workflow`, `workflow_id`, `status`
(queued, in_progress, waiting, pending, requested, completed), `conclusion` (null until completed),
`event`, `branch`, `head_repo`, `pull_requests`, `attempt`, `url`.

## Examples

Real output from a public repository:

```text
$ python toolbox/components/ci-runs-for-commit.py 2501ebef7da982c91056544cc5264193fc7913e0 --repo owner/repo --format text
2501ebef7da9 Code Scanning: completed success (run 47973556010, attempt 2)
2501ebef7da9 Lint: completed success (run 47973555940, attempt 2)
2501ebef7da9 PR Triaging: completed startup_failure (run 48058725165, attempt 1)
2501ebef7da9 Running Copilot Code Review: completed success (run 47973568714, attempt 1)
2501ebef7da9 Unit and Integration Tests: completed success (run 47973555979, attempt 2)
```

From a pull request number to its CI, in one line:

```sh
python toolbox/components/pr-head.py 15288 --repo owner/repo | python toolbox/components/ci-runs-for-commit.py --repo owner/repo
```

## What it touches

- Reads: `GET repos/OWNER/NAME/actions/runs?head_sha=SHA` (every page).
- Changes: nothing. Calls: `gh`.

## Exit codes

`0` done (an empty list is still done: ask [ci-verdict](ci-verdict.md) what it means), `2` bad
command line, `4` `gh` failed.

## Limits

- GitHub Actions only. Checks reported by other CI services (commit statuses, other apps' check
  runs) are not listed.
- "Latest" means the highest run id per workflow. A rerun keeps its run id and raises `attempt`.
