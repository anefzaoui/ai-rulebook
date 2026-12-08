"""Tests for close-superseded. GitHub is faked; no network."""
import unittest

from helpers import FakeRun, fake_pull, gh_get, load_piece, run_main

piece = load_piece("close-superseded")
COMMENT = ("gh", "api", "-X", "POST", "repos/owner/repo/issues/1/comments")
CLOSE = ("gh", "api", "-X", "PATCH", "repos/owner/repo/pulls/1")


def fake(new_merged):
    return FakeRun({gh_get("repos/owner/repo/pulls/2"): fake_pull(2, "a" * 40, state="closed" if new_merged else "open", merged=new_merged),
                    gh_get("repos/owner/repo/pulls/1"): fake_pull(1, "b" * 40), COMMENT: {}, CLOSE: {}})


class CloseSuperseded(unittest.TestCase):
    def test_closes_only_after_the_replacement_merged(self):
        runner = fake(new_merged=False)
        code, out, _ = run_main(piece, ["2:1", "--repo", "owner/repo", "--apply"], runner)
        self.assertEqual(code, 1)
        self.assertFalse(runner.called(*CLOSE))
        runner = fake(new_merged=True)
        code, out, _ = run_main(piece, ["2:1", "--repo", "owner/repo", "--apply"], runner)
        self.assertEqual(code, 0)
        self.assertTrue(runner.called(*COMMENT) and runner.called(*CLOSE))

    def test_dry_run(self):
        runner = fake(new_merged=True)
        code, out, _ = run_main(piece, ["2:1", "--repo", "owner/repo"], runner)
        self.assertIn("would comment and close", out)
        self.assertFalse(runner.called("gh", "api", "-X", "PATCH"))

    def test_bad_pair(self):
        self.assertEqual(run_main(piece, ["2-1"], FakeRun({}))[0], 4)


if __name__ == "__main__":
    unittest.main()
