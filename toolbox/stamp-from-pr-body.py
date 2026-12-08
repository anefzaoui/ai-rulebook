#!/usr/bin/env python3
"""stamp-from-pr-body: draft a merge stamp from the "Verified:" and "Not verified:" lines a pull
request's description already holds.

What it does
  Reads the pull request's description, finds its "Verified:" and "Not verified:" lines, and prints
  a stamp draft:
    Verified: <the description's line> <your --add text>
    Not verified: <the description's line, or "none stated in the pull request">
  It prints; it never posts. Read the draft, change what you checked yourself, save it, and post it
  with comment-stamp.

Why
  Writing the stamps for a batch of twelve reviewed pull requests by hand took longer than the
  merges, and two came out with the "Not verified" part missing. The author already wrote what they
  verified; the reviewer adds what they checked on top. A draft that starts from the author's words
  keeps both visible, and says plainly when the author wrote nothing.

Usage
  stamp-from-pr-body.py 123
  stamp-from-pr-body.py 123 --add "Reviewed against the checklist; diff read in full." > stamp-123.md

Reads: the pull request's description through GitHub's API. Changes nothing (it prints to stdout).
Calls: gh.
Exit codes: 0 both lines found, 1 the description has no "Verified:" line (the draft says so),
2 bad command line, 4 gh failed.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

# The text after "Verified:" on a line of its own, allowing a list dash and Markdown bold.
VERIFIED = re.compile(r"^[-*\s]*(\*\*)?Verified(:\*\*|\*\*:|:)\s*(?P<text>.+)$", re.MULTILINE | re.IGNORECASE)
NOT_VERIFIED = re.compile(r"^[-*\s]*(\*\*)?Not verified(:\*\*|\*\*:|:)\s*(?P<text>.+)$", re.MULTILINE | re.IGNORECASE)


def draft(body, extra):
    """The stamp text, and whether the description had a Verified line."""
    verified = VERIFIED.search(body or "")
    not_verified = NOT_VERIFIED.search(body or "")
    verified_text = verified.group("text").strip() if verified else "(no Verified line in the pull request)"
    if extra:
        verified_text = f"{verified_text} {extra.strip()}"
    not_verified_text = not_verified.group("text").strip() if not_verified else "none stated in the pull request"
    return f"Verified: {verified_text}\nNot verified: {not_verified_text}\n", bool(verified)


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("number", type=int)
    parser.add_argument("--add", metavar="TEXT", help="what you verified yourself, added to the Verified line")
    common.add_repo_option(parser)
    args = parser.parse_args()
    pull = common.gh_api(f"repos/{args.repo}/pulls/{args.number}")
    text, found = draft(pull.get("body"), args.add)
    sys.stdout.write(text)
    return common.OK if found else common.NO


if __name__ == "__main__":
    common.main_wrapper(main)
