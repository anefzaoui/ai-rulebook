#!/usr/bin/env python3
"""ci-rerun-once: rerun the failed jobs of a run, but only if it has never been rerun before.

What it does
  For each run (ids given with --run, or records on standard input with a "run" or "id" field) it
  checks that the run is finished, did not pass, and is on its first attempt. If so, it plans a
  rerun of the failed jobs only. Without --apply it prints the plan and changes nothing; with
  --apply it asks GitHub to rerun them. A run on its second attempt or later is refused: that is
  the "once" in the name.

Why
  "Rerun until green" turns a flaky test or a real bug into a green tick. The rule this piece
  enforces is the one exception: an infrastructure failure (see ci-is-infra) may be rerun once,
  and said as such. A second failure is a finding, not bad luck. The refusal is in the tool, so a
  tired person or a looping agent cannot slip past it.

Usage
  ci-rerun-once.py --run 123456789                     dry run: says what it would do
  ci-rerun-once.py --run 123456789 --apply             really reruns the failed jobs
  ... | ci-log-errors.py | ci-is-infra.py > infra.jsonl && ci-rerun-once.py < infra.jsonl --apply

When you rerun, say so where people will read it (the pull request, the merge comment): "one
infrastructure rerun of <job>, because <reason>".

Reads: each run through GitHub's API.
Changes (only with --apply): starts a rerun of the failed jobs of each accepted run.
Calls: gh.
Exit codes: 0 every run was accepted (planned, or rerun with --apply), 1 at least one was refused,
2 bad command line, 4 gh failed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def run_ids(args):
    if args.run:
        return list(dict.fromkeys(args.run))
    ids = [record.get("run", record.get("id")) for record in common.read_records(sys.stdin)]
    return list(dict.fromkeys(run_id for run_id in ids if run_id))  # each run once, in order


def refusal(run):
    """Why this run may not be rerun, or None when it may."""
    if run["status"] != "completed":
        return f"still {run['status']}"
    if run["conclusion"] in common.PASSING_CONCLUSIONS:
        return f"it did not fail ({run['conclusion']})"
    if run["attempt"] > 1:
        return f"already on attempt {run['attempt']}: a second failure is a finding, not bad luck"
    return None


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--run", action="append", type=int, default=[], metavar="ID")
    common.add_apply_option(parser, "rerun the failed jobs")
    common.add_repo_option(parser)
    args = parser.parse_args()
    refused = 0
    for run_id in run_ids(args):
        run = common.run_record(common.gh_api(f"repos/{args.repo}/actions/runs/{run_id}"))
        why_not = refusal(run)
        if why_not:
            refused += 1
            print(f"run {run_id} ({run['workflow']}): refused, {why_not}")
        elif not args.apply:
            print(f"run {run_id} ({run['workflow']}): would rerun its failed jobs (attempt 2). Add --apply to do it.")
        else:
            common.gh_api(f"repos/{args.repo}/actions/runs/{run_id}/rerun-failed-jobs", method="POST")
            print(f"run {run_id} ({run['workflow']}): failed jobs rerun (attempt 2)")
    return common.NO if refused else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
