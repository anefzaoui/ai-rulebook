"""Tests for ci-approve-for-commit. GitHub is faked (helpers.FakeRun); no network."""
import unittest

from helpers import FakeRun, fake_run, gh_get, load_piece, run_main

piece = load_piece("ci-approve-for-commit")
REVIEWED, OLDER = "a" * 40, "b" * 40
APPROVE_NEW = ("gh", "api", "-X", "POST", "repos/owner/repo/actions/runs/2/approve")
APPROVE_OLD = ("gh", "api", "-X", "POST", "repos/owner/repo/actions/runs/1/approve")


def fake():
    waiting_old = fake_run(1, OLDER, conclusion="action_required")
    waiting_new = fake_run(2, REVIEWED, conclusion="action_required")
    return FakeRun({
        gh_get(f"repos/owner/repo/actions/runs?head_sha={REVIEWED}&per_page=100"): [waiting_new, fake_run(3, REVIEWED)],
        gh_get("repos/owner/repo/actions/runs?status=action_required&per_page=100"): [waiting_old, waiting_new],
        APPROVE_NEW: "", APPROVE_OLD: ""})


class CiApproveForCommit(unittest.TestCase):
    def test_dry_run(self):
        runner = fake()
        code, out, _ = run_main(piece, [REVIEWED, "--repo", "owner/repo"], runner)
        self.assertIn("would approve run 2", out)
        self.assertIn("left alone: run 1", out)
        self.assertFalse(runner.called("gh", "api", "-X", "POST"))

    def test_apply_approves_only_the_reviewed_commit(self):
        runner = fake()
        run_main(piece, [REVIEWED, "--repo", "owner/repo", "--apply"], runner)
        self.assertTrue(runner.called(*APPROVE_NEW))
        self.assertFalse(runner.called(*APPROVE_OLD))

    def test_short_sha_is_refused(self):
        self.assertEqual(run_main(piece, ["abc1234", "--repo", "owner/repo"], fake())[0], 2)


if __name__ == "__main__":
    unittest.main()
