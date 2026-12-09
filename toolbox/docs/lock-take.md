<sub>[Toolbox](../README.md) › Agents and briefs</sub>

# lock-take, lock-release, lock-status

**Named locks that agents and scripts on one machine share: take one, see who holds what, give it
back. Taking and releasing are dry runs unless you add `--apply`.**

The three pieces work together, so they share this page.

## Why they exist

Several agents on one machine shared a screen, a virtual machine and a few build slots by
convention. Two of them typed into the same window; two builds at once filled a disk. Later, a
cleanup step removed "every lock folder newer than my start", which included another agent's live
lock, so two jobs ran at the same time again. A lock that says who holds it, since when and why makes
the convention checkable; a lock that only its holder can release (it needs the holder's id) makes
cleanups safe.

## How a lock works

A lock is a folder, `NAME.lock`, in a shared locks folder (default: the machine's temporary folder
plus `agent-locks`; `--dir` chooses another). Creating a folder is atomic on every common file
system: when two processes try at once, exactly one succeeds. Inside, `owner.json` holds the
holder's random id, note, host, process id and the time it was taken. Names are plain words
(letters, digits, `.`, `_`, `-`), so a name can never point outside the locks folder.

## lock-take

```text
python toolbox/components/lock-take.py NAME [--note TEXT] [--wait SECONDS] [--stale-after SECONDS --break-stale] [--dir FOLDER] [--format jsonl|text] [--apply]
```

| Option | What it does |
|---|---|
| `--note TEXT` | What you hold it for; others see it. |
| `--wait SECONDS` | Keep trying (every 10 seconds) this long. |
| `--stale-after SECONDS` with `--break-stale` | Take over a lock older than this. Both are needed, on purpose. Check first that the holder is really gone. |
| `--format` | `jsonl` (default): `{"name", "id", "path"}`. `text`: the id alone, for a shell variable. |
| `--apply` | Really take it. Without it, the piece says whether it is free. |

Exit codes: `0` taken (or would be), `1` held by someone else, `2` bad command line, `3` still held
when `--wait` ran out, `4` the locks folder cannot be written or the name is not allowed.

## lock-release

```text
python toolbox/components/lock-release.py NAME --id ID [--dir FOLDER] [--apply]
```

Removes the lock only if its owner file carries your id, and only if the folder holds nothing but
that file. Release in a step that always runs (`finally`, or `trap ... EXIT` in a shell), so a
stopped job does not leave its lock behind.

Exit codes: `0` released (or would be), `1` refused (wrong id, not held, or not a lock these pieces
made), `2` bad command line, `4` the folder could not be removed.

## lock-status

```text
python toolbox/components/lock-status.py [NAME] [--stale-after SECONDS] [--dir FOLDER] [--format jsonl|text]
```

Lists who holds which lock, since how long, and why; with `--stale-after`, whether each is older
than that. It never prints a holder's id. Exit codes: `0` done (with a NAME: it is held), `1` the
named lock is free, `2` bad command line.

## Examples

Real run, in a locks folder made for this page (the host name is replaced, and the path is shown with
`/` as on Linux and macOS):

```text
$ python toolbox/components/lock-take.py screen --note "checking the settings window" --dir demo/locks
would take lock 'screen' at demo/locks/screen.lock (now: free). Add --apply to take it.
$ ID=$(python toolbox/components/lock-take.py screen --note "checking the settings window" --dir demo/locks --apply --format text)
$ python toolbox/components/lock-take.py screen --dir demo/locks --apply
lock 'screen' held by build-box pid 11856 for 0 s: checking the settings window
$ echo $?
1
$ python toolbox/components/lock-status.py --dir demo/locks --format text
screen: held by build-box pid 11856 for 0 s: checking the settings window
$ python toolbox/components/lock-release.py screen --id wrong-id --dir demo/locks --apply
lock 'screen': refused, the id does not match: it is held by build-box pid 11856
$ python toolbox/components/lock-release.py screen --id "$ID" --dir demo/locks --apply
released lock 'screen'
$ python toolbox/components/lock-status.py --dir demo/locks --format text
no locks in demo/locks
```

In a shell script:

```sh
LOCK_ID=$(python toolbox/components/lock-take.py merge-line --wait 3600 --note "merge line" --format text --apply) || exit 1
trap 'python toolbox/components/lock-release.py merge-line --id "$LOCK_ID" --apply' EXIT
```

## What they touch

- Read: the locks folder. Change, only with `--apply`: create or remove `NAME.lock` and its
  `owner.json`. Nothing else is ever deleted: release removes one known file and then an empty folder.
- Call: nothing. No network.

## Limits

- One machine only: the lock lives in a local folder. Locks across machines need a shared service.
- A lock held by a process that crashed stays until someone breaks it. The pieces never guess that a
  holder is dead from its process id: on some systems that check can harm the process.
