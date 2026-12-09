#!/usr/bin/env python3
"""pr-push-fixes: push a maintainer's fix commits onto a contributor's pull request branch, only when
the contributor allows it, and only as a fast-forward of the head GitHub has now. A dry run unless
you add --apply.

What it does
  1. Looks up the pull request: open?, its head commit, its branch and the repository it lives in
     (often the contributor's fork), and whether "maintainers may edit" is on.
  2. Refuses when the branch lives in another repository and the contributor did not allow edits:
     the push would be rejected anyway, and the right move is to ask them, or to open your own pull
     request with their commits.
  3. In --worktree (a checkout of the pull request's branch with your commits on top): refuses
     when there are uncommitted changes, when the pull request's head is not in the worktree's
     history (it moved, or was never fetched), or when there is nothing new to push.
  4. Lists the commits that would be pushed, and with --apply pushes HEAD to the branch without
     force: git refuses it if the branch moved after step 1.
  One record: {"number", "head_repo", "branch", "pr_head", "new_head", "commits": [{"sha",
  "subject"}], "maintainer_can_modify", "action": "would-push" | "pushed" | "refused", "reason"}.

Why
  A maintainer fixed two lines in a contributor's pull request by force-pushing a rebased branch:
  the contributor's own new commit, pushed a minute before, was gone. Another time the push failed
  halfway through a merge night because the contributor had not allowed edits. Checking the
  permission first and pushing only on top of the head GitHub has keeps every contributor commit.

Usage
  git fetch origin pull/123/head && git switch -c fix-123 FETCH_HEAD   then commit your fixes
  pr-push-fixes.py 123 --worktree .                     dry run: what would be pushed
  pr-push-fixes.py 123 --worktree . --apply

Options
  --worktree DIR    the checkout with your commits on top of the pull request's head (required).
  --push-url URL    where to push (default: https://github.com/<head repo>.git, which uses your git
                    credentials for GitHub). A remote name works too.

Reads: the pull request through gh; the worktree's history. Changes (only with --apply): the pull
request's branch (one push, never forced).
Calls: gh, git.
Exit codes: 0 pushed (or would be); 1 refused (the record says why); 2 bad command line; 4 gh or git
failed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def git(worktree, *args, allowed_codes=(0,)):
    return common.run(["git", "-C", worktree] + list(args), allowed_codes=allowed_codes)


def pull_facts(number, repo):
    pull = common.gh_api(f"repos/{repo}/pulls/{number}")
    head_repo = (pull["head"].get("repo") or {}).get("full_name")
    base_repo = (pull["base"].get("repo") or {}).get("full_name")
    return {"number": number, "state": "merged" if pull.get("merged_at") else pull["state"],
            "head_repo": head_repo, "same_repo": head_repo is not None and head_repo == base_repo,
            "branch": pull["head"]["ref"], "pr_head": pull["head"]["sha"],
            "maintainer_can_modify": bool(pull.get("maintainer_can_modify"))}


def refusal(facts, worktree):
    """Why the push may not happen (None when it may), checked from the cheapest fact on."""
    if facts["state"] != "open":
        return f"the pull request is {facts['state']}"
    if facts["head_repo"] is None:
        return "the contributor's repository was deleted; open your own pull request with their commits"
    if not facts["same_repo"] and not facts["maintainer_can_modify"]:
        return ("the contributor did not allow edits by maintainers: ask them to tick \"Allow edits by "
                "maintainers\", or open your own pull request with their commits")
    if git(worktree, "status", "--porcelain", "--untracked-files=no").strip():
        return "the worktree has uncommitted changes: commit your fixes first"
    if not has_commit(worktree, facts["pr_head"]):
        return (f"the pull request's head {facts['pr_head'][:12]} is not in the worktree: "
                f"git fetch origin pull/{facts['number']}/head, then put your commits on top of it")
    if not is_ancestor(worktree, facts["pr_head"], "HEAD"):
        return (f"the worktree's HEAD does not build on the pull request's head {facts['pr_head'][:12]} "
                "(it moved, or your branch started elsewhere): merge or rebase your fixes onto it; "
                "this piece never force-pushes")
    if git(worktree, "rev-parse", "HEAD").strip() == facts["pr_head"]:
        return "nothing to push: the worktree is at the pull request's head"
    return None


def has_commit(worktree, sha):
    # --verify --quiet prints the commit when it exists and nothing (exit 1) when it does not.
    out = git(worktree, "rev-parse", "--verify", "--quiet", sha + "^{commit}", allowed_codes=(0, 1, 128))
    return bool(out.strip())


def is_ancestor(worktree, older, newer):
    """Whether `older` is in `newer`'s history (git answers with its exit code: 0 yes, 1 no)."""
    try:
        git(worktree, "merge-base", "--is-ancestor", older, newer)
        return True
    except common.ToolError:
        return False


def new_commits(worktree, pr_head):
    out = git(worktree, "log", "--reverse", "--format=%H %s", f"{pr_head}..HEAD")
    return [{"sha": line[:40], "subject": line[41:]} for line in out.splitlines() if line.strip()]


def as_text(record):
    name = f"#{record['number']}"
    if record["action"] == "refused":
        return f"{name}: not pushed: {record['reason']}"
    target = f"{record['head_repo']}:{record['branch']}"
    lines = [f"{name}: {'pushed' if record['action'] == 'pushed' else 'would push'} "
             f"{len(record['commits'])} commit(s) onto {target} "
             f"({record['pr_head'][:12]}..{record['new_head'][:12]})"]
    lines += [f"  {commit['sha'][:12]} {commit['subject']}" for commit in record["commits"]]
    if record["action"] == "would-push":
        lines.append("Add --apply to push.")
    return "\n".join(lines)


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("number", type=int)
    parser.add_argument("--worktree", required=True, metavar="DIR")
    parser.add_argument("--push-url", metavar="URL")
    common.add_apply_option(parser, "push the commits")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    worktree = os.path.abspath(args.worktree)
    facts = pull_facts(args.number, args.repo)
    record = {key: facts[key] for key in ("number", "head_repo", "branch", "pr_head", "maintainer_can_modify")}
    record.update({"new_head": None, "commits": [], "action": "refused", "reason": refusal(facts, worktree)})
    if record["reason"] is None:
        record["new_head"] = git(worktree, "rev-parse", "HEAD").strip()
        record["commits"] = new_commits(worktree, facts["pr_head"])
        record["action"] = "would-push"
        if args.apply:
            url = args.push_url or f"https://github.com/{facts['head_repo']}.git"
            # No --force: if the contributor pushed after our look-up, git refuses and nothing is lost.
            git(worktree, "push", url, f"HEAD:refs/heads/{facts['branch']}")
            record["action"] = "pushed"
    if args.format == "text":
        print(as_text(record))
    else:
        common.write_record(record)
    return common.NO if record["action"] == "refused" else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
