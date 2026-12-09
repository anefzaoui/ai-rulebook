"""Tests for the merge-train flow. Queue, stamp, hold and lock files are real (in a temporary
folder); the pieces that reach git or GitHub (train-build, ci-wait, train-holds, merge-at-commit,
comment-stamp) are faked, so nothing is pushed or merged."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from helpers import GitRepos, load_flow, load_piece, records, run_main
from lib import common

train = load_flow("merge-train")
lock_take = load_piece("lock-take")
REAL_RUN_PIECE = common.run_piece
A, B, C = "a" * 40, "b" * 40, "c" * 40
LOCAL_PIECES = ("queue-next", "lock-take", "lock-release")


class TrainBase(unittest.TestCase):
    """Folders, fakes and helpers shared by the tests below."""

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.queue = os.path.join(self.folder, "queue.txt")
        self.done = os.path.join(self.folder, "queue.done")
        self.stamps = os.path.join(self.folder, "stamps")
        self.locks = os.path.join(self.folder, "locks")
        self.hold = os.path.join(self.folder, "line.hold")
        os.makedirs(self.stamps)
        os.makedirs(self.locks)
        with open(self.queue, "w", encoding="utf-8") as handle:
            handle.write(f"1 {A}\n2 {B}\n3 {C}\n")
        for number in (1, 2, 3):
            with open(os.path.join(self.stamps, f"{number}.md"), "w", encoding="utf-8") as handle:
                handle.write("Verified: tests.\n")
        self.calls = []
        self.held = [1, 2]          # what the fake train-build holds (3 conflicts)
        self.ci_code = 0
        self.merge_codes = {}
        self.hold_seen_at_lock = None
        self.train_head, self.base_sha = "d" * 40, "e" * 40

    def tearDown(self):
        shutil.rmtree(self.folder)

    def fake_run_piece(self, name, args, stdin_text=None):
        self.calls.append((name, list(args)))
        if name == "lock-take":
            self.hold_seen_at_lock = os.path.exists(self.hold)
        if name in LOCAL_PIECES:
            return REAL_RUN_PIECE(name, args, stdin_text)
        if name == "train-build":
            heads = {1: A, 2: B, 3: C}
            cars = [int(arg.split("@")[0]) for arg in args if arg[:1].isdigit()]
            lines = [{"number": n, "head": heads[n], "held": n in self.held,
                      "reason": None if n in self.held else "conflict in app.py"} for n in cars]
            lines.append({"train": "merge-train", "head": self.train_head, "base_sha": self.base_sha,
                          "held": [n for n in cars if n in self.held], "pushed": "--apply" in args})
            return 0, "".join(json.dumps(line) + "\n" for line in lines)
        if name == "ci-wait":
            return self.ci_code, ""
        if name == "train-holds":
            heads = {1: A, 2: B, 3: C}
            return 0, "".join(json.dumps({"number": n, "head": heads[n], "train_head": "d" * 40}) + "\n"
                              for n in self.held)
        if name == "merge-at-commit":
            return self.merge_codes.get(int(args[0]), 0), ""
        if name == "comment-stamp":
            return 0, ""
        raise AssertionError(f"unexpected piece {name}")

    def run_train(self, *argv, queue=True):
        base = ["--branch", "merge-train", "--stamps", self.stamps, "--lock-dir", self.locks,
                "--repo", "owner/repo"]
        if queue:
            base += ["--queue", self.queue, "--done", self.done, "--hold", self.hold]
        with mock.patch.object(common, "run_piece", self.fake_run_piece):
            code, out, err = run_main(train, base + list(argv))
        return code, records(out), err

    def called(self, name):
        return [args for piece, args in self.calls if piece == name]

    def done_lines(self):
        if not os.path.exists(self.done):
            return []
        with open(self.done, encoding="utf-8") as handle:
            return handle.read().splitlines()


class MergeTrain(TrainBase):
    def test_dry_run_builds_without_pushing_and_takes_nothing(self):
        code, out, _ = self.run_train()
        self.assertEqual(code, 0)
        self.assertNotIn("--apply", self.called("train-build")[0])
        self.assertEqual(out[-1]["event"], "dry-run")
        self.assertEqual(out[-1]["would_hold"], [1, 2])
        self.assertEqual(out[-1]["left_out"], [{"number": 3, "reason": "conflict in app.py"}])
        self.assertEqual(self.called("lock-take"), [])
        self.assertEqual(self.called("merge-at-commit"), [])
        self.assertFalse(os.path.exists(os.path.join(self.stamps, "train.jsonl")))

    def test_apply_holds_the_line_merges_what_the_train_holds_and_puts_back_the_rest(self):
        code, out, _ = self.run_train("--apply")
        self.assertEqual(code, 0)
        self.assertTrue(self.hold_seen_at_lock)  # the line was held before the train waited for it
        self.assertIn("--apply", self.called("train-build")[0])
        self.assertEqual([args[0] for args in self.called("merge-at-commit")], ["1", "2"])
        self.assertEqual(self.called("merge-at-commit")[0][:3], ["1", "--sha", A])
        self.assertEqual(self.done_lines(), [f"1 {A}", f"2 {B}"])
        put_back = [r for r in out if r["event"] == "put-back"][0]
        self.assertEqual(put_back["numbers"], [3])
        self.assertFalse(os.path.exists(self.hold))
        self.assertEqual(os.listdir(self.locks), [])
        self.assertTrue(os.path.exists(os.path.join(self.stamps, "train.jsonl")))

    def test_red_ci_merges_nothing_and_keeps_the_line_held_for_a_person(self):
        self.ci_code = 1
        code, out, _ = self.run_train("--apply")
        self.assertEqual(code, 1)
        self.assertEqual(self.called("merge-at-commit"), [])
        self.assertNotIn("put-back", [r["event"] for r in out])
        kept = [r for r in out if r["event"] == "kept-hold"][0]
        self.assertEqual(kept["numbers"], [1, 2, 3])
        self.assertIn("CI is not green", kept["reason"])
        with open(self.hold, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("CI is not green", text)
        self.assertIn("Delete this file", text)
        self.assertEqual(os.listdir(self.locks), [])
        self.assertEqual(self.done_lines(), [])

    def test_a_refused_merge_is_reported_and_not_marked_done(self):
        self.merge_codes[1] = 1
        code, out, _ = self.run_train("--apply")
        self.assertEqual(code, 1)
        self.assertEqual(self.done_lines(), [f"2 {B}"])
        self.assertEqual(len(self.called("comment-stamp")), 1)
        self.assertEqual([r for r in out if r["event"] == "kept-hold"][0]["numbers"], [1, 3])
        self.assertTrue(os.path.exists(self.hold))

    def test_a_hold_file_that_was_there_before_is_kept(self):
        with open(self.hold, "w", encoding="utf-8") as handle:
            handle.write("a person's hold\n")
        self.run_train("--apply")
        self.assertTrue(os.path.exists(self.hold))

    def test_busy_line_means_no_train(self):
        self.assertEqual(run_main(lock_take, ["merge-line", "--dir", self.locks, "--apply"])[0], 0)
        code, out, _ = self.run_train("--apply", "--lock-wait", "0")
        self.assertEqual(code, 3)
        self.assertEqual(self.called("train-build"), [])
        self.assertFalse(os.path.exists(self.hold))

    def test_cars_from_the_command_line_and_missing_stamps(self):
        os.remove(os.path.join(self.stamps, "2.md"))
        code, out, _ = self.run_train("1", f"2@{B}", queue=False)
        self.assertEqual(code, 0)
        self.assertEqual(out[0]["event"], "skipped")
        build_args = self.called("train-build")[0]
        self.assertIn("1", build_args)
        self.assertNotIn(f"2@{B}", build_args)

    def test_cars_or_queue_not_both(self):
        code, _, err = self.run_train("1")
        self.assertEqual(code, 2)

    def test_queue_mode_needs_a_hold_file(self):
        with mock.patch.object(common, "run_piece", self.fake_run_piece):
            code, _, err = run_main(train, ["--branch", "t", "--stamps", self.stamps, "--queue", self.queue,
                                            "--done", self.done])
        self.assertEqual(code, 2)
        self.assertIn("--hold", err)

    def test_pre_check_needs_its_files(self):
        code, _, err = self.run_train("--pre-check", "{python} tools/check.py")
        self.assertEqual(code, 2)


CHECK = (
    "import os, sys\n"
    "here = os.path.dirname(os.path.abspath(__file__))\n"
    "# Like a real lint script: it needs a sibling file next to itself.\n"
    "if not os.path.exists(os.path.join(here, 'rules.txt')):\n"
    "    sys.exit('no rules.txt next to the check')\n"
    "sys.exit(1 if os.path.exists('bad.txt') else 0)\n"
)


class PreCheck(TrainBase):
    """The pre-check runs for real, in a worktree of a real train head (git on a temporary repo)."""

    def setUp(self):
        super().setUp()
        self.repos = GitRepos()
        os.makedirs(os.path.join(self.repos.checkout, "tools"))
        self.base_sha = self.repos.commit({"tools/check.py": CHECK, "tools/rules.txt": "rules\n",
                                           "app.py": "x = 1\n"}, "base")
        self.old_folder = os.getcwd()
        os.chdir(self.repos.checkout)

    def tearDown(self):
        os.chdir(self.old_folder)
        self.repos.cleanup()
        super().tearDown()

    def pre_check_events(self, out):
        return [r for r in out if r["event"] == "pre-check"]

    def test_runs_inside_the_train_tree_and_passes(self):
        self.train_head = self.repos.commit({"app.py": "x = 2\n"}, "train", branch="train", start=self.base_sha)
        code, out, err = self.run_train("--apply", "--pre-check", "{python} tools/check.py",
                                        "--pre-check-file", "tools/")
        self.assertEqual(code, 0, err)
        event = self.pre_check_events(out)[0]
        self.assertTrue(event["passed"])
        self.assertEqual(event["check_files_from"], "train")
        self.assertEqual(len(self.repos.git(self.repos.checkout, "worktree", "list").splitlines()), 1)

    def test_a_failing_pre_check_merges_nothing_and_keeps_the_hold(self):
        self.train_head = self.repos.commit({"bad.txt": "x\n"}, "train", branch="train", start=self.base_sha)
        code, out, _ = self.run_train("--apply", "--pre-check", "{python} tools/check.py",
                                      "--pre-check-file", "tools/")
        self.assertEqual(code, 1)
        self.assertFalse(self.pre_check_events(out)[0]["passed"])
        self.assertEqual(self.called("ci-wait"), [])
        self.assertEqual(self.called("merge-at-commit"), [])
        self.assertTrue(os.path.exists(self.hold))

    def test_a_check_changed_by_the_train_runs_as_the_base_has_it(self):
        lenient = "import sys\nsys.exit(0)\n"     # a pull request that "fixes" the check to pass
        self.train_head = self.repos.commit({"bad.txt": "x\n", "tools/check.py": lenient}, "train",
                                            branch="train", start=self.base_sha)
        code, out, _ = self.run_train("--apply", "--pre-check", "{python} tools/check.py",
                                      "--pre-check-file", "tools/")
        event = self.pre_check_events(out)[0]
        self.assertEqual(event["check_files_from"], "base")
        self.assertEqual(event["changed_by_train"], ["tools/check.py"])
        self.assertFalse(event["passed"])
        self.assertEqual(code, 1)

    def test_dry_run_runs_the_pre_check_too(self):
        self.train_head = self.repos.commit({"app.py": "x = 2\n"}, "train", branch="train", start=self.base_sha)
        code, out, _ = self.run_train("--pre-check", "{python} tools/check.py", "--pre-check-file", "tools/")
        self.assertEqual(code, 0)
        self.assertTrue(self.pre_check_events(out)[0]["passed"])
        self.assertFalse(os.path.exists(self.hold))


if __name__ == "__main__":
    unittest.main()
