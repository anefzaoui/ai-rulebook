"""Tests for the merge-line flow. The queue, done, stamp and lock files are real (in a temporary
folder); the merge-pinned recipe and the clock are faked, so nothing is merged and nothing waits.
The sync step runs for real on temporary git repositories; only the pieces that ask GitHub
(pr-head, pr-push-fixes) are faked, and the fake pr-push-fixes pushes to the local "origin"."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from helpers import GitRepos, load_flow, load_piece, records, run_main
from lib import common, flow

line = load_flow("merge-line")
lock_take = load_piece("lock-take")
REAL_RUN_PIECE = common.run_piece
A, B, C = "a" * 40, "b" * 40, "c" * 40


class FakeTime:
    """A clock that only moves when the flow sleeps; `on_sleep` runs at each sleep."""

    def __init__(self, on_sleep=None):
        self.now = 0.0
        self.sleeps = []
        self.on_sleep = on_sleep

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds
        if self.on_sleep:
            self.on_sleep()


class LineBase(unittest.TestCase):
    """Folders, fakes and helpers shared by the tests below."""

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.queue = os.path.join(self.folder, "queue.txt")
        self.done = os.path.join(self.folder, "queue.done")
        self.stamps = os.path.join(self.folder, "stamps")
        self.locks = os.path.join(self.folder, "locks")
        self.hold = os.path.join(self.folder, "line.hold")
        self.log = os.path.join(self.folder, "line.log")
        os.makedirs(self.stamps)
        os.makedirs(self.locks)
        self.write(self.queue, f"# merge order\n1 {A}\n2 {B}\n")
        for number in (1, 2, 3):
            self.write(os.path.join(self.stamps, f"{number}.md"), "Verified: tests.\n")
        self.recipe_calls = []
        self.recipe_codes = {}
        self.during_merge = None
        self.time = FakeTime()

    def tearDown(self):
        shutil.rmtree(self.folder)

    def write(self, path, text, mode="w"):
        with open(path, mode, encoding="utf-8") as handle:
            handle.write(text)

    def fake_recipe(self, name, args, settings=None, shell="sh"):
        self.recipe_calls.append((name, list(args), settings))
        number = int(args[-3])
        if self.during_merge:
            self.during_merge(number)
        return self.recipe_codes.get(number, 0)

    def run_line(self, *argv):
        base = ["--queue", self.queue, "--done", self.done, "--stamps", self.stamps,
                "--lock-dir", self.locks, "--repo", "owner/repo"]
        with mock.patch.object(flow, "recipe", self.fake_recipe), \
                mock.patch.object(flow, "clock", self.time.clock), \
                mock.patch.object(flow, "sleep", self.time.sleep):
            code, out, err = run_main(line, base + list(argv))
        return code, records(out), err

    def done_lines(self):
        if not os.path.exists(self.done):
            return []
        with open(self.done, encoding="utf-8") as handle:
            return handle.read().splitlines()

    def events(self, out):
        return [record["event"] for record in out]


class MergeLine(LineBase):
    def test_dry_run_checks_the_first_entry_only_and_writes_nothing(self):
        code, out, _ = self.run_line()
        self.assertEqual(code, 0)
        self.assertEqual(len(self.recipe_calls), 1)
        name, args, settings = self.recipe_calls[0]
        self.assertEqual(name, "merge-pinned")
        self.assertNotIn("--apply", args)
        self.assertEqual(args[:2], [1, A])
        self.assertEqual(settings["REPO"], "owner/repo")
        self.assertEqual(self.done_lines(), [])
        self.assertEqual(os.listdir(self.locks), [])
        self.assertEqual(self.events(out), ["dry-run"])

    def test_apply_merges_in_order_marks_done_and_releases_the_lock(self):
        code, out, _ = self.run_line("--apply", "--log", self.log)
        self.assertEqual(code, 0)
        self.assertEqual([call[1][:3] for call in self.recipe_calls], [["--apply", 1, A], ["--apply", 2, B]])
        self.assertEqual(self.done_lines(), [f"1 {A}", f"2 {B}"])
        self.assertEqual(self.events(out), ["started", "lock-taken", "merging", "merged", "merging", "merged",
                                            "idle-exit", "lock-released"])
        self.assertEqual(os.listdir(self.locks), [])
        with open(self.log, encoding="utf-8") as handle:
            self.assertEqual(len(handle.read().splitlines()), len(out))

    def test_a_refusal_is_logged_and_the_line_goes_on(self):
        self.recipe_codes[1] = 1
        code, out, _ = self.run_line("--apply")
        self.assertEqual(code, 0)
        results = [(r["event"], r.get("number")) for r in out if r["event"] in ("merged", "not-merged")]
        self.assertEqual(results, [("not-merged", 1), ("merged", 2)])
        self.assertEqual(self.done_lines(), [f"1 {A}", f"2 {B}"])

    def test_an_entry_without_a_stamp_is_skipped(self):
        os.remove(os.path.join(self.stamps, "2.md"))
        code, out, _ = self.run_line("--apply")
        self.assertIn("skipped", self.events(out))
        self.assertEqual(len(self.recipe_calls), 1)
        self.assertEqual(self.done_lines(), [f"1 {A}", f"2 {B}"])

    def test_entries_appended_while_it_runs_are_merged(self):
        def append_once(number):
            if number == 1:
                self.write(self.queue, f"3 {C}\n", mode="a")
        self.during_merge = append_once
        self.run_line("--apply")
        self.assertEqual([call[1][1] for call in self.recipe_calls], [1, 2, 3])

    def test_a_held_line_exits_at_once_and_frees_the_lock(self):
        # A merge train holds the line, then waits for its lock: the line must not sit on the lock
        # until its idle timeout (30 minutes here), it exits at once.
        self.write(self.hold, "held by merge-train\n")
        code, out, _ = self.run_line("--apply", "--hold", self.hold, "--idle-exit", "1800", "--poll", "30")
        self.assertEqual(code, 0)
        self.assertEqual(self.events(out), ["started", "lock-taken", "held-exit", "lock-released"])
        self.assertEqual(out[2]["hold"], self.hold)
        self.assertEqual(self.time.sleeps, [])
        self.assertEqual(self.recipe_calls, [])
        self.assertEqual(self.done_lines(), [])
        self.assertEqual(os.listdir(self.locks), [])
        # The waiting train gets the lock with no wait at all.
        self.assertEqual(run_main(lock_take, ["merge-line", "--dir", self.locks, "--wait", "0", "--apply"])[0], 0)

    def test_a_hold_made_during_a_merge_ends_the_line_after_that_merge(self):
        self.during_merge = lambda number: number == 1 and self.write(self.hold, "held\n")
        code, out, _ = self.run_line("--apply", "--hold", self.hold, "--idle-exit", "1800", "--poll", "30")
        self.assertEqual(code, 0)
        self.assertEqual(self.events(out), ["started", "lock-taken", "merging", "merged", "held-exit",
                                            "lock-released"])
        self.assertEqual(self.done_lines(), [f"1 {A}"])   # 2 stays in the queue for the next start
        self.assertEqual(self.time.sleeps, [])
        self.assertEqual(os.listdir(self.locks), [])

    def test_the_dry_run_says_a_held_line_would_exit(self):
        self.write(self.hold, "held\n")
        _, out, _ = self.run_line("--hold", self.hold)
        self.assertIn("exit at once", out[0]["note"])

    def test_waits_for_new_entries_until_idle_exit(self):
        def append_at_first_sleep():
            if len(self.time.sleeps) == 1:
                self.write(self.queue, f"3 {C}\n", mode="a")
        self.time.on_sleep = append_at_first_sleep
        self.run_line("--apply", "--idle-exit", "60", "--poll", "30")
        self.assertEqual([call[1][1] for call in self.recipe_calls], [1, 2, 3])

    def test_lock_held_by_another_line_means_nothing_is_done(self):
        other = run_main(lock_take, ["merge-line", "--dir", self.locks, "--apply"])
        self.assertEqual(other[0], 0)
        code, out, _ = self.run_line("--apply", "--lock-wait", "0")
        self.assertEqual(code, 3)
        self.assertEqual(self.recipe_calls, [])
        self.assertEqual(self.events(out)[-1], "lock-busy")


GENERATOR = (
    "import glob\n"
    "# Like a translation extractor: one catalogue made from every strings file.\n"
    "lines = sorted(line.upper() for name in glob.glob('strings*.txt') for line in open(name).read().split())\n"
    "open('out.txt', 'w', newline='\\n').write(''.join(line + '\\n' for line in lines))\n"
)


class MergeLineSync(LineBase):
    """--sync: a pull request behind the main branch is synced, regenerated, pushed, then merged."""

    def setUp(self):
        super().setUp()
        self.repos = GitRepos()
        checkout = self.repos.checkout
        os.makedirs(os.path.join(checkout, "tools"))
        self.base = self.repos.commit({"CHANGELOG.md": "# Changes\n- base\n", "app.py": "x = 1\n",
                                       "strings.txt": "hello\n", "out.txt": "HELLO\n", "tools/gen.py": GENERATOR},
                                      "base")
        self.repos.git(checkout, "push", "--quiet", "origin", "main")
        self.pin = self.repos.commit({"CHANGELOG.md": "# Changes\n- topic\n- base\n",
                                      "strings-topic.txt": "topic\n", "out.txt": "HELLO\nTOPIC\n"},
                                     "topic", branch="topic", start=self.base)
        self.repos.git(checkout, "push", "--quiet", "origin", "topic")
        self.repos.publish_pull(7, self.pin)
        self.write(self.queue, f"7 {self.pin}\n")
        self.write(os.path.join(self.stamps, "7.md"), "Verified: tests.\n")
        self.heads = {7: self.pin}
        self.push_refused = None
        self.push_rejected = False
        regen = os.path.join(self.folder, "regen.json")
        self.write(regen, json.dumps({"generators": [{
            "name": "catalogue", "command": ["{python}", "tools/gen.py"], "generator_files": ["tools/"],
            "generator_from": "base", "generated": ["out.txt"]}]}))
        self.sync_config = os.path.join(self.folder, "sync.json")
        self.write(self.sync_config, json.dumps({"base": "origin/main", "keep_both": ["out.txt"],
                                                 "regenerate_config": regen, "head_wait": 30}))
        self.old_folder = os.getcwd()
        os.chdir(checkout)

    def tearDown(self):
        os.chdir(self.old_folder)
        self.repos.cleanup()
        super().tearDown()

    def main_moves(self, files):
        self.main_sha = self.repos.commit(files, "main moves", branch="main")
        self.repos.git(self.repos.checkout, "push", "--quiet", "origin", "main")
        return self.main_sha

    def fake_run_piece(self, name, args, stdin_text=None):
        if name == "pr-head":
            number = int(args[0])
            return 0, json.dumps({"number": number, "state": "open", "head": self.heads[number]}) + "\n"
        if name == "pr-push-fixes":
            tree = args[args.index("--worktree") + 1]
            new_head = self.repos.git(tree, "rev-parse", "HEAD")
            commits = self.repos.git(tree, "log", "--format=%s", f"{self.heads[7]}..HEAD").splitlines()
            record = {"number": 7, "head_repo": "owner/repo", "branch": "topic", "pr_head": self.heads[7],
                      "new_head": new_head, "commits": [{"subject": c} for c in commits],
                      "reason": self.push_refused, "action": "refused" if self.push_refused else "would-push"}
            if self.push_rejected and "--apply" in args:
                raise common.ToolError("pr-push-fixes failed: git push failed: rejected (fetch first)")
            if not self.push_refused and "--apply" in args:
                self.repos.git(tree, "push", "--quiet", "origin", "HEAD:refs/heads/topic")
                self.heads[7] = new_head
                record["action"] = "pushed"
            return (1 if self.push_refused else 0), json.dumps(record) + "\n"
        return REAL_RUN_PIECE(name, args, stdin_text)

    def run_sync(self, *argv):
        with mock.patch.object(common, "run_piece", self.fake_run_piece):
            return self.run_line("--sync", self.sync_config, *argv)

    def merged_heads(self):
        return [call[1][-2] for call in self.recipe_calls]

    def worktrees(self):
        return len(self.repos.git(self.repos.checkout, "worktree", "list").splitlines())

    def test_a_pull_request_that_contains_main_is_merged_at_its_pin(self):
        code, out, _ = self.run_sync("--apply")
        self.assertEqual(code, 0)
        self.assertIn("sync-not-needed", self.events(out))
        self.assertEqual(self.merged_heads(), [self.pin])

    def test_behind_main_it_syncs_regenerates_pushes_and_merges_the_new_head(self):
        self.main_moves({"CHANGELOG.md": "# Changes\n- main\n- base\n", "strings-main.txt": "main\n",
                         "out.txt": "HELLO\nMAIN\n"})
        code, out, err = self.run_sync("--apply")
        self.assertEqual(code, 0, err)
        synced = [r for r in out if r["event"] == "synced"][0]
        new_head = synced["new_head"]
        self.assertEqual(self.merged_heads(), [new_head])
        self.assertEqual(self.repos.git(self.repos.origin, "rev-parse", "refs/heads/topic"), new_head)
        # Only commits on top of the pin: nothing of the author's was replaced.
        self.repos.git(self.repos.checkout, "merge-base", "--is-ancestor", self.pin, new_head)
        show = lambda path: self.repos.git(self.repos.checkout, "show", f"{new_head}:{path}")
        self.assertEqual(show("out.txt").split(), ["HELLO", "MAIN", "TOPIC"])  # regenerated, not kept-both
        self.assertIn("- topic", show("CHANGELOG.md"))
        self.assertIn("- main", show("CHANGELOG.md"))
        self.assertEqual(self.done_lines(), [f"7 {self.pin}"])   # the queue's own line
        self.assertEqual(self.worktrees(), 1)

    def test_a_code_conflict_is_refused_and_nothing_is_pushed(self):
        self.main_moves({"app.py": "x = 3\n"})
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "topic")
        conflicting = self.repos.commit({"app.py": "x = 2\n"}, "topic edits app", branch="topic")
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "main")
        self.repos.publish_pull(7, conflicting)
        self.heads[7] = conflicting
        self.write(self.queue, f"7 {conflicting}\n")
        code, out, _ = self.run_sync("--apply")
        self.assertEqual(code, 0)
        refused = [r for r in out if r["event"] == "sync-refused"][0]
        self.assertEqual(refused["conflicts"], ["app.py"])
        self.assertEqual(self.recipe_calls, [])
        self.assertEqual(self.heads[7], conflicting)
        self.assertEqual(self.done_lines(), [f"7 {conflicting}"])
        self.assertEqual(self.worktrees(), 1)

    def test_a_fork_that_refuses_edits_is_not_merged(self):
        self.main_moves({"strings-main.txt": "main\n"})
        self.push_refused = "it comes from the fork someone/repo, which does not allow edits by maintainers"
        code, out, _ = self.run_sync("--apply")
        refused = [r for r in out if r["event"] == "sync-refused"][0]
        self.assertEqual(refused["step"], "pr-push-fixes")
        self.assertEqual(self.recipe_calls, [])

    def test_a_push_git_rejects_stops_the_entry_not_the_line(self):
        self.main_moves({"strings-main.txt": "main\n"})
        self.push_rejected = True
        self.heads[1] = "f" * 40   # entry 1 moved: no sync is tried, merge-pinned refuses it
        self.write(self.queue, f"7 {self.pin}\n1 {A}\n")
        code, out, _ = self.run_sync("--apply")
        self.assertEqual(code, 0)
        refused = [r for r in out if r["event"] == "sync-refused"][0]
        self.assertIn("rejected", refused["reason"])
        self.assertEqual(self.done_lines(), [f"7 {self.pin}", f"1 {A}"])

    def test_dry_run_tries_the_sync_and_throws_it_away(self):
        self.main_moves({"CHANGELOG.md": "# Changes\n- main\n- base\n"})
        code, out, err = self.run_sync()
        self.assertEqual(code, 0, err)
        dry = [r for r in out if r["event"] == "sync-dry-run"][0]
        self.assertEqual(dry["keep_both"], ["CHANGELOG.md"])
        self.assertEqual(dry["generators"], [["catalogue", "would-run"]])
        # The sync merge commit, and the main branch's own commit it brings along.
        self.assertIn(f"Merge origin/main ({self.main_sha[:12]}) into merge-line-sync-7", dry["would_push"])
        self.assertEqual(dry["push_to"], "owner/repo:topic")
        self.assertEqual(self.merged_heads(), [self.pin])
        self.assertNotIn("--apply", self.recipe_calls[0][1])
        self.assertEqual(self.repos.git(self.repos.origin, "rev-parse", "refs/heads/topic"), self.pin)
        self.assertEqual(self.worktrees(), 1)
        self.assertEqual(self.done_lines(), [])

    def test_a_bad_sync_config_stops_the_line_before_it_starts(self):
        self.write(self.sync_config, '{"base": "main"}')
        code, out, err = self.run_sync("--apply")
        self.assertEqual(code, 4)
        self.assertIn("REMOTE/BRANCH", err)
        self.assertEqual(out, [])


if __name__ == "__main__":
    unittest.main()
