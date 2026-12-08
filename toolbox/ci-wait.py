#!/usr/bin/env python3
"""ci-wait: wait until a commit's CI is decided (green or red), then print the verdict.

What it does
  Every --interval seconds it runs ci-runs-for-commit and ci-verdict on the commit. It stops when
  the verdict is red, or when it has been green twice in a row, --settle seconds apart. It gives up
  after --timeout seconds with "pending" (exit 3), which is never a pass.
  Progress goes to standard error, one line per look; the last verdict goes to standard output.

Why
  Waiting is where agents and scripts lie by accident. A watcher expired and its silence was read as
  success. Another one saw "green" seconds after an approval, when only the first workflow had been
  created and the others had not started yet. This one only says green when nothing is missing,
  nothing runs, and that stayed true for a while; and it says "pending" out loud when it gives up.

Usage
  ci-wait.py <SHA>
  ci-wait.py <SHA> --timeout 3600 --interval 120 --expect CI
  pr-head.py 123 | ci-wait.py                     the commit from the "head" field
  ci-wait.py <SHA> --allow-red "Nightly fuzz=known, tracked in issue 42"

Options
  --interval SECONDS   time between looks (default 120). Each look costs two or more API calls.
  --settle SECONDS     green must be seen again after this long before it counts (default 60).
  --timeout SECONDS    give up after this long (default 5400, an hour and a half).
  --expect, --allow-red, --allow-red-file  passed to ci-verdict unchanged (see its help).

Reads: the commit's runs and failed jobs through GitHub's API, again at every look. Changes nothing.
Calls: gh (through ci-runs-for-commit and ci-verdict).
Exit codes: 0 green, 1 red, 2 bad command line, 3 still pending or no runs when the time ran out, 4 gh failed.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def verdict_now(sha, args):
    """Run the two pieces once and return (exit code, verdict record)."""
    _, runs = common.run_piece("ci-runs-for-commit", [sha, "--repo", args.repo])
    verdict_args = ["--repo", args.repo]
    for name in args.expect:
        verdict_args += ["--expect", name]
    for pair in args.allow_red:
        verdict_args += ["--allow-red", pair]
    if args.allow_red_file:
        verdict_args += ["--allow-red-file", args.allow_red_file]
    code, out = common.run_piece("ci-verdict", verdict_args, stdin_text=runs)
    return code, common.read_records(out.splitlines())[0]


def wait_for(sha, args, sleep=time.sleep, clock=time.monotonic):
    """Look until decided; return the last (exit code, verdict). `sleep` and `clock` are for tests."""
    deadline = clock() + args.timeout
    green_seen = False
    while True:
        code, verdict = verdict_now(sha, args)
        waiting = "; ".join(verdict["waiting"][:3])  # the first few things it waits for
        print(f"ci-wait {sha[:12]}: {verdict['verdict']}" + (f" ({waiting})" if waiting else ""),
              file=sys.stderr)
        if verdict["verdict"] == "red":
            return code, verdict
        if verdict["verdict"] == "green":
            if green_seen:
                return code, verdict
            green_seen = True
            pause = args.settle
        else:
            green_seen = False
            pause = args.interval
        if clock() + pause > deadline:
            # Out of time. A first green that could not be confirmed is still "pending".
            final = "pending" if verdict["verdict"] == "green" else verdict["verdict"]
            return common.NOT_YET, dict(verdict, verdict=final)
        sleep(pause)


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("sha", nargs="?", help="the commit (default: the 'head' of a record on stdin)")
    parser.add_argument("--interval", type=int, default=120)
    parser.add_argument("--settle", type=int, default=60)
    parser.add_argument("--timeout", type=int, default=5400)
    parser.add_argument("--expect", action="append", default=[], metavar="WORKFLOW")
    parser.add_argument("--allow-red", action="append", default=[], metavar="NAME=REASON")
    parser.add_argument("--allow-red-file", metavar="FILE")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    sha = args.sha or next((r["head"] for r in common.read_records(sys.stdin) if r.get("head")), None)
    if not sha:
        parser.error("give a commit SHA, or pipe a record with a 'head' field")
    code, verdict = wait_for(sha, args)
    if args.format == "text":
        print(f"{verdict['verdict'].upper()} on {sha[:12]}")
        # Say what failed (and what was allowed to), so nobody has to ask a second piece.
        for entry in verdict["failing"]:
            print(f"  failed:  {entry['workflow']} / {entry['job']} (run {entry['run']})")
        for entry in verdict["allowed"]:
            print(f"  allowed: {entry['workflow']} / {entry['job']}: {entry['reason']}")
    else:
        common.write_record(verdict)
    return code


if __name__ == "__main__":
    common.main_wrapper(main)
