#!/usr/bin/env python3
"""pr-files: list the files a pull request (or a git range) changes, with lines added and deleted.

What it does
  Prints one record per changed file: {"path": "src/app.py", "added": 12, "deleted": 3}.
  A renamed file is listed under its new path.

Why
  It is the first step of sizing a change (see files-by-kind and the pr-shape recipe), and the file
  list is something a script can fetch more reliably than a model can read it: `gh pr view` stops at
  100 files, while this pages through all of them (GitHub's own limit is 3,000).

Usage
  pr-files.py 123                          pull request 123 of the current folder's GitHub repository
  pr-files.py 123 --repo owner/repo        another repository
  pr-files.py --git origin/main...HEAD     a git range in the current checkout (any git host)
  pr-files.py 123 | files-by-kind.py --format text

Reads: the pull request's file list through GitHub's API, or `git diff --numstat`. Changes nothing.
Calls: gh (for a pull request number) or git (for --git).
Exit codes: 0 done, 2 bad command line, 4 gh or git failed.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def files_of_pull_request(number, repo):
    # GitHub sends at most 100 files a page; --paginate asks for every page.
    items = common.gh_api(f"repos/{repo}/pulls/{number}/files?per_page=100", paginate=True, query=".[]")
    return [{"path": item["filename"], "added": item["additions"], "deleted": item["deletions"]}
            for item in items]


def new_path_of_rename(path):
    """git writes a rename as "src/{old => new}/x.py" or "old.py => new.py"; keep the new path."""
    if " => " not in path:
        return path
    path = re.sub(r"\{[^{}]* => ([^{}]*)\}", r"\1", path)
    return path.split(" => ")[-1].replace("//", "/")


def files_of_git_range(git_range):
    # --numstat prints "added<TAB>deleted<TAB>path"; binary files show "-" instead of numbers.
    out = common.run(["git", "diff", "--numstat", "-M", git_range])
    files = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        added, deleted = (0 if value == "-" else int(value) for value in parts[:2])
        files.append({"path": new_path_of_rename(parts[-1]), "added": added, "deleted": deleted})
    return files


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("number", nargs="?", type=int, help="the pull request number")
    parser.add_argument("--git", metavar="RANGE", help="a git range instead of a pull request")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    if (args.number is None) == (args.git is None):
        parser.error("give a pull request number or --git RANGE (one of them)")
    files = files_of_git_range(args.git) if args.git else files_of_pull_request(args.number, args.repo)
    for record in files:
        if args.format == "text":
            print(f"+{record['added']:<6} -{record['deleted']:<6} {common.shown(record['path'])}")
        else:
            common.write_record(record)
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
