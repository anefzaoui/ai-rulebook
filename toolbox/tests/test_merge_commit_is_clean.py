"""Tests for merge-commit-is-clean, against a temporary local git repository (no network)."""
import os
import unittest

from helpers import GitRepos, load_piece, records, run_main

piece = load_piece("merge-commit-is-clean")


class MergeCommitIsClean(unittest.TestCase):
    def setUp(self):
        self.repos = GitRepos()
        base = self.repos.commit({"a.txt": "a\n", "b.txt": "b\n"}, "base")
        self.repos.commit({"a.txt": "a2\n"}, "side", branch="side", start=base)
        self.repos.commit({"b.txt": "b2\n"}, "main change", branch="main")
        self.old_folder = os.getcwd()
        os.chdir(self.repos.checkout)

    def tearDown(self):
        os.chdir(self.old_folder)
        self.repos.cleanup()

    def test_plain_merge_is_clean(self):
        self.repos.git(self.repos.checkout, "merge", "--quiet", "--no-edit", "side")
        code, out, _ = run_main(piece, ["HEAD"])
        self.assertEqual((code, records(out)[0]["clean"]), (0, True))

    def test_merge_with_an_extra_change_is_not(self):
        self.repos.git(self.repos.checkout, "merge", "--quiet", "--no-commit", "side")
        with open(os.path.join(self.repos.checkout, "b.txt"), "w", encoding="utf-8") as handle:
            handle.write("sneaked in\n")
        self.repos.git(self.repos.checkout, "commit", "--quiet", "-am", "merge side")
        code, out, _ = run_main(piece, ["HEAD"])
        self.assertEqual(code, 1)
        self.assertEqual(records(out)[0]["files"], ["b.txt"])

    def test_not_a_merge_commit(self):
        self.assertEqual(run_main(piece, ["HEAD"])[0], 2)


if __name__ == "__main__":
    unittest.main()
