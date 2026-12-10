<sub>[Toolbox](../README.md) › Flows</sub>

# main-red

**When the main branch's CI turns red: the first red run, the pull request that merged just before
it, the failing jobs with their error lines, and the merge line held, with the reason in its hold
file. The hold file is the only thing it ever writes, and only with `--apply`.**

## Why it exists

The main branch turned red on a busy night, and the merge line kept merging onto it for an hour.
Each new merge was tested against a red base, and finding which merge broke it got harder with each
one. Holding the line the moment main is red, with the reason written where the next person looks,
stops that; the first red run (not the newest) points at the merge that broke it. It never reverts,
reruns or fixes anything: that is a person's call, or another flow's
([infra-rerun](infra-rerun.md) when the failure is infrastructure).

## What it runs

One look, or with `--watch` a look every `--poll` seconds until main is red or `--until` runs out:

1. [ci-first-red](../docs/ci-first-red.md) on the branch: per workflow, green or red; for a red one,
   the first run of the red streak, the pull request merged just before it, the newest red run.
2. Green: event `green`, nothing else. An old hold file stays: a person, or the step that fixed
   main, removes it.
3. Red: event `red` per red workflow; the newest red run's failing jobs with their error lines and
   a first sort, infrastructure or real (ci-failed-jobs | ci-log-errors | ci-is-infra): event
   `failing-jobs`; then the hold:
   - with `--apply`, the hold file is written (event `held`), and the [merge line](merge-line.md)
     that watches it takes no new entry and exits, freeing its lock (`held-exit`). A hold file that is already there is left as it is
     (`already-held`): someone else holds the line, maybe for this same reason;
   - without `--apply`, event `would-hold` carries the text it would write.

The hold file names the first red run, its commit and time, the pull request, and each failing job
with its failed steps and the infrastructure sort; the error lines stay in the events.


### The line's own wait

A merge line in config mode can watch main itself: with `"main_red": {"wait": true}` it checks
main's CI before each pass (the same ci-first-red and failing-job sort as this flow), waits while it
is red from a real failure, and goes on by itself once it is green, with no hold file to remove.
Workflows that do not gate merges (a nightly probe) are left out by name (`exclude_workflows`). This
flow stays for a hold with a reason written where people look, and for lines run without a config.

## Usage

```text
python toolbox/flows/main-red.py --hold FILE [--branch NAME] [--workflow NAME ...] [--limit N]
    [--max-lines N] [--watch [--poll SECONDS] [--until SECONDS]] [--log FILE] [--repo OWNER/NAME] [--apply]
```

| Option | What it does |
|---|---|
| `--hold FILE` | The merge line's hold file, the one `merge-line --hold` watches. |
| `--branch NAME` | The main branch (default `main`). |
| `--workflow NAME` | Only these workflows (repeat), for example the ones that gate merges. |
| `--limit N` | Finished runs ci-first-red reads (default 50). |
| `--max-lines N` | Error lines per failing job (default 10). |
| `--watch` | Look every `--poll` seconds (default 300) until red, or until `--until` seconds (default 3600) have passed. |
| `--log FILE` | Also append every event to this file (with `--apply`). |

## Walkthrough

A real run on this repository, which has no CI workflow:

```text
$ python toolbox/flows/main-red.py --hold line.hold --repo owner/repo
{"time": "2026-12-09T02:34:06Z", "flow": "main-red", "event": "no-runs", "branch": "main"}
```

Exit code 3, and no hold file. On a red branch the dry run prints, in this order (shapes from the
tests): `red` with `first_red`, `pull_request` and `red_runs`; `failing-jobs` with each job's
`failed_steps`, `infra` and `lines`; `would-hold` with the text below. With `--apply` that text is
the hold file:

```text
held by main-red: CI on main is red.
CI: red for 3 run(s) since run 800 at aaaaaaaaaaaa (2026-01-01T00:00:00Z), first red after #42 (https://example.invalid/pull/42).
  failing: test (linux) (Run tests); looks real
Delete this file when main is green again, then start the merge line again.
```

## What it touches

- Reads: the branch's runs, the failing jobs and their logs.
- Changes, only with `--apply`: the hold file, written once, when main is red and there is none.
- Calls: ci-first-red, ci-failed-jobs, ci-log-errors, ci-is-infra (`gh` through them).

## Exit codes

`0` green (or the watch ended green), `1` red, `2` bad command line, `3` no finished run found, `4` a
piece failed.

## Limits

- It never removes a hold, even when main is green again: one tool deciding both ways would let a
  flapping branch open the line between two red runs.
- A red scheduled workflow (a nightly job) holds the line like any other. Give `--workflow` for the
  ones that gate merges.
- The watch is a loop in one process. For days of watching, a scheduler that runs one look every
  few minutes is sturdier.
