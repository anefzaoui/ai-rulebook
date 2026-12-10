#!/usr/bin/env python3
"""pr-head: the facts about a pull request that merging depends on, one record per pull request.

What it does
  For each pull request number, prints:
  {"number": 123, "state": "open", "draft": false, "head": "<full commit SHA>", "branch": "fix-x",
   "head_repo": "someone/repo", "base": "main", "mergeable": true, "title": "...", "stacked_on": [120],
   "labels": ["urgent"], "author": "login", "author_association": "OWNER"}
  "state" is open, closed or merged. "mergeable" is true, false (conflicts) or null (GitHub has not
  computed it yet; ask again in a few seconds). "stacked_on" lists the pull requests its description
  says it is built on ("builds on #120", "stacked on #120"; see lib/stack.py), often empty.

Why
  A review or a test run applies to one commit. Before anything is merged, someone has to compare
  the commit that was checked with the commit the pull request points to now. This is that lookup,
  done the same way every time.

Usage
  pr-head.py 123                    one pull request
  pr-head.py 123 124 125            several, one line each
  queue-next.py queue.txt | pr-head.py    numbers from records on standard input (field "number")

Reads: each pull request through GitHub's API. Changes nothing.
Calls: gh.
Exit codes: 0 done, 2 bad command line, 4 gh failed (for example, no such pull request).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common, stack  # noqa: E402


def head_of(number, repo):
    """One pull request's record, from GitHub's REST API."""
    pull = common.gh_api(f"repos/{repo}/pulls/{number}")
    if pull.get("merged_at"):
        state = "merged"
    else:
        state = pull["state"]  # "open" or "closed"
    head_repo = (pull["head"].get("repo") or {}).get("full_name")  # None when the fork was deleted
    return {"number": pull["number"], "state": state, "draft": pull.get("draft", False),
            "head": pull["head"]["sha"], "branch": pull["head"]["ref"], "head_repo": head_repo,
            "base": pull["base"]["ref"], "mergeable": pull.get("mergeable"), "title": pull["title"],
            "stacked_on": stack.refs_in_body(pull.get("body")),
            "labels": [label.get("name") for label in pull.get("labels") or []],
            "author": (pull.get("user") or {}).get("login"), "author_association": pull.get("author_association")}


def numbers_from(args):
    """Numbers from the command line, or else from the "number" field of records on stdin."""
    if args.numbers:
        return args.numbers
    return [int(record["number"]) for record in common.read_records(sys.stdin) if "number" in record]


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("numbers", nargs="*", type=int, help="pull request numbers")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    for number in numbers_from(args):
        record = head_of(number, args.repo)
        if args.format == "text":
            mergeable = {True: "mergeable", False: "CONFLICTS", None: "mergeable: unknown yet"}[record["mergeable"]]
            print(f"#{number} {record['state']}{' draft' if record['draft'] else ''} "
                  f"head {record['head'][:12]} ({record['branch']}) {mergeable}  {record['title']}")
        else:
            common.write_record(record)
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
