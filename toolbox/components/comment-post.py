#!/usr/bin/env python3
"""comment-post: post a comment, written in a file, on a pull request or an issue, after scanning it
for secrets and invisible characters. A dry run unless you add --apply.

What it does
  Reads the file, refuses it when it is empty or when scan-for-secrets or scan-control-chars find
  something in it, adds --note as a last paragraph, and posts it as one comment. Without --apply it
  prints the exact comment it would post. For a "Verified: / Not verified:" stamp use comment-stamp,
  which also checks those two lines.

Why
  A maintainer pushed fixes onto a contributor's branch and explained them in a comment typed into
  the browser: one comment pasted a local path, and the next said nothing at all about why the
  commits were there. Writing the comment in a file first, scanning it, and posting it with the
  same piece every time keeps both out.

Usage
  comment-post.py 123 --body changes-123.md                     dry run: prints the comment
  comment-post.py 123 --body changes-123.md --note "Pushed as abc123." --apply

Reads: the file. Changes (only with --apply): adds one comment to the pull request or issue.
Calls: gh; scan-for-secrets and scan-control-chars on the file.
Exit codes: 0 posted (or would be), 1 refused (empty, or the scan found something), 2 bad command
line, 4 gh failed or the file is unreadable.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import basefile, common, publiccheck  # noqa: E402


def comment_body(text, note):
    parts = [text.strip()] + ([note.strip()] if note else [])
    return "\n\n".join(parts) + "\n"


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("number", type=int, help="the pull request or issue")
    parser.add_argument("--body", required=True, metavar="FILE", help="the comment, as Markdown")
    parser.add_argument("--note", metavar="TEXT", help="a last paragraph added to the comment")
    common.add_apply_option(parser, "post the comment")
    common.add_repo_option(parser)
    args = parser.parse_args()
    text = basefile.read_trusted_file(args.body)
    problems = [] if text.strip() else ["the file is empty"]
    problems += publiccheck.scan_problems(args.body)
    if problems:
        print(f"#{args.number}: comment refused: " + "; ".join(problems))
        return common.NO
    body = comment_body(text, args.note)
    if not args.apply:
        print(f"#{args.number}: would post this comment (add --apply to post it):\n---\n{body}---")
        return common.OK
    common.gh_api(f"repos/{args.repo}/issues/{args.number}/comments", method="POST", fields={"body": body})
    print(f"#{args.number}: comment posted")
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
