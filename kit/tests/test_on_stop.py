"""Tests for kit/hooks/on_stop.py: a failing check sends the agent back (exit 2) three times, then lets
it stop with a message; a passing check lets it stop at once; outside a safe session it does nothing.
Run: python3 kit/tests/test_on_stop.py
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "on_stop.py")


def stop(check, remote=True, session=None, message=None, config=None, stdin=None):
    """Run the hook once. message is the final reply the harness passes; config is guard.json's
    content; stdin, when given, is sent as it is instead of the harness's JSON object."""
    env = dict(os.environ, GUARD_CHECK=check, CLAUDE_PROJECT_DIR=tempfile.gettempdir())
    for name in ("GUARD_STOP", "GUARD_CONFIG", "GUARD_ALLOW"):
        env.pop(name, None)
    env["CLAUDE_CODE_REMOTE"] = "true" if remote else "false"
    if config is not None:
        fd, path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w") as fh:
            json.dump(config, fh)
        env["GUARD_CONFIG"] = path
    call = {"session_id": session or "s", "hook_event_name": "Stop", "stop_hook_active": False}
    if message is not None:
        call["last_assistant_message"] = message
    run = subprocess.run([sys.executable, HOOK], input=json.dumps(call) if stdin is None else stdin,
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

    def test_input_that_is_not_an_object_is_not_a_crash(self):
        for stdin in ("[1, 2]", '"stop"', "42", "null"):
            with self.subTest(stdin=stdin):
                code, _, err = stop(PASS, stdin=stdin)
                self.assertEqual(code, 0, err)

    def test_a_config_that_is_not_an_object_is_not_a_crash(self):
        for config in (["question_tool"], "AskUserQuestion", 7, {"allow": 3, "question_tool": ["x"]}):
            with self.subTest(config=config):
                code, _, err = stop(PASS, session=uuid.uuid4().hex, message="Done.", config=config)
                self.assertEqual(code, 0, err)


# Fake secrets, built at run time so this file itself holds none of their shapes.
FAKE_AWS_ID = "AKIA" + "Z" * 16
FAKE_KEY_HEADER = "-----BEGIN " + "OPENSSH PRIVATE KEY-----"
FAKE_TOKEN = "".join("0123456789abcdef"[(7 * i) % 16] for i in range(40))
FAKE_SEED = "".join("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"[(5 * i + 3) % 32] for i in range(32))
FAKE_SRI = "sha384-" + "".join("AbCd0123+/"[(3 * i) % 10] for i in range(64))
ASKS = {"question_tool": "AskUserQuestion"}


def session():
    return uuid.uuid4().hex


class QuestionTool(unittest.TestCase):
    """Questions typed into the final reply, where a question tool exists, wait unseen for the owner."""
    asking = [
        "The migration is ready.\n\nShould I run it on the second machine now?",
        "Two things left:\n\n1. Do you want the old box kept for a week?\n2. Which region, eu or us?",
        "Done.\n\nShall I open the pull request? (It needs your review.)",
    ]
    telling = [
        "The tests pass. Why did it fail before? A stale cache.\n\nNothing is left to do.",
        "Done. The page is at https://example.org/report?id=3",
        "Here is the check:\n\n```\nis_ready?\n```",
        "",
    ]

    def test_off_by_default(self):
        self.assertEqual(stop(PASS, session=session(), message=self.asking[0])[0], 0)

    def test_questions_at_the_end_are_sent_back_to_the_tool(self):
        for message in self.asking:
            with self.subTest(message=message):
                code, out, err = stop(PASS, session=session(), message=message, config=ASKS)
                self.assertEqual(code, 2)
                self.assertIn("[question-tool]", err)
                self.assertIn("AskUserQuestion", err)
                self.assertTrue(out.strip())

    def test_a_reply_that_ends_without_a_question_stops(self):
        for message in self.telling:
            with self.subTest(message=message):
                self.assertEqual(stop(PASS, session=session(), message=message, config=ASKS)[0], 0)

    def test_sent_back_three_times_at_most(self):
        sid = session()
        codes = [stop(PASS, session=sid, message=self.asking[0], config=ASKS)[0] for _ in range(4)]
        self.assertEqual(codes, [2, 2, 2, 0])


class SecretInReply(unittest.TestCase):
    """A secret in the final reply is in the transcript; the agent is sent back to say so."""

    def test_each_kind_is_named_with_its_line_and_never_echoed(self):
        cases = [
            ("Created the user.\nIts key id is " + FAKE_AWS_ID + ".", "AWS access key id", "line 2"),
            ("The deploy key:\n\n" + FAKE_KEY_HEADER + "\nb3Blbg==", "private key block", "line 3"),
            ("The new token is " + FAKE_TOKEN, "token after a secret word", "line 1"),
            ("Set it with password: " + FAKE_TOKEN[:24].upper(), "token after a secret word", "line 1"),
        ]
        for message, kind, where in cases:
            with self.subTest(kind=kind):
                code, out, err = stop(PASS, session=session(), message=message)
                self.assertEqual(code, 2)
                self.assertIn("[secret-in-reply]", err)
                self.assertIn(kind, err)
                self.assertIn(where, err)
                for value in (FAKE_AWS_ID, FAKE_KEY_HEADER, FAKE_TOKEN, FAKE_TOKEN[:24].upper()):
                    self.assertNotIn(value, err + out)

    def test_runs_on_any_machine(self):
        code, _, _ = stop(FAIL, remote=False, session=session(), message="key " + FAKE_AWS_ID)
        self.assertEqual(code, 2)

    def test_ordinary_replies_pass(self):
        for message in ("The token expired; I asked for a new one.", "Commit 3f9a2c1 fixes the test.",
                        "The password field is now required.", "sha256 " + "ab" * 32):
            with self.subTest(message=message):
                self.assertEqual(stop(PASS, session=session(), message=message)[0], 0)

    def test_names_and_integrity_hashes_after_a_secret_word_pass(self):
        for message in ("The secret is DEPLOY_KEY_PRODUCTION_2 in the vault.",
                        "Set the token: GITHUB_TOKEN_FOR_CI_2 in repo settings.",
                        "The script tag's integrity token is " + FAKE_SRI + ".",
                        "The api_key is OPENAI_API_KEY_V2_PROD now, not a file."):
            with self.subTest(message=message):
                self.assertEqual(stop(PASS, session=session(), message=message)[0], 0)

    def test_a_secret_after_a_name_is_still_found(self):
        for message in ("The secret is " + FAKE_SEED + ".",  # capitals without _ (a TOTP seed)
                        "The secret is DEPLOY_KEY_PRODUCTION_2, the token is " + FAKE_TOKEN):
            with self.subTest(message=message):
                code, _, err = stop(PASS, session=session(), message=message)
                self.assertEqual(code, 2)
                self.assertIn("token after a secret word", err)

    def test_allow_list(self):
        code, _, _ = stop(PASS, session=session(), message="key " + FAKE_AWS_ID,
                          config={"allow": ["secret-in-reply"]})
        self.assertEqual(code, 0)


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SCANNER = os.path.join(os.path.dirname(HOOK), "..", "..", "toolbox", "components", "scan-for-secrets.py")


class SecretShapes(unittest.TestCase):
    """The hook's copy of the scanner's shapes, read in this process (no hook run)."""

    def setUp(self):
        self.hook = load(HOOK, "on_stop_under_test")

    @unittest.skipUnless(os.path.isfile(SCANNER), "the toolbox is not next to the kit")
    def test_the_copy_equals_the_scanners_shapes(self):
        scanner = load(SCANNER, "scan_for_secrets_under_test")
        ours = [(kind, shape.pattern, shape.flags) for kind, shape in self.hook.SECRET_SHAPES
                if isinstance(shape, re.Pattern)]
        theirs = [(kind, shape.pattern, shape.flags) for kind, shape in scanner.SECRET_SHAPES]
        self.assertEqual(ours, theirs, "copy scan-for-secrets' SECRET_SHAPES into on_stop.py again")

    def test_a_long_run_of_scheme_characters_is_checked_fast(self):
        # The URL shape once read every start in "a.a.a..." to the end: 200,000 characters took 15 s.
        for text in ("a." * 100000, "a-" * 100000, "a" * 200000):
            started = time.monotonic()
            self.assertEqual(self.hook.secrets_in(text), [])
            self.assertLess(time.monotonic() - started, 2.0, text[:6])

    def test_a_password_in_a_url_is_found(self):
        url = "postgresql://deploy:" + "hunter22" + "@db.example.org/app"
        self.assertEqual(self.hook.secrets_in("Connect with " + url), [("password in a URL", 1)])


if __name__ == "__main__":
    unittest.main()
