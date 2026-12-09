<sub>[Toolbox](../README.md) › Merging</sub>

# stamp-from-pr-body

**Draft a merge stamp from the "Verified:" and "Not verified:" lines a pull request's description
already holds.**

## Why it exists

Writing the stamps for a batch of reviewed pull requests by hand took longer than the merges, and two
came out with the "Not verified" part missing. The author already wrote what they verified; the
reviewer adds what they checked on top. A draft that starts from the author's own words keeps both
visible, and says plainly when the author wrote nothing. It only prints: you read the draft, fix it,
save it, and post it with [comment-stamp](comment-stamp.md).

## Usage

```text
python toolbox/components/stamp-from-pr-body.py NUMBER [--add TEXT] [--repo OWNER/NAME] > stamp-NUMBER.md
```

| Option | What it does |
|---|---|
| `NUMBER` | The pull request. |
| `--add TEXT` | What you verified yourself, added to the end of the Verified line. |
| `--repo OWNER/NAME` | The GitHub repository. |

Output, two lines:

```text
Verified: <the description's Verified line> <--add text>
Not verified: <the description's Not verified line, or "none stated in the pull request">
```

## Examples

Real output for a public pull request whose description has no such lines:

```text
$ python toolbox/components/stamp-from-pr-body.py 15288 --repo owner/repo --add "Reviewed in full."
Verified: (no Verified line in the pull request) Reviewed in full.
Not verified: none stated in the pull request
$ echo $?
1
```

For a description with `- **Verified:** real app on Linux.` and `**Not verified**: macOS.` (from the
tests):

```text
Verified: real app on Linux. Reviewed in full.
Not verified: macOS.
```

## What it touches

- Reads: the pull request's description. Changes nothing (it prints). Calls: `gh`.

## Exit codes

`0` both lines found, `1` no Verified line in the description (the draft says so), `2` bad command
line, `4` `gh` failed.

## Limits

- Only the first Verified and the first Not verified line are taken. A description that spreads
  them over a list needs a hand edit of the draft.
