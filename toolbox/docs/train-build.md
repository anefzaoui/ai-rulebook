<sub>[Toolbox](../README.md) › Merging</sub>

# train-build

**Build one combined branch (a "merge train") from several pull requests' heads, and record exactly
which heads it holds. Pushes only with `--apply`.**

## Why it exists

Merging many reviewed pull requests one at a time costs a full CI round each, and every merge moves
the base under the next one. A train tests them together in one CI run; then each pull request is
merged on its own, at its pinned head. One lesson shaped this piece more than any other: a build step
left some pull requests out of the train (they conflicted), but the merge step was handed the
original list and would have merged pull requests no run had tested. So the build writes down what
the train actually holds, and the merge step ([train-holds](train-holds.md)) reads that record and
nothing else.

## Usage

Run it inside a clean checkout of the repository, whose `origin` is the GitHub repository.

```text
python toolbox/components/train-build.py NUMBER[@SHA] ... --branch NAME [--base NAME] [--keep-both PATTERN ...] [--apply] [--repo OWNER/NAME]
```

| Option | What it does |
|---|---|
| `NUMBER` or `NUMBER@SHA` | The pull requests, in merge order. With `@SHA` (7 or more hex digits), only that exact head is accepted: use the head you reviewed. |
| `--branch NAME` | The train branch to push to. Refused if it is the base, `main`, `master`, `trunk`, `develop` or `release`. |
| `--base NAME` | The base branch (default `main`). |
| `--keep-both PATTERN` | One more file-name pattern whose conflicts are resolved by keeping both sides (see [keep-both-sides](keep-both-sides.md)). |
| `--apply` | Push the train's head to `--branch` (force: the train branch is rebuilt from scratch each time and belongs to the train). Without it, nothing is pushed. |
| `--repo OWNER/NAME` | The GitHub repository. |

For each pull request, in order:

1. Not open, or its head is not the pin: left out.
2. Its head is fetched by `refs/pull/N/head` without touching anyone's branches or `FETCH_HEAD`.
3. Merged into the train. No conflict: in.
4. Conflicts only in append-only files (changelog, roadmap, and your `--keep-both` patterns): both
   sides kept, in.
5. Any other conflict: the merge is undone and the pull request is left out; the next one is tried.

All of this happens in a temporary worktree, removed at the end even after an error. Your checkout's
files, branch and index are never touched.

Output: one record per pull request, `{"number", "head", "held", "reason"}`, then one train record,
`{"train", "base", "base_sha", "head", "held": [numbers], "pushed"}`. Save it to a file: it is the
only true list of what the train holds. Progress goes to standard error.

## Examples

Real dry run in a clone of a public repository (nothing was pushed):

```text
$ python toolbox/components/train-build.py 15294 15288@1234567 --branch demo-train --base trunk --repo owner/repo
#15294: in
#15288: OUT, head moved from the pin 1234567 to 2501ebef7da9
train 4f15f955e147 holds [15294]; would push to demo-train
{"number": 15294, "head": "d43363f1b4a2b52cfd3e808bf922d883910c8eda", "held": true, "reason": "merged in"}
{"number": 15288, "head": "2501ebef7da982c91056544cc5264193fc7913e0", "held": false, "reason": "head moved from the pin 1234567 to 2501ebef7da9"}
{"train": "demo-train", "base": "trunk", "base_sha": "73e7b01ed3b25f7d21842031e42cee8583410bf3", "head": "4f15f955e147264e9601a6416170c6a21e07d03c", "held": [15294], "pushed": false}
```

From the tests (local repositories): four pull requests, two of which add a line to the changelog and
one of which changes the same code line as another. The changelog pair goes in with both lines kept;
the code conflict is left out:

```text
#1: in
#2: in
#3: in
#4: OUT, conflict in app.py
```

## What it touches

- Reads: each pull request (`GET repos/OWNER/NAME/pulls/N`); `git fetch` of the base and of each
  `refs/pull/N/head`.
- Changes: a temporary worktree (removed at the end) and the local `refs/remotes/origin/BASE`; with
  `--apply`, the remote train branch.
- Calls: `git`, `gh`, and [keep-both-sides](keep-both-sides.md).

## Exit codes

`0` the train holds at least one pull request, `1` it holds none, `2` bad command line (for example a
protected branch name), `4` `git` or `gh` failed.

## Limits

- Merges need a git identity (`user.name`, `user.email`) in the checkout.
- A pull request whose branch was deleted from a fork cannot be fetched and is left out.
- It finds textual conflicts only. Two changes that merge cleanly can still break each other: that is
  what the train's CI run is for.
