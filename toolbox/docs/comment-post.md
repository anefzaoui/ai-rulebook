<sub>[Toolbox](../README.md) › Pull requests</sub>

# comment-post

**Post a comment, written in a file, on a pull request or an issue, after scanning it for secrets and
invisible characters. A dry run unless you add `--apply`.**

## Why it exists

A maintainer pushed fixes onto a contributor's branch and explained them in a comment typed into the
browser: one comment pasted a local path, and the next said nothing at all about why the commits
were there. Writing the comment in a file first, scanning it, and posting it with the same piece
every time keeps both out. For a "Verified: / Not verified:" stamp use
[comment-stamp](comment-stamp.md), which also checks those two lines; both use the same scan.

## Usage

```text
python toolbox/components/comment-post.py NUMBER --body FILE [--note TEXT] [--repo OWNER/NAME] [--apply]
```

| Option | What it does |
|---|---|
| `NUMBER` | The pull request or issue. |
| `--body FILE` | The comment, as Markdown. Write it in your run folder. |
| `--note TEXT` | A last paragraph, added after the file's text (for example the commit you pushed). |
| `--apply` | Post it. Without it, the exact comment is printed. |

## Examples

A real dry run on a merged pull request of this repository:

```text
$ cat changes-2.md
I moved the merge-line recipe into flows/ as you suggested, and renamed two tests so their names say what they check.
$ python toolbox/components/comment-post.py 2 --body changes-2.md --note "Pushed by a maintainer."
#2: would post this comment (add --apply to post it):
---
I moved the merge-line recipe into flows/ as you suggested, and renamed two tests so their names say what they check.

Pushed by a maintainer.
---
```

An empty file, a likely secret or an invisible character refuses it (`#7: comment refused: ...`, exit
`1`); the scanners say where and what kind, never the text.

## What it touches

- Reads: the file.
- Changes, only with `--apply`: adds one comment.
- Calls: `gh`; [scan-for-secrets](scan-for-secrets.md) and [scan-control-chars](scan-control-chars.md)
  on the file.

## Exit codes

`0` posted (or would be); `1` refused; `2` bad command line; `4` `gh` failed or the file is
unreadable.

## Limits

- `--note` is not scanned: keep it to what a script writes (a commit SHA), not free text.
