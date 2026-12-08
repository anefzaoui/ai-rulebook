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

    def verdict_now(self, sha, args):
        self.looks += 1
        name = self.verdicts.pop(0) if len(self.verdicts) > 1 else self.verdicts[0]
        codes = {"green": 0, "red": 1, "pending": 3, "none": 3}
        return codes[name], {"verdict": name, "waiting": ["CI: queued"] if name == "pending" else []}

    def sleep(self, seconds):
        self.now += seconds

    def clock(self):
        return self.now


def wait(verdicts, timeout=1000):
    script = Scripted(verdicts)
    args = argparse.Namespace(interval=100, settle=50, timeout=timeout)
    original = piece.verdict_now
    piece.verdict_now = script.verdict_now
    try:
        with contextlib.redirect_stderr(io.StringIO()):  # the progress lines are not under test
            code, verdict = piece.wait_for("e" * 40, args, sleep=script.sleep, clock=script.clock)
    finally:
        piece.verdict_now = original
    return code, verdict["verdict"], script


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
        code, verdict, _ = wait(["pending", "green"], timeout=120)
        self.assertEqual((code, verdict), (3, "pending"))

    def test_text_says_what_failed(self):
        red = {"verdict": "red", "waiting": [], "allowed": [],
               "failing": [{"workflow": "CI", "job": "test", "run": 7}]}
        with mock.patch.object(piece, "verdict_now", return_value=(1, red)):
            code, out, _ = run_main(piece, ["e" * 40, "--repo", "owner/repo", "--format", "text"])
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["RED on eeeeeeeeeeee", "  failed:  CI / test (run 7)"])


if __name__ == "__main__":
    unittest.main()
