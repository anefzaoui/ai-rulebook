"""Tests for the merge-line flow. The queue, done, stamp and lock files are real (in a temporary
folder); the merge-pinned recipe and the clock are faked, so nothing is merged and nothing waits."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from helpers import load_flow, load_piece, records, run_main
from lib import flow

line = load_flow("merge-line")
lock_take = load_piece("lock-take")
A, B, C = "a" * 40, "b" * 40, "c" * 40


class FakeTime:
    """A clock that only moves when the flow sleeps; `on_sleep` runs at each sleep."""

    def __init__(self, on_sleep=None):
        self.now = 0.0
        self.sleeps = []
        self.on_sleep = on_sleep

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds
        if self.on_sleep:
            self.on_sleep()


class MergeLine(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.queue = os.path.join(self.folder, "queue.txt")
        self.done = os.path.join(self.folder, "queue.done")
        self.stamps = os.path.join(self.folder, "stamps")
        self.locks = os.path.join(self.folder, "locks")
        self.hold = os.path.join(self.folder, "line.hold")
        self.log = os.path.join(self.folder, "line.log")
        os.makedirs(self.stamps)
        os.makedirs(self.locks)
        self.write(self.queue, f"# merge order\n1 {A}\n2 {B}\n")
        for number in (1, 2, 3):
            self.write(os.path.join(self.stamps, f"{number}.md"), "Verified: tests.\n")
        self.recipe_calls = []
        self.recipe_codes = {}
        self.during_merge = None
        self.time = FakeTime()

    def tearDown(self):
        shutil.rmtree(self.folder)

    def write(self, path, text, mode="w"):
        with open(path, mode, encoding="utf-8") as handle:
            handle.write(text)

    def fake_recipe(self, name, args, settings=None, shell="sh"):
        self.recipe_calls.append((name, list(args), settings))
        number = int(args[-3])
        if self.during_merge:
            self.during_merge(number)
        return self.recipe_codes.get(number, 0)

    def run_line(self, *argv):
        base = ["--queue", self.queue, "--done", self.done, "--stamps", self.stamps,
                "--lock-dir", self.locks, "--repo", "owner/repo"]
        with mock.patch.object(flow, "recipe", self.fake_recipe), \
                mock.patch.object(flow, "clock", self.time.clock), \
                mock.patch.object(flow, "sleep", self.time.sleep):
            code, out, err = run_main(line, base + list(argv))
        return code, records(out), err

    def done_lines(self):
        if not os.path.exists(self.done):
            return []
        with open(self.done, encoding="utf-8") as handle:
            return handle.read().splitlines()

    def events(self, out):
        return [record["event"] for record in out]

    def test_dry_run_checks_the_first_entry_only_and_writes_nothing(self):
        code, out, _ = self.run_line()
        self.assertEqual(code, 0)
        self.assertEqual(len(self.recipe_calls), 1)
        name, args, settings = self.recipe_calls[0]
        self.assertEqual(name, "merge-pinned")
        self.assertNotIn("--apply", args)
        self.assertEqual(args[:2], [1, A])
        self.assertEqual(settings["REPO"], "owner/repo")
        self.assertEqual(self.done_lines(), [])
        self.assertEqual(os.listdir(self.locks), [])
        self.assertEqual(self.events(out), ["dry-run"])

    def test_apply_merges_in_order_marks_done_and_releases_the_lock(self):
        code, out, _ = self.run_line("--apply", "--log", self.log)
        self.assertEqual(code, 0)
        self.assertEqual([call[1][:3] for call in self.recipe_calls], [["--apply", 1, A], ["--apply", 2, B]])
        self.assertEqual(self.done_lines(), [f"1 {A}", f"2 {B}"])
        self.assertEqual(self.events(out), ["started", "lock-taken", "merging", "merged", "merging", "merged",
                                            "idle-exit", "lock-released"])
        self.assertEqual(os.listdir(self.locks), [])
        with open(self.log, encoding="utf-8") as handle:
            self.assertEqual(len(handle.read().splitlines()), len(out))

    def test_a_refusal_is_logged_and_the_line_goes_on(self):
        self.recipe_codes[1] = 1
        code, out, _ = self.run_line("--apply")
        self.assertEqual(code, 0)
        results = [(r["event"], r.get("number")) for r in out if r["event"] in ("merged", "not-merged")]
        self.assertEqual(results, [("not-merged", 1), ("merged", 2)])
        self.assertEqual(self.done_lines(), [f"1 {A}", f"2 {B}"])

    def test_an_entry_without_a_stamp_is_skipped(self):
        os.remove(os.path.join(self.stamps, "2.md"))
        code, out, _ = self.run_line("--apply")
        self.assertIn("skipped", self.events(out))
        self.assertEqual(len(self.recipe_calls), 1)
        self.assertEqual(self.done_lines(), [f"1 {A}", f"2 {B}"])

    def test_entries_appended_while_it_runs_are_merged(self):
        def append_once(number):
            if number == 1:
                self.write(self.queue, f"3 {C}\n", mode="a")
        self.during_merge = append_once
        self.run_line("--apply")
        self.assertEqual([call[1][1] for call in self.recipe_calls], [1, 2, 3])

    def test_hold_file_pauses_until_it_is_removed(self):
        self.write(self.hold, "a merge train is running\n")
        self.time.on_sleep = lambda: os.path.exists(self.hold) and os.remove(self.hold)
        code, out, _ = self.run_line("--apply", "--hold", self.hold, "--idle-exit", "120", "--poll", "30")
        self.assertEqual(code, 0)
        self.assertEqual(self.events(out)[2:5], ["paused", "resumed", "merging"])
        self.assertEqual(len(self.recipe_calls), 2)
        self.assertEqual(self.events(out)[-2], "idle-exit")

    def test_a_long_hold_ends_the_line_and_frees_the_lock(self):
        self.write(self.hold, "held\n")
        code, out, _ = self.run_line("--apply", "--hold", self.hold, "--idle-exit", "90", "--poll", "30")
        self.assertEqual(code, 0)
        self.assertEqual(self.recipe_calls, [])
        exit_event = [r for r in out if r["event"] == "idle-exit"][0]
        self.assertTrue(exit_event["held"])
        self.assertEqual(self.time.sleeps, [30, 30, 30])
        self.assertEqual(os.listdir(self.locks), [])

    def test_waits_for_new_entries_until_idle_exit(self):
        def append_at_first_sleep():
            if len(self.time.sleeps) == 1:
                self.write(self.queue, f"3 {C}\n", mode="a")
        self.time.on_sleep = append_at_first_sleep
        self.run_line("--apply", "--idle-exit", "60", "--poll", "30")
        self.assertEqual([call[1][1] for call in self.recipe_calls], [1, 2, 3])

    def test_lock_held_by_another_line_means_nothing_is_done(self):
        other = run_main(lock_take, ["merge-line", "--dir", self.locks, "--apply"])
        self.assertEqual(other[0], 0)
        code, out, _ = self.run_line("--apply", "--lock-wait", "0")
        self.assertEqual(code, 3)
        self.assertEqual(self.recipe_calls, [])
        self.assertEqual(self.events(out)[-1], "lock-busy")


if __name__ == "__main__":
    unittest.main()
