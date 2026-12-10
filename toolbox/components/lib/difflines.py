"""difflines: the changed lines of a unified diff, per file, for the pieces that compare or judge them.

carry-over compares a pull request's own change before and after a sync; risk-tier looks for
content rules in what a change adds or removes; outcome-log reads which old lines a fix touched.
They read diffs the same way, from here.

- changed_lines(text): {path: [("-" or "+", line), ...]}, the removed and added lines in order,
  without context lines, line numbers or headers ("meta" entries for mode and binary changes).
- old_ranges(text): {path: [(start, count), ...]}, the line ranges of the old side that a diff
  removes or changes (from its -U0 hunk headers): the lines a later fix touched.
"""
import re

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")


def file_of(header):
    """The path a "diff --git a/x b/x" line names (its b side; renames are turned off by callers)."""
    return header.split(" b/", 1)[1] if " b/" in header else header


def changed_lines(diff_text):
    files, current = {}, None
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            current = file_of(line)
            files.setdefault(current, [])
        elif current is None or line.startswith(("--- ", "+++ ", "@@", "index ")):
            continue
        elif line.startswith(("+", "-")):
            files[current].append((line[0], line[1:].rstrip("\r")))
        elif line.startswith(("new file mode", "deleted file mode", "old mode", "new mode", "Binary files")):
            files[current].append(("meta", line))
    return files


def old_ranges(diff_text):
    ranges, current = {}, None
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            current = file_of(line)
        elif current is not None and line.startswith("@@"):
            match = HUNK.match(line)
            if match:
                start, count = int(match.group(1)), int(match.group(2) or "1")
                if count:   # a pure addition changes no old line
                    ranges.setdefault(current, []).append((start, count))
    return ranges
