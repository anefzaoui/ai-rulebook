<sub>[Toolbox](../README.md) › CI</sub>

# ci-verdict

**Judge a commit's CI runs: green, red, pending, or none. "None" is not green, and a red job only
passes with a written reason.**

## Why it exists

Merges went wrong both ways. One went in while most jobs were still queued, because "no failing
checks" was read as "green". Another pull request waited a day because one job failed for a reason
already traced to a different change, and there was no way to say "this job may be red, because ..."
that a script would accept and a reader could check later. This piece states the rule in one place:
nothing missing, nothing running, nothing waiting for approval, and any red job allowed only by name
and with a reason that ends up in the record.

## Usage

```text
<run records> | python toolbox/components/ci-verdict.py [--expect WORKFLOW ...] [--allow-red "NAME=REASON" ...]
                                             [--repo OWNER/NAME] [--format jsonl|text]
```

It reads the run records of one commit, as [ci-runs-for-commit](ci-runs-for-commit.md) prints them.

| Option | What it does |
|---|---|
| `--expect WORKFLOW` | A workflow that must have a run. Until it does, the verdict is pending. Use it for workflows that start late (after another workflow, or after an approval). Repeat for several. |
| `--allow-red "NAME=REASON"` | A failure that does not block. NAME is a job's exact name, a workflow's name (all its jobs), or `workflow / job`. The reason is required and is copied into the verdict, so it can go into the merge comment. Repeat for several. |
| `--running-jobs` | Also list the jobs still running or queued by name, in `"running"`: `["CI / android", ...]` (a run with no job yet: `"Lint: queued"`). A workflow often holds one slow job, and `CI: in_progress` does not say which. Costs one API call per unfinished run, so [ci-wait](ci-wait.md) asks only after its time limit. |
| `--repo OWNER/NAME` | The GitHub repository (used to list the jobs of runs that did not pass). |
| `--format` | `jsonl` (default): one verdict record. `text`: a short report. |

## The verdicts

| Verdict | When | Exit code |
|---|---|---|
| green | Every run passed (success, skipped or neutral), or failed only in allowed jobs. | 0 |
| red | A run did not pass and at least one of its failed jobs is not allowed. | 1 |
| pending | A run is not completed, waits for approval, or an `--expect`ed workflow has no run yet. | 3 |
| none | There are no runs at all. CI may not have started; that is not a pass. | 3 |

The record: `verdict`, `sha`, `runs` (count), `waiting` (what it waits for), `failing` and `allowed`
(each `{workflow, run, job}`, the allowed ones with their `reason`). A run that failed without any job
to show (it failed to start) is listed as the job `(the whole run: <conclusion>)`.

## Examples

Real output from a public repository whose bot workflow fails to start on every pull request:

```text
$ python toolbox/components/ci-runs-for-commit.py 2501ebef7da982c91056544cc5264193fc7913e0 --repo owner/repo | python toolbox/components/ci-verdict.py --repo owner/repo --format text
RED: 5 run(s) on 2501ebef7da9
  failed:  PR Triaging / (the whole run: startup_failure) (run 48058725165)
$ echo $?
1
```

A commit whose contributor's runs wait for a maintainer's approval:

```text
$ python toolbox/components/ci-runs-for-commit.py 170ccbfe762dc9398f59211bdf427e0b9dab7518 --repo owner/repo | python toolbox/components/ci-verdict.py --repo owner/repo --format text
PENDING: 3 run(s) on 170ccbfe762d
  waiting: Code Scanning: waiting for approval
  waiting: Unit and Integration Tests: waiting for approval
  failed:  PR Triaging / (the whole run: startup_failure) (run 47486710942)
$ echo $?
3
```

The same red workflow, allowed with its reason (this run went through [ci-wait](ci-wait.md), which
prints the same record):

```text
{"verdict": "green", "sha": "d43363f1b4a2b52cfd3e808bf922d883910c8eda", "runs": 5, "waiting": [], "failing": [], "allowed": [{"workflow": "PR Triaging", "run": 48076696768, "job": "(the whole run: startup_failure)", "reason": "fails to start on every pull request of this repository; not about this change"}]}
```

## What it touches

- Reads: standard input; for each run that did not pass (and, with `--running-jobs`, each unfinished
  run), its jobs (`GET .../actions/runs/ID/jobs`).
- Changes: nothing. Calls: `gh` (only for those runs).

## Exit codes

`0` green, `1` red, `2` bad command line, `3` pending or none, `4` `gh` failed or the input was not
JSON Lines.

## Limits

- It judges the runs it is given. Feed it one commit's runs; to wait for a decision, use
  [ci-wait](ci-wait.md).
- It knows GitHub Actions only (see [ci-runs-for-commit](ci-runs-for-commit.md)).
