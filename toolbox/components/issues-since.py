#!/usr/bin/env python3
"""issues-since: the issues and pull requests opened after a given number, oldest first.

What it does
  Lists the repository's issues and pull requests, newest first, page by page, and stops at the
  first one whose number is not above --after. Prints one record each, oldest first:
  {"number": 124, "kind": "issue" | "pr", "state": "open", "title": "...", "author": "someone",
   "author_association": "NONE", "created_at": "...", "url": "..."}
  Issue and pull request numbers share one counter on GitHub, so "every number above the last one
  I handled" is exactly "everything new", whatever its labels, state or kind.

Why
  A morning sweep that used a search filter ("is:open created:>yesterday") missed an issue that was
  opened and closed overnight, and another whose author's account was hidden from search. The
  numbers are the one complete record: remember the last number handled, and list what is above it.

Usage
  issues-since.py --after 2290                      everything opened since #2290
  issues-since.py --after 2290 --format text
  issues-since.py --after 2290 | comment-lure-scan.py ...   (see the nightly-sweep flow)

Options
  --after N       the last number already handled (required).
  --max-pages N   stop after this many pages of 100 (default 20), so a wrong number cannot list a
                  whole repository's history.

Reads: the repository's issue list through GitHub's API (issues?state=all&sort=created).
Changes nothing. Calls: gh.
Exit codes: 0 done (also when nothing is new), 2 bad command line, 4 gh failed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

PER_PAGE = 100


def newer_than(repo, after, max_pages):
    """The raw issues above `after`, newest first, fetched one page at a time."""
    found = []
    for page in range(1, max_pages + 1):
        path = (f"repos/{repo}/issues?state=all&sort=created&direction=desc"
                f"&per_page={PER_PAGE}&page={page}")
        items = common.gh_api(path) or []
        for item in items:
            if item["number"] <= after:
                return found
            found.append(item)
        if len(items) < PER_PAGE:
            return found
    return found


def record_of(item):
    return {"number": item["number"], "kind": "pr" if item.get("pull_request") else "issue",
            "state": item.get("state"), "title": item.get("title"),
            "author": (item.get("user") or {}).get("login"),
            "author_association": item.get("author_association"),
            "created_at": item.get("created_at"), "url": item.get("html_url")}


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--after", type=int, required=True, metavar="N")
    parser.add_argument("--max-pages", type=int, default=20, metavar="N")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    items = sorted(newer_than(args.repo, args.after, args.max_pages), key=lambda item: item["number"])
    for item in items:
        record = record_of(item)
        if args.format == "text":
            print(f"#{record['number']} {record['kind']} {record['state']} by {record['author']}: {record['title']}")
        else:
            common.write_record(record)
    if args.format == "text" and not items:
        print(f"nothing new after #{args.after}")
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
