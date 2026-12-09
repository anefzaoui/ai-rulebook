<sub>[Toolbox](../README.md) › Merging</sub>

# pr-wait-state

**Wait until a pull request is merged, or closed, or no longer open, and say clearly when it ends in
a state you did not wait for.**

## Why it exists

"Merge B once A is in" was done with dozens of throwaway scripts, each looping on a hard-coded
number, each a little different. Some of them went on to merge B although A had been closed without
merging. Waiting for a state is one small piece; it exits 0 only for the state you asked for, so the
next command (`&& merge B`) runs only then.

## Usage

```text
python toolbox/components/pr-wait-state.py NUMBER [--until merged|closed|not-open] [--interval SECONDS] [--timeout SECONDS] [--repo OWNER/NAME]
```

| Option | What it does |
|---|---|
| `--until` | `merged` (default), `closed` (closed without merging), or `not-open` (either). |
| `--interval SECONDS` | Time between looks (default 120). |
| `--timeout SECONDS` | Give up after this long (default 21600, six hours). |
| `--repo OWNER/NAME` | The GitHub repository. |

When it stops, it prints `{"number", "state", "head"}`.

## Examples

Real output for a public pull request that is already merged:

```text
$ python toolbox/components/pr-wait-state.py 15276 --repo owner/repo --until merged
{"number": 15276, "state": "merged", "head": "151cd6f54c6a4f81944b4dc71f6379ebea554c8e"}
```

A chain:

```sh
python toolbox/components/pr-wait-state.py 121 --until merged && toolbox/recipes/merge-pinned.sh --apply 122 <sha> stamp-122.md
```

## What it touches

- Reads: the pull request, at every look. Changes nothing. Calls: `gh`.

## Exit codes

`0` reached the state, `1` reached another final state (closed when you waited for merged, or the
reverse), `2` bad command line, `3` still open when the time ran out, `4` `gh` failed.

## Limits

- One pull request per call. For an ordered list, use a queue and the
  [merge-line flow](../flows/merge-line.md).
