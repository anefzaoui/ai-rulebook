"""Tests for ci-failed-jobs. GitHub is faked (helpers.FakeRun); no network."""
import unittest

from helpers import FakeRun, fake_run, gh_get, lines_of, load_piece, records, run_main
from lib import common

piece = load_piece("ci-failed-jobs")
SHA = "f" * 40
JOBS = gh_get("repos/owner/repo/actions/runs/1/jobs?per_page=100")


class CiFailedJobs(unittest.TestCase):
    def test_failed_jobs_and_their_failed_steps(self):
        fake = FakeRun({JOBS: [
            {"id": 7, "name": "test", "status": "completed", "conclusion": "failure", "html_url": "u",
             "steps": [{"name": "Checkout", "conclusion": "success"}, {"name": "Run tests", "conclusion": "failure"}]},
            {"id": 8, "name": "lint", "status": "completed", "conclusion": "success", "steps": []}]})
        stdin = lines_of([common.run_record(fake_run(1, SHA, conclusion="failure"))])
        code, out, _ = run_main(piece, ["--repo", "owner/repo"], fake, stdin)
        self.assertEqual(code, 1)
        self.assertEqual([(r["job_id"], r["failed_steps"]) for r in records(out)], [(7, ["Run tests"])])

    def test_passing_runs_cost_no_call(self):
        fake = FakeRun({})
        stdin = lines_of([common.run_record(fake_run(1, SHA))])
        self.assertEqual(run_main(piece, ["--repo", "owner/repo"], fake, stdin)[0], 0)
        self.assertEqual(fake.calls, [])

    def test_a_running_run_lists_the_jobs_that_already_failed(self):
        # Seen on a real run: two jobs had failed while the others still ran, and nothing was
        # listed until the whole run ended.
        fake = FakeRun({JOBS: [
            {"id": 7, "name": "actions", "status": "completed", "conclusion": "failure", "steps": []},
            {"id": 8, "name": "rust", "status": "in_progress", "conclusion": None, "steps": []}]})
        stdin = lines_of([common.run_record(fake_run(1, SHA, status="in_progress", conclusion=None))])
        code, out, _ = run_main(piece, ["--repo", "owner/repo"], fake, stdin)
        self.assertEqual(code, 1)
        self.assertEqual([r["job_id"] for r in records(out)], [7])

    def test_a_running_run_with_no_failure_yet_lists_nothing(self):
        fake = FakeRun({JOBS: [{"id": 8, "name": "rust", "status": "in_progress", "conclusion": None}]})
        stdin = lines_of([common.run_record(fake_run(1, SHA, status="in_progress", conclusion=None))])
        self.assertEqual(run_main(piece, ["--repo", "owner/repo"], fake, stdin)[:2], (0, ""))

    def test_failed_run_without_jobs_is_one_whole_run_record(self):
        fake = FakeRun({JOBS: [], gh_get("repos/owner/repo/actions/runs/1"): fake_run(1, SHA, conclusion="startup_failure")})
        code, out, _ = run_main(piece, ["--run", "1", "--repo", "owner/repo"], fake)
        self.assertEqual(records(out)[0]["job_id"], None)
        self.assertIn("startup_failure", records(out)[0]["job"])


if __name__ == "__main__":
    unittest.main()
