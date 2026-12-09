"""Tests for the stacked-merge flow, on temporary git repositories. git runs for real; the pieces
that ask GitHub are faked: pr-head answers from a table, merge-at-commit squash-merges into the
local "origin" the way GitHub would, pr-push-fixes pushes there, ci-wait answers green (or red)."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from helpers import GitRepos, load_flow, load_piece, records, run_main
from lib import common

stack = load_flow("stacked-merge")
lock_take = load_piece("lock-take")
REAL_RUN_PIECE = common.run_piece
LOCAL_PIECES = ("lock-take", "lock-release")


class StackedMerge(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.stamps = os.path.join(self.folder, "stamps")
        self.locks = os.path.join(self.folder, "locks")
        os.makedirs(self.stamps)
        os.makedirs(self.locks)
        for number in (1, 2, 3):
            with open(os.path.join(self.stamps, f"{number}.md"), "w", encoding="utf-8") as handle:
                handle.write("Verified: tests.\n")
        self.repos = GitRepos()
        self.git = lambda *args: self.repos.git(self.repos.checkout, *args)
        self.base = self.repos.commit({"a.txt": "a\n", "b.txt": "b\n", "c.txt": "c\n"}, "base")
        self.git("push", "--quiet", "origin", "main")
        # The stack: one <- two <- three, each branch made from the one below.
        self.pins = {1: self.repos.commit({"a.txt": "a1\n"}, "one", branch="one", start=self.base)}
        self.pins[2] = self.repos.commit({"b.txt": "b2\n"}, "two", branch="two", start=self.pins[1])
        self.pins[3] = self.repos.commit({"c.txt": "c3\n"}, "three", branch="three", start=self.pins[2])
        self.git("checkout", "--quiet", "main")
        self.publish_all()
        self.bases = {1: "main", 2: "one", 3: "two"}
        self.branches = {1: "one", 2: "two", 3: "three"}
        self.ci_codes = {}
        self.calls = []
        self.push_rejected = False
        self.old_folder = os.getcwd()
        os.chdir(self.repos.checkout)

    def tearDown(self):
        os.chdir(self.old_folder)
        self.repos.cleanup()
        shutil.rmtree(self.folder)

    def publish_all(self):
        self.heads = dict(self.pins)
        for number, sha in self.pins.items():
            # The test's own origin: a forced push here only stands in for GitHub's refs.
            branch = ["one", "two", "three"][number - 1]
            self.git("push", "--quiet", "--force", "origin", f"{sha}:refs/pull/{number}/head",
                     f"{sha}:refs/heads/{branch}")

    def main_moves(self, files):
        self.repos.commit(files, "main moves", branch="main")
        self.git("push", "--quiet", "origin", "main")

    def squash_on_origin(self, number, sha):
        """What GitHub does for a squash merge: one new commit on main with the pull request's tree change."""
        self.git("checkout", "--quiet", "main")
        self.git("fetch", "--quiet", "origin")
        self.git("reset", "--quiet", "--hard", "origin/main")
        self.git("merge", "--squash", sha)
        self.git("commit", "--quiet", "-m", f"squash #{number}")
        self.git("push", "--quiet", "origin", "main")

    def fake_run_piece(self, name, args, stdin_text=None):
        self.calls.append((name, list(args)))
        if name in LOCAL_PIECES:
            return REAL_RUN_PIECE(name, args, stdin_text)
        if name == "pr-head":
            numbers = [int(arg) for arg in args if arg.isdigit()]
            return 0, "".join(json.dumps({"number": n, "state": "open", "head": self.heads[n], "base": self.bases[n],
                                          "branch": self.branches[n]}) + "\n" for n in numbers)
        if name == "ci-wait":
            return self.ci_codes.get(args[0], 0), ""
        if name == "merge-at-commit":
            number, sha = int(args[0]), args[args.index("--sha") + 1]
            if self.heads[number] != sha:
                return 1, ""
            self.squash_on_origin(number, sha)
            return 0, ""
        if name == "pr-retarget":
            self.bases[int(args[0])] = args[args.index("--base") + 1]
            return 0, json.dumps({"action": "retargeted"}) + "\n"
        if name == "pr-push-fixes" and self.push_rejected:
            raise common.ToolError("pr-push-fixes failed: git push failed: rejected (fetch first)")
        if name == "pr-push-fixes":
            number, tree = int(args[0]), args[args.index("--worktree") + 1]
            self.repos.git(tree, "push", "--quiet", "origin", f"HEAD:refs/heads/{self.branches[number]}")
            self.heads[number] = self.repos.git(tree, "rev-parse", "HEAD")
            return 0, json.dumps({"action": "pushed", "new_head": self.heads[number]}) + "\n"
        if name == "comment-stamp":
            return 0, ""
        raise AssertionError(f"unexpected piece {name}")

    def run_stack(self, *argv, cars=None):
        cars = cars or [f"{n}@{self.pins[n]}" for n in (1, 2, 3)]
        base = cars + ["--stamps", self.stamps, "--lock-dir", self.locks, "--repo", "owner/repo"]
        with mock.patch.object(common, "run_piece", self.fake_run_piece):
            code, out, err = run_main(stack, base + list(argv))
        return code, records(out), err

    def called(self, name):
        return [args for piece, args in self.calls if piece == name]

    def origin_file(self, path, ref="main"):
        return self.repos.git(self.repos.origin, "show", f"{ref}:{path}")

    def test_dry_run_simulates_the_stack_and_changes_nothing(self):
        before = self.repos.git(self.repos.origin, "rev-parse", "main")
        code, out, err = self.run_stack()
        self.assertEqual(code, 0, err)
        self.assertEqual([r["clean"] for r in out if r["event"] == "simulated"], [True, True, True])
        self.assertEqual(out[-1]["event"], "dry-run")
        self.assertEqual(self.called("merge-at-commit") + self.called("pr-push-fixes") + self.called("lock-take"), [])
        self.assertEqual(self.repos.git(self.repos.origin, "rev-parse", "main"), before)

    def test_apply_merges_bottom_first_and_never_rewrites_a_branch(self):
        self.main_moves({"d.txt": "d\n"})
        code, out, err = self.run_stack("--apply")
        self.assertEqual(code, 0, err)
        self.assertEqual([r["number"] for r in out if r["event"] == "merged"], [1, 2, 3])
        self.assertEqual([self.origin_file(p) for p in ("a.txt", "b.txt", "c.txt", "d.txt")],
                         ["a1", "b2", "c3", "d"])
        for number in (2, 3):
            new_head = self.repos.git(self.repos.origin, "rev-parse", self.branches[number])
            # A fast-forward of the author's branch: the pin is still in its history.
            self.git("merge-base", "--is-ancestor", self.pins[number], new_head)
            self.assertEqual(self.bases[number], "main")
        merged_heads = [args[args.index("--sha") + 1] for args in self.called("merge-at-commit")]
        self.assertEqual(merged_heads[0], self.pins[1])
        self.assertEqual(os.listdir(self.locks), [])
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)

    def test_a_change_on_top_of_the_bottom_one_does_not_conflict(self):
        # two edits the line one edited: a plain merge of main into two would conflict on a.txt.
        self.pins[2] = self.repos.commit({"a.txt": "a2\n"}, "two edits a", branch="two", start=self.pins[1])
        self.pins[3] = self.repos.commit({"c.txt": "c3\n"}, "three", branch="three", start=self.pins[2])
        self.git("checkout", "--quiet", "main")
        self.publish_all()
        code, out, err = self.run_stack("--apply")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.origin_file("a.txt"), "a2")

    def test_a_real_conflict_stops_the_stack_after_the_bottom(self):
        self.main_moves({"b.txt": "b from main\n"})
        code, out, _ = self.run_stack("--apply")
        self.assertEqual(code, 1)
        refused = [r for r in out if r["event"] == "not-merged"][0]
        self.assertEqual((refused["number"], refused["conflicts"]), (2, ["b.txt"]))
        self.assertEqual(out[-1], dict(out[-1], event="stopped", merged=[1], not_merged=[2, 3]))
        self.assertEqual(self.called("pr-push-fixes"), [])
        self.assertEqual(os.listdir(self.locks), [])

    def test_the_dry_run_finds_the_conflict_too(self):
        self.main_moves({"b.txt": "b from main\n"})
        code, out, _ = self.run_stack()
        self.assertEqual(code, 1)
        self.assertEqual([r["clean"] for r in out if r["event"] == "simulated"], [True, False])

    def test_a_rejected_push_stops_the_stack_cleanly(self):
        self.push_rejected = True
        code, out, _ = self.run_stack("--apply")
        self.assertEqual(code, 1)
        refused = [r for r in out if r["event"] == "not-merged"][0]
        self.assertEqual(refused["number"], 2)
        self.assertIn("rejected", refused["reason"])
        self.assertEqual(os.listdir(self.locks), [])
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)

    def test_red_ci_stops_before_merging(self):
        self.ci_codes[self.pins[1]] = 1
        code, out, _ = self.run_stack("--apply")
        self.assertEqual(code, 1)
        self.assertEqual(self.called("merge-at-commit"), [])

    def test_a_broken_chain_is_refused(self):
        self.bases[3] = "main"
        code, out, _ = self.run_stack()
        self.assertEqual(code, 1)
        self.assertIn("#3 is based on main, not two", out[0]["problems"])

    def test_a_moved_head_is_refused(self):
        self.heads[2] = "f" * 40
        code, out, _ = self.run_stack("--apply")
        self.assertEqual(code, 1)
        self.assertEqual(self.called("lock-take"), [])

    def test_cars_need_full_shas(self):
        code, _, err = self.run_stack(cars=["1@abc"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
