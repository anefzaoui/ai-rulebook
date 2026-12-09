<sub>[Toolbox](../README.md) › Git</sub>

# append-only-format-migration

**Bring a pull request made before an append-only file changed format (one shared changelog became
one file per entry) up to the new format: keep the default branch's copy of the old file, and turn
only the entries the pull request itself added into files of the new format. A dry run unless you add
`--apply`.**

## Why it exists

A project moved its changelog to one file per entry to end the conflicts in that one file. Forty open
pull requests still added lines to the old file. Merging the default branch into each by hand meant
keeping both sides of the old file, then moving each new line, with the lines that continue it, into
a new file: slow, and two entries were lost along the way. The pull request's diff says exactly which
entries are its own, so the move can be mechanical.

## Usage

```text
python toolbox/components/append-only-format-migration.py --worktree DIR --number N --config FILE [--base REF] [--apply] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `--worktree DIR` | A checkout of the pull request's branch, with no uncommitted changes. |
| `--number N` | The pull request's number, for `{number}` in file names. |
| `--config FILE` | What the old and new formats look like (below). |
| `--base REF` | The default branch, already in the new format. Default `origin/main`. |
| `--apply` | Write the new files, put the old file back to the base's copy (or remove it, if the base removed it), and stage both. It never commits. |

The config:

```json
{"file": "CHANGELOG.md",
 "section_heading": "^## ",
 "entry": "^[-*] ",
 "target_dir": "changes",
 "file_name": "{number}-{index}-{slug}.md",
 "template": "{text}\n"}
```

| Key | Meaning |
|---|---|
| `file` | The old append-only file. |
| `section_heading` | A regular expression for its section headings (`## Unreleased`); an entry remembers its section. |
| `entry` | A regular expression for the first line of an entry. The lines after it belong to it (continuation lines) until a blank line, the next entry or a heading. |
| `target_dir`, `file_name` | Where each entry goes. `file_name` may use `{number}`, `{index}` (1, 2, ... among this pull request's entries), `{section}` and `{slug}` (the entry's first words). |
| `template` | The new file's text (default `{text}\n`): `{text}` is the entry without its list mark, continuation lines unindented; `{entry}` its lines exactly as they were; `{section}`, `{number}`, `{index}`, `{slug}` as above. |

How it decides: it takes the merge base of the branch and `--base`, and the lines the branch added
to the old file since then (`git diff -U0`). An entry whose first line was added is the pull
request's own and becomes a file. An older entry the pull request only extended is reported as
`edited_existing`, and an added line outside any entry (a new heading, say) as `outside_entries`:
both are left for a person. A target file that exists is never overwritten.

One record per entry (`line`, `section`, `target`, `content`, `action`: `would-write`, `written` or
`exists`), then a summary (`entries`, `edited_existing`, `outside_entries`, `merge_base`, `dry_run`).

## Examples

Real runs in a throwaway repository. `main` froze `CHANGELOG.md` and keeps entries in `changes/`;
branch `topic`, from before that, added two entries to `CHANGELOG.md`, the first with a
continuation line:

```text
$ git diff 9b4a632 c5d62c5        (the merge base, and the branch's commit)
diff --git a/CHANGELOG.md b/CHANGELOG.md
index 84796b0..47d80f8 100644
--- a/CHANGELOG.md
+++ b/CHANGELOG.md
@@ -3,6 +3,9 @@
 ## Unreleased

 - Older entry.
+- Resume downloads after a restart.
+  Works with every mirror.
+- Faster start.

 ## 1.0
```

```text
$ python toolbox/components/append-only-format-migration.py --worktree . --number 42 --config migrate.json --base main --format text
line 6 (Unreleased): would write changes/42-1-resume-downloads-after-a-restart-works.md
line 8 (Unreleased): would write changes/42-2-faster-start.md
2 entries of this pull request in CHANGELOG.md; the file would be put back to main's copy.
Dry run: nothing was written. Add --apply.
$ python toolbox/components/append-only-format-migration.py --worktree . --number 42 --config migrate.json --base main
{"line": 6, "section": "Unreleased", "target": "changes/42-1-resume-downloads-after-a-restart-works.md", "content": "Resume downloads after a restart.\nWorks with every mirror.\n", "action": "would-write"}
{"line": 8, "section": "Unreleased", "target": "changes/42-2-faster-start.md", "content": "Faster start.\n", "action": "would-write"}
{"summary": true, "file": "CHANGELOG.md", "base": "main", "merge_base": "9b4a632b50a3f94b1facdf85bb00983916da986f", "entries": 2, "edited_existing": [], "outside_entries": [], "dry_run": true}
$ python toolbox/components/append-only-format-migration.py --worktree . --number 42 --config migrate.json --base main --apply --format text
line 6 (Unreleased): wrote changes/42-1-resume-downloads-after-a-restart-works.md
line 8 (Unreleased): wrote changes/42-2-faster-start.md
2 entries of this pull request in CHANGELOG.md; the file is put back to main's copy.
$ git status --short
M  CHANGELOG.md
A  changes/42-1-resume-downloads-after-a-restart-works.md
A  changes/42-2-faster-start.md
$ cat changes/42-1-resume-downloads-after-a-restart-works.md
Resume downloads after a restart.
Works with every mirror.
```

After a commit, merging `main` is clean: both sides hold the same old file.

```text
$ git commit -qm "Changelog: one file per entry" && git merge main
 changes/1-older-entry.md | 1 +
 1 file changed, 1 insertion(+)
 create mode 100644 changes/1-older-entry.md
```

## What it touches

- Reads: the config and the worktree's history.
- Changes, only with `--apply`: the new entry files and the old file in the worktree, and git's index.
  Never commits, never pushes.
- Calls: `git`. No network.

## Exit codes

`0` every added line was migrated (or would be); `1` something needs a person (an extended older
entry, an added line outside an entry, a target that exists); `2` bad command line; `4` `git` failed,
the config is unreadable, or the worktree has uncommitted changes.

## Limits

- A blank line ends an entry, so an entry with a blank line inside it is cut there; the rest is
  reported as `outside_entries`.
- It handles one old file per run. Run it once per file.
- Then push the branch the usual way, for example with [pr-push-fixes](pr-push-fixes.md) when it is a
  contributor's branch.
