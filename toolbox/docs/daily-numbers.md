<sub>[Toolbox](../README.md) › Outcomes</sub>

# daily-numbers

**The few numbers that say whether merging is healthy, from the outcome log, in a table of about ten
lines: the last day next to the last 30 days.**

## Why it exists

A rule is kept or dropped on evidence, and the evidence is what happened after merges, counted the
same way every day. Reverts per 100 merges, not reverts, because the number of merges grows; time
from opening to merge at the median and at the 90th percentile, because the slow tail is where work
waits; and the urgent merges listed one by one, because a lane that skips checks is only safe if
each use is looked at afterwards.

## Usage

```text
python toolbox/components/daily-numbers.py --log outcomes.jsonl --format text
python toolbox/components/daily-numbers.py --log outcomes.jsonl --line-log line.log.jsonl --ci --ci-workflow CI --format text
```

| Option | What it does |
|---|---|
| `--log FILE` | The [outcome log](outcome-log.md). |
| `--days N`, `--long N` | The two windows in days (default 1 and 30), ending at `--until` (a date, or now). |
| `--line-log FILE` | The merge line's JSON log: each urgent merge, carry-overs and re-checks. |
| `--ci`, `--ci-workflow`, `--ci-exclude`, `--branch` | How long main's CI was red in each window (one call per page of runs). |

## Examples

A real table from another project's backfilled log, the day before the window's end next to the 30
days, with main's CI read for the red time:

```text
$ daily-numbers.py --log outcomes.jsonl --until 2026-12-09 --ci --ci-workflow CI --line-log line.log.jsonl --format text
                          last 1 d   last 30 d
merges                           9         883
reverts / 100 merges           0.0         0.0
follow-up fixes                  0          66
bug reports linked               0          10
turned main red                  1           4
bad outcomes / 100            11.1         8.9
open -> merge, median h        6.2         3.9
open -> merge, p90 h          53.9        24.0
main red, hours                0.9        38.5
urgent merges (30 d): none; carried over 0, re-checks 0
```

Read it as: one merge in nine needed something after it; the slow tail (p90) is a day, and main was
red for a day and a half in the month. Rows appear once stamps or descriptions carry a `Row:` line.

## What it touches

- Reads: the log files; with `--ci`, the branch's runs. Changes nothing. Calls: `gh` (only with `--ci`).

## Exit codes

`0` done, `2` bad command line, `4` a file could not be read or gh failed.
