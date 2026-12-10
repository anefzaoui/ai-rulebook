"""Tests for the merge-line flow's config mode (--config FILE COMMAND): the queue commands, the
words log, stack ordering, and the sync with hooks and the merged-tree check. git runs for real on
temporary repositories; the pieces that ask GitHub (pr-head, CI) and the merge-pinned recipe are
faked, so nothing is pushed or merged."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import GitRepos, load_flow
from lib import common, flow, linequeue, stack

line = load_flow("merge-line")
REAL_RUN_PIECE = common.run_piece
NL = "\n"


def pull(number, head, branch="topic", base="main", state="open", stacked_on=()):
    return {"number": number, "state": state, "draft": False, "head": head, "branch": branch,
            "head_repo": "owner/repo", "base": base, "mergeable": True, "title": f"change {number}",
            "stacked_on": list(stacked_on)}


class QueueFile(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, self.folder)
        self.queue = os.path.join(self.folder, "queue.txt")
        with open(self.queue, "w", encoding="utf-8") as handle:
            handle.write("# tonight" + NL + "12" + NL + "#13" + NL + "14 " + "a" * 40 + NL)

    def test_entries_add_top_move_remove_keep_the_comments(self):
        self.assertEqual(linequeue.entries(self.queue), [(12, None), (13, None), (14, "a" * 40)])
        linequeue.add(self.queue, 15)
        linequeue.add(self.queue, 11, top=True)
        linequeue.add(self.queue, 16, after=12)
        self.assertEqual([n for n, _ in linequeue.entries(self.queue)], [11, 12, 16, 13, 14, 15])
        linequeue.move(self.queue, 15, 2)
        self.assertTrue(linequeue.remove(self.queue, 16))
        self.assertFalse(linequeue.remove(self.queue, 99))
        self.assertEqual([n for n, _ in linequeue.entries(self.queue)], [11, 15, 12, 13, 14])
        self.assertEqual(linequeue.read_lines(self.queue)[0], "# tonight")
        self.assertEqual(linequeue.add(self.queue, 12), "#12 is already queued")

    def test_a_bad_line_is_named(self):
        with open(self.queue, "a", encoding="utf-8") as handle:
            handle.write("twelve" + NL)
        with self.assertRaises(common.ToolError):
            linequeue.entries(self.queue)

    def test_words_log_keeps_the_words_monitors_grep_for(self):
        path = os.path.join(self.folder, "line.log")
        log = linequeue.WordsLog(flow.EventLog("merge-line"), path)
        with mock.patch("sys.stdout"):
            log.event("merged", number=12, head="b" * 40)
            log.event("conflict", number=13, files="a.rs, b.rs")
            log.event("red", number=14, location="src/a.rs:3:5", error="error[E0308]: mismatched types")
            log.event("not-merged", number=15, reason="CI timeout")
            log.event("idle-exit", minutes=30)
        text = open(path, encoding="utf-8").read()
        for words in ("#12 MERGED at bbbbbbbbbbbb", "#13: CODE CONFLICT (a.rs, b.rs), left for a human",
                      "#14 RED: the merged-tree check failed at src/a.rs:3:5", "#15 not merged: CI timeout",
                      "line idle 30 min, stopped"):
            self.assertIn(words, text)


class ConfigLine(unittest.TestCase):
    """A real repository; GitHub's answers come from self.pulls."""

    def setUp(self):
        self.repos = GitRepos()
        self.addCleanup(self.repos.cleanup)
        self.base = self.repos.commit({"app.py": "x = 1" + NL, "ROADMAP.md": "# Roadmap" + NL + "- base" + NL,
                                       "data.txt": "a" + NL, "tool.py": "print('base tool')" + NL}, "base")
        self.repos.git(self.repos.checkout, "push", "--quiet", "origin", "main")
        self.run_folder = os.path.join(self.repos.root, "run")
        os.makedirs(os.path.join(self.run_folder, "stamps"))
        self.queue = os.path.join(self.run_folder, "queue.txt")
        self.log_path = os.path.join(self.run_folder, "line.log")
        self.pulls = {}
        self.merged = []
        self.sync = {"when": "needed", "sync_in": "worktree"}
        self.main_red, self.main_checks = [], []
        self.recipe_codes, self.recipe_settings, self.approvals = [], [], []
        self.running = {"verdict": "pending", "waiting": ["CI: in_progress"], "running": ["CI / android"]}
        self.verdicts = {}   # sha -> ci-verdict's verdict (default green)
        cwd = os.getcwd()
        os.chdir(self.repos.checkout)
        self.addCleanup(os.chdir, cwd)

    def config(self, **extra):
        data = {"queue": self.queue, "stamps": os.path.join(self.run_folder, "stamps", "{number}.md"),
                "log": self.log_path, "hold": os.path.join(self.run_folder, "hold"),
                "stop": os.path.join(self.run_folder, "stop"), "idle_exit": 0, "rounds": 1,
                "lock_dir": os.path.join(self.run_folder, "locks"), "sync": dict(self.sync)}
        data.update(extra)
        path = os.path.join(self.run_folder, "line.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        return line.load_line_config(path)

    def queue_up(self, *numbers):
        with open(self.queue, "w", encoding="utf-8") as handle:
            handle.write("".join(f"{number}{NL}" for number in numbers))
        for number in numbers:
            with open(os.path.join(self.run_folder, "stamps", f"{number}.md"), "w", encoding="utf-8") as handle:
                handle.write("Verified: tests" + NL)

    def topic(self, number, files, branch=None, start=None, **fields):
        sha = self.repos.commit(files, f"change {number}", branch=branch or f"topic{number}", start=start or self.base)
        self.repos.publish_pull(number, sha)
        self.pulls[number] = pull(number, sha, branch=branch or f"topic{number}", **fields)
        return sha

    def main_moves(self, files):
        sha = self.repos.commit(files, "main moves", branch="main")
        self.repos.git(self.repos.checkout, "push", "--quiet", "origin", "main")
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "--detach")
        return sha

    def fake_run_piece(self, name, args, stdin_text=None):
        if name == "pr-head":
            return 0, json.dumps(self.pulls[int(args[0])]) + NL
        if name == "ci-approve-for-commit":
            self.approvals.append(list(args))
            return 0, ""
        if name == "ci-runs-for-commit":
            return 0, args[0]   # the commit, so the faked ci-verdict below knows which one it judges
        if name == "pr-retarget":
            return 0, ""
        if name == "ci-verdict":
            if "--running-jobs" in args:
                return 3, json.dumps(self.running) + NL
            return 0, json.dumps({"verdict": self.verdicts.get((stdin_text or "").strip(), "green")}) + NL
        if name == "pr-push-fixes":
            raise AssertionError("nothing is pushed in these tests")
        if name == "ci-first-red":
            self.main_checks.append(list(args))
            return (1 if self.main_red else 0), "".join(json.dumps(record) + NL for record in self.main_red)
        return REAL_RUN_PIECE(name, args, stdin_text)

    def fake_recipe(self, name, args, settings=None, shell="sh"):
        self.recipe_settings.append(settings)
        if self.recipe_codes:
            code = self.recipe_codes.pop(0)
            code = code() if callable(code) else code   # a callable: something happens during the CI wait
            if code != 0:
                return code   # merge-pinned's CI wait ran out of time (3) or CI was red (1), nothing merged
        self.merged.append((int(args[1]), args[2]))
        self.pulls[int(args[1])]["state"] = "merged"
        return 0

    def run_line(self, config):
        events = []
        log = linequeue.WordsLog(flow.EventLog("merge-line"), config["log"])
        log.events.event = lambda name, **fields: events.append(dict(fields, event=name)) or fields
        with mock.patch.object(common, "run_piece", self.fake_run_piece), \
                mock.patch.object(flow, "recipe", self.fake_recipe), \
                mock.patch.object(flow, "sleep", lambda seconds: None):
            line.run_config_line(config, log)
        return events

    def test_a_stacked_pull_request_waits_for_the_one_below(self):
        # The queue lists the upper one first; it waits, the lower one merges, then the upper one.
        lower = self.topic(1, {"app.py": "x = 2" + NL})
        self.topic(2, {"data.txt": "b" + NL}, start=lower, base="topic1")
        self.queue_up(2, 1)
        events = self.run_line(self.config())
        self.assertEqual([number for number, _ in self.merged], [1, 2])
        names = [(event["event"], event.get("number")) for event in events]
        self.assertLess(names.index(("stack-wait", 2)), names.index(("merged", 1)))
        self.assertEqual(linequeue.entries(self.queue), [])
        self.assertIn("#2 waits: stacked on #1", open(self.log_path, encoding="utf-8").read())

    def test_a_stack_named_in_the_description_waits_too(self):
        self.topic(3, {"app.py": "x = 3" + NL})
        self.topic(4, {"data.txt": "c" + NL}, stacked_on=[3])
        self.pulls[3]["state"] = "open"
        self.queue_up(4)
        with open(self.queue, "a", encoding="utf-8") as handle:
            handle.write("3" + NL)
        events = self.run_line(self.config())
        self.assertEqual([event["event"] for event in events if event.get("number") == 4][0], "stack-wait")

    def test_code_conflict_stops_that_one_and_the_line_goes_on(self):
        self.topic(5, {"app.py": "x = 5" + NL})
        self.topic(6, {"data.txt": "d" + NL})
        self.main_moves({"app.py": "x = 9" + NL})
        self.queue_up(5, 6)
        events = self.run_line(self.config())
        self.assertEqual([number for number, _ in self.merged], [6])
        self.assertIn("#5: CODE CONFLICT (app.py), left for a human", open(self.log_path, encoding="utf-8").read())
        self.assertTrue(any(event["event"] == "conflict" for event in events))

    def test_red_merged_tree_check_is_not_merged_and_names_the_location(self):
        # Both merge cleanly in git; together they break: the check sees it before any push.
        script = os.path.join(self.run_folder, "check.py")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write("import sys" + NL + "src = open('app.py').read() + open('data.txt').read()" + NL
                         + "if 'x = 7' in src and 'old' in src:" + NL
                         + "    print('error[E0308]: mismatched types')" + NL
                         + "    print('  --> app.py:1:5')" + NL + "    sys.exit(1)" + NL)
        self.sync["check"] = {"command": [sys.executable, script]}
        self.topic(7, {"app.py": "x = 7" + NL})
        self.main_moves({"data.txt": "old" + NL})
        self.queue_up(7)
        events = self.run_line(self.config())
        self.assertEqual(self.merged, [])
        red = [event for event in events if event["event"] == "red"][0]
        self.assertEqual(red["location"], "app.py:1:5")
        self.assertIn("#7 RED: the merged-tree check failed at app.py:1:5", open(self.log_path, encoding="utf-8").read())

    def test_green_check_without_a_sync_merges_the_pin(self):
        self.sync["check"] = {"command": [sys.executable, "-c", "print('ok')"]}
        head = self.topic(8, {"app.py": "x = 8" + NL})
        self.main_moves({"data.txt": "e" + NL})
        self.queue_up(8)
        events = self.run_line(self.config())
        self.assertEqual(self.merged, [(8, head)])
        self.assertTrue(any(event["event"] == "check-green" for event in events))

    def test_rehearse_runs_resolvers_hooks_and_the_base_tool_and_keeps_a_branch(self):
        # A command hook and a from_base hook: the base's tool runs on the tree's data, even though
        # the pull request changed the tool.
        self.sync.update({"when": "behind", "hooks": [
            {"name": "note", "command": [sys.executable, "-c", "open('hooked.txt', 'w').write('yes')"],
             "stage": ["hooked.txt"]},
            {"name": "gen", "from_base": ["tool.py"], "inputs": ["data.txt"],
             "commands": [[sys.executable, "tool.py"], [sys.executable, "-c",
                                                        "open('out.txt', 'w').write(open('data.txt').read().upper())"]],
             "outputs": ["out.txt"]}]})
        self.topic(9, {"ROADMAP.md": "# Roadmap" + NL + "- nine" + NL + "- base" + NL,
                       "tool.py": "raise SystemExit('the pull request tool must not run')" + NL})
        self.main_moves({"ROADMAP.md": "# Roadmap" + NL + "- main" + NL + "- base" + NL, "data.txt": "f" + NL})
        config = self.config()
        events = []
        log = flow.EventLog("merge-line")
        log.event = lambda name, **fields: events.append(dict(fields, event=name)) or fields
        with mock.patch.object(common, "run_piece", self.fake_run_piece):
            base_sha = line.fetch_for(config, [9])
            head = line.prepare(config, log, self.pulls[9], base_sha, None, apply=False, keep_branch="merge-line-try-9")
        self.assertIsNotNone(head, events)
        show = lambda path: self.repos.git(self.repos.checkout, "show", f"merge-line-try-9:{path}")
        self.assertEqual(show("hooked.txt"), "yes")
        self.assertEqual(show("out.txt"), "F")
        self.assertIn("- nine", show("ROADMAP.md"))
        self.assertIn("- main", show("ROADMAP.md"))
        self.assertTrue(any(event["event"] == "rehearsed" for event in events))

    def test_a_merged_stack_syncs_with_the_squash_commit_as_merge_base(self):
        # #1 was squash-merged; #2 was built on #1's commits. A plain merge of main conflicts (git
        # sees #1's commits and the squash as two changes); with the squash commit as the merge
        # base, only #2's own change is left.
        lower = self.topic(1, {"app.py": "x = 2" + NL})
        upper = self.topic(2, {"app.py": "x = 2" + NL + "y = 3" + NL}, start=lower, branch="topic2")
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "main")
        squash = self.repos.commit({"app.py": "x = 2" + NL}, "change one (#1)", branch="main")
        main = self.repos.commit({"data.txt": "z" + NL}, "later", branch="main")
        self.assertIsNotNone(stack.merge_tree(upper, main)[1])
        self.assertEqual(stack.stacked_merge_base(main, upper, 1, lower), squash)
        tree, conflicts = stack.own_change_onto(main, upper, lower, merge_base=squash)
        self.assertEqual(conflicts, [])
        listing = self.repos.git(self.repos.checkout, "ls-tree", "-r", tree)
        self.assertIn("app.py", listing)

    def test_a_held_line_exits_at_once_without_waiting_for_its_idle_time(self):
        self.topic(30, {"app.py": "x = 3" + NL})
        self.queue_up(30)
        config = self.config(idle_exit=1800)
        with open(config["hold"], "w", encoding="utf-8") as handle:
            handle.write("held by merge-train" + NL)
        sleeps = []
        with mock.patch.object(flow, "sleep", sleeps.append):
            events = self.run_line(config)
        self.assertEqual([event["event"] for event in events], ["held-exit"])
        self.assertEqual(sleeps, [])
        self.assertEqual(self.recipe_settings, [])
        self.assertEqual([n for n, _ in linequeue.entries(self.queue)], [30])   # still queued
        with open(config["log"], encoding="utf-8") as handle:
            self.assertIn("line held (hold file): exit, lock freed", handle.read())

    def test_commands_edit_the_queue_and_the_hold_and_stop_files(self):
        self.queue_up(20, 21)
        config = self.config()
        argv = ["merge-line.py", "--config", config["path"]]
        with mock.patch("sys.stdout"):
            for command in (["add", "22", "--top"], ["move", "20", "3"], ["remove", "21"], ["pause"], ["stop"]):
                with mock.patch.object(sys, "argv", argv + command):
                    self.assertEqual(line.main(), 0)
        self.assertEqual([n for n, _ in linequeue.entries(self.queue)], [22, 20])
        self.assertTrue(os.path.exists(config["hold"]) and os.path.exists(config["stop"]))
        with mock.patch.object(sys, "argv", argv + ["resume"]), mock.patch("sys.stdout"):
            line.main()
        self.assertFalse(os.path.exists(config["hold"]))
        events = self.run_line(config)
        self.assertEqual([event["event"] for event in events], ["stopped"])
        self.assertFalse(os.path.exists(config["stop"]))


    # Carry-over, main red and the urgent lane.

    def stamp_text(self, number):
        return open(os.path.join(self.run_folder, "stamps", f"{number}.md"), encoding="utf-8").read()

    def pin_queue(self, *entries):
        with open(self.queue, "w", encoding="utf-8") as handle:
            handle.write("".join(" ".join(str(part) for part in entry) + NL for entry in entries))
        for entry in entries:
            with open(os.path.join(self.run_folder, "stamps", f"{entry[0]}.md"), "w", encoding="utf-8") as handle:
                handle.write("Verified: tests" + NL)

    def test_a_head_synced_after_the_stamp_carries_over_and_merges_that_exact_head(self):
        old = self.topic(11, {"app.py": "x = 11" + NL})
        main = self.main_moves({"data.txt": "g" + NL})
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "topic11")
        self.repos.git(self.repos.checkout, "merge", "--quiet", "--no-edit", main)
        new = self.repos.git(self.repos.checkout, "rev-parse", "HEAD")
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "--detach")
        self.repos.publish_pull(11, new)
        self.pulls[11]["head"] = new
        self.pin_queue((11, old))
        events = self.run_line(self.config(carry_over={"on": True}))
        self.assertEqual(self.merged, [(11, new)])
        self.assertTrue(any(event["event"] == "carried-over" for event in events))
        self.assertIn(f"Carried over: verified at {old[:12]}; {new[:12]} holds the same own change", self.stamp_text(11))
        self.assertIn("CARRIED OVER", open(self.log_path, encoding="utf-8").read())

    def test_a_head_with_a_new_change_waits_for_a_new_stamp_then_pin_releases_it(self):
        old = self.topic(12, {"app.py": "x = 12" + NL})
        new = self.repos.commit({"data.txt": "more" + NL}, "more", branch="topic12")
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "--detach")
        self.repos.publish_pull(12, new)
        self.pulls[12]["head"] = new
        self.pin_queue((12, old))
        config = self.config(carry_over={"on": True})
        events = self.run_line(config)
        self.assertEqual(self.merged, [])
        self.assertEqual([event["event"] for event in events if event.get("number") == 12], ["recheck-needed"])
        self.assertEqual(linequeue.entries(self.queue), [(12, old)])
        self.assertIn("RE-CHECK NEEDED", open(self.log_path, encoding="utf-8").read())
        with mock.patch.object(sys, "argv", ["merge-line.py", "--config", config["path"], "pin", "12", new]), \
                mock.patch("sys.stdout"):
            line.main()
        self.run_line(config)
        self.assertEqual(self.merged, [(12, new)])

    def test_main_red_holds_every_entry_but_an_urgent_one_allowed_through(self):
        self.topic(13, {"app.py": "x = 13" + NL})
        self.topic(14, {"data.txt": "h" + NL})
        self.pin_queue((13,), (14, "urgent"))
        self.main_red = [{"workflow": "CI", "state": "red", "latest": {"id": 77}, "first_red": {"sha": "f" * 40},
                          "pull_request": {"number": 10}}]
        config = self.config(main_red={"wait": True, "exclude_workflows": ["Nightly"]},
                             urgent={"relax": ["main_red"]})
        with mock.patch.object(flow, "triage_run", lambda run_id, repo_args=(): [{"infra": False}]):
            events = self.run_line(config)
        self.assertEqual(self.merged, [(14, self.pulls[14]["head"])])
        self.assertEqual(linequeue.entries(self.queue), [(13, None)])
        self.assertIn(["--exclude-workflow", "Nightly"], [args[-2:] for args in self.main_checks])
        names = [event["event"] for event in events]
        self.assertEqual(names.count("main-red"), 1)
        self.assertIn("urgent", names)
        words = open(self.log_path, encoding="utf-8").read()
        self.assertIn("main RED (CI), waiting", words)
        self.assertIn("#14 URGENT: relaxed main_red", words)

    def test_main_red_from_infrastructure_only_does_not_wait(self):
        self.topic(15, {"app.py": "x = 15" + NL})
        self.pin_queue((15,))
        self.main_red = [{"workflow": "CI", "state": "red", "latest": {"id": 78}}]
        with mock.patch.object(flow, "triage_run", lambda run_id, repo_args=(): [{"infra": True}]):
            events = self.run_line(self.config(main_red={"wait": True}))
        self.assertEqual([number for number, _ in self.merged], [15])
        self.assertIn("main-red-infra", [event["event"] for event in events])

    def test_urgent_goes_first_when_order_is_relaxed(self):
        self.topic(16, {"app.py": "x = 16" + NL})
        self.topic(17, {"data.txt": "i" + NL})
        self.pin_queue((16,), (17, "urgent"))
        self.run_line(self.config(urgent={"relax": ["order"]}))
        self.assertEqual([number for number, _ in self.merged], [17, 16])

    def test_an_unknown_relaxed_check_is_refused(self):
        with self.assertRaises(common.ToolError):
            self.config(urgent={"relax": ["review"]})

    def test_approval_happens_inside_the_ci_wait_not_once_before_it(self):
        # After a sync's push the new head's runs only appear later: merge-pinned's CI wait approves
        # them at every look (APPROVE=1), for that head only; nothing is approved ahead of it.
        head = self.topic(18, {"app.py": "x = 18" + NL})
        self.queue_up(18)
        self.run_line(self.config(approve_runs=True))
        self.assertEqual(self.merged, [(18, head)])
        self.assertEqual((self.recipe_settings[0]["APPROVE"], self.approvals), ("1", []))
        self.recipe_settings.clear()
        self.topic(19, {"data.txt": "j" + NL})
        self.queue_up(19)
        self.run_line(self.config())
        self.assertIsNone(self.recipe_settings[0]["APPROVE"])

    def test_a_ci_wait_that_ran_out_of_time_is_looked_at_once_more_and_merges(self):
        head = self.topic(20, {"app.py": "x = 20" + NL})
        self.queue_up(20)
        self.recipe_codes = [3]
        events = self.run_line(self.config(ci_wait_minutes=120))
        self.assertEqual(self.merged, [(20, head)])
        self.assertEqual([event["event"] for event in events if event.get("number") == 20][-2:],
                         ["ci-wait-again", "merged"])
        self.assertEqual([settings["CI_ARGS"] for settings in self.recipe_settings], ["--timeout 7200"] * 2)
        self.assertIn(f"#20: CI wait timed out after 0 min at {head[:12]}, looking once more",
                      open(self.log_path, encoding="utf-8").read())

    def test_a_second_time_out_says_so_and_names_the_jobs_still_running(self):
        self.topic(21, {"app.py": "x = 21" + NL})
        self.queue_up(21)
        self.recipe_codes = [3, 3]
        events = self.run_line(self.config())
        self.assertEqual(self.merged, [])
        reason = [event for event in events if event["event"] == "not-merged"][0]["reason"]
        self.assertEqual(reason, "CI wait timed out after 0 min; still running: CI / android")
        self.assertIn("#21 not merged: CI wait timed out after 0 min; still running: CI / android",
                      open(self.log_path, encoding="utf-8").read())
        self.assertEqual(len(self.recipe_settings), 2)   # looked again once, not a third time

    # A head that moves while the line waits on CI: superseded, never "CI FAIL" (the role trap
    # "Red that was only cancelled"). The newer push cancels the older head's runs, so its verdict is
    # red (ci-verdict counts a cancelled run as red); that red says nothing about the change.

    def words(self):
        with open(self.log_path, encoding="utf-8") as handle:
            return handle.read()

    def bot_pushes_during_the_ci_wait(self, number, files):
        """A recipe step: a bot pushes a commit onto the pull request's branch, then CI is red at the old head."""
        def step():
            self.verdicts[self.pulls[number]["head"]] = "red"
            new = self.repos.commit(files, "bot", branch=f"topic{number}")
            self.repos.git(self.repos.checkout, "checkout", "--quiet", "--detach")
            self.repos.publish_pull(number, new)
            self.pulls[number]["head"] = new
            return 1
        return step

    def test_red_at_a_head_that_moved_is_superseded_and_carries_over_when_the_change_is_the_same(self):
        old = self.topic(30, {"app.py": "x = 30" + NL})
        self.pin_queue((30, old))
        self.recipe_codes = [self.bot_pushes_during_the_ci_wait(30, {"ROADMAP.md": "# Roadmap" + NL + "- bot" + NL})]
        events = self.run_line(self.config(carry_over={"on": True, "ignore": ["ROADMAP.md"]}))
        new = self.pulls[30]["head"]
        self.assertNotEqual(old, new)
        names = [event["event"] for event in events if event.get("number") == 30]
        self.assertEqual(names, ["taken", "superseded", "carried-over", "taken", "merged"])
        superseded = [event for event in events if event["event"] == "superseded"][0]
        self.assertEqual((superseded["old"], superseded["new"], superseded["verdict"]), (old, new, "red"))
        self.assertEqual(self.merged, [(30, new)])   # pinned to the exact new head, after the carry-over
        words = self.words()
        self.assertIn(f"#30 superseded: head moved {old[:12]} -> {new[:12]}", words)
        self.assertNotIn("FAIL", words)
        self.assertIn("CARRIED OVER", words)

    def test_red_at_a_head_that_moved_with_a_new_change_needs_a_re_check_and_is_not_merged(self):
        old = self.topic(31, {"app.py": "x = 31" + NL})
        self.pin_queue((31, old))
        self.recipe_codes = [self.bot_pushes_during_the_ci_wait(31, {"app.py": "x = 31 + 1" + NL})]
        events = self.run_line(self.config(carry_over={"on": True}))
        names = [event["event"] for event in events if event.get("number") == 31]
        self.assertEqual(names, ["taken", "superseded", "recheck-needed"])
        self.assertEqual(self.merged, [])
        self.assertEqual(linequeue.entries(self.queue), [(31, old)])   # held for a renewed stamp (pin N SHA)
        words = self.words()
        self.assertIn("superseded: head moved", words)
        self.assertIn("RE-CHECK NEEDED", words)
        self.assertNotIn("FAIL", words)

    def test_a_moved_head_without_carry_over_is_never_merged_unchecked(self):
        old = self.topic(32, {"app.py": "x = 32" + NL})
        self.pin_queue((32, old))
        self.recipe_codes = [self.bot_pushes_during_the_ci_wait(32, {"ROADMAP.md": "# Roadmap" + NL + "- bot" + NL})]
        events = self.run_line(self.config())
        names = [event["event"] for event in events if event.get("number") == 32]
        self.assertEqual(names, ["taken", "superseded", "recheck-needed"])
        self.assertIn("carry-over is off", [e for e in events if e["event"] == "recheck-needed"][0]["reason"])
        self.assertEqual(self.merged, [])
        self.assertEqual(linequeue.entries(self.queue), [])   # left the queue: queue the new head once verified

    def test_red_at_a_head_that_did_not_move_is_a_ci_fail(self):
        head = self.topic(33, {"app.py": "x = 33" + NL})
        self.pin_queue((33, head))
        self.verdicts[head] = "red"
        self.recipe_codes = [1]
        events = self.run_line(self.config(carry_over={"on": True}))
        names = [event["event"] for event in events if event.get("number") == 33]
        self.assertEqual(names, ["taken", "ci-fail"])
        self.assertEqual(self.merged, [])
        words = self.words()
        self.assertIn(f"#33 CI FAIL at {head[:12]}, not merged", words)
        self.assertNotIn("superseded", words)

    def test_the_ci_wait_limit_is_given_once(self):
        with self.assertRaises(common.ToolError):
            self.config(ci_wait_minutes=60, ci_args="--timeout 600")
        with self.assertRaises(common.ToolError):
            self.config(ci_wait_minutes=0)
        self.assertEqual(line.merge_pinned_settings(self.config(ci_args="--expect CI"))["CI_ARGS"], "--expect CI")


if __name__ == "__main__":
    unittest.main()
