#!/usr/bin/env python3
"""flaky-test-hunt: run one test command many times and measure how often it fails. Every run is
recorded (passed or failed, how long it took, the end of its output when it failed) in a JSON Lines
file, and the failure rate is reported. It never stops at a green run, never retries a failure to
get one, and never edits anything. A dry run unless you add --apply.

What it does
  With --apply:
  1. Runs the command (--command, split like a shell would split it, run without one; "{python}"
     is this Python) in --cwd, --runs times, or until --time-limit seconds have passed (no new run
     starts after that), whichever comes first. Each run may take at most --timeout seconds; a run
     that takes longer is stopped and counts as failed ("timed_out": true).
  2. After each run, appends one line to --out and prints one event:
     {"hunt": "<start time>", "run": 3, "passed": false, "exit_code": 1, "seconds": 4.2,
      "timed_out": false, "output_tail": ["...", "..."]}      (output_tail only for a failed run)
  3. At the end, one "summary" event: runs, passed, failed, failure_rate, the slowest and the median
     duration, the runs that failed, and the --out file. Read the failed runs' output in that file.
  Without --apply: prints what it would run (the plan) and runs nothing.

Why
  A test that fails one time in ten tempts everyone to rerun it until it passes, and then the merge
  rests on a green tick that means nothing. The rule is the opposite: a flaky test is a finding.
  Measuring it is the first step to the root cause: how often, how long, and what the failing runs
  printed, side by side. Running it on purpose, many times, with every result kept, turns "it is
  flaky" into a number and a set of outputs to compare.

Usage
  flaky-test-hunt.py --command "cargo test -p net retry_after" --out hunt.jsonl            dry run
  flaky-test-hunt.py --command "cargo test -p net retry_after" --runs 50 --out hunt.jsonl --apply
  flaky-test-hunt.py --command "{python} -m pytest tests/test_io.py -x" --time-limit 1800 \\
      --timeout 120 --cwd ../work/topic --out hunt.jsonl --apply

Options
  --command TEXT        the test command (required).
  --runs N              how many runs (default 20).
  --time-limit SECONDS  start no new run after this long (default: no limit).
  --timeout SECONDS     stop one run after this long; it counts as failed (default 900).
  --cwd DIR             the folder the command runs in (default: the current one).
  --out FILE            the JSON Lines file; each run's line is appended (required).
  --tail N              how many last lines of a failed run's output are kept (default 40).

Reads: nothing of its own. Changes (only with --apply): the --out file (appended). The command
itself does whatever it does: point it at a checkout you can spare, and remember that a failing
run's output can hold anything the test printed.
Calls: the command. No network of its own.
Exit codes: 0 every run passed, 1 at least one failed, 2 bad command line, 3 no run was made (the
time limit was 0), 4 the command could not be started.
"""
import json
import os
import shlex
import statistics
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "components"))
from lib import common, flow  # noqa: E402


def command_of(args):
    return [sys.executable if part == "{python}" else part for part in shlex.split(args.command)]


def run_once(argv, cwd, timeout):
    """(exit code or None, timed out, output) of one run."""
    try:
        done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, check=False)
        return done.returncode, False, done.stdout + done.stderr
    except subprocess.TimeoutExpired as expired:
        # On a time-out each stream may come back as bytes even with text=True (newer Pythons
        # mix them: one bytes, one str), so each is decoded on its own before they are joined.
        parts = [p.decode("utf-8", errors="replace") if isinstance(p, bytes) else (p or "")
                 for p in (expired.stdout, expired.stderr)]
        return None, True, "".join(parts)
    except FileNotFoundError:
        raise common.ToolError(f"'{argv[0]}' was not found")


def hunt(args, log, hunt_id):
    """Every run, one after the other. Returns the list of run records."""
    argv, results, started = command_of(args), [], flow.clock()
    while len(results) < args.runs:
        if args.time_limit is not None and flow.clock() - started >= args.time_limit:
            break
        began = flow.clock()
        code, timed_out, output = run_once(argv, args.cwd, args.timeout)
        record = {"hunt": hunt_id, "run": len(results) + 1, "passed": code == 0, "exit_code": code,
                  "seconds": round(flow.clock() - began, 3), "timed_out": timed_out}
        if not record["passed"]:
            record["output_tail"] = output.splitlines()[-args.tail:] if args.tail > 0 else []
        with open(args.out, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")
        # The event leaves the output out: it is in the file, and a terminal is no place for it.
        log.event("run", **{key: value for key, value in record.items() if key != "output_tail"})
        results.append(record)
    return results


def summary(log, args, results):
    failed = [record["run"] for record in results if not record["passed"]]
    seconds = [record["seconds"] for record in results]
    log.event("summary", runs=len(results), passed=len(results) - len(failed), failed=len(failed),
              failure_rate=round(len(failed) / len(results), 4) if results else None,
              median_seconds=round(statistics.median(seconds), 3) if seconds else None,
              slowest_seconds=max(seconds) if seconds else None, failed_runs=failed, out=args.out)
    if not results:
        return common.NOT_YET
    return common.NO if failed else common.OK


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--command", required=True, metavar="TEXT")
    parser.add_argument("--runs", type=int, default=20, metavar="N")
    parser.add_argument("--time-limit", type=float, metavar="SECONDS")
    parser.add_argument("--timeout", type=float, default=900, metavar="SECONDS")
    parser.add_argument("--cwd", metavar="DIR")
    parser.add_argument("--out", required=True, metavar="FILE")
    parser.add_argument("--tail", type=int, default=40, metavar="N")
    common.add_apply_option(parser, "run the command and append each result to --out")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be 1 or more")
    log = flow.EventLog("flaky-test-hunt")
    if not args.apply:
        # The command as given ("{python}" unexpanded): events are often pasted where people read them.
        log.event("dry-run", command=shlex.split(args.command), cwd=args.cwd or ".", runs=args.runs,
                  time_limit=args.time_limit, timeout=args.timeout, out=args.out,
                  note="nothing was run; add --apply to start the hunt")
        return common.OK
    hunt_id = flow.iso(flow.utc_now())
    log.event("started", hunt=hunt_id, command=shlex.split(args.command), runs=args.runs, time_limit=args.time_limit)
    return summary(log, args, hunt(args, log, hunt_id))


if __name__ == "__main__":
    common.main_wrapper(main)
