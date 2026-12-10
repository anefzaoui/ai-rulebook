"""Tests for workflow-health. GitHub is faked (helpers.FakeRun); no network."""
import datetime
import unittest
from unittest import mock

from helpers import FakeRun, fake_run, gh_get, load_piece, records, run_main
from lib import flow

piece = load_piece("workflow-health")
NOW = datetime.datetime(2026, 1, 10, 12, 0, tzinfo=datetime.timezone.utc)
WORKFLOWS = [
    {"id": 1, "name": "CI", "path": ".github/workflows/ci.yml", "state": "active"},
    {"id": 2, "name": "Release", "path": ".github/workflows/release.yml", "state": "active"},
    {"id": 3, "name": "Old", "path": ".github/workflows/old.yml", "state": "disabled_manually"},
    {"id": 4, "name": "npm in /tools", "path": "dynamic/dependabot/dependabot-updates", "state": "active"},
]


def runs_path(workflow_id, event=None, limit=20):
    path = f"repos/owner/repo/actions/workflows/{workflow_id}/runs?branch=main&status=completed&per_page={limit}"
    return gh_get(path + (f"&event={event}" if event else ""))


def run(run_id, conclusion, day, workflow="CI", event="push", branch="main"):
    raw = fake_run(run_id, f"{run_id:040d}", workflow=workflow, conclusion=conclusion, event=event, branch=branch)
    raw["created_at"] = f"2026-01-{day:02d}T12:00:00Z"
    return raw


def jobs_of(run_id, *jobs):
    return {gh_get(f"repos/owner/repo/actions/runs/{run_id}/jobs?per_page=100"):
            [{"name": name, "conclusion": conclusion} for name, conclusion in jobs]}


class WorkflowHealth(unittest.TestCase):
    def health(self, ci_runs, release_runs, extra=None, *argv):
        answers = {gh_get("repos/owner/repo"): {"default_branch": "main"},
                   gh_get("repos/owner/repo/actions/workflows?per_page=100"): WORKFLOWS,
                   runs_path(1): ci_runs, runs_path(2): release_runs}
        answers.update(extra or {})
        fake = FakeRun(answers)
        with mock.patch.object(flow, "utc_now", lambda: NOW):
            code, out, err = run_main(piece, ["--repo", "owner/repo"] + list(argv), fake)
        self.fake = fake
        return code, (out if "text" in argv else {r["workflow"]: r for r in records(out)}), err

    def test_all_green_and_disabled_or_generated_workflows_left_out(self):
        code, out, _ = self.health([run(11, "success", 9)], [run(21, "success", 8, workflow="Release")])
        self.assertEqual(code, 0)
        self.assertEqual(sorted(out), ["CI", "Release"])
        self.assertEqual((out["CI"]["state"], out["CI"]["problems"], out["CI"]["age_hours"]), ("green", [], 24.0))
        self.assertFalse(self.fake.called(*runs_path(3)))

    def test_a_red_release_run_is_flagged_and_cancelled_runs_are_passed_over(self):
        release = [run(23, "cancelled", 9, workflow="Release"), run(22, "failure", 8, workflow="Release"),
                   run(21, "success", 7, workflow="Release")]
        code, out, _ = self.health([run(11, "success", 9)], release)
        self.assertEqual(code, 1)
        self.assertEqual((out["Release"]["state"], out["Release"]["run"]["id"]), ("red", 22))
        self.assertEqual(out["Release"]["newest"]["conclusion"], "cancelled")
        self.assertEqual(out["Release"]["problems"], ["red"])

    def test_pull_request_runs_and_other_branches_do_not_count(self):
        ci = [run(12, "failure", 9, event="pull_request"), run(13, "failure", 9, branch="topic"),
              run(11, "success", 8)]
        code, out, _ = self.health(ci, [run(21, "success", 8, workflow="Release")])
        self.assertEqual((code, out["CI"]["run"]["id"]), (0, 11))

    def test_an_old_run_is_stale_with_max_age(self):
        code, out, _ = self.health([run(11, "success", 9)], [run(21, "success", 1, workflow="Release")],
                                   None, "--max-age", "7d")
        self.assertEqual(code, 1)
        self.assertEqual(out["Release"]["problems"], ["stale: 9.0 days old"])
        self.assertEqual(out["CI"]["problems"], [])

    def test_a_green_run_lacking_an_expected_job_is_flagged(self):
        # The dry run that skipped the step it was for: green, but the signing jobs never ran.
        extra = jobs_of(21, ("build", "success"), ("sign (windows)", "skipped"), ("sign (macos)", "skipped"))
        code, out, _ = self.health([run(11, "success", 9)], [run(21, "success", 9, workflow="Release")], extra,
                                   "--expect-jobs", "Release=build,sign,publish")
        self.assertEqual(code, 1)
        self.assertEqual(out["Release"]["state"], "green")
        self.assertEqual(out["Release"]["problems"], ["job skipped: sign", "job missing: publish"])
        self.assertEqual(out["CI"]["problems"], [])

    def test_expected_jobs_by_file_name_all_present(self):
        extra = jobs_of(21, ("build", "success"), ("sign (windows)", "success"), ("sign (macos)", "skipped"))
        code, out, _ = self.health([run(11, "success", 9)], [run(21, "success", 9, workflow="Release")], extra,
                                   "--expect-jobs", "release.yml=build,sign")
        self.assertEqual((code, out["Release"]["problems"]), (0, []))

    def test_an_expected_workflow_without_any_run_is_flagged(self):
        code, out, _ = self.health([run(11, "success", 9)], [], None, "--expect-jobs", "Release=sign")
        self.assertEqual((code, out["Release"]["state"], out["Release"]["problems"]), (1, "none", ["no run"]))

    def test_events_ask_once_per_event_and_keep_only_those(self):
        extra = {runs_path(1, "schedule"): [run(14, "failure", 9, event="schedule")],
                 runs_path(1, "workflow_dispatch"): [],
                 runs_path(2, "schedule"): [],
                 runs_path(2, "workflow_dispatch"): [run(21, "success", 8, workflow="Release",
                                                        event="workflow_dispatch")]}
        code, out, _ = self.health([run(11, "success", 9)], [], extra, "--events", "schedule,workflow_dispatch")
        self.assertEqual(code, 1)
        self.assertEqual((out["CI"]["run"]["id"], out["CI"]["state"]), (14, "red"))
        self.assertEqual(out["Release"]["run"]["event"], "workflow_dispatch")
        self.assertNotIn(list(runs_path(1)), self.fake.calls)   # never every event, only the ones asked

    def test_text_and_nothing_to_judge(self):
        code, text, _ = self.health([run(11, "success", 9)], [run(22, "failure", 9, workflow="Release")],
                                    None, "--format", "text")
        self.assertEqual(code, 1)
        self.assertIn("ok    CI on main: green, run 11 (push, 1.0 days ago)", text)
        self.assertIn("LOOK  Release on main: red; run 22", text)
        self.assertIn("2 workflow(s) on main, some need a look", text)
        code, _, _ = self.health([], [])
        self.assertEqual(code, 3)

    def test_bad_options(self):
        for argv in (["--max-age", "7 days"], ["--expect-jobs", "Release"], ["--expect-jobs", "Nope=sign"],
                     ["--limit", "0"]):
            with self.subTest(argv=argv):
                code, _, _ = self.health([], [], None, *argv)
                self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
