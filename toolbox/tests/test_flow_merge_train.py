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



NOT_MERGEABLE = "gh api failed: gh: Pull Request is not mergeable (HTTP 405)"


class CarSync(TrainBase):
    """After a green train, GitHub refuses a car because the cars merged before it moved the base.
    git, pr-sync, keep-both-sides and carry-over run for real on temporary repositories; GitHub
    (merge-at-commit, pr-head, pr-push-fixes, comment-stamp) is faked."""

    def setUp(self):
        super().setUp()
        self.repos = GitRepos()
        self.base_sha = self.repos.commit({"app.py": "x = 1\n", "CHANGELOG.md": "# Changes\n\n- base\n"}, "base")
        self.repos.git(self.repos.checkout, "push", "--quiet", "origin", "main")
        # What car 1's merge puts on main (a squash merge); car 2 then conflicts in the changelog.
        self.car1_files = {"one.py": "one\n", "CHANGELOG.md": "# Changes\n\n- base\n- one\n"}
        self.car2_files = {"two.py": "two\n", "CHANGELOG.md": "# Changes\n\n- base\n- two\n"}
        self.own_refusal = None        # merge-at-commit's own refusal of car 2, instead of GitHub's
        self.push_refusal = None       # pr-push-fixes refuses (a fork without maintainer edits)
        self.carry_over_differs = False
        self.origin_gone_after_car1 = False
        self.pushed_head = None
        self.old_folder = os.getcwd()

    def tearDown(self):
        os.chdir(self.old_folder)
        self.repos.cleanup()
        super().tearDown()

    def make_cars(self):
        car1 = self.repos.commit(self.car1_files, "car 1", branch="topic1", start=self.base_sha)
        car2 = self.repos.commit(self.car2_files, "car 2", branch="topic2", start=self.base_sha)
        self.repos.publish_pull(1, car1)
        self.repos.publish_pull(2, car2)
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "--detach", self.base_sha)
        self.heads = {1: car1, 2: car2}
        os.chdir(self.repos.checkout)
        return car1, car2

    def fake_run_piece(self, name, args, stdin_text=None):
        if name in ("train-build", "train-holds"):
            self.calls.append((name, list(args)))
            cars = [1, 2]
            if name == "train-holds":
                return 0, "".join(json.dumps({"number": n, "head": self.heads[n]}) + "\n" for n in cars)
            lines = [{"number": n, "head": self.heads[n], "held": True} for n in cars]
            lines.append({"train": "merge-train", "head": self.train_head, "base_sha": self.base_sha, "held": cars})
            return 0, "".join(json.dumps(line) + "\n" for line in lines)
        if name == "merge-at-commit":
            self.calls.append((name, list(args)))
            number, sha = int(args[0]), args[2]
            if number == 1:   # car 1 is squash-merged: main moves
                self.repos.git(self.repos.checkout, "checkout", "--quiet", "main")
                self.repos.commit(self.car1_files, "car 1 (squash)", branch="main")
                self.repos.git(self.repos.checkout, "push", "--quiet", "origin", "main")
                self.repos.git(self.repos.checkout, "checkout", "--quiet", "--detach")
                if self.origin_gone_after_car1:   # the next fetch of the base fails: git says no
                    self.repos.git(self.repos.checkout, "remote", "set-url", "origin",
                                   os.path.join(self.repos.root, "gone.git"))
                return 0, json.dumps({"number": 1, "merged": True}) + "\n"
            if sha == self.heads[2]:
                refused = self.own_refusal or NOT_MERGEABLE
                return 1, json.dumps({"number": 2, "merged": False, "refused": refused}) + "\n"
            return 0, json.dumps({"number": 2, "sha": sha, "merged": True}) + "\n"
        if name == "carry-over" and self.carry_over_differs:
            self.calls.append((name, list(args)))
            return 1, json.dumps({"same": False, "reason": "app.py differs", "differs": ["app.py"]}) + "\n"
        if name == "pr-push-fixes":
            self.calls.append((name, list(args)))
            if self.push_refusal:
                return 1, json.dumps({"action": "refused", "reason": self.push_refusal}) + "\n"
            tree = args[args.index("--worktree") + 1]
            self.pushed_head = self.repos.git(tree, "rev-parse", "HEAD")
            return 0, json.dumps({"action": "pushed", "new_head": self.pushed_head}) + "\n"
        if name == "pr-head":
            number = int(args[0])
            head = self.pushed_head if number == 2 and self.pushed_head else self.heads[number]
            return 0, json.dumps({"number": number, "state": "open", "head": head}) + "\n"
        if name in ("pr-sync", "carry-over", "keep-both-sides"):
            self.calls.append((name, list(args)))
            return REAL_RUN_PIECE(name, args, stdin_text)
        return super().fake_run_piece(name, args, stdin_text)

    def run_cars(self):
        car1, car2 = self.make_cars()
        return self.run_train(f"1@{car1}", f"2@{car2}", "--apply", queue=False)

    def events(self, out, name):
        return [record for record in out if record["event"] == name]

    def test_append_only_conflicts_are_synced_and_the_car_merged_at_its_new_head(self):
        code, out, err = self.run_cars()
        self.assertEqual(code, 0, err)
        car2 = self.heads[2]
        synced = self.events(out, "car-synced")[0]
        new_head = synced["new_head"]
        self.assertEqual(synced["files"], ["CHANGELOG.md"])
        self.assertEqual([args[2] for args in self.called("merge-at-commit") if args[0] == "2"], [car2, new_head])
        # The new head is a merge of main into the car, with both sides of the changelog.
        parents = self.repos.git(self.repos.checkout, "rev-list", "--parents", "-n", "1", new_head).split()[1:]
        self.assertEqual(parents[0], car2)
        changelog = self.repos.git(self.repos.checkout, "show", f"{new_head}:CHANGELOG.md")
        self.assertIn("- one", changelog)
        self.assertIn("- two", changelog)
        merged = [record for record in self.events(out, "merged") if record["number"] == 2][0]
        self.assertEqual((merged["head"], merged["tested_head"]), (new_head, car2))
        stamp = [args for args in self.called("comment-stamp") if args[0] == "2"][0]
        self.assertEqual(stamp[stamp.index("--merged-at") + 1], new_head)
        note = stamp[stamp.index("--note") + 1]
        self.assertIn(f"Carried over: tested at {car2[:12]}", note)
        self.assertIn("both sides in CHANGELOG.md", note)
        self.assertIn(f"{new_head[:12]} holds the same own change", note)
        # The carry-over check left out only the files whose both sides were kept.
        carry = self.called("carry-over")[0]
        self.assertEqual(carry[:2], [car2, new_head])
        self.assertEqual(carry[carry.index("--ignore") + 1], "CHANGELOG.md")
        # The temporary worktree and its branch are gone.
        self.assertEqual(len(self.repos.git(self.repos.checkout, "worktree", "list").splitlines()), 1)
        self.assertEqual(self.repos.git(self.repos.checkout, "branch", "--list", "merge-train-sync-2"), "")

    def test_a_code_conflict_leaves_the_car_out_as_before(self):
        self.car1_files["app.py"] = "x = 'one'\n"
        self.car2_files["app.py"] = "x = 'two'\n"
        code, out, _ = self.run_cars()
        self.assertEqual(code, 1)
        refused = self.events(out, "car-sync-refused")[0]
        self.assertEqual(refused["files"], ["app.py"])
        self.assertEqual(self.called("pr-sync"), [])
        self.assertEqual(self.called("pr-push-fixes"), [])
        self.assertEqual([r["number"] for r in self.events(out, "not-merged")], [2])

    def test_a_branch_the_flow_may_not_push_to_is_left_out(self):
        self.push_refusal = "the contributor did not allow edits by maintainers"
        code, out, _ = self.run_cars()
        self.assertEqual(code, 1)
        self.assertIn("not pushed: the contributor did not allow edits", self.events(out, "car-sync-refused")[0]["reason"])
        self.assertEqual(len([args for args in self.called("merge-at-commit") if args[0] == "2"]), 1)
        self.assertEqual(self.events(out, "car-synced"), [])

    def test_an_own_change_that_differs_after_the_sync_is_not_pushed(self):
        self.carry_over_differs = True
        code, out, _ = self.run_cars()
        self.assertEqual(code, 1)
        self.assertIn("its own change differs", self.events(out, "car-sync-refused")[0]["reason"])
        self.assertEqual(self.called("pr-push-fixes"), [])

    def test_a_refusal_made_before_asking_github_is_never_synced(self):
        self.own_refusal = "its head moved: it is now 0123456789ab, not the reviewed one"
        code, out, _ = self.run_cars()
        self.assertEqual(code, 1)
        self.assertEqual(self.events(out, "car-sync-refused"), [])
        self.assertEqual(self.called("pr-sync"), [])
        self.assertEqual(self.called("pr-push-fixes"), [])

    def test_a_failing_sync_leaves_the_car_out_and_the_train_goes_on(self):
        self.origin_gone_after_car1 = True
        code, out, _ = self.run_cars()
        self.assertEqual(code, 1)
        self.assertIn("the sync failed", self.events(out, "car-sync-refused")[0]["reason"])
        self.assertEqual([r["number"] for r in self.events(out, "not-merged")], [2])
        self.assertEqual([r["number"] for r in self.events(out, "merged")], [1])

    def test_a_refusal_with_no_conflict_is_not_synced(self):
        self.car1_files = {"one.py": "one\n"}   # car 1 leaves the changelog alone: no conflict
        code, out, _ = self.run_cars()
        self.assertEqual(code, 1)
        self.assertIn("no conflict with origin/main", self.events(out, "car-sync-refused")[0]["reason"])
        self.assertEqual(self.called("pr-sync"), [])

if __name__ == "__main__":
    unittest.main()
