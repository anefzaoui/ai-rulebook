"""linequeue: the merge line's queue file and its log of words, for the merge-line flow's commands.

The queue is a plain text file a person edits while the line runs: one pull request per line, read
top-down at every step. A line is "123", "#123" or "123 <sha>" (a pinned head), each optionally
followed by the word "urgent" (the urgent lane); blank lines and lines starting with "# " are kept
as they are. Every change here writes a new file next to the
queue and renames it over the old one, so a reader never sees half a file.

- entries(path): [(number, sha or None)] in order; urgent(path): the numbers marked "urgent".
- add, remove, move, pin: the commands' edits (each returns a short sentence for the person).
- WordsLog: the line's log for people and monitors, one "HH:MM text" line per event, with fixed
  words a monitor can grep for: start, exit, MERGED, FAIL, CONFLICT, stopped, refused, RED,
  not merged, idle.
"""
import datetime
import os
import re

from lib import common

ENTRY = re.compile(r"^#?(\d+)(?:\s+([0-9a-f]{40}))?(\s+urgent)?\s*$")


def read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as handle:
        return handle.read().splitlines()


def parse(line):
    """(number, sha or None) for an entry line, None for a blank line or a comment."""
    match = ENTRY.match(line.strip())
    return (int(match.group(1)), match.group(2)) if match else None


def entries(path):
    found = []
    for number, line in enumerate(read_lines(path), start=1):
        if not line.strip() or line.strip().startswith("# ") or line.strip() == "#":
            continue
        entry = parse(line)
        if entry is None:
            raise common.ToolError(f"{path} line {number}: expected '<number>' or '<number> <sha>'")
        found.append(entry)
    return found


def urgent(path):
    """The numbers whose queue line ends with the word "urgent"."""
    return {int(match.group(1)) for match in (ENTRY.match(line.strip()) for line in read_lines(path))
            if match and match.group(3)}


def write_lines(path, lines):
    """Write the whole file at once: a temporary file beside it, then a rename over it."""
    temporary = f"{path}.{os.getpid()}.tmp"
    with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("".join(line + "\n" for line in lines))
    os.replace(temporary, path)


def index_of(lines, number):
    for index, line in enumerate(lines):
        entry = parse(line)
        if entry and entry[0] == number:
            return index
    return None


def add(path, number, sha=None, top=False, after=None, urgent_flag=False):
    lines = read_lines(path)
    if index_of(lines, number) is not None:
        return f"#{number} is already queued"
    text = (f"{number} {sha}" if sha else str(number)) + (" urgent" if urgent_flag else "")
    if top:
        position = next((i for i, line in enumerate(lines) if parse(line)), len(lines))
    elif after is not None:
        found = index_of(lines, after)
        if found is None:
            raise common.ToolError(f"#{after} is not in the queue")
        position = found + 1
    else:
        position = len(lines)
    lines.insert(position, text)
    write_lines(path, lines)
    return f"#{number} queued at position {sum(1 for line in lines[:position + 1] if parse(line))}"


def remove(path, number):
    """Remove the first line of this pull request. Returns whether it was there."""
    lines = read_lines(path)
    found = index_of(lines, number)
    if found is None:
        return False
    del lines[found]
    write_lines(path, lines)
    return True


def pin(path, number, sha):
    """Pin an entry to a head (after its stamp was renewed for that head); keeps its "urgent" word."""
    lines = read_lines(path)
    found = index_of(lines, number)
    if found is None:
        raise common.ToolError(f"#{number} is not in the queue")
    lines[found] = f"{number} {sha}" + (" urgent" if lines[found].rstrip().endswith(" urgent") else "")
    write_lines(path, lines)
    return f"#{number} pinned to {sha[:12]}"


def move(path, number, position):
    """Move an entry to a 1-based position among the entries (1 = the top)."""
    lines = read_lines(path)
    found = index_of(lines, number)
    if found is None:
        raise common.ToolError(f"#{number} is not in the queue")
    line = lines.pop(found)
    entry_indexes = [i for i, text in enumerate(lines) if parse(text)]
    target = entry_indexes[position - 1] if 0 < position <= len(entry_indexes) else len(lines)
    lines.insert(target, line)
    write_lines(path, lines)
    return f"#{number} moved to position {min(max(position, 1), len(entry_indexes) + 1)}"


# Each event's sentence in the words log. The capitalised words are what monitors grep for.
WORDS = {
    "started": "line start ({queue})",
    "taken": "#{number}: start",
    "stack-wait": "#{number} waits: stacked on #{below}, which is not merged yet",
    "refused": "#{number} refused: {reason}",
    "conflict": "#{number}: CODE CONFLICT ({files}), left for a human",
    "red": "#{number} RED: the merged-tree check failed at {location}: {error}",
    "check-green": "#{number}: merged-tree check green",
    "synced": "#{number}: main merged in, pushed {new_head:.12}",
    "merged": "#{number} MERGED at {head:.12}, stamped",
    "not-merged": "#{number} not merged: {reason}",
    "ci-fail": "#{number} CI FAIL at {head:.12}, not merged",
    "superseded": "#{number} superseded: head moved {old:.12} -> {new:.12} (CI {verdict} at the old head: not a failure)",
    "ci-wait-again": "#{number}: CI wait timed out after {minutes} min at {head:.12}, looking once more",
    "round": "#{number}: main moved, round {round}",
    "held-exit": "line held (hold file): exit, lock freed; start it again once the hold is gone",
    "stopped": "line stopped (stop file)",
    "idle-exit": "line idle {minutes} min, stopped",
    "exit": "line exit",
    "lock-busy": "line exit: another merge line holds the lock (refused)",
    "carried-over": "#{number}: verification CARRIED OVER from {old:.12} to {new:.12} ({reason})",
    "recheck-needed": "#{number}: RE-CHECK NEEDED, not merged until the stamp is renewed for {new:.12} ({reason})",
    "main-red": "main RED ({workflows}), waiting: no sync or merge until it is green",
    "main-green": "main green again, the line goes on",
    "main-red-infra": "main red from infrastructure only ({workflows}), not waiting",
    "urgent": "#{number} URGENT: relaxed {relaxed}",
    "risk": "#{number} risk {tier}: {reasons}",
}


class WordsLog:
    """An EventLog (lib/flow.py) that also appends one "HH:MM sentence" line per event to a file."""

    def __init__(self, events, path):
        self.events, self.path = events, path

    def event(self, name, **fields):
        record = self.events.event(name, **fields)
        if self.path and name in WORDS:
            try:
                text = WORDS[name].format(**{key: ("" if value is None else value) for key, value in fields.items()})
            except (KeyError, ValueError):
                text = f"{name} {fields}"
            stamp = datetime.datetime.now().strftime("%H:%M")
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(f"{stamp} {text}\n")
        return record
