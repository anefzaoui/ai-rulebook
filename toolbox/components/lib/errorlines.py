"""errorlines: the error lines of a log (a CI job's, a local check's), each with where it points.

Shared by ci-log-errors (CI logs) and the merge-line flow's merged-tree check (a local build's
output), so both find errors, and their locations, the same way.

- error_lines(text, patterns, limit): the lines matching any pattern, each as
  {"line": N, "text": "...", "location": "path:line:col" or None, "context": [...]}.
  "context" holds the lines right under the error that belong to it: a compiler's "--> path:line:col"
  arrow, its "|" code excerpt and its "= note:"/"= help:" lines (at most CONTEXT_LINES, each cut to
  CONTEXT_WIDTH characters). Without them an "error[E0308]: mismatched types" says what but not
  where, and the whole log had to be fetched again to find the file.
  When every line found is only a generic "Process completed with exit code 1" (no known error
  shape matched), each such entry also gets "before": the last few meaningful lines the failing
  step printed above it (at most BEFORE_LINES), skipping group markers, timestamps-only lines,
  "[command]" echoes, git configuration noise, post-job cleanup and stack frames ("at ...(...)").
  A check that prints its own plain message ("po/ru.po: 9 entries differ from ru.tsv", then a
  hint) and exits 1 was shown as "exit code 1" alone, and the reader had to open the whole log for
  two lines.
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

# An error line that says only that something failed, not what: the step's own output says what.
GENERIC = re.compile(r"Process completed with exit code [1-9]|exited with code [1-9]")
BEFORE_LINES = 6
BEFORE_WIDTH = 240
STEP_HEADER = "##[group]Run "   # GitHub's header of a "run:" step; its own output starts after it
TIMESTAMP_ONLY = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z\s*$")
NOISE = re.compile(r"^(##\[|\[command\]|Post job cleanup\.|Cleaning up orphan processes|shell: |env:$)"
                   r"|\bgit config\b|safe\.directory|Temporarily overriding HOME=")
# A stack trace's frames ("\tat java.base/...(File.java:12)", "    at run (x.js:3:9)", "... 12 more"):
# a dozen of them filled the whole window, and the message above them (sdkmanager's "Premature
# EOF") was lost, so a cut-off download was read as a real failure.
STACK_FRAME = re.compile(r"^\s+at \S+.*\)$|^\s+\.\.\. \d+ more$")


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


def meaningful(line):
    """Whether a log line says something of its own (not a marker, an echo, runner noise or a stack
    frame)."""
    return (bool(line.strip()) and not TIMESTAMP_ONLY.match(line) and not NOISE.search(line.strip())
            and not STACK_FRAME.match(line))


def lines_before(lines, index):
    """The last BEFORE_LINES meaningful lines above lines[index], within the step that printed it:
    the walk stops at that step's "##[group]Run ..." header (and its folded command and env) or at
    an earlier error annotation."""
    kept, position = [], index - 1
    while position >= 0 and len(kept) < BEFORE_LINES:
        line = lines[position]
        if line.startswith("##[error]"):
            break
        if line.startswith("##[endgroup]"):
            opener = next((lines[n] for n in range(position - 1, -1, -1) if lines[n].startswith("##[group]")), "")
            if opener.startswith(STEP_HEADER):
                break   # above this: the step's header, not its output
        if meaningful(line):
            kept.append(line[:BEFORE_WIDTH])
        position -= 1
    return kept[::-1]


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
    if found and all(GENERIC.search(entry["text"]) for entry in found):
        # Nothing but "exit code 1": the cause is what the step printed just above it.
        for entry in found:
            entry["before"] = lines_before(lines, entry["line"] - 1)
    return found



def first_location(entries):
    """(location, text) of the first entry that has a location, else of the first entry, else None."""
    for entry in entries:
        if entry.get("location"):
            return entry["location"], entry["text"]
    return (None, entries[0]["text"]) if entries else None
