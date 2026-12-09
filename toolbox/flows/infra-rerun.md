<sub>[Toolbox](../README.md) › Flows</sub>

# infra-rerun

**For a failed CI run: is every failure infrastructure (a rate limit, a package mirror's server
error, a runner that went away)? Then rerun the failed jobs once and write it down. A real failure
is never rerun. A dry run unless you add `--apply`.**

## Why it exists

The rule is "no rerun until green". Mirror 503s and API rate limits still failed jobs every day,
and people reran them by hand: sometimes twice, sometimes along with a real failure in the same run,
seldom with a note. The exception (one rerun, said as such, only for infrastructure) is easy to
state and easy to bend. Here it is code: the sort is [ci-is-infra](../docs/ci-is-infra.md)'s, the
"once" is [ci-rerun-once](../docs/ci-rerun-once.md)'s and the log's, and a real failure has no path
to a rerun.

## What it runs

For each run (`--run ID`, or every failed run of a commit with `--sha`):

1. A run the log already shows as rerun: left alone (`already-rerun`).
2. Its failed jobs, their error lines, and a first sort: ci-failed-jobs | ci-log-errors |
   ci-is-infra (the [ci-triage](../recipes/ci-triage.md) recipe's pipe). No failed job: `not-failed`.
3. Any job that looks real: nothing is rerun (`real-failure`, with every job and its lines). GitHub
   reruns a run's failed jobs together, so rerunning the infrastructure ones would rerun the real
   one with them; and the run stays red until the real failure is fixed anyway.
4. Every job looks like infrastructure: ci-rerun-once reruns the failed jobs (with `--apply`;
   `would-rerun` without), and refuses a run on its second attempt (`refused`).

With `--apply` every event is also appended to `--log`; the `rerun` line carries `said_as`, the
sentence to paste where people read it: "one infrastructure rerun of build: server error".

## Usage

```text
python toolbox/flows/infra-rerun.py (--run ID [--run ID ...] | --sha SHA) [--log FILE]
    [--pattern "REGEX=NAME" ...] [--max-lines N] [--repo OWNER/NAME] [--apply]
```

| Option | What it does |
|---|---|
| `--run ID` | A run to look at (repeat). |
| `--sha SHA` | Instead: every failed, finished run of this commit (the latest run of each workflow). |
| `--log FILE` | The rerun log: read for runs already rerun, appended to. Required with `--apply`. |
| `--pattern "REGEX=NAME"` | One more infrastructure shape, for ci-is-infra (your own mirror, for one). |
| `--max-lines N` | Error lines kept per job (default 10). |

Events: `already-rerun`, `not-failed`, `real-failure`, `would-rerun`, `rerun`, `refused`,
`no-failed-runs`.

## Walkthrough

A real dry run on this repository's main branch head (it has no CI workflow, so no run failed):

```text
$ python toolbox/flows/infra-rerun.py --sha 6e65f24671e30e6522ebd02b69074e971beca739 --repo owner/repo
{"time": "2026-12-09T02:39:17Z", "flow": "infra-rerun", "event": "no-failed-runs", "sha": "6e65f24671e30e6522ebd02b69074e971beca739", "note": "no finished run of this commit failed"}
```

The other paths (a mirror's 503 rerun once and logged; a second call refused by the log; a real
failure beside an infrastructure one, not rerun) are in its tests, with GitHub faked and the real
ci-is-infra sorting the lines.

## What it touches

- Reads: the runs, their failed jobs and logs; the log file.
- Changes, only with `--apply`: reruns the failed jobs of runs whose failures are all
  infrastructure; appends to the log.
- Calls: ci-runs-for-commit, ci-failed-jobs, ci-log-errors, ci-is-infra, ci-rerun-once.

## Exit codes

`0` every failed run was rerun (or would be), or nothing had failed; `1` at least one run has a real
failure, was refused, or was rerun before; `2` bad command line; `4` a piece failed.

## Limits

- ci-is-infra is a first sort by known shapes, not a ruling. A real failure that prints "503" (a
  test of your own error page) looks like infrastructure: add your own shapes with care, and read
  the lines in the `would-rerun` event before the first `--apply` on a new project.
- It does not wait for the rerun's result. Use [ci-wait](../docs/ci-wait.md) on the commit for that.
