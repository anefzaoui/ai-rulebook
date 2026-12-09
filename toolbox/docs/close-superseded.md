<sub>[Toolbox](../README.md) › Merging</sub>

# close-superseded

**Close a pull request once the one that replaced it is merged, with a comment pointing to it. A dry
run unless you add `--apply`.**

## Why it exists

When a maintainer finishes someone's pull request on a new branch, or folds several into one, the
originals stay open and confuse everyone: reviewers look at them, bots rebase them, their authors
wonder what happened. Closing them by hand is easy to forget. Closing them before the replacement is
merged is worse: if the replacement is dropped, the trail is gone. So the order is the rule: the old
one closes only after the new one landed.

## Usage

```text
python toolbox/components/close-superseded.py NEW:OLD [NEW:OLD ...] [--comment TEXT] [--apply] [--repo OWNER/NAME]
```

| Option | What it does |
|---|---|
| `NEW:OLD` | The replacement and the pull request it replaces. |
| `--comment TEXT` | The comment on OLD. Default: `Superseded by #NEW, which is merged. Thank you!`. `{new}` in your text becomes NEW's number. |
| `--apply` | Really comment and close. Without it, the piece prints what it would do. |
| `--repo OWNER/NAME` | The GitHub repository. |

## Examples

Real dry run against a public repository (the "replacement" here is not merged, so nothing would
happen):

```text
$ python toolbox/components/close-superseded.py 15296:15294 --repo owner/repo
#15294: left open, its replacement #15296 is open, not merged
$ echo $?
1
```

When NEW is merged, the dry run says `#OLD: would comment and close (#NEW is merged). Add --apply to
do it.`, and with `--apply`, `#OLD: commented and closed (superseded by #NEW)`.

## What it touches

- Reads: both pull requests.
- Changes, only with `--apply`: a comment on OLD (`POST .../issues/OLD/comments`), then closes it
  (`PATCH .../pulls/OLD` with `state=closed`).
- Calls: `gh`.

## Exit codes

`0` done (closed, would close, or OLD was not open), `1` a pair was left because NEW is not merged,
`2` bad command line, `4` `gh` failed or a pair is not `NUMBER:NUMBER`.

## Limits

- Be kind in the comment: the author's work is usually inside the replacement. Say so.
