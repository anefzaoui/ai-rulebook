"""Tests for pr-wait-state. GitHub is faked; no network."""
import unittest

from helpers import FakeRun, fake_pull, gh_get, load_piece, run_main

piece = load_piece("pr-wait-state")


class PrWaitState(unittest.TestCase):
    def test_answers(self):
        self.assertIsNone(piece.answer_for("open", "merged"))
        self.assertEqual(piece.answer_for("merged", "merged"), 0)
        self.assertEqual(piece.answer_for("closed", "merged"), 1)
        self.assertEqual(piece.answer_for("closed", "not-open"), 0)
        self.assertEqual(piece.answer_for("merged", "closed"), 1)

    def test_already_merged_returns_at_once(self):
        runner = FakeRun({gh_get("repos/owner/repo/pulls/4"): fake_pull(4, "a" * 40, state="closed", merged=True)})
        self.assertEqual(run_main(piece, ["4", "--repo", "owner/repo"], runner)[0], 0)

    def test_timeout_while_open(self):
        runner = FakeRun({gh_get("repos/owner/repo/pulls/4"): fake_pull(4, "a" * 40)})
        self.assertEqual(run_main(piece, ["4", "--repo", "owner/repo", "--timeout", "0"], runner)[0], 3)


if __name__ == "__main__":
    unittest.main()
