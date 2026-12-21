<sub>[Toolbox](../README.md) › Pull requests</sub>

# review-checks

**The review checks a change triggers, picked from a REVIEW.md-style file as the default branch has
it, as a checklist for the reviewer.**

## Why it exists

A reviewer read a contributor's pull request against the checklist in the pull request's own branch:
the pull request had removed the line about workflow files, and a workflow change went in unchecked.
And reading the whole checklist for every change trains people to skim it. So the checks come from
the default branch's copy, and only the sections the diff touches are listed.

## Usage

```text
python toolbox/components/pr-files.py NUMBER | python toolbox/components/review-checks.py (--config FILE | --config-from-base PATH) [--review FILE | --review-from-base PATH] [--base REF] [--repo OWNER/NAME] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `--config FILE` | The map of path patterns to review sections, from a file you trust (keep it outside the branch being judged). |
| `--config-from-base PATH` | Or: the map as the default branch has it. |
| `--review FILE` / `--review-from-base PATH` | The review file. Default: the map's `review_file` (or `REVIEW.md`), from the default branch. |
| `--base REF` | Read the `-from-base` files with `git show REF:PATH` in the current checkout. Without it they come from GitHub's copy on the repository's default branch. |
| `--format` | `jsonl` (default): one record per section; `text`: a Markdown checklist, `- [ ]` before every item. |

The map:

```json
{"review_file": "REVIEW.md",
 "always": ["Every change"],
 "sections": [
   {"heading": "Translations", "paths": ["locales/**", "*.po"]},
   {"heading": "CI workflows", "paths": [".github/workflows/**"]}]}
```

A section is triggered when one changed file matches one of its patterns (`**` crosses folders, `*`
stays inside one name; a pattern without `/` matches in any folder). `always` sections are triggered
by any change. A section's checks are the list items under its heading, up to the next heading of the
same or a higher level, each with its indented continuation lines; a section with no list gives its
paragraphs. Headings are compared without case, bold or a trailing colon.

Each record: `section`, `triggered_by` (the changed files), `items`, `found` (`false` when the
heading is not in the review file).

## Examples

A real run on a merged pull request of this repository (`owner/repo` below), with a map that points
three sections of the toolbox's own index at the paths they cover:

```json
{"review_file": "toolbox/README.md",
 "always": ["The promise"],
 "sections": [{"heading": "Adding a piece", "paths": ["toolbox/components/**", "toolbox/flows/**"]},
              {"heading": "Running the tests", "paths": ["toolbox/tests/**"]},
              {"heading": "Licence", "paths": ["LICENSE"]}]}
```

```text
$ python toolbox/components/pr-files.py 2 --repo owner/repo | python toolbox/components/review-checks.py --config review-map.json --repo owner/repo --format text
## The promise
Triggered by: README.md, agents/roles/coordinator.md, agents/roles/merge-integrator.md, agents/roles/triager.md, toolbox/README.md and 103 more

- [ ] **Plain code.** One file per piece, plus a small shared [components/lib/](../components/lib/) of helpers. Python 3.9 or newer, standard library only. No pip, no downloads, no minified or generated code, no `eval` or `exec`, no `shell=True`, no encoded blobs. Recipes are short POSIX `sh` files.
- [ ] **Read-only by default.** See above. Each piece's `--help` and its doc say what `--apply` does.
- [ ] **Network only through `git` and `gh`.** Never raw HTTP, never telemetry. Each doc says what the piece calls.
- [ ] **No secrets out.** No piece reads, prints or logs secrets or environment variables. The secret scanner reports file, line and the kind of match, never the value.
- [ ] **Readable.** Each piece has a docstring (what, why, usage, examples, what it touches), comments on every step that isn't obvious, short functions, clear names and a working `--help`. The `--help` text is the canonical doc; the pages in [docs/](../docs/) add real output.
- [ ] **Tested.** Each piece has tests in [tests/](../tests/): `unittest`, no network, `gh` faked, `git` only on temporary local repositories.

## Adding a piece
Triggered by: toolbox/components/ci-approve-for-commit.py, toolbox/components/ci-cancel.py, toolbox/components/ci-failed-jobs.py, toolbox/components/ci-is-infra.py, toolbox/components/ci-job-times.py and 42 more

- [ ] Copy the shape of a small component ([pr-head](../components/pr-head.py) is a good start): a docstring with what, why, usage, reads, changes, calls and exit codes; `lib/common.py` for `gh` calls and records; a doc in [docs/](../docs/) with real output; tests in [tests/](../tests/); and a row in the table above. Keep it to one job. If two jobs share a pipe, they are two components and a recipe; if the job waits for hours and keeps state, it is a flow (see `lib/flow.py` for the event log, the hold file and the clock the flows share).

## Running the tests
Triggered by: toolbox/tests/helpers.py, toolbox/tests/test_comment_lure_scan.py, toolbox/tests/test_flow_merge_line.py, toolbox/tests/test_flow_merge_train.py, toolbox/tests/test_flow_nightly_sweep.py and 5 more

- [ ] From the repository's root, with any Python 3.9 or newer:
- [ ] The tests need no network and no GitHub account: `gh` is replaced by recorded answers, and `git` runs only on temporary repositories the tests create and delete. `test_index.py` checks that the three tables above list exactly what is in the three folders, and that every link here works.
```

`Licence` was not triggered: the pull request did not touch `LICENSE`.

## What it touches

- Reads: standard input; the map and the review file (from disk, `git show`, or GitHub's contents API
  on the default branch).
- Changes nothing.
- Calls: `gh` (the repository's default branch and the two files) or `git show`.

## Exit codes

`0` done; `1` a configured heading is not in the review file (the record says `"found": false`, and
the checklist says to check the map); `2` bad command line; `4` `gh` or `git` failed, or bad input.

## Limits

- Only headings named in the map are ever listed. A new section in the review file needs a row in the
  map too; a heading the map names but the file lacks is reported, the other way round is not.
- Paragraph sections give each paragraph as one check, so a section written as prose gives long items.
