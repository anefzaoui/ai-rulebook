"""Tests for merge-at-commit. GitHub is faked (helpers.FakeRun); no network."""
import unittest

from helpers import FakeRun, fake_pull, gh_get, load_piece, records, run_main
from lib import common

piece = load_piece("merge-at-commit")
SHA, OTHER = "a" * 40, "b" * 40
MERGE = ("gh", "api", "-X", "PUT", "repos/owner/repo/pulls/7/merge")
ARGS = ["7", "--sha", SHA, "--repo", "owner/repo"]


def fake(pull, merge_answer=None):
    return FakeRun({gh_get("repos/owner/repo/pulls/7"): pull,
                    MERGE: merge_answer if merge_answer is not None else {"merged": True, "sha": "c" * 40}})


class MergeAtCommit(unittest.TestCase):
    def test_dry_run_merges_nothing(self):
        runner = fake(fake_pull(7, SHA))
        code, out, _ = run_main(piece, ARGS, runner)
        self.assertEqual((code, records(out)[0]["dry_run"]), (0, True))
        self.assertFalse(runner.called(*MERGE))

    def test_apply_passes_the_sha_to_github(self):
        runner = fake(fake_pull(7, SHA))
        code, out, _ = run_main(piece, ARGS + ["--apply"], runner)
        self.assertEqual((code, records(out)[0]["merged"]), (0, True))
        merge_call = [call for call in runner.calls if call[:5] == list(MERGE)][0]
        self.assertIn(f"sha={SHA}", merge_call)
        self.assertIn("merge_method=squash", merge_call)

    def test_refusals(self):
        cases = [fake_pull(7, OTHER), fake_pull(7, SHA, state="closed"), fake_pull(7, SHA, merged=True),
                 dict(fake_pull(7, SHA), draft=True)]
        for pull in cases:
            runner = fake(pull)
            self.assertEqual(run_main(piece, ARGS + ["--apply"], runner)[0], 1)
            self.assertFalse(runner.called(*MERGE))

    def test_github_refusal_is_a_no(self):
        runner = fake(fake_pull(7, SHA))
        runner.answers[MERGE] = common.ToolError("gh api failed: Head branch was modified")
        code, out, _ = run_main(piece, ARGS + ["--apply"], runner)
        self.assertEqual(code, 1)
        self.assertIn("Head branch was modified", records(out)[0]["refused"])

    def test_short_sha_is_a_usage_error(self):
        self.assertEqual(run_main(piece, ["7", "--sha", "abc1234"], FakeRun({}))[0], 2)


if __name__ == "__main__":
    unittest.main()
