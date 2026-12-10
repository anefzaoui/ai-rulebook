<sub>[Toolbox](../README.md) › Flows</sub>

# nightly-sweep

**Once a day, what happened in a repository since the last sweep, in one dated report: new issues
and pull requests, comments that look like paste-and-run lures, reviewed pull requests whose heads
moved and, with `--workflow-health`, the default branch's workflows that need a look. It writes the
report and remembers where it stopped only with `--apply`.**

## Why it exists

A morning sweep that used a search filter missed an issue opened and closed overnight. A lure
("paste this PowerShell to fix the freeze") sat under a crash report for hours before anyone saw it.
And a pull request reviewed in the evening had new commits by morning, which nobody noticed until
the merge. A failed run of a release workflow sat red for days, because only pull request checks
were watched. Remembering the last number and the last time makes the sweep complete; the lure, head
and workflow checks run every time, not when someone remembers; one report makes it quick to read.

## What it runs

1. Its state file: the last number handled and the time of the last sweep. On the first run,
   `--start-after N` gives the number, and comments are read from 24 hours back.
2. [issues-since](../docs/issues-since.md) `--after N`: every issue and pull request above the last
   number, whatever its state or labels.
3. [comment-lure-scan](../docs/comment-lure-scan.md) `--since <last sweep>`: every new or edited
   comment.
4. [heads-moved](../docs/heads-moved.md) over `--pins` (`NUMBER SHA` per reviewed pull request): the
   ones whose head moved, or that were merged or closed since.
5. With `--workflow-health`: [workflow-health](../docs/workflow-health.md) on the default branch,
   the workflows whose latest run is red, too old (`--health-max-age`), or green without a job it
   exists for (`--health-expect-jobs`). Release, scheduled and manual workflows never run on a pull
   request, so nothing else watches them.
6. The report, `OUT/sweep-YYYY-MM-DD.md` (`-2`, `-3`, ... for a second sweep the same day). With
   `--apply` it is written, and the state moves to the highest number seen and this sweep's start.

## Usage

```text
python toolbox/flows/nightly-sweep.py --state FILE --out DIR [--start-after N] [--pins FILE]
    [--trust LOGIN ...] [--repo OWNER/NAME] [--format jsonl|text] [--apply]
    [--workflow-health [--health-events LIST] [--health-max-age AGE] [--health-expect-jobs "W=job,job" ...]]
```

| Option | What it does |
|---|---|
| `--state FILE` | `{"last_number": N, "last_sweep": "2026-01-01T00:00:00Z"}`. Written only with `--apply`. |
| `--out DIR` | Where the dated reports go. |
| `--start-after N` | The last number already handled, for the first run (no state file yet). |
| `--pins FILE` | Reviewed heads, one `NUMBER SHA` per line (as [heads-moved](../docs/heads-moved.md) reads them). |
| `--trust LOGIN` | Accounts whose comments the lure scan skips (repeat), such as your own. |
| `--workflow-health` | Also check the default branch's workflows; the report gets a section for the flagged ones. |
| `--health-events`, `--health-max-age`, `--health-expect-jobs` | Passed to workflow-health as `--events`, `--max-age`, `--expect-jobs` (the last one repeatable). For example `--health-events push,schedule,workflow_dispatch --health-max-age 8d --health-expect-jobs "Release=build,sign"`. |
| `--format` | `jsonl` (default): one event per step. `text`: the report itself. |

Events: `new-items`, `lures`, `heads-moved`, `workflow-health` (with `--workflow-health`), `report`,
`state-saved`. Titles in the report are shown
as code, never as links or HTML: they are other people's text. Lure comments are linked, never
quoted.

To run it every night, use your system's scheduler (cron, Task Scheduler) or a scheduled CI job
with a token that can read the repository.

## Walkthrough

A real dry run on this repository, first run, with the one pull request pinned at its head (the
repository name replaced by `owner/repo`, the report path shortened):

```text
$ python toolbox/flows/nightly-sweep.py --state sweep.json --out reports --start-after 0 --pins pins.txt --repo owner/repo
{"time": "2026-12-09T01:52:21Z", "flow": "nightly-sweep", "event": "new-items", "after": 0, "count": 1, "numbers": [1]}
{"time": "2026-12-09T01:52:21Z", "flow": "nightly-sweep", "event": "lures", "since": "2026-12-08T01:52:20Z", "count": 0, "comments": []}
{"time": "2026-12-09T01:52:22Z", "flow": "nightly-sweep", "event": "heads-moved", "count": 1, "numbers": [1]}
{"time": "2026-12-09T01:52:22Z", "flow": "nightly-sweep", "event": "report", "path": "reports/sweep-2026-12-09.md", "written": false, "note": "dry run: nothing written; --format text shows it"}
$ echo $?
1
```

The same with `--format text` (exit code 1: a pinned pull request is no longer open):

```text
# Sweep 2026-12-09

Since #0 and 2026-12-08T01:52:54Z.

## New issues and pull requests (1)

- [#1](https://github.com/owner/repo/pull/1) pr, closed, by owner (OWNER): `Toolbox: small, readable scripts for the mechanical parts`

## Comments that look like paste-and-run lures (0)

None.

## Reviewed pull requests that moved or are no longer open (1)

- #1 merged: pinned 28678d39e778, now 28678d39e778
```

## What it touches

- Reads: the state and pins files; issues, comments, accounts and pull requests through `gh`.
- Changes, only with `--apply`: the report file and the state file. It never comments, labels,
  hides or closes anything.
- Calls: issues-since, comment-lure-scan, heads-moved, workflow-health (`gh` through them).

## Exit codes

`0` swept, nothing needs a look; `1` swept, and a lure, a moved head or a workflow needs a look; `2` bad command
line (no state file and no `--start-after`); `4` a piece failed.

## Limits

- Comments are found by GitHub's `since`, which counts edits too: an old comment edited into a lure
  is found; one edited before the last sweep is not found again.
- Review comments on lines of a pull request are not scanned.
