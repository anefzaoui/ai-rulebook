#!/usr/bin/env python3
"""field-parity: check that translations keep the base file's fields (links, dates, images,
shortcodes), the same and in the same order, and hold no banned character.

What it does
  Reads a base file and one or more translations of it (any text: HTML, PHP arrays, Markdown,
  JSON) and, for each field of the --config file, collects every match of the field's regex in
  each file, in order. A field's value is the regex's first group if it has one, else the whole
  match. Then, for each translation and field:
    missing  a value of the base is not in the translation (as often as in the base);
    extra    the translation holds a value the base does not;
    order    the same values, in another order (one record, at the first place they part);
    ok       the same values in the same order.
  --same-count-of REGEX (can repeat): the translation must match REGEX as often as the base
  (paragraphs, headings, list items); fewer is "missing", more is "extra".
  --banned CHARS: each of these characters is reported wherever it appears, in the base too
  (an em dash the style forbids); the record names the character (U+2014 EM DASH), never prints it.
  Records, one per finding, and one "ok" per file and field that agrees:
    {"file": "about.fr.html", "field": "slugs", "verdict": "missing", "base": "/team/",
     "seen": null, "base_at": "14:12", "seen_at": null}
  base and seen are the values (null where one side has none; for "ok" and a count, the number
  of matches on each side); base_at and seen_at are LINE:COLUMN, 1-based.

Why
  Translation briefs for a multilingual site repeated the same checks by hand in their "done
  when": identical slugs, dates, images and URL sets in the same order, the same shortcodes, no
  banned characters. Dash scans of themes and articles were run again and again. Translations into
  Arabic and French had to keep markup and links identical while every word around them changed.
  A reviewer reading two languages side by side misses a link that moved; a regex does not.

Usage
  field-parity.py about.en.html about.fr.html about.ar.html --config fields.json
  field-parity.py en/post.md fr/post.md --config fields.json --banned $'\\u2014' --format text
  field-parity.py lang/en.php lang/fr.php --config fields.json --same-count-of '=>'

The config file: a JSON object of field names and regexes, for example
  {"slugs": "href=\\"(/[^\\"]*)\\"", "dates": "\\\\d{4}-\\\\d{2}-\\\\d{2}",
   "images": "src=\\"([^\\"]+\\\\.(?:webp|jpg|png))\\"", "shortcodes": "\\\\[[a-z_]+[^\\\\]]*\\\\]"}

Options
  BASE TRANSLATION ...   the base file first, then each translation.
  --config FILE          the fields (JSON, above).
  --banned CHARS         characters that may appear in no file (each character of CHARS).
  --same-count-of REGEX  must match as often in each translation as in the base (can repeat).
  --format jsonl|text    jsonl (default): the records; text: a line per difference, then a summary.
  At least one of --config, --banned and --same-count-of is needed.

Reads: the files and the config. Changes nothing. Calls: nothing. No network.
Exit codes: 0 every field equal and no banned character, 1 any difference, 2 bad command line (a
bad regex on it), 4 a file or the config could not be read (not UTF-8, not a JSON object of
regexes, a bad regex in it).
"""
import bisect
import collections
import json
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

Match = collections.namedtuple("Match", "value at")   # at: "LINE:COLUMN"


def read_text(path):
    try:
        with open(path, encoding="utf-8-sig") as handle:   # a byte-order mark is not part of the text
            return handle.read()
    except UnicodeDecodeError:
        raise common.ToolError(f"{path} is not UTF-8 text")
    except OSError as error:
        raise common.ToolError(f"{path} could not be read: {error.strerror or error}")


def read_config(path):
    """{field name: compiled regex}, in the file's order."""
    try:
        fields = json.loads(read_text(path))
    except ValueError as error:
        raise common.ToolError(f"{path} is not JSON: {error}")
    if not isinstance(fields, dict) or not fields or not all(isinstance(v, str) for v in fields.values()):
        raise common.ToolError(f"{path} must be a JSON object of field names and regexes (strings)")
    compiled = {}
    for name, regex in fields.items():
        try:
            compiled[name] = re.compile(regex)
        except re.error as error:
            raise common.ToolError(f"{path}: field '{name}' is not a valid regex: {error}")
    return compiled


class Positions:
    """Turns an offset in a text into LINE:COLUMN (1-based)."""

    def __init__(self, text):
        self.starts = [0] + [index + 1 for index, char in enumerate(text) if char == "\n"]

    def at(self, offset):
        line = bisect.bisect_right(self.starts, offset)
        return f"{line}:{offset - self.starts[line - 1] + 1}"


def matches(pattern, text, positions):
    """Every match of a field, in order: its value (first group, else the whole match) and place."""
    found = []
    for match in pattern.finditer(text):
        group = 1 if pattern.groups and match.group(1) is not None else 0
        found.append(Match(match.group(group), positions.at(match.start(group))))
    return found


def finding(path, field, verdict, base=None, seen=None):
    """One record; `base` and `seen` are Match tuples, numbers, or None."""
    def value(side):
        return side.value if isinstance(side, Match) else side

    def place(side):
        return side.at if isinstance(side, Match) else None
    return {"file": path, "field": field, "verdict": verdict, "base": value(base), "seen": value(seen),
            "base_at": place(base), "seen_at": place(seen)}


def compare(path, field, base, seen):
    """The records for one field of one translation (lists of Match, in file order)."""
    # Pair the k-th occurrence of a value in the base with its k-th occurrence in the translation.
    # What is left over on either side is missing or extra; the pairs are then checked for order.
    left = collections.defaultdict(collections.deque)
    for index, item in enumerate(seen):
        left[item.value].append(index)
    paired_seen, kept_base, records = set(), [], []
    for item in base:
        if left[item.value]:
            paired_seen.add(left[item.value].popleft())
            kept_base.append(item)
        else:
            records.append(finding(path, field, "missing", base=item))
    kept_seen = [item for index, item in enumerate(seen) if index in paired_seen]
    records += [finding(path, field, "extra", seen=item) for index, item in enumerate(seen)
                if index not in paired_seen]
    # The values both sides hold, each side in its own order: the first place they part is "order".
    for mine, theirs in zip(kept_base, kept_seen):
        if mine.value != theirs.value:
            records.append(finding(path, field, "order", base=mine, seen=theirs))
            break
    if not records:
        records.append(finding(path, field, "ok", base=len(base), seen=len(seen)))
    return records


def banned_in(path, text, positions, chars):
    """One record per banned character in a file, or one "ok"."""
    records = []
    for offset, char in enumerate(text):
        if char in chars:
            name = f"U+{ord(char):04X} {unicodedata.name(char, 'UNNAMED')}"
            records.append(finding(path, "banned", "extra", seen=Match(name, positions.at(offset))))
    return records or [finding(path, "banned", "ok", base=0, seen=0)]


def same_count(path, field, base_count, seen_count):
    verdict = "ok" if seen_count == base_count else ("missing" if seen_count < base_count else "extra")
    return [finding(path, field, verdict, base=base_count, seen=seen_count)]


def check(args, fields, count_patterns):
    """Every record, file by file: the base's banned characters first, then each translation's."""
    texts = {path: read_text(path) for path in [args.base] + args.translations}
    positions = {path: Positions(text) for path, text in texts.items()}
    records = []
    if args.banned:
        records += banned_in(args.base, texts[args.base], positions[args.base], args.banned)
    base_fields = {name: matches(pattern, texts[args.base], positions[args.base]) for name, pattern in fields.items()}
    for path in args.translations:
        for name, pattern in fields.items():
            records += compare(path, name, base_fields[name], matches(pattern, texts[path], positions[path]))
        for regex, pattern in count_patterns:
            records += same_count(path, f"count of {regex}", len(pattern.findall(texts[args.base])),
                                  len(pattern.findall(texts[path])))
        if args.banned:
            records += banned_in(path, texts[path], positions[path], args.banned)
    return records


def text_line(record):
    """One difference for people: verdict, file, field, then the two sides with their places."""
    def side(label, value, at):
        if value is None:
            return f"{label} -"
        return f"{label} {common.shown(str(value))}" + (f" ({at})" if at else "")
    return (f"{record['verdict']:<8} {common.shown(record['file'])}  {common.shown(record['field'])}  "
            + side("base", record["base"], record["base_at"]) + "  " + side("seen", record["seen"], record["seen_at"]))


def print_text(records, files):
    differences = [record for record in records if record["verdict"] != "ok"]
    for record in differences:
        print(text_line(record))
    checks = len(records) - len(differences) + len({(r["file"], r["field"]) for r in differences})
    if differences:
        touched = len({record["file"] for record in differences})
        print(f"{len(differences)} difference(s) in {touched} of {files} file(s); "
              f"{len(records) - len(differences)} of {checks} check(s) ok")
    else:
        print(f"all {checks} check(s) ok in {files} file(s)")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("base", metavar="BASE")
    parser.add_argument("translations", nargs="+", metavar="TRANSLATION")
    parser.add_argument("--config", metavar="FILE")
    parser.add_argument("--banned", metavar="CHARS", default="")
    parser.add_argument("--same-count-of", action="append", default=[], metavar="REGEX")
    common.add_format_option(parser)
    args = parser.parse_args()
    if not (args.config or args.banned or args.same_count_of):
        parser.error("give --config FILE, --banned CHARS or --same-count-of REGEX: nothing to compare yet")
    count_patterns = []
    for regex in args.same_count_of:
        try:
            count_patterns.append((regex, re.compile(regex)))
        except re.error as error:
            parser.error(f"--same-count-of '{regex}' is not a valid regex: {error}")
    fields = read_config(args.config) if args.config else {}
    records = check(args, fields, count_patterns)
    if args.format == "text":
        print_text(records, 1 + len(args.translations))
    else:
        for record in records:
            common.write_record(record)
    return common.NO if any(record["verdict"] != "ok" for record in records) else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
