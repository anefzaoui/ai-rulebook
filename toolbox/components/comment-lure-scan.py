#!/usr/bin/env python3
"""comment-lure-scan: flag issue and pull request comments that ask readers to paste and run a
command that downloads and runs code (a "paste this to fix it" lure). Only reports; never deletes,
hides or answers anything.

What it does
  Reads comments (from GitHub through gh, or from a JSON file) and checks each comment's text against
  a short list of rules. Each comment that matches at least one rule is printed:
  {"id", "issue", "author", "author_association", "created_at", "account_created",
   "account_age_days", "url", "rules": ["powershell-download-run", ...]}
  "account_age_days" is the author's account age when the comment was posted (null with
  --no-account-age or when GitHub does not say). The comment's text is never printed: open "url"
  to read it, and do not run anything from it.

The rules
  powershell-download-run  PowerShell runs what it downloads: iex / Invoke-Expression together with
                           irm, iwr, Invoke-RestMethod, Invoke-WebRequest, DownloadString, WebClient.
  pipe-to-shell            curl or wget piped into a shell or interpreter (| sh, | bash, | python ...).
  shell-runs-download      a shell given a download to run: bash <(curl ...), sh -c "$(wget ...)".
  encoded-command          base64 that becomes a command: powershell -enc <base64>,
                           FromBase64String, base64 -d piped into a shell.
  paste-site-run           a link to a paste site (pastebin and the like) with "run", "execute",
                           "terminal", "PowerShell" or "cmd" in the same comment.
  obfuscated-string        text built to hide a command: PowerShell's -f format operator on a
                           "{0}{1}" string, three or more short quoted pieces joined with +,
                           [char] codes in a row, or backticks inside a word (i`e`x).
  system-tool-download     a Windows system tool told to fetch from the web: mshta, certutil,
                           bitsadmin, regsvr32, rundll32 or msiexec with a URL.
  run-dialog-paste         "press Win+R" (or "the Run dialog") together with "paste" or Ctrl+V.
  Invisible characters (zero-width spaces, soft hyphens) are removed before matching, so they
  cannot split a word to slip past a rule.

Why
  An automatic crash report was answered 96 seconds after it was filed by a two-week-old account:
  "paste this PowerShell to fix the freeze", a command that downloads a script and runs it. People
  who file crash reports are exactly the ones who will try a fix. A maintainer should see such a
  comment before a user runs it; this piece finds them, and a person decides what to do (hide,
  report, warn). It never acts on its own, because a false alarm must not silence a real helper.

Usage
  comment-lure-scan.py --issue 123                         the comments of one issue or pull request
  comment-lure-scan.py --since 2026-01-01T00:00:00Z        every issue comment of the repository since then
  comment-lure-scan.py --file comments.json --no-account-age   comments saved as JSON (a list, or JSON Lines; - for standard input)
  comment-lure-scan.py --since 2026-01-01T00:00:00Z --trust owner-login --format text

Options
  --trust LOGIN       skip comments by this account (repeat), for example your own.
  --no-account-age    do not look up the authors' accounts (one gh call per flagged author).

Reads: the comments; with gh, also each flagged author's public account (users/LOGIN).
Changes nothing. Calls: gh (not with --file and --no-account-age). No other network.
Exit codes: 0 nothing flagged, 1 at least one comment flagged, 2 bad command line, 4 gh failed or
the file could not be read.
"""
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

FLAGS = re.IGNORECASE
SHELLS = r"(?:sudo\s+)?(?:ba|z|da|k|fi)?sh|python3?|perl|ruby|node|pwsh|powershell"
PASTE_SITES = (r"pastebin\.com|paste\.ee|hastebin|rentry\.(?:co|org)|controlc\.com|justpaste\.it|"
               r"ghostbin|pastes\.io|paste\.rs|termbin\.com|dpaste|privatebin|0bin\.net|pastie")

# Each rule is a list of patterns that must ALL be found somewhere in the comment.
RULES = {
    "powershell-download-run": [
        r"\b(?:iex|invoke-expression)\b",
        r"\b(?:irm|iwr|invoke-restmethod|invoke-webrequest|downloadstring|downloadfile|net\.webclient|"
        r"start-bitstransfer)\b",
    ],
    "pipe-to-shell": [rf"\b(?:curl|wget)\b[^\n|]*\|\s*(?:{SHELLS})\b"],
    "shell-runs-download": [rf"\b(?:{SHELLS})\s+(?:-c\s+)?[\"']?(?:<\(|\$\()\s*(?:curl|wget)\b"],
    "encoded-command": [
        r"(?:\b(?:powershell|pwsh)(?:\.exe)?\b[^\n]*\s-(?:e|ec|enc|encodedcommand)\s+[A-Za-z0-9+/=]{16,}"
        rf"|frombase64string|\bbase64\s+(?:-d|--decode)\b[^\n]*\|\s*(?:{SHELLS})\b)",
    ],
    "paste-site-run": [
        rf"\b(?:{PASTE_SITES})",
        r"\b(?:run|execute|terminal|powershell|cmd|command prompt)\b",
    ],
    "obfuscated-string": [
        r"(?:[\"'][^\"'\n]*\{\d+\}[^\"'\n]*[\"']\s*-f\b"                  # "{1}{0}" -f 'x','ie'
        r"|(?:[\"'][^\"'\n]{1,6}[\"']\s*\+\s*){2,}[\"'][^\"'\n]{1,6}[\"']"  # 'i' + 'e' + 'x'
        r"|(?:\[char\]\s*\d+\s*[,+]?\s*){3,}"                              # [char]105+[char]101...
        r"|[a-z]`[a-z]+`[a-z])",                                           # i`e`x
    ],
    "system-tool-download": [r"\b(?:mshta|certutil|bitsadmin|regsvr32|rundll32|msiexec)\b[^\n]*https?://"],
    "run-dialog-paste": [
        r"(?:\bwin(?:dows)?(?:\s*key)?\s*\+\s*r\b|\brun dialog)",
        r"(?:\bpaste\b|\bctrl\s*\+\s*v\b)",
    ],
}
COMPILED = {name: [re.compile(pattern, FLAGS) for pattern in patterns] for name, patterns in RULES.items()}

# Characters that render as nothing; a lure can put them inside a word to slip past a rule.
INVISIBLE = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\u2060\ufeff"), None)


def rules_matched(text):
    """The names of the rules the text matches, in the order they are listed above."""
    clean = (text or "").translate(INVISIBLE)
    return [name for name, patterns in COMPILED.items() if all(p.search(clean) for p in patterns)]


def parse_time(text):
    """A GitHub timestamp ("2026-01-01T00:00:00Z") as an aware datetime, or None."""
    if not text:
        return None
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def read_comments(args):
    """The comments to scan, as GitHub's REST API shapes them."""
    if args.file:
        try:
            if args.file == "-":
                text = sys.stdin.read()
            else:
                with open(args.file, encoding="utf-8") as handle:
                    text = handle.read()
        except OSError as error:
            raise common.ToolError(f"{args.file}: {error}")
        if text.lstrip().startswith("["):
            return json.loads(text)
        return common.read_records(text.splitlines())
    if args.issue:
        return common.gh_api(f"repos/{args.repo}/issues/{args.issue}/comments?per_page=100",
                             paginate=True, query=".[]")
    return common.gh_api(f"repos/{args.repo}/issues/comments?since={args.since}&per_page=100",
                         paginate=True, query=".[]")


def issue_number(comment):
    """The issue or pull request a comment belongs to, from its issue_url (.../issues/123)."""
    url = comment.get("issue_url") or ""
    tail = url.rstrip("/").rsplit("/", 1)[-1]
    return int(tail) if tail.isdigit() else comment.get("issue")


class AccountAges:
    """Looks up each author's account creation time once (gh api users/LOGIN)."""

    def __init__(self, enabled):
        self.enabled = enabled
        self.created = {}

    def created_at(self, login):
        if not self.enabled or not login:
            return None
        if login not in self.created:
            user = common.gh_api(f"users/{login}") or {}
            self.created[login] = user.get("created_at")
        return self.created[login]


def flag(comment, ages):
    """The record for one comment, or None when no rule matches."""
    rules = rules_matched(comment.get("body"))
    if not rules:
        return None
    login = (comment.get("user") or {}).get("login")
    account_created = ages.created_at(login)
    age = None
    posted, created = parse_time(comment.get("created_at")), parse_time(account_created)
    if posted and created:
        age = (posted - created).days
    return {"id": comment.get("id"), "issue": issue_number(comment), "author": login,
            "author_association": comment.get("author_association"),
            "created_at": comment.get("created_at"), "account_created": account_created,
            "account_age_days": age, "url": comment.get("html_url"), "rules": rules}


def as_text(record):
    age = "account age unknown" if record["account_age_days"] is None else \
        f"account {record['account_age_days']} day(s) old"
    where = f"#{record['issue']} " if record["issue"] else ""
    return (f"{where}comment {record['id']} by {record['author']} ({age}, "
            f"{record['author_association'] or 'association unknown'}): {', '.join(record['rules'])}"
            f"  {record['url'] or ''}").rstrip()


def main():
    parser = common.new_parser(__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--issue", type=int, metavar="NUMBER")
    source.add_argument("--since", metavar="TIME", help="ISO 8601, e.g. 2026-01-01T00:00:00Z")
    source.add_argument("--file", metavar="FILE")
    parser.add_argument("--trust", action="append", default=[], metavar="LOGIN")
    parser.add_argument("--no-account-age", action="store_true")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    ages = AccountAges(enabled=not args.no_account_age)
    trusted = {login.lower() for login in args.trust}
    found = 0
    for comment in read_comments(args):
        if ((comment.get("user") or {}).get("login") or "").lower() in trusted:
            continue
        record = flag(comment, ages)
        if record is None:
            continue
        found += 1
        if args.format == "text":
            print(as_text(record))
        else:
            common.write_record(record)
    if args.format == "text" and not found:
        print("no comment matched a lure rule")
    return common.NO if found else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
