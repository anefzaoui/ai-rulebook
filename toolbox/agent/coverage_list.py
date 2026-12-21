"""coverage_list: the list a swarm's runner keeps of what a review must touch, and what was touched.

The list holds three kinds of items:
- F: each changed file of a diff that can be quoted;
- C: each caller found, a place that uses a name the diff changed;
- R: each review item, from the records review-checks.py writes.
An item is covered only through the quotes of a post the runner verified, never by a member saying so.

Callers come from a bounded text search, not from a compiler. It misses: calls through another name
(an alias, a callback, a trait or interface method, reflection, a name built from text), functions
defined without a keyword (C, C++, Java and C# methods, JavaScript class methods), names that are too
common or too short, and files over 1 MB. It also counts a name in a comment, or another thing of the
same name. Prose files (PROSE) are not searched: there, a name is most often just a word.
"""
import json
import re
from itertools import zip_longest

from safety import Refused, Usage, hidden_character
from tools import files

NAMES, COMMON, CALLERS = 30, 20, 40  # names searched for; files a name may be in; callers listed
PROSE = (".md", ".markdown", ".rst", ".adoc", ".txt")
KINDS = ("changed file", "caller", "review item")
SHORT_NAME = 3  # a name with fewer letters is not searched for
FIRST, SHARE = 40, 10  # items shown to everyone in round 1; to one member in a later round
ITEM_CHARS = 300  # of a review item, in a prompt and in the decision

MODIFIER = (r"(?:pub(?:\([^)]*\))?|async|export|default|public|private|protected|internal|static|abstract|final"
            r"|sealed|partial|data|open|override|unsafe|extern(?:\s+\"[^\"]*\")?|const|inline|virtual|declare)")
DEFINES = re.compile(rf"\s*(?:{MODIFIER}\s+)*(def|fn|func|function|fun|sub|class|struct|enum|trait|interface|type"
                     r"|macro_rules!|const)\s+(?:\([^)]*\)\s*)?([A-Za-z_$][\w$]*)\s*"
                     r"(?=[(<\[{:=;]|$|extends|implements|where)")
HUNK = re.compile(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


# ---------------------------------------------------------------- the diff

def plain_path(text):
    """A path as a diff header writes it, without git's quoting, a time after a tab, and a/ or b/."""
    text = text.split("\t")[0].strip()
    if len(text) > 1 and text[0] == text[-1] == '"':
        raw = re.sub(rb"\\([0-7]{3}|.)", unescape, text[1:-1].encode("utf-8"))
        text = raw.decode("utf-8", errors="replace")
    return text[2:] if text[:2] in ("a/", "b/") else text


def unescape(match):
    code = match.group(1)
    return bytes([int(code, 8) & 255]) if len(code) == 3 else {b"t": b"\t", b"n": b"\n"}.get(code, code)


def read_diff(text):
    """[{path, lines}] of a unified diff. `lines` holds (line number in the new file, text) of each added
    line, and of each removed line at the place it left."""
    changes, current, started = [], None, False  # started: this file's "--- " line was read
    old_left = new_left = number = 0
    for line in text.split("\n"):
        if old_left > 0 or new_left > 0:  # inside a hunk: "--- x" there is a removed line, not a header
            if line[:1] == "+":
                current["lines"].append((number, line[1:]))
                number, new_left = number + 1, new_left - 1
            elif line[:1] == "-":
                current["lines"].append((number, line[1:]))
                old_left -= 1
            elif line[:1] != "\\":
                number, old_left, new_left = number + 1, old_left - 1, new_left - 1
        elif line.startswith("diff --git "):
            pair, started = line[len("diff --git "):], False
            half = re.search(r'"((?:[^"\\]|\\.)*)"$', pair)  # a quoted name, or the same name twice
            current = {"path": plain_path(half.group() if half else pair[len(pair) // 2 + 1:]), "lines": []}
            changes.append(current)
        elif line.startswith("--- "):
            if current is None or started:  # a plain diff, without git's headers
                current = {"path": "", "lines": []}
                changes.append(current)
            started = True
            current["path"] = plain_path(line[4:])
        elif line.startswith("+++ ") and current is not None:
            if plain_path(line[4:]) != "/dev/null":  # else deleted: the name from "--- " stays
                current["path"] = plain_path(line[4:])
        elif line.startswith("rename to ") and current is not None:
            current["path"] = plain_path(line[len("rename to "):])
        elif (hunk := HUNK.match(line)) and current is not None:
            old_left, number, new_left = (int(part) if part else 1 for part in hunk.groups())
    return changes


def read_records(text):
    """The records of review-checks.py: one JSON object per line, with `items` and, when known,
    `section`, `triggered_by` (paths) and `found`."""
    records = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            record = None
        lists = [record.get("items"), record.get("triggered_by", [])] if isinstance(record, dict) else [None]
        if any(not isinstance(part, list) or any(not isinstance(item, str) for item in part) for part in lists):
            raise Usage(f"coverage: review_items_file line {number} is not a review-checks record "
                        "(JSON Lines with an items list; not --format text)")
        records.append(record)
    return records


# ---------------------------------------------------------------- the callers

def defined(line):
    """The name this line defines, or None. A const counts only at the start of a line: an indented
    one is most often a local value. Python's __init__ and the like give None, so the class around
    them is searched for: that is the name their callers write."""
    match = DEFINES.match(line)
    if not match or (match.group(1) == "const" and line[:1].isspace()) or re.fullmatch(r"__\w+__", match.group(2)):
        return None
    return match.group(2)


def indent(line):
    return len(line) - len(line.lstrip())


def changed_names(changes, texts):
    """The names whose code changed, in order: each one a changed line defines, else the nearest
    definition above it that is indented less."""
    names = {}
    for change in changes:
        definitions = [(number, indent(line), name)
                       for number, line in enumerate(texts.get(change["path"], "").splitlines(), 1)
                       if (name := defined(line))]
        for number, line in change["lines"]:
            if not line.strip():
                continue
            name = defined(line) or next((name for at, depth, name in reversed(definitions)
                                          if at < number and depth < indent(line)), None)
            if name:
                names[name] = True
    return list(names)


def flat(line):
    return " ".join(line.split())


def find_callers(names, texts, changed):
    """([{file, line, name, uses}], [notes]): where the names are used. `uses` holds the lines, spacing
    aside, that call the name, or that only mention it when none in that file calls it."""
    skipped = [name for name in names if len(name) < SHORT_NAME]
    names = [name for name in names if len(name) >= SHORT_NAME]
    notes, left_out = [], max(0, len(names) - NAMES)
    names = names[:NAMES]
    places = {name: {} for name in names}  # name -> {path: [(line number, line, whether it is a call)]}
    if names:
        words = "|".join(re.escape(name) for name in names)
        word = re.compile(rf"(?<![\w$])({words})(?![\w$])(\s*(?:\(|!|::|<|\{{))?")
        for path, text in texts.items():
            if path.lower().endswith(PROSE) or not word.search(text):
                continue
            for number, line in enumerate(text.splitlines(), 1):
                for match in word.finditer(line):
                    if defined(line) != match.group(1):
                        places[match.group(1)].setdefault(path, []).append((number, line, bool(match.group(2))))
    found = []
    for name, by_path in places.items():
        if len(by_path) > COMMON:
            skipped.append(name)
            continue
        for path, uses in by_path.items():
            calls = [use for use in uses if use[2]]
            uses = calls or uses
            # What the cap cuts goes last: files the diff already names, mere mentions, names used everywhere.
            rank = (path in changed, not calls, len(by_path))
            found.append((rank, {"file": path, "line": uses[0][0], "name": name,
                                 "uses": {flat(use[1]) for use in uses}}))
    found = [caller for _, caller in sorted(found, key=lambda pair: pair[0])]
    if skipped:
        notes.append(f"Callers not searched for, the name is too common or too short: {', '.join(sorted(skipped))}.")
    if left_out:
        notes.append(f"{left_out} changed name(s) were not searched for: the most is {NAMES}.")
    if len(found) > CALLERS:
        notes.append(f"{len(found) - CALLERS} caller(s) were found but not listed: the most is {CALLERS}.")
    return found[:CALLERS], notes


# ---------------------------------------------------------------- the list

def printable(text):
    """Text from a diff or a file, as one line without control or invisible characters."""
    return "".join("?" if hidden_character(char) else char for char in " ".join(text.split()))


class CoverageList:
    def __init__(self, folder, texts, changes, records):
        """`texts` is the workspace at the start, {path: text}; the callers are searched in it."""
        self.folder, self.items, self.notes = folder, [], []
        missing, changed = [], list(dict.fromkeys(change["path"] for change in changes))
        for path in changed:
            if self.lines_of(path) is None:
                missing.append(path)
            else:
                self.add("F", "changed file", f"changed file {path}", file=path)
        callers, notes = find_callers(changed_names(changes, texts), texts, set(changed))
        for caller in callers:
            self.add("C", "caller", f"{caller['file']}:{caller['line']} uses {caller['name']}", **caller)
        for record in records:
            section = str(record.get("section") or "")
            if record.get("found") is False:
                self.notes.append(printable(f"The review file has no heading '{section}': its items are missing here."))
            about = {path for path in record.get("triggered_by", []) if self.lines_of(path) is not None}
            for item in record["items"]:
                text = printable((section + ": " if section else "") + item)
                self.add("R", "review item", text[:ITEM_CHARS] + ("..." if len(text) > ITEM_CHARS else ""), about=about)
        if missing:
            self.notes.append("No quote can cover (deleted, binary, too big or not in the workspace): "
                              + ", ".join(printable(path) for path in missing) + ".")
        self.notes += notes

    def add(self, letter, kind, what, **fields):
        number = 1 + sum(item["kind"] == kind for item in self.items)
        self.items.append({"id": f"{letter}{number}", "kind": kind, "what": printable(what), "by": None, **fields})

    def lines_of(self, path):
        """The file's lines as they are now, or None when no quote could come from it."""
        try:
            return files.text_file(self.folder, path)[1].splitlines()
        except (Refused, OSError, ValueError):
            return None

    # -- covering

    def take(self, message):
        """Mark what a post on the board covers. Only a post whose every quote was verified counts."""
        if message.get("verified") is not True:
            return
        quotes = [{**quote, "file": self.folder.show(self.folder.resolve(quote["file"]))}
                  for quote in message["quotes"]]
        for item in self.open():
            if item["kind"] == "changed file" and any(quote["file"] == item["file"] for quote in quotes):
                item["by"] = message["id"]
            elif item["kind"] == "caller" and any(self.shows(quote, item) for quote in quotes):
                item["by"] = message["id"]
        review = {item["id"]: item for item in self.open() if item["kind"] == "review item"}
        for name in dict.fromkeys(re.findall(r"\bR\d+\b", message["body"])):
            item = review.get(name)
            quote = item and next((q for q in quotes if not item["about"] or q["file"] in item["about"]), None)
            if quote:  # one quote for one item: a list of ids over one quote is not a look at each
                quotes.remove(quote)
                item["by"] = message["id"]

    def shows(self, quote, caller):
        """True when a quote holds a line where the caller uses the name."""
        name = re.compile(rf"(?<![\w$]){re.escape(caller['name'])}(?![\w$])")
        if quote["file"] != caller["file"] or not name.search(quote["text"]):
            return False
        lines = self.lines_of(quote["file"]) or []
        return any(flat(line) in caller["uses"] for line in lines[quote["start_line"] - 1:quote["end_line"]])

    def open(self):
        return [item for item in self.items if item["by"] is None]

    # -- showing

    @staticmethod
    def mixed(items):
        """The kinds in turn, so that a long list of one kind does not push the others out."""
        kinds = [[item for item in items if item["kind"] == kind] for kind in KINDS]
        return [item for group in zip_longest(*kinds) for item in group if item]

    def first(self):
        """What everyone is shown in round 1, whatever is covered by then: it must not tell of others' posts."""
        return self.mixed(self.items)[:FIRST]

    def share(self, round_number, seat, seats):
        """The open items one member gets in a later round. The round shifts the deal, so an item that
        stays open goes to someone else."""
        dealt = sorted(self.open(), key=lambda item: KINDS.index(item["kind"]))  # kind by kind: some of each for all
        return self.mixed([item for place, item in enumerate(dealt) if (place + round_number) % seats == seat])[:SHARE]

    def report(self):
        """The decision's lines."""
        still = self.open()
        lines = [f"Coverage: {len(self.items) - len(still)} of {len(self.items)} covered by a verified quote."]
        if still:
            lines += ["Not covered:"] + [f"- {item['id']} {item['what']}" for item in still]
        return lines + [f"Coverage note: {note}" for note in self.notes]

    def record(self):
        """The same for the board record."""
        return {"covered": [{"item": item["id"], "what": item["what"], "by": item["by"]}
                            for item in self.items if item["by"] is not None],
                "uncovered": [{"item": item["id"], "what": item["what"]} for item in self.open()],
                "notes": self.notes}
