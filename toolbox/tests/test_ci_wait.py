"""Tests for ci-wait. The two pieces it runs are replaced by a scripted list of verdicts, and time
is a fake clock, so the tests run instantly and without network."""
import argparse
import contextlib
import io
import unittest

from unittest import mock

from helpers import load_piece, run_main

piece = load_piece("ci-wait")


class Scripted:
    """Answers verdict_now() from a list, and keeps a fake clock that sleep() moves forward."""

    def __init__(self, verdicts):
        self.verdicts = list(verdicts)
        self.now = 0.0
        self.looks = 0
        self.asked_jobs = []   # the looks that asked for the running jobs' names

    def verdict_now(self, sha, args, running_jobs=False):
        self.looks += 1
        if running_jobs:
            self.asked_jobs.append(self.looks)
        name = self.verdicts.pop(0) if len(self.verdicts) > 1 else self.verdicts[0]
        codes = {"green": 0, "red": 1, "pending": 3, "none": 3}
        waiting = {"pending": ["CI: in_progress"], "approval": ["CI: waiting for approval"]}.get(name, [])
        verdict = {"verdict": "pending" if name == "approval" else name, "waiting": waiting}
        if running_jobs and name == "pending":
            verdict["running"] = ["CI / android"]
        return codes.get(name, 3), verdict

    def sleep(self, seconds):
        self.now += seconds

    def clock(self):
        return self.now


def wait(verdicts, timeout=1000, approve=False, full=False):
    script = Scripted(verdicts)
    args = argparse.Namespace(interval=100, settle=50, timeout=timeout, approve=approve, repo="owner/repo")
    original = piece.verdict_now
    piece.verdict_now = script.verdict_now
    try:
        with contextlib.redirect_stderr(io.StringIO()):  # the progress lines are not under test
            code, verdict = piece.wait_for("e" * 40, args, sleep=script.sleep, clock=script.clock)
    finally:
        piece.verdict_now = original
    return code, (verdict if full else verdict["verdict"]), script


class CiWait(unittest.TestCase):
    def test_green_must_be_seen_twice(self):
        code, verdict, script = wait(["pending", "green", "green"])
        self.assertEqual((code, verdict, script.looks), (0, "green", 3))

    def test_green_then_pending_starts_over(self):
        code, verdict, script = wait(["green", "pending", "green", "green"])
        self.assertEqual((code, verdict, script.looks), (0, "green", 4))

    def test_red_stops_at_once(self):
        code, verdict, script = wait(["pending", "red"])
        self.assertEqual((code, verdict, script.looks), (1, "red", 2))

    def test_timeout_is_pending_never_green(self):
        code, verdict, _ = wait(["pending"], timeout=250)
        self.assertEqual((code, verdict), (3, "pending"))
        code, verdict, _ = wait(["pending", "green", "pending"], timeout=120)
        self.assertEqual((code, verdict), (3, "pending"))

    def test_the_time_limit_looks_once_more_before_giving_up(self):
        # Looks at 0, 100, 200; the limit (250) comes before the next one, which is still taken (300).
        code, verdict, script = wait(["pending", "pending", "pending", "pending"], timeout=250, full=True)
        self.assertEqual((code, verdict["verdict"], script.looks, script.asked_jobs), (3, "pending", 4, [4]))
        self.assertEqual(verdict["reason"], "CI wait timed out after 5 min; still running: CI / android")
        self.assertEqual((verdict["timed_out"], verdict["minutes"], verdict["still_running"]),
                         (True, 5, ["CI / android"]))

    def test_a_slow_job_that_ends_at_the_last_look_is_green(self):
        # The slow job finishes after the limit: the last look sees green, the next one confirms it.
        code, verdict, script = wait(["pending", "pending", "pending", "green", "green"], timeout=250)
        self.assertEqual((code, verdict, script.looks), (0, "green", 5))

    def test_a_first_green_at_the_limit_gets_its_confirming_look(self):
        code, verdict, script = wait(["pending", "green", "green"], timeout=120)
        self.assertEqual((code, verdict, script.looks), (0, "green", 3))

    def test_approve_looks_again_at_every_look_for_this_commit_only(self):
        # The runs appear only after the sync's push; the first look sees nothing to approve yet.
        calls = []
        with mock.patch.object(piece.common, "run_piece",
                               lambda name, args, stdin_text=None: calls.append([name] + args) or (0, "")):
            code, verdict, _ = wait(["none", "approval", "pending", "green", "green"], approve=True)
        self.assertEqual((code, verdict), (0, "green"))
        self.assertEqual(calls, [["ci-approve-for-commit", "e" * 40, "--apply", "--repo", "owner/repo"]])

    def test_without_approve_nothing_is_approved(self):
        with mock.patch.object(piece.common, "run_piece", side_effect=AssertionError("approved")):
            code, verdict, _ = wait(["approval", "green", "green"])
        self.assertEqual((code, verdict), (0, "green"))

    def test_approve_needs_the_full_sha(self):
        code, _, err = run_main(piece, ["e" * 12, "--approve", "--repo", "owner/repo"])
        self.assertEqual(code, 2)

    def test_text_says_what_failed(self):
        red = {"verdict": "red", "waiting": [], "allowed": [],
               "failing": [{"workflow": "CI", "job": "test", "run": 7}]}
        with mock.patch.object(piece, "verdict_now", return_value=(1, red)):
            code, out, _ = run_main(piece, ["e" * 40, "--repo", "owner/repo", "--format", "text"])
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["RED on eeeeeeeeeeee", "  failed:  CI / test (run 7)"])


if __name__ == "__main__":
    unittest.main()
