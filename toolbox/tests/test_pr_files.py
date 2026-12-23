"""Tests for pr-files. GitHub and git are faked (helpers.FakeRun); no network."""
import unittest

from helpers import FakeRun, gh_get, load_piece, records, run_main

pr_files = load_piece("pr-files")


class PrFiles(unittest.TestCase):
    def test_pull_request_files_are_paged_and_renamed_fields(self):
        fake = FakeRun({gh_get("repos/owner/repo/pulls/7/files?per_page=100"): [
            {"filename": "src/a.py", "additions": 3, "deletions": 1}]})
        code, out, _ = run_main(pr_files, ["7", "--repo", "owner/repo"], fake)
        self.assertEqual(code, 0)
        self.assertEqual(records(out), [{"path": "src/a.py", "added": 3, "deleted": 1}])
        self.assertIn("--paginate", fake.calls[0])

    def test_git_range_with_rename_and_binary(self):
        numstat = "5\t0\tsrc/{old => new}/x.py\n-\t-\tlogo.png\n"
        code, out, _ = run_main(pr_files, ["--git", "main...HEAD"], FakeRun({("git", "diff"): numstat}))
        self.assertEqual(records(out), [{"path": "src/new/x.py", "added": 5, "deleted": 0},
                                        {"path": "logo.png", "added": 0, "deleted": 0}])

    def test_a_name_stays_on_its_own_line_in_text(self):
        page = [{"filename": "a\n::error::b.py", "additions": 3, "deletions": 1}]
        fake = FakeRun({gh_get("repos/owner/repo/pulls/7/files?per_page=100"): page})
        _, out, _ = run_main(pr_files, ["7", "--repo", "owner/repo", "--format", "text"], fake)
        self.assertEqual(out, "+3      -1      a\\n::error::b.py\n")

    def test_number_and_range_together_is_a_usage_error(self):
        self.assertEqual(run_main(pr_files, ["7", "--git", "a..b"])[0], 2)


if __name__ == "__main__":
    unittest.main()
