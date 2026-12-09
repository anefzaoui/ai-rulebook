#!/usr/bin/env python3
"""ci-queue: every GitHub Actions run of a repository that has not finished yet.

What it does
  Lists the runs that are queued, in progress, waiting (for an environment or an approval),
  pending or requested, one record per run, in the same shape as ci-runs-for-commit:
  {"id": ..., "sha": ..., "workflow": ..., "status": "queued", "event": "pull_request",
   "branch": ..., "pull_requests": [123], ...}
  --format text groups them by branch, with a count, which is what you want to see when runners
  are the bottleneck.

Why
  On a busy day the queue is the bottleneck: dozens of runs for commits nobody will merge (replaced
  by a newer push, or of pull requests already merged) hold the runners the next merge needs. You
  cannot clean what you cannot see. This is the listing; ci-stale-runs picks the ones to cancel.

Usage
  ci-queue.py --format text
  ci-queue.py | ci-stale-runs.py | ci-cancel.py            (dry run; see the cancel-stale recipe)

Reads: the repository's unfinished runs through GitHub's API (one query per status). Changes nothing.
Calls: gh.
Exit codes: 0 done, 2 bad command line, 4 gh failed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

UNFINISHED_STATUSES = ("queued", "in_progress", "waiting", "pending", "requested")


def unfinished_runs(repo):
    runs, seen = [], set()
    for status in UNFINISHED_STATUSES:
        raw_runs = common.gh_api(f"repos/{repo}/actions/runs?status={status}&per_page=100",
                                 paginate=True, query=".workflow_runs[]")
        for raw in raw_runs:
            # A run can change status between two queries; list it once.
            if raw["id"] not in seen:
                seen.add(raw["id"])
                runs.append(common.run_record(raw))
    return runs


def count_by_status(runs):
    """"3 in_progress, 9 queued": how many runs wait for a runner and how many hold one."""
    statuses = {}
    for run in runs:
        statuses[run["status"]] = statuses.get(run["status"], 0) + 1
    return ", ".join(f"{count} {status}" for status, count in sorted(statuses.items()))


def print_by_branch(runs):
    by_branch = {}
    for run in runs:
        by_branch.setdefault(run["branch"] or "(no branch)", []).append(run)
    totals = f": {count_by_status(runs)}" if runs else ""
    print(f"{len(runs)} unfinished run(s) on {len(by_branch)} branch(es){totals}")
    for branch, branch_runs in sorted(by_branch.items(), key=lambda item: -len(item[1])):
        print(f"  {branch}: {count_by_status(branch_runs)}; runs {' '.join(str(run['id']) for run in branch_runs)}")


def main():
    parser = common.new_parser(__doc__)
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    runs = unfinished_runs(args.repo)
    if args.format == "text":
        print_by_branch(runs)
    else:
        for run in runs:
            common.write_record(run)
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
