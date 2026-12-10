<sub>[Toolbox](../README.md) › Pull requests</sub>

# pr-head

**The facts about a pull request that merging depends on: its state, its head commit, its branch,
and whether it conflicts.**

## Why it exists

A merge script merged a pull request "at its head" by reading the head when it ran, hours after the
review. The contributor had pushed in between, and code nobody reviewed went in. Every merge
decision starts with this lookup, and it should be the same lookup every time: the full commit SHA,
the state (merged is not the same as closed), and whether GitHub sees a conflict.

## Usage

```text
python toolbox/components/pr-head.py NUMBER [NUMBER ...] [--repo OWNER/NAME] [--format jsonl|text]
<records with a "number" field> | python toolbox/components/pr-head.py [--repo OWNER/NAME]
```

| Option | What it does |
|---|---|
| `NUMBER ...` | One or more pull request numbers. Without any, numbers are read from the `"number"` field of JSON records on standard input. |
| `--repo OWNER/NAME` | The GitHub repository. Default: the one the current folder's git remote points to. |
| `--format` | `jsonl` (default) or `text`. |

Each record: `number`, `state` (`open`, `closed` or `merged`), `draft`, `head` (full SHA), `branch`,
`head_repo` (`null` when the fork was deleted), `base`, `mergeable` (`true`, `false` for a conflict,
`null` while GitHub is still computing it), `title`, `stacked_on` (the pull requests its description
says it builds on), `labels` (names), `author` (login) and `author_association` (`OWNER`, `MEMBER`,
`COLLABORATOR`, `CONTRIBUTOR`, ...: what risk-tier and the merge line's urgent lane read).

## Examples

Real output from a public repository:

```text
$ python toolbox/components/pr-head.py 15294 --repo owner/repo
{"number": 15294, "state": "open", "draft": false, "head": "d43363f1b4a2b52cfd3e808bf922d883910c8eda", "branch": "dependabot/go_modules/golang.org/x/crypto-0.60.0", "head_repo": "owner/repo", "base": "trunk", "mergeable": true, "title": "chore(deps): Bump golang.org/x/crypto from 0.59.0 to 0.60.0"}
```

```text
$ python toolbox/components/pr-head.py 15294 15288 --repo owner/repo --format text
#15294 open head d43363f1b4a2 (dependabot/go_modules/golang.org/x/crypto-0.60.0) mergeable  chore(deps): Bump golang.org/x/crypto from 0.59.0 to 0.60.0
#15288 open head 2501ebef7da9 (copilot/task-59704711-212613049-6ac3f956-3584-58de-b11c-aafe5e516024) mergeable  Fix truncated output from `gh pr diff --exclude`
```

Save the heads at review time, and check them later with [heads-moved](heads-moved.md):

```text
python toolbox/components/pr-head.py 15294 15288 --repo owner/repo > pins.jsonl
```

## What it touches

- Reads: each pull request through GitHub's REST API (`gh api repos/OWNER/NAME/pulls/N`).
- Changes: nothing. Calls: `gh`.

## Exit codes

`0` done, `2` bad command line, `4` `gh` failed (no such pull request, not signed in).

## Limits

- `mergeable` is GitHub's last computation. Right after a push or a base change it is `null`; ask
  again a few seconds later.
- One API call per pull request. For hundreds, mind GitHub's rate limit (5,000 calls an hour when
  signed in).
