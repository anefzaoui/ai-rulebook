"""Tests for ci-stale-runs. GitHub is faked (helpers.FakeRun); no network."""
import unittest

from helpers import FakeRun, fake_pull, fake_run, gh_get, lines_of, load_piece, records, run_main
from lib import common

piece = load_piece("ci-stale-runs")
OLD, NEW = "a" * 40, "b" * 40
PULLS = gh_get("repos/owner/repo/pulls?state=open&per_page=100")


def queued(run_id, sha, **fields):
    return common.run_record(fake_run(run_id, sha, status="queued", conclusion=None, **fields))


class CiStaleRuns(unittest.TestCase):
    def setUp(self):
        self.fake = FakeRun({PULLS: [fake_pull(9, NEW, ref="topic")]})

    def picked(self, runs, extra=()):
        code, out, _ = run_main(piece, ["--repo", "owner/repo"] + list(extra), self.fake, lines_of(runs))
        return [(r["id"], r["reason"]) for r in records(out)]

    def test_replaced_head_and_closed_pull_request(self):
        got = self.picked([queued(1, OLD), queued(2, NEW), queued(3, OLD, branch="gone")])
        self.assertEqual([run_id for run_id, _ in got], [1, 3])
        self.assertIn("#9 is now at", got[0][1])
        self.assertIn("merged or closed", got[1][1])

    def test_other_events_and_kept_branches_are_never_picked(self):
        runs = [queued(1, OLD, event="push", branch="main"), queued(2, OLD, event="schedule"),
                queued(3, OLD, event="pull_request_target", branch="gone"), queued(4, OLD, branch="train")]
        self.assertEqual(self.picked(runs, ["--keep", "train"]), [])

    def test_fork_branch_with_the_same_name_is_a_different_branch(self):
        got = self.picked([queued(1, NEW, head_repo="someone/fork")])
        self.assertEqual(len(got), 1)


if __name__ == "__main__":
    unittest.main()
