"""Tests for keep-both-sides. Pure text and temporary files; git only on temporary repositories
(the format-migration checks read a real merge's stages); no network."""
import os
import subprocess
import tempfile
import unittest

from helpers import GitRepos, load_piece, run_main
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


NL = "\n"


class FormatMigration(unittest.TestCase):
    """A real merge in a temporary repository: the base branch moved its changelog to one file per
    entry and left a note; a branch from before still added a line to the old file."""

    HEAD = "## [Unreleased]" + NL + NL
    OLD = "# Changelog" + NL + NL + HEAD + "".join(f"- entry {n}" + NL for n in range(30))

    def setUp(self):
        self.repos = GitRepos()
        self.addCleanup(self.repos.cleanup)
        self.path = os.path.join(self.repos.checkout, "CHANGELOG.md")
        self.repos.commit({"CHANGELOG.md": self.OLD}, "old format")

    def merge(self, main_text, topic_text):
        self.repos.commit({"CHANGELOG.md": topic_text}, "topic", branch="topic", start="main")
        self.repos.commit({"CHANGELOG.md": main_text}, "main", branch="main")
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "topic")
        subprocess.run(["git", "-C", self.repos.checkout, "merge", "--no-edit", "main"], capture_output=True)
        with open(self.path, encoding="utf-8") as handle:
            return handle.read()

    def with_line(self, line):
        return self.OLD.replace(self.HEAD, self.HEAD + line + NL)

    def test_a_rewritten_side_is_refused_and_the_file_left_alone(self):
        migrated = "# Changelog" + NL + NL + self.HEAD + "Entries now live in changes/." + NL
        conflicted = self.merge(migrated, self.with_line("- mine"))
        code, out, _ = run_main(piece, [self.path, "--apply"])
        self.assertEqual(code, 1, out)
        self.assertIn("their side removed 30 of the merge base's lines", out)
        self.assertIn("append-only-format-migration", out)
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), conflicted)

    def test_the_marker_on_one_side_is_refused(self):
        self.merge(self.with_line("Entries now live in changes/."), self.with_line("- mine"))
        code, out, _ = run_main(piece, [self.path, "--migration-marker", "Entries now live in changes/"])
        self.assertEqual(code, 1, out)
        self.assertIn("their side holds the migration marker", out)

    def test_both_sides_appending_still_resolves(self):
        self.merge(self.with_line("- theirs"), self.with_line("- ours"))
        code, out, _ = run_main(piece, [self.path, "--apply", "--migration-marker", "Entries now live"])
        self.assertEqual(code, 0, out)
        with open(self.path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("- ours" + NL + "- theirs" + NL, text)
        self.assertIn("- entry 29" + NL, text)


if __name__ == "__main__":
    unittest.main()
