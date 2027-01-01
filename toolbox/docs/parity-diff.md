<sub>[Toolbox](../README.md) › Servers</sub>

# parity-diff

**Compares two server inventories item by item: every folder, table, service, app and container
that is missing, short or different on the new server, also when the totals agree.**

## Why it exists

On a real migration the totals matched and the copy was still incomplete: thousands of mail
messages sat in subfolders the copy had dropped, and the total came out right because other
messages had landed elsewhere. A bulk restore reported OK while it skipped data. Two long lists
compared by eye miss exactly those lines. This compares every item of two
[host-inventory](host-inventory.md) files the same way every time, and says what it allowed.

## Usage

```text
python toolbox/components/parity-diff.py OLD NEW [--rule KIND=RULE ...] [--ignore GLOB ...]
                                                 [--map OLD=NEW ...] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `OLD`, `NEW` | The two inventories: JSON Lines from host-inventory, or TSV lines `KIND<TAB>KEY<TAB>VALUE` (`#` comments and blank lines skipped). One of them may be `-`, standard input. |
| `--rule KIND=exact` | The default for every kind: equal, or it is a difference. |
| `--rule KIND=at-least` | NEW may be larger, and may hold extra items of that kind (more rows, a new socket); smaller is `short`. |
| `--rule KIND=within:N%` | NEW may differ from OLD by up to N percent of OLD (`bytes=within:2%`). |
| `--ignore GLOB` | Leave out the items whose key matches (can repeat; `*` also crosses `/`). |
| `--map OLD=NEW` | Read OLD's keys that start with OLD as starting with NEW: a mail root, a site folder, a pm2 user or a database with another name on the new server (can repeat). |
| `--format` | `jsonl` (default) or `text`. |

A rule applies to numbers; a state (`active enabled`, `running always`) is always compared exactly.
Items are matched by kind and key. An item listed twice in one file is bad input.

Each record is a difference: `kind`, `key`, `old`, `new` (null on the side that lacks it) and
`verdict`: `missing` (only in OLD), `extra` (only in NEW), `short` (a number smaller in NEW),
`differs` (anything else). Then a summary record: per kind `equal`, `differ` and `within_rules`
(different, but inside its rule), the same totals, `ignored`, and the two labels. The text form
prints one line per difference, then `N items equal, M differ` and what the rules allowed.

## Examples

Real output on the test fixtures (`toolbox/tests/fixtures/parity-diff/`, two made-up servers,
host-a and host-b):

```text
$ cd toolbox/tests/fixtures/parity-diff
$ python3 -I ../../../components/parity-diff.py old.jsonl new.jsonl --format text
old host-a (23 items), new host-b (19 items)
differs  bytes            /var/www  old 5242880  new 5243904  (+1024)
differs  bytes            /var/www/site-a  old 5242880  new 5243904  (+1024)
missing  container-ports  app-web  old 127.0.0.1:8080->80/tcp  new -
missing  containers       app-web  old exited always  new -
missing  containers       boot:docker.service  old active enabled  new -
differs  maildir          /var/vmail/example.org/user-1  old 4  new 8  (+4)
missing  maildir          /var/vmail/example.org/user-1/.Archive.2024  old 4  new -
differs  pm2              app-user/app-1  old stopped saved  new online not-saved
short    rows             mysql:shop.orders  old 1520  new 1498  (-22)
extra    sockets          tcp 127.0.0.1:9100  old -  new node_exporter
differs  units            app-worker.service  old inactive enabled  new active enabled
missing  units            docker.service  old active enabled  new -
12 items equal, 12 differ
$ echo $?
1
```

Read it from the top: `/var/vmail` (the total, 10 messages on both sides) is not in the list, it
is equal; yet the archive folder is missing and its four messages sit in the inbox. Twenty-two
orders did not arrive. app-1 runs on the new server but is not in pm2's saved list (see
[boot-drift](boot-drift.md)). The rest is expected after a move: the old container and Docker are
not needed on host-b, the worker moved and runs there now.

With rules for what is allowed to differ, and the boot units left out:

```text
$ python3 -I ../../../components/parity-diff.py old.jsonl new.jsonl --rule bytes=within:1% --rule sockets=at-least --ignore 'boot:*'
{"kind": "container-ports", "key": "app-web", "old": "127.0.0.1:8080->80/tcp", "new": null, "verdict": "missing"}
{"kind": "containers", "key": "app-web", "old": "exited always", "new": null, "verdict": "missing"}
{"kind": "maildir", "key": "/var/vmail/example.org/user-1", "old": 4, "new": 8, "verdict": "differs"}
{"kind": "maildir", "key": "/var/vmail/example.org/user-1/.Archive.2024", "old": 4, "new": null, "verdict": "missing"}
{"kind": "pm2", "key": "app-user/app-1", "old": "stopped saved", "new": "online not-saved", "verdict": "differs"}
{"kind": "rows", "key": "mysql:shop.orders", "old": 1520, "new": 1498, "verdict": "short"}
{"kind": "units", "key": "app-worker.service", "old": "inactive enabled", "new": "active enabled", "verdict": "differs"}
{"kind": "units", "key": "docker.service", "old": "active enabled", "new": null, "verdict": "missing"}
{"summary": {"bytes": {"equal": 0, "differ": 0, "within_rules": 2}, "container-ports": {"equal": 0, "differ": 1, "within_rules": 0}, "containers": {"equal": 0, "differ": 1, "within_rules": 0}, "files": {"equal": 2, "differ": 0, "within_rules": 0}, "maildir": {"equal": 2, "differ": 2, "within_rules": 0}, "pm2": {"equal": 1, "differ": 1, "within_rules": 0}, "rows": {"equal": 1, "differ": 1, "within_rules": 0}, "sockets": {"equal": 2, "differ": 0, "within_rules": 1}, "tables": {"equal": 1, "differ": 0, "within_rules": 0}, "units": {"equal": 2, "differ": 2, "within_rules": 0}}, "equal": 11, "differ": 8, "within_rules": 3, "ignored": 2, "old": "host-a", "new": "host-b"}
```

Hand-made TSV works the same (counts taken by another tool, for example):

```text
$ python3 -I ../../../components/parity-diff.py old.tsv new.tsv --format text
old old.tsv (2 items), new new.tsv (2 items)
short    rows             pg:books.public.payments  old 310  new 305  (-5)
1 items equal, 1 differ
```

## What it touches

- Reads: the two files (or standard input for one of them).
- Changes: nothing. Calls: nothing. No network.

## Exit codes

`0` equal (inside the rules); `1` something differs outside the rules; `2` bad command line (a rule
that is not `exact`, `at-least` or `within:N%`); `4` bad input: an unreadable file, a line that is
neither JSON nor `KIND<TAB>KEY<TAB>VALUE`, an item listed twice, or an inventory with no items (an
empty file usually means host-inventory failed).

## Limits

- It compares what the inventories hold. A kind that host-inventory could not collect on both
  sides (exit `4`) is absent from both and shows nothing: check host-inventory's exit codes.
- Counts are compared, not contents: the same number of messages or rows can still be different
  messages or rows. For contents, compare checksums or the data itself.
- A count taken while the old server still receives mail or writes is a moving target: take both
  inventories after the old server stops writing, or use `at-least` for those kinds.
