#!/usr/bin/env python3
"""ci-runs-for-commit: the GitHub Actions runs of one commit, the latest run of each workflow.

What it does
  Prints one record per workflow that ran (or is running, or waits) on the commit:
  {"id": 123, "sha": "...", "workflow": "CI", "status": "completed", "conclusion": "success", ...}
  When a workflow ran more than once on the same commit (a re-run, a description edit that triggers
  it again), only its latest run counts: an older run that a newer one replaced is not a failure.
  --all prints every run instead.

Why
  "Is CI green on this commit?" is asked before every merge. Two ways it went wrong: a check listing
  that shows only jobs already created, so a workflow still queued looked absent and the commit
  looked green; and an old cancelled run, replaced by a newer one, made a green commit look red.
  Listing runs per workflow, latest first, avoids both. ci-verdict then judges the list.

Usage
  ci-runs-for-commit.py <SHA>
  pr-head.py 123 | ci-runs-for-commit.py                 the commit from the "head" field
  ci-runs-for-commit.py <SHA> | ci-verdict.py            judge it

Reads: the runs of the commit through GitHub's API. Changes nothing.
Calls: gh.
Exit codes: 0 done (also when there are no runs: the list is then empty), 2 bad command line, 4 gh failed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def runs_of_commit(sha, repo):
    raw_runs = common.gh_api(f"repos/{repo}/actions/runs?head_sha={sha}&per_page=100",
                             paginate=True, query=".workflow_runs[]")
    return [common.run_record(raw) for raw in raw_runs]


def latest_per_workflow(runs):
    """Keep the newest run (highest id) of each workflow, in the order of their names."""
    newest = {}
    for run in runs:
        key = run["workflow_id"] or run["workflow"]
        if key not in newest or run["id"] > newest[key]["id"]:
            newest[key] = run
    return sorted(newest.values(), key=lambda run: (run["workflow"], run["id"]))


def commits_from(args):
    if args.sha:
        return [args.sha]
    return [record["head"] for record in common.read_records(sys.stdin) if record.get("head")]


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("sha", nargs="?", help="the commit (default: the 'head' of records on stdin)")
    parser.add_argument("--all", action="store_true", help="every run, not only each workflow's latest")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    for sha in commits_from(args):
        runs = runs_of_commit(sha, args.repo)
        for run in (runs if args.all else latest_per_workflow(runs)):
            if args.format == "text":
                print(f"{run['sha'][:12]} {run['workflow']}: {run['status']} {run['conclusion'] or '-'}"
                      f" (run {run['id']}, attempt {run['attempt']})")
            else:
                common.write_record(run)
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
