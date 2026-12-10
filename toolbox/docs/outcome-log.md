<sub>[Toolbox](../README.md) › Outcomes</sub>

# outcome-log

**What became of every pull request merged in a date range: reverted, followed by a fix, a bug
report linked to it, main's CI turned red by it, or clean. One record per merged pull request, kept
as a log and read back by [daily-numbers](daily-numbers.md) and the [risk replay](../recipes/risk-replay.md).**

## Why it exists

Review comments are opinions, and a rule judged by how many comments it produced keeps growing.
What happened after a merge has one source of truth: it was reverted, fixed again, reported, or it
turned main red. Counting those per merge tells which checks earn their keep and which rules can
go, and points at each miss that needs a better design, a test or a checklist line.

## Usage

```text
python toolbox/components/outcome-log.py --since 2026-11-10 --format text
python toolbox/components/outcome-log.py --since 2026-11-10 --until 2026-12-09 --ci --ci-workflow CI \
    --stamps 'stamps/{number}.md' --update outcomes.jsonl
```

Run it in a checkout with the main branch fetched. It reads the closed pull requests page by page
(one call per 100, newest updated first, until the pages are older than `--since`), the main
branch's history with `git`, the bug-labelled issues (one call per page) and, with `--ci`, the main
branch's runs (one call per page). Never one call per pull request.

| Field | How it is found |
|---|---|
| `reverted_by` | A later main commit saying `This reverts commit <its merge commit>`, or a later pull request titled "Revert ..." naming it. |
| `follow_ups` | A later merged pull request within `--fix-days` (default 14) whose title or body ties a fix to it (`--fix-ref`: "regression from #N", "broken by #N", "follow-up to #N", "fix ... from #N"): `names it`. Or a later main commit within `--fix-days` whose subject says fix (`--fix-word`; "fixes #12", an issue it closes, does not count) and that changes lines this pull request wrote (`git blame` of the fix's parent on the lines the fix removed or changed): `same lines`. |
| `bug_issues` | Issues labelled `--bug-label`, opened after the merge, naming it. An issue naming more than `--bug-max-refs` pull requests (a collecting list) counts only through the `--fix-ref` patterns. |
| `turned_main_red` | With `--ci`: the workflows whose red streak on main began at its merge commit (the same rules as [ci-first-red](ci-first-red.md)). |
| `row` | The brief or role that produced it, from a `Row:` / `Role:` / `Brief:` line in its stamp (`--stamps`) or description (`--row-pattern`). |
| `outcome`, `bad` | The worst of `reverted`, `follow-up fix`, `bug`, `main red`, else `clean`; `bad` when not clean. |
| `caught_by` | Always empty here: which check would have caught it is a person's answer. |

`--update FILE` merges the records into a log file (sorted by number, written atomically): new
ones added, known ones refreshed, and a person's `caught_by` and `note...` fields kept. That is how
a month is backfilled once and then kept up each day with a short `--since`.

## Examples

A real backfill of another project's last 30 days, trimmed:

```text
$ outcome-log.py --since 2026-11-10 --until 2026-12-09 --ci --ci-workflow CI --format text
883 merged: 804 clean, 66 follow-up fix, 9 bug, 4 main red
#<n> follow-up fix: fix #<m> (same lines)  [<title>]
...
```

## What it touches

- Reads: pull requests, issues and runs through GitHub's list calls; `git log`, `git diff`,
  `git blame` in this checkout; stamp files.
- Changes: nothing, except the log file with `--update`. Calls: `gh`, `git`.

## Exit codes

`0` done, `2` bad command line, `4` gh or git failed.

## Limits

- "Same lines" is a mechanical sign, not a verdict: a later fix touching a line can be a fix of
  something older that line held. The person filling `caught_by` decides; the numbers count signs.
- A bug report that links a pull request only through GitHub's timeline (no number in its text)
  is not found: reading timelines costs a call per issue.
- Runs are read newest first, a page at a time; on a busy branch, runs that start during the read
  shift the pages, so two reads can name a different first red run for the same streak.
- Squash and merge commits are both read; a pull request merged by a rebase has no single commit
  and its lines blame to several.
