#!/usr/bin/env python3
"""pr-retarget: change the base branch of a pull request (the branch it would merge into). A dry
run unless you add --apply.

What it does
  Looks up the pull request; refuses unless it is open. If its base is already --base, says so.
  With --apply, asks GitHub to change the base (PATCH repos/OWNER/NAME/pulls/N, field "base").
  With --from BRANCH, it refuses unless the current base is that branch: a check that the pull
  request is still where you think it is in a stack.
  One record: {"number", "old_base", "new_base", "action": "would-retarget" | "retargeted" |
  "already" | "refused", "reason", "dry_run"}

Why
  In a stack of pull requests, each one's base is the branch below it. When the bottom one is
  merged, the next one must point at the main branch before its CI runs again, or the run tests it
  against a branch that is already merged (and a workflow limited to pull requests into the main
  branch does not run at all). GitHub does this by itself only when the merged branch is deleted.

Usage
  pr-retarget.py 124 --base main                      dry run
  pr-retarget.py 124 --base main --from feature-a --apply

Options
  --base BRANCH     the new base (required).
  --from BRANCH     refuse unless the current base is this branch.

Reads: the pull request through GitHub's API.
Changes (only with --apply): the pull request's base branch.
Calls: gh.
Exit codes: 0 retargeted, would retarget, or already there; 1 refused; 2 bad command line;
4 gh failed (GitHub refuses a base that does not exist).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def decide(pull, new_base, expected_from):
    """(action, reason) before anything changes."""
    if pull.get("merged_at") or pull["state"] != "open":
        return "refused", "it is not open"
    old_base = pull["base"]["ref"]
    if old_base == new_base:
        return "already", None
    if expected_from and old_base != expected_from:
        return "refused", f"its base is {old_base}, not {expected_from}"
    return "would-retarget", None


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("number", type=int)
    parser.add_argument("--base", required=True, metavar="BRANCH")
    parser.add_argument("--from", dest="expected_from", metavar="BRANCH")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    common.add_apply_option(parser, "change the base branch")
    args = parser.parse_args()
    pull = common.gh_api(f"repos/{args.repo}/pulls/{args.number}")
    action, reason = decide(pull, args.base, args.expected_from)
    if action == "would-retarget" and args.apply:
        common.gh_api(f"repos/{args.repo}/pulls/{args.number}", method="PATCH", fields={"base": args.base})
        action = "retargeted"
    record = {"number": args.number, "old_base": pull["base"]["ref"], "new_base": args.base, "action": action,
              "reason": reason, "dry_run": not args.apply}
    if args.format == "text":
        print(f"#{args.number}: {action} {record['old_base']} -> {args.base}{', ' + reason if reason else ''}")
    else:
        common.write_record(record)
    return common.NO if action == "refused" else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
