<sub>[Toolbox](../README.md) › CI</sub>

# ci-job-times

**Where a CI run's time goes, job by job and step by step, in minutes.**

## Why it exists

When CI became the bottleneck, the first plan was to speed up the test suite. The numbers said
otherwise: most of a round went into a toolchain download and a cold build cache, in jobs nobody had
suspected. Guessing from memory picks the wrong target; the job and step times are in the API, and
this prints them, slowest first.

## Usage

```text
python toolbox/components/ci-job-times.py --run ID           [--min-step SECONDS] [--repo OWNER/NAME] [--format jsonl|text]
python toolbox/components/ci-job-times.py --workflow NAME    [--min-step SECONDS] [--repo OWNER/NAME] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `--run ID` | A run. |
| `--workflow NAME` | A workflow, by its name or its file name; its latest successful run is used. |
| `--min-step SECONDS` | List steps that took at least this long (default 30). |
| `--repo OWNER/NAME` | The GitHub repository. |
| `--format` | `jsonl` (default): one record per job, `{run, job, labels, minutes, steps: [{name, minutes}]}`. `text`: jobs slowest first, with their slow steps. |

## Examples

Real output from a public repository:

```text
$ python toolbox/components/ci-job-times.py --workflow Lint --repo owner/repo --format text
run 48169857316: 2 job(s), slowest first
  2.8 min  lint  [ubuntu-latest]
      1.3 min  Ensure Go source and modules are up to date
      0.5 min  golangci-lint
      0.7 min  Verify license generation
  0.4 min  govulncheck  [ubuntu-latest]
```

```text
$ python toolbox/components/ci-job-times.py --workflow lint.yml --repo owner/repo --min-step 20
{"run": 48169857316, "job": "lint", "labels": ["ubuntu-latest"], "minutes": 2.8, "steps": [{"name": "Ensure Go source and modules are up to date", "minutes": 1.3}, {"name": "golangci-lint", "minutes": 0.5}, {"name": "Verify license generation", "minutes": 0.7}]}
{"run": 48169857316, "job": "govulncheck", "labels": ["ubuntu-latest"], "minutes": 0.4, "steps": []}
```

## What it touches

- Reads: the workflow list and its latest successful run (with `--workflow`), and the run's jobs.
- Changes: nothing. Calls: `gh`.

## Exit codes

`0` done, `2` bad command line, `4` `gh` failed, or no workflow of that name, or no successful run.

## Limits

- Wall-clock minutes from GitHub's timestamps, not billed minutes. A job that waited for a runner
  does not count its waiting time.
- One run is one sample. Compare a few runs before you decide what to speed up.
