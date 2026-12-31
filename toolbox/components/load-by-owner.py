#!/usr/bin/env python3
"""load-by-owner: which user and which program the CPU and memory of a server go to, from a saved
process list that holds no command lines.

What it does
  Reads the text of `ps -eo user:32,pid,pcpu,rss,etimes,comm --no-headers` (standard input, or
  --ps FILE) and adds up, per user and per program name, the processes, their CPU share and their
  resident memory, busiest first:
    {"kind": "user", "key": "site-a", "processes": 4, "cpu_percent": 187.6, "rss_mb": 378.3}
    {"kind": "process", "key": "php-fpm8.3", "processes": 7, "cpu_percent": 188.3, "rss_mb": 537.0,
     "users": ["root", "site-a", "site-b"]}
  "key" is the user, or the program's name (ps's comm, at most 15 characters). cpu_percent is the
  sum of ps's %CPU (100 is one core); rss_mb the sum of resident memory in MiB. --group REGEX folds
  names that match into one key (php-fpm7.4 and php-fpm8.3 into php-fpm). A summary line goes to
  standard error: processes, users, total CPU and memory.

  The input has no arguments column, by design: command lines can hold passwords and tokens, and
  this piece never reads them. That is also why a php-fpm pool or a pm2 app is found by its user
  (one user per site or app), not by its pool's name.

Why
  CPU load on a shared web server had to be pinned to one site's pool by hand, process by process,
  before anyone could act on it; one site's PHP was rendering pages for a scanner. And a server that
  slowed to a crawl out of memory turned out to hold four Node processes and a video render. A sum
  per user and per program says both in two tables.

Usage
  ssh host-a ps -eo user:32,pid,pcpu,rss,etimes,comm --no-headers | load-by-owner.py --format text
  load-by-owner.py --ps ps.txt --top 5 --sort rss --format text
  load-by-owner.py --ps ps.txt --group 'php-fpm' --group '^(kworker)'

Options
  --ps FILE        the saved ps text ("-" or none: standard input). user:32 keeps long user names
                   whole (plain "user" cuts them to 7 characters and a "+").
  --top N          the N busiest users and programs (default 10).
  --sort cpu|rss   order by CPU (default) or by resident memory.
  --group REGEX    a program name that matches (searched) counts under the match: its first group if
                   it has one, else the whole match. Can repeat; the first that matches wins.
  --format         jsonl (default) or text: two short tables.

Reads: standard input or the file named. Changes nothing.
Calls: nothing. No network. It never runs ps itself, and never reads command lines or environments.
Exit codes: 0 done; 2 bad command line (a bad regex); 4 bad input (a line that is not
user, pid, %cpu, rss, etimes and name, an unreadable file, or no process at all).
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

# user pid %cpu rss etimes comm; comm is the rest of the line ("tmux: server" has a space). Some
# locales write the CPU share with a comma.
PS_LINE = re.compile(r"^\s*(\S+)\s+(\d+)\s+(\d+(?:[.,]\d+)?)\s+(\d+)\s+(\d+)\s+(\S.*?)\s*$")
COMM_MAX = 15   # the kernel keeps 16 bytes for a process name, the last one a NUL
# What arguments have and real process names with spaces ("tmux: server", "php-fpm: pool w",
# "Web Content", "PM2 v5.3.0: God") do not: an option after a space, an =, a path after a space.
ARGUMENTS = re.compile(r"\s-|=|\s/")
ORDER = {"cpu": ("cpu_percent", "rss_mb"), "rss": ("rss_mb", "cpu_percent")}


def looks_like_a_command_line(name):
    """A process name (comm) has at most 15 characters; a kernel worker's can be longer, but has no
    space. Longer with a space is a command line (ps -o args by mistake), and so is a shorter one
    with an option, an = or a path after a space ("sh -c x=1", "mysql -pS3cret"). It can hold a
    password: refused, not printed."""
    name = name[:-len(" <defunct>")] if name.endswith(" <defunct>") else name
    return (len(name) > COMM_MAX and " " in name) or ARGUMENTS.search(name) is not None


def read_ps(text):
    """[{user, pid, cpu, rss_kib, age, name}] from the ps text; a header line is skipped."""
    processes = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.split()[0] == "USER":
            continue
        match = PS_LINE.match(line)
        if not match:
            raise common.ToolError(f"ps line {number} is not 'user pid %cpu rss etimes comm' "
                                   "(ps -eo user:32,pid,pcpu,rss,etimes,comm --no-headers)")
        user, pid, cpu, rss, age, name = match.groups()
        if looks_like_a_command_line(name):
            raise common.ToolError(f"ps line {number}: the name looks like a command line (longer than a process name "
                                   "with spaces, or with ' -', '=' or ' /' in it); take comm, never args or cmd "
                                   "(the line is not shown)")
        processes.append({"user": user, "pid": int(pid), "cpu": float(cpu.replace(",", ".")),
                          "rss_kib": int(rss), "age": int(age), "name": name})
    return processes


def group_name(name, groups):
    """The key a program name counts under: the first --group that matches, else the name itself."""
    for regex in groups:
        match = regex.search(name)
        if match:
            return match.group(1) if regex.groups and match.group(1) else match.group(0)
    return name


def totals(processes, key_of):
    """{key: {"processes", "cpu", "rss_kib", "users"}} summed over the processes."""
    out = {}
    for process in processes:
        entry = out.setdefault(key_of(process), {"processes": 0, "cpu": 0.0, "rss_kib": 0, "users": set()})
        entry["processes"] += 1
        entry["cpu"] += process["cpu"]
        entry["rss_kib"] += process["rss_kib"]
        entry["users"].add(process["user"])
    return out


def records(kind, sums, top, sort):
    first, second = ORDER[sort]
    out = []
    for key, entry in sums.items():
        record = {"kind": kind, "key": key, "processes": entry["processes"],
                  "cpu_percent": round(entry["cpu"], 1), "rss_mb": round(entry["rss_kib"] / 1024, 1)}
        if kind == "process":
            record["users"] = sorted(entry["users"])
        out.append(record)
    out.sort(key=lambda record: (-record[first], -record[second], record["key"]))
    return out[:top]


def table(title, rows, last_header, with_users):
    print(title)
    headers = ["cpu%", "rss MB", "processes"]
    cells = [[f"{row['cpu_percent']:.1f}", f"{row['rss_mb']:.1f}", str(row["processes"])] for row in rows]
    widths = [max([len(headers[i])] + [len(cell[i]) for cell in cells]) for i in range(3)]
    names = [common.shown(row["key"]) for row in rows]
    name_width = max([len(last_header)] + [len(name) for name in names])
    head = "  " + "  ".join(h.rjust(w) for h, w in zip(headers, widths)) + "  " + last_header.ljust(name_width)
    print((head + ("  users" if with_users else "")).rstrip())
    for row, cell, name in zip(rows, cells, names):
        line = "  " + "  ".join(c.rjust(w) for c, w in zip(cell, widths)) + "  " + name.ljust(name_width)
        if with_users:
            line += "  " + ", ".join(common.shown(user) for user in row["users"])
        print(line.rstrip())


def positive(text):
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"'{text}' is not a whole number of at least 1")
    return int(text)


def read_input(path):
    if path in (None, "-"):
        return sys.stdin.read()
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError as error:
        raise common.ToolError(f"cannot read {path}: {error.strerror}")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--ps", metavar="FILE")
    parser.add_argument("--top", type=positive, default=10, metavar="N")
    parser.add_argument("--sort", choices=sorted(ORDER), default="cpu")
    parser.add_argument("--group", action="append", default=[], metavar="REGEX")
    common.add_format_option(parser)
    args = parser.parse_args()
    try:
        groups = [re.compile(text) for text in args.group]
    except re.error as error:
        parser.error(f"--group: {error}")
    processes = read_ps(read_input(args.ps))
    if not processes:
        raise common.ToolError("no process in the input (ps -eo user:32,pid,pcpu,rss,etimes,comm --no-headers)")
    users = records("user", totals(processes, lambda p: p["user"]), args.top, args.sort)
    names = records("process", totals(processes, lambda p: group_name(p["name"], groups)), args.top, args.sort)
    user_count = len({p["user"] for p in processes})
    name_count = len({group_name(p["name"], groups) for p in processes})
    if args.format == "text":
        by = "CPU" if args.sort == "cpu" else "memory"
        table(f"users (top {len(users)} of {user_count}, by {by})", users, "user", False)
        table(f"programs (top {len(names)} of {name_count}, by {by})", names, "program", True)
    else:
        for record in users + names:
            common.write_record(record)
    sys.stdout.flush()  # the summary comes after the tables, also when both go to one terminal
    cpu = sum(p["cpu"] for p in processes)
    rss = sum(p["rss_kib"] for p in processes) / 1024
    print(f"{len(processes)} process(es) of {user_count} user(s): CPU {cpu:.1f}% (100% = one core), "
          f"resident memory {rss:.1f} MB (shared pages counted in each process)", file=sys.stderr)
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
