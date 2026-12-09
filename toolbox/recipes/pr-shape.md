<sub>[Toolbox](../README.md) › Recipes</sub>

# pr-shape

**Size a change by kind of file before anyone reads it: how many lines are code to review line by
line, how many are tests, docs, translations, lock files or generated output.**

## Why it exists

A reviewer agent was given a pull request of "2,000 lines" and a fixed budget. It spent most of the
budget reading a regenerated lock file and a translation catalogue, then skimmed the forty lines of
real logic and approved a bug in them. The size of a change says little; its shape says where the
reading time should go. This recipe answers that in a second, with no model reading anything.

## What it runs

```text
pr-files  |  files-by-kind --format text --repo-root .
```

1. [pr-files](../docs/pr-files.md) lists each changed file with its added and deleted lines, from
   GitHub (a pull request number) or from git (a range).
2. [files-by-kind](../docs/files-by-kind.md) sorts those files into kinds (code, tests, CI, build
   and dependency files, lock files, generated, translation catalogues, docs, changelog, assets,
   vendored copies) and says the check each kind needs. Files marked `linguist-generated` or
   `linguist-vendored` in the current folder's `.gitattributes` count as generated or vendored.

## Usage

```text
recipes/pr-shape.sh NUMBER                    a pull request of the current folder's repository
recipes/pr-shape.sh --git origin/main...HEAD  the commits this branch adds
REPO=owner/repo recipes/pr-shape.sh NUMBER    another repository
KINDS=kinds.json recipes/pr-shape.sh NUMBER   your own rules for which path is which kind
```

| Setting | What it does |
|---|---|
| `NUMBER` or `--git RANGE` | Passed to pr-files. |
| `REPO` | The GitHub repository, `owner/name` (default: the one the current folder belongs to). |
| `KINDS` | A JSON file of extra path rules for files-by-kind (see its doc, `--config`). |
| `PYTHON` | The Python to use (default: `python3`, else `python`). |

## Walkthrough

A real run on a public repository's pull request (its name replaced by `owner/repo`):

```text
$ REPO=owner/repo recipes/pr-shape.sh 15288
2 files, 94 lines changed; 94 of them to read line by line
code by language: Go 6
  code            1 files       6 lines   -> read line by line: this is the review
  tests           1 files      88 lines   -> read: would they fail if the feature broke?
      code: pkg/cmd/pr/diff/diff.go (+5/-1)
```

What the reader learns before opening the diff: the change is six lines of code and eighty-eight of
tests. The review is those six lines, plus one question about the tests: would they fail if the
six lines were wrong? A reviewer brief can now say "read `diff.go` in full; check that the new
tests fail without it" instead of "review this pull request".

The same on a local branch, before a pull request exists. This is the branch that split the toolbox
into components, recipes and flows, part way through (the list of 52 code files is cut after the
first two):

```text
$ recipes/pr-shape.sh --git origin/main...HEAD
107 files, 4872 lines changed; 2778 of them to read line by line
code by language: Python 1552, Shell 142
  code           52 files    1694 lines   -> read line by line: this is the review
  tests          10 files    1084 lines   -> read: would they fail if the feature broke?
  docs           45 files    2094 lines   -> read for accuracy and public-safe wording
      code: toolbox/components/ci-approve-for-commit.py (+0/-0)
      code: toolbox/components/ci-cancel.py (+0/-0)
```

Here the shape says: 107 files, but the moved ones show `+0/-0` (git sees the rename), so they need a
glance, not a read. The review is the 1,694 lines of new code, file by file.

## What it touches

- Reads: the pull request's file list (`gh api`), or the git range (`git diff --numstat -M`), and
  `./.gitattributes` if there is one.
- Changes: nothing. Calls: `gh` or `git`, through the pieces.

## Exit codes

`0` done, `2` bad command line, `4` `gh` or `git` failed (the pipe stops at the first piece that
fails).

## Limits

- Kinds come from paths and file names, not from reading the files. A generated file in a plain
  folder counts as code until you add a rule for it with `KINDS`.
- GitHub lists at most 3,000 files for one pull request. For a bigger one, use `--git` on a checkout.
