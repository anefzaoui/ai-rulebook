"""Tests for ci-queue. GitHub is faked (helpers.FakeRun); no network."""
import unittest

from helpers import FakeRun, fake_run, gh_get, load_piece, records, run_main

piece = load_piece("ci-queue")


def answers(by_status):
    return {gh_get(f"repos/owner/repo/actions/runs?status={status}&per_page=100"): by_status.get(status, [])
            for status in piece.UNFINISHED_STATUSES}


class CiQueue(unittest.TestCase):
    def test_every_status_once_per_run(self):
        run = fake_run(3, "a" * 40, status="queued", conclusion=None)
        fake = FakeRun(answers({"queued": [run], "in_progress": [run], "waiting": [fake_run(4, "b" * 40, status="waiting", conclusion=None)]}))
        code, out, _ = run_main(piece, ["--repo", "owner/repo"], fake)
        self.assertEqual([r["id"] for r in records(out)], [3, 4])

    def test_text_groups_by_branch(self):
        fake = FakeRun(answers({"queued": [fake_run(3, "a" * 40, status="queued", conclusion=None, branch="x"),
                                           fake_run(5, "a" * 40, status="queued", conclusion=None, branch="x")]}))
        code, out, _ = run_main(piece, ["--repo", "owner/repo", "--format", "text"], fake)
        self.assertIn("2 unfinished run(s) on 1 branch(es): 2 queued", out)
        self.assertIn("x: 2 queued; runs 3 5", out)

    def test_text_counts_waiting_and_running_runs(self):
        fake = FakeRun(answers({"queued": [fake_run(3, "a" * 40, status="queued", conclusion=None, branch="x")],
                                "in_progress": [fake_run(4, "b" * 40, status="in_progress", conclusion=None, branch="y"),
                                                fake_run(5, "c" * 40, status="in_progress", conclusion=None, branch="y")]}))
        code, out, _ = run_main(piece, ["--repo", "owner/repo", "--format", "text"], fake)
        self.assertEqual(out.splitlines()[0], "3 unfinished run(s) on 2 branch(es): 2 in_progress, 1 queued")


if __name__ == "__main__":
    unittest.main()
