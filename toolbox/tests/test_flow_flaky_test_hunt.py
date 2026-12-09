"""Tests for the flaky-test-hunt flow. The test command really runs (a tiny Python script that fails
on some runs, counted in a file); the clock is faked, so durations and the time limit are exact."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import load_flow, records, run_main
from lib import flow

hunt = load_flow("flaky-test-hunt")
FLAKY = (
    "import os, sys\n"
    "path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'count.txt')\n"
    "count = int(open(path).read()) + 1 if os.path.exists(path) else 1\n"
    "open(path, 'w').write(str(count))\n"
    "print('run', count)\n"
    "# Fails on every third run, like a test that races.\n"
    "if count % 3 == 0:\n"
    "    print('assertion failed: left == right', file=sys.stderr)\n"
    "    sys.exit(1)\n"
)


class FlakyTestHunt(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.script = os.path.join(self.folder, "flaky.py")
        with open(self.script, "w", encoding="utf-8") as handle:
            handle.write(FLAKY)
        self.out = os.path.join(self.folder, "hunt.jsonl")
        self.now = 0.0

    def tearDown(self):
        shutil.rmtree(self.folder)

    def clock(self):
        self.now += 5    # every look at the clock is 5 seconds later: a run "takes" 5 s, plus 5 s between runs
        return self.now

    def run_hunt(self, *argv, command=None):
        command = command or f'"{sys.executable}" "{self.script}"'
        with mock.patch.object(flow, "clock", self.clock):
            code, out, err = run_main(hunt, ["--command", command, "--out", self.out] + list(argv))
        return code, records(out), err

    def lines(self):
        with open(self.out, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle]

    def test_dry_run_runs_nothing(self):
        code, out, _ = self.run_hunt("--runs", "5")
        self.assertEqual((code, out[0]["event"]), (0, "dry-run"))
        self.assertFalse(os.path.exists(self.out))
        self.assertFalse(os.path.exists(os.path.join(self.folder, "count.txt")))

    def test_runs_every_time_and_measures_the_failure_rate(self):
        code, out, _ = self.run_hunt("--runs", "6", "--apply")
        self.assertEqual(code, 1)
        summary = out[-1]
        self.assertEqual((summary["runs"], summary["failed"], summary["failed_runs"]), (6, 2, [3, 6]))
        self.assertEqual(summary["failure_rate"], 0.3333)
        lines = self.lines()
        self.assertEqual([line["passed"] for line in lines], [True, True, False, True, True, False])
        self.assertEqual(lines[2]["output_tail"], ["run 3", "assertion failed: left == right"])
        self.assertNotIn("output_tail", lines[0])
        self.assertEqual(lines[0]["seconds"], 5)
        self.assertEqual(len({line["hunt"] for line in lines}), 1)
        # The events carry no output: it is in the file.
        self.assertTrue(all("output_tail" not in r for r in out))

    def test_the_time_limit_stops_new_runs(self):
        code, out, _ = self.run_hunt("--runs", "100", "--time-limit", "40", "--apply")
        self.assertEqual(out[-1]["runs"], 3)

    def test_all_green(self):
        code, out, _ = self.run_hunt("--runs", "2", "--apply")
        self.assertEqual((code, out[-1]["failure_rate"]), (0, 0.0))

    def test_a_run_that_hangs_is_stopped_and_counts_as_failed(self):
        sleeper = os.path.join(self.folder, "sleeper.py")
        with open(sleeper, "w", encoding="utf-8") as handle:
            handle.write("import time\nprint('waiting', flush=True)\ntime.sleep(30)\n")
        code, out, _ = self.run_hunt("--runs", "1", "--timeout", "1", "--apply",
                                     command=f'"{sys.executable}" "{sleeper}"')
        self.assertEqual(code, 1)
        self.assertTrue(self.lines()[0]["timed_out"])

    def test_a_missing_command_is_an_error(self):
        code, _, err = self.run_hunt("--runs", "1", "--apply", command="no-such-program-here")
        self.assertEqual(code, 4)


if __name__ == "__main__":
    unittest.main()
