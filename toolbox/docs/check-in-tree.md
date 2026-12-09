<sub>[Toolbox](../README.md) › Safety</sub>

# check-in-tree

**Run a project's own check on a commit, inside a temporary worktree of it, with the base branch's
copy of the check's files. The worktree is always removed.**

## Why it exists

Two ways a check went wrong. A check copied out of the tree into another folder looked for a
sibling file next to itself, found nothing, and stopped a good change. And a check run from the pull
request's own copy can be loosened by the pull request it judges. Running it inside the commit's
tree, with the check's own files taken from the base branch, avoids both. It is the merge-train
flow's pre-check as a piece of its own, so a recipe can run any project check the same way (the
[dependency-bump-intake](../recipes/dependency-bump-intake.md) recipe runs a platform check with it).

## Usage

```text
python toolbox/components/check-in-tree.py HEAD_COMMIT [--base REF]
    (--command TEXT --check-file PATH [--check-file PATH ...] | --config FILE) [--tail N] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `HEAD_COMMIT` | The commit to check. It must exist in the current checkout: fetch it first. |
| `--base REF` | The base branch's commit, where the check's files come from when the head changed them (default `origin/main`). |
| `--command TEXT` | The check, split like a shell would split it, run without one. `{python}` is the Python running the piece. |
| `--check-file PATH` | A file of the check; a folder ends in `/`. Repeat. Required with `--command`. |
| `--config FILE` | Instead: `{"check": {"command": [...], "check_files": [...]}}`. |
| `--tail N` | How many last lines of output the record keeps (default 20). The whole output goes to standard error. |

One record: `head`, `check_files_from` (`base` or `head`), `changed_by_head`, `exit_code`,
`passed`, `output_tail`.

## Examples

A real run on this repository: the toolbox's index test as the check, on the head of the branch
that added this piece, with the main branch as the base (the list of changed test files is cut
here, marked `...`):

```text
$ python toolbox/components/check-in-tree.py HEAD --base origin/main     --command "{python} -I -m unittest discover -s toolbox/tests -p test_index.py" --check-file toolbox/tests/
{"head": "9c30e3a417f9b499cff6a9c76f00255e0ca4f58e", "check_files_from": "base", "changed_by_head": ["toolbox/tests/test_check_in_tree.py", "toolbox/tests/test_ci_cancel.py", ...], "exit_code": 0, "passed": true, "output_tail": [".....", "----------------------------------------------------------------------", "Ran 5 tests in 0.019s", "", "OK"]}
$ python toolbox/components/check-in-tree.py HEAD --base origin/main     --command "{python} -I -m unittest discover -s toolbox/tests -p test_index.py" --check-file toolbox/tests/ --format text
9c30e3a417f9: the check passed; its files from the base
```

The branch had changed files under `toolbox/tests/`, so the main branch's copy of that folder ran
(its five index tests), inside the branch's tree: the branch's new README rows were checked by the
check the main branch already had. Files the branch added under that folder were left out of the
run, as git restores a folder exactly.

## What it touches

- Reads: the checkout's history.
- Changes: a temporary worktree, removed at the end (also after an error).
- Calls: `git`, and the check's command.

The check does whatever its command does. Name only checks you trust, and remember that a check
that builds the code runs the code under review (its build scripts, for one).

## Exit codes

`0` the check passed, `1` it failed, `2` bad command line, `4` git failed or the config is bad.

## Limits

- The base's copy replaces only the files you list. A check that imports other files of the
  repository runs the head's copy of those: list them too.
- One check per call. Several checks: several calls, or one script that runs them.
