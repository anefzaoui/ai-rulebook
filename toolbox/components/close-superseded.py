#!/usr/bin/env python3
"""close-superseded: close a pull request once the one that replaced it is merged. A dry run unless
you add --apply.

What it does
  Takes pairs NEW:OLD. For each pair, if NEW is merged and OLD is still open, it closes OLD with a
  comment pointing to NEW. If NEW is not merged yet, OLD is left open and the pair is reported. It
  never closes anything whose replacement did not land.

Why
  When a maintainer finishes someone's pull request on a new branch (to fix it up, or to combine
  several), the original stays open and confuses everyone: reviewers look at it, bots rebase it, its
  author wonders what happened. Closing it by hand is easy to forget, and closing it before the
  replacement is merged loses the trail if the replacement is dropped. The order is the rule.

Usage
  close-superseded.py 130:121 131:122                        dry run
  close-superseded.py 130:121 --apply
  close-superseded.py 130:121 --comment "Thank you! Finished and merged in #130." --apply

Options
  --comment TEXT   the comment on OLD (default: "Superseded by #NEW, which is merged. Thank you!").
                   "{new}" in the text is replaced by NEW's number.

Reads: both pull requests through GitHub's API.
Changes (only with --apply): comments on OLD and closes it.
Calls: gh.
Exit codes: 0 done (closed, would close, or nothing to do), 1 a pair was left because NEW is not
merged, 2 bad command line, 4 gh failed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

DEFAULT_COMMENT = "Superseded by #{new}, which is merged. Thank you!"


def parse_pair(text):
    new, _, old = text.partition(":")
    if not new.isdigit() or not old.isdigit():
        raise common.ToolError(f'a pair is "NEW:OLD" with two numbers, got "{text}"')
    return int(new), int(old)


def state_of(repo, number):
    pull = common.gh_api(f"repos/{repo}/pulls/{number}")
    return "merged" if pull.get("merged_at") else pull["state"]


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("pairs", nargs="+", metavar="NEW:OLD")
    parser.add_argument("--comment", default=DEFAULT_COMMENT)
    common.add_apply_option(parser, "comment on and close the old pull requests")
    common.add_repo_option(parser)
    args = parser.parse_args()
    left = 0
    for new, old in [parse_pair(text) for text in args.pairs]:
        new_state, old_state = state_of(args.repo, new), state_of(args.repo, old)
        if old_state != "open":
            print(f"#{old}: already {old_state}, nothing to do")
        elif new_state != "merged":
            left += 1
            print(f"#{old}: left open, its replacement #{new} is {new_state}, not merged")
        elif not args.apply:
            print(f"#{old}: would comment and close (#{new} is merged). Add --apply to do it.")
        else:
            body = args.comment.replace("{new}", str(new))
            common.gh_api(f"repos/{args.repo}/issues/{old}/comments", method="POST", fields={"body": body})
            common.gh_api(f"repos/{args.repo}/pulls/{old}", method="PATCH", fields={"state": "closed"})
            print(f"#{old}: commented and closed (superseded by #{new})")
    return common.NO if left else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
