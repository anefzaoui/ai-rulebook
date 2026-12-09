"""Tests for the main-red flow. The pieces that ask GitHub (ci-first-red, ci-failed-jobs,
ci-log-errors) are faked; ci-is-infra runs for real (it reads only its input); the hold file is
real, in a temporary folder; the clock is faked, so a watch never waits."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from helpers import load_flow, records, run_main
from lib import common, flow

red_flow = load_flow("main-red")
REAL_RUN_PIECE = common.run_piece


def red_record(workflow="CI", pull=42):
    return {"workflow": workflow, "branch": "main", "state": "red",
            "latest": {"id": 900, "sha": "b" * 40, "created": "2026-01-01T01:00:00Z"},
            "first_red": {"id": 800, "sha": "a" * 40, "created": "2026-01-01T00:00:00Z"},
            "last_green": {"id": 700, "sha": "9" * 40}, "red_runs": 3,
            "pull_request": {"number": pull, "title": "A change", "url": f"https://example.invalid/pull/{pull}"}}


class MainRed(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.hold = os.path.join(self.folder, "line.hold")
        self.answers = [(1, [red_record()])]   # one answer of ci-first-red per look
        self.log_line = "error: test parse_header failed: assertion left == right"
        self.calls = []
        self.now = 0.0

    def tearDown(self):
        shutil.rmtree(self.folder)

    def fake_run_piece(self, name, args, stdin_text=None):
        self.calls.append(name)
        if name == "ci-first-red":
            code, found = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            return code, "".join(json.dumps(r) + "\n" for r in found)
        if name == "ci-failed-jobs":
            return 1, json.dumps({"run": 900, "workflow": "CI", "job_id": 5, "job": "test (linux)",
                                  "failed_steps": ["Run tests"]}) + "\n"
        if name == "ci-log-errors":
            job = json.loads(stdin_text.splitlines()[0])
            job["lines"] = [{"line": 80, "text": self.log_line}]
            return 0, json.dumps(job) + "\n"
        if name == "ci-is-infra":
            return REAL_RUN_PIECE(name, args, stdin_text)
        raise AssertionError(f"unexpected piece {name}")

    def sleep(self, seconds):
        self.now += seconds

    def run_flow(self, *argv):
        with mock.patch.object(common, "run_piece", self.fake_run_piece), \
                mock.patch.object(flow, "clock", lambda: self.now), mock.patch.object(flow, "sleep", self.sleep):
            code, out, err = run_main(red_flow, ["--hold", self.hold, "--repo", "owner/repo"] + list(argv))
        return code, records(out), err

    def event(self, out, name):
        return [r for r in out if r["event"] == name]

    def test_dry_run_reports_and_writes_nothing(self):
        code, out, _ = self.run_flow()
        self.assertEqual(code, 1)
        red = self.event(out, "red")[0]
        self.assertEqual((red["first_red"]["id"], red["pull_request"]["number"]), (800, 42))
        jobs = self.event(out, "failing-jobs")[0]["jobs"]
        self.assertEqual((jobs[0]["job"], jobs[0]["infra"], jobs[0]["lines"]), ("test (linux)", False, [self.log_line]))
        self.assertIn("first red after #42", self.event(out, "would-hold")[0]["text"])
        self.assertFalse(os.path.exists(self.hold))

    def test_apply_writes_the_hold_file_with_the_reason(self):
        log = os.path.join(self.folder, "main-red.log")
        code, out, _ = self.run_flow("--apply", "--log", log)
        self.assertEqual(code, 1)
        self.assertEqual(self.event(out, "held")[0]["hold"], self.hold)
        with open(self.hold, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("since run 800 at aaaaaaaaaaaa", text)
        self.assertIn("failing: test (linux) (Run tests); looks real", text)
        self.assertIn("Delete this file", text)
        self.assertNotIn(self.log_line, text)      # log lines go to the events, not the hold file
        with open(log, encoding="utf-8") as handle:
            self.assertEqual(len(handle.read().splitlines()), len(out))

    def test_an_existing_hold_file_is_left_alone(self):
        with open(self.hold, "w", encoding="utf-8") as handle:
            handle.write("held by a person\n")
        code, out, _ = self.run_flow("--apply")
        self.assertTrue(self.event(out, "already-held"))
        with open(self.hold, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "held by a person\n")

    def test_green_touches_nothing_even_an_old_hold(self):
        self.answers = [(0, [dict(red_record(), state="green")])]
        with open(self.hold, "w", encoding="utf-8") as handle:
            handle.write("held earlier\n")
        code, out, _ = self.run_flow("--apply")
        self.assertEqual(code, 0)
        self.assertEqual([r["event"] for r in out], ["green"])
        self.assertTrue(os.path.exists(self.hold))
        self.assertNotIn("ci-failed-jobs", self.calls)

    def test_no_runs(self):
        self.answers = [(3, [])]
        code, out, _ = self.run_flow()
        self.assertEqual((code, out[0]["event"]), (3, "no-runs"))

    def test_watch_looks_until_red_then_holds(self):
        green = (0, [dict(red_record(), state="green")])
        self.answers = [green, green, (1, [red_record()])]
        code, out, _ = self.run_flow("--watch", "--poll", "60", "--until", "600", "--apply")
        self.assertEqual(code, 1)
        self.assertEqual(self.now, 120)
        self.assertTrue(os.path.exists(self.hold))

    def test_watch_ends_green_at_its_limit(self):
        self.answers = [(0, [dict(red_record(), state="green")])]
        code, out, _ = self.run_flow("--watch", "--poll", "60", "--until", "180", "--apply")
        self.assertEqual((code, out[-1]["event"]), (0, "watch-ended"))
        self.assertFalse(os.path.exists(self.hold))


if __name__ == "__main__":
    unittest.main()
