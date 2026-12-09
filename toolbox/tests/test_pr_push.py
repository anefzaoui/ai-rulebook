"""Tests for pr-push. GitHub is faked; git runs for real on temporary repositories, and the
"remote" is a local bare repository, so a push never leaves the machine."""
import os
import unittest
from unittest import mock

from helpers import GitPassThrough, GitRepos, fake_pull, gh_get, load_piece, records, run_main
from lib import common

piece = load_piece("pr-push")
REAL_RUN = common.run


def pull(sha, head_repo="owner/repo", can_modify=False, state="open"):
    record = fake_pull(7, sha, state=state, ref="topic", head_repo=head_repo)
    record["base"]["repo"] = {"full_name": "owner/repo"}
    record["maintainer_can_modify"] = can_modify
    return record


class PrPush(unittest.TestCase):
    def setUp(self):
        self.repos = GitRepos()
        self.base = self.repos.commit({"a.txt": "a\n"}, "base")
        self.pin = self.repos.commit({"a.txt": "b\n"}, "topic", branch="topic", start=self.base)
        self.repos.git(self.repos.checkout, "push", "--quiet", "origin", "main", "topic")

    def tearDown(self):
        self.repos.cleanup()

    def push(self, answer, *argv):
        fake = GitPassThrough({gh_get("repos/owner/repo/pulls/7"): answer}, REAL_RUN)
        with mock.patch.object(common, "run", fake):
            code, out, err = run_main(piece, ["7", "--worktree", self.repos.checkout, "--repo", "owner/repo"]
                                      + list(argv))
        return code, records(out)[0], fake

    def origin_topic(self):
        return self.repos.git(self.repos.origin, "rev-parse", "topic")

    def test_dry_run_says_where_and_pushes_nothing(self):
        new = self.repos.commit({"a.txt": "c\n"}, "sync", branch="topic")
        code, record, fake = self.push(pull(self.pin))
        self.assertEqual(code, 0)
        self.assertEqual((record["action"], record["to"], record["new_head"]), ("would-push", "origin", new))
        self.assertEqual(self.origin_topic(), self.pin)
        self.assertFalse(fake.called("git", "-C", self.repos.checkout, "push"))

    def test_apply_pushes_a_fast_forward(self):
        new = self.repos.commit({"a.txt": "c\n"}, "sync", branch="topic")
        code, record, _ = self.push(pull(self.pin), "--apply")
        self.assertEqual((code, record["action"]), (0, "pushed"))
        self.assertEqual(self.origin_topic(), new)

    def test_a_head_that_moved_is_never_overwritten(self):
        other = self.repos.commit({"b.txt": "theirs\n"}, "author pushed", branch="other", start=self.pin)
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "topic")
        self.repos.commit({"a.txt": "c\n"}, "sync", branch="topic")
        code, record, _ = self.push(pull(other), "--apply")
        self.assertEqual((code, record["action"]), (1, "refused"))
        self.assertIn("never forced", record["reason"])
        self.assertEqual(self.origin_topic(), self.pin)

    def test_a_fork_goes_to_its_own_url_when_maintainers_may_edit(self):
        self.repos.commit({"a.txt": "c\n"}, "sync", branch="topic")
        code, record, _ = self.push(pull(self.pin, head_repo="someone/repo", can_modify=True))
        self.assertEqual(record["to"], "https://github.com/someone/repo.git")
        code, record, _ = self.push(pull(self.pin, head_repo="someone/repo", can_modify=True),
                                    "--push-url", "git@example.com:{repo}.git")
        self.assertEqual(record["to"], "git@example.com:someone/repo.git")

    def test_a_fork_that_refuses_edits_is_refused_even_in_a_dry_run(self):
        code, record, _ = self.push(pull(self.pin, head_repo="someone/repo", can_modify=False))
        self.assertEqual((code, record["action"]), (1, "refused"))
        self.assertIn("does not allow edits", record["reason"])

    def test_a_closed_pull_request_is_refused(self):
        code, record, _ = self.push(pull(self.pin, state="closed"), "--apply")
        self.assertEqual((code, record["action"]), (1, "refused"))

    def test_nothing_new_is_up_to_date(self):
        code, record, _ = self.push(pull(self.pin), "--apply")
        self.assertEqual((code, record["action"]), (0, "up-to-date"))


if __name__ == "__main__":
    unittest.main()
