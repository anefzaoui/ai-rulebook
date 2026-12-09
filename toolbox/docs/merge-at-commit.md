<sub>[Toolbox](../README.md) › Merging</sub>

# merge-at-commit

**Merge a pull request only at the exact commit that was reviewed. A dry run unless you add
`--apply`.**

## Why it exists

"Merge pull request 123" means "merge whatever 123 points to when the command runs". A contributor
pushed a last change after the review; a queue merged the new head an hour later, and code nobody had
read went in. This piece refuses unless the head is still the reviewed commit, and passes that commit
to GitHub too, so GitHub itself refuses if the head moves between the check and the merge.

It does not look at CI. The [merge-pinned recipe](../recipes/merge-pinned.md) puts the steps in order:
head still pinned, stamp ready, CI green on that commit, merge at it, post the stamp.

## Usage

```text
python toolbox/components/merge-at-commit.py NUMBER --sha SHA [--method squash|merge|rebase] [--title TEXT] [--apply] [--repo OWNER/NAME]
```

| Option | What it does |
|---|---|
| `NUMBER` | The pull request. |
| `--sha SHA` | The full 40-character commit that was reviewed and tested. A short one is refused: it could match another commit. |
| `--method` | `squash` (default), `merge` (keeps the branch's commits; use it for stacked branches), or `rebase`. |
| `--title TEXT` | The merge commit's title. Default: GitHub's (the pull request's title). |
| `--apply` | Really merge. Without it, the piece checks everything and prints what it would do. |
| `--repo OWNER/NAME` | The GitHub repository. |

It refuses when the pull request is already merged, closed, a draft, or its head is not `--sha`. When
GitHub itself refuses (the head moved at the last second, a conflict, a required check or review),
that is reported as a refusal with GitHub's reason, not as a crash.

It prints one record: `{"number", "sha", "method", "merged", "merge_commit"}`, with `dry_run: true`
or `refused: <reason>` when it applies. Progress lines go to standard error.

## Examples

Real dry run against a public repository (step 4 of the merge-pinned recipe):

```text
$ python toolbox/components/merge-at-commit.py 15294 --sha d43363f1b4a2b52cfd3e808bf922d883910c8eda --repo owner/repo
#15294: would squash-merge at d43363f1b4a2. Add --apply to merge.
{"number": 15294, "sha": "d43363f1b4a2b52cfd3e808bf922d883910c8eda", "method": "squash", "merged": false, "dry_run": true}
```

A head that moved after the review (a real run of the piece, with GitHub's answers faked as in the
tests):

```text
$ python toolbox/components/merge-at-commit.py 7 --sha aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --repo owner/repo --apply
#7: refused, its head moved: it is now bbbbbbbbbbbb, not the reviewed aaaaaaaaaaaa
{"number": 7, "sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "method": "squash", "merged": false, "refused": "its head moved: it is now bbbbbbbbbbbb, not the reviewed aaaaaaaaaaaa"}
```

## What it touches

- Reads: the pull request (`GET repos/OWNER/NAME/pulls/N`).
- Changes, only with `--apply`: merges it (`PUT repos/OWNER/NAME/pulls/N/merge` with `sha` and
  `merge_method`). Needs write access to the repository.
- Calls: `gh`.

## Exit codes

`0` merged (or would be), `1` refused (by the piece or by GitHub), `2` bad command line, `4` `gh`
failed.

## Limits

- Branch protection still applies: if your rules need a review or a check this piece does not know
  about, GitHub refuses, and the piece reports it.
