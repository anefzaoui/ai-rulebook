<sub>[Toolbox](../README.md) › Merging</sub>

# comment-stamp

**Post a "Verified: / Not verified:" stamp as a comment on a pull request, after checking it has both
lines and no secret. A dry run unless you add `--apply`.**

## Why it exists

Every merge should say how it was verified and what was not: "Verified: real browser on Linux and
Windows. Not verified: macOS (no machine)". "None" is an allowed answer; a missing line is not. Stamps
written by hand each time drifted: one forgot the "Not verified" line, so a reader assumed everything
was checked; one pasted a path from the author's machine into a public comment. A comment is public
and stays, so the checks happen before it is posted, by script.

## Usage

```text
python toolbox/components/comment-stamp.py NUMBER --stamp FILE [--merged-at SHA] [--note TEXT] [--apply] [--repo OWNER/NAME]
```

| Option | What it does |
|---|---|
| `NUMBER` | The pull request (or issue). |
| `--stamp FILE` | The stamp: text or Markdown with a line starting `Verified:` and a line starting `Not verified:` (list dashes and bold such as `**Verified:**` are fine). |
| `--merged-at SHA` | Start the comment with `Merged at <first 12 characters>.` |
| `--note TEXT` | Add a last paragraph, for example "Tested together with ... at ...". |
| `--apply` | Really post. Without it, the piece prints the exact comment it would post. |
| `--repo OWNER/NAME` | The GitHub repository. |

Before posting, it runs [scan-for-secrets](scan-for-secrets.md) and
[scan-control-chars](scan-control-chars.md) on the stamp file and refuses on any finding (the report
names the kind, never the text). [stamp-from-pr-body](stamp-from-pr-body.md) drafts a stamp from the
pull request's own description.

## Examples

Real dry run (step 5 of the merge-pinned recipe, against a public repository):

```text
$ python toolbox/components/comment-stamp.py 15294 --stamp stamp-15294.md --merged-at d43363f1b4a2b52cfd3e808bf922d883910c8eda --repo owner/repo
#15294: would post this comment (add --apply to post it):
---
Merged at d43363f1b4a2.

Verified: read the diff in full; the unit tests ran in CI on this commit.
Not verified: Windows by hand.
---
```

A stamp without its lines (from the tests):

```text
#7: stamp refused: no line starting "Verified:"; no line starting "Not verified:" (write "Not verified: none" if nothing was left out)
```

## What it touches

- Reads: the stamp file.
- Changes, only with `--apply`: adds one comment (`POST repos/OWNER/NAME/issues/N/comments`).
- Calls: `gh`; `scan-for-secrets` and `scan-control-chars` (local, no network).

## Exit codes

`0` posted (or would be), `1` refused, `2` bad command line, `4` `gh` failed or the file is unreadable.

## Limits

- It checks that the lines exist, not that they are true. "Verified: tests pass" for a test that
  never ran is still a lie; the [Principles](../../principles.md) say why that matters.
