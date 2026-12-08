#!/usr/bin/env python3
"""train-holds: from a train's record, the pull requests that may be merged on the strength of the
train's CI run, each at its pinned head.

What it does
  Reads what train-build printed (a file, or standard input). For each pull request the train holds,
  it checks three things on GitHub, now:
  - the train branch still points to the train head that was built (and tested);
  - the pull request's head is inside the train head (an ancestor of it);
  - the pull request is still open and still at that head.
  Each pull request that passes all three is printed as {"number", "head", "train_head", "train"},
  ready for merge-at-commit (with --format text: "NUMBER HEAD TRAIN_HEAD", for shell loops).
  The others are reported on standard error with the reason.

Why
  A train is only worth what it tested. One merge step was handed the original list of candidates
  instead of the list the train held, and would have merged pull requests no run had tested; another
  time a contributor pushed after the train was built. The merge step must read what the train
  actually holds, and check it is still true when it acts.

Usage
  train-holds.py train.jsonl
  train-holds.py train.jsonl --format text | while read -r number head train_head; do ...; done

Reads: the train record; the train branch, each comparison and each pull request through GitHub's API.
Changes nothing. Calls: gh.
Exit codes: 0 every held pull request may be merged, 1 at least one may not (the others are still
printed), 2 bad command line, 4 gh failed or the train record is unreadable.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def read_train(stream):
    """(train record, held pull request records) from train-build's output."""
    records = common.read_records(stream)
    trains = [record for record in records if "train" in record]
    if len(trains) != 1:
        raise common.ToolError("the input must hold exactly one train record (train-build's last line)")
    return trains[0], [record for record in records if record.get("held") is True]


def train_branch_moved(repo, train):
    branch = common.gh_api(f"repos/{repo}/branches/{train['train']}")
    return branch["commit"]["sha"] != train["head"]


def why_not_mergeable(repo, record, train_head):
    """Why this held pull request may not be merged on the train's strength, or None."""
    comparison = common.gh_api(f"repos/{repo}/compare/{record['head']}...{train_head}")
    if comparison["status"] not in ("ahead", "identical"):
        return f"its head {record['head'][:12]} is not inside the train head"
    pull = common.gh_api(f"repos/{repo}/pulls/{record['number']}")
    if pull.get("merged_at") or pull["state"] != "open":
        return "it is no longer open"
    if pull["head"]["sha"] != record["head"]:
        return f"its head moved to {pull['head']['sha'][:12]} after the train was built"
    return None


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("record", nargs="?", help="train-build's output (default: standard input)")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    if args.record:
        with open(args.record, encoding="utf-8") as handle:
            train, held = read_train(handle)
    else:
        train, held = read_train(sys.stdin)
    if not train.get("pushed"):
        raise common.ToolError("this train was never pushed (built without --apply): nothing was tested")
    if train_branch_moved(args.repo, train):
        print(f"the branch {train['train']} no longer points to the tested head {train['head'][:12]}", file=sys.stderr)
        return common.NO
    left_out = 0
    for record in held:
        reason = why_not_mergeable(args.repo, record, train["head"])
        if reason:
            left_out += 1
            print(f"#{record['number']}: left out, {reason}", file=sys.stderr)
            continue
        if args.format == "text":
            print(f"{record['number']} {record['head']} {train['head']}")
        else:
            common.write_record({"number": record["number"], "head": record["head"],
                                 "train_head": train["head"], "train": train["train"]})
    return common.NO if left_out else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
