<sub>[Toolbox](../README.md) › Merging</sub>

# merge-commit-is-clean

**Is a merge commit exactly git's own merge of its two parents, or does it carry something more?**

## Why it exists

"Merge main into the branch" is the commit reviewers skip. Twice such a commit also carried a change:
once a hand-resolved conflict that dropped lines the base had, once an unrelated edit made while the
merge was open. A clean merge needs no review; anything beyond it does. Git can redo the merge in
memory and compare, so nobody has to read the merge commit's diff to find out.

## Usage

```text
python toolbox/components/merge-commit-is-clean.py COMMIT [--format jsonl|text]
```

Run it in a checkout that has the commit (fetch first). `COMMIT` is anything git understands: a SHA,
`HEAD`, a branch name.

The record: `{"commit", "parents", "clean", "conflicted", "files"}`. `conflicted` says the two parents
conflict, so the commit had to resolve them: its resolution is in `files`, and those files need a
look. `files` also lists any change made beyond the merge.

## Examples

Real output, on a merge commit of a public repository's main branch:

```text
$ python toolbox/components/merge-commit-is-clean.py 73e7b01ed --format text
CLEAN: 73e7b01ed is exactly the merge of eeff197f045c and 151cd6f54c6a
```

From the tests (a local repository): a merge where `b.txt` was also edited before committing:

```text
NOT CLEAN: HEAD added changes in 1 file(s):
  b.txt
```

## What it touches

- Reads: the local repository (`git rev-list`, `git merge-tree --write-tree`, `git rev-parse`,
  `git diff --name-only`). `merge-tree` works in memory: no files, no index, no refs change.
- Changes: nothing. Calls: `git` 2.38 or newer. No network.

## Exit codes

`0` clean, `1` not clean (extra changes or resolved conflicts), `2` bad command line or not a merge
commit, `4` `git` failed (for example the commit is not in this checkout).

## Limits

- Two parents only. An octopus merge is refused.
- Git's merge today may differ from git's merge when the commit was made if merge options differed
  (a custom merge driver, a rename limit). A difference is a reason to look, not proof of a sneaked-in
  change.
