#!/usr/bin/env python3
"""role-lint: mechanical checks on the rulebook's own role files (agents/roles/*.md).

What it does
  Reads each row (role file) and reports, one record per finding:
  {"path": "agents/roles/bug-fixer.md", "line": 23, "rule": "slots", "severity": "error",
   "why": "{TIME} is used in the prompt but not listed in the slot table: ..."}
  Severity is error (the row is broken for the coordinator or the mini-agent), warning (it works but
  goes against the template's advice) or info (a number worth seeing, never a problem).

  The rules, each with its id:
  sections  The template's parts are there and in its order: "# Title", a "> " purpose line,
            "**Use it when:**", "**Not for:**", "**Model and effort:**", "## What the coordinator
            fills in" (the coordinator's own row: "## What the coordinator works from") with a slot
            table, "## The prompt" with exactly one ```text block, "## Lessons behind the rules",
            "## Sources". Other sections in between are fine.
  slots     The {SLOTS} the prompt block uses are exactly the ones its slot table lists. A slot used
            but not listed is never filled, and the mini-agent refuses to start that role; a slot
            listed but not used means what the coordinator fills in never reaches the agent.
            Slots that agents/common.md or agents/voice.md use count as used.
  report    The prompt block has a paragraph that starts with "Report" ("Report, in this format:"),
            or, for a row that answers to the owner, "Your status to ..." / "Your report to ...".
  lessons   Every list item under "## Lessons behind the rules" reads "- **Name:** what happened.
            → The rule." (error when the bold name, the arrow or the rule is missing; warning when
            nothing stands between the name and the arrow). Paragraphs and bold group headings
            ("**Briefs**", "Covered by the common block: ...") are not list items and pass.
  words     More words than --max-words (counted like `wc -w`) is a warning; the file's and the
            prompt block's word counts are one info record.
  table     Every row (not _TEMPLATE.md) has exactly one row in agents/README.md's table (between
            <!-- rows:start --> and <!-- rows:end -->) that links it; on a run over all rows, every
            link in that table points to a file that exists.
  private   Only with --words FILE: lines holding a word from your private list. The scanner reports
            the line and the list line it matched, never the word.

Why
  The rows are prompts that a coordinator fills and the mini-agent runs. A slot the table forgets, a
  second text block, a row the index never links: each one breaks a brief silently, and reading dozens of
  files by eye for them is exactly what a script does better.

Usage
  role-lint.py                                 every row of this repository's rulebook
  role-lint.py --format text                   the same, a line each and a summary
  role-lint.py agents/roles/bug-fixer.md       only some rows (a path, or a row's name: bug-fixer)
  role-lint.py --rulebook ../ai-rulebook --max-words 2000 --words ~/private-words.txt

Output: JSON Lines (one record per finding) and the summary line on standard error; with
--format text, a line per finding (path:line: severity rule: why) and the summary, on standard
output.

Reads: the role files, agents/README.md, agents/common.md and agents/voice.md under --rulebook;
the --words file. Changes nothing.
Calls: scan-for-secrets, as a subprocess (lib/common.run_piece, as comment-post does), only with
--words. No network.
Exit codes: 0 no errors (warnings and info allowed), 1 errors found, 2 bad command line, 4 bad input
(no agents/roles folder, a row or the words file unreadable or not UTF-8).
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

# The repository this file lives in: toolbox/components/role-lint.py -> the rulebook's root.
RULEBOOK = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_MAX_WORDS = 1500

SLOT = re.compile(r"\{([A-Z][A-Z0-9_]*)\}")   # the same shape the mini-agent fills (agent/roles.py)
TEXT_FENCE = "```text"
SLOTS_HEADINGS = ("## What the coordinator fills in", "## What the coordinator works from")

# The template's parts, in its order: (name in messages, test on a line outside code blocks).
SECTIONS = [
    ("# Title", lambda line: line.startswith("# ")),
    ("a '> ' purpose line", lambda line: line.startswith("> ")),
    ("**Use it when:**", lambda line: line.startswith("**Use it when:**")),
    ("**Not for:**", lambda line: line.startswith("**Not for:**")),
    ("**Model and effort:**", lambda line: line.startswith("**Model and effort:**")),
    ("## What the coordinator fills in", lambda line: line.rstrip() in SLOTS_HEADINGS),
    ("## The prompt", lambda line: line.rstrip() == "## The prompt"),
    ("## Lessons behind the rules", lambda line: line.rstrip() == "## Lessons behind the rules"),
    ("## Sources", lambda line: line.rstrip() == "## Sources"),
]

# A paragraph that opens the report format: "Report, in this format:", "Report, one section per PR".
REPORT_START = re.compile(r"^(Report\b|Your (report|status) to\b)")
LIST_ITEM = re.compile(r"^ {0,3}([-*+]|\d+[.)])\s")
LESSON = re.compile(r"^- \*\*(?P<name>[^*]+?):\*\*(?P<what>.*?)→(?P<rule>.*)$")
TABLE_START, TABLE_END = "<!-- rows:start -->", "<!-- rows:end -->"
LINK = re.compile(r"\]\(([^)\s]+)\)")


class Row:
    """One role file, split into lines, with what the checks share: where each section starts, which
    lines are inside code blocks, the prompt block's lines."""

    def __init__(self, path, shown_path, text):
        self.path, self.shown = path, shown_path
        self.text = text
        # Lines end only at a line feed, as scan-for-secrets counts them, so line numbers agree.
        self.lines = [line.rstrip("\r") for line in text.split("\n")]
        self.in_fence = fence_map(self.lines)
        self.prompt_block = None   # (first line number, [lines]) of the first ```text block, or None

    def outside(self):
        """(line number, line) of every line that is not inside a code block (fences included)."""
        return [(number, line) for number, line in enumerate(self.lines, start=1)
                if not self.in_fence[number - 1]]

    def section(self, test):
        """(heading line number, [(number, line)] up to the next '## ' heading) for the first heading
        that passes `test`, or (None, [])."""
        start, body = None, []
        for number, line in enumerate(self.lines, start=1):
            fenced = self.in_fence[number - 1]
            if start is None:
                if not fenced and test(line):
                    start = number
            elif not fenced and line.startswith("## "):
                break
            else:
                body.append((number, line))
        return start, body


def fence_map(lines):
    """For each line: is it part of a ``` code block (its fences included)?"""
    inside, marks = False, []
    for line in lines:
        if line.startswith("```"):
            marks.append(True)
            inside = not inside
        else:
            marks.append(inside)
    return marks


def finding(row_or_path, line, rule, severity, why):
    path = row_or_path.shown if isinstance(row_or_path, Row) else row_or_path
    return {"path": path, "line": line, "rule": rule, "severity": severity, "why": why}


def read_text(path, what):
    """A file's text; unreadable or not UTF-8 is bad input (exit 4), never a half-checked row."""
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()
    except OSError as error:
        raise common.ToolError(f"{what} {path} could not be read ({error.strerror})")
    except UnicodeDecodeError:
        raise common.ToolError(f"{what} {path} is not UTF-8")


# --- sections --------------------------------------------------------------------------------------

def check_sections(row):
    """The template's parts, present and in order; one slot table; exactly one ```text prompt block."""
    found = []
    outside = row.outside()
    for name, test in SECTIONS:
        hits = [number for number, line in outside if test(line)]
        if not hits:
            yield finding(row, 1, "sections", "error", f"no {name} (the template has one)")
            continue
        if name.startswith("## ") and len(hits) > 1:
            yield finding(row, hits[1], "sections", "error",
                          f"{name} appears {len(hits)} times (lines {', '.join(map(str, hits))}); "
                          "the mini-agent reads the first")
        found.append((hits[0], name))
    # In order: each part after the one the template puts before it.
    latest = (0, None)
    for number, name in found:
        if number < latest[0]:
            yield finding(row, number, "sections", "error",
                          f"{name} comes before {latest[1]} (line {latest[0]}); the template puts it after")
        else:
            latest = (number, name)
    yield from check_slot_table_present(row)
    yield from check_prompt_block(row)


def slot_table(row):
    """{slot: line number} from the table under the slot heading (each slot in its first column)."""
    start, body = row.section(lambda line: line.rstrip() in SLOTS_HEADINGS)
    listed = {}
    for number, line in body:
        if line.startswith("|") and not row.in_fence[number - 1]:
            first_cell = line.strip("|").split("|", 1)[0]
            for name in SLOT.findall(first_cell):
                listed.setdefault(name, number)
    return start, listed


def check_slot_table_present(row):
    start, listed = slot_table(row)
    if start is not None and not listed:
        yield finding(row, start, "sections", "error",
                      "no slot table under this heading (rows like | `{GOAL}` | what goes there |)")


def check_prompt_block(row):
    """Exactly one ```text block under '## The prompt'; remember it for the other checks."""
    start, body = row.section(lambda line: line.rstrip() == "## The prompt")
    if start is None:
        return
    openings = []
    inside = False
    for number, line in body:
        if line.startswith("```"):
            if not inside and line.rstrip() == TEXT_FENCE:
                openings.append(number)
            inside = not inside
    if not openings:
        yield finding(row, start, "sections", "error",
                      "no ```text block under '## The prompt': the mini-agent has no prompt to run")
        return
    if len(openings) > 1:
        yield finding(row, openings[1], "sections", "error",
                      f"{len(openings)} ```text blocks under '## The prompt' (lines "
                      f"{', '.join(map(str, openings))}); the mini-agent reads only the first")
    first = openings[0]
    block = []
    for line in row.lines[first:]:        # row.lines[first] is the line after the opening fence
        if line.startswith("```"):
            break
        block.append(line)
    else:
        yield finding(row, first, "sections", "error", "the ```text block under '## The prompt' is never closed")
    row.prompt_block = (first + 1, block)


# --- slots, report ---------------------------------------------------------------------------------

def check_slots(row, shared_slots):
    """The prompt block's slots and the slot table's, each missing or extra one."""
    _, listed = slot_table(row)
    if row.prompt_block is None or not listed:
        return   # check_sections already said what is missing
    first, block = row.prompt_block
    used = {}
    for offset, line in enumerate(block):
        for name in SLOT.findall(line):
            used.setdefault(name, first + offset)
    for name in sorted(set(used) - set(listed), key=used.get):
        yield finding(row, used[name], "slots", "error",
                      f"{{{name}}} is used in the prompt but not listed in the slot table: the coordinator "
                      "is never told to fill it, and the mini-agent refuses to start the role without it")
    for name in sorted(set(listed) - set(used) - set(shared_slots), key=listed.get):
        yield finding(row, listed[name], "slots", "error",
                      f"{{{name}}} is listed in the slot table but the prompt never uses it: what the "
                      "coordinator fills in never reaches the agent")


def check_report(row):
    if row.prompt_block is None:
        return
    first, block = row.prompt_block
    for offset, line in enumerate(block):
        paragraph_start = offset == 0 or not block[offset - 1].strip()
        if paragraph_start and REPORT_START.match(line):
            return
    yield finding(row, first - 1, "report", "error",
                  "the prompt has no report paragraph ('Report, in this format:' and its shape): "
                  "the agent decides its own report, and the coordinator can't check it against the row")


# --- lessons ---------------------------------------------------------------------------------------

def lesson_items(body):
    """[(first line number, text)] of each list item; indented lines after an item continue it."""
    items, current = [], None
    for number, line in body:
        if LIST_ITEM.match(line):
            current = [number, line.strip()]
            items.append(current)
        elif current is not None and line.strip() and line[:1] in (" ", "\t"):
            current[1] += " " + line.strip()
        else:
            current = None    # a blank line, a paragraph or a group heading ends the item
    return items


def check_lessons(row):
    start, body = row.section(lambda line: line.rstrip() == "## Lessons behind the rules")
    if start is None:
        return
    for number, text in lesson_items(body):
        match = LESSON.match(text)
        if match is None:
            if not re.match(r"^- \*\*[^*]+?:\*\*", text):
                why = "does not start with a bold name ('- **Name:** what happened. → The rule.')"
            else:
                why = "has no '→' between what happened and the rule it left"
            yield finding(row, number, "lessons", "error", f"lesson {why}")
        elif not match.group("rule").strip():
            yield finding(row, number, "lessons", "error",
                          f"lesson '{match.group('name')}' has nothing after '→': the rule is missing")
        elif not match.group("what").strip():
            yield finding(row, number, "lessons", "warning",
                          f"lesson '{match.group('name')}' has nothing between its name and '→': say what happened")


# --- words -----------------------------------------------------------------------------------------

def check_words(row, max_words):
    total = len(row.text.split())          # what `wc -w` counts: runs of non-space characters
    if total > max_words:
        yield finding(row, 1, "words", "warning",
                      f"{total} words, over the limit of {max_words} (--max-words): every word of a brief "
                      "competes for the agent's attention")
    prompt = len(" ".join(row.prompt_block[1]).split()) if row.prompt_block else 0
    where = row.prompt_block[0] - 1 if row.prompt_block else 1
    yield finding(row, where, "words", "info", f"{total} words in the file, {prompt} in the prompt block")


# --- table -----------------------------------------------------------------------------------------

def table_links(rulebook):
    """({link target relative to agents/: [README line numbers]}, problem or None) from the rows table."""
    readme = os.path.join(rulebook, "agents", "README.md")
    if not os.path.isfile(readme):
        return {}, "there is no agents/README.md, so no row is listed"
    lines = read_text(readme, "the agents index").split("\n")
    starts = [i for i, line in enumerate(lines) if line.strip() == TABLE_START]
    ends = [i for i, line in enumerate(lines) if line.strip() == TABLE_END]
    if len(starts) != 1 or len(ends) != 1 or ends[0] < starts[0]:
        return {}, f"agents/README.md needs exactly one {TABLE_START} ... {TABLE_END} pair around the rows table"
    links = {}
    for index in range(starts[0] + 1, ends[0]):
        line = lines[index]
        if not line.lstrip().startswith("|"):
            continue
        for target in LINK.findall(line):
            if "://" in target or target.startswith(("#", "mailto:")):
                continue
            target = os.path.normpath(target.split("#", 1)[0]).replace(os.sep, "/")
            links.setdefault(target, []).append(index + 1)
    return links, None


def check_table(rulebook, rows, all_rows):
    """Each row linked exactly once; on a full run, every link in the table leads to a file."""
    readme = "agents/README.md"
    links, problem = table_links(rulebook)
    if problem:
        yield finding(readme, 1, "table", "error", problem)
        return
    roles = os.path.join(rulebook, "agents", "roles")
    for row in rows:
        if os.path.dirname(os.path.abspath(row.path)) != os.path.abspath(roles) \
                or os.path.basename(row.path).startswith("_"):
            continue  # the template, or a file outside agents/roles: not a row of the table
        target = "roles/" + os.path.basename(row.path)
        hits = links.get(target, [])
        if not hits:
            yield finding(row, 1, "table", "error",
                          f"no row of agents/README.md's table links {target}: the row is invisible to coordinators")
        elif len(hits) > 1:
            yield finding(row, 1, "table", "error",
                          f"{len(hits)} rows of agents/README.md's table link it (lines {', '.join(map(str, hits))})")
    if all_rows:
        for target, numbers in sorted(links.items(), key=lambda item: item[1][0]):
            if not os.path.exists(os.path.join(rulebook, "agents", target)):
                yield finding(readme, numbers[0], "table", "error", f"the table links {target}, which does not exist")


# --- private ---------------------------------------------------------------------------------------

def check_private(rows, words_file):
    """Private words, by scan-for-secrets' own logic (run as a subprocess, its JSON Lines read back).
    Only its private-word findings are kept here: the word itself is never in what it returns."""
    by_path = {os.path.abspath(row.path).replace(os.sep, "/"): row for row in rows}
    _, out = common.run_piece("scan-for-secrets", list(by_path) + ["--words", words_file])
    for record in common.read_records(out.splitlines()):
        row = by_path.get(record.get("path"))
        if row is not None and str(record.get("kind", "")).startswith("private word"):
            yield finding(row, record["line"], "private", "error",
                          f"{record['kind']}: a word from your private list is in a public file")


# --- the run ---------------------------------------------------------------------------------------

def shared_slots_of(rulebook):
    """Slots that the common block and the voice block use: the brief fills them too."""
    names = set()
    for name in ("common.md", "voice.md"):
        path = os.path.join(rulebook, "agents", name)
        if os.path.isfile(path):
            text = read_text(path, "the block")
            match = re.search(r"^```text\n(.*?)^```", text.replace("\r\n", "\n"), re.S | re.M)
            if match:
                names.update(SLOT.findall(match.group(1)))
    return names


def resolve_row(rulebook, given):
    """A path as given, else relative to the rulebook, else a row's name (bug-fixer)."""
    for candidate in (given, os.path.join(rulebook, given),
                      os.path.join(rulebook, "agents", "roles", given),
                      os.path.join(rulebook, "agents", "roles", given + ".md")):
        if os.path.isfile(candidate):
            return candidate
    raise common.ToolError(f"no row {given} (not a file, nor one under {os.path.join(rulebook, 'agents', 'roles')})")


def shown_path(rulebook, path):
    """Paths in records are relative to the rulebook, with "/", when the file is inside it."""
    relative = os.path.relpath(os.path.abspath(path), os.path.abspath(rulebook))
    return (path if relative.startswith("..") else relative).replace(os.sep, "/")


def lint(rulebook, paths, max_words, words_file=None):
    """Every finding for these rows (all rows when `paths` is empty), in file and line order."""
    roles = os.path.join(rulebook, "agents", "roles")
    if not os.path.isdir(roles):
        raise common.ToolError(f"no agents/roles folder in {rulebook} (is --rulebook the rulebook's root?)")
    if paths:
        files = [resolve_row(rulebook, given) for given in paths]
    else:
        files = [os.path.join(roles, name) for name in sorted(os.listdir(roles))
                 if name.endswith(".md") and not name.startswith("_")]
    rows = [Row(path, shown_path(rulebook, path), read_text(path, "the row")) for path in files]
    shared = shared_slots_of(rulebook)
    found = []
    for row in rows:
        found += list(check_sections(row))   # first: it finds the prompt block the others read
        found += list(check_slots(row, shared))
        found += list(check_report(row))
        found += list(check_lessons(row))
        found += list(check_words(row, max_words))
    if words_file:
        found += list(check_private(rows, words_file))
    found += list(check_table(rulebook, rows, all_rows=not paths))
    # Each row's findings together, by line; agents/README.md's last.
    order = {row.shown: index for index, row in enumerate(rows)}
    found.sort(key=lambda record: (order.get(record["path"], len(order)), record["line"]))
    return rows, found


def summary(rows, found):
    counts = {severity: sum(1 for record in found if record["severity"] == severity)
              for severity in ("error", "warning", "info")}
    line = (f"{len(rows)} row(s) checked: {counts['error']} error(s), {counts['warning']} warning(s), "
            f"{counts['info']} info")
    by_rule = {}
    for record in found:
        if record["severity"] == "error":
            by_rule[record["rule"]] = by_rule.get(record["rule"], 0) + 1
    if by_rule:
        line += "; errors by rule: " + ", ".join(f"{rule} {count}" for rule, count in sorted(by_rule.items()))
    return line


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("rows", nargs="*", metavar="ROW", help="only these rows: paths, or names like bug-fixer")
    parser.add_argument("--rulebook", default=RULEBOOK, metavar="DIR",
                        help="the rulebook's root folder (default: the repository this file is in)")
    parser.add_argument("--max-words", type=int, default=DEFAULT_MAX_WORDS, metavar="N",
                        help=f"warn above N words in a row (default {DEFAULT_MAX_WORDS})")
    parser.add_argument("--words", metavar="FILE", help="your private words list (never commit it)")
    common.add_format_option(parser)
    args = parser.parse_args()
    if args.max_words < 1:
        parser.error("--max-words must be 1 or more")
    rows, found = lint(args.rulebook, args.rows, args.max_words, args.words)
    for record in found:
        if args.format == "text":
            print(f"{common.shown(record['path'])}:{record['line']}: "
                  f"{record['severity']} {record['rule']}: {record['why']}")
        else:
            common.write_record(record)
    # The summary: on standard output for people, on standard error for pipes (stdout stays records).
    print(summary(rows, found), file=sys.stdout if args.format == "text" else sys.stderr)
    return common.NO if any(record["severity"] == "error" for record in found) else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
