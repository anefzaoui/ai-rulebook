#!/usr/bin/env python3
"""merge-commit-is-clean: is a merge commit exactly git's own merge of its two parents?

What it does
  Asks git to merge the commit's two parents again, in memory (git merge-tree), and compares the
  result with the commit's own content. Equal: the merge commit is "clean", it adds nothing of its
  own. Different: it prints which files the merge commit changed beyond a plain merge. When the
  parents conflict, the commit had to resolve them, and the files it resolved are listed for review.
  Prints {"commit", "parents", "clean": true|false, "conflicted": bool, "files": [...]}.

Why
  "Merge main into the branch" is the commit reviewers skip. Twice, such a commit also carried a
  change: once a hand-resolved conflict that dropped lines of the base, once an unrelated edit made
  while the merge was open. A clean merge needs no review; anything beyond it does, and this says
  which files.

Usage
  merge-commit-is-clean.py <merge commit SHA>              in a checkout that has the commit
  merge-commit-is-clean.py HEAD --format text

Reads: the local repository (git rev-parse, git merge-tree, git diff). Changes nothing: merge-tree
works in memory and writes no files and no refs.
Calls: git (2.38 or newer, for merge-tree --write-tree). No network.
Exit codes: 0 clean, 1 it carries changes beyond a plain merge (or resolved conflicts), 2 bad command
line or not a merge commit, 4 git failed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def parents_of(commit):
    parents = common.run(["git", "rev-list", "--parents", "-n", "1", commit]).split()[1:]
    if len(parents) != 2:
        raise common.ToolError(f"{commit} has {len(parents)} parent(s); a merge commit has two")
    return parents


def check(commit):
    first, second = parents_of(commit)
    # merge-tree exits 1 when the parents conflict; its first line is still the merged tree.
    out = common.run(["git", "merge-tree", "--write-tree", "--name-only", first, second], allowed_codes=(0, 1))
    lines = out.splitlines()
    merged_tree = lines[0].strip()
    conflicted = len(lines) > 1 and any(line.strip() for line in lines[1:])
    own_tree = common.run(["git", "rev-parse", f"{commit}^{{tree}}"]).strip()
    files = []
    if merged_tree != own_tree:
        files = common.run(["git", "diff", "--name-only", merged_tree, own_tree]).split()
    return {"commit": commit, "parents": [first, second], "clean": merged_tree == own_tree,
            "conflicted": conflicted, "files": files}


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("commit", help="the merge commit (a SHA, HEAD, a branch name...)")
    common.add_format_option(parser)
    args = parser.parse_args()
    try:
        result = check(args.commit)
    except common.ToolError as error:
        if "parent(s)" in str(error):
            parser.error(str(error))
        raise
    if args.format == "jsonl":
        common.write_record(result)
    elif result["clean"]:
        print(f"CLEAN: {args.commit} is exactly the merge of {result['parents'][0][:12]} and {result['parents'][1][:12]}")
    else:
        why = "resolved conflicts or added changes in" if result["conflicted"] else "added changes in"
        print(f"NOT CLEAN: {args.commit} {why} {len(result['files'])} file(s):")
        for name in result["files"]:
            print(f"  {name}")
    return common.OK if result["clean"] else common.NO


if __name__ == "__main__":
    common.main_wrapper(main)
