<sub>[Toolbox](../README.md) › Git</sub>

# keep-both-sides

**Resolve git conflicts in append-only files (changelogs, roadmaps) by keeping both sides' lines.
Refuses every other file. A dry run unless you add `--apply`.**

## Why it exists

When two branches each add a line at the top of a changelog, git calls it a conflict, though the
answer is obvious: keep both. Done by hand, over and over, that is where entries get lost or doubled.
Done by a quick regex, it once skipped every hunk whose marker label differed from the one the regex
expected. And "keep both" applied to a code file silently produces broken code, so this piece refuses
any file that is not append-only by name.

## Usage

```text
python toolbox/components/keep-both-sides.py FILE [FILE ...] [--allow PATTERN ...] [--theirs-first] [--apply]
```

| Option | What it does |
|---|---|
| `FILE ...` | Files with conflict markers, after a `git merge` that stopped. |
| `--allow PATTERN` | One more file-name pattern it may resolve (repeat for several), such as `AUTHORS*`. Built in: names starting with CHANGELOG, CHANGES, HISTORY, NEWS or ROADMAP, case ignored. |
| `--theirs-first` | Put their side's lines first (default: ours first). |
| `--apply` | Write the resolved files. Without it, the piece only says what it would keep. |

In each conflict hunk it keeps our lines, then theirs, and removes the markers. It drops:
- a line both sides added (kept once);
- a list item (`- `, `* `, `+ `) that already appears outside the conflicts (an entry the base
  already moved elsewhere).

Headings and blank lines are deduplicated only inside the hunk: `### Fixed` appears under many
releases on purpose. Lines outside the conflicts never change. A diff3 base section is dropped.
Line endings (LF or CRLF) are kept as they were. If one file's markers are unbalanced, nothing at all
is written. It never runs git: stage the files yourself (`git add`).

A marker is exactly git's: seven `<`, `|`, `=` or `>` alone or followed by a space and a label.
A heading underlined with `==========` (common in NEWS files) is text, kept with its side.

## Examples

Real run, on a conflict made for this page in a temporary repository: both branches added a line
under "Unreleased", and both changed the same line of `app.py`.

```text
$ git merge feature
Auto-merging app.py
CONFLICT (content): Merge conflict in app.py
Automatic merge failed; fix conflicts and then commit the result.
$ python toolbox/components/keep-both-sides.py CHANGELOG.md app.py
app.py: refused, not an append-only file by name (see --allow)
CHANGELOG.md: would resolve 1 hunk(s), keeping 1 line(s) of ours and 1 of theirs, 0 repeat(s) dropped
$ python toolbox/components/keep-both-sides.py CHANGELOG.md --apply
CHANGELOG.md: resolved 1 hunk(s), keeping 1 line(s) of ours and 1 of theirs, 0 repeat(s) dropped
$ head -6 CHANGELOG.md
# Changelog

## Unreleased
- Smaller download
- Dark theme
- Faster start-up
```

`app.py` stays conflicted, for a person.

A file whose format changed on one side is refused (a real run: the main branch had moved its
changelog to one file per entry; the pull request, older, still had the old file):

```text
$ keep-both-sides.py CHANGELOG.md
CHANGELOG.md: refused, their side removed 874 of the merge base's lines (more than 10): it was
rewritten, not appended to (a format change?); keeping both sides would bring the old lines back;
use append-only-format-migration (or a flow that runs it) to move the pull request's own entries
into the new format
```

Without that check, the same merge kept 894 lines of the old file.

## What it touches

- Reads: the files you name. Changes, only with `--apply`: those files, in place.
- Calls: nothing. No network.

## Exit codes

`0` resolved (or would be), or no conflict found; `1` a file was refused; `2` bad command line; `4` a
file is unreadable or its markers are unbalanced (nothing written).

## Limits

- Order: ours then theirs. In a changelog with newest entries on top, check that the order reads
  right after a merge, and use `--theirs-first` when it does not.
- It knows nothing about what the lines mean. Two entries that say the same thing in different words
  both stay.
