<sub>[Toolbox](../README.md) › Pull requests</sub>

# heads-moved

**Which pull requests are no longer at the commit that was reviewed or tested?**

## Why it exists

A batch of reviewed pull requests waited in a merge queue overnight. One contributor pushed a "small
fix" after the review; the queue merged the new head because it only knew the pull request's number.
A review applies to one commit. This piece compares each pin (the commit that was checked) with the
pull request's head now, so a queue, a train or a person can stop before merging something new.

## Usage

```text
python toolbox/components/heads-moved.py [PINS_FILE] [--repo OWNER/NAME] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `PINS_FILE` | The pins, one per line. Default: standard input. |
| `--repo OWNER/NAME` | The GitHub repository. Default: the one the current folder's git remote points to. |
| `--format` | `jsonl` (default) or `text`. |

A pin line is either JSON, `{"number": 123, "head": "<sha>"}` (what [pr-head](pr-head.md) prints),
or plain text, `123 <sha>`. A SHA needs at least 7 hex digits; a short one is compared with the start
of the full one. Blank lines and lines starting with `#` are skipped.

Each result: `{"number", "pinned", "head", "state", "moved"}`.

## Examples

Real output from a public repository. The second pin was made up, so it shows as moved:

```text
$ cat pins.txt
15294 d43363f1b4a2
15288 0000000aaaa
$ python toolbox/components/heads-moved.py pins.txt --repo owner/repo --format text
#15294 open: still at its pin (pinned d43363f1b4a2, now d43363f1b4a2)
#15288 open: MOVED (pinned 0000000aaaa, now 2501ebef7da9)
$ echo $?
1
```

In a script, stop when anything moved:

```sh
python toolbox/components/heads-moved.py pins.txt || { echo "a head moved: review again"; exit 1; }
```

## What it touches

- Reads: the pins, and each pull request through GitHub's REST API.
- Changes: nothing. Calls: `gh`.

## Exit codes

`0` every pull request is open and still at its pin; `1` at least one moved or is no longer open;
`2` bad command line; `4` `gh` failed or a pin line could not be read.

## Limits

- It compares commits, not content: a force-push that recreates the same tree with a new commit
  still counts as moved. That is on purpose; a new commit needs a new look.
