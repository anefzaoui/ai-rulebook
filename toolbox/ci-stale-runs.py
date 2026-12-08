#!/usr/bin/env python3
"""ci-stale-runs: pick the unfinished pull request runs nobody needs any more.

What it does
  Reads unfinished run records (from ci-queue) and prints the ones that are stale, each with a
  "reason":
  - the pull request's branch has a newer head: the run tests a commit that was replaced;
  - the branch has no open pull request any more: it was merged or closed.
  Only runs started by the "pull_request" event are considered. Runs of pushes, schedules, manual
  starts and every other event are never picked, and neither are branches given with --keep.
  It picks; it does not cancel. Pipe its output into ci-cancel for that.

Why
  After a busy day of merges, a queue held dozens of runs for pull requests already merged and for
  commits already replaced, while the run the next merge needed waited behind them for most of an
  hour. Choosing which runs are stale is mechanical, and it must be careful: a scheduled run on the
  main branch, or a combined test branch, must never be picked.

Usage
  ci-queue.py | ci-stale-runs.py --format text
  ci-queue.py | ci-stale-runs.py --keep merge-train | ci-cancel.py          (still a dry run)

Options
  --keep BRANCH   never pick runs of this branch (repeat for several).

Reads: standard input, and the open pull requests through GitHub's API. Changes nothing.
Calls: gh.
Exit codes: 0 done (whether or not anything was picked), 2 bad command line, 4 gh failed or bad input.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def open_pull_heads(repo):
    """{(head repository, branch): (number, head sha)} for every open pull request."""
    pulls = common.gh_api(f"repos/{repo}/pulls?state=open&per_page=100", paginate=True, query=".[]")
    heads = {}
    for pull in pulls:
        head_repo = (pull["head"].get("repo") or {}).get("full_name")
        heads[(head_repo, pull["head"]["ref"])] = (pull["number"], pull["head"]["sha"])
    return heads


def stale_reason(run, heads, keep):
    """Why this run is stale, or None to leave it alone."""
    # Only pull_request runs: for pull_request_target and every other event, the run's branch and
    # commit are the base's or the repository's own, and must never be picked.
    if run.get("event") != "pull_request" or run.get("branch") in keep:
        return None
    match = heads.get((run.get("head_repo"), run.get("branch")))
    if match is None:
        return "no open pull request for this branch (merged or closed)"
    number, head = match
    if run["sha"] != head:
        return f"replaced: #{number} is now at {head[:12]}"
    return None


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--keep", action="append", default=[], metavar="BRANCH")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    runs = common.read_records(sys.stdin)
    heads = open_pull_heads(args.repo) if runs else {}
    for run in runs:
        reason = stale_reason(run, heads, set(args.keep))
        if reason is None:
            continue
        if args.format == "text":
            print(f"run {run['id']} {run['workflow']} on {run['branch']} ({run['sha'][:12]}): {reason}")
        else:
            common.write_record(dict(run, reason=reason))
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
