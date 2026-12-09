"""errorlines: the error lines of a log (a CI job's, a local check's), each with where it points.

Shared by ci-log-errors (CI logs) and the merge-line flow's merged-tree check (a local build's
output), so both find errors, and their locations, the same way.

- error_lines(text, patterns, limit): the lines matching any pattern, each as
  {"line": N, "text": "...", "location": "path:line:col" or None, "context": [...]}.
  "context" holds the lines right under the error that belong to it: a compiler's "--> path:line:col"
  arrow, its "|" code excerpt and its "= note:"/"= help:" lines (at most CONTEXT_LINES, each cut to
  CONTEXT_WIDTH characters). Without them an "error[E0308]: mismatched types" says what but not
  where, and the whole log had to be fetched again to find the file.
- first_location(entries): the first location found, for a one-line report.
"""
import re

ERROR_PATTERNS = [
    r"##\[error\]",                    # GitHub's own error annotation
    r"\berror(\[E\d+\])?:",            # compilers: "error:", "error[E0308]:"
    r"\bpanicked at\b",                # Rust
    r"\bFAILED\b|\bFAIL\b",            # test runners
    r"^\s*(left|right):",              # Rust assertion details
    r"Traceback \(most recent call last\)|^\w*Error: ",  # Python
    r"^\s*Error( Trace)?:|\w+_test\.go:\d+:",  # Go tests and their assertion libraries
    r"\bAssertionError\b|\bassert(ion)? failed\b",
    r"npm ERR!|\bERR!",
    r"\bfatal:",                       # git
    r"exited with code [1-9]|Process completed with exit code [1-9]",
]

COLOUR_CODE = re.compile(r"\x1b\[[0-9;]*m")
TIMESTAMP_PREFIX = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ")

# Lines that belong to the error above them: rustc/clang-style arrows and code excerpts, notes.
ARROW = re.compile(r"^\s*-->\s*(\S+:\d+(?::\d+)?)")
CONTEXT = re.compile(r"^\s*(-->|::: |\d*\s*\||= (note|help|warning):)")
# A location inside the error line itself: "src/a.c:12:5: error: ...", "panicked at src/x.rs:3:9",
# Python's 'File "x.py", line 12'.
INLINE_LOCATION = re.compile(r"(?:^|\s|at )((?:[\w.-]+[/\\])*[\w.-]+\.\w+:\d+(?::\d+)?)")
PYTHON_LOCATION = re.compile(r'File "([^"]+)", line (\d+)')
CONTEXT_LINES = 6
CONTEXT_WIDTH = 160
TEXT_WIDTH = 400


def clean(line):
    """A log line without colour codes, GitHub's timestamp prefix and trailing blanks."""
    return TIMESTAMP_PREFIX.sub("", COLOUR_CODE.sub("", line)).rstrip()


def compile_patterns(extra=()):
    return [re.compile(text) for text in ERROR_PATTERNS + list(extra)]


def location_in(text):
    match = PYTHON_LOCATION.search(text)
    if match:
        return f"{match.group(1)}:{match.group(2)}"
    match = INLINE_LOCATION.search(text)
    return match.group(1) if match else None


def error_lines(log_text, patterns, limit):
    """At most `limit` error entries of `log_text`, first ones first, with their context lines."""
    lines = [clean(raw) for raw in log_text.splitlines()]
    found, index = [], 0
    while index < len(lines) and len(found) < limit:
        line = lines[index]
        index += 1
        if not any(pattern.search(line) for pattern in patterns):
            continue
        entry = {"line": index, "text": line[:TEXT_WIDTH], "location": None, "context": []}
        # The lines right under it that belong to it (an arrow, a code excerpt, a note).
        while index < len(lines) and CONTEXT.match(lines[index]):
            arrow = ARROW.match(lines[index])
            if arrow and entry["location"] is None:
                entry["location"] = arrow.group(1)
            if len(entry["context"]) < CONTEXT_LINES:
                entry["context"].append(lines[index][:CONTEXT_WIDTH])
            index += 1
        if entry["location"] is None:
            entry["location"] = location_in(line)
        found.append(entry)
    return found


def first_location(entries):
    """(location, text) of the first entry that has a location, else of the first entry, else None."""
    for entry in entries:
        if entry.get("location"):
            return entry["location"], entry["text"]
    return (None, entries[0]["text"]) if entries else None
