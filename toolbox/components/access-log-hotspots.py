#!/usr/bin/env python3
"""access-log-hotspots: who and what keeps a web server busy, from its access logs: requests per
client address, per site and per status, with each one's busiest minute and its share of 404s.

What it does
  Reads access-log lines in the combined format (Apache's "combined", nginx's default) or Apache's
  "vhost_combined" (the site and port first), from standard input or files (gzip files too, known by
  their first bytes, whatever their name), and prints one record per address, per site and per
  status, the most requests first:
    {"kind": "address", "key": "203.0.113.7", "requests": 1840, "per_minute_peak": 212,
     "status_404_share": 0.97, "bytes": 9431040}
  "kind" is address, vhost or status. per_minute_peak is the most requests in any one minute;
  status_404_share the share of the requests answered 404; bytes the sum of the sizes as logged.
  Status records carry their share of all requests instead of a 404 share:
    {"kind": "status", "key": "404", "requests": 1790, "per_minute_peak": 205, "share": 0.88, "bytes": ...}
  The site ("vhost") comes from vhost_combined's first field (without its port), or, for lines
  without one, with --vhost-from-filename from the file's name (site-a_access_log,
  site-a-access.log.2.gz: site-a).
  With --path REGEX, also one record per request whose path matches, in log order:
    {"kind": "match", "path": "/files/report.pdf", "status": 200, "bytes": 52430,
     "ts": "2026-12-30T10:02:11+00:00"}
  Never the whole line: no user name, referrer or user agent is printed, and the query string
  ("?..." with anything that can hold a token) is dropped unless --keep-query.
  One summary line always goes to standard error: requests, the time span, lines skipped.

Why
  A vulnerability scanner kept about half of a 12-core server busy for hours: every probe for a
  WordPress file that did not exist made PHP render a full 404 page. It was found with hand-written
  awk over SSH, one guess at a time. One address with a high peak per minute and a 404 share near 1
  is that scanner, in one line. And a watcher for a one-time download waited for an exact byte
  count that the log never wrote (the log counts the body, or the body and headers, never the TLS
  bytes on the wire): --path shows sizes exactly as logged, so you match what the log really says.

Usage
  access-log-hotspots.py /var/log/apache2/access.log --format text
  access-log-hotspots.py --vhost-from-filename /var/log/apache2/*_access_log* --top 5 --format text
  zcat access.log.2.gz | access-log-hotspots.py --since 2026-12-30T10:00 --format text
  access-log-hotspots.py access.log --since 2h --path '^/files/report\\.pdf$' --format text

Options
  FILE ...              access-log files ("-" or none: standard input); .gz files are read as gzip.
  --since TIME          only requests at or after TIME: ISO 8601 (2026-12-30T10:00, 2026-12-30
                        10:00:00+01:00; without an offset, the log's own wall-clock time), the log's
                        own form (30/Dec/2026:10:00:00 +0000), or a duration back from now (90m, 2h, 1d;
                        always with a unit: a bare number such as 2026 is refused).
  --top N               the N busiest addresses and sites (default 10; statuses are all shown).
  --vhost-from-filename the site of a line is its file's name (one log per site), unless the line
                        names its own (vhost_combined); needs FILE.
  --path REGEX          also print each request whose path matches (Python regex, searched).
  --keep-query          keep the query string in --path matching and output (it can hold tokens).
  --format              jsonl (default) or text: a short ranked table.

Reads: the files named, or standard input. Changes nothing.
Calls: nothing. No network.
Exit codes: 0 done; 2 bad command line (a bad regex, --since or --top); 4 bad input (a file that
cannot be read, or no line in the input is an access-log line).
"""
import argparse
import collections
import datetime
import gzip
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

# One combined or vhost_combined line, up to the size: [site:port] address ident user [time]
# "request" status size. The rest (referrer, user agent) is never read. The site needs its ":port"
# (vhost_combined always writes %v:%p), so a combined line whose address is IPv6 is not taken
# for one. The user is a plain word, or quoted (nginx can quote it).
LINE = re.compile(r'^(?:(?P<vhost>\S+):\d+\s+)?(?P<addr>\S+)\s+\S+\s+(?:"[^"]*"|\S+)\s+'
                  r'\[(?P<ts>[^\]]+)\]\s+"(?P<request>(?:[^"\\]|\\.)*)"\s+(?P<status>\d{3}|-)\s+'
                  r'(?P<bytes>\d+|-)(?:\s|$)')
LOG_TIME = re.compile(r"^(\d{1,2})/([A-Za-z]{3})/(\d{4}):(\d{2}):(\d{2}):(\d{2})\s+([+-])(\d{2})(\d{2})$")
MONTHS = {name: number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}
DURATION = re.compile(r"^(?:(\d+)w)?(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$")
GZIP_MAGIC = b"\x1f\x8b"
# A file's name without what rotation and the log's kind add: .gz, .1 or -20261230, .log, _access_log.
NAME_TAILS = (re.compile(r"\.gz$"), re.compile(r"[-.]\d+$"), re.compile(r"\.log$"),
              re.compile(r"[-_.]?access(?:[-_.]log)?$"))


def log_time(text):
    """The log's [30/Dec/2026:10:00:05 +0000] as an aware datetime, or None. The month names are
    read here, not by strptime, so the reading does not depend on the machine's language."""
    match = LOG_TIME.match(text.strip())
    if not match or match.group(2).lower() not in MONTHS:
        return None
    day, month, year, hour, minute, second, sign, off_h, off_m = match.groups()
    offset = datetime.timedelta(hours=int(off_h), minutes=int(off_m)) * (1 if sign == "+" else -1)
    try:
        return datetime.datetime(int(year), MONTHS[month.lower()], int(day), int(hour), int(minute),
                                 int(second), tzinfo=datetime.timezone(offset))
    except ValueError:
        return None


def duration_seconds(text):
    """'90m', '2h', '1d12h', '1w' -> seconds; None for anything else, a plain number too (is 2026 a
    year or 2026 seconds? parse_since asks for a unit)."""
    match = DURATION.match(text)
    if not text or not match:
        return None
    weeks, days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return (((weeks * 7 + days) * 24 + hours) * 60 + minutes) * 60 + seconds


def parse_since(text):
    """--since as an aware datetime, or a naive one (then compared with the log's wall-clock time)."""
    found = log_time(text)
    if found:
        return found
    if text.strip().isdigit():
        raise argparse.ArgumentTypeError(f"'{text}' is a bare number: give a duration a unit ({text}s, {text}m, "
                                         f"{text}h, {text}d) or write a time in full (2026-12-30T10:00)")
    seconds = duration_seconds(text)
    if seconds is not None:
        return datetime.datetime.fromtimestamp(time.time() - seconds, datetime.timezone.utc)
    try:
        return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{text}' is not a time (2026-12-30T10:00, "
                                         "30/Dec/2026:10:00:00 +0000) or a duration (2h, 1d)")


def site_of(path):
    """The site a per-site log belongs to, from its file name: site-a_access_log.1.gz -> site-a."""
    name = os.path.basename(path)
    for tail in NAME_TAILS:
        name = tail.sub("", name)
    return name or os.path.basename(path)


def open_log(path):
    """A text stream of one log file, gzip or plain, decided by its first two bytes."""
    try:
        with open(path, "rb") as handle:
            magic = handle.read(2)
        if magic == GZIP_MAGIC:
            return gzip.open(path, "rt", encoding="utf-8", errors="replace")
        return open(path, encoding="utf-8", errors="replace")
    except OSError as error:
        raise common.ToolError(f"cannot read {path}: {error.strerror}")


def path_of(request, keep_query):
    """The path of a request line ("GET /a?b=1 HTTP/1.1" -> "/a"), or None for a line that is no
    request (a TLS handshake sent to the plain port, "-"). The query and fragment are dropped unless
    keep_query: a query string can hold a token or a one-time link."""
    parts = request.split()
    if len(parts) < 2:
        return None
    target = parts[1]
    if not keep_query:
        target = target.split("?", 1)[0].split("#", 1)[0]
    return target


class Tally:
    """Requests, 404s, bytes and requests per minute of one address, site or status."""

    def __init__(self):
        self.requests = 0
        self.not_found = 0
        self.bytes = 0
        self.minutes = collections.Counter()

    def add(self, status, size, minute):
        self.requests += 1
        self.not_found += status == "404"
        self.bytes += size
        self.minutes[minute] += 1

    def record(self, kind, key, total=None):
        out = {"kind": kind, "key": key, "requests": self.requests,
               "per_minute_peak": max(self.minutes.values(), default=0)}
        if total is None:
            out["status_404_share"] = round(self.not_found / self.requests, 3) if self.requests else 0.0
        else:
            out["share"] = round(self.requests / total, 3) if total else 0.0
        out["bytes"] = self.bytes
        return out


class Report:
    """Everything counted over all the lines read."""

    def __init__(self, since, path_regex, keep_query):
        self.since, self.path_regex, self.keep_query = since, path_regex, keep_query
        self.addresses = collections.defaultdict(Tally)
        self.vhosts = collections.defaultdict(Tally)
        self.statuses = collections.defaultdict(Tally)
        self.matches = []
        self.lines = self.skipped = self.before = self.requests = 0
        self.first = self.last = None

    def too_early(self, when):
        if self.since is None:
            return False
        if self.since.tzinfo is None:   # a time without an offset is the log's own wall-clock time
            return when.replace(tzinfo=None) < self.since
        return when < self.since

    def read(self, stream, site=None):
        for line in stream:
            if not line.strip():
                continue
            self.lines += 1
            match = LINE.match(line)
            when = log_time(match.group("ts")) if match else None
            if when is None:
                self.skipped += 1
                continue
            if self.too_early(when):
                self.before += 1
                continue
            # A vhost_combined line names its own site; the file's name is for logs that don't.
            self.count(match, when, match.group("vhost") or site)

    def count(self, match, when, vhost):
        status = match.group("status")
        size = 0 if match.group("bytes") == "-" else int(match.group("bytes"))
        minute = int(when.timestamp()) // 60
        self.requests += 1
        self.first = when if self.first is None or when < self.first else self.first
        self.last = when if self.last is None or when > self.last else self.last
        self.addresses[match.group("addr")].add(status, size, minute)
        self.statuses[status].add(status, size, minute)
        if vhost:
            self.vhosts[vhost].add(status, size, minute)
        if self.path_regex is not None:
            path = path_of(match.group("request").replace('\\"', '"'), self.keep_query)
            if path is not None and self.path_regex.search(path):
                self.matches.append({"kind": "match", "path": path,
                                     "status": int(status) if status.isdigit() else None,
                                     "bytes": size, "ts": when.isoformat()})

    def ranked(self, kind, tallies, top, total=None):
        order = sorted(tallies.items(), key=lambda pair: (-pair[1].requests, pair[0]))
        if top is not None:
            order = order[:top]
        return [tally.record(kind, key, total) for key, tally in order]

    def summary(self):
        span = (f" from {self.first.strftime('%Y-%m-%d %H:%M:%S %z')} to {self.last.strftime('%Y-%m-%d %H:%M:%S %z')}"
                if self.first else "")
        extra = [f"{self.skipped} line(s) not in combined format skipped"] if self.skipped else []
        extra += [f"{self.before} before --since"] if self.before else []
        return f"{self.requests} request(s){span}" + (f" ({', '.join(extra)})" if extra else "")


def table(title, headers, rows):
    """A small text table: numbers right-aligned, the last column (the name) left-aligned."""
    print(title)
    widths = [max([len(headers[i])] + [len(row[i]) for row in rows]) for i in range(len(headers) - 1)]
    print("  " + "  ".join(head.rjust(width) for head, width in zip(headers, widths)) + "  " + headers[-1])
    for row in rows:
        print("  " + "  ".join(cell.rjust(width) for cell, width in zip(row, widths)) + "  " + row[-1])


def percent(share):
    return f"{share * 100:.0f}%"


def print_text(report, top):
    addresses = report.ranked("address", report.addresses, top)
    table(f"addresses (top {len(addresses)} of {len(report.addresses)}, by requests)",
          ["requests", "peak/min", "404s", "bytes", "address"],
          [[str(r["requests"]), str(r["per_minute_peak"]), percent(r["status_404_share"]), str(r["bytes"]),
            common.shown(r["key"])] for r in addresses])
    if report.vhosts:
        vhosts = report.ranked("vhost", report.vhosts, top)
        table(f"sites (top {len(vhosts)} of {len(report.vhosts)}, by requests)",
              ["requests", "peak/min", "404s", "bytes", "site"],
              [[str(r["requests"]), str(r["per_minute_peak"]), percent(r["status_404_share"]), str(r["bytes"]),
                common.shown(r["key"])] for r in vhosts])
    statuses = report.ranked("status", report.statuses, None, report.requests)
    table("statuses", ["requests", "share", "bytes", "status"],
          [[str(r["requests"]), percent(r["share"]), str(r["bytes"]), r["key"]] for r in statuses])
    if report.path_regex is not None:
        table(f"matches ({len(report.matches)}; bytes as logged)", ["time", "status", "bytes", "path"],
              [[m["ts"], str(m["status"]), str(m["bytes"]), common.shown(m["path"])] for m in report.matches])


def positive(text):
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"'{text}' is not a whole number of at least 1")
    return int(text)


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("files", nargs="*", metavar="FILE")
    parser.add_argument("--since", type=parse_since, metavar="TIME")
    parser.add_argument("--top", type=positive, default=10, metavar="N")
    parser.add_argument("--vhost-from-filename", action="store_true")
    parser.add_argument("--path", metavar="REGEX")
    parser.add_argument("--keep-query", action="store_true")
    common.add_format_option(parser)
    args = parser.parse_args()
    if args.vhost_from_filename and not [name for name in args.files if name != "-"]:
        parser.error("--vhost-from-filename needs the log files by name")
    try:
        path_regex = re.compile(args.path) if args.path is not None else None
    except re.error as error:
        parser.error(f"--path: {error}")
    report = Report(args.since, path_regex, args.keep_query)
    for name in args.files or ["-"]:
        if name == "-":
            report.read(sys.stdin)
            continue
        with open_log(name) as stream:
            try:
                report.read(stream, site_of(name) if args.vhost_from_filename else None)
            except (OSError, EOFError) as error:   # a truncated or broken gzip file
                raise common.ToolError(f"cannot read {name}: {error}")
    if report.lines and report.lines == report.skipped:
        raise common.ToolError(f"none of the {report.lines} line(s) is an access-log line "
                               "(combined or vhost_combined)")
    if not report.lines:
        raise common.ToolError("no access-log lines to read")
    if args.format == "text":
        print_text(report, args.top)
    else:
        for record in (report.ranked("address", report.addresses, args.top)
                       + report.ranked("vhost", report.vhosts, args.top)
                       + report.ranked("status", report.statuses, None, report.requests) + report.matches):
            common.write_record(record)
    sys.stdout.flush()  # the summary comes after the lines, also when both go to one terminal
    print(report.summary(), file=sys.stderr)
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
