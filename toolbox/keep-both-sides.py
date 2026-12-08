#!/usr/bin/env python3
"""keep-both-sides: resolve git conflicts in append-only files (changelogs, roadmaps) by keeping
both sides' lines. Refuses every other file. A dry run unless you add --apply.

What it does
  In each conflict hunk of the given files (the <<<<<<< ... ======= ... >>>>>>> blocks git leaves),
  it keeps our side's lines, then their side's lines (or theirs first, with --theirs-first), and
  removes the markers. Two kinds of repeats are dropped:
  - a line that both sides added (it appears once);
  - a list item ("- ...", "* ...", "+ ...") that already appears outside the conflicts, for example
    an entry the base already moved to another section.
  Headings and blank lines are only deduplicated inside the hunk, never against the rest of the
  file: "### Fixed" appears under many releases on purpose.
  Lines outside the conflicts are never changed. A diff3 base section (||||||| ...) is dropped.

Why
  When two branches each add a line at the top of a changelog, git calls it a conflict, though the
  right answer is obvious: keep both. Doing it by hand, over and over, is where entries get lost or
  doubled; doing it by a quick regex once dropped every hunk whose marker label differed from the one
  the regex expected. And the same "keep both" applied to a code file would silently produce broken
  code, so this piece refuses any file that is not append-only by name.

Which files
  By default, files whose name (case ignored) starts with CHANGELOG, CHANGES, HISTORY, NEWS or
  ROADMAP. Add your own with --allow PATTERN (matched against the file name, * and ? as usual), for
  example --allow "AUTHORS*" --allow "*.list.md".

Usage
  keep-both-sides.py CHANGELOG.md ROADMAP.md               dry run: what it would keep
  keep-both-sides.py CHANGELOG.md --apply                  write the resolved file
  keep-both-sides.py docs/credits.md --allow "credits.md" --apply

Reads: the files you name. Changes (only with --apply): those files, in place. Never runs git: stage
the files yourself afterwards (git add).
Calls: nothing. No network.
Exit codes: 0 resolved (or would be), or no conflict found; 1 a file was refused (not append-only by
name); 2 bad command line; 4 a file is unreadable or its markers are unbalanced (nothing written).
"""
import fnmatch
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

DEFAULT_ALLOWED = ["changelog*", "changes*", "history*", "news*", "roadmap*"]
LIST_ITEM_STARTS = ("- ", "* ", "+ ")


def is_allowed(path, extra_patterns):
    name = os.path.basename(path).lower()
    return any(fnmatch.fnmatch(name, pattern.lower()) for pattern in DEFAULT_ALLOWED + extra_patterns)


def is_marker(line, char):
    """Whether `line` is one of git's conflict markers made of `char`: exactly seven of them, alone
    or followed by a space and a label ("<<<<<<< HEAD"). A Markdown heading's underline
    ("==========") or a longer run of the same character is text, not a marker."""
    text = line.rstrip("\r\n")
    return text == char * 7 or text.startswith(char * 7 + " ")


def split_hunks(lines):
    """The file as a list of parts: ("text", line) or ("hunk", ours, theirs).

    Raises ToolError when a hunk is not closed, so a half-understood file is never written.
    """
    parts, state, ours, theirs = [], None, [], []
    for line in lines:
        if is_marker(line, "<"):
            if state is not None:
                raise common.ToolError("a conflict starts inside another one")
            state, ours, theirs = "ours", [], []
        elif is_marker(line, "|") and state == "ours":
            state = "base"                       # diff3 style: the common ancestor, dropped
        elif line.rstrip("\r\n") == "=======" and state in ("ours", "base"):
            state = "theirs"
        elif is_marker(line, ">") and state == "theirs":
            parts.append(("hunk", ours, theirs))
            state = None
        elif state == "ours":
            ours.append(line)
        elif state == "theirs":
            theirs.append(line)
        elif state is None:
            parts.append(("text", line))
    if state is not None:
        raise common.ToolError("a conflict is not closed (no >>>>>>> line)")
    return parts


def merge_hunk(first, second, outside):
    """Both sides' lines, first then second, without repeats. Returns (lines, dropped count)."""
    kept, seen, dropped = [], set(), 0
    for line in first + second:
        key = line.rstrip("\r\n")
        repeated_here = key.strip() and key in seen
        is_list_item = key.lstrip().startswith(LIST_ITEM_STARTS)
        if repeated_here or (is_list_item and key in outside):
            dropped += 1
            continue
        seen.add(key)
        kept.append(line)
    return kept, dropped


def resolve(text, theirs_first=False):
    """The resolved text and a summary {hunks, ours, theirs, dropped}."""
    parts = split_hunks(text.splitlines(keepends=True))
    outside = {part[1].rstrip("\r\n") for part in parts if part[0] == "text"}
    out, summary = [], {"hunks": 0, "ours": 0, "theirs": 0, "dropped": 0}
    for part in parts:
        if part[0] == "text":
            out.append(part[1])
            continue
        _, ours, theirs = part
        first, second = (theirs, ours) if theirs_first else (ours, theirs)
        kept, dropped = merge_hunk(first, second, outside)
        out += kept
        summary["hunks"] += 1
        summary["ours"] += len(ours)
        summary["theirs"] += len(theirs)
        summary["dropped"] += dropped
    return "".join(out), summary


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("files", nargs="+")
    parser.add_argument("--allow", action="append", default=[], metavar="PATTERN")
    parser.add_argument("--theirs-first", action="store_true", help="put their side's lines first")
    common.add_apply_option(parser, "write the resolved files")
    args = parser.parse_args()
    refused = [path for path in args.files if not is_allowed(path, args.allow)]
    for path in refused:
        print(f"{path}: refused, not an append-only file by name (see --allow)")
    # Resolve every file first and write only afterwards: if one file's markers are unbalanced,
    # the run stops before anything is written.
    results = []
    for path in [p for p in args.files if p not in refused]:
        # newline="" keeps the file's own line endings (LF or CRLF) exactly as they were.
        with open(path, encoding="utf-8", newline="") as handle:
            text = handle.read()
        try:
            results.append((path,) + resolve(text, args.theirs_first))
        except common.ToolError as error:
            raise common.ToolError(f"{path}: {error}; nothing was written")
    for path, resolved, summary in results:
        if not summary["hunks"]:
            print(f"{path}: no conflict found, left as it is")
            continue
        verb = "resolved" if args.apply else "would resolve"
        print(f"{path}: {verb} {summary['hunks']} hunk(s), keeping {summary['ours']} line(s) of ours and "
              f"{summary['theirs']} of theirs, {summary['dropped']} repeat(s) dropped")
        if args.apply:
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(resolved)
    return common.NO if refused else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
