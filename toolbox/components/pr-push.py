#!/usr/bin/env python3
"""pr-push: push a worktree's commit to a pull request's own branch, never forced. When the pull
request comes from a fork, it pushes to the fork, and only if the author lets maintainers edit it.
A dry run unless you add --apply.

What it does
  1. Looks up the pull request: it must be open; its branch, its head and where the branch lives.
  2. Checks that the worktree's HEAD contains the pull request's current head (a fast-forward), so
     the push adds commits and never replaces any. If the head moved since the worktree was made,
     it refuses: someone pushed in between, and their work comes first.
  3. Picks where to push: the pull request's branch in this repository (--remote, default origin),
     or, for a fork, the fork's URL (--push-url; refused when the fork does not allow edits by
     maintainers).
  4. With --apply: git push DESTINATION HEAD:refs/heads/BRANCH, a plain push. Git and GitHub refuse
     it if the branch moved in the meantime; nothing is ever forced.
  It prints one record:
  {"number", "branch", "head_repo", "to", "old_head", "new_head", "action": "would-push" | "pushed" |
   "up-to-date" | "refused", "reason", "dry_run"}

Why
  A merge line that syncs pull requests with the main branch has to push the sync to each pull
  request's branch, and some of those branches live in forks. Pushing by hand went wrong in both
  directions: a sync pushed to the base repository made a second branch nobody reviewed, and a
  force-push to "fix" a rejected push threw away the author's newest commit. This push goes to the
  right place, only adds commits, and says so when it cannot.

Usage
  pr-push.py 123 --worktree ../work/topic                 dry run: where it would push, and what
  pr-push.py 123 --worktree ../work/topic --apply
  pr-push.py 123 --worktree ../work/topic --push-url "git@github.com:{repo}.git" --apply

Options
  --worktree DIR    the checkout holding the commit to push (its HEAD).
  --remote NAME     the remote of the base repository, for branches that live there (default origin).
  --push-url TEMPLATE  the URL of a fork, {repo} standing for OWNER/NAME
                    (default https://github.com/{repo}.git).

Reads: the pull request through GitHub's API; the worktree's history.
Changes (only with --apply): the pull request's branch (new commits pushed on top).
Calls: gh, git. Network: gh, and git push with --apply.
Exit codes: 0 pushed, would push, or already there; 1 refused (closed, moved, a fork without edits
by maintainers, a push git rejected); 2 bad command line; 4 gh or git failed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

DEFAULT_PUSH_URL = "https://github.com/{repo}.git"


def git(worktree, *args, allowed_codes=(0,)):
    return common.run(["git", "-C", worktree] + list(args), allowed_codes=allowed_codes)


def destination(pull, remote, push_url):
    """(where to push, None) or (None, why not)."""
    head_repo = (pull["head"].get("repo") or {}).get("full_name")
    base_repo = pull["base"]["repo"]["full_name"]
    if head_repo is None:
        return None, "the fork it came from was deleted"
    if head_repo == base_repo:
        return remote, None
    if not pull.get("maintainer_can_modify"):
        return None, f"it comes from the fork {head_repo}, which does not allow edits by maintainers"
    return push_url.replace("{repo}", head_repo), None


def contains(worktree, older, newer):
    """Whether `older` is in `newer`'s history. git answers with its exit code only (0 yes, 1 no,
    128 when a commit is missing here), so any failure counts as no."""
    try:
        common.run(["git", "-C", worktree, "merge-base", "--is-ancestor", older, newer])
        return True
    except common.ToolError:
        return False


def plan(args):
    """The record, without pushing."""
    pull = common.gh_api(f"repos/{args.repo}/pulls/{args.number}")
    worktree = os.path.abspath(args.worktree)
    new_head = git(worktree, "rev-parse", "HEAD").strip()
    record = {"number": args.number, "branch": pull["head"]["ref"],
              "head_repo": (pull["head"].get("repo") or {}).get("full_name"), "to": None,
              "old_head": pull["head"]["sha"], "new_head": new_head, "action": None, "reason": None,
              "dry_run": not args.apply}
    if pull.get("merged_at") or pull["state"] != "open":
        return dict(record, action="refused", reason="it is not open")
    # Where it would go first: a dry run on an untouched worktree still tells a fork it cannot edit.
    to, why_not = destination(pull, args.remote, args.push_url)
    if why_not:
        return dict(record, action="refused", reason=why_not)
    record["to"] = to
    if new_head == record["old_head"]:
        return dict(record, action="up-to-date")
    if not contains(worktree, record["old_head"], new_head):
        return dict(record, action="refused",
                    reason=f"HEAD does not contain the pull request's head {record['old_head'][:12]}: "
                           "it moved, or the worktree was made from another commit (never forced)")
    return dict(record, action="would-push")


def push(args, record):
    """git push, plain. A rejection (the branch moved) is a refusal, not a failure."""
    try:
        git(os.path.abspath(args.worktree), "push", "--quiet", record["to"], f"HEAD:refs/heads/{record['branch']}")
    except common.ToolError as error:
        return dict(record, action="refused", reason=f"git refused the push: {error}")
    return dict(record, action="pushed")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("number", type=int)
    parser.add_argument("--worktree", required=True, metavar="DIR")
    parser.add_argument("--remote", default="origin", metavar="NAME")
    parser.add_argument("--push-url", default=DEFAULT_PUSH_URL, metavar="TEMPLATE")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    common.add_apply_option(parser, "push to the pull request's branch")
    args = parser.parse_args()
    record = plan(args)
    if record["action"] == "would-push" and args.apply:
        record = push(args, record)
    if args.format == "text":
        where = f" to {record['to']}" if record["to"] else ""
        print(f"#{args.number} {record['branch']}: {record['action']}{where}"
              f"{', ' + record['reason'] if record['reason'] else ''}")
    else:
        common.write_record(record)
    return common.NO if record["action"] == "refused" else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
