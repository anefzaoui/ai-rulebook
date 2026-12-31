"""chunks: cut a text file into pieces that each fit in one model request (for --map).

split() returns the chunks in order, each a dict: index (from 1), id ("chunk-0003"), first_line and
last_line (1-based, the overlap included), overlap (how many of its first lines repeat the chunk
before), bytes, sha256 (of its text) and cut (None, or why it is cut mid-record or mid-line), plus
its text.

- Cuts fall at line ends: up to --chunk-bytes of whole lines per chunk (UTF-8 bytes).
- With --split-at REGEX, cuts fall only before a line that matches REGEX at its start: where a
  record begins (a "## " heading, a JSON line's {"type":, a log line's date). Records are packed
  whole into chunks. A record bigger than one chunk is cut at its line ends ("cut": "record").
- A single line bigger than one chunk (a one-line JSON file) is cut by bytes, never inside a
  character ("cut": "line"); its pieces share their line number.
- --overlap-lines N: each chunk after the first starts with the last N lines before it, so a
  record cut in two is seen whole at least once. A chunk that starts inside a line gets none,
  and the overlap never takes more than a quarter of --chunk-bytes.
"""
import hashlib
import re

from safety import Usage


def read_input(path):
    """The --map file as text, its line ends kept. Refused: a file that can't be read, or a binary one."""
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as error:
        raise Usage(f"--map {path} could not be read ({error.strerror})")
    if b"\0" in data:
        raise Usage(f"--map {path} is not a text file (it holds a NUL byte)")
    return data.decode("utf-8", errors="replace")


def size(text):
    return len(text.encode("utf-8"))


def pieces_of_line(text, limit):
    """A line over `limit` bytes as pieces of at most `limit` bytes, cut between characters."""
    data, pieces = text.encode("utf-8"), []
    while data:
        end = min(limit, len(data))
        while end < len(data) and (data[end] & 0xC0) == 0x80:  # a UTF-8 continuation byte: step back
            end -= 1
        pieces.append(data[:end].decode("utf-8"))
        data = data[end:]
    return pieces


def units_of(lines, limit, split_at):
    """The file as units that are never cut: (first line, last line, text, cut). A unit is a line,
    or with split_at a whole record; a unit over `limit` comes back cut into smaller ones."""
    records, start = [], 0
    if split_at is None:
        records = [(n, n + 1) for n in range(len(lines))]
    else:
        for number in range(1, len(lines) + 1):
            if number == len(lines) or split_at.match(lines[number]):
                records.append((start, number))
                start = number
    units = []
    for first, end in records:
        text = "".join(lines[first:end])
        if size(text) <= limit:
            units.append((first + 1, end, text, None))
            continue
        for number in range(first, end):  # a record too big for one chunk: its lines, one by one
            line = lines[number]
            why = "record" if end - first > 1 else "line"
            if size(line) <= limit:
                units.append((number + 1, number + 1, line, why))
            else:
                units.extend((number + 1, number + 1, piece, "line") for piece in pieces_of_line(line, limit))
    return units


def split(text, chunk_bytes, split_at=None, overlap_lines=0):
    """The chunks of `text` (see the module's docstring). split_at: a compiled regex, or None."""
    if chunk_bytes < 1 or overlap_lines < 0:
        raise Usage("--chunk-bytes must be positive and --overlap-lines not negative")
    lines = text.splitlines(keepends=True)
    groups, current, used = [], [], 0
    for unit in units_of(lines, chunk_bytes, split_at):
        if current and used + size(unit[2]) > chunk_bytes:
            groups.append(current)
            current, used = [], 0
        current.append(unit)
        used += size(unit[2])
    if current:
        groups.append(current)
    found, previous_end = [], 0
    for index, group in enumerate(groups, start=1):
        first, last = group[0][0], group[-1][1]
        body = "".join(unit[2] for unit in group)
        # The overlap: whole lines just before this chunk, only when the chunk starts at a line's start.
        starts_clean = previous_end < first
        overlap = min(overlap_lines, first - 1) if index > 1 and starts_clean else 0
        while overlap and size("".join(lines[first - 1 - overlap:first - 1])) > chunk_bytes // 4:
            overlap -= 1  # the overlap is context, never more than a quarter of a chunk (a huge line)
        chunk_text = "".join(lines[first - 1 - overlap:first - 1]) + body
        cuts = sorted({unit[3] for unit in group if unit[3]})
        found.append({"index": index, "id": f"chunk-{index:04d}", "first_line": first - overlap, "last_line": last,
                      "overlap": overlap, "bytes": size(chunk_text),
                      "sha256": hashlib.sha256(chunk_text.encode("utf-8")).hexdigest(),
                      "cut": ", ".join(cuts) or None, "text": chunk_text})
        previous_end = last
    return found


def compile_split_at(pattern):
    """--split-at as a regex, or Usage saying why not."""
    try:
        return re.compile(pattern)
    except re.error as error:
        raise Usage(f"--split-at is not a valid regular expression: {error}")
