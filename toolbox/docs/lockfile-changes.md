<sub>[Toolbox](../README.md) › Pull requests</sub>

# lockfile-changes

**What moved in the lock files between two commits, package by package (old -> new), and a
changelog line ready to paste.**

## Why it exists

A bot's pull request says "Bump one package from 1.2 to 1.3". Its lock file moves twenty others
with it, and those are the ones nobody reads. One of them once started calling a system function
that an older, still supported operating system lacks, and the release broke there. A review of a
dependency bump starts with the whole list of what moved, read from the lock file itself, never
from the pull request's title.

## Usage

```text
python toolbox/components/lockfile-changes.py BASE HEAD [-C DIR] [--format jsonl|text|changelog]
    [--number N] [--template TEXT] [--max N]
```

| Option | What it does |
|---|---|
| `BASE HEAD` | Two commits (or anything git resolves to one). Compare from where the pull request left the base (`git merge-base`), or the base's own later bumps show up too. |
| `-C DIR` | The checkout (default: the current folder). |
| `--format` | `jsonl` (default), `text` (`file: name old -> new`), or `changelog` (one line). |
| `--number N` | The pull request's number, for the changelog line. |
| `--template TEXT` | The changelog line: `{moves}` is the list, `{number}` the number. Default `- Dependencies: {moves} (#{number})`. |
| `--max N` | How many moves the line names before "and K more" (default 6). |

Each record: `file`, `name`, `old`, `new`, `change` (`upgraded`, `downgraded`, `changed` when the
versions do not compare as numbers, `added`, `removed`). A package held at several versions at once
(common in `Cargo.lock`) reports only the versions that came or went, paired when exactly one went
and one came.

Lock files it reads: `Cargo.lock`, `uv.lock` and `poetry.lock` (their `[[package]]` blocks),
`package-lock.json` (versions 1 to 3) and `go.sum`. A changed `yarn.lock`, `pnpm-lock.yaml`,
`Gemfile.lock`, `composer.lock` and a few others are listed once with `"change": "unread"`, so you
know to read them yourself.

## Examples

A real run on a throwaway repository: a `bump` branch that moved `rfd` and, with it, a system
binding and a new package:

```text
$ python toolbox/components/lockfile-changes.py main bump
{"file": "Cargo.lock", "name": "rfd", "old": "0.17.2", "new": "0.18.0", "change": "upgraded"}
{"file": "Cargo.lock", "name": "windows-core", "old": null, "new": "0.61.0", "change": "added"}
{"file": "Cargo.lock", "name": "windows-sys", "old": "0.59.0", "new": "0.60.2", "change": "upgraded"}
$ python toolbox/components/lockfile-changes.py main bump --format text
Cargo.lock: rfd 0.17.2 -> 0.18.0
Cargo.lock: windows-core 0.61.0 (new)
Cargo.lock: windows-sys 0.59.0 -> 0.60.2
$ python toolbox/components/lockfile-changes.py main bump --format changelog --number 123
- Dependencies: rfd 0.17.2 -> 0.18.0, windows-core 0.61.0 (new), windows-sys 0.59.0 -> 0.60.2 (#123)
```

The title said one package; the lock file moved three, one of them the system binding. The
[dependency-bump-intake](../recipes/dependency-bump-intake.md) recipe runs this on a pull request,
then your platform check.

## What it touches

- Reads: the lock files at the two commits (`git diff --name-only`, `git show`).
- Changes: nothing. Calls: `git`. No network.

## Exit codes

`0` done (also when nothing moved), `2` bad command line, `4` git failed (a commit that does not exist).

## Limits

- It reads the versions only: a package whose source moved (a fork, a git dependency) at the same
  version is not reported. Read the diff of the lock file for that.
- Names are compared as they are written; a package renamed between the two commits shows as one
  removed and one added.
