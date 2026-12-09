#!/usr/bin/env python3
"""merge-at-commit: merge a pull request only at the exact commit that was reviewed. A dry run
unless you add --apply.

What it does
  Looks up the pull request, and refuses unless it is open, not a draft, and its head is exactly the
  commit you give. Then, with --apply, it asks GitHub to merge it, passing that commit along: GitHub
  itself refuses the merge if the head moves in the meantime. It prints a record:
  {"number": 123, "sha": "...", "method": "squash", "merged": true, "merge_commit": "..."}

  It does not look at CI. Check CI first with ci-wait (or ci-verdict); the merge-pinned recipe puts
  the steps together: head still pinned, CI green on it, merge at it, post the stamp.

Why
  "Merge pull request 123" means "merge whatever 123 points to when the command runs". A contributor
  pushed after review, a queue merged the new head an hour later, and code nobody had read went in.
  Passing the reviewed SHA makes the merge conditional on the head still being that commit, all the
  way to GitHub's own check.

Usage
  merge-at-commit.py 123 --sha <full SHA>                              dry run
  merge-at-commit.py 123 --sha <full SHA> --apply
  merge-at-commit.py 123 --sha <full SHA> --method merge --apply      keep the branch's commits

Options
  --sha SHA        the full 40-character commit that was reviewed and tested.
  --method M       squash (default), merge or rebase.
  --title TEXT     the merge commit's title (default: GitHub's, which is the pull request's title).

Reads: the pull request through GitHub's API.
Changes (only with --apply): merges the pull request (PUT repos/OWNER/NAME/pulls/N/merge).
Calls: gh.
Exit codes: 0 merged (or would be), 1 refused (not open, draft, head moved, or GitHub said no),
2 bad command line, 4 gh failed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def refusal(pull, sha):
    """Why this pull request may not be merged at this commit, or None when it may."""
    if pull.get("merged_at"):
        return "it is already merged"
    if pull["state"] != "open":
        return f"it is {pull['state']}"
    if pull.get("draft"):
        return "it is a draft"
    if pull["head"]["sha"] != sha:
        return f"its head moved: it is now {pull['head']['sha'][:12]}, not the reviewed {sha[:12]}"
    return None


def merge(repo, number, sha, method, title):
    """Ask GitHub to merge. Returns the merge commit's SHA, or raises ToolError with GitHub's reason."""
    fields = {"sha": sha, "merge_method": method}
    if title:
        fields["commit_title"] = title
    answer = common.gh_api(f"repos/{repo}/pulls/{number}/merge", method="PUT", fields=fields)
    if not answer or not answer.get("merged"):
        raise common.ToolError(f"GitHub did not merge #{number}: {(answer or {}).get('message', 'no answer')}")
    return answer.get("sha")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("number", type=int)
    parser.add_argument("--sha", required=True, metavar="SHA")
    parser.add_argument("--method", choices=("squash", "merge", "rebase"), default="squash")
    parser.add_argument("--title", metavar="TEXT")
    common.add_apply_option(parser, "merge the pull request")
    common.add_repo_option(parser)
    args = parser.parse_args()
    if len(args.sha) != 40:
        parser.error("--sha needs the full 40-character SHA: a short one could match another commit")
    record = {"number": args.number, "sha": args.sha, "method": args.method, "merged": False}
    why_not = refusal(common.gh_api(f"repos/{args.repo}/pulls/{args.number}"), args.sha)
    if why_not:
        print(f"#{args.number}: refused, {why_not}", file=sys.stderr)
        common.write_record(dict(record, refused=why_not))
        return common.NO
    if not args.apply:
        print(f"#{args.number}: would {args.method}-merge at {args.sha[:12]}. Add --apply to merge.", file=sys.stderr)
        common.write_record(dict(record, dry_run=True))
        return common.OK
    try:
        record["merge_commit"] = merge(args.repo, args.number, args.sha, args.method, args.title)
    except common.ToolError as error:
        # GitHub refuses with a reason (head moved, conflict, a required check): report it as a "no".
        print(f"#{args.number}: refused by GitHub, {error}", file=sys.stderr)
        common.write_record(dict(record, refused=str(error)))
        return common.NO
    record["merged"] = True
    print(f"#{args.number}: merged at {args.sha[:12]} ({args.method})", file=sys.stderr)
    common.write_record(record)
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
