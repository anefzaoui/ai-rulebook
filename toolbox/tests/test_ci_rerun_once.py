"""Tests for ci-rerun-once. GitHub is faked (helpers.FakeRun); no network."""
import unittest

from helpers import FakeRun, fake_run, gh_get, load_piece, run_main

piece = load_piece("ci-rerun-once")
SHA = "1" * 40
RERUN = ("gh", "api", "-X", "POST", "repos/owner/repo/actions/runs/5/rerun-failed-jobs")


def fake_with(**run_fields):
    return FakeRun({gh_get("repos/owner/repo/actions/runs/5"): fake_run(5, SHA, **run_fields), RERUN: ""})


class CiRerunOnce(unittest.TestCase):
    def test_dry_run_changes_nothing(self):
        fake = fake_with(conclusion="failure")
        code, out, _ = run_main(piece, ["--run", "5", "--repo", "owner/repo"], fake)
        self.assertEqual(code, 0)
        self.assertIn("would rerun", out)
        self.assertFalse(fake.called(*RERUN))

    def test_apply_reruns_first_attempt(self):
        fake = fake_with(conclusion="failure")
        run_main(piece, ["--run", "5", "--repo", "owner/repo", "--apply"], fake)
        self.assertTrue(fake.called(*RERUN))

    def test_second_attempt_passing_or_running_are_refused(self):
        for fields in ({"conclusion": "failure", "attempt": 2}, {"conclusion": "success"},
                       {"status": "in_progress", "conclusion": None}):
            fake = fake_with(**fields)
            code, out, _ = run_main(piece, ["--run", "5", "--repo", "owner/repo", "--apply"], fake)
            self.assertEqual(code, 1, fields)
            self.assertFalse(fake.called(*RERUN))


if __name__ == "__main__":
    unittest.main()
