#!/usr/bin/env python3
"""check-in-tree: run a project's own check on a commit, inside a temporary worktree of it, with
the base branch's copy of the check's own files. The worktree is always removed.

What it does
  1. Makes a temporary worktree of the current checkout at HEAD_COMMIT (detached).
  2. If the commits between --base and HEAD_COMMIT changed any of the check's own files
     (--check-file, or "check_files" in the config), puts the base's copy of them into the tree: a
     pull request cannot change the check that judges it.
  3. Runs the command inside the tree (never through a shell; "{python}" is this Python), and
     removes the tree.
  One record: {"head", "check_files_from": "base" | "head", "changed_by_head": [...], "exit_code",
  "passed", "output_tail": [the last lines of its output]}. The whole output goes to standard error.
  The command and its files can come from a config (JSON), so a recipe or a flow can name the
  project's check without knowing it:
    {"check": {"command": ["{python}", "tools/import-list-check.py", "--min", "6.1"],
               "check_files": ["tools/import-list-check.py", "tools/import-lists/"]}}

Why
  A check copied out of the tree into another folder once looked for a sibling file next to itself,
  found nothing and stopped a good change; a check run from the pull request's own copy would let a
  pull request loosen it. Running the base's copy, inside the tree, avoids both. This is the same
  step the merge-train flow runs as its pre-check, as a piece of its own.

Usage
  check-in-tree.py <sha> --base origin/main --command "{python} tools/check.py" --check-file tools/
  check-in-tree.py <sha> --base origin/main --config check.json

Options
  HEAD_COMMIT        the commit to check (must exist in the current checkout: fetch it first).
  --base REF         the base branch's commit (default origin/main).
  --command TEXT     the check, split like a shell would split it, then run without one.
  --check-file PATH  a file of the check (repeat; a folder ends in "/"). Required with --command.
  --config FILE      a JSON file with "check": {"command": [...], "check_files": [...]}, instead.
  --tail N           how many last lines of output the record keeps (default 20).

Reads: the checkout's history. Changes: a temporary worktree, removed at the end. The check itself
may do anything its command does: name only checks you trust, and remember that a check that builds
the code runs the code under review (its build scripts, for one).
Calls: git, and the check's command.
Exit codes: 0 the check passed, 1 it failed, 2 bad command line, 4 git failed or the config is bad.
"""
import json
import os
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common, worktree  # noqa: E402


def check_from(args, parser):
    """(argv, check files) from the command line or the config."""
    if args.config:
        try:
            with open(args.config, encoding="utf-8") as handle:
                check = json.load(handle)["check"]
            return list(check["command"]), list(check.get("check_files", []))
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise common.ToolError(f"cannot read the check from {args.config}: {error}")
    if not args.check_file:
        parser.error("--command needs --check-file: the files the check is made of")
    return shlex.split(args.command), args.check_file


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("head", metavar="HEAD_COMMIT")
    parser.add_argument("--base", default="origin/main", metavar="REF")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--command", metavar="TEXT")
    source.add_argument("--config", metavar="FILE")
    parser.add_argument("--check-file", action="append", default=[], metavar="PATH")
    parser.add_argument("--tail", type=int, default=20, metavar="N")
    common.add_format_option(parser)
    args = parser.parse_args()
    argv, files = check_from(args, parser)
    head = common.run(["git", "rev-parse", "--verify", args.head + "^{commit}"]).strip()
    base = common.run(["git", "rev-parse", "--verify", args.base + "^{commit}"]).strip()
    result = worktree.run_check_in_tree(head, base, argv, files)
    output = result.pop("output")
    sys.stderr.write(output)
    record = dict(result, output_tail=output.splitlines()[-args.tail:] if args.tail > 0 else [])
    if args.format == "text":
        verdict = "passed" if record["passed"] else f"FAILED (exit code {record['exit_code']})"
        print(f"{head[:12]}: the check {verdict}; its files from the {record['check_files_from']}")
    else:
        common.write_record(record)
    return common.OK if record["passed"] else common.NO


if __name__ == "__main__":
    common.main_wrapper(main)
