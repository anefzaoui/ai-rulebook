<sub>[Toolbox](../README.md) › Recipes</sub>

# pre-push

**Before a push, scan the lines the branch adds for secrets, private words and invisible
characters. Read-only; exits 1 if anything is found.**

## Why it exists

An agent writing a public page pasted an example from its own working notes, with a local folder
path and a private project name still in it, and pushed. It was visible in the diff and needed no
model to find: a pattern scan of the added lines would have stopped the push. Invisible characters
are the same kind of problem, made worse: a review can't see them at all, so only a scan finds them. This recipe is that scan, run on what the branch adds and nothing else, so old lines on the
base branch don't drown the new ones.

## What it runs

1. [scan-for-secrets](../docs/scan-for-secrets.md) `--diff RANGE`: tokens, keys, private key
   blocks, passwords in URLs, secrets assigned in code, home-folder paths with a real user name, and
   the words of your own private list (`WORDS`).
2. [scan-control-chars](../docs/scan-control-chars.md) `--diff RANGE`: control characters,
   direction overrides, zero-width characters, a stray byte-order mark, the replacement character.

Both always run, so one push shows every finding. Findings name the file, the line and the kind of
match; never the matched text.

## Usage

```text
recipes/pre-push.sh                                  the lines origin/main...HEAD adds
recipes/pre-push.sh origin/develop...HEAD            another range
WORDS=private-words.txt recipes/pre-push.sh          your private words list too
```

| Setting | What it does |
|---|---|
| `RANGE` | A git range with `..` in it (default `origin/main...HEAD`). Other arguments are ignored, so the recipe works as a git hook, where git passes the remote's name and URL. |
| `WORDS` | A file of words that must never be pushed (one per line: names, host names, internal project names). Keep this file outside the repository. A finding names the list's line number, not the word. |

As a git hook, so every push runs it:

```text
$ printf '#!/bin/sh\nexec /path/to/toolbox/recipes/pre-push.sh\n' > .git/hooks/pre-push
$ chmod +x .git/hooks/pre-push
```

## Walkthrough

On the branch that added this toolbox, with a private words list, a real run:

```text
$ WORDS=private-words.txt recipes/pre-push.sh
nothing found
nothing found
$ echo $?
0
```

In a temporary repository, a branch adding a URL with a password in it and a word with a
zero-width space inside (both made up for this page):

```text
$ recipes/pre-push.sh
1 finding(s)
b.txt:1: password in a URL
1 finding(s)
b.txt:2:12: zero-width character U+200B
pre-push: something was found in origin/main...HEAD; nothing was pushed by this check.
$ echo $?
1
```

The output says where to look, never what the secret is, so it is safe to paste into a log or a
report. Fix the lines, amend or add a commit, and run it again.

## What it touches

- Reads: `git diff -U0 RANGE` (only the added lines), and the `WORDS` file.
- Changes: nothing. Calls: `git`. No network.

## Exit codes

`0` nothing found, `1` something found (or a scanner failed; the message says which), `2` bad
command line.

## Limits

- Patterns find known shapes. A secret with no recognisable shape (a plain random word used as a
  password) is not found; keep secrets out of the working tree in the first place.
- It reads added lines only. A secret already on the base branch is not reported; scan the whole
  tree once with `scan-for-secrets --git-files`.
- A finding in a line you must keep (a test's fake token) is still a finding. Change the fake so it
  doesn't have a real token's shape, rather than teaching the scanner exceptions.
