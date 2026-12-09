"""Tests for check-in-tree, on temporary git repositories: the check really runs, inside a real
temporary worktree (no network, nothing faked)."""
import json
import os
import shutil
import tempfile
import unittest

from helpers import GitRepos, load_piece, records, run_main

piece = load_piece("check-in-tree")
CHECK = (
    "import os, sys\n"
    "here = os.path.dirname(os.path.abspath(__file__))\n"
    "# Like an import-list check: it needs its list next to itself.\n"
    "allowed = open(os.path.join(here, 'allowed.txt')).read().split()\n"
    "used = open('uses.txt').read().split()\n"
    "bad = [name for name in used if name not in allowed]\n"
    "print('not on the oldest system:', ' '.join(bad) if bad else 'none')\n"
    "sys.exit(1 if bad else 0)\n"
)


class CheckInTree(unittest.TestCase):
    def setUp(self):
        self.repos = GitRepos()
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        os.makedirs(os.path.join(self.repos.checkout, "tools"))
        self.base = self.repos.commit({"tools/check.py": CHECK, "tools/allowed.txt": "Open Close\n",
                                       "uses.txt": "Open\n"}, "base")
        self.old_folder = os.getcwd()
        os.chdir(self.repos.checkout)

    def tearDown(self):
        os.chdir(self.old_folder)
        self.repos.cleanup()
        shutil.rmtree(self.folder)

    def check(self, head, *argv):
        base = [head, "--base", self.base]
        if "--config" not in argv:
            base += ["--command", "{python} tools/check.py", "--check-file", "tools/"]
        code, out, err = run_main(piece, base + list(argv))
        return code, records(out)[0], err

    def worktrees(self):
        return len(self.repos.git(self.repos.checkout, "worktree", "list").splitlines())

    def test_passes_inside_the_tree(self):
        head = self.repos.commit({"uses.txt": "Open Close\n"}, "ok", branch="bump", start=self.base)
        code, record, err = self.check(head)
        self.assertEqual((code, record["passed"], record["check_files_from"]), (0, True, "head"))
        self.assertIn("none", err)
        self.assertEqual(self.worktrees(), 1)

    def test_fails_and_keeps_the_tail(self):
        head = self.repos.commit({"uses.txt": "Open NewerCall\n"}, "bump", branch="bump", start=self.base)
        code, record, _ = self.check(head)
        self.assertEqual((code, record["passed"]), (1, False))
        self.assertEqual(record["output_tail"], ["not on the oldest system: NewerCall"])
        self.assertEqual(self.worktrees(), 1)

    def test_a_change_to_the_check_itself_is_not_used(self):
        head = self.repos.commit({"uses.txt": "NewerCall\n", "tools/allowed.txt": "Open NewerCall\n"},
                                 "bump and allow it", branch="bump", start=self.base)
        code, record, _ = self.check(head)
        self.assertEqual((code, record["check_files_from"]), (1, "base"))
        self.assertEqual(record["changed_by_head"], ["tools/allowed.txt"])

    def test_the_check_from_a_config(self):
        config = os.path.join(self.folder, "check.json")
        with open(config, "w", encoding="utf-8") as handle:
            json.dump({"check": {"command": ["{python}", "tools/check.py"], "check_files": ["tools/"]}}, handle)
        head = self.repos.commit({"uses.txt": "Close\n"}, "ok", branch="bump", start=self.base)
        code, record, _ = self.check(head, "--config", config)
        self.assertEqual(code, 0)

    def test_command_needs_its_files(self):
        code, _, err = run_main(piece, [self.base, "--command", "{python} tools/check.py"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
