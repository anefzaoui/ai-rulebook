"""Tests for role-lint: a temporary rulebook with good and bad made-up rows (each rule failing and
passing), and one run on this repository's real rulebook that checks only the shape of the report
(other work changes the real rows, so whether they are clean is not asserted here)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import COMPONENTS, TOOLBOX, load_piece, records, run_main

piece = load_piece("role-lint")

FIXTURES = os.path.join(TOOLBOX, "tests", "fixtures", "role-lint")
with open(os.path.join(FIXTURES, "good-row.md"), encoding="utf-8") as _handle:
    GOOD = _handle.read()
FIELDS = ["path", "line", "rule", "severity", "why"]
RULES = {"sections", "slots", "report", "lessons", "words", "table", "private"}


def readme(names, extra_lines=()):
    """An agents/README.md whose rows table links each of these rows once."""
    rows = [f"| Group | [{name}](roles/{name}.md) | For |" for name in names] + list(extra_lines)
    return ("# Agents\n\n## The rows\n\n<!-- rows:start -->\n| Group | Row | For |\n|---|---|---|\n"
            + "\n".join(rows) + "\n\n<!-- rows:end -->\n")


class Rulebook(unittest.TestCase):
    """Each test gets its own temporary rulebook folder, removed afterwards."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="role-lint-test-")
        os.makedirs(os.path.join(self.root, "agents", "roles"))

    def tearDown(self):
        shutil.rmtree(self.root)

    def write(self, relative, text):
        path = os.path.join(self.root, relative)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        return path

    def book(self, rows, table=None, extra_lines=()):
        """Write these rows ({name: text}) and a README table (by default linking every row once)."""
        for name, text in rows.items():
            self.write(f"agents/roles/{name}.md", text)
        self.write("agents/README.md", readme(list(rows) if table is None else table, extra_lines))

    def lint(self, *args):
        code, out, err = run_main(piece, ["--rulebook", self.root] + list(args))
        return code, records(out) if "--format" not in args else out, err

    def problems(self, found, rule=None):
        """The errors and warnings (not the info records), of one rule when given."""
        return [r for r in found if r["severity"] != "info" and (rule is None or r["rule"] == rule)]


class GoodRow(Rulebook):
    def test_the_good_row_has_no_errors_or_warnings(self):
        self.book({"sample": GOOD})
        code, found, err = self.lint()
        self.assertEqual(code, 0, found)
        self.assertEqual(self.problems(found), [])
        info = [r for r in found if r["rule"] == "words"]
        self.assertEqual(len(info), 1)
        self.assertEqual(list(info[0]), FIELDS)
        self.assertEqual(info[0]["path"], "agents/roles/sample.md")
        self.assertRegex(info[0]["why"], r"^\d+ words in the file, \d+ in the prompt block$")
        self.assertIn("1 row(s) checked: 0 error(s), 0 warning(s), 1 info", err)

    def test_the_template_is_not_a_row(self):
        self.book({"sample": GOOD})
        self.write("agents/roles/_TEMPLATE.md", "# <Role name>\n")
        code, found, err = self.lint()
        self.assertEqual(code, 0)
        self.assertEqual({r["path"] for r in found}, {"agents/roles/sample.md"})


class Sections(Rulebook):
    def check_error(self, text, pattern):
        self.book({"sample": text})
        code, found, _ = self.lint()
        errors = self.problems(found, "sections")
        self.assertEqual(code, 1, found)
        self.assertTrue(any(re.search(pattern, r["why"]) for r in errors), errors)
        return errors

    def test_a_missing_part(self):
        self.check_error(GOOD.replace("**Not for:** anything real (use a real row).\n", ""), r"no \*\*Not for:\*\*")

    def test_a_missing_purpose_line(self):
        self.check_error(GOOD.replace("> A made-up row", "A made-up row"), "purpose line")

    def test_parts_out_of_order(self):
        lessons_at = GOOD.index("## Lessons behind the rules")
        sources_at = GOOD.index("## Sources")
        moved = GOOD[:lessons_at] + GOOD[sources_at:] + "\n" + GOOD[lessons_at:sources_at]
        errors = self.check_error(moved, r"^## Sources comes before ## Lessons behind the rules \(line \d+\)")
        self.assertEqual(errors[0]["line"], moved.split("\n").index("## Sources") + 1)

    def test_no_text_block(self):
        self.check_error(GOOD.replace("```text\n", "```\n", 1), r"no ```text block")

    def test_two_text_blocks(self):
        second = GOOD.replace("## Lessons behind the rules", "```text\nmore\n```\n\n## Lessons behind the rules")
        self.check_error(second, r"2 ```text blocks")

    def test_a_heading_without_its_slot_table(self):
        no_table = re.sub(r"\| Slot.*?\n\n", "Nothing here.\n\n", GOOD, flags=re.S)
        self.check_error(no_table, "no slot table")

    def test_a_heading_inside_a_code_block_does_not_count(self):
        hidden = GOOD.replace("## Sources\n", "```\n## Sources\n```\n")
        self.check_error(hidden, r"no ## Sources")

    def test_the_coordinators_own_heading_is_accepted(self):
        self.book({"sample": GOOD.replace("## What the coordinator fills in", "## What the coordinator works from")})
        code, found, _ = self.lint()
        self.assertEqual((code, self.problems(found)), (0, []))


class Slots(Rulebook):
    def test_a_slot_used_but_not_listed(self):
        # The real bug this rule exists for: prose that uses slots its table does not list.
        text = GOOD.replace("You are done when: {DONE_WHEN}.", "You are done when: {DONE_WHEN}. Time: {TIME}.")
        self.book({"sample": text})
        code, found, _ = self.lint()
        errors = self.problems(found, "slots")
        self.assertEqual(code, 1)
        self.assertEqual(len(errors), 1)
        self.assertIn("{TIME} is used in the prompt but not listed", errors[0]["why"])
        self.assertEqual(errors[0]["line"], text.split("\n").index("You are done when: {DONE_WHEN}. Time: {TIME}.") + 1)

    def test_a_slot_listed_but_not_used(self):
        text = GOOD.replace("| `{DONE_WHEN}` |", "| `{EXTRA}` | Never used |\n| `{DONE_WHEN}` |")
        self.book({"sample": text})
        code, found, _ = self.lint()
        errors = self.problems(found, "slots")
        self.assertEqual(code, 1)
        self.assertEqual([e["why"].split(" ")[0] for e in errors], ["{EXTRA}"])
        self.assertIn("never uses it", errors[0]["why"])

    def test_a_slot_the_common_block_uses_counts_as_used(self):
        text = GOOD.replace("| `{DONE_WHEN}` |", "| `{SHARED}` | Used by the common block |\n| `{DONE_WHEN}` |")
        self.book({"sample": text})
        self.write("agents/common.md", "# Common\n\n```text\nThe shared rules, for {SHARED}.\n```\n")
        code, found, _ = self.lint()
        self.assertEqual((code, self.problems(found)), (0, []))


class Report(Rulebook):
    def test_no_report_paragraph(self):
        self.book({"sample": GOOD.replace("Report, in this format:", "Then tell us:")})
        code, found, _ = self.lint()
        self.assertEqual(code, 1)
        self.assertEqual(len(self.problems(found, "report")), 1)

    def test_report_mid_paragraph_does_not_count(self):
        self.book({"sample": GOOD.replace("\nReport, in this format:", "Report, in this format:")})
        code, found, _ = self.lint()
        self.assertEqual(len(self.problems(found, "report")), 1)

    def test_other_report_openings_pass(self):
        for opening in ("Report, one section per PR:", "Report, in this shape:", "Your status to the owner, as a table:"):
            with self.subTest(opening=opening):
                self.book({"sample": GOOD.replace("Report, in this format:", opening)})
                code, found, _ = self.lint()
                self.assertEqual(self.problems(found, "report"), [])


class Lessons(Rulebook):
    def lessons(self, bullet):
        self.book({"sample": GOOD.replace("- **The copy that differed:**", bullet + "\n- **The copy that differed:**")})
        code, found, _ = self.lint()
        return code, self.problems(found, "lessons")

    def test_a_bullet_without_a_bold_name(self):
        code, found = self.lessons("- A check ran on a copy. → Check the real thing.")
        self.assertEqual(code, 1)
        self.assertEqual([(r["severity"], "bold name" in r["why"]) for r in found], [("error", True)])

    def test_a_bullet_without_an_arrow(self):
        code, found = self.lessons("- **No arrow:** a check ran on a copy; check the real thing.")
        self.assertEqual(code, 1)
        self.assertIn("no '→'", found[0]["why"])

    def test_a_bullet_without_its_rule(self):
        code, found = self.lessons("- **No rule:** a check ran on a copy. →")
        self.assertEqual(code, 1)
        self.assertIn("the rule is missing", found[0]["why"])

    def test_nothing_between_the_name_and_the_arrow_is_a_warning(self):
        code, found = self.lessons("- **The confident empty report:** → Ask again.")
        self.assertEqual(code, 0)
        self.assertEqual([r["severity"] for r in found], ["warning"])

    def test_a_star_bullet_is_a_list_item_too(self):
        code, found = self.lessons("* **Star:** a check ran on a copy. → Check the real thing.")
        self.assertEqual(code, 1)

    def test_paragraphs_headings_and_wrapped_bullets_pass(self):
        self.book({"sample": GOOD})
        _, found, _ = self.lint()
        self.assertEqual(self.problems(found, "lessons"), [])


class Words(Rulebook):
    def test_over_the_limit_is_a_warning_not_an_error(self):
        self.book({"sample": GOOD})
        code, found, _ = self.lint("--max-words", "50")
        warnings = self.problems(found, "words")
        self.assertEqual(code, 0)
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["severity"], "warning")
        self.assertEqual(warnings[0]["why"].split()[0], str(len(GOOD.split())))  # counted like wc -w

    def test_the_prompt_block_is_counted(self):
        self.book({"sample": GOOD})
        _, found, _ = self.lint()
        block = GOOD.split("```text\n", 1)[1].split("```", 1)[0]
        self.assertIn(f", {len(block.split())} in the prompt block", found[-1]["why"])


class Table(Rulebook):
    def test_a_row_the_table_does_not_link(self):
        self.book({"sample": GOOD, "other": GOOD}, table=["sample"])
        code, found, _ = self.lint()
        errors = self.problems(found, "table")
        self.assertEqual(code, 1)
        self.assertEqual([(e["path"], "no row" in e["why"]) for e in errors], [("agents/roles/other.md", True)])

    def test_a_row_linked_twice(self):
        self.book({"sample": GOOD}, table=["sample", "sample"])
        code, found, _ = self.lint()
        self.assertEqual(code, 1)
        self.assertIn("2 rows", self.problems(found, "table")[0]["why"])

    def test_a_link_to_a_missing_file(self):
        self.book({"sample": GOOD}, extra_lines=["| Group | [Gone](roles/gone.md) | For |"])
        code, found, _ = self.lint()
        errors = self.problems(found, "table")
        self.assertEqual(code, 1)
        self.assertEqual([(e["path"], e["line"]) for e in errors], [("agents/README.md", 9)])
        self.assertIn("roles/gone.md", errors[0]["why"])
        # Checking only some rows says nothing about the rest of the table.
        code, found, _ = self.lint("sample")
        self.assertEqual((code, self.problems(found)), (0, []))

    def test_no_markers(self):
        self.book({"sample": GOOD})
        self.write("agents/README.md", "# Agents\n\n| [sample](roles/sample.md) |\n")
        code, found, _ = self.lint()
        self.assertEqual(code, 1)
        self.assertIn("rows:start", self.problems(found, "table")[0]["why"])


class Private(Rulebook):
    WORD = "zanzibarquux"

    def test_a_private_word_is_reported_without_the_word(self):
        self.book({"sample": GOOD.replace("any model.", f"any model, as {self.WORD.upper()} does.")})
        words = self.write("words.txt", "# my list\n" + self.WORD + "\n")
        code, out, err = run_main(piece, ["--rulebook", self.root, "--words", words])
        found = [r for r in records(out) if r["rule"] == "private"]
        self.assertEqual(code, 1)
        self.assertEqual([(r["path"], r["line"], r["severity"]) for r in found], [("agents/roles/sample.md", 7, "error")])
        self.assertIn("list line 2", found[0]["why"])
        self.assertNotIn(self.WORD, (out + err).lower())

    def test_no_private_word(self):
        self.book({"sample": GOOD})
        words = self.write("words.txt", self.WORD + "\n")
        code, out, _ = run_main(piece, ["--rulebook", self.root, "--words", words])
        self.assertEqual(code, 0)
        self.assertEqual([r for r in records(out) if r["rule"] == "private"], [])

    def test_an_unreadable_words_file_is_bad_input(self):
        self.book({"sample": GOOD})
        code, _, err = run_main(piece, ["--rulebook", self.root, "--words", os.path.join(self.root, "missing.txt")])
        self.assertEqual(code, 4)
        self.assertIn("scan-for-secrets failed", err)


class CommandLine(Rulebook):
    def test_text_format(self):
        self.book({"sample": GOOD.replace("{WORKSPACE}.", "{WORKSPACE} by {TIME}.")})
        code, out, err = self.lint("--format", "text")
        lines = out.splitlines()
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 3)   # the info record, the error, the summary
        self.assertRegex(lines[0], r"^agents/roles/sample\.md:19: info words: \d+ words in the file")
        self.assertRegex(lines[1], r"^agents/roles/sample\.md:20: error slots: \{TIME\} is used")
        self.assertRegex(lines[-1], r"^1 row\(s\) checked: 1 error\(s\), 0 warning\(s\), 1 info; errors by rule: slots 1$")
        self.assertEqual(err, "")

    def test_a_row_by_name_or_path(self):
        self.book({"sample": GOOD, "other": GOOD.replace("Report, in", "Say, in")})
        for given in ("sample", "agents/roles/sample.md", os.path.join(self.root, "agents", "roles", "sample.md")):
            with self.subTest(given=given):
                code, found, _ = self.lint(given)
                self.assertEqual(code, 0)
                self.assertEqual({r["path"] for r in found}, {"agents/roles/sample.md"})

    def test_bad_input(self):
        self.book({"sample": GOOD})
        self.assertEqual(self.lint("nosuchrow")[0], 4)
        with open(os.path.join(self.root, "agents", "roles", "broken.md"), "wb") as handle:
            handle.write(b"# Broken \xff\n")
        self.assertEqual(self.lint()[0], 4)
        code, _, err = run_main(piece, ["--rulebook", os.path.join(self.root, "agents")])
        self.assertEqual(code, 4)
        self.assertIn("no agents/roles folder", err)

    def test_bad_command_line(self):
        self.book({"sample": GOOD})
        self.assertEqual(self.lint("--max-words", "0")[0], 2)
        self.assertEqual(self.lint("--no-such-option")[0], 2)


class RealRulebook(unittest.TestCase):
    """The real rulebook, run the way a person runs it: it executes and reports in the documented shape."""

    def run_piece(self, *args):
        argv = [sys.executable, "-I", os.path.join(COMPONENTS, "role-lint.py")] + list(args)
        return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", check=False)

    def test_runs_and_reports_in_the_documented_shape(self):
        done = self.run_piece()
        self.assertIn(done.returncode, (0, 1), done.stderr)
        found = [json.loads(line) for line in done.stdout.splitlines()]
        roles = os.path.join(os.path.dirname(TOOLBOX), "agents", "roles")
        rows = [name for name in os.listdir(roles) if name.endswith(".md") and not name.startswith("_")]
        for record in found:
            self.assertEqual(list(record), FIELDS)
            self.assertIn(record["rule"], RULES)
            self.assertIn(record["severity"], ("error", "warning", "info"))
            self.assertIsInstance(record["line"], int)
        # Rows can be added while this runs; at least every row seen before it has its info record.
        self.assertGreaterEqual(sum(1 for r in found if r["severity"] == "info"), len(rows) - 2)
        self.assertEqual(done.returncode == 1, any(r["severity"] == "error" for r in found))
        self.assertRegex(done.stderr, r"^\d+ row\(s\) checked: \d+ error\(s\), \d+ warning\(s\), \d+ info")

    def test_text_format_ends_with_the_summary(self):
        done = self.run_piece("--format", "text")
        self.assertIn(done.returncode, (0, 1), done.stderr)
        self.assertRegex(done.stdout.splitlines()[-1], r"^\d+ row\(s\) checked: ")


if __name__ == "__main__":
    unittest.main()
