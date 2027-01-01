"""report: does a final answer hold the parts its brief asked for?

A rulebook role ends its prompt with "Report, in this format:" (or "in this shape", or another
"Report ...:" line) and a list of bullets; a bullet that starts with a short label ("Evidence:",
"Hand-over:", "Verified:") names a part the report must have. fields_of() reads those labels, plus
"Verified" and "Not verified", which every role asks for. A plain task gives its own with
--report-fields "A,B". --answer-jsonl KEYS asks that every line of the answer be a JSON object
with those keys. A map/reduce answer must also cite the chunk ids it draws on.

The loop (loop.py) checks each final answer. When parts are missing it sends one nudge naming
them (counted apart from the other nudges), then takes whatever comes back: it never refuses an
answer. The summary line says "report: 3/4 fields", and the transcript records what was missing.
Labels that describe a part rather than name it ("A table:", "For lists:") are left out.
A part counts as present when its label shows as "Label:" (bold or not) or as a heading line.
That is all it checks: a label followed by nonsense still counts.
"""
import json
import re

ALWAYS = ("Verified", "Not verified")
REPORT_LINE = re.compile(r"^Report\b[^\n]*:[ \t]*$", re.M)  # "Report, in this format:", not "Reporters"
# A bullet's label: one to four words of letters, before a colon ("Line 1:" and "<how>:" are not).
LABEL = re.compile(r"^- (?:\*\*)?([A-Z][A-Za-z/-]*(?: [A-Za-z/-]+){0,3})(?:\*\*)?:(?:\s|$)")
# Labels that describe a part or say when it applies, rather than name it, are left out: a report
# would not print "A table:" or "For lists:". Seen in the rulebook's rows.
DESCRIBES = re.compile(r"(?i)^(?:a|an|the|one|for|each|every|if|when)\b|\bone line\b|\bmode$")
CHUNK_ID = re.compile(r"\bchunk-\d{4}\b")
SHOWN = 5  # problems named in one nudge


def unique(names):
    """The names without repeats (regardless of case), in their first order."""
    seen, kept = set(), []
    for name in names:
        if name.lower() not in seen:
            seen.add(name.lower())
            kept.append(name)
    return kept


def fields_of(brief):
    """The labels of the bullets under the brief's "Report ...:" line, plus Verified and Not
    verified; [] when the brief has no such line."""
    match = REPORT_LINE.search(brief or "")
    if not match:
        return []
    labels = []
    for line in brief[match.end():].lstrip("\n").split("\n"):
        if line.startswith("- "):
            label = LABEL.match(line)
            if label and not DESCRIBES.search(label.group(1)):
                labels.append(label.group(1))
        elif not line.startswith("  ") or not line.strip():  # a bullet's continuation is indented
            break
    return unique(labels + list(ALWAYS))


def parse_list(text):
    """'A, B,C' -> ['A', 'B', 'C']."""
    return unique(part.strip() for part in (text or "").split(",") if part.strip())


def has_field(text, field, fields):
    """Is `field` in the answer as "Field:" or as a heading? A longer field that ends with it
    ("Not verified" for "Verified") is taken out first, so it can't stand in for it."""
    for other in fields:
        if other.lower() != field.lower() and other.lower().endswith(field.lower()):
            text = re.sub(re.escape(other), " ", text, flags=re.I)
    name = re.escape(field)
    inline = re.compile(r"(?<![\w-])\**" + name + r"\**[ \t]*\**:", re.I)
    heading = re.compile(r"^[#>*_ \t-]*\**" + name + r"\**[ \t]*:?[ \t]*$", re.I | re.M)
    return bool(inline.search(text) or heading.search(text))


class AnswerCheck:
    """The parts one run's final answer must hold: report fields, JSON lines, chunk citations."""

    def __init__(self, fields=(), jsonl_keys=(), chunk_ids=None):
        self.fields, self.jsonl_keys = list(fields), list(jsonl_keys)
        self.chunk_ids = set(chunk_ids) if chunk_ids is not None else None  # set: a reduce must cite them

    def __bool__(self):
        return bool(self.fields or self.jsonl_keys or self.chunk_ids is not None)

    def missing_fields(self, text):
        return [field for field in self.fields if not has_field(text or "", field, self.fields)]

    def bad_lines(self, text):
        """(line number, why) for each answer line that is not a JSON object with the keys.
        Code fence lines (```) and blank lines are skipped."""
        bad, lines = [], [(n, line) for n, line in enumerate((text or "").splitlines(), 1)
                          if line.strip() and not line.strip().startswith("```")]
        if not lines:
            return [(0, "there are no JSON lines")]
        for number, line in lines:
            try:
                record = json.loads(line)
            except ValueError:
                bad.append((number, "is not JSON"))
                continue
            if not isinstance(record, dict):
                bad.append((number, "is not a JSON object"))
                continue
            lacking = [key for key in self.jsonl_keys if key not in record]
            if lacking:
                bad.append((number, "lacks " + ", ".join(lacking)))
        return bad

    def citations(self, text):
        """(chunk ids cited, ids cited that are not in the input)."""
        cited = set(CHUNK_ID.findall(text or ""))
        return cited & self.chunk_ids, sorted(cited - self.chunk_ids)

    def problems(self, text):
        """What the answer lacks, as short lines for the nudge and the transcript; [] when all is there."""
        found = []
        missing = self.missing_fields(text)
        if missing:
            found.append("missing report parts: " + ", ".join(missing))
        if self.jsonl_keys:
            bad = self.bad_lines(text)
            found += [f"line {number} {why}" if number else why for number, why in bad[:SHOWN]]
            if len(bad) > SHOWN:
                found.append(f"and {len(bad) - SHOWN} more bad line(s)")
        if self.chunk_ids is not None:
            good, invented = self.citations(text)
            if not good:
                found.append("it cites no chunk id (like chunk-0001)")
            if invented:
                found.append("it cites chunk ids that are not in the input: " + ", ".join(invented[:SHOWN]))
        return found

    def nudge(self, problems):
        """The one message sent back when the final answer lacks parts."""
        wanted = []
        if self.fields:
            wanted.append("these labelled parts: " + "; ".join(f"{field}:" for field in self.fields))
        if self.jsonl_keys:
            wanted.append("one JSON object per line, each with the keys " + ", ".join(self.jsonl_keys))
        if self.chunk_ids is not None:
            wanted.append("the chunk ids each point comes from")
        return ("Your final answer is not in the asked shape: " + "; ".join(problems) + ". Give the whole final "
                "answer again, with " + "; and ".join(wanted) + ". Keep what was right; change only the shape.")

    def score(self, text):
        """Summary parts: ["report: 3/4 fields", "JSON lines: 9/10", "chunks cited: 5/12"]."""
        parts = []
        if self.fields:
            parts.append(f"report: {len(self.fields) - len(self.missing_fields(text))}/{len(self.fields)} fields")
        if self.jsonl_keys:
            lines = [line for line in (text or "").splitlines() if line.strip() and not line.strip().startswith("```")]
            bad = {number for number, _ in self.bad_lines(text) if number}
            parts.append(f"JSON lines: {len(lines) - len(bad)}/{len(lines)}")
        if self.chunk_ids is not None:
            parts.append(f"chunks cited: {len(self.citations(text)[0])}/{len(self.chunk_ids)}")
        return parts
