<sub>[Toolbox](../README.md) › Servers</sub>

# access-log-hotspots

**Who and what keeps a web server busy, from its access logs: requests per client address, per site
and per status, each with its busiest minute and its share of 404s; with `--path`, each request for
a path, with its size exactly as the log wrote it.**

## Why it exists

- A vulnerability scanner kept about half of a 12-core server busy for hours. Every probe for a
  WordPress file that did not exist made PHP render a full 404 page. It was found with hand-written
  `awk` over SSH, one guess at a time. Here it is the first line of the table: one address, a high
  peak per minute, a 404 share near 100%.
- A watcher for a one-time download waited for the log to show the file's exact size, and never
  fired: the log never wrote that number (see [Sizes in logs](#sizes-in-logs)). `--path` shows each
  matching request with its size as logged, so you match on what the log really says.

It reads logs; it never prints a whole line. No user name, referrer or user agent is printed, and
the query string (`?...`, which can hold a token or a one-time link) is dropped unless you ask for it
with `--keep-query`.

## Usage

```text
python toolbox/components/access-log-hotspots.py [FILE ...] [--since TIME] [--top N] [--vhost-from-filename] [--path REGEX [--keep-query]] [--format jsonl|text]
ssh host-a cat /var/log/apache2/access.log | python toolbox/components/access-log-hotspots.py --format text
python toolbox/components/access-log-hotspots.py --vhost-from-filename logs/*_access_log* --top 5 --format text
```

| Option | What it does |
|---|---|
| `FILE ...` | Access-log files; none or `-`: standard input. A gzip file is read as gzip, known by its first bytes (a rotated `.2.gz`, or one without the suffix). Standard input is plain text: `zcat` it first. |
| `--since TIME` | Only requests at or after TIME: ISO 8601 (`2026-12-30T10:00`, `2026-12-30 10:00:00+01:00`), the log's own form (`30/Dec/2026:10:00:00 +0000`) or a duration back from now (`90m`, `2h`, `1d`), always with a unit: a bare number such as `2026` (a year? 2026 seconds?) is refused, exit `2`. A time without an offset is the log's own wall-clock time. |
| `--top N` | The N busiest addresses and sites (default 10). Statuses are all shown. |
| `--vhost-from-filename` | For servers with one log per site: a line's site is its file's name, without what rotation and the log's kind add (`site-a_access_log.1`, `site-a-access.log.2.gz`, `site-a_access_log-20261230`: `site-a`). A vhost_combined line keeps the site it names. Needs the files by name. |
| `--path REGEX` | Also print each request whose path matches (Python regex, searched), in log order. |
| `--keep-query` | Keep the query string, in `--path` matching and output. Off by default: it can hold tokens. |
| `--format` | `jsonl` (default) or `text`: short ranked tables. |

Formats: Apache's `combined` (nginx's default `combined` is the same), and Apache's
`vhost_combined` (`%v:%p` first, as Debian's `other_vhosts_access.log` writes it). The site is
`%v` without its port. A line in neither format (a TLS handshake sent to the plain port, an error
log line) is skipped and counted on standard error; if no line is an access-log line, the exit code
is `4`.

## What it reports

| `kind` | Fields |
|---|---|
| `address` | `key` (the client address), `requests`, `per_minute_peak` (the most requests in any one minute), `status_404_share` (0 to 1), `bytes` (the sum of the sizes as logged). The most requests first. |
| `vhost` | The same, per site. Only when the log names its sites, or with `--vhost-from-filename`. |
| `status` | `key` (`"404"`), `requests`, `per_minute_peak`, `share` (of all requests), `bytes`. |
| `match` | With `--path`: `path` (no query), `status`, `bytes` (as logged), `ts` (ISO 8601 with the log's offset). |

One summary line always goes to standard error: requests, the time span, lines skipped, requests
before `--since`.

## Examples

Real output on the test fixtures (`toolbox/tests/fixtures/access-log-hotspots/`: made-up logs):

```text
$ cd toolbox/tests/fixtures/access-log-hotspots
$ python3 -I ../../../components/access-log-hotspots.py site-a_access_log --format text
addresses (top 3 of 3, by requests)
  requests  peak/min  404s   bytes  address
        11        10   91%  497420  203.0.113.7
         4         2   25%   29416  198.51.100.23
         2         2    0%   68814  192.0.2.10
statuses
  requests  share   bytes  status
        11    65%  482296  404
         5    29%   96970  200
         1     6%   16384  206
17 request(s) from 2026-12-30 10:00:05 +0000 to 2026-12-30 10:09:40 +0000 (1 line(s) not in combined format skipped)
```

`203.0.113.7` is the scanner: ten requests in one minute, 91% of them 404s for WordPress paths. On
a real server the numbers are larger (thousands per minute) and the shape is the same. What to do
about it (a firewall rule, a fail2ban jail, a cheap static 404 for `wp-*` paths) is the owner's call.

One download, as the log wrote it:

```text
$ python3 -I ../../../components/access-log-hotspots.py site-a_access_log --path '^/files/report\.pdf$' | grep match
{"kind": "match", "path": "/files/report.pdf", "status": 200, "bytes": 52430, "ts": "2026-12-30T10:02:11+00:00"}
{"kind": "match", "path": "/files/report.pdf", "status": 206, "bytes": 16384, "ts": "2026-12-30T10:02:40+00:00"}
```

The one-time link's `?t=...` is gone; the second request is a range request (`206`) for part of
the file.

Per site, one log per site and a vhost_combined log together:

```text
$ python3 -I ../../../components/access-log-hotspots.py --vhost-from-filename site-a_access_log other_vhosts_access.log --top 2 --format text
...
sites (top 2 of 3, by requests)
  requests  peak/min  404s   bytes  site
        17        10   65%  595650  site-a
         4         4   75%  146060  shop.example.org
...
```

## Sizes in logs

The size a log writes is not the size of the file, nor the bytes that crossed the network:

- `%b` (combined, nginx's `$body_bytes_sent`) counts the response body only, without headers. It is
  smaller than the file for a range request (`206`), an interrupted download, or a compressed
  response, and `-` (counted as 0 here) for an empty one.
- `%O` (vhost_combined, with `mod_logio`) counts headers too, so it is larger than the file.
- Neither counts TLS: records, padding and the handshake add bytes on the wire that no access log
  writes.

So never wait for "the log shows exactly N bytes". Match the path and a `200`, and if the size
matters, compare it with a range (`bytes` at least the file's size for `%O`, close to it for `%b`).

## What it touches

- Reads: the files named, or standard input.
- Changes: nothing. Calls: nothing. No network. It never prints a whole line, a user name, a
  referrer, a user agent or (without `--keep-query`) a query string.

## Exit codes

`0` done; `2` bad command line (a bad `--path` regex, `--since` or `--top`, `--vhost-from-filename`
without files); `4` bad input (a file that cannot be read, a broken gzip file, or no line in the
input is an access-log line).

## Limits

- Client addresses are as logged: behind a proxy or a CDN they are the proxy's, unless the server
  logs the forwarded address (`mod_remoteip`, nginx's `real_ip`).
- Formats other than combined and vhost_combined (JSON logs, custom fields before the address) are
  skipped as not access-log lines.
- Everything is counted in memory, per address and minute: fine for a day of a busy server; for a
  month, cut it with `--since` or one file at a time.
- `per_minute_peak` counts calendar minutes (10:01:00 to 10:01:59), not a sliding window.
