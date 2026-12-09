<sub>[Toolbox](../README.md) › Recipes</sub>

# dependency-bump-intake

**For a bot's dependency pull request: everything that moved in its lock files (package, old ->
new), your platform check run on its head, and a changelog line ready to paste.**

## Why it exists

Dependency bots open a pull request per package: "Bump one package from 1.2 to 1.3". Its lock file
moves more than that, and one of those transitive moves once added a call to a system function an
older, still supported operating system lacks; the release broke there, and nobody had read past the
title. A bump needs the same three things every time: the full list of what moved, the project's
own platform check (an import list check, for example) on the result, and a changelog line. It is a
recipe, not a flow: one pass, a few seconds plus the check.

## What it runs

1. [pr-head](../docs/pr-head.md) `--format text`: the pull request, its state and head.
2. `git fetch REMOTE refs/pull/N/head` and the base; the comparison starts where the pull request
   left the base (`git merge-base`), so the base's own later bumps do not count as this one's.
3. [lockfile-changes](../docs/lockfile-changes.md) `--format text`: every package that moved.
4. [check-in-tree](../docs/check-in-tree.md) `--config CHECK`: your check, run on the head inside a
   temporary worktree, with the base branch's copy of the check's files. `-` skips it.
5. lockfile-changes `--format changelog --number N`: the line.

## Usage

```text
recipes/dependency-bump-intake.sh NUMBER CHECK_CONFIG|-
REPO=owner/repo REMOTE=origin BASE=main recipes/dependency-bump-intake.sh 123 check.json
```

| Setting | What it does |
|---|---|
| `NUMBER` | The pull request. |
| `CHECK_CONFIG` | `{"check": {"command": [...], "check_files": [...]}}`, kept outside any branch; `-` for none. |
| `REPO` | `owner/name` (default: the current folder's repository). |
| `REMOTE`, `BASE` | Where the base lives and its name (default `origin`, `main`). |

A check config for an import list check might be:

```json
{"check": {"command": ["{python}", "tools/import-list-check.py", "--oldest", "6.1"],
           "check_files": ["tools/import-list-check.py", "tools/import-lists/"]}}
```

Run it inside a checkout of the repository. It exits `1` when the check failed, `0` otherwise.

## Walkthrough

A real run on this repository, on the pull request that added this recipe (it is not a dependency
bump, so no lock file moved), with the toolbox's index test standing in for a platform check
(repository, branch and title replaced by neutral ones):

```text
$ cat check.json
{"check": {"command": ["{python}", "-I", "-m", "unittest", "discover", "-s", "toolbox/tests", "-p", "test_index.py"], "check_files": ["toolbox/tests/"]}}
$ REPO=owner/repo sh toolbox/recipes/dependency-bump-intake.sh 5 check.json
== 1. the pull request
#5 open head f31410f4dc27 (topic) mergeable  A change
== 2. what moved in the lock files (3fbac3313690..f31410f4dc27)
no lock file changed
== 3. the platform check, on the head, with the base's copy of the check
.....
----------------------------------------------------------------------
Ran 5 tests in 0.015s

OK
f31410f4dc27: the check passed; its files from the base
== 4. the changelog line
no lock file changed: no changelog line
```

For what steps 2 and 4 print on a real bump, see
[lockfile-changes](../docs/lockfile-changes.md#examples).

## What it touches

- Reads: the pull request; the lock files at both commits.
- Changes: git's fetched refs; a temporary worktree for the check (removed).
- Calls: pr-head, lockfile-changes, check-in-tree; `git`; your check.

The check runs the pull request's code if it builds it (a dependency's build script, for one): run
this on a machine where that is acceptable, or only for bots you trust.

## Exit codes

`0` the check passed (or none was given), `1` it failed, `2` bad command line, `4` `gh` or `git`
failed.

## Limits

- It reads lock files, not manifests: a version range widened in a manifest without a lock file
  change shows nothing.
- The changelog line lists packages alphabetically; move the one the title names to the front if
  your changelog prefers it.
