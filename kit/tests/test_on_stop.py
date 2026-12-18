"""Tests for kit/hooks/on_stop.py: a failing check sends the agent back (exit 2) three times, then lets
it stop with a message; a passing check lets it stop at once; outside a safe session it does nothing.
Run: python3 kit/tests/test_on_stop.py
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import uuid

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "on_stop.py")


def stop(check, remote=True, session=None):
    env = dict(os.environ, GUARD_CHECK=check, CLAUDE_PROJECT_DIR=tempfile.gettempdir())
    env.pop("GUARD_STOP", None)
    env["CLAUDE_CODE_REMOTE"] = "true" if remote else "false"
    run = subprocess.run([sys.executable, HOOK], input=json.dumps({"session_id": session or "s"}),
                         capture_output=True, text=True, env=env)
    return run.returncode, run.stdout, run.stderr


FAIL = f'"{sys.executable}" -c "import sys; print(\'expected 40, got 45\'); sys.exit(1)"'
PASS = f'"{sys.executable}" -c "print(\'ok\')"'


class OnStop(unittest.TestCase):
    def test_failing_check_sends_back_three_times_then_lets_go(self):
        session = uuid.uuid4().hex
        codes = [stop(FAIL, session=session)[0] for _ in range(4)]
        self.assertEqual(codes, [2, 2, 2, 0])

    def test_the_failure_reaches_the_agent(self):
        code, out, err = stop(FAIL, session=uuid.uuid4().hex)
        self.assertEqual(code, 2)
        self.assertIn("expected 40, got 45", err)
        self.assertIn("Fix the work, not the check", err)
        self.assertTrue(out.strip())

    def test_giving_up_says_so(self):
        session = uuid.uuid4().hex
        for _ in range(3):
            stop(FAIL, session=session)
        code, out, _ = stop(FAIL, session=session)
        self.assertEqual(code, 0)
        self.assertIn("still fail", json.loads(out)["systemMessage"])

    def test_passing_check_lets_it_stop_and_resets(self):
        session = uuid.uuid4().hex
        stop(FAIL, session=session)
        self.assertEqual(stop(PASS, session=session)[0], 0)
        self.assertEqual(stop(FAIL, session=session)[0], 2)  # the count started again

    def test_does_nothing_on_an_unsafe_machine(self):
        self.assertEqual(stop(FAIL, remote=False)[0], 0)


if __name__ == "__main__":
    unittest.main()
