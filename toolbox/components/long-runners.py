#!/usr/bin/env python3
"""long-runners: what someone started by hand on a server and left running: old shells and loops,
tmux sessions, transient timers. A check: exit 1 when one is older than --older.

What it does
  Reads saved outputs, never the live server: the text of `ps -eo user:32,pid,pcpu,rss,etimes,comm
  --no-headers` (standard input, or --ps FILE), optionally `tmux ls` (--tmux FILE) and the timers
  (--timers FILE), and prints one record per long runner, the oldest first:
    {"kind": "process", "key": "bash", "age_seconds": 1296000, "user": "ops", "pid": 4242}
    {"kind": "tmux", "key": "ops", "age_seconds": 1296000, "user": null, "attached": true}
    {"kind": "timer", "key": "run-r3f9c2a7d.timer", "age_seconds": 1296600, "user": null,
     "activates": "run-r3f9c2a7d.service"}
  A long runner is a record that counts (see below) and is at least --older old (default 24h).
  What counts, without --names: processes named like a shell or a loop (sh, bash, zsh, sleep, watch,
  tail, timeout, nohup, screen, tmux, ssh, mosh-server), every tmux session, and transient timers
  (systemd-run's run-*.timer). Services that run for months on purpose (nginx, a database) do not.
  With --names REGEX, a record counts when its name matches instead (`--names .`: everything).
  --ignore REGEX leaves names out (can repeat).
  Standard error gets a summary (how much was checked) and a note when more than one tmux session
  is attached at once.

  Process ages come from ps's etimes, as of when ps ran. tmux and timer ages are times of day, and are
  measured against --now (default: this machine's clock): for files taken earlier, pass the time they
  were taken.

Why
  A monitoring loop that an earlier agent session started ran on a production server for 15 days
  after the session ended, and nobody knew; two operator sessions stayed alive at once on another, each
  side unaware of the other's changes. Neither shows in a service list: they are a shell, a loop, a
  tmux session. This finds them by age, from a process list without command lines.

Usage
  ssh host-a ps -eo user:32,pid,pcpu,rss,etimes,comm --no-headers | long-runners.py --format text
  long-runners.py --ps ps.txt --tmux tmux.txt --timers timers.txt --now 2026-12-31T09:00+00:00 --format text
  long-runners.py --ps ps.txt --older 7d --names 'blender|ffmpeg|python3' --ignore '^tail$'

Options
  --ps FILE        the saved ps text ("-": standard input; standard input is also the default when
                   neither --tmux nor --timers is given).
  --tmux FILE      `tmux ls -F '#{session_created} #{session_attached} #{session_name}'` (best: the
                   creation time as a number), or plain `tmux ls`. --tmux-user USER says whose.
  --timers FILE    `systemctl show -p Id,Unit,ActiveState,ActiveEnterTimestamp '*.timer'` (gives each
                   timer's start, so its age), or `systemctl list-timers --all --no-pager` (no start
                   time: a timer from it that counts is listed with age unknown, and counts, since it
                   cannot be shown to be young).
  --older DURATION at least this old to be listed: 30m, 24h, 7d, 1w2d, or seconds (default 24h; 0: all).
  --names REGEX    count records whose name matches (searched) instead of the default kinds.
  --ignore REGEX   leave out records whose name matches (can repeat).
  --now TIME       the time the files were taken: ISO 8601 with its offset (2026-12-31T09:00+00:00)
                   or @SECONDS; without an offset, the server's own wall-clock time.
  --format         jsonl (default) or text.

Reads: standard input or the files named. Changes nothing.
Calls: nothing. No network. It never runs ps or tmux itself, never reads command lines, and never
stops anything: what to end, and when, is the owner's call.
Exit codes: 0 no long runner; 1 a long runner; 2 bad command line; 4 bad input (a line that cannot be
read, an unreadable file, or nothing to check).
"""
import argparse
import datetime
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

PS_LINE = re.compile(r"^\s*(\S+)\s+(\d+)\s+(\d+(?:[.,]\d+)?)\s+(\d+)\s+(\d+)\s+(\S.*?)\s*$")
COMM_MAX = 15   # the kernel keeps 16 bytes for a process name, the last one a NUL
# What arguments have and real process names with spaces ("tmux: server", "php-fpm: pool w",
# "Web Content", "PM2 v5.3.0: God") do not: an option after a space, an =, a path after a space.
ARGUMENTS = re.compile(r"\s-|=|\s/")
# Hand-started by nature: shells, the pieces loops are made of, terminal multiplexers, ssh tunnels.
DEFAULT_PROCESSES = re.compile(r"^-?(?:sh|bash|dash|zsh|ksh|fish|csh|tcsh|sleep|watch|tail|timeout|nohup|"
                               r"screen|SCREEN|tmux|tmux: server|ssh|mosh-server|script)$")
TRANSIENT_TIMER = re.compile(r"^run-")   # systemd-run names its units run-u123, run-r<hex>, ...
DURATION = re.compile(r"^(?:(\d+)w)?(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$")
TMUX_FORMAT = re.compile(r"^(\d+)\s+(\d+)\s+(.+)$")   # session_created session_attached session_name
TMUX_LS = re.compile(r"^(.+?): \d+ windows? \(created ([^)]+)\)(.*)$")
TMUX_NONE = ("no server running", "error connecting", "no sessions")
CTIME = re.compile(r"^[A-Za-z]{3}\s+([A-Za-z]{3})\s+(\d{1,2})\s+(\d{2}):(\d{2}):(\d{2})\s+(\d{4})$")
SYSTEMD_TIME = re.compile(r"^(?:[A-Za-z]{3}\s+)?(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})(?:\s+(\S+))?$")
MONTHS = {name: number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}
UTC_NAMES = ("UTC", "GMT", "Z", "+0000", "+00:00")


def duration_seconds(text):
    """'30m', '24h', '1w2d', or a plain number of seconds -> seconds."""
    if text.isdigit():
        return int(text)
    match = DURATION.match(text)
    if not text or not match:
        raise argparse.ArgumentTypeError(f"'{text}' is not a duration (30m, 24h, 7d, 1w2d, or seconds)")
    weeks, days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return (((weeks * 7 + days) * 24 + hours) * 60 + minutes) * 60 + seconds


class Clock:
    """The time the files were taken, both as seconds since 1970 (for times with a zone) and as a
    wall-clock time (for times without one, which are the server's own)."""

    def __init__(self, text=None):
        if text is None:
            self.epoch, self.wall = time.time(), datetime.datetime.now()
            return
        try:
            if text.startswith("@"):
                moment = datetime.datetime.fromtimestamp(float(text[1:]), datetime.timezone.utc)
            else:
                moment = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            raise argparse.ArgumentTypeError(f"'{text}' is not a time (2026-12-31T09:00+00:00 or @SECONDS)")
        self.epoch = moment.timestamp()   # a time without an offset: taken on this machine's clock
        self.wall = moment.replace(tzinfo=None)

    def age(self, when):
        """Seconds since `when`: a number (seconds since 1970) or a naive wall-clock datetime."""
        if isinstance(when, datetime.datetime):
            seconds = (self.wall - when).total_seconds()
        else:
            seconds = self.epoch - when
        return max(0, int(seconds))


def read_file(path):
    if path == "-":
        return sys.stdin.read()
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError as error:
        raise common.ToolError(f"cannot read {path}: {error.strerror}")


def looks_like_a_command_line(name):
    """A process name (comm) has at most 15 characters; a kernel worker's can be longer, but has no
    space. Longer with a space is a command line (ps -o args by mistake), and so is a shorter one
    with an option, an = or a path after a space ("sh -c x=1", "mysql -pS3cret"). It can hold a
    password: refused, not printed."""
    name = name[:-len(" <defunct>")] if name.endswith(" <defunct>") else name
    return (len(name) > COMM_MAX and " " in name) or ARGUMENTS.search(name) is not None


def ps_records(text):
    out = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.split()[0] == "USER":
            continue
        match = PS_LINE.match(line)
        if not match:
            raise common.ToolError(f"ps line {number} is not 'user pid %cpu rss etimes comm' "
                                   "(ps -eo user:32,pid,pcpu,rss,etimes,comm --no-headers)")
        user, pid, _cpu, _rss, age, name = match.groups()
        if looks_like_a_command_line(name):
            raise common.ToolError(f"ps line {number}: the name looks like a command line (longer than a process name "
                                   "with spaces, or with ' -', '=' or ' /' in it); take comm, never args or cmd "
                                   "(the line is not shown)")
        out.append({"kind": "process", "key": name, "age_seconds": int(age), "user": user, "pid": int(pid)})
    return out


def ctime(text):
    """tmux's 'Wed Dec 16 09:00:00 2026' as a naive datetime (the server's wall clock), or None."""
    match = CTIME.match(text.strip())
    if not match or match.group(1).lower() not in MONTHS:
        return None
    month, day, hour, minute, second, year = match.groups()
    return datetime.datetime(int(year), MONTHS[month.lower()], int(day), int(hour), int(minute), int(second))


def tmux_records(text, clock, user):
    out = []
    for number, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line or line.lower().startswith(TMUX_NONE):
            continue
        by_format, by_ls = TMUX_FORMAT.match(line), TMUX_LS.match(line)
        if by_format:
            created, attached, name = int(by_format.group(1)), int(by_format.group(2)) > 0, by_format.group(3)
        elif by_ls and ctime(by_ls.group(2)):
            name, created, attached = by_ls.group(1), ctime(by_ls.group(2)), "(attached)" in by_ls.group(3)
        else:
            raise common.ToolError(f"tmux line {number} is not a session line (tmux ls, or tmux ls -F "
                                   "'#{session_created} #{session_attached} #{session_name}')")
        out.append({"kind": "tmux", "key": name, "age_seconds": clock.age(created), "user": user,
                    "attached": attached})
    return out


def systemd_time(text):
    """'Wed 2026-12-16 08:50:00 UTC' or '@1797411000' -> seconds since 1970 (a zone known) or a
    naive wall-clock datetime (another zone name: the server's own); None for an empty value."""
    text = text.strip()
    if not text or text in ("n/a", "-"):
        return None
    if re.match(r"^@\d+(?:\.\d+)?$", text):
        return float(text[1:])
    match = SYSTEMD_TIME.match(text)
    if not match:
        raise common.ToolError(f"'{common.shown(text)}' is not a systemd time")
    moment = datetime.datetime.fromisoformat(f"{match.group(1)} {match.group(2)}")
    if match.group(3) in UTC_NAMES:
        return moment.replace(tzinfo=datetime.timezone.utc).timestamp()
    return moment


def timers_from_show(text, clock):
    """Timers from `systemctl show -p Id,Unit,ActiveState,ActiveEnterTimestamp ...`: blocks of
    Name=value lines, one block per timer. A timer that is not active is no long runner."""
    out = []
    for block in re.split(r"\n\s*\n", text.strip()):
        fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        if "Id" not in fields:
            raise common.ToolError("a block of the timers file has no Id= line "
                                   "(systemctl show -p Id,Unit,ActiveState,ActiveEnterTimestamp '*.timer')")
        if fields.get("ActiveState", "active") != "active":
            continue
        started = systemd_time(fields.get("ActiveEnterTimestamp", ""))
        if started is None:
            continue
        out.append({"kind": "timer", "key": fields["Id"], "age_seconds": clock.age(started), "user": None,
                    "activates": fields.get("Unit") or None})
    return out


def timers_from_list(text):
    """Timers from `systemctl list-timers --all --no-pager`: columns cut at the header's positions
    (the dates hold spaces). It has no start time, so the age is unknown. A timer with no next run
    ("-" or "n/a") will not fire again and is no long runner."""
    lines = text.splitlines()
    heads = [number for number, line in enumerate(lines) if line.startswith("NEXT") and "UNIT" in line]
    if not heads:
        raise common.ToolError("the timers file is neither systemctl show (Id=...) nor systemctl list-timers")
    header = lines[heads[0]]
    left, unit_at, activates_at = header.find("LEFT"), header.find("UNIT"), header.find("ACTIVATES")
    out = []
    for line in lines[heads[0] + 1:]:
        if not line.strip() or re.match(r"^\d+ timers? listed", line.strip()) or line.startswith("Pass --all"):
            continue
        unit = (line[unit_at:activates_at] if activates_at > 0 else line[unit_at:]).strip()
        if not unit:
            continue
        if line[:left].strip() in ("-", "n/a"):
            continue
        activates = line[activates_at:].strip() if activates_at > 0 else ""
        out.append({"kind": "timer", "key": unit, "age_seconds": None, "user": None,
                    "activates": activates or None})
    return out


def timer_records(text, clock):
    if re.search(r"^Id=", text, re.MULTILINE):
        return timers_from_show(text, clock)
    if not text.strip():
        return []
    return timers_from_list(text)


def counts(record, names):
    """Does this record count: its name matches --names, or (without --names) it is of a hand-started kind."""
    if names is not None:
        return bool(names.search(record["key"]))
    if record["kind"] == "process":
        return bool(DEFAULT_PROCESSES.match(record["key"]))
    if record["kind"] == "timer":
        return bool(TRANSIENT_TIMER.match(record["key"]))
    return True   # every tmux session


def long_runners(found, names, ignores, older):
    """The records that count, are not ignored and are at least `older` seconds old (or of unknown
    age), the oldest first."""
    out = [record for record in found if counts(record, names)
           and not any(regex.search(record["key"]) for regex in ignores)
           and (record["age_seconds"] is None or record["age_seconds"] >= older)]
    return sorted(out, key=lambda record: (record["age_seconds"] is None, -(record["age_seconds"] or 0),
                                           record["kind"], record["key"]))


def shown_age(seconds):
    if seconds is None:
        return "unknown"
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, seconds = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m" if minutes else f"{seconds}s"


def what(record):
    name = common.shown(record["key"])
    if record["kind"] == "process":
        return f"{name} (pid {record['pid']})"
    if record["kind"] == "tmux":
        return name + (" (attached)" if record["attached"] else "")
    return name + (f" (starts {common.shown(record['activates'])})" if record.get("activates") else "")


def print_text(found, older_text):
    print(f"long runners, at least {older_text} old:")
    rows = [[shown_age(r["age_seconds"]), r["kind"], common.shown(r["user"] or "-"), what(r)] for r in found]
    headers = ["age", "kind", "user", "name"]
    widths = [max([len(headers[i])] + [len(row[i]) for row in rows]) for i in range(3)]
    print(("  " + headers[0].rjust(widths[0]) + "  " + headers[1].ljust(widths[1]) + "  "
           + headers[2].ljust(widths[2]) + "  " + headers[3]))
    for row in rows:
        print("  " + row[0].rjust(widths[0]) + "  " + row[1].ljust(widths[1]) + "  " + row[2].ljust(widths[2])
              + "  " + row[3])


def regex_option(parser, option, text):
    try:
        return re.compile(text)
    except re.error as error:
        parser.error(f"{option}: {error}")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--ps", metavar="FILE")
    parser.add_argument("--tmux", metavar="FILE")
    parser.add_argument("--tmux-user", metavar="USER")
    parser.add_argument("--timers", metavar="FILE")
    parser.add_argument("--older", default="24h", metavar="DURATION")
    parser.add_argument("--names", metavar="REGEX")
    parser.add_argument("--ignore", action="append", default=[], metavar="REGEX")
    parser.add_argument("--now", type=Clock, default=None, metavar="TIME")
    common.add_format_option(parser)
    args = parser.parse_args()
    try:
        older = duration_seconds(args.older)
    except argparse.ArgumentTypeError as error:
        parser.error(f"--older: {error}")
    names = regex_option(parser, "--names", args.names) if args.names is not None else None
    ignores = [regex_option(parser, "--ignore", text) for text in args.ignore]
    clock = args.now or Clock()
    if [args.ps, args.tmux, args.timers].count("-") > 1:
        parser.error("only one of --ps, --tmux and --timers can read standard input")
    found = []
    ps_path = args.ps if args.ps else (None if args.tmux or args.timers else "-")
    if ps_path:
        found += ps_records(read_file(ps_path))
    if args.tmux:
        found += tmux_records(read_file(args.tmux), clock, args.tmux_user)
    if args.timers:
        found += timer_records(read_file(args.timers), clock)
    if not found:
        raise common.ToolError("nothing to check: no process, tmux session or timer in the input")
    runners = long_runners(found, names, ignores, older)
    older_text = common.shown(args.older)
    checked = {kind: sum(1 for r in found if r["kind"] == kind) for kind in ("process", "tmux", "timer")}
    seen = ", ".join(f"{count} {label}" for (kind, count), label in
                     zip(checked.items(), ("process(es)", "tmux session(s)", "timer(s)")) if count)
    summary = (f"{len(runners)} long runner(s) at least {older_text} old (checked: {seen})" if runners
               else f"no long runner at least {older_text} old (checked: {seen})")
    if args.format == "text":
        if runners:
            print_text(runners, older_text)
        print(summary)
    else:
        for record in runners:
            common.write_record(record)
    sys.stdout.flush()  # the notes come after the lines, also when both go to one terminal
    if args.format != "text":
        print(summary, file=sys.stderr)
    attached = sorted(r["key"] for r in found if r["kind"] == "tmux" and r["attached"])
    if len(attached) > 1:
        print(f"{len(attached)} tmux sessions attached at once ({', '.join(common.shown(n) for n in attached)}): "
              "more than one person or agent at work", file=sys.stderr)
    return common.NO if runners else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
