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

  It refuses a file whose format changed on one side, because keeping both sides of it brings the
  old format back. Two signs, each enough:
  - a migration marker: a line you name with --migration-marker (for example the note a project
    leaves in its old changelog: "Entries now live in changes/") is in one side and not the other
    (outside a merge, where the sides cannot be read: anywhere in the file);
  - lines removed: in the middle of a git merge, it compares each side with the merge base (git's
    stages 1, 2 and 3 of the file). An append-only file only grows: a side that removed more than
    --max-removed of the base's lines (default 10) did not append, it rewrote the file.
  A refused file is left as it is, with the tool to use named: append-only-format-migration (or the
  flow that wraps it) moves a pull request's own entries into the new format.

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
  keep-both-sides.py CHANGELOG.md --migration-marker "Entries now live in changes/" --apply

Options
  --allow PATTERN           one more file-name pattern that counts as append-only (repeat).
  --theirs-first            put their side's lines first.
  --migration-marker TEXT   a line (or part of one) that says the file's format was migrated (repeat).
  --max-removed N           how many of the merge base's lines one side may remove (default 10; a
                            reworded entry removes one).

Reads: the files you name; during a merge, their three stages (git show :1:FILE, :2:, :3:).
Changes (only with --apply): those files, in place. Never stages them: run git add afterwards.
Calls: git (read-only, only to read the stages). No network.
Exit codes: 0 resolved (or would be), or no conflict found; 1 a file was refused (not append-only by
name, or its format changed on one side); 2 bad command line; 4 a file is unreadable or its markers
are unbalanced (nothing written).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402
from lib.appendonly import is_allowed  # noqa: E402  (shared with pr-sync: one rule, one place)

LIST_ITEM_STARTS = ("- ", "* ", "+ ")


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


MIGRATION_TOOL = ("use append-only-format-migration (or a flow that runs it) to move the pull "
                  "request's own entries into the new format")


def stage_lines(path, stage):
    """The lines of one stage of a conflicted file (1 base, 2 ours, 3 theirs), or None outside a merge."""
    folder, name = os.path.split(os.path.abspath(path))
    try:
        text = common.run(["git", "-C", folder, "show", f":{stage}:./{name}"])
    except common.ToolError:
        return None
    return text.splitlines()


def removed_from_base(base, side):
    """How many of the base's lines (counted with repeats, blank lines ignored) a side no longer has."""
    left = {}
    for line in side:
        left[line] = left.get(line, 0) + 1
    removed = 0
    for line in base:
        if not line.strip():
            continue
        if left.get(line, 0) > 0:
            left[line] -= 1
        else:
            removed += 1
    return removed


def format_change(path, text, markers, max_removed):
    """Why the file's format changed on one side (a refusal reason), or None."""
    base, ours, theirs = (stage_lines(path, stage) for stage in (1, 2, 3))
    for marker in markers:
        if ours is not None and theirs is not None:
            # In a merge: the marker on one side only is the migration; on both, it happened long ago.
            sides = [name for name, lines in (("our side", ours), ("their side", theirs))
                     if any(marker in line for line in lines)]
            found = len(sides) == 1
            where = sides[0] if found else ""
        else:
            found, where = marker in text, "the file"
        if found:
            return (f"{where} holds the migration marker '{marker}' and the other does not: its format "
                    f"was migrated; {MIGRATION_TOOL}")
    if base is None:
        return None   # not in the middle of a merge: only the markers can tell
    for side, lines in (("their side", theirs), ("our side", ours)):
        removed = removed_from_base(base, lines or [])
        if lines is not None and removed > max_removed:
            return (f"{side} removed {removed} of the merge base's lines (more than {max_removed}): it was "
                    f"rewritten, not appended to (a format change?); keeping both sides would bring the "
                    f"old lines back; {MIGRATION_TOOL}")
    return None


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
    parser.add_argument("--migration-marker", action="append", default=[], metavar="TEXT")
    parser.add_argument("--max-removed", type=int, default=10, metavar="N")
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
            resolved = resolve(text, args.theirs_first)
        except common.ToolError as error:
            raise common.ToolError(f"{path}: {error}; nothing was written")
        reason = format_change(path, text, args.migration_marker, args.max_removed) if resolved[1]["hunks"] else None
        if reason:
            print(f"{path}: refused, {reason}")
            refused.append(path)
            continue
        results.append((path,) + resolved)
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
