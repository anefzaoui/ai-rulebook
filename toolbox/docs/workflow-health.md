<sub>[Toolbox](../README.md) › CI</sub>

# workflow-health

**The latest finished run of each workflow on a repository's default branch, and the ones that need
a look: red, too old, or green without a job they exist for.**

## Why it exists

Only pull request checks were watched, so a failed run of the release workflow sat red for days.
Workflows that never run on a pull request (release, scheduled, started by hand) need a look of
their own. And a manual release run went green without its signing jobs: the workflow signs only
versions of a release's shape, the branch carried a pre-release version, so the signing jobs were
skipped. "The release run passed" was true of everything but the step it was for. A colour does not
say which jobs ran; this piece reads the job list.

## Usage

```text
python toolbox/components/workflow-health.py [--branch NAME] [--events LIST] [--max-age AGE]
    [--expect-jobs "WORKFLOW=job,job" ...] [--workflow NAME ...] [--exclude-workflow NAME ...]
    [--limit N] [--repo OWNER/NAME] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `--branch NAME` | The branch. Default: the repository's default branch (one API call). |
| `--events LIST` | Only runs started by these events, comma-separated: `push,schedule,workflow_dispatch`. Default: every event but pull requests. |
| `--max-age AGE` | Flag a workflow whose judged run is older than this: `90m`, `36h`, `7d`. Default: no age limit. |
| `--expect-jobs "WORKFLOW=job one,job two"` | A green run of WORKFLOW (its name, or its file name such as `release.yml`) must hold these jobs, not skipped. Repeat for several workflows. |
| `--workflow NAME` | Only this workflow (name or file name); repeat. |
| `--exclude-workflow NAME` | Leave this workflow out; repeat. |
| `--limit N` | Finished runs read per workflow (and per event), newest first. Default 20, at most 100. |
| `--format` | `jsonl` (default): one record per workflow. `text`: one line per workflow and a summary. |

It lists the active workflows (disabled ones and GitHub's own generated jobs, such as dependency
updates, left out) and reads each one's finished runs on the branch. Pull request runs never count:
a fork's branch can share the default branch's name. The run it judges is the newest **decisive**
one: cancelled, skipped and stale runs are passed over, as [ci-first-red](ci-first-red.md) does,
because a newer push often cancels a run. A workflow is flagged when:

- that run failed: `red`;
- with `--max-age`, it is older than the limit (`stale: 9.0 days old`), or every run read was
  cancelled or skipped;
- with `--expect-jobs`, the run went green but a named job is missing (`job missing: sign`) or every
  job of that name was skipped (`job skipped: sign`). A name matches a job exactly, or a matrix job:
  `sign (windows)` is one of the `sign` jobs;
- it is named in `--expect-jobs` and has no run at all: `no run`.

A workflow with no finished run on the branch, and no expected jobs, is `none` and not flagged
(a workflow that runs only on pull requests, for example).

One record per workflow:

| Field | Meaning |
|---|---|
| `workflow`, `path` | The workflow's name and file. |
| `branch` | The branch looked at. |
| `state` | `green`, `red`, or `none` (no decisive run). |
| `run` | The judged run: `id`, `sha`, `conclusion`, `event`, `created`, `url`; or `null`. |
| `newest` | The newest finished run, whatever its conclusion (it may be a cancelled one); or `null`. |
| `age_hours` | How old the judged run is. |
| `problems` | What needs a look; empty when nothing does. |

## Examples

A real run on a public repository with eighteen workflows (the repository replaced by `owner/repo`,
trimmed to five lines):

```text
$ python toolbox/components/workflow-health.py --repo owner/repo --events push,schedule,workflow_dispatch --max-age 8d --format text
LOOK  Acceptance Tests on trunk: red; stale: 57.4 days old; run 38576005440 (workflow_dispatch, 57.4 days ago) https://github.com/owner/repo/actions/runs/38576005440
ok    Bump Go on trunk: green, run 48462931373 (schedule, 20.5 hours ago)
ok    Deployment on trunk: green, run 48656664694 (workflow_dispatch, 1.8 hours ago)
ok    Lint on trunk: green, run 48608039455 (push, 6.0 hours ago)
ok    Spam Eval on trunk: none, no decisive run
18 workflow(s) on trunk, some need a look
$ echo $?
1
```

The same repository's manual deployment run, asked for a job it does not have. The run is green;
the piece still flags it:

```text
$ python toolbox/components/workflow-health.py --repo owner/repo --workflow Deployment --expect-jobs "Deployment=release,sign" --format text
LOOK  Deployment on trunk: job missing: sign; run 48656664694 (workflow_dispatch, 1.8 hours ago) https://github.com/owner/repo/actions/runs/48656664694
1 workflow(s) on trunk, some need a look
```

The [nightly-sweep](../flows/nightly-sweep.md) flow runs it with `--workflow-health` and puts the
flagged workflows in its report, so the check happens on every sweep, not when someone remembers.

## What it touches

- Reads: the repository (`gh api repos/OWNER/NAME`, for the default branch), its workflows
  (`repos/OWNER/NAME/actions/workflows`), each workflow's finished runs on the branch
  (`.../workflows/ID/runs?branch=...&status=completed`, once per event with `--events`) and, for a
  green run with expected jobs, its jobs (`.../runs/ID/jobs`).
- Changes: nothing. Calls: `gh`.

## Exit codes

`0` nothing flagged, `1` at least one workflow flagged, `2` bad command line, `3` no workflow has a
finished run on the branch (nothing to judge), `4` `gh` failed.

## Limits

- Jobs are those of the run's latest attempt (GitHub's default). A job rerun and passed in a later
  attempt counts as passed.
- A job name that differs per run (a name holding a version) can't be expected by its exact name;
  the matrix rule matches only `NAME (...)`.
- `--limit` runs per workflow: a workflow whose last twenty runs were all cancelled shows as
  `stale` (with `--max-age`) or `none`; raise `--limit` to see further back.
