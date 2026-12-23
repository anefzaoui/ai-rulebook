"""Tests for scan-control-chars. Invisible characters are written as escapes (chr(...)), so this
file stays plain ASCII and holds nothing invisible itself."""
import os
import tempfile
import unittest

from helpers import FakeRun, GitRepos, load_piece, records, run_main

piece = load_piece("scan-control-chars")


def kinds(text, line=2):
    return [(found["kind"], found["code"]) for found in piece.findings_in_line("f", line, text)]


class Characters(unittest.TestCase):
    def test_ordinary_text_and_tabs_are_fine(self):
        self.assertEqual(kinds("plain\ttext, caf" + chr(0xE9)), [])

    def test_escape_and_bell(self):
        self.assertEqual(kinds("a" + chr(0x1B) + "[31m"), [("control character", "U+001B")])
        self.assertEqual(kinds(chr(7)), [("control character", "U+0007")])

    def test_bidirectional_override(self):
        self.assertEqual(kinds("x" + chr(0x202E) + "y"), [("bidirectional control", "U+202E")])
        self.assertEqual(kinds(chr(0x2066)), [("bidirectional control", "U+2066")])

    def test_zero_width_space_but_not_joiners(self):
        self.assertEqual(kinds("a" + chr(0x200B) + "b"), [("zero-width character", "U+200B")])
        self.assertEqual(kinds("a" + chr(0x200D) + "b" + chr(0x200C)), [])

    def test_byte_order_mark_only_at_the_very_start(self):
        self.assertEqual(kinds(chr(0xFEFF) + "x", line=1), [])
        self.assertEqual(kinds(chr(0xFEFF) + "x", line=2), [("byte-order mark inside the text", "U+FEFF")])

    def test_column_is_reported(self):
        found = list(piece.findings_in_line("f", 1, "abc" + chr(0x1B)))
        self.assertEqual(found[0]["column"], 4)


class CommandLine(unittest.TestCase):
    def test_file_with_a_hidden_override(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "brief.md")
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("line one\nsay " + chr(0x202E) + "hello\n")
            code, out, _ = run_main(piece, [path])
            self.assertEqual(code, 1)
            self.assertEqual(records(out)[0]["line"], 2)
            self.assertEqual(records(out)[0]["code"], "U+202E")
            code, out, err = run_main(piece, [path, "--format", "text"])
            self.assertIn(":2:5: bidirectional control U+202E", out)
        finally:
            os.remove(path)
            os.rmdir(folder)

    def test_a_form_feed_in_a_diff_is_reported_where_it_is(self):
        # The form feed used to end the line it is on, so it was never seen and the next numbers were off.
        repos, here = GitRepos(), os.getcwd()
        try:
            repos.commit({"brief.md": "one\n"}, "start")
            repos.commit({"brief.md": "one\nC:" + chr(0x0C) + "iles\nsay " + chr(0x202E) + "hello\n"}, "a change")
            os.chdir(repos.checkout)
            _, out, _ = run_main(piece, ["--diff", "HEAD~1...HEAD"])
            self.assertEqual([(found["line"], found["column"], found["code"]) for found in records(out)],
                             [(2, 3, "U+000C"), (3, 5, "U+202E")])
        finally:
            os.chdir(here)
            repos.cleanup()

    def test_a_name_stays_on_its_own_line_in_text(self):
        diff = ('diff --git a/x b/x\n--- /dev/null\n+++ "b/a\\n::error::b.txt"\n@@ -0,0 +1 @@\n+x'
                + chr(0x202E) + "\n")
        _, out, _ = run_main(piece, ["--diff", "main...HEAD", "--format", "text"], FakeRun({("git", "diff"): diff}))
        self.assertEqual(out, "a\\n::error::b.txt:1:2: bidirectional control U+202E\n")


if __name__ == "__main__":
    unittest.main()
