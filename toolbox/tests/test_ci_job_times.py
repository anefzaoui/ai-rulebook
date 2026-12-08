"""Tests for ci-job-times. GitHub is faked (helpers.FakeRun); no network."""
import unittest

from helpers import FakeRun, gh_get, load_piece, records, run_main

piece = load_piece("ci-job-times")
JOB = {"name": "build", "labels": ["ubuntu-latest"], "started_at": "2026-01-01T10:00:00Z",
       "completed_at": "2026-01-01T10:12:30Z",
       "steps": [{"name": "Setup", "started_at": "2026-01-01T10:00:00Z", "completed_at": "2026-01-01T10:00:10Z"},
                 {"name": "Test", "started_at": "2026-01-01T10:00:10Z", "completed_at": "2026-01-01T10:12:10Z"}]}


class CiJobTimes(unittest.TestCase):
    def test_minutes_and_slow_steps_only(self):
        fake = FakeRun({gh_get("repos/owner/repo/actions/runs/4/jobs?per_page=100"): [JOB]})
        code, out, _ = run_main(piece, ["--run", "4", "--repo", "owner/repo"], fake)
        job = records(out)[0]
        self.assertEqual(job["minutes"], 12.5)
        self.assertEqual(job["steps"], [{"name": "Test", "minutes": 12.0}])

    def test_workflow_by_file_name(self):
        fake = FakeRun({
            gh_get("repos/owner/repo/actions/workflows?per_page=100"): [{"id": 77, "name": "CI", "path": ".github/workflows/ci.yml"}],
            gh_get("repos/owner/repo/actions/workflows/77/runs?status=success&per_page=1"): {"workflow_runs": [{"id": 4}]},
            gh_get("repos/owner/repo/actions/runs/4/jobs?per_page=100"): [JOB]})
        code, out, _ = run_main(piece, ["--workflow", "ci.yml", "--repo", "owner/repo", "--format", "text"], fake)
        self.assertIn("12.5 min  build", out)

    def test_unknown_workflow(self):
        fake = FakeRun({gh_get("repos/owner/repo/actions/workflows?per_page=100"): []})
        self.assertEqual(run_main(piece, ["--workflow", "nope", "--repo", "owner/repo"], fake)[0], 4)


if __name__ == "__main__":
    unittest.main()
