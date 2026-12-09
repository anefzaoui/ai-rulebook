#!/usr/bin/env python3
"""pr-description-gate: does a pull request's description hold the parts the project requires?

What it does
  Checks the description against a config read from the default branch (or a file you trust):
    {"required_lines": ["Verified:", "Not verified:"],
     "images_when_changed": ["ui/**", "website/**"],
     "issue_keywords": ["Fixes", "Refs"],
     "require_issue_reference": false}
  - required_lines: each must start a line of the description (a list dash and Markdown bold
    around it are fine: "- **Verified:** ...").
  - images_when_changed: when a changed file matches one of these patterns, the description must
    show at least one image (Markdown "![...](...)" or an HTML <img>).
  - issue_keywords: the words allowed before an issue reference. Any of GitHub's closing keywords
    (close, closes, closed, fix, fixes, fixed, resolve, resolves, resolved) that is not in this list
    is refused, because GitHub would act on it (close the issue at merge) in a way the project
    does not want. Comparison ignores case.
  - require_issue_reference: true when the description must reference an issue with one of the
    allowed keywords.
  HTML comments (a template's hints) and code, inline or fenced, are left out before any rule:
  they are not what the description says, and GitHub acts on no keyword inside them.
  One record: {"number", "ok", "problems": [...]}; --format text prints one line per problem, each
  saying what to add or change.

Why
  Pull requests kept arriving without the "Not verified:" line, or with screenshots promised but
  not shown, and the reviewer found out at the end of a long review. One said "Closes #12" about a
  partial fix, and the issue closed at merge with half of it left. A mechanical check, run first,
  sends the description back before anyone reads the code.

Usage
  pr-description-gate.py 123 --config-from-base .github/pr-gate.json
  pr-description-gate.py 123 --config ~/pr-gate.json --format text
  pr-description-gate.py --body-file body.md --files changed.jsonl --config ~/pr-gate.json

Options
  NUMBER                  the pull request (its description and changed files through gh).
  --body-file FILE        check this description instead (no pull request needed).
  --files FILE            changed files as pr-files records (with --body-file; default: none).
  --config FILE | --config-from-base PATH   the config (one is required).
  --base REF              read --config-from-base with git show REF:PATH instead of through GitHub.

Reads: the description and changed files (gh or files), the config. Changes nothing.
Calls: gh (and pr-files) for a pull request number; git or gh to read the config from the base.
Exit codes: 0 every required part is there; 1 something is missing or not allowed; 2 bad command
line; 4 gh or git failed, or the config is unreadable.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import basefile, common  # noqa: E402
from lib.pathmatch import matches_any  # noqa: E402

CLOSING_KEYWORDS = ("close", "closes", "closed", "fix", "fixes", "fixed", "resolve", "resolves", "resolved")
# An issue reference: #12, owner/repo#12, or a link to an issue or pull request.
REFERENCE = r"(?:[\w.-]+/[\w.-]+)?#\d+|https?://\S+/(?:issues|pull)/\d+"
KEYWORD_REFERENCE = re.compile(r"\b([A-Za-z][A-Za-z ]{0,20}?)\s*:?\s+(" + REFERENCE + r")")
IMAGE = re.compile(r"!\[[^\]]*\]\([^)]+\)|<img\s", re.IGNORECASE)
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
# Code is quoted, not said: GitHub acts on no keyword and shows no image inside it.
FENCED_CODE = re.compile(r"^\s*(```|~~~).*?^\s*\1[^\n]*$", re.DOTALL | re.MULTILINE)
INLINE_CODE = re.compile(r"`[^`\n]+`")


def line_pattern(start):
    """A line starting with `start` ("Verified:"), allowing a list dash and bold around the words."""
    words = re.escape(start.rstrip(":"))
    colon = r"(:\*\*|\*\*:|:)" if start.endswith(":") else r"(\*\*)?"
    return re.compile(r"^[-*\s]*(\*\*)?" + words + colon, re.MULTILINE | re.IGNORECASE)


def problems_of(body, paths, config):
    """Every problem of the description, as sentences that say what to do."""
    # A template's hidden hints ("<!-- write Verified: here -->") are not the author's text, and
    # quoted code ("`Closes #12`" in an example) is not what the description says.
    body = INLINE_CODE.sub("", FENCED_CODE.sub("", HTML_COMMENT.sub("", body or "")))
    problems = []
    for start in config.get("required_lines", []):
        if not line_pattern(start).search(body):
            problems.append(f'add a line starting "{start}"')
    image_paths = [path for path in paths if matches_any(path, config.get("images_when_changed", []))]
    if image_paths and not IMAGE.search(body):
        shown = ", ".join(image_paths[:3]) + (f" and {len(image_paths) - 3} more" if len(image_paths) > 3 else "")
        problems.append(f"add at least one image (screenshot) of the change: it changes {shown}")
    problems += keyword_problems(body, config)
    return problems


def keyword_problems(body, config):
    allowed = [word.lower() for word in config.get("issue_keywords", [])]
    problems, has_allowed = [], False
    for match in KEYWORD_REFERENCE.finditer(body):
        # The words before the reference, e.g. "this closes"; the keyword is the end of them.
        words = match.group(1).strip().lower()
        last = words.split()[-1]
        if any(words == word or words.endswith(" " + word) for word in allowed):
            has_allowed = True
        elif last in CLOSING_KEYWORDS and allowed:
            problems.append(f'"{match.group(0).strip()}": "{last}" is not an allowed keyword here '
                            f"(allowed: {', '.join(config['issue_keywords'])})")
    if config.get("require_issue_reference") and not has_allowed:
        problems.append(f"reference an issue with one of: {', '.join(config.get('issue_keywords', []))}")
    return problems


def from_pull_request(number, repo):
    body = (common.gh_api(f"repos/{repo}/pulls/{number}") or {}).get("body") or ""
    code, out = common.run_piece("pr-files", [str(number), "--repo", repo])
    return body, [record["path"] for record in common.read_records(out.splitlines())]


def from_files(body_file, files_file):
    body = basefile.read_trusted_file(body_file)
    paths = []
    if files_file:
        with open(files_file, encoding="utf-8") as handle:
            paths = [record["path"] for record in common.read_records(handle)]
    return body, paths


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("number", nargs="?", type=int, help="the pull request number")
    parser.add_argument("--body-file", metavar="FILE")
    parser.add_argument("--files", metavar="FILE")
    basefile.add_options(parser, "config", "the gate's config (JSON)")
    basefile.add_base_option(parser)
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    if (args.number is None) == (args.body_file is None):
        parser.error("give a pull request NUMBER or --body-file FILE")
    if not (args.config or args.config_from_base):
        parser.error("give --config FILE or --config-from-base PATH")
    text, where = basefile.read(args, "config", repo=args.repo)
    try:
        config = json.loads(text)
    except ValueError as error:
        raise common.ToolError(f"the config ({where}) is not JSON: {error}")
    if args.number is not None:
        body, paths = from_pull_request(args.number, args.repo)
    else:
        body, paths = from_files(args.body_file, args.files)
    problems = problems_of(body, paths, config)
    record = {"number": args.number, "ok": not problems, "problems": problems}
    if args.format == "text":
        name = f"#{args.number}" if args.number is not None else args.body_file
        print(f"{name}: the description has every required part" if not problems else
              f"{name}: the description needs work:\n" + "\n".join(f"- {problem}" for problem in problems))
    else:
        common.write_record(record)
    return common.OK if not problems else common.NO


if __name__ == "__main__":
    common.main_wrapper(main)
