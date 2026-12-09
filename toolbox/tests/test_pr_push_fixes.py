"""Tests for pr-push-fixes, against temporary local git repositories: "origin" is the project, a second
bare repository plays the contributor's fork. gh is faked; git runs for real; no network."""
import os
import unittest

from helpers import GitPassThrough, GitRepos, gh_get, load_piece, records, run_main
from lib import common

piece = load_piece("pr-push-fixes")
REAL_RUN = common.run


def pull(head, can_modify=True, head_repo="contrib/repo", state="open"):
    return {"state": state, "merged_at": None, "maintainer_can_modify": can_modify,
            "head": {"sha": head, "ref": "topic", "repo": {"full_name": head_repo} if head_repo else None},
            "base": {"ref": "main", "repo": {"full_name": "owner/repo"}}}


class PushFixes(unittest.TestCase):
    def setUp(self):
        self.repos = GitRepos()
        self.base = self.repos.commit({"app.py": "x = 1\n"}, "base")
        self.fork = os.path.join(self.repos.root, "fork.git")
        self.repos.git(self.repos.root, "init", "--quiet", "--bare", self.fork)
        self.pr_head = self.repos.commit({"app.py": "x = 2\n"}, "contributor's change", branch="topic", start=self.base)
        self.repos.git(self.repos.checkout, "push", "--quiet", self.fork, "topic")
        self.fix = self.repos.commit({"app.py": "x = 3\n"}, "Fix the off-by-one", branch="fix", start=self.pr_head)

    def tearDown(self):
        self.repos.cleanup()

    def push(self, answer, *argv):
        runner = GitPassThrough({gh_get("repos/owner/repo/pulls/9"): answer}, REAL_RUN)
        code, out, err = run_main(piece, ["9", "--worktree", self.repos.checkout, "--repo", "owner/repo",
                                          "--push-url", self.fork] + list(argv), runner)
        return code, (records(out)[0] if out.startswith("{") else out), err

    def fork_head(self):
        return self.repos.git(self.fork, "rev-parse", "topic")

    def test_dry_run_lists_the_commits_and_pushes_nothing(self):
        code, record, _ = self.push(pull(self.pr_head))
        self.assertEqual(code, 0)
        self.assertEqual(record["action"], "would-push")
        self.assertEqual(record["new_head"], self.fix)
        self.assertEqual(record["commits"], [{"sha": self.fix, "subject": "Fix the off-by-one"}])
        self.assertEqual(self.fork_head(), self.pr_head)

    def test_apply_pushes_onto_the_contributors_branch(self):
        code, record, _ = self.push(pull(self.pr_head), "--apply")
        self.assertEqual((code, record["action"]), (0, "pushed"))
        self.assertEqual(self.fork_head(), self.fix)

    def test_no_permission_no_push(self):
        code, record, _ = self.push(pull(self.pr_head, can_modify=False), "--apply")
        self.assertEqual((code, record["action"]), (1, "refused"))
        self.assertIn("did not allow edits by maintainers", record["reason"])
        self.assertEqual(self.fork_head(), self.pr_head)

    def test_a_branch_in_the_same_repository_needs_no_permission(self):
        code, record, _ = self.push(pull(self.pr_head, can_modify=False, head_repo="owner/repo"))
        self.assertEqual(record["action"], "would-push")

    def test_a_head_the_worktree_never_saw_is_refused(self):
        code, record, _ = self.push(pull("d" * 40))
        self.assertEqual(code, 1)
        self.assertIn("is not in the worktree: git fetch origin pull/9/head", record["reason"])

    def test_fixes_not_built_on_the_head_are_refused(self):
        self.repos.commit({"other.py": "y = 1\n"}, "elsewhere", branch="elsewhere", start=self.base)
        code, record, _ = self.push(pull(self.pr_head))
        self.assertEqual(code, 1)
        self.assertIn("never force-pushes", record["reason"])

    def test_nothing_to_push_and_uncommitted_changes_are_refused(self):
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "topic")
        self.assertIn("nothing to push", self.push(pull(self.pr_head))[1]["reason"])
        with open(os.path.join(self.repos.checkout, "app.py"), "w", encoding="utf-8") as handle:
            handle.write("edited\n")
        self.assertIn("uncommitted changes", self.push(pull(self.pr_head))[1]["reason"])

    def test_a_closed_pull_request_is_refused(self):
        self.assertIn("is closed", self.push(pull(self.pr_head, state="closed"))[1]["reason"])

    def test_git_refuses_when_the_contributor_pushed_meanwhile(self):
        # The contributor pushes again after GitHub was asked: a push without force is rejected.
        other = self.repos.commit({"app.py": "x = 9\n"}, "contributor again", branch="topic2", start=self.pr_head)
        self.repos.git(self.repos.checkout, "push", "--quiet", self.fork, "topic2:topic")
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "fix")
        code, _, err = self.push(pull(self.pr_head), "--apply")
        self.assertEqual(code, 4)
        self.assertIn("failed", err)
        self.assertEqual(self.fork_head(), other)

    def test_text_format(self):
        code, out, _ = self.push(pull(self.pr_head), "--format", "text")
        self.assertIn(f"#9: would push 1 commit(s) onto contrib/repo:topic ({self.pr_head[:12]}..{self.fix[:12]})", out)
        self.assertIn("Add --apply to push.", out)


if __name__ == "__main__":
    unittest.main()
