"""Tests for comment-post. GitHub is faked; the two scanners run for real on a temporary file."""
import os
import shutil
import tempfile
import unittest

from helpers import FakeRun, load_piece, run_main

piece = load_piece("comment-post")
POST = ("gh", "api", "-X", "POST", "repos/owner/repo/issues/7/comments")


class CommentPost(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.path = os.path.join(self.folder, "changes.md")

    def tearDown(self):
        shutil.rmtree(self.folder)

    def post(self, text, *extra):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(text)
        runner = FakeRun({POST: {}})
        code, out, _ = run_main(piece, ["7", "--body", self.path, "--repo", "owner/repo"] + list(extra), runner)
        return code, out, runner

    def test_dry_run_shows_the_exact_comment_and_posts_nothing(self):
        code, out, runner = self.post("I renamed `x` to `count`, because two loops shared it.\n", "--note", "Pushed as abc.")
        self.assertEqual(code, 0)
        self.assertIn("would post this comment", out)
        self.assertIn("because two loops shared it.\n\nPushed as abc.\n---", out)
        self.assertEqual(runner.calls, [])

    def test_apply_posts_one_comment(self):
        code, out, runner = self.post("What changed and why.\n", "--apply")
        self.assertEqual(code, 0)
        self.assertTrue(runner.called(*POST))
        self.assertIn("body=What changed and why.\n", runner.calls[0])

    def test_an_empty_file_is_refused(self):
        code, out, runner = self.post("  \n", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("the file is empty", out)
        self.assertEqual(runner.calls, [])

    def test_a_secret_or_an_invisible_character_is_refused(self):
        token = "gh" + "p_" + "Q1w2E3r4" * 5
        code, out, runner = self.post(f"Fixed with {token}\n", "--apply")
        self.assertEqual(code, 1)
        self.assertNotIn(token, out)
        self.assertEqual(runner.calls, [])
        code, out, _ = self.post("Fixed\u202e it\n", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("scan-control-chars found", out)


if __name__ == "__main__":
    unittest.main()
