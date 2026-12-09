#!/usr/bin/env python3
"""comment-stamp: post a "Verified: / Not verified:" stamp as a comment on a pull request. A dry run
unless you add --apply.

What it does
  Reads a stamp file, checks that it has a "Verified:" line and a "Not verified:" line, scans it
  for secrets and invisible characters (with scan-for-secrets and scan-control-chars), and posts it
  as a comment. With --merged-at SHA it starts with "Merged at <sha>."; with --note it adds a last
  paragraph (for example "Tested together with the others in a combined branch at <sha>.").
  Without --apply it prints the exact comment it would post.

Why
  Every merge should say how it was verified, and what was not: "Verified: real browser, Linux and
  Windows. Not verified: macOS (no machine)". "None" is an allowed answer; a missing line is not. A
  stamp written by hand each time drifts (one forgets the "Not verified" line, one pastes a local
  path), so the check is mechanical and happens before anything public is posted.

The stamp file
  Plain text or Markdown with, somewhere, a line starting "Verified:" and a line starting
  "Not verified:" (bold markers such as **Verified:** are fine). Write it in your run folder.
  stamp-from-pr-body drafts one from the pull request's own description.

Usage
  comment-stamp.py 123 --stamp stamp-123.md                           dry run: prints the comment
  comment-stamp.py 123 --stamp stamp-123.md --merged-at <SHA> --apply

Reads: the stamp file. Changes (only with --apply): adds one comment to the pull request.
Calls: gh; and scan-for-secrets and scan-control-chars on the stamp file.
Exit codes: 0 posted (or would be), 1 refused (a line missing, or the scan found something),
2 bad command line, 4 gh failed or the file is unreadable.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

# "Verified:" at the start of a line, allowing a list dash before it and Markdown bold around it
# ("**Verified:**" or "**Verified**:"). The colon is required.
VERIFIED_LINE = re.compile(r"^[-*\s]*(\*\*)?Verified(:\*\*|\*\*:|:)", re.MULTILINE | re.IGNORECASE)
NOT_VERIFIED_LINE = re.compile(r"^[-*\s]*(\*\*)?Not verified(:\*\*|\*\*:|:)", re.MULTILINE | re.IGNORECASE)


def problems_with(stamp_path, text):
    """Why this stamp may not be posted, as a list (empty when it may)."""
    problems = []
    if not VERIFIED_LINE.search(text):
        problems.append('no line starting "Verified:"')
    if not NOT_VERIFIED_LINE.search(text):
        problems.append('no line starting "Not verified:" (write "Not verified: none" if nothing was left out)')
    # A comment is public. The two scanners report where and what kind, never the text itself.
    for scanner in ("scan-for-secrets", "scan-control-chars"):
        code, out = common.run_piece(scanner, [stamp_path, "--format", "text"])
        if code != common.OK:
            problems.append(f"{scanner} found: {'; '.join(out.splitlines()[:3])}")
    return problems


def comment_body(text, merged_at, note):
    parts = []
    if merged_at:
        parts.append(f"Merged at {merged_at[:12]}.")
    parts.append(text.strip())
    if note:
        parts.append(note.strip())
    return "\n\n".join(parts) + "\n"


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("number", type=int)
    parser.add_argument("--stamp", required=True, metavar="FILE")
    parser.add_argument("--merged-at", metavar="SHA")
    parser.add_argument("--note", metavar="TEXT")
    common.add_apply_option(parser, "post the comment")
    common.add_repo_option(parser)
    args = parser.parse_args()
    with open(args.stamp, encoding="utf-8") as handle:
        text = handle.read()
    problems = problems_with(args.stamp, text)
    if problems:
        print(f"#{args.number}: stamp refused: " + "; ".join(problems))
        return common.NO
    body = comment_body(text, args.merged_at, args.note)
    if not args.apply:
        print(f"#{args.number}: would post this comment (add --apply to post it):\n---\n{body}---")
        return common.OK
    common.gh_api(f"repos/{args.repo}/issues/{args.number}/comments", method="POST", fields={"body": body})
    print(f"#{args.number}: stamp posted")
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
