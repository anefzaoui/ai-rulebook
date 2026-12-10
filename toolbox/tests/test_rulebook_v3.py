"""Tests for the pieces that learn from outcomes and size checks by risk: carry-over, risk-tier,
outcome-log, daily-numbers, lib/cistreaks, lib/difflines, ci-first-red's --exclude-workflow, the shell
finder, and the checks-before-coding and risk-replay recipes. git runs on temporary repositories;
GitHub is faked; no network."""
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import FakeRun, GitPassThrough, GitRepos, fake_run, gh_get, load_piece, records, run_main
from lib import cistreaks, common, difflines

carry = load_piece("carry-over")
risk = load_piece("risk-tier")
outcomes = load_piece("outcome-log")
numbers = load_piece("daily-numbers")
first_red = load_piece("ci-first-red")
NL = "\n"
TOOLBOX = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def write(folder, name, text):
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return path


class CarryOver(unittest.TestCase):
    def setUp(self):
        self.repos = GitRepos()
        self.addCleanup(self.repos.cleanup)
        self.base = self.repos.commit({"app.py": "a = 1" + NL + "b = 2" + NL + "c = 3" + NL, "other.py": "x" + NL,
                                       "CHANGELOG.md": "- base" + NL}, "base")
        self.old = self.repos.commit({"app.py": "a = 1" + NL + "b = 20" + NL + "c = 3" + NL,
                                      "CHANGELOG.md": "- mine" + NL + "- base" + NL}, "change", branch="topic",
                                     start=self.base)

    def main_moves(self, files):
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "main")
        return self.repos.commit(files, "main moves", branch="main")

    def sync(self, main_sha, resolve=None):
        """Merge main into the topic (resolving conflicts with `resolve`), return the new head."""
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "topic")
        done = subprocess.run(["git", "-C", self.repos.checkout, "merge", "--quiet", "--no-edit", main_sha],
                              capture_output=True, text=True)
        if done.returncode != 0:
            for path, text in (resolve or {}).items():
                write(self.repos.checkout, path, text)
                self.repos.git(self.repos.checkout, "add", path)
            self.repos.git(self.repos.checkout, "commit", "--quiet", "--no-edit")
        return self.repos.git(self.repos.checkout, "rev-parse", "HEAD")

    def compare(self, old, new, *ignore):
        cwd = os.getcwd()
        os.chdir(self.repos.checkout)
        self.addCleanup(os.chdir, cwd)
        return carry.compare(old, new, "main", list(ignore))

    def test_a_clean_sync_carries_over(self):
        main = self.main_moves({"other.py": "y" + NL})
        record = self.compare(self.old, self.sync(main))
        self.assertTrue(record["same"], record)
        self.assertEqual(record["verdict"], "carried over")

    def test_main_moving_the_context_lines_still_carries_over(self):
        # Main changes a line inside the pull request's diff context (three lines), not next to it.
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "main")
        lines = ["a = 1", "b = 2", "c = 3", "d = 4", "e = 5"]
        base = self.repos.commit({"app.py": NL.join(lines) + NL}, "longer", branch="main")
        old = self.repos.commit({"app.py": NL.join(lines).replace("b = 2", "b = 20") + NL}, "mine", branch="topic2",
                                start=base)
        main = self.main_moves({"app.py": NL.join(lines).replace("e = 5", "e = 50") + NL})
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "topic2")
        self.repos.git(self.repos.checkout, "merge", "--quiet", "--no-edit", main)
        record = self.compare(old, self.repos.git(self.repos.checkout, "rev-parse", "HEAD"))
        self.assertTrue(record["same"], record)

    def test_a_conflict_resolved_differently_needs_a_recheck(self):
        main = self.main_moves({"app.py": "a = 1" + NL + "b = 30" + NL + "c = 3" + NL})
        new = self.sync(main, {"app.py": "a = 1" + NL + "b = 25" + NL + "c = 3" + NL})
        record = self.compare(self.old, new)
        self.assertFalse(record["same"])
        self.assertEqual(record["differs"], ["app.py"])
        self.assertIn("re-check", record["verdict"])

    def test_a_new_commit_of_the_author_needs_a_recheck(self):
        new = self.repos.commit({"other.py": "z" + NL}, "more", branch="topic")
        self.assertFalse(self.compare(self.old, new)["same"])

    def test_ignored_files_are_left_out(self):
        main = self.main_moves({"CHANGELOG.md": "- theirs" + NL + "- base" + NL})
        new = self.sync(main, {"CHANGELOG.md": "- mine" + NL + "- theirs" + NL + "- base" + NL})
        self.assertTrue(self.compare(self.old, new, "CHANGELOG.md")["same"])


class DiffLines(unittest.TestCase):
    DIFF = ("diff --git a/x.py b/x.py" + NL + "index 1..2 100644" + NL + "--- a/x.py" + NL + "+++ b/x.py" + NL
            + "@@ -3,2 +3,2 @@ def f():" + NL + " keep" + NL + "-old" + NL + "+new" + NL
            + "@@ -10,0 +11 @@" + NL + "+added" + NL)

    def test_changed_lines_without_context(self):
        self.assertEqual(difflines.changed_lines(self.DIFF), {"x.py": [("-", "old"), ("+", "new"), ("+", "added")]})

    def test_old_ranges_skip_pure_additions(self):
        self.assertEqual(difflines.old_ranges(self.DIFF), {"x.py": [(3, 2)]})


def diff_of(path, removed=(), added=(), context=()):
    lines = [f"diff --git a/{path} b/{path}", f"--- a/{path}", f"+++ b/{path}", "@@ -1,3 +1,3 @@"]
    lines += [" " + text for text in context] + ["-" + text for text in removed] + ["+" + text for text in added]
    return NL.join(lines) + NL


class RiskTier(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, self.folder)
        self.config_data = {"description": "updates are risky",
                            "high": [{"name": "updater", "why": "replaces the program", "paths": ["src/update/**"],
                                      "content": [r"\bremove_dir_all\b"]}],
                            "low_paths": ["docs/**"], "trusted_authors": ["bot[bot]"]}

    def config(self, **extra):
        data = dict(self.config_data, **extra)
        return risk.load_config(write(self.folder, "risk.json", json.dumps(data)))

    def test_a_high_path_is_high_with_its_reason(self):
        record = risk.judge(self.config(), diff_of("src/update/apply.rs", added=["x"]), "OWNER")
        self.assertEqual((record["tier"], record["decided_by"]), ("high", "rule"))
        self.assertIn("updater: src/update/apply.rs: replaces the program", record["reasons"])

    def test_content_counts_only_in_changed_lines(self):
        context_only = diff_of("src/a.rs", context=["remove_dir_all(x)"], added=["y"])
        self.assertEqual(risk.judge(self.config(), context_only, "OWNER")["tier"], "undecided")
        self.config_data["high"][0]["except_paths"] = ["tests/**"]
        in_tests = diff_of("tests/a.rs", added=["std::fs::remove_dir_all(x)"])
        self.assertEqual(risk.judge(self.config(), in_tests, "OWNER")["tier"], "undecided")
        added = diff_of("src/a.rs", added=["std::fs::remove_dir_all(x)"])
        record = risk.judge(self.config(), added, "OWNER")
        self.assertEqual(record["rules_hit"][0]["pattern"], r"\bremove_dir_all\b")

    def test_an_outside_author_is_high_and_a_trusted_bot_is_not(self):
        diff = diff_of("docs/a.md", added=["x"])
        record = risk.judge(self.config(), diff, "CONTRIBUTOR", "someone")
        self.assertEqual((record["tier"], record["decided_by"]), ("high", "author"))
        self.assertEqual(risk.judge(self.config(), diff, "NONE", "bot[bot]")["tier"], "low")

    def test_low_paths_then_model_then_otherwise(self):
        self.assertEqual(risk.judge(self.config(), diff_of("docs/a.md", added=["x"]), "OWNER")["decided_by"], "low_paths")
        model = self.config(model_command=[sys.executable, "-c", "print('LOW')"])
        record = risk.judge(model, diff_of("src/a.rs", added=["x"]), "OWNER")
        self.assertEqual((record["tier"], record["decided_by"]), ("low", "model"))
        unsure = self.config(model_command=[sys.executable, "-c", "print('HIGH or LOW')"], otherwise="low")
        self.assertEqual(risk.judge(unsure, diff_of("src/a.rs", added=["x"]), "OWNER")["decided_by"], "otherwise")

    def test_records_replay_summary_counts_bad_outcomes_per_tier(self):
        path = write(self.folder, "risk.json", json.dumps(self.config_data))
        fake = FakeRun({("git", "diff", "--no-color", "--no-renames", "a" * 40 + "^"): diff_of("src/update/x.rs", added=["1"]),
                        ("git", "diff", "--no-color", "--no-renames", "b" * 40 + "^"): diff_of("docs/x.md", added=["1"])})
        stdin = (json.dumps({"number": 1, "merge_sha": "a" * 40, "author_association": "OWNER", "outcome": "reverted",
                             "bad": True}) + NL
                 + json.dumps({"number": 2, "merge_sha": "b" * 40, "author_association": "OWNER", "outcome": "clean",
                               "bad": False}) + NL)
        code, out, _ = run_main(risk, ["--records", "--config", path, "--format", "summary"], fake, stdin)
        self.assertEqual(code, 1)
        self.assertIn("high             1    50%   1 (#1 reverted)", out)
        self.assertIn("low              1    50%   0", out)
        self.assertIn("high #1: updater: src/update/x.rs", out)


class CiStreaks(unittest.TestCase):
    def run_at(self, run_id, conclusion, hour):
        raw = fake_run(run_id, f"{run_id:040d}", conclusion=conclusion, event="push", branch="main")
        raw["created_at"] = f"2026-01-01T{hour:02d}:00:00Z"
        return raw

    def test_streaks_and_red_time_count_overlaps_once(self):
        ci = [self.run_at(1, "success", 0), self.run_at(2, "failure", 1), self.run_at(3, "cancelled", 2),
              self.run_at(4, "failure", 3), self.run_at(5, "success", 5)]
        docs = [self.run_at(6, "failure", 4), self.run_at(7, "success", 7)]
        found = cistreaks.streaks(ci)
        self.assertEqual([(s["first_red"]["id"], s["last_red"]["id"], s["green_again"]["id"]) for s in found], [(2, 4, 5)])
        start = cistreaks.parse_time("2026-01-01T00:00:00Z")
        end = cistreaks.parse_time("2026-01-02T00:00:00Z")
        self.assertEqual(cistreaks.red_seconds({"CI": ci, "Docs": docs}, start, end), 6 * 3600)   # 01:00 to 07:00

    def test_ci_first_red_leaves_out_excluded_workflows(self):
        runs = [self.run_at(9, "failure", 9), self.run_at(8, "success", 8)]
        runs[0]["name"] = "Nightly"
        answers = {("gh", "api", "-X", "GET", "repos/owner/repo/actions/runs?branch=main&status=completed&per_page=50"): runs}
        code, out, _ = run_main(first_red, ["--repo", "owner/repo", "--exclude-workflow", "Nightly"], FakeRun(answers))
        self.assertEqual((code, [r["workflow"] for r in records(out)]), (0, ["CI"]))


class OutcomeLogBuild(unittest.TestCase):
    """outcome-log's build() on a real main branch with faked GitHub lists."""

    def setUp(self):
        self.repos = GitRepos()
        self.addCleanup(self.repos.cleanup)
        self.repos.commit({"app.py": "a = 1" + NL + "b = 2" + NL, "z.py": "z" + NL}, "base")
        self.one = self.repos.commit({"app.py": "a = 1" + NL + "b = 3" + NL}, "Change b (#1)")
        self.two = self.repos.commit({"app.py": "a = 1" + NL + "b = 4" + NL}, "fix: b was wrong (#2)")
        self.three = self.repos.commit({"z.py": "zz" + NL}, "Revert \"Change z\" (#3)")
        self.repos.git(self.repos.checkout, "commit", "--quiet", "--amend", "-m",
                       "Revert \"Change z (#4)\" (#3)" + NL + NL + "This reverts commit " + "d" * 40 + ".")
        self.three = self.repos.git(self.repos.checkout, "rev-parse", "HEAD")
        cwd = os.getcwd()
        os.chdir(self.repos.checkout)
        self.addCleanup(os.chdir, cwd)
        now = datetime.datetime.now(datetime.timezone.utc)
        self.day = lambda offset: (now - datetime.timedelta(days=offset)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def pull(self, number, sha, merged, title, body=""):
        return {"number": number, "title": title, "body": body, "merge_commit_sha": sha, "merged_at": merged,
                "created_at": self.day(9), "updated_at": merged, "user": {"login": "me"},
                "author_association": "OWNER", "labels": []}

    def test_follow_up_by_lines_and_by_name_revert_and_bug(self):
        pulls = [self.pull(3, self.three, self.day(1), "Revert \"Change z (#4)\""),
                 self.pull(2, self.two, self.day(2), "fix: b was wrong", "A regression from #1."),
                 self.pull(4, "d" * 40, self.day(3), "Change z"),
                 self.pull(1, self.one, self.day(4), "Change b")]
        since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=8)).strftime("%Y-%m-%d")
        answers = {gh_get("repos/owner/repo/pulls?state=closed&sort=updated&direction=desc&per_page=100&page=1"): pulls,
                   ("gh", "api", "-X", "GET"): [
                       {"number": 9, "title": "b is broken", "body": "Since #1 b is wrong.", "created_at": self.day(1)},
                       {"number": 10, "title": "list", "body": "#1 #2 #3 #4 everything", "created_at": self.day(1)}]}
        fake = GitPassThrough(answers, common.run)
        argv = ["--repo", "owner/repo", "--since", since, "--base", "main"]
        code, out, _ = run_main(outcomes, argv, fake)
        self.assertEqual(code, 0)
        by_number = {record["number"]: record for record in records(out)}
        one = by_number[1]
        self.assertEqual([(item["number"], item["how"]) for item in one["follow_ups"]], [(2, "names it, same lines")])
        self.assertEqual(one["bug_issues"], [9])            # #10 names four: a collecting list, not linked
        self.assertEqual((one["outcome"], one["bad"], one["caught_by"]), ("follow-up fix", True, ""))
        self.assertEqual(by_number[4]["reverted_by"][0]["number"], 3)
        self.assertEqual(by_number[4]["outcome"], "reverted")
        self.assertEqual(by_number[2]["outcome"], "clean")

    def test_update_keeps_a_persons_answers(self):
        folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, folder)
        path = write(folder, "log.jsonl", json.dumps({"number": 1, "outcome": "clean", "caught_by": "a test",
                                                      "note_owner": "seen"}) + NL)
        outcomes.update_file(path, [{"number": 1, "outcome": "reverted", "caught_by": ""}, {"number": 2, "caught_by": ""}])
        saved = [json.loads(line) for line in open(path, encoding="utf-8")]
        self.assertEqual(saved[0], {"number": 1, "outcome": "reverted", "caught_by": "a test", "note_owner": "seen"})
        self.assertEqual(saved[1]["number"], 2)


class DailyNumbers(unittest.TestCase):
    def test_windows_rates_percentiles_rows_and_urgent(self):
        folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, folder)
        logs = []
        for number in range(1, 11):
            logs.append({"number": number, "created_at": "2026-01-10T00:00:00Z",
                         "merged_at": f"2026-01-{10 + number // 5:02d}T{number:02d}:00:00Z",
                         "reverted_by": [{"number": 99}] if number == 10 else [], "follow_ups": [],
                         "bug_issues": [], "turned_main_red": [], "bad": number == 10,
                         "row": "feature-builder" if number % 2 else None})
        log = write(folder, "o.jsonl", "".join(json.dumps(r) + NL for r in logs))
        line_log = write(folder, "line.jsonl", json.dumps({"time": "2026-01-12T10:00:00Z", "event": "urgent", "number": 10})
                         + NL + json.dumps({"time": "2026-01-12T09:00:00Z", "event": "carried-over", "number": 9}) + NL)
        code, out, _ = run_main(numbers, ["--log", log, "--until", "2026-01-12", "--line-log", line_log])
        report = json.loads(out)
        self.assertEqual((report["short"]["merges"], report["long"]["merges"]), (1, 10))
        self.assertEqual(report["long"]["reverts_per_100"], 10.0)
        self.assertEqual(report["short"]["urgent_merges"], [10])
        self.assertEqual(report["long"]["rows"]["feature-builder"], {"merges": 5, "bad": 0})
        self.assertEqual(report["long"]["open_to_merge_hours_median"], 29.0)   # 1,2,3,4,29,...: rank 5
        _, text, _ = run_main(numbers, ["--log", log, "--until", "2026-01-12", "--line-log", line_log, "--format", "text"])
        self.assertIn("reverts / 100 merges", text)
        self.assertIn("urgent merges (30 d): #10; carried over 1, re-checks 0", text)
        self.assertLessEqual(len(text.splitlines()), 12)


class ShellFinder(unittest.TestCase):
    def test_git_for_windows_sh_is_found_next_to_git(self):
        folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, folder)
        os.makedirs(os.path.join(folder, "cmd"))
        os.makedirs(os.path.join(folder, "bin"))
        write(folder, os.path.join("bin", "sh.exe"), "")
        git = os.path.join(folder, "cmd", "git.exe")
        which = lambda name: git if name == "git" else None
        with mock.patch.object(common.shutil, "which", which), mock.patch.object(common.os, "name", "nt"):
            self.assertEqual(common.posix_shell("sh"), os.path.join(folder, "bin", "sh.exe"))
        with mock.patch.object(common.shutil, "which", lambda name: None), mock.patch.object(common.os, "name", "posix"):
            self.assertIsNone(common.posix_shell("sh"))


@unittest.skipUnless(shutil.which("sh"), "needs a POSIX sh")
class Recipes(unittest.TestCase):
    def setUp(self):
        self.repos = GitRepos()
        self.addCleanup(self.repos.cleanup)
        for folder in ("src/update", "docs"):
            os.makedirs(os.path.join(self.repos.checkout, folder))
        self.repos.commit({"src/update/apply.rs": "x" + NL, "docs/guide.md": "y" + NL,
                           "REVIEW.md": "# Review" + NL + "## Updates" + NL + "- Test the update on a copy." + NL
                           + "## Docs" + NL + "- Links work." + NL}, "base")

    def recipe(self, name, args, env):
        return subprocess.run([shutil.which("sh"), os.path.join(TOOLBOX, "recipes", name + ".sh")] + args,
                              cwd=self.repos.checkout, env=dict(os.environ, PYTHON=sys.executable, **env),
                              capture_output=True, text=True)

    def test_checks_before_coding_lists_the_triggered_sections_from_globs(self):
        review_map = write(self.repos.root, "map.json", json.dumps(
            {"sections": [{"heading": "Updates", "paths": ["src/update/**"]}, {"heading": "Docs", "paths": ["docs/**"]}]}))
        done = self.recipe("checks-before-coding", ["src/update/*", "src/new_file.rs"],
                           {"MAP": review_map, "REVIEW": os.path.join(self.repos.checkout, "REVIEW.md")})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Test the update on a copy.", done.stdout)
        self.assertNotIn("Links work.", done.stdout)

    def test_risk_replay_reads_the_log_and_prints_the_split(self):
        sha = self.repos.git(self.repos.checkout, "rev-parse", "HEAD")
        log = write(self.repos.root, "o.jsonl", json.dumps({"number": 5, "merge_sha": sha, "author_association": "OWNER",
                                                            "outcome": "clean", "bad": False}) + NL)
        config = write(self.repos.root, "risk.json", json.dumps({"high": [{"name": "updater", "paths": ["src/update/**"]}]}))
        self.repos.commit({"docs/guide.md": "z" + NL}, "second")   # so the first commit has a parent
        sha2 = self.repos.git(self.repos.checkout, "rev-parse", "HEAD")
        write(self.repos.root, "o.jsonl", json.dumps({"number": 6, "merge_sha": sha2, "author_association": "OWNER",
                                                      "outcome": "clean", "bad": False}) + NL)
        done = self.recipe("risk-replay", [], {"CONFIG": config, "LOG": log})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("undecided        1   100%", done.stdout)


if __name__ == "__main__":
    unittest.main()
