<sub>[Toolbox](../README.md) › Recipes</sub>

# risk-replay

**Run the risk tiers over the pull requests merged lately and print the split: how many would have
been high, low or undecided, each high one with its reasons, and how many bad outcomes (reverts,
follow-up fixes, bugs, main red) fell in each tier.**

## Why it exists

A risk policy switched on without a look at the past either flags half of all changes (nobody reads
the flags) or misses the area that actually breaks. Replaying it over the last few hundred merges
answers both before it decides anything: the share it sends to the full check, the reason for each,
and whether the bad outcomes land in the high tier. A bad outcome in the low tier is a missing rule.

## What it runs

```text
outcome-log (or the log file)  |  risk-tier --records --format summary
```

1. The records: the [outcome log](../docs/outcome-log.md) file (`LOG`, the newest `LAST` lines if
   set), or a fresh outcome-log run with the arguments given (`--since DATE ...`).
2. [risk-tier](../docs/risk-tier.md) judges each record by its merge commit's diff, with `git` in
   this checkout (no GitHub call per pull request), and prints the summary.

## Usage

```text
CONFIG=risk.json LOG=outcomes.jsonl recipes/risk-replay.sh
CONFIG=risk.json LOG=outcomes.jsonl LAST=100 recipes/risk-replay.sh
CONFIG=risk.json recipes/risk-replay.sh --since 2026-11-10
```

| Setting | What it does |
|---|---|
| `CONFIG` | risk-tier's config (required). |
| `LOG`, `LAST` | The outcome log to replay, and how many of its newest lines. |
| `REPO`, `PYTHON` | As in the other recipes. |

Fetch the main branch first: each merge commit must be in the checkout.

## Walkthrough

A real replay over another project's last 30 days of merges, with its own risk config (its list of
high-risk areas, every outside author high, everything else low); the lists cut:

```text
$ CONFIG=risk.json LOG=outcomes.jsonl recipes/risk-replay.sh
tier       changes  share   bad outcomes
high           429    49%   49 (#<n> follow-up fix, #<n> bug, ...)
low            454    51%   30 (#<n> follow-up fix, ...)
undecided        0     0%   0
  high #<n>: outside author (<login>, CONTRIBUTOR); crash reporter: <path>: collects and uploads data ...
  high #<n>: deletes or moves files: <path> (content \bremove_file\b): can lose the user's files
  ...
```

What it says before anything is switched on: half the merges would get the full check (a quarter
of all merges came from outside authors), and bad outcomes were 11% of the high tier against 7% of
the low one. The 30 bad outcomes in the low tier are where to look for a missing rule; a rule whose
hits never went bad is a candidate to narrow (an `except_paths` for tests already took out the test
servers and temporary files).

## What it touches

- Reads: the log file, or GitHub through outcome-log; `git diff` of each merge commit.
- Changes: nothing. Calls: `git` (and `gh` through outcome-log when no log is given).

## Exit codes

`0` done (a high or undecided change is part of the answer, not a failure), `2` no `CONFIG`, `4` a
piece failed.
