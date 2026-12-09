<sub>[Toolbox](../README.md) › CI</sub>

# ci-failed-jobs

**The jobs that failed in some CI runs, and the steps they failed in.**

## Why it exists

"CI is red" is not a finding. Agents asked why a pull request was red opened the run's web page,
read thousands of lines of logs, and sometimes blamed the first frightening line they met. The
useful order is always the same: which run, which job, which step, then the error lines of that
step. The first three are a few API calls; this piece does them, and
[ci-log-errors](ci-log-errors.md) does the last.

## Usage

```text
<run records> | python toolbox/components/ci-failed-jobs.py [--repo OWNER/NAME] [--format jsonl|text]
python toolbox/components/ci-failed-jobs.py --run ID [--run ID ...] [--repo OWNER/NAME] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| (standard input) | Run records, from [ci-runs-for-commit](ci-runs-for-commit.md) or [ci-queue](ci-queue.md). Finished runs that passed are skipped without an API call. A run still going is looked at: the jobs that already failed in it are listed (one API call). |
| `--run ID` | A run id instead (repeat for several). |
| `--repo OWNER/NAME` | The GitHub repository. |
| `--format` | `jsonl` (default) or `text`. |

Each record: `run`, `workflow`, `job_id`, `job`, `conclusion`, `failed_steps`, `url`. A run that
failed without any failed job to show (it failed to start, or GitHub no longer keeps its jobs) gets
one record with `"job_id": null` and the job `(the whole run: <conclusion>)`.

## Examples

Real output from a public repository:

```text
$ python toolbox/components/ci-failed-jobs.py --run 47585754134 --repo owner/repo
{"run": 47585754134, "workflow": "Unit and Integration Tests", "job_id": 145880247916, "job": "build (windows-latest)", "conclusion": "failure", "failed_steps": ["Run unit and integration tests"], "url": "https://github.com/owner/repo/actions/runs/47585754134/job/145880247916"}
```

```text
$ python toolbox/components/ci-failed-jobs.py --run 47585754134 --repo owner/repo --format text
Unit and Integration Tests / build (windows-latest): failure in Run unit and integration tests (job 145880247916)
$ python toolbox/components/ci-failed-jobs.py --run 47707577994 --repo owner/repo --format text
Unit and Integration Tests / (the whole run: failure): failure in no failed step recorded
```

The whole chain, from a commit to its error lines:

```sh
python toolbox/components/ci-runs-for-commit.py SHA | python toolbox/components/ci-failed-jobs.py | python toolbox/components/ci-log-errors.py --format text
```

## What it touches

- Reads: the jobs of each run that did not pass (and each `--run` itself).
- Changes: nothing. Calls: `gh`.

## Exit codes

`0` no failed job, `1` at least one failed job, `2` bad command line, `4` `gh` failed or bad input.

## Limits

- GitHub keeps job details for a limited time (90 days by default); older runs show as whole-run
  failures.
