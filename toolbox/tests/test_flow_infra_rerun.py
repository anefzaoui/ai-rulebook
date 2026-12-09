"""Tests for the infra-rerun flow. The pieces that ask GitHub are faked; ci-is-infra runs for real
(it only reads its input), so the infrastructure-or-real sort is the real one. Nothing is rerun."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from helpers import load_flow, records, run_main
from lib import common

rerun_flow = load_flow("infra-rerun")
REAL_RUN_PIECE = common.run_piece
MIRROR = "error: failed to download from https://mirror.example.org/crates: 503 Service Unavailable"
REAL = "test result: FAILED. 1 passed; 1 failed"


class InfraRerun(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.log = os.path.join(self.folder, "reruns.log")
        self.jobs = {11: [("build", MIRROR)], 12: [("build", MIRROR), ("test", REAL)], 13: []}
        self.rerun_code = 0
        self.calls = []
        self.commit_runs = [{"id": 11, "status": "completed", "conclusion": "failure"},
                            {"id": 14, "status": "completed", "conclusion": "success"},
                            {"id": 15, "status": "in_progress", "conclusion": None}]

    def tearDown(self):
        shutil.rmtree(self.folder)

    def fake_run_piece(self, name, args, stdin_text=None):
        self.calls.append((name, list(args)))
        if name == "ci-runs-for-commit":
            return 0, "".join(json.dumps(r) + "\n" for r in self.commit_runs)
        if name == "ci-failed-jobs":
            run_id = int(args[args.index("--run") + 1])
            return 0, "".join(json.dumps({"run": run_id, "job_id": i, "job": job, "failed_steps": ["step"],
                                          "_line": line}) + "\n" for i, (job, line) in enumerate(self.jobs[run_id]))
        if name == "ci-log-errors":
            out = []
            for job in map(json.loads, stdin_text.splitlines()):
                job["lines"] = [{"line": 1, "text": job.pop("_line")}]
                out.append(json.dumps(job) + "\n")
            return 0, "".join(out)
        if name == "ci-is-infra":
            return REAL_RUN_PIECE(name, args, stdin_text)
        if name == "ci-rerun-once":
            return self.rerun_code, "run 11 (CI): refused, already on attempt 2\n" if self.rerun_code else ""
        raise AssertionError(f"unexpected piece {name}")

    def run_flow(self, *argv):
        with mock.patch.object(common, "run_piece", self.fake_run_piece):
            code, out, err = run_main(rerun_flow, ["--repo", "owner/repo"] + list(argv))
        return code, records(out), err

    def reruns(self):
        return [args for name, args in self.calls if name == "ci-rerun-once"]

    def test_dry_run_of_an_infrastructure_failure(self):
        code, out, _ = self.run_flow("--run", "11")
        self.assertEqual(code, 0)
        self.assertEqual(out[0]["event"], "would-rerun")
        self.assertEqual(out[0]["reasons"], ["server error"])
        self.assertNotIn("--apply", self.reruns()[0])
        self.assertFalse(os.path.exists(self.log))

    def test_apply_reruns_once_and_writes_it_down(self):
        code, out, _ = self.run_flow("--run", "11", "--log", self.log, "--apply")
        self.assertEqual((code, out[0]["event"]), (0, "rerun"))
        self.assertIn("--apply", self.reruns()[0])
        self.assertIn("one infrastructure rerun of build: server error", out[0]["said_as"])
        with open(self.log, encoding="utf-8") as handle:
            self.assertEqual(json.loads(handle.readline())["run"], 11)
        # A second call never reruns it again: the log says it was.
        self.calls = []
        code, out, _ = self.run_flow("--run", "11", "--log", self.log, "--apply")
        self.assertEqual((code, out[0]["event"]), (1, "already-rerun"))
        self.assertEqual(self.reruns(), [])

    def test_a_real_failure_is_never_rerun_even_beside_an_infrastructure_one(self):
        code, out, _ = self.run_flow("--run", "12", "--log", self.log, "--apply")
        self.assertEqual((code, out[0]["event"]), (1, "real-failure"))
        self.assertEqual(self.reruns(), [])
        self.assertEqual([j["infra"] for j in out[0]["jobs"]], [True, False])

    def test_refused_by_ci_rerun_once(self):
        self.rerun_code = 1
        code, out, _ = self.run_flow("--run", "11")
        self.assertEqual((code, out[0]["event"]), (1, "refused"))
        self.assertIn("attempt 2", out[0]["reason"])

    def test_a_run_with_no_failed_job(self):
        code, out, _ = self.run_flow("--run", "13")
        self.assertEqual((code, out[0]["event"]), (0, "not-failed"))

    def test_sha_takes_only_the_failed_finished_runs(self):
        code, out, _ = self.run_flow("--sha", "a" * 40)
        self.assertEqual([r["run"] for r in out], [11])

    def test_a_commit_with_no_failed_run_says_so(self):
        self.commit_runs = [{"id": 14, "status": "completed", "conclusion": "success"}]
        code, out, _ = self.run_flow("--sha", "a" * 40)
        self.assertEqual((code, [r["event"] for r in out]), (0, ["no-failed-runs"]))

    def test_apply_needs_a_log(self):
        code, _, err = self.run_flow("--run", "11", "--apply")
        self.assertEqual(code, 2)
        self.assertIn("--log", err)


if __name__ == "__main__":
    unittest.main()
