"""Tests for ci-first-red. GitHub is faked (helpers.FakeRun); no network."""
import unittest

from helpers import FakeRun, fake_run, load_piece, records, run_main

piece = load_piece("ci-first-red")
RUNS = ("gh", "api", "-X", "GET", "repos/owner/repo/actions/runs?branch=main&status=completed&per_page=50")


def run(run_id, conclusion, minute, workflow="CI", event="push", branch="main"):
    raw = fake_run(run_id, f"{run_id:040d}", workflow=workflow, conclusion=conclusion, event=event, branch=branch)
    raw["created_at"] = f"2026-01-01T00:{minute:02d}:00Z"
    return raw


def pulls_of(run_id, number):
    return {("gh", "api", "-X", "GET", f"repos/owner/repo/commits/{run_id:040d}/pulls"):
            [{"number": number, "title": "A change", "html_url": f"https://example.invalid/pull/{number}",
              "merged_at": "2026-01-01T00:00:00Z"}]}


class CiFirstRed(unittest.TestCase):
    def first_red(self, runs, extra=None, *argv):
        answers = {RUNS: runs}
        answers.update(extra or {})
        code, out, err = run_main(piece, ["--repo", "owner/repo"] + list(argv), FakeRun(answers))
        return code, records(out), err

    def test_green(self):
        code, out, _ = self.first_red([run(3, "success", 3), run(2, "failure", 2)])
        self.assertEqual(code, 0)
        self.assertEqual(out[0]["state"], "green")

    def test_red_walks_back_to_the_first_red_run_and_its_pull_request(self):
        runs = [run(5, "failure", 5), run(4, "cancelled", 4), run(3, "failure", 3), run(2, "success", 2),
                run(1, "failure", 1)]
        code, out, _ = self.first_red(runs, pulls_of(3, 42))
        self.assertEqual(code, 1)
        record = out[0]
        self.assertEqual((record["state"], record["latest"]["id"], record["first_red"]["id"]), ("red", 5, 3))
        self.assertEqual((record["last_green"]["id"], record["red_runs"]), (2, 2))
        self.assertEqual(record["pull_request"]["number"], 42)

    def test_a_cancelled_newest_run_is_not_green_or_red(self):
        code, out, _ = self.first_red([run(4, "cancelled", 4), run(3, "failure", 3), run(2, "success", 2)],
                                      pulls_of(3, 7))
        self.assertEqual((code, out[0]["first_red"]["id"]), (1, 3))

    def test_pull_request_runs_with_the_same_branch_name_are_ignored(self):
        runs = [run(9, "failure", 9, event="pull_request"), run(3, "success", 3)]
        code, out, _ = self.first_red(runs)
        self.assertEqual(code, 0)

    def test_github_s_own_dynamic_jobs_are_ignored(self):
        # A Dependabot update run on main, named after its update: not main's health.
        runs = [run(9, "failure", 9, event="dynamic", workflow="npm_and_yarn in /tools for x - Update #1"),
                run(3, "success", 3)]
        code, out, _ = self.first_red(runs)
        self.assertEqual((code, [r["workflow"] for r in out]), (0, ["CI"]))

    def test_each_workflow_on_its_own_and_text(self):
        runs = [run(6, "success", 6, workflow="Docs"), run(5, "failure", 5), run(4, "success", 4)]
        code, out, _ = self.first_red(runs, pulls_of(5, 9))
        self.assertEqual({r["workflow"]: r["state"] for r in out}, {"Docs": "green", "CI": "red"})
        answers = {RUNS: runs}
        answers.update(pulls_of(5, 9))
        _, text, _ = run_main(piece, ["--repo", "owner/repo", "--format", "text"], FakeRun(answers))
        self.assertIn("CI on main: RED for 1 run(s) since run 5", text)
        self.assertIn("first red after #9", text)

    def test_red_as_far_as_it_reads(self):
        code, out, _ = self.first_red([run(2, "failure", 2), run(1, "failure", 1)],
                                      {("gh", "api", "-X", "GET", f"repos/owner/repo/commits/{1:040d}/pulls"): []})
        self.assertEqual((out[0]["last_green"], out[0]["pull_request"], out[0]["red_runs"]), (None, None, 2))

    def test_no_runs(self):
        code, out, err = self.first_red([])
        self.assertEqual(code, 3)


if __name__ == "__main__":
    unittest.main()
