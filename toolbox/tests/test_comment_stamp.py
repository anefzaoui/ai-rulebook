"""Tests for comment-stamp. GitHub is faked; the two scanners run for real on a temporary file."""
import os
import tempfile
import unittest

from helpers import FakeRun, load_piece, run_main

piece = load_piece("comment-stamp")
POST = ("gh", "api", "-X", "POST", "repos/owner/repo/issues/7/comments")


class CommentStamp(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.path = os.path.join(self.folder, "stamp.md")

    def tearDown(self):
        os.remove(self.path)
        os.rmdir(self.folder)

    def stamp(self, text, *extra):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(text)
        runner = FakeRun({POST: {}})
        code, out, _ = run_main(piece, ["7", "--stamp", self.path, "--repo", "owner/repo"] + list(extra), runner)
        return code, out, runner

    def test_dry_run_shows_the_exact_comment(self):
        code, out, runner = self.stamp("**Verified:** real browser.\nNot verified: none\n", "--merged-at", "c" * 40)
        self.assertEqual(code, 0)
        self.assertIn("Merged at cccccccccccc.\n\n**Verified:** real browser.", out)
        self.assertEqual(runner.calls, [])

    def test_apply_posts(self):
        code, out, runner = self.stamp("Verified: tests only.\nNot verified: Windows.\n", "--note", "In train X.", "--apply")
        self.assertTrue(runner.called(*POST))
        body = [arg for arg in runner.calls[0] if arg.startswith("body=")][0]
        self.assertTrue(body.endswith("In train X.\n"))

    def test_missing_lines_are_refused(self):
        code, out, runner = self.stamp("Verified by me, looks fine.\n", "--apply")
        self.assertEqual(code, 1)
        self.assertIn('no line starting "Verified:"', out)
        self.assertIn('no line starting "Not verified:"', out)
        self.assertEqual(runner.calls, [])

    def test_a_secret_in_the_stamp_is_refused(self):
        token = "gh" + "p_" + "Q1w2E3r4" * 5
        code, out, runner = self.stamp(f"Verified: with {token}\nNot verified: none\n", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("GitHub token", out)
        self.assertNotIn(token, out)
        self.assertEqual(runner.calls, [])


if __name__ == "__main__":
    unittest.main()
