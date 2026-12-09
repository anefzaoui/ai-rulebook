"""Tests for pr-retarget. GitHub is faked (helpers.FakeRun); no network."""
import unittest

from helpers import FakeRun, fake_pull, gh_get, load_piece, records, run_main

piece = load_piece("pr-retarget")


def pull(base="feature-a", state="open"):
    record = fake_pull(8, "a" * 40, state=state)
    record["base"]["ref"] = base
    return record


class PrRetarget(unittest.TestCase):
    def retarget(self, answer, *argv):
        fake = FakeRun({gh_get("repos/owner/repo/pulls/8"): answer,
                        ("gh", "api", "-X", "PATCH", "repos/owner/repo/pulls/8"): {"number": 8}})
        code, out, _ = run_main(piece, ["8", "--base", "main", "--repo", "owner/repo"] + list(argv), fake)
        return code, records(out)[0], fake

    def test_dry_run_changes_nothing(self):
        code, record, fake = self.retarget(pull())
        self.assertEqual((code, record["action"], record["old_base"]), (0, "would-retarget", "feature-a"))
        self.assertFalse(fake.called("gh", "api", "-X", "PATCH"))

    def test_apply_changes_the_base(self):
        code, record, fake = self.retarget(pull(), "--from", "feature-a", "--apply")
        self.assertEqual((code, record["action"]), (0, "retargeted"))
        self.assertTrue(fake.called("gh", "api", "-X", "PATCH", "repos/owner/repo/pulls/8", "-f", "base=main"))

    def test_from_another_base_is_refused(self):
        code, record, fake = self.retarget(pull(base="feature-b"), "--from", "feature-a", "--apply")
        self.assertEqual((code, record["action"]), (1, "refused"))
        self.assertFalse(fake.called("gh", "api", "-X", "PATCH"))

    def test_already_on_the_base(self):
        code, record, _ = self.retarget(pull(base="main"), "--from", "feature-a", "--apply")
        self.assertEqual((code, record["action"]), (0, "already"))

    def test_closed_is_refused(self):
        code, record, _ = self.retarget(pull(state="closed"), "--apply")
        self.assertEqual(record["action"], "refused")


if __name__ == "__main__":
    unittest.main()
