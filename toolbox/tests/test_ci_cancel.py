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

    def test_nothing_to_cancel_is_said(self):
        code, out, _ = run_main(piece, ["--repo", "owner/repo"], FakeRun({}), "")
        self.assertEqual((code, out.strip()), (0, "nothing to cancel"))

    def test_apply_cancels_unfinished_runs_only(self):
        fake = FakeRun({CANCEL: ""})
        run_main(piece, ["--repo", "owner/repo", "--apply"], fake, STDIN)
        self.assertEqual(fake.calls, [list(CANCEL)])

    def test_a_run_that_finished_meanwhile_is_skipped(self):
        finished = fake_run(1, "a" * 40)  # GitHub now says: completed
        fake = FakeRun({CANCEL: common.ToolError("HTTP 409: cannot cancel a completed run"),
                        ("gh", "api", "-X", "GET", "repos/owner/repo/actions/runs/1"): finished})
        code, out, _ = run_main(piece, ["--repo", "owner/repo", "--apply"], fake, STDIN)
        self.assertEqual(code, 0)
        self.assertIn("skipped run 1 CI on topic: it finished before it could be cancelled", out)

    def test_other_refusals_still_fail(self):
        unfinished = fake_run(1, "a" * 40, status="in_progress", conclusion=None)
        fake = FakeRun({CANCEL: common.ToolError("HTTP 403: no access"),
                        ("gh", "api", "-X", "GET", "repos/owner/repo/actions/runs/1"): unfinished})
        code, _, err = run_main(piece, ["--repo", "owner/repo", "--apply"], fake, STDIN)
        self.assertEqual(code, 4)
        self.assertIn("403", err)


if __name__ == "__main__":
    unittest.main()
