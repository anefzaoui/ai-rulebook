#!/usr/bin/env python3
"""ci-cancel: cancel the CI runs it is given. A dry run unless you add --apply.

What it does
  Reads run records on standard input (from ci-stale-runs, usually), or run ids given with --run,
  and cancels each one. Without --apply it only prints what it would cancel, with the reason the
  record carries; nothing changes. A run that already finished is skipped, also one that finishes
  between the list and the cancel.

Why
  Cancelling is the one step of queue cleaning that changes something, so it is a separate piece
  that does only that, prints every run it touches, and waits for an explicit --apply. Choosing what
  to cancel is ci-stale-runs' job, and you can read its list before anything happens.

Careful: ci-cancel cancels whatever it is given. `ci-queue.py | ci-cancel.py --apply` would cancel
every unfinished run of the repository. Put a selecting piece (ci-stale-runs) in between.

Usage
  ci-queue.py | ci-stale-runs.py | ci-cancel.py                 dry run: what it would cancel
  ci-queue.py | ci-stale-runs.py | ci-cancel.py --apply         cancels them
  ci-cancel.py --run 123456789 --apply

Reads: standard input, or each --run through GitHub's API.
Changes (only with --apply): cancels each unfinished run it was given.
Calls: gh.
Exit codes: 0 done, 2 bad command line, 4 gh failed or bad input.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def runs_given(args):
    if args.run:
        return [common.run_record(common.gh_api(f"repos/{args.repo}/actions/runs/{run_id}"))
                for run_id in args.run]
    return common.read_records(sys.stdin)


def cancel_one(run, args):
    """Cancel one run. Return True if it was cancelled, False if it finished in the meantime."""
    try:
        common.gh_api(f"repos/{args.repo}/actions/runs/{run['id']}/cancel", method="POST")
        return True
    except common.ToolError:
        # GitHub refuses to cancel a run that has finished. Between the list and this call a run
        # may have done just that; look again, and only report a real failure as one.
        now = common.run_record(common.gh_api(f"repos/{args.repo}/actions/runs/{run['id']}"))
        if now["status"] == "completed":
            return False
        raise


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--run", action="append", type=int, default=[], metavar="ID")
    common.add_apply_option(parser, "cancel the runs")
    common.add_repo_option(parser)
    args = parser.parse_args()
    planned = 0
    for run in runs_given(args):
        label = f"run {run['id']} {run.get('workflow', '')} on {run.get('branch')}"
        reason = f": {run['reason']}" if run.get("reason") else ""
        if run.get("status") == "completed":
            print(f"skipped {label}: already finished")
            continue
        planned += 1
        if args.apply:
            if cancel_one(run, args):
                print(f"cancelled {label}{reason}")
            else:
                print(f"skipped {label}: it finished before it could be cancelled")
        else:
            print(f"would cancel {label}{reason}")
    if planned and not args.apply:
        print(f"{planned} run(s) would be cancelled. Add --apply to cancel them.")
    if not planned:
        print("nothing to cancel")   # said out loud: silence is not an answer
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
