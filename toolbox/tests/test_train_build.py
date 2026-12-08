"""Tests for train-build, against temporary local git repositories (no network; gh is faked)."""
import os
import unittest

from helpers import GitPassThrough, GitRepos, fake_pull, gh_get, load_piece, records, run_main
from lib import common

piece = load_piece("train-build")
REAL_RUN = common.run


class TrainBuild(unittest.TestCase):
    def setUp(self):
        self.repos = GitRepos()
        base = self.repos.commit({"CHANGELOG.md": "# Changes\n- base\n", "app.py": "x = 1\n"}, "base")
        self.repos.git(self.repos.checkout, "push", "--quiet", "origin", "main")
        # 1: a clean change. 2: a changelog line (conflicts with 3 only in the changelog).
        # 3: another changelog line. 4: a code conflict with 1.
        self.heads = {
            1: self.repos.commit({"app.py": "x = 2\n"}, "one", branch="b1", start=base),
            2: self.repos.commit({"CHANGELOG.md": "# Changes\n- two\n- base\n"}, "two", branch="b2", start=base),
            3: self.repos.commit({"CHANGELOG.md": "# Changes\n- three\n- base\n"}, "three", branch="b3", start=base),
            4: self.repos.commit({"app.py": "x = 4\n"}, "four", branch="b4", start=base),
        }
        for number, sha in self.heads.items():
            self.repos.publish_pull(number, sha)
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "main")
        self.answers = {gh_get(f"repos/owner/repo/pulls/{n}"): fake_pull(n, sha) for n, sha in self.heads.items()}
        self.old_folder = os.getcwd()
        os.chdir(self.repos.checkout)

    def tearDown(self):
        os.chdir(self.old_folder)
        self.repos.cleanup()

    def build(self, *argv):
        runner = GitPassThrough(self.answers, REAL_RUN)
        code, out, err = run_main(piece, list(argv) + ["--branch", "train", "--repo", "owner/repo"], runner)
        return code, records(out), runner

    def test_holds_clean_and_changelog_merges_and_leaves_out_code_conflicts(self):
        code, out, _ = self.build("1", "2", "3", "4")
        self.assertEqual(code, 0)
        held = {r["number"]: r["held"] for r in out if "number" in r}
        self.assertEqual(held, {1: True, 2: True, 3: True, 4: False})
        train = out[-1]
        self.assertEqual(train["held"], [1, 2, 3])
        self.assertFalse(train["pushed"])
        # The dry run pushed nothing and left no worktree behind.
        self.assertEqual(self.repos.git(self.repos.origin, "branch", "--list", "train"), "")
        self.assertEqual(len(self.repos.git(self.repos.checkout, "worktree", "list").splitlines()), 1)

    def test_apply_pushes_the_train_and_it_holds_both_changelog_lines(self):
        code, out, _ = self.build("1", "2", "3", "--apply")
        train_head = out[-1]["head"]
        self.assertEqual(self.repos.git(self.repos.origin, "rev-parse", "train"), train_head)
        changelog = self.repos.git(self.repos.checkout, "show", f"{train_head}:CHANGELOG.md")
        self.assertIn("- two", changelog)
        self.assertIn("- three", changelog)
        self.assertNotIn("<<<<<<<", changelog)

    def test_a_head_git_refuses_without_a_conflict_is_left_out(self):
        # A branch with no common history: git refuses the merge with exit code 1 and no
        # conflicted file. It must be reported as left out, never as "merged in".
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "--orphan", "lonely")
        self.repos.git(self.repos.checkout, "rm", "-rf", "--quiet", ".")
        lonely = self.repos.commit({"other.txt": "unrelated\n"}, "lonely", branch="lonely")
        self.repos.publish_pull(5, lonely)
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "main")
        self.answers[gh_get("repos/owner/repo/pulls/5")] = fake_pull(5, lonely)
        code, out, _ = self.build("1", "5")
        held = {r["number"]: (r["held"], r["reason"]) for r in out if "number" in r}
        self.assertEqual(held[1], (True, "merged in"))
        self.assertFalse(held[5][0])
        self.assertIn("did not merge", held[5][1])
        self.assertEqual(out[-1]["held"], [1])

    def test_moved_pin_and_protected_branch(self):
        code, out, _ = self.build("1@" + "0" * 40)
        self.assertEqual(code, 1)
        self.assertIn("head moved", out[0]["reason"])
        runner = GitPassThrough(self.answers, REAL_RUN)
        self.assertEqual(run_main(piece, ["1", "--branch", "main", "--repo", "owner/repo"], runner)[0], 2)


if __name__ == "__main__":
    unittest.main()
