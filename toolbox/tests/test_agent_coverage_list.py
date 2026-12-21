"""Tests for coverage_list.py, the list a swarm's runner keeps of what a review must touch."""
import json
import os
import unittest

from agent_testkit import AgentCase

import coverage_list  # noqa: E402  (the agent's own part, on the path agent_testkit set)
from safety import Folder, Usage  # noqa: E402


class ReadingADiff(unittest.TestCase):
    def test_paths_of_every_kind_of_change(self):
        diff = "\n".join([
            "diff --git a/a.py b/a.py", "--- a/a.py", "+++ b/a.py", "@@ -1,2 +1,2 @@", " x = 1",
            "--- not a header, a removed line", "+++ not a header, an added line",
            "diff --git a/old name.py b/new name.py", "similarity index 100%", "rename from old name.py",
            "rename to new name.py",
            "diff --git a/logo.png b/logo.png", "Binary files a/logo.png and b/logo.png differ",
            "diff --git a/gone.py b/gone.py", "deleted file mode 100644", "--- a/gone.py", "+++ /dev/null",
            "@@ -1 +0,0 @@", "-def gone(): pass",
            'diff --git "a/caf\\303\\251.txt" "b/caf\\303\\251.txt"', '--- "a/caf\\303\\251.txt"',
            '+++ "b/caf\\303\\251.txt"', "@@ -0,0 +1 @@", "+x"])
        changes = coverage_list.read_diff(diff)
        self.assertEqual([change["path"] for change in changes],
                         ["a.py", "new name.py", "logo.png", "gone.py", "caf\u00e9.txt"])
        self.assertEqual(changes[0]["lines"], [(2, "-- not a header, a removed line"),
                                               (2, "++ not a header, an added line")])

    def test_a_plain_diff_without_git_headers(self):
        diff = "--- a/one.py\t2026-01-01\n+++ b/one.py\t2026-01-02\n@@ -1 +1 @@\n-a\n+b\n--- a/two.py\n+++ b/two.py\n@@ -1 +1 @@\n-a\n+b\n"
        self.assertEqual([change["path"] for change in coverage_list.read_diff(diff)], ["one.py", "two.py"])


class Names(unittest.TestCase):
    def test_the_name_a_line_defines(self):
        for line, name in {"def add(a, b):": "add", "    async def go(self):": "go", "pub(crate) const fn size() {": "size",
                           "func (s *Server) Listen(port int) error {": "Listen", "export default class Cart {": "Cart",
                           "export const total = (a) => a": "total", "pub enum Kind {": "Kind",
                           "    const local = 1": None, "    return add(1, 2)": None, "# def old(): gone": None,
                           "the class of 1999": None}.items():
            with self.subTest(line):
                self.assertEqual(coverage_list.defined(line), name)

    def test_a_changed_line_belongs_to_the_function_around_it(self):
        text = "class Cart:\n    size = 1\n\n    def total(self):\n        x = 1\n        return x\n\n\nLIMIT = 2\n"
        change = lambda number, line: [{"path": "cart.py", "lines": [(number, line)]}]  # noqa: E731
        names = lambda number, line: coverage_list.changed_names(change(number, line), {"cart.py": text})  # noqa: E731
        self.assertEqual(names(6, "        return x"), ["total"])
        self.assertEqual(names(2, "    size = 1"), ["Cart"])
        self.assertEqual(names(9, "LIMIT = 2"), [])
        self.assertEqual(names(4, "    def __init__(self):"), ["Cart"])  # called by the class's name
        self.assertEqual(names(4, "    def amount(self):"), ["amount"])  # a removed name: its callers break


class TheList(AgentCase):
    def build(self, files, names=("add",), records=()):
        for path, text in files.items():
            self.write(os.path.join(self.workspace, path), text)
        change = {"path": "calc.py", "lines": [(1, f"def {name}():") for name in names]}
        return coverage_list.CoverageList(Folder(self.workspace), files, [change], list(records))

    def what(self, listed):
        return [item["what"] for item in listed.items]

    def test_a_call_counts_before_a_mere_mention_and_a_longer_word_is_not_a_mention(self):
        listed = self.build({"calc.py": "def add():\n", "a.py": "from calc import add\nx = add()\n",
                             "b.py": "from calc import add\n", "c.py": "address = padded_add()\n"})
        self.assertEqual(self.what(listed), ["changed file calc.py", "a.py:2 uses add", "b.py:1 uses add"])

    def test_prose_is_not_searched_for_callers(self):
        listed = self.build({"calc.py": "def add():\n", "guide.md": "you add a row, or call add()\n", "a.py": "add()\n"})
        self.assertEqual(self.what(listed), ["changed file calc.py", "a.py:1 uses add"])

    def test_every_member_gets_some_of_each_kind(self):
        texts = {"x.py": "def add():\n", "y.py": "y\n", "z.py": "z\n", "a.py": "add()\n", "b.py": "add()\n", "c.py": "add()\n"}
        for path, text in texts.items():
            self.write(os.path.join(self.workspace, path), text)
        changes = [{"path": path, "lines": [(1, "def add():")]} for path in ("x.py", "y.py", "z.py")]
        listed = coverage_list.CoverageList(Folder(self.workspace), texts, changes, [{"items": ["one", "two", "three"]}])
        for seat in range(3):
            self.assertEqual({item["kind"] for item in listed.share(2, seat, 3)}, set(coverage_list.KINDS), seat)

    def test_calls_and_rare_names_come_first_and_changed_files_last(self):
        listed = self.build({"calc.py": "rare()\n", "a.py": "wide\n", "b.py": "wide()\n", "c.py": "wide()\n",
                             "d.py": "rare()\n"}, names=("wide", "rare"))
        self.assertEqual(self.what(listed)[1:], ["d.py:1 uses rare", "b.py:1 uses wide", "c.py:1 uses wide",
                                                 "a.py:1 uses wide", "calc.py:1 uses rare"])

    def test_the_search_is_bounded_and_says_what_it_left_out(self):
        many = {f"m{n:02}.py": "new()\n" for n in range(coverage_list.COMMON + 1)}
        listed = self.build({"calc.py": "x\n", **many}, names=("new", "go"))
        self.assertEqual(self.what(listed), ["changed file calc.py"])
        self.assertIn("Callers not searched for, the name is too common or too short: go, new.", listed.notes)
        names = [f"name{n}" for n in range(coverage_list.NAMES + 2)]
        text = "".join(f"{name}()\n" for name in names)
        listed = self.build({"calc.py": "x\n", "u1.py": text, "u2.py": text}, names=names)
        self.assertEqual(sum("uses" in what for what in self.what(listed)), coverage_list.CALLERS)
        self.assertIn("2 changed name(s) were not searched for: the most is 30.", listed.notes)
        self.assertIn("20 caller(s) were found but not listed: the most is 40.", listed.notes)

    def test_a_caller_is_covered_by_the_line_that_uses_the_name_not_by_any_line_of_its_file(self):
        listed = self.build({"calc.py": "x\n", "a.py": "import os\nx = add()\n"})
        caller = listed.items[1]
        quote = lambda start, end, text: {"id": 1, "body": "", "verified": True, "quotes": [  # noqa: E731
            {"file": "a.py", "start_line": start, "end_line": end, "text": text}]}
        listed.take(quote(1, 1, "import os"))
        self.assertIsNone(caller["by"])
        listed.take(quote(1, 2, "import os"))  # a range over the line, whose text leaves it out
        self.assertIsNone(caller["by"])
        listed.take({**quote(2, 2, "x = add()"), "verified": False})
        self.assertIsNone(caller["by"])
        listed.take(quote(2, 2, "x = add()"))
        self.assertEqual(caller["by"], 1)

    def test_a_review_item_needs_its_id_and_a_quote_of_its_own(self):
        records = [{"section": "S", "triggered_by": ["calc.py"], "items": ["one", "two"]}]
        listed = self.build({"calc.py": "x\n", "a.py": "y\n"}, names=(), records=records)
        quote = lambda file: {"file": file, "start_line": 1, "end_line": 1, "text": "x"}  # noqa: E731
        state = lambda: [item["by"] for item in listed.items if item["kind"] == "review item"]  # noqa: E731
        listed.take({"id": 1, "body": "looks fine", "verified": True, "quotes": [quote("calc.py")]})
        listed.take({"id": 2, "body": "R1 holds", "verified": True, "quotes": [quote("a.py")]})  # not a file it is about
        self.assertEqual(state(), [None, None])
        listed.take({"id": 3, "body": "R1 and R2 hold", "verified": True, "quotes": [quote("calc.py")]})
        self.assertEqual(state(), [3, None])  # one quote, one item

    def test_a_heading_missing_from_the_review_file_is_said(self):
        listed = self.build({"calc.py": "x\n"}, names=(), records=[
            {"section": "Gone", "triggered_by": ["calc.py"], "items": [], "found": False}])
        self.assertIn("The review file has no heading 'Gone': its items are missing here.", listed.notes)

    def test_reading_review_records(self):
        self.assertEqual(coverage_list.read_records('{"items": ["one"]}\n\n'), [{"items": ["one"]}])
        for bad in ("[1]", '{"items": "one"}', '{"items": ["one"], "triggered_by": "calc.py"}', "- [ ] one"):
            with self.subTest(bad):
                with self.assertRaises(Usage):
                    coverage_list.read_records(bad)

    def test_an_item_moves_to_another_member_when_it_stays_open(self):
        listed = self.build({"calc.py": "x\n", "a.py": "add()\n", "b.py": "add()\n"})
        shares = lambda number: [[item["id"] for item in listed.share(number, seat, 2)] for seat in (0, 1)]  # noqa: E731
        second, third = shares(2), shares(3)
        self.assertEqual(sorted(sum(second, [])), ["C1", "C2", "F1"])
        self.assertEqual(second, third[::-1])

    def test_names_in_the_list_cannot_carry_control_characters_to_a_terminal(self):
        change = {"path": "a" + chr(27) + "[2J.py", "lines": []}
        listed = coverage_list.CoverageList(Folder(self.workspace), {}, [change], [])
        self.assertNotIn(chr(27), json.dumps(listed.record()) + "\n".join(listed.report()))


if __name__ == "__main__":
    unittest.main()
