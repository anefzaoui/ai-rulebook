<sub>[Toolbox](../README.md) › Merging</sub>

# queue-next

**The next entry of a merge queue file that is not marked done yet.**

## Why it exists

A merge line used to be a series of small scripts with the numbers written into them ("merge B once A
is done"). Changing the order meant editing a script, and editing a script while the shell runs it
made the shell execute a mix of old and new lines. The queue belongs in a data file that you edit
freely and a loop reads, one entry at a time.

## Usage

```text
python toolbox/components/queue-next.py QUEUE_FILE --done DONE_FILE [--all] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `QUEUE_FILE` | One pull request per line, in merge order, with the reviewed commit: `123 <sha>` (or a JSON record `{"number", "head"}`). Blank lines and `#` lines are skipped. |
| `--done DONE_FILE` | The entries already handled, in the same form. A missing file counts as empty. |
| `--all` | Every entry not done yet, in order, instead of the first only (the [merge-train flow](../flows/merge-train.md) takes its cars this way). |
| `--format` | `jsonl` (default): `{"number", "head"}`. `text`: `123 <sha>`, for shell loops. |

Both files are read again at every call: append to the queue while a merge line runs. A pull request
that comes back with a new head is a new entry (its old line in the done file does not match it).
Mark an entry done by appending its line to the done file; the
[merge-line flow](../flows/merge-line.md) does that.

## Examples

Real output, with the queue of the merge-line walkthrough:

```text
$ cat queue.txt
# merge order
15294 d43363f1b4a2b52cfd3e808bf922d883910c8eda
15288 2501ebef7da982c91056544cc5264193fc7913e0
$ python toolbox/components/queue-next.py queue.txt --done queue.done
{"number": 15294, "head": "d43363f1b4a2b52cfd3e808bf922d883910c8eda"}
```

When every entry is in the done file, it prints nothing and exits 1.

## What it touches

- Reads: the two files. Changes nothing. Calls nothing. No network.

## Exit codes

`0` printed the next entry, `1` the queue is finished, `2` bad command line, `4` a line could not be
read.
