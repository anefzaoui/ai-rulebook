"""Tests for ci-cancel. GitHub is faked (helpers.FakeRun); no network."""
import unittest

from helpers import FakeRun, fake_run, lines_of, load_piece, run_main
from lib import common

piece = load_piece("ci-cancel")
CANCEL = ("gh", "api", "-X", "POST", "repos/owner/repo/actions/runs/1/cancel")
STDIN = lines_of([dict(common.run_record(fake_run(1, "a" * 40, status="queued", conclusion=None)), reason="replaced"),
                  common.run_record(fake_run(2, "a" * 40))])


class CiCancel(unittest.TestCase):
    def test_dry_run_prints_and_changes_nothing(self):
        fake = FakeRun({CANCEL: ""})
        code, out, _ = run_main(piece, ["--repo", "owner/repo"], fake, STDIN)
        self.assertIn("would cancel run 1 CI on topic: replaced", out)
        self.assertIn("skipped run 2", out)
        self.assertEqual(fake.calls, [])

    def test_apply_cancels_unfinished_runs_only(self):
        fake = FakeRun({CANCEL: ""})
        run_main(piece, ["--repo", "owner/repo", "--apply"], fake, STDIN)
        self.assertEqual(fake.calls, [list(CANCEL)])


if __name__ == "__main__":
    unittest.main()
