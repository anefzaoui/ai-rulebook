<sub>[Toolbox](../README.md) › Pull requests</sub>

# pr-files

**List the files a pull request (or a git range) changes, with the lines added and deleted.**

## Why it exists

A reviewer agent was asked to size a large pull request and read its file list from `gh pr view`.
That command stops at 100 files, so the agent sized a change of several hundred files from its first
hundred and called it small. A list of files is data: a script fetches all of it, every time, and
spends no model tokens on it.

## Usage

```text
python toolbox/components/pr-files.py NUMBER [--repo OWNER/NAME] [--format jsonl|text]
python toolbox/components/pr-files.py --git RANGE [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `NUMBER` | The pull request number. |
| `--git RANGE` | A git range in the current checkout instead, such as `origin/main...HEAD`. Works with any git host. |
| `--repo OWNER/NAME` | The GitHub repository. Default: the one the current folder's git remote points to. |
| `--format` | `jsonl` (default): one JSON object per line, for pipes. `text`: one line per file, for people. |

Each record is `{"path": ..., "added": N, "deleted": N}`. A renamed file is listed under its new
path. A binary file counts 0 lines.

## Examples

Real output from a run against a public repository (shown here as `owner/repo`):

```text
$ python toolbox/components/pr-files.py 15294 --repo owner/repo
{"path": "go.mod", "added": 2, "deleted": 2}
{"path": "go.sum", "added": 4, "deleted": 4}
```

```text
$ python toolbox/components/pr-files.py 15288 --repo owner/repo --format text
+5      -1      pkg/cmd/pr/diff/diff.go
+87     -1      pkg/cmd/pr/diff/diff_test.go
```

Piped into [files-by-kind](files-by-kind.md), it sizes the change (this is the
[pr-shape recipe](../recipes/pr-shape.md)):

```text
$ python toolbox/components/pr-files.py --git HEAD~3..HEAD | python toolbox/components/files-by-kind.py --format text
16 files, 271 lines changed; 216 of them to read line by line
code by language: Python 216
  code            1 files     216 lines   -> read line by line: this is the review
  docs           15 files      55 lines   -> read for accuracy and public-safe wording
      code: tools/pr-shape.py (+216/-0)
```

## What it touches

- Reads: the pull request's file list through GitHub's REST API (`gh api .../pulls/N/files`,
  every page), or `git diff --numstat -M RANGE`.
- Changes: nothing.
- Calls: `gh` (with a number) or `git` (with `--git`).

## Exit codes

`0` done, `2` bad command line, `4` `gh` or `git` failed (no such pull request, not signed in, not a
git folder).

## Limits

- GitHub lists at most 3,000 files for one pull request. For a bigger one, use `--git` on a checkout.
- Line counts are git's: a file that only changed its mode counts 0 lines.
