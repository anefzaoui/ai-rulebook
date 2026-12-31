"""Tests for wait-until. The command really runs (a tiny Python script that counts its runs in a file
and prints a different state on each); the clock and the pauses are faked, so a ten-minute wait takes
no time and every number is exact."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import load_piece, records, run_main

wait_until = load_piece("wait-until")

# Prints the state for its n-th run (the last one again after the list ends) and exits with its code.
STATES = (
    "import json, os, sys\n"
    "here = os.path.dirname(os.path.abspath(__file__))\n"
    "path = os.path.join(here, 'count.txt')\n"
    "count = int(open(path).read()) + 1 if os.path.exists(path) else 1\n"
    "open(path, 'w').write(str(count))\n"
    "states = json.load(open(os.path.join(here, 'states.json')))\n"
    "out, err, code = states[min(count, len(states)) - 1]\n"
    "if out: print(out)\n"
    "if err: print(err, file=sys.stderr)\n"
    "sys.exit(code)\n"
)
FAILS = [sys.executable, "-c", "raise SystemExit(1)"]


class WaitUntil(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, self.folder)
        self.script = os.path.join(self.folder, "state.py")
        with open(self.script, "w", encoding="utf-8") as handle:
            handle.write(STATES)
        self.now, self.pauses = 0.0, []

    def states(self, *states):
        """(stdout, stderr, exit code) for the first, second, ... run."""
        with open(os.path.join(self.folder, "states.json"), "w", encoding="utf-8") as handle:
            json.dump(states, handle)

    def runs(self):
        path = os.path.join(self.folder, "count.txt")
        if not os.path.exists(path):
            return 0
        with open(path, encoding="utf-8") as handle:
            return int(handle.read())

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.pauses.append(seconds)
        self.now += seconds

    def wait(self, *options, command=None):
        command = command or [sys.executable, self.script]
        with mock.patch.object(wait_until, "clock", self.clock), mock.patch.object(wait_until, "sleep", self.sleep):
            code, out, err = run_main(wait_until, list(options) + ["--"] + command)
        found = records(out) if "--format" not in options else out
        return code, (found[0] if isinstance(found, list) and found else found), err


class Goals(WaitUntil):
    def test_match_after_three_attempts(self):
        self.states(("starting", "", 0), ("starting", "", 0), ("status: ready", "", 0))
        code, result, err = self.wait("--timeout", "10m", "--match", "ready$")
        self.assertEqual(code, 0)
        self.assertEqual(result, {"done": True, "attempts": 3, "seconds": 20.0, "last_exit": 0, "matched": True,
                                  "last_line": "status: ready", "reason": "matched"})
        self.assertEqual(self.pauses, [10, 10])
        self.assertEqual(len(err.splitlines()), 3)      # one progress line per attempt
        self.assertNotIn("starting", err)               # progress never carries the output

    def test_time_out_tries_once_more_at_the_deadline(self):
        self.states(("starting", "", 0))
        code, result, _ = self.wait("--timeout", "30s", "--match", "ready")
        self.assertEqual(code, 3)
        self.assertEqual((result["done"], result["attempts"], result["seconds"]), (False, 4, 30.0))
        self.assertEqual((result["matched"], result["last_line"], result["last_exit"]), (False, "starting", 0))
        self.assertEqual(self.pauses, [10, 10, 10])
        self.assertTrue(result["reason"].startswith("timed out"))

    def test_the_last_pause_ends_at_the_deadline(self):
        self.states(("starting", "", 0))
        code, result, _ = self.wait("--timeout", "25", "--every", "10", "--match", "ready")
        self.assertEqual((code, result["attempts"]), (3, 4))
        self.assertEqual(self.pauses, [10, 10, 5])

    def test_until_exit_0_retries_errors(self):
        self.states(("", "curl: (7) Failed to connect", 7), ("", "curl: (7) Failed to connect", 7), ("", "", 0))
        code, result, _ = self.wait("--timeout", "2m", "--every", "5", "--until-exit-0")
        self.assertEqual(code, 0)
        self.assertEqual((result["attempts"], result["last_exit"], result["matched"]), (3, 0, None))
        self.assertEqual(result["reason"], "exited 0")

    def test_until_exit_0_reports_the_error_line_when_it_times_out(self):
        self.states(("", "ssh: connect to host port 22: Connection refused", 255))
        code, result, _ = self.wait("--timeout", "20s", "--until-exit-0")
        self.assertEqual((code, result["last_exit"]), (3, 255))
        self.assertEqual(result["last_line"], "ssh: connect to host port 22: Connection refused")

    def test_an_error_is_not_retried_when_the_goal_is_a_match(self):
        self.states(("", "Unit app.service could not be found.", 4), ("active", "", 0))
        code, result, _ = self.wait("--timeout", "10m", "--match", "^active$", "--stderr")
        self.assertEqual(code, 4)
        self.assertEqual((result["done"], result["attempts"], result["last_exit"]), (False, 1, 4))
        self.assertIn("not retried", result["reason"])
        self.assertEqual(self.runs(), 1)

    def test_the_error_line_is_reported_also_without_stderr(self):
        self.states(("", "cat: state: No such file or directory", 1))
        code, result, _ = self.wait("--timeout", "1m", "--match", "ready")
        self.assertEqual((code, result["matched"]), (4, False))
        self.assertEqual(result["last_line"], "cat: state: No such file or directory")

    def test_a_match_in_a_failing_command_is_no_success(self):
        self.states(("ready", "", 1))
        code, result, _ = self.wait("--timeout", "1m", "--match", "ready")
        self.assertEqual((code, result["done"], result["matched"]), (4, False, True))

    def test_until_absent(self):
        self.states(("1 message for user@example.org", "", 0), ("1 message for user@example.org", "", 0),
                    ("Mail queue is empty", "", 0))
        code, result, _ = self.wait("--timeout", "30m", "--every", "60", "--until-absent", r"@example\.org")
        self.assertEqual(code, 0)
        self.assertEqual((result["attempts"], result["matched"], result["last_line"]),
                         (3, False, "Mail queue is empty"))
        self.assertEqual(result["reason"], "no longer matches")

    def test_until_absent_is_done_at_once_when_it_never_matched(self):
        self.states(("idle", "", 0))
        code, result, _ = self.wait("--timeout", "1m", "--until-absent", "busy")
        self.assertEqual((code, result["attempts"], self.pauses), (0, 1, []))

    def test_stderr_is_read_only_when_asked(self):
        self.states(("", "server is ready", 0))
        code, result, _ = self.wait("--timeout", "20s", "--match", "ready")
        self.assertEqual((code, result["matched"]), (3, False))
        os.remove(os.path.join(self.folder, "count.txt"))
        code, result, _ = self.wait("--timeout", "20s", "--match", "ready", "--stderr")
        self.assertEqual((code, result["last_line"]), (0, "server is ready"))


class Safety(WaitUntil):
    def test_the_command_runs_without_a_shell(self):
        code, result, _ = self.wait("--timeout", "10s", "--match", "injected",
                                    command=[sys.executable, "-c", "import sys; print(sys.argv[1])",
                                             "a; echo injected"])
        self.assertEqual(code, 0)
        self.assertEqual(result["last_line"], "a; echo injected")    # one argument, printed as it is

    def test_flags_after_the_separator_belong_to_the_command(self):
        code, result, _ = self.wait("--timeout", "10s", "--match=--every",
                                    command=[sys.executable, "-c", "import sys; print(sys.argv[1:])",
                                             "--timeout", "--every"])
        self.assertEqual((code, result["last_line"]), (0, "['--timeout', '--every']"))

    def test_standard_input_is_closed(self):
        code, result, _ = self.wait("--timeout", "10s", "--match", "eof",
                                    command=[sys.executable, "-c", "import sys; print(sys.stdin.read() or 'eof')"])
        self.assertEqual((code, result["last_line"]), (0, "eof"))

    def test_the_record_holds_one_trimmed_line_never_the_output(self):
        long_line = "x" * 500
        code, result, _ = self.wait(
            "--timeout", "10s", "--match", "x+",
            command=[sys.executable, "-c", f"print('secret-ish line 1'); print('{long_line}'); print('tail')"])
        self.assertEqual(code, 0)
        self.assertEqual(len(result["last_line"]), 200)
        self.assertTrue(result["last_line"].endswith("..."))
        self.assertEqual(set(result), {"done", "attempts", "seconds", "last_exit", "matched", "last_line", "reason"})
        self.assertNotIn("secret-ish", str(result))

    def test_a_command_that_cannot_start(self):
        code, result, _ = self.wait("--timeout", "10s", "--until-exit-0", command=["no-such-program-here"])
        self.assertEqual(code, 4)
        self.assertEqual((result["done"], result["last_exit"], result["attempts"]), (False, None, 1))
        self.assertIn("was not found", result["reason"])

    def test_an_attempt_that_hangs_is_stopped_and_tried_again(self):
        code, result, err = self.wait("--timeout", "5s", "--every", "5", "--attempt-timeout", "0.5",
                                      "--until-exit-0",
                                      command=[sys.executable, "-c", "import time; time.sleep(30)"])
        self.assertEqual((code, result["attempts"], result["last_exit"]), (3, 2, None))
        self.assertIn("stopped (attempt timeout)", err)


class CommandLine(WaitUntil):
    def test_text_is_one_line(self):
        self.states(("HTTP/2 200", "", 0))
        code, out, _ = self.wait("--timeout", "1m", "--match", "200", "--format", "text")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), ["DONE after 1 attempt(s), 0.0 s: matched; last exit 0; last line: HTTP/2 200"])

    def test_usage_errors(self):
        for argv in (["--timeout", "1m", "--match", "x"],                        # no command
                     ["--match", "x", "--", "true"],                             # no --timeout
                     ["--timeout", "1m", "--", "true"],                          # no goal
                     ["--timeout", "1m", "--match", "x", "--until-exit-0", "--", "true"],
                     ["--timeout", "soon", "--match", "x", "--", "true"],
                     ["--timeout", "1m", "--match", "(", "--", "true"],
                     ["--timeout", "1m", "--every", "0", "--match", "x", "--", "true"],
                     # Not finite (the "9" * 400 is a float that is inf). The command fails at once,
                     # so a check that let these through ends quickly instead of waiting for ever.
                     ["--timeout", "1m", "--every", "nan", "--match", "x", "--"] + FAILS,
                     ["--timeout", "1m", "--every", "inf", "--match", "x", "--"] + FAILS,
                     ["--timeout", "9" * 400, "--match", "x", "--"] + FAILS,
                     ["--timeout", "1m", "--attempt-timeout", "9" * 400, "--match", "x", "--"] + FAILS):
            with self.subTest(argv=argv):
                code, _, _ = run_main(wait_until, argv)
                self.assertEqual(code, 2)

    def test_a_cwd_that_is_not_a_folder_is_a_bad_command_line(self):
        missing = os.path.join(self.folder, "no-such-folder")
        code, out, err = run_main(wait_until, ["--timeout", "1m", "--until-exit-0", "--cwd", missing, "--",
                                               sys.executable, "-c", "pass"])
        self.assertEqual((code, out), (2, ""))
        self.assertIn("is not a folder", err)
        self.assertNotIn("was not found", err)
        code, result, _ = self.wait("--timeout", "1m", "--until-exit-0", "--cwd", self.folder,
                                    command=[sys.executable, "-c", "import os; print(os.getcwd())"])
        self.assertEqual(code, 0)

    def test_the_usage_examples_use_a_goal_their_command_can_meet(self):
        # systemctl is-active exits 3 while not active: an error, which stops a --match wait at once.
        doc = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "wait-until.md")
        with open(doc, encoding="utf-8") as handle:
            texts = [wait_until.__doc__, handle.read()]
        for text in texts:
            self.assertIn("--until-exit-0 -- systemctl is-active --quiet app.service", text)
            for line in text.splitlines():
                if "systemctl is-active" in line and "wait-until.py" in line:
                    self.assertNotIn("--match", line)
                if "curl -f" in line and "wait-until.py" in line:
                    self.assertNotIn("--match", line)

    def test_durations(self):
        self.assertEqual([wait_until.duration(text) for text in ("90", "30s", "10m", "2h", "1h30m", "0.5")],
                         [90, 30, 600, 7200, 5400, 0.5])
        for text in ("", "soon", "1h30", "10 m", "-5s"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                wait_until.duration(text)


if __name__ == "__main__":
    unittest.main()
