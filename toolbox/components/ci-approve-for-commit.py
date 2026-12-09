#!/usr/bin/env python3
"""ci-approve-for-commit: approve the CI runs waiting for approval on exactly one commit.

What it does
  GitHub holds the CI runs of some outside contributors until a maintainer approves them. Given the
  commit you reviewed, this lists the runs of that commit that wait for approval and, with --apply,
  approves them. It also lists runs of the same branch on OTHER commits that wait too, and leaves
  them alone. Without --apply it only prints what it would approve.

Why
  A fork's pull request had several runs waiting: one per push. Someone approved the oldest. Through
  the workflow's concurrency setting, that run cancelled the run of the current head, so the check
  that mattered never ran and the pull request looked tested when it was not. Approving runs code
  from outside on your CI, so it should be done for the reviewed commit only, on purpose.

Usage
  pr-head.py 123                                   find the head you reviewed
  ci-approve-for-commit.py <SHA>                   dry run: lists what it would approve and what it leaves
  ci-approve-for-commit.py <SHA> --apply           approves the runs of that commit only

Read the pull request's code before approving: an approved run executes it with your CI's rights.

Reads: the commit's runs, and the repository's runs that wait for approval, through GitHub's API.
Changes (only with --apply): approves each waiting run of that exact commit.
Calls: gh.
Exit codes: 0 done (also when nothing waits), 2 bad command line, 4 gh failed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def waits_for_approval(raw):
    # GitHub marks such a run with status or conclusion "action_required", depending on its age.
    return "action_required" in (raw.get("status"), raw.get("conclusion"))


def waiting_runs(repo, sha):
    """(runs of this commit that wait, runs of the same branches on other commits that wait)."""
    of_commit = [raw for raw in common.gh_api(f"repos/{repo}/actions/runs?head_sha={sha}&per_page=100",
                                              paginate=True, query=".workflow_runs[]")
                 if waits_for_approval(raw) and raw["head_sha"] == sha]
    branches = {raw["head_branch"] for raw in of_commit}
    all_waiting = common.gh_api(f"repos/{repo}/actions/runs?status=action_required&per_page=100",
                                paginate=True, query=".workflow_runs[]")
    others = [raw for raw in all_waiting if raw["head_branch"] in branches and raw["head_sha"] != sha]
    return of_commit, others


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("sha", help="the full commit SHA you reviewed")
    common.add_apply_option(parser, "approve the waiting runs of this commit")
    common.add_repo_option(parser)
    args = parser.parse_args()
    if len(args.sha) != 40:
        parser.error("give the full 40-character SHA: a short one could match another commit")
    of_commit, others = waiting_runs(args.repo, args.sha)
    for raw in others:
        print(f"left alone: run {raw['id']} {raw['name']} on {raw['head_sha'][:12]} (another commit)")
    if not of_commit:
        print(f"nothing waits for approval on {args.sha[:12]}")
    for raw in of_commit:
        if args.apply:
            common.gh_api(f"repos/{args.repo}/actions/runs/{raw['id']}/approve", method="POST")
            print(f"approved run {raw['id']} {raw['name']} on {args.sha[:12]}")
        else:
            print(f"would approve run {raw['id']} {raw['name']} on {args.sha[:12]}. Add --apply to do it.")
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
