<sub>[Toolbox](../README.md) › Servers</sub>

# load-by-owner

**Which user and which program a server's CPU and memory go to, summed from a saved process list
that holds no command lines.**

## Why it exists

- CPU load on a shared web server had to be pinned to one site's PHP pool by hand, process by
  process, before anyone could act on it. Each site's pool runs as its own user, so a sum per user
  says which site it is, in one line.
- A server slowed to a crawl out of memory. The cause was four Node processes and a video render,
  found one `top` screen at a time. A sum per program, sorted by memory, says it at once.

The input is `ps` with the process **name** only (`comm`), never its arguments: command lines can
hold passwords and tokens (`mysqldump --password=...`), and this piece never reads them. A line
whose name is longer than a process name can be and holds spaces, or holds ` -`, `=` or ` /` at
any length (`sh -c x=1`, `mysql -p...`), looks like a command line: it is refused, and not printed.
Real names with a space (`tmux: server`, `php-fpm: pool w`, `Web Content`) have none of those. That is also why a php-fpm pool or a pm2 app is found by its user, not by
its pool's or app's name (those are in the arguments).

## Usage

```text
ssh host-a ps -eo user:32,pid,pcpu,rss,etimes,comm --no-headers > ps.txt
python toolbox/components/load-by-owner.py --ps ps.txt [--top N] [--sort cpu|rss] [--group REGEX ...] [--format jsonl|text]
ssh host-a ps -eo user:32,pid,pcpu,rss,etimes,comm --no-headers | python toolbox/components/load-by-owner.py --format text
```

| Option | What it does |
|---|---|
| `--ps FILE` | The saved `ps` text; none or `-`: standard input. `user:32` keeps long user names whole (plain `user` cuts them to 7 characters and a `+`). `etimes` is not used here but keeps one file for this and [long-runners](long-runners.md). A header line (`USER PID ...`) is skipped. |
| `--top N` | The N busiest users and programs (default 10). |
| `--sort cpu\|rss` | Order by CPU (default) or by resident memory. |
| `--group REGEX` | A program name that matches (searched) counts under the match: its first group if it has one, else the whole match. Can repeat; the first that matches wins. `--group php-fpm` adds up `php-fpm7.4` and `php-fpm8.3`; `--group '^(kworker)/'` folds the kernel's workers into one line. |
| `--format` | `jsonl` (default) or `text`: two short tables. |

## What it reports

| `kind` | Fields |
|---|---|
| `user` | `key` (the user), `processes`, `cpu_percent` (the sum of ps's `%CPU`; 100 is one core), `rss_mb` (the sum of resident memory, MiB). |
| `process` | The same per program name (`key`), with `users`: who runs it. |

Busiest first, by CPU or (`--sort rss`) by memory. Process ids are read but never printed. One
summary line always goes to standard error: processes, users, the total CPU and memory.

## Examples

Real output on the test fixture (`toolbox/tests/fixtures/pre-restart-snapshot/ps.txt`, a made-up
12-core web server):

```text
$ python3 -I toolbox/components/load-by-owner.py --ps toolbox/tests/fixtures/pre-restart-snapshot/ps.txt --top 5 --format text
users (top 5 of 7, by CPU)
   cpu%  rss MB  processes  user
  390.0  2855.6          6  ops
  187.6   378.3          4  site-a
   24.2  2397.5          5  app-user
    8.5   793.0          1  mysql
    2.3    43.0          2  www-data
programs (top 5 of 15, by CPU)
   cpu%  rss MB  processes  program     users
  390.0  2832.0          1  blender     ops
  188.3   537.0          7  php-fpm8.3  root, site-a, site-b
   22.1  2290.0          4  node        app-user
    8.5   793.0          1  mariadbd    mysql
    2.4    56.8          3  nginx       root, www-data
28 process(es) of 7 user(s): CPU 613.4% (100% = one core), resident memory 6687.3 MB (shared pages counted in each process)
```

Two stories in ten lines: a render (`blender`, run by `ops`) takes four cores and almost 3 GB; of
the PHP, nearly all is `site-a`'s pool (four workers at about 47% each), not `site-b`'s. The four
`node` processes of `app-user` hold 2.3 GB between them.

The same as records, by memory, the first of each kind:

```text
$ python3 -I toolbox/components/load-by-owner.py --ps toolbox/tests/fixtures/pre-restart-snapshot/ps.txt --sort rss --top 1
{"kind": "user", "key": "ops", "processes": 6, "cpu_percent": 390.0, "rss_mb": 2855.6}
{"kind": "process", "key": "blender", "processes": 1, "cpu_percent": 390.0, "rss_mb": 2832.0, "users": ["ops"]}
28 process(es) of 7 user(s): CPU 613.4% (100% = one core), resident memory 6687.3 MB (shared pages counted in each process)
```

## What it touches

- Reads: standard input or the file named.
- Changes: nothing. Calls: nothing. No network. It never runs `ps` itself and never reads command
  lines or environments.

## Exit codes

`0` done; `2` bad command line (a bad `--group` regex, a bad `--top`); `4` bad input (a line that is
not `user pid %cpu rss etimes comm`, one that looks like a command line, an unreadable file, or no
process at all).

## Limits

- `ps`'s `%CPU` is the CPU time a process used **over its whole life** divided by how long it has
  run, not what it uses now. A worker that started a minute ago and spins shows high; a daemon that
  idled for a month and spins since an hour shows low. For "right now", take two `top -b -n 2 -d 5`
  screens and compare; this piece is for "where does it go", on a list you can keep.
- Resident memory counts shared pages in each process: php-fpm workers and Node processes that
  share code add up to more than they use together. The order is right; the total is too high.
- A process name is at most 15 characters (`php-fpm8.3`, `tmux: server`); two programs with the
  same first 15 characters count as one.
- Grouping by pool or app needs one user per pool or app. Sites that share one user share one line.
