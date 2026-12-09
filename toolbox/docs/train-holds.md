<sub>[Toolbox](../README.md) › Merging</sub>

# train-holds

**From a train's record, the pull requests that may be merged on the strength of the train's CI run,
each at its pinned head.**

## Why it exists

A train is only worth what it tested. A merge step was once handed the original list of candidates
instead of the list the train held, and would have merged pull requests no run had tested; another
time a contributor pushed after the train was built. So the merge step reads the train's own record
([train-build](train-build.md)'s output), and checks, right before acting, that each thing it relies
on is still true.

## Usage

```text
python toolbox/components/train-holds.py [TRAIN_RECORD] [--repo OWNER/NAME] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `TRAIN_RECORD` | train-build's output. Default: standard input. It must hold exactly one train record, from a train that was pushed. |
| `--repo OWNER/NAME` | The GitHub repository. |
| `--format` | `jsonl` (default): `{"number", "head", "train_head", "train"}` per pull request that may be merged. `text`: `NUMBER HEAD TRAIN_HEAD` per line, for shell loops. |

Checks, on GitHub, now:

1. The train branch still points to the train head that was built and tested. If not, nothing is
   printed and it exits 1.
2. For each pull request the train holds: its head is inside the train head (GitHub's compare says
   "ahead" or "identical").
3. The pull request is still open and still at that head.

Those that pass go to standard output; the others are listed on standard error with the reason.

## Examples

A real run of the piece with GitHub's answers faked as in the tests: the train holds #1 and #2, and
#2's author pushed after the train was built.

```text
$ python toolbox/components/train-holds.py train.jsonl --repo owner/repo --format text
#2: left out, its head moved to cccccccccccc after the train was built
1 aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa tttttttttttttttttttttttttttttttttttttttt
$ echo $?
1
```

A train built without `--apply` was never pushed, so nothing tested it:

```text
error: this train was never pushed (built without --apply): nothing was tested
```

This piece was not run against a real repository for this page: that needs a pushed train branch,
which a dry run does not make. Its tests cover each check.

## What it touches

- Reads: the train record; `GET repos/OWNER/NAME/branches/TRAIN`, `GET .../compare/HEAD...TRAIN_HEAD`
  and `GET .../pulls/N` for each held pull request. Changes nothing. Calls: `gh`.

## Exit codes

`0` every held pull request may be merged; `1` at least one may not, or the train branch moved (the
others are still printed); `2` bad command line; `4` `gh` failed or the record is unreadable or was
never pushed.

## Limits

- It says "the train tested this head". It does not wait for the train's CI: run
  [ci-wait](ci-wait.md) on the train head first (the [merge-train flow](../flows/merge-train.md)
  does).
