"""Tests for ci-runs-for-commit. GitHub is faked (helpers.FakeRun); no network."""
import unittest

from helpers import FakeRun, fake_run, gh_get, load_piece, records, run_main

piece = load_piece("ci-runs-for-commit")
SHA = "c" * 40
RUNS_PATH = f"repos/owner/repo/actions/runs?head_sha={SHA}&per_page=100"


class CiRunsForCommit(unittest.TestCase):
    def test_only_the_latest_run_of_each_workflow(self):
        fake = FakeRun({gh_get(RUNS_PATH): [
            fake_run(10, SHA, "CI", conclusion="cancelled"),
            fake_run(12, SHA, "CI", conclusion="success"),
            fake_run(11, SHA, "Lint", conclusion="success")]})
        code, out, _ = run_main(piece, [SHA, "--repo", "owner/repo"], fake)
        self.assertEqual(code, 0)
        self.assertEqual([(r["workflow"], r["id"]) for r in records(out)], [("CI", 12), ("Lint", 11)])

    def test_all_keeps_every_run(self):
        fake = FakeRun({gh_get(RUNS_PATH): [fake_run(10, SHA), fake_run(12, SHA)]})
        code, out, _ = run_main(piece, [SHA, "--all", "--repo", "owner/repo"], fake)
        self.assertEqual(len(records(out)), 2)

    def test_commit_from_a_pr_head_record_and_no_runs(self):
        fake = FakeRun({gh_get(RUNS_PATH): []})
        code, out, _ = run_main(piece, ["--repo", "owner/repo"], fake, stdin_text='{"head": "%s"}\n' % SHA)
        self.assertEqual((code, out), (0, ""))


if __name__ == "__main__":
    unittest.main()
