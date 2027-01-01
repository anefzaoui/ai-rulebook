#!/usr/bin/env python3
"""wait-until: run one command again and again until it shows the state you wait for. Never past --timeout.

What it does
  Runs the command given after `--` (as a list of arguments, never through a shell) every --every
  seconds, until one of these goals is met (exactly one is required):
    --match REGEX         its standard output matches REGEX (with --stderr, its error output too);
    --until-exit-0        it exits 0;
    --until-absent REGEX  its output no longer matches REGEX (true at once if it never did).
  --timeout is the time it may wait in all (required: 90, 30s, 10m, 2h, 1h30m). It tries once more
  at the deadline, so the wait ends at most one --attempt-timeout after it. Each attempt may take at
  most --attempt-timeout (default 60s); one that takes longer is stopped and counts as "not yet".
  At the end it prints one record:
    {"done": true, "attempts": 4, "seconds": 31.2, "last_exit": 0, "matched": true,
     "last_line": "HTTP/2 200", "reason": "matched"}
  last_line is the line that matched, or else the last non-blank line of the output it looked at
  (of standard error, when that is all the command printed), cut to 200 characters. The whole output is never printed, and neither is the environment.
  Progress goes to standard error, one line per attempt (its number, exit code, match or not; never
  the output).

  A command that exits with an error stops the wait, unless the goal is --until-exit-0: with --match
  or --until-absent, an error means the check itself is broken (a typo, a host name that does not
  resolve, permission denied, "command not found" on the far side), and asking the same broken
  question for two hours hides that behind a time-out. When failing until ready IS the signal (curl
  -f against a site that is still down, ssh to a server that is still booting), say so with
  --until-exit-0. A stopped attempt (--attempt-timeout) gave no answer, so it is always tried again.

Why
  One session wrote 29 "wait for ..." loops by hand, each a little different, and four
  `sleep N; ssh ...` calls were blocked by the harness. Sleeping a guessed time is wrong both ways:
  too short and the next step runs early, too long and time is lost. Waiting on a state (the site
  answers 200, the server accepts SSH, the queue is empty) is what the rulebook asks for: wait on a
  state, not on a process name or a clock. This does that the same way every time, with a hard time
  limit and one record that says what was seen.

Usage
  wait-until.py --timeout 10m --until-exit-0 -- curl -fsS -o /dev/null https://example.org/
  wait-until.py --timeout 15m --every 20 --until-exit-0 -- ssh -o BatchMode=yes -o ConnectTimeout=5 host true
  wait-until.py --timeout 2m --until-exit-0 -- systemctl is-active --quiet app.service
  wait-until.py --timeout 30m --every 60 --until-absent '@example\\.org' -- mailq
  wait-until.py --timeout 30s --match 'ready' --stderr --format text -- python3 check.py

Options
  --every SECONDS           time between attempts (default 10).
  --timeout DURATION        how long to wait in all (required): seconds, or 30s, 10m, 2h, 1h30m.
  --attempt-timeout DURATION  stop one attempt after this long (default 60s).
  --match REGEX             done when the output matches (a Python regex, searched in the whole
                            output; ^ and $ match at each line). The command must also exit 0.
  --stderr                  look at standard error too (with --match or --until-absent).
  --until-exit-0            done when the command exits 0; errors are retried.
  --until-absent REGEX      done when the output does not match (and the command exits 0).
  --cwd DIR                 the folder the command runs in (default: the current one; it must exist).
  --format jsonl|text       jsonl (default): the record; text: one line.

Reads: nothing of its own. Changes: nothing of its own. The command runs with standard input closed
(it cannot wait for a password) and does whatever it does: give it a read-only check.
Calls: only the command you give it. The network, if any, is the command's (curl, ssh), not this
piece's.
Exit codes: 0 the goal was met, 2 bad command line (also a --cwd that is not a folder), 3 the time
ran out, 4 the command could not be started, or exited with an error while the goal was not
--until-exit-0.
"""
import math
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

# Replaced by tests, so a wait of ten minutes takes no time at all.
clock = time.monotonic
sleep = time.sleep

LINE_LIMIT = 200   # characters of last_line kept: enough to see the state, never a whole page
DURATION = re.compile(r"(\d+(?:\.\d+)?)([hms]?)")
UNIT_SECONDS = {"h": 3600, "m": 60, "s": 1, "": 1}


def duration(text):
    """Seconds from "90", "30s", "10m", "2h" or "1h30m"; ValueError for anything else."""
    text = text.strip().lower()
    parts = DURATION.findall(text)
    if not text or "".join(number + unit for number, unit in parts) != text:
        raise ValueError(f"'{text}' is not a duration (examples: 90, 30s, 10m, 2h, 1h30m)")
    if len(parts) > 1 and any(unit == "" for _, unit in parts):
        raise ValueError(f"'{text}': give every part a unit (1h30m), or plain seconds (5400)")
    return sum(float(number) * UNIT_SECONDS[unit] for number, unit in parts)


def split_command(argv):
    """(the piece's own options, the command after the first `--`). The command may hold any flags."""
    if "--" not in argv:
        return argv, []
    at = argv.index("--")
    return argv[:at], argv[at + 1:]


def run_once(command, cwd, seconds):
    """One attempt: (exit code or None when stopped, standard output, error output)."""
    try:
        done = subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=seconds, check=False)
        return done.returncode, done.stdout, done.stderr
    except subprocess.TimeoutExpired as expired:
        # Stopped: what it printed so far is kept, for last_line only.
        return None, as_text(expired.stdout), as_text(expired.stderr)
    except FileNotFoundError:
        raise CannotStart(f"'{command[0]}' was not found")
    except OSError as error:   # not executable, a folder
        raise CannotStart(f"'{command[0]}' could not be started: {error.strerror or error}")


def as_text(output):
    if isinstance(output, bytes):
        return output.decode("utf-8", errors="replace")
    return output or ""


class CannotStart(Exception):
    """The command could not be started at all (exit code 4, with a record)."""


def trimmed(line):
    line = line.strip()
    return line if len(line) <= LINE_LIMIT else line[:LINE_LIMIT - 3] + "..."


def last_non_blank(text):
    lines = [line for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def line_at(text, position):
    """The whole line of `text` that holds `position`."""
    start = text.rfind("\n", 0, position) + 1
    end = text.find("\n", position)
    return text[start:] if end < 0 else text[start:end]


def judge(args, pattern, code, out, err):
    """(goal met, matched or None, the line to report) for one attempt."""
    looked_at = out + ("\n" + err if (args.stderr or args.until_exit_0) and err else "")
    # Without a match, the last line it looked at; standard error's when that is all there is
    # (a failing command often says why only there).
    fallback = last_non_blank(looked_at) or last_non_blank(err)
    if args.until_exit_0 or code is None:
        # A stopped attempt gave no answer: whether part of its output matched says nothing.
        return code == 0, None, fallback
    found = pattern.search(looked_at)
    line = line_at(looked_at, found.start()) if found else fallback
    if args.match is not None:
        return found is not None and code == 0, found is not None, line
    return found is None and code == 0, found is not None, line


def wait(args, command, pattern):
    """Attempt until the goal, an error exit, or the deadline. Returns (exit code, record)."""
    started = clock()
    deadline = started + args.timeout
    attempts, code, matched, line = 0, None, None, ""
    while True:
        attempts += 1
        try:
            code, out, err = run_once(command, args.cwd, args.attempt_timeout)
        except CannotStart as error:
            return common.FAILED, record(False, attempts, clock() - started, None, None, "", str(error))
        met, matched, line = judge(args, pattern, code, out, err)
        state = "stopped (attempt timeout)" if code is None else f"exit {code}"
        if matched is not None:
            state += ", " + ("matches" if matched else "no match")
        print(f"wait-until: attempt {attempts}, {state}, {round(clock() - started)} s", file=sys.stderr)
        if met:
            reason = {"match": "matched", "until_absent": "no longer matches"}.get(goal_of(args), "exited 0")
            return common.OK, record(True, attempts, clock() - started, code, matched, line, reason)
        if code not in (None, 0) and not args.until_exit_0:
            return common.FAILED, record(False, attempts, clock() - started, code, matched, line,
                                         f"exited {code}: an error is not retried unless the goal is --until-exit-0")
        now = clock()
        if now >= deadline:
            return common.NOT_YET, record(False, attempts, now - started, code, matched, line,
                                          f"timed out after {round(now - started)} s")
        # The last pause ends at the deadline, so the last attempt is made right there.
        sleep(min(args.every, deadline - now))


def goal_of(args):
    if args.match is not None:
        return "match"
    if args.until_absent is not None:
        return "until_absent"
    return "until_exit_0"


def record(done, attempts, seconds, last_exit, matched, line, reason):
    return {"done": done, "attempts": attempts, "seconds": round(seconds, 1), "last_exit": last_exit,
            "matched": matched, "last_line": trimmed(line), "reason": reason}


def as_text_line(result):
    timed_out = result["reason"].startswith("timed out")
    head = "DONE" if result["done"] else ("TIMED OUT" if timed_out else "STOPPED")
    text = f"{head} after {result['attempts']} attempt(s), {result['seconds']} s"
    text += "" if timed_out else f": {result['reason']}"
    text += f"; last exit {result['last_exit'] if result['last_exit'] is not None else '-'}"
    if result["last_line"]:
        text += f"; last line: {common.shown(result['last_line'])}"
    return text


def parse(argv):
    """(args, command, compiled pattern or None); argparse exits 2 on a bad command line."""
    own, command = split_command(argv)
    parser = common.new_parser(__doc__)
    parser.usage = ("wait-until.py --timeout DURATION (--match REGEX | --until-exit-0 | --until-absent REGEX)\n"
                    "                     [options] -- COMMAND [ARG ...]")
    parser.add_argument("--every", type=float, default=10, metavar="SECONDS")
    parser.add_argument("--timeout", required=True, metavar="DURATION")
    parser.add_argument("--attempt-timeout", default="60s", metavar="DURATION")
    goal = parser.add_mutually_exclusive_group(required=True)
    goal.add_argument("--match", metavar="REGEX")
    goal.add_argument("--until-exit-0", action="store_true")
    goal.add_argument("--until-absent", metavar="REGEX")
    parser.add_argument("--stderr", action="store_true")
    parser.add_argument("--cwd", metavar="DIR")
    common.add_format_option(parser)
    args = parser.parse_args(own)
    if not command:
        parser.error("give the command after --, for example: --until-exit-0 -- curl -fsS https://example.org/")
    try:
        args.timeout = duration(args.timeout)
        args.attempt_timeout = duration(args.attempt_timeout)
    except ValueError as error:
        parser.error(str(error))
    if not all(math.isfinite(value) and value > 0 for value in (args.every, args.timeout, args.attempt_timeout)):
        parser.error("--every, --timeout and --attempt-timeout must be finite numbers more than 0")
    if args.cwd is not None and not os.path.isdir(args.cwd):
        parser.error(f"--cwd {args.cwd} is not a folder")
    if args.stderr and args.until_exit_0:
        parser.error("--stderr goes with --match or --until-absent (--until-exit-0 reads no output)")
    pattern = None
    regex = args.match if args.match is not None else args.until_absent
    if regex is not None:
        try:
            pattern = re.compile(regex, re.MULTILINE)
        except re.error as error:
            parser.error(f"not a valid regex: {error}")
    return args, command, pattern


def main():
    args, command, pattern = parse(sys.argv[1:])
    code, result = wait(args, command, pattern)
    if args.format == "text":
        print(as_text_line(result))
    else:
        common.write_record(result)
    return code


if __name__ == "__main__":
    common.main_wrapper(main)
