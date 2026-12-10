<sub>[Toolbox](../README.md) › Recipes</sub>

# checks-before-coding

**The review checks a task will trigger, from the files it will touch, before anyone writes code:
a checklist ready to paste into the brief as its `{REVIEW_CHECKS}`.**

## Why it exists

The review checklist used to meet a change at the end, when the reviewer read it: a builder who
never saw the "removing a file" check wrote a delete that only the user's own files could hit, and
the fix came a round later. The checks a change will meet are known as soon as the files it will
touch are: give them to the builder with the task, and the first round already answers them.

## What it runs

```text
git ls-files (each glob)  |  review-checks --format text
```

1. Each argument is a path or a glob (`'src/update/**'`, `src/net/*.rs`). A glob or a folder is
   expanded with `git ls-files` in the current checkout; a path that does not exist yet (a new
   file) is kept as it is.
2. [review-checks](../docs/review-checks.md) picks the sections of the review file those paths
   trigger, from the base branch's copy of the map and of the review file, and prints them as a
   Markdown checklist.

## Usage

```text
MAP=review-map.json recipes/checks-before-coding.sh src/update/ 'installer/**' docs/guide.md
MAP_FROM_BASE=tools/review-map.json BASE=origin/main recipes/checks-before-coding.sh 'src/net/*.rs'
```

| Setting | What it does |
|---|---|
| `MAP` or `MAP_FROM_BASE` | review-checks' path-to-section map: a file you trust, or a path read from the base branch. |
| `REVIEW` | The review file to read instead of the map's `review_file` from the base branch. |
| `BASE` | Read the `-from-base` files with `git show BASE:PATH` (a local checkout) instead of GitHub. |
| `REPO`, `PYTHON` | As in the other recipes. |

## Walkthrough

A real run on another project's checkout, for a task that will touch two dialog files and the
video tests (lines cut at 100 characters):

```text
$ MAP=review-map.json BASE=origin/main recipes/checks-before-coding.sh src/app/videodlg.rs src/app/gallerydlg.rs 'tests/video*'
## Every PR
Triggered by: src/app/gallerydlg.rs, src/app/videodlg.rs, tests/video*

- [ ] It was run the way a user runs it, as the verify skill says, and its `Verified:` and ...
- [ ] The review and the merge are for the same commit (merge with that commit's SHA).

## Windows and their sizes
Triggered by: src/app/gallerydlg.rs, src/app/videodlg.rs

- [ ] The size is measured on the real window, not only worked out: check a theme that draws ...

## Tests
Triggered by: tests/video*

- [ ] It doesn't pass by luck: it waits for the thing itself (a `sleep-ok:` pause is a poll ...
```

The coordinator pastes that block into the feature builder's `{REVIEW_CHECKS}` slot; the builder
answers each item in its first report, and the reviewer checks the answers instead of discovering
the items.

## What it touches

- Reads: `git ls-files` in the current folder; the map and the review file (review-checks).
- Changes: nothing. Calls: `git`, and `gh` only when the map or review file is read from GitHub.

## Exit codes

review-checks' own: `0` done, `1` a configured heading is missing from the review file, `2` bad
command line (also: no path given, or neither `MAP` nor `MAP_FROM_BASE` set), `4` gh or git failed.
