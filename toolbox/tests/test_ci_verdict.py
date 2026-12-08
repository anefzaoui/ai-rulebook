"""Tests for ci-verdict. GitHub is faked (helpers.FakeRun); no network."""
import unittest

from helpers import FakeRun, fake_run, gh_get, lines_of, load_piece, records, run_main
from lib import common

piece = load_piece("ci-verdict")
SHA = "d" * 40
ARGS = ["--repo", "owner/repo"]


def records_of(*raw_runs):
    return lines_of([common.run_record(raw) for raw in raw_runs])


def jobs_answer(run_id, jobs):
    return {gh_get(f"repos/owner/repo/actions/runs/{run_id}/jobs?per_page=100"): jobs}


class CiVerdict(unittest.TestCase):
    def test_green(self):
        code, out, _ = run_main(piece, ARGS, FakeRun({}), records_of(fake_run(1, SHA), fake_run(2, SHA, "Lint", conclusion="skipped")))
        self.assertEqual((code, records(out)[0]["verdict"]), (0, "green"))

    def test_no_runs_is_not_green(self):
        code, out, _ = run_main(piece, ARGS, FakeRun({}), "")
        self.assertEqual((code, records(out)[0]["verdict"]), (3, "none"))

    def test_running_or_waiting_for_approval_is_pending(self):
        stdin = records_of(fake_run(1, SHA, status="in_progress", conclusion=None),
                           fake_run(2, SHA, "Lint", conclusion="action_required"))
        code, out, _ = run_main(piece, ARGS, FakeRun({}), stdin)
        verdict = records(out)[0]
        self.assertEqual((code, verdict["verdict"]), (3, "pending"))
        self.assertIn("Lint: waiting for approval", verdict["waiting"])

    def test_expected_workflow_missing_is_pending(self):
        code, out, _ = run_main(piece, ARGS + ["--expect", "Deploy"], FakeRun({}), records_of(fake_run(1, SHA)))
        self.assertEqual(records(out)[0]["waiting"], ["Deploy: no run yet"])

    def test_red_lists_failed_jobs(self):
        fake = FakeRun(jobs_answer(1, [{"name": "test", "conclusion": "failure"}, {"name": "build", "conclusion": "success"}]))
        code, out, _ = run_main(piece, ARGS, fake, records_of(fake_run(1, SHA, conclusion="failure")))
        self.assertEqual(code, 1)
        self.assertEqual(records(out)[0]["failing"], [{"workflow": "CI", "run": 1, "job": "test"}])

    def test_allowed_red_needs_a_reason_and_is_echoed(self):
        fake = FakeRun(jobs_answer(1, [{"name": "test", "conclusion": "failure"}]))
        code, out, _ = run_main(piece, ARGS + ["--allow-red", "CI / test=traced to the base"], fake,
                                records_of(fake_run(1, SHA, conclusion="failure")))
        verdict = records(out)[0]
        self.assertEqual((code, verdict["verdict"]), (0, "green"))
        self.assertEqual(verdict["allowed"][0]["reason"], "traced to the base")
        self.assertEqual(run_main(piece, ARGS + ["--allow-red", "test="], fake, "")[0], 4)

    def test_whole_workflow_allowed_when_it_has_no_jobs(self):
        fake = FakeRun(jobs_answer(1, []))
        code, out, _ = run_main(piece, ARGS + ["--allow-red", "Triage=bot, fails everywhere"], fake,
                                records_of(fake_run(1, SHA, "Triage", conclusion="startup_failure")))
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
