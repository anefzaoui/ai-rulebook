#!/usr/bin/env python3
"""review-checks: the review checks a change triggers, picked from a REVIEW.md-style file as the
default branch has it, as a checklist for the reviewer.

What it does
  Reads the changed files (pr-files records on standard input), a config that maps path patterns
  to sections of a review file, and the review file itself. Both the config and the review file
  are read from the default branch (or from a file you trust), never from the pull request:
    {"review_file": "REVIEW.md",
     "always": ["Every change"],
     "sections": [
       {"heading": "Translations", "paths": ["locales/**", "*.po"]},
       {"heading": "CI workflows", "paths": [".github/workflows/**"]}]}
  A section is triggered when one changed file matches one of its patterns ("always" sections are
  triggered by any change). For each triggered section it takes the list items under that heading
  in the review file (up to the next heading of the same or a higher level; an item's indented
  lines are part of it). A section with no list at all gives its paragraphs instead. One record
  per section:
    {"section": "Translations", "triggered_by": ["locales/de.json"], "items": ["..."], "found": true}
  --format text prints the checklist in Markdown, "- [ ]" before every item, ready to save.

Why
  A reviewer read a contributor's pull request against the checklist in the pull request's own
  branch: the pull request had removed the line about workflow files, and a workflow change went in
  unchecked. And reading the whole checklist for every change trains people to skim it. So the
  checks come from the default branch's copy, and only the sections the diff touches are listed.

Usage
  pr-files.py 123 | review-checks.py --config-from-base tools/review-map.json --format text
  pr-files.py 123 | review-checks.py --config ~/review-map.json --base origin/main
  pr-files.py --git origin/main...HEAD | review-checks.py --config map.json --review FILE

Options
  --config FILE | --config-from-base PATH   the path-to-section map (one is required).
  --review FILE | --review-from-base PATH   the review file (default: the config's "review_file",
                                            from the default branch).
  --base REF       read "-from-base" files with git show REF:PATH (a local checkout) instead of
                   GitHub's copy on the default branch.
  --repo OWNER/NAME  the GitHub repository, for reading through GitHub.

Reads: standard input; the config and review file (from disk, git or GitHub). Changes nothing.
Calls: gh or git, only to read those two files.
Exit codes: 0 done; 1 a configured heading is not in the review file (the checklist would miss
it; the record says "found": false); 2 bad command line; 4 gh or git failed, or bad input.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import basefile, common  # noqa: E402
from lib.pathmatch import matches_any  # noqa: E402

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
# A list item: "- x", "* x", "+ x" or "1. x", with an optional "[ ]" or "[x]" box.
LIST_ITEM = re.compile(r"^\s{0,3}(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(.+)$")
SHOWN_PATHS = 5  # how many triggering files the text checklist names per section


def plain(heading):
    """A heading as people compare them: no Markdown bold or code marks, no trailing colon, any case."""
    return re.sub(r"[*_`]", "", heading).strip().rstrip(":").strip().lower()


def sections_of(text):
    """{plain heading: [checks]} for every heading of a Markdown file: its list items, each with its
    continuation lines, or its paragraphs when it has no list."""
    items, paragraphs = {}, {}  # plain heading -> [parts of one check, as lists of lines]
    stack, current, in_code = [], None, False  # stack: (level, plain heading) we are inside
    for line in text.splitlines():
        if line.strip().startswith(("```", "~~~")):
            in_code, current = not in_code, None
            continue
        heading = None if in_code else HEADING.match(line)
        if in_code or not stack and not heading:
            continue
        item = LIST_ITEM.match(line)
        if heading:
            level = len(heading.group(1))
            stack = [entry for entry in stack if entry[0] < level] + [(level, plain(heading.group(2)))]
            items.setdefault(stack[-1][1], [])
            paragraphs.setdefault(stack[-1][1], [])
            current = None
        elif not line.strip():
            current = None  # a blank line ends an item or a paragraph
        elif item or current is None:
            # A new item or paragraph belongs to every heading it sits under: "## Code" also
            # holds the checks of "### Rust".
            current = [item.group(1).strip() if item else line.strip()]
            for _, name in stack:
                (items if item else paragraphs)[name].append(current)
        else:
            current.append(line.strip())  # a continuation line of the item or paragraph
    return {name: [" ".join(parts) for parts in (items[name] or paragraphs[name])] for name in items}


def load_config(args):
    text, where = basefile.read(args, "config", repo=args.repo)
    try:
        config = json.loads(text)
        sections = [(entry["heading"], list(entry["paths"])) for entry in config.get("sections", [])]
    except (ValueError, KeyError, TypeError) as error:
        raise common.ToolError(f"the config ({where}) could not be read: {error}")
    return config, sections


def triggered(paths, config, sections):
    """[(heading, triggering paths)] in the config's order, "always" sections first."""
    result = [(heading, paths[:]) for heading in config.get("always", [])] if paths else []
    for heading, patterns in sections:
        hits = [path for path in paths if matches_any(path, patterns)]
        if hits:
            result.append((heading, hits))
    return result


def as_text(records):
    lines = []
    for record in records:
        shown = ", ".join(common.shown(path) for path in record["triggered_by"][:SHOWN_PATHS])
        more = len(record["triggered_by"]) - SHOWN_PATHS
        lines.append(f"## {record['section']}")
        lines.append(f"Triggered by: {shown}{f' and {more} more' if more > 0 else ''}")
        lines.append("")
        if not record["found"]:
            lines.append("- [ ] (this heading is not in the review file: check the config)")
        lines.extend(f"- [ ] {item}" for item in record["items"])
        lines.append("")
    return "\n".join(lines) if lines else "No review section is triggered by this change."


def main():
    parser = common.new_parser(__doc__)
    basefile.add_options(parser, "config", "the path-to-section map (JSON)")
    basefile.add_options(parser, "review", "the review file")
    basefile.add_base_option(parser)
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    if not (args.config or args.config_from_base):
        parser.error("give --config FILE or --config-from-base PATH")
    config, sections = load_config(args)
    review, _ = basefile.read(args, "review", repo=args.repo, default_path=config.get("review_file", "REVIEW.md"))
    known = sections_of(review)
    paths = [record["path"] for record in common.read_records(sys.stdin) if "path" in record]
    records = []
    for heading, hits in triggered(paths, config, sections):
        items = known.get(plain(heading))
        records.append({"section": heading, "triggered_by": hits, "items": items or [], "found": items is not None})
    if args.format == "text":
        print(as_text(records))
    else:
        for record in records:
            common.write_record(record)
    return common.OK if all(record["found"] for record in records) else common.NO


if __name__ == "__main__":
    common.main_wrapper(main)
