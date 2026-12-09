#!/usr/bin/env python3
"""append-only-format-migration: bring a pull request made before an append-only file changed format
(one shared changelog became one file per entry) up to the new format. It keeps the default
branch's copy of the old file and turns only the entries the pull request itself added into files
of the new format. A dry run unless you add --apply.

What it does
  In --worktree, a checkout of the pull request's branch (no uncommitted changes):
  1. Finds the merge base of HEAD and --base, and the lines of the old file the pull request added
     since then (git diff -U0 MERGE_BASE HEAD -- FILE).
  2. Reads the pull request's copy of the file and cuts it into entries: a line matching "entry"
     starts one; the lines after it belong to it (continuation lines) until a blank line, the next
     entry or a heading matching "section_heading". Each entry remembers its section.
  3. An entry whose first line the pull request added is the pull request's own: it becomes one
     new file. An older entry the pull request only extended is reported ("edited-existing") and
     left for a person, as is any other added line outside an entry (a new heading, say).
  4. With --apply: writes each new file (never over an existing one), puts the old file back to the
     base branch's copy (or removes it, if the base removed it), and stages both (git add). It never
     commits.
  The config (JSON):
    {"file": "CHANGELOG.md",
     "section_heading": "^## ",
     "entry": "^[-*] ",
     "target_dir": "changelog.d",
     "file_name": "{number}-{index}.md",
     "template": "{text}\n"}
  file_name and template may use {number} (the pull request), {index} (1, 2, ... among its
  entries), {section} (the heading's text) and {slug} (the entry's first words, as a file name);
  template also {text} (the entry without its list mark, continuation lines unindented) and
  {entry} (its lines exactly as they were). One record per entry, then a summary record.

Why
  A project moved its changelog to one file per entry to end the conflicts in that one file. Forty
  open pull requests still added lines to the old file. Merging the default branch into each by
  hand meant keeping both sides of the old file and then moving each new line, with the lines that
  continue it, into a new file: slow, and two entries were lost along the way. The pull request's
  diff says exactly which entries are its own, so the move can be mechanical.

Usage
  append-only-format-migration.py --worktree ../pr-123 --number 123 --config ~/migrate.json          dry run
  append-only-format-migration.py --worktree ../pr-123 --number 123 --config ~/migrate.json --apply
  then: git -C ../pr-123 commit -m "Changelog: one file per entry" && pr-sync.py --worktree ../pr-123 --apply

Options
  --worktree DIR    the pull request's checkout (required).
  --number N        the pull request's number, for {number} (required).
  --config FILE     the config (required).
  --base REF        the default branch with the new format (default: origin/main).

Reads: the config, the worktree's history. Changes (only with --apply): the new entry files and the
old file in the worktree, and git's index. Never commits, never pushes.
Calls: git. No network.
Exit codes: 0 every added line was migrated (or would be); 1 something needs a person (an edited
older entry, an added line outside an entry, a target file that exists); 2 bad command line; 4 git
failed or the config is unreadable.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import basefile, common  # noqa: E402
from lib.textlines import HUNK_HEADER  # noqa: E402

REQUIRED = ("file", "section_heading", "entry", "target_dir", "file_name")


def git(worktree, *args, allowed_codes=(0,)):
    return common.run(["git", "-C", worktree] + list(args), allowed_codes=allowed_codes)


def load_config(path):
    try:
        config = json.loads(basefile.read_trusted_file(path))
        missing = [key for key in REQUIRED if not config.get(key)]
        config["section_re"], config["entry_re"] = re.compile(config["section_heading"]), re.compile(config["entry"])
    except (ValueError, KeyError, TypeError, re.error) as error:
        raise common.ToolError(f"the config could not be read: {error}")
    if missing:
        raise common.ToolError(f"the config lacks: {', '.join(missing)}")
    config.setdefault("template", "{text}\n")
    return config


def added_line_numbers(worktree, merge_base, path):
    """The line numbers (in HEAD's copy) of the lines HEAD added to `path` since the merge base."""
    out = git(worktree, "diff", "--no-color", "--no-ext-diff", "-U0", merge_base, "HEAD", "--", path)
    numbers, number = set(), 0
    for line in out.splitlines():
        if line.startswith("@@"):
            match = HUNK_HEADER.match(line)
            number = int(match.group(1)) if match else 0
        elif line.startswith("+") and not line.startswith("+++"):
            numbers.add(number)
            number += 1
    return numbers


def entries_of(lines, config):
    """Cut a file into entries: {"start": line number, "numbers": [...], "lines": [...], "section"}."""
    entries, current, section = [], None, ""
    for number, line in enumerate(lines, start=1):
        if config["section_re"].match(line):
            current, section = None, line.lstrip("#").strip()
        elif config["entry_re"].match(line):
            current = {"start": number, "numbers": [number], "lines": [line], "section": section}
            entries.append(current)
        elif not line.strip():
            current = None  # a blank line ends an entry's continuation lines
        elif current is not None:
            current["numbers"].append(number)
            current["lines"].append(line)
    return entries


def slug(text, words=6):
    found = re.findall(r"[a-z0-9]+", text.lower())
    return "-".join(found[:words]) or "entry"


def entry_text(entry, config):
    """The entry without its list mark, continuation lines without their indentation."""
    first = config["entry_re"].sub("", entry["lines"][0], count=1).strip()
    return "\n".join([first] + [line.strip() for line in entry["lines"][1:]])


def render(entry, index, number, config):
    text = entry_text(entry, config)
    values = {"number": number, "index": index, "section": entry["section"], "slug": slug(text),
              "text": text, "entry": "\n".join(entry["lines"])}
    try:
        name = config["file_name"].format(**{k: v for k, v in values.items() if k not in ("text", "entry")})
        return os.path.join(config["target_dir"], name).replace("\\", "/"), config["template"].format(**values)
    except (KeyError, IndexError, ValueError) as error:
        raise common.ToolError(f"file_name or template uses an unknown placeholder: {error}")


def plan(worktree, args, config):
    """(entry records, summary record) of what the migration would do."""
    merge_base = git(worktree, "merge-base", args.base, "HEAD").strip()
    added = added_line_numbers(worktree, merge_base, config["file"])
    lines = git(worktree, "show", f"HEAD:{config['file']}", allowed_codes=(0, 128)).splitlines() if added else []
    records, covered, edited = [], set(), []
    for entry in entries_of(lines, config):
        own = [number for number in entry["numbers"] if number in added]
        covered.update(own)
        if entry["start"] in added:
            target, content = render(entry, len(records) + 1, args.number, config)
            exists = os.path.exists(os.path.join(worktree, target))
            records.append({"line": entry["start"], "section": entry["section"], "target": target,
                            "content": content, "action": "exists" if exists else "would-write"})
        elif own:
            edited.append({"line": entry["start"], "added_lines": own})
    summary = {"summary": True, "file": config["file"], "base": args.base, "merge_base": merge_base,
               "entries": len(records), "edited_existing": edited,
               # Added blank lines carry nothing to move; any other added line outside an entry does.
               "outside_entries": sorted(n for n in added - covered if n <= len(lines) and lines[n - 1].strip()),
               "dry_run": not args.apply}
    return records, summary


def apply(worktree, args, config, records):
    """Write the new files, put the old file back to the base's copy, stage both."""
    for record in records:
        if record["action"] != "would-write":
            continue
        full = os.path.join(worktree, record["target"])
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "x", encoding="utf-8", newline="\n") as handle:  # "x": never over a file
            handle.write(record["content"])
        record["action"] = "written"
    # The old file becomes the base's copy (checkout also stages it), or goes, if the base removed it.
    if has_path(worktree, args.base, config["file"]):
        git(worktree, "checkout", args.base, "--", config["file"])
    elif os.path.exists(os.path.join(worktree, config["file"])):
        git(worktree, "rm", "--quiet", "--", config["file"])
    written = [record["target"] for record in records if record["action"] == "written"]
    if written:
        git(worktree, "add", "--", *written)


def has_path(worktree, ref, path):
    return bool(git(worktree, "ls-tree", "--name-only", ref, "--", path).strip())


def as_text(records, summary):
    lines = []
    for record in records:
        verb = {"would-write": "would write", "written": "wrote", "exists": "NOT written, exists:"}[record["action"]]
        lines.append(f"line {record['line']} ({record['section'] or 'no section'}): {verb} {record['target']}")
    lines.append(f"{summary['entries']} entr{'y' if summary['entries'] == 1 else 'ies'} of this pull request in "
                 f"{summary['file']}; the file {'is' if not summary['dry_run'] else 'would be'} put back to "
                 f"{summary['base']}'s copy.")
    for edit in summary["edited_existing"]:
        lines.append(f"needs a person: the older entry at line {edit['line']} got lines {edit['added_lines']}")
    if summary["outside_entries"]:
        lines.append(f"needs a person: added lines outside any entry: {summary['outside_entries']}")
    if summary["dry_run"]:
        lines.append("Dry run: nothing was written. Add --apply.")
    return "\n".join(lines)


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--worktree", required=True, metavar="DIR")
    parser.add_argument("--number", required=True, type=int, metavar="N")
    parser.add_argument("--config", required=True, metavar="FILE")
    parser.add_argument("--base", default="origin/main", metavar="REF")
    common.add_format_option(parser)
    common.add_apply_option(parser, "write the new files, restore the old file, and stage them")
    args = parser.parse_args()
    worktree = os.path.abspath(args.worktree)
    config = load_config(args.config)
    if git(worktree, "status", "--porcelain", "--untracked-files=no").strip():
        raise common.ToolError("the worktree has uncommitted changes; commit or discard them first")
    records, summary = plan(worktree, args, config)
    if args.apply:
        apply(worktree, args, config, records)
    if args.format == "text":
        print(as_text(records, summary))
    else:
        for record in records + [summary]:
            common.write_record(record)
    needs_person = summary["edited_existing"] or summary["outside_entries"] or any(
        record["action"] == "exists" for record in records)
    return common.NO if needs_person else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
