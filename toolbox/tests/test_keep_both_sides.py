"""Tests for keep-both-sides. Pure text and temporary files; no git, no network."""
import os
import tempfile
import unittest

from helpers import load_piece, run_main
from lib import common

piece = load_piece("keep-both-sides")

CONFLICTED = (
    "# Changelog\n\n## Unreleased\n"
    "<<<<<<< HEAD\n- Ours: faster start\n- Both: fixed typo\n=======\n- Theirs: new icon\n- Both: fixed typo\n"
    ">>>>>>> origin/main\n\n## 1.0\n- Old entry\n")


class Resolve(unittest.TestCase):
    def test_keeps_both_in_order_without_repeats(self):
        text, summary = piece.resolve(CONFLICTED)
        self.assertIn("- Ours: faster start\n- Both: fixed typo\n- Theirs: new icon\n\n## 1.0", text)
        self.assertEqual(summary, {"hunks": 1, "ours": 2, "theirs": 2, "dropped": 1})
        self.assertNotIn("<<<<<<<", text)

    def test_theirs_first(self):
        text, _ = piece.resolve(CONFLICTED, theirs_first=True)
        self.assertIn("- Theirs: new icon\n- Both: fixed typo\n- Ours: faster start\n", text)

    def test_list_item_already_outside_is_dropped_but_headings_are_kept(self):
        text = "### Fixed\n- Old entry\n<<<<<<< a\n### Fixed\n- Old entry\n=======\n- New\n>>>>>>> b\n"
        resolved, _ = piece.resolve(text)
        self.assertEqual(resolved, "### Fixed\n- Old entry\n### Fixed\n- New\n")

    def test_diff3_base_is_dropped_and_crlf_kept(self):
        text = "x\r\n<<<<<<< a\r\n- A\r\n||||||| base\r\n- Base\r\n=======\r\n- B\r\n>>>>>>> b\r\n"
        self.assertEqual(piece.resolve(text)[0], "x\r\n- A\r\n- B\r\n")

    def test_a_heading_underline_is_text_not_a_marker(self):
        # NEWS files often underline headings with "=" (Markdown's setext style): inside a
        # conflict, that line belongs to its side, and only git's exact "=======" splits it.
        text = ("<<<<<<< ours\nRelease 2.0\n==========\n- A\n=======\nRelease 1.9\n"
                "===========\n- B\n>>>>>>> theirs\n")
        resolved, summary = piece.resolve(text)
        self.assertEqual(resolved, "Release 2.0\n==========\n- A\nRelease 1.9\n===========\n- B\n")
        self.assertEqual(summary["hunks"], 1)

    def test_unclosed_conflict_raises(self):
        with self.assertRaises(common.ToolError):
            piece.resolve("<<<<<<< a\n- A\n=======\n- B\n")


class CommandLine(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()

    def tearDown(self):
        for name in os.listdir(self.folder):
            os.remove(os.path.join(self.folder, name))
        os.rmdir(self.folder)

    def write(self, name, text):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        return path

    def test_dry_run_does_not_write_and_apply_does(self):
        path = self.write("CHANGELOG.md", CONFLICTED)
        code, out, _ = run_main(piece, [path])
        self.assertIn("would resolve 1 hunk(s)", out)
        with open(path, encoding="utf-8") as handle:
            self.assertIn("<<<<<<<", handle.read())
        run_main(piece, [path, "--apply"])
        with open(path, encoding="utf-8") as handle:
            self.assertNotIn("<<<<<<<", handle.read())

    def test_code_files_are_refused_unless_allowed(self):
        path = self.write("main.py", "<<<<<<< a\nx = 1\n=======\nx = 2\n>>>>>>> b\n")
        code, out, _ = run_main(piece, [path, "--apply"])
        self.assertEqual(code, 1)
        self.assertIn("refused", out)
        with open(path, encoding="utf-8") as handle:
            self.assertIn("<<<<<<<", handle.read())
        self.assertEqual(run_main(piece, [path, "--allow", "main.py"])[0], 0)

    def test_one_broken_file_means_nothing_is_written(self):
        good = self.write("CHANGELOG.md", CONFLICTED)
        bad = self.write("ROADMAP.md", "<<<<<<< a\n- A\n")
        code, _, err = run_main(piece, [good, bad, "--apply"])
        self.assertEqual(code, 4)
        with open(good, encoding="utf-8") as handle:
            self.assertIn("<<<<<<<", handle.read())


if __name__ == "__main__":
    unittest.main()
