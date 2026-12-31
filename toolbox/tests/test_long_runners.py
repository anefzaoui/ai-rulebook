"""Tests for long-runners, and for the pre-restart-snapshot recipe that runs it with load-by-owner and
boot-drift. The made-up server in fixtures/pre-restart-snapshot/ was "taken" at 2026-12-31 09:00 UTC:
a 15-day-old shell loop, a render in a tmux session, two attached sessions, a transient timer. The
recipe runs with the `sh` on PATH (skipped when there is none). No network, no server."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import TOOLBOX, load_piece, records, run_main

runners = load_piece("long-runners")
HERE = os.path.dirname(os.path.abspath(__file__))
SNAP = os.path.join(HERE, "fixtures", "pre-restart-snapshot")
OWN = os.path.join(HERE, "fixtures", "long-runners")
PS, TMUX, TIMERS = (os.path.join(SNAP, name) for name in ("ps.txt", "tmux.txt", "timers.txt"))
TAKEN = "2026-12-31T09:00:00+00:00"
SH = shutil.which("sh")
RECIPE = os.path.join(TOOLBOX, "recipes", "pre-restart-snapshot.sh")
DAY = 86400


def run(*argv, stdin_text=""):
    return run_main(runners, list(argv), stdin_text=stdin_text)


def found_of(*argv, stdin_text=""):
    code, out, err = run(*argv, stdin_text=stdin_text)
    return code, records(out), err


def pairs(found):
    return [(record["kind"], record["key"], record["age_seconds"]) for record in found]


class Defaults(unittest.TestCase):
    def test_shells_loops_tmux_and_transient_timers_oldest_first(self):
        code, found, err = found_of("--ps", PS, "--tmux", TMUX, "--timers", TIMERS, "--now", TAKEN)
        self.assertEqual(code, 1, err)
        self.assertEqual(pairs(found), [
            ("timer", "run-r3f9c2a7d.timer", 15 * DAY + 600),
            ("process", "bash", 15 * DAY),
            ("tmux", "ops", 15 * DAY),
            ("process", "bash", 3 * DAY),
            ("process", "tmux: server", 3 * DAY),
            ("tmux", "render", 3 * DAY)])
        self.assertEqual(found[1], {"kind": "process", "key": "bash", "age_seconds": 15 * DAY, "user": "ops",
                                    "pid": 4242})
        self.assertEqual(found[2]["attached"], True)
        self.assertEqual(found[0]["activates"], "run-r3f9c2a7d.service")
        self.assertIn("6 long runner(s) at least 24h old (checked: 28 process(es), 3 tmux session(s), 3 timer(s))",
                      err)
        self.assertIn("2 tmux sessions attached at once (ops, ops-2)", err)

    def test_services_and_young_ones_do_not_count(self):
        _, found, _ = found_of("--ps", PS, "--older", "0")
        names = {record["key"] for record in found}
        self.assertEqual(names, {"bash", "sleep", "tmux: server"})
        for daemon in ("nginx", "mariadbd", "systemd", "node", "blender", "php-fpm8.3"):
            self.assertNotIn(daemon, names)
        _, found, _ = found_of("--ps", PS)
        self.assertNotIn(6001, [record.get("pid") for record in found])   # a 2-hour-old shell

    def test_standard_input_is_the_ps_text(self):
        with open(PS, encoding="utf-8") as handle:
            code, found, _ = found_of(stdin_text=handle.read())
        self.assertEqual((code, [record["pid"] for record in found]), (1, [4242, 5002, 5001]))


class Options(unittest.TestCase):
    def test_names_ignore_and_older(self):
        code, found, _ = found_of("--ps", PS, "--names", "blender|node", "--older", "2d")
        self.assertEqual((code, pairs(found)), (1, [("process", "node", 14 * DAY)] * 4 + [("process", "blender", 3 * DAY)]))
        code, found, _ = found_of("--ps", PS, "--ignore", "^bash$", "--ignore", "tmux")
        self.assertEqual((code, found), (0, []))
        code, found, err = found_of("--ps", PS, "--older", "30d")
        self.assertEqual((code, found), (0, []))
        self.assertIn("no long runner at least 30d old", err)
        code, found, _ = found_of("--ps", PS, "--older", "1w1d")
        self.assertEqual((code, [record["pid"] for record in found]), (1, [4242]))

    def test_durations(self):
        for text, seconds in (("30m", 1800), ("24h", DAY), ("7d", 7 * DAY), ("1w2d", 9 * DAY), ("90", 90),
                              ("1d12h", DAY + 12 * 3600)):
            with self.subTest(text=text):
                self.assertEqual(runners.duration_seconds(text), seconds)

    def test_text(self):
        code, out, _ = run("--ps", PS, "--tmux", TMUX, "--timers", TIMERS, "--now", TAKEN, "--format", "text")
        self.assertEqual(code, 1)
        self.assertIn("long runners, at least 24h old:", out)
        self.assertIn("15d 0h  process  ops   bash (pid 4242)", out)
        self.assertIn("ops (attached)", out)
        self.assertIn("run-r3f9c2a7d.timer (starts run-r3f9c2a7d.service)", out)
        self.assertIn("6 long runner(s) at least 24h old", out)
        code, out, _ = run("--ps", PS, "--older", "30d", "--format", "text")
        self.assertEqual((code, out.strip()), (0, "no long runner at least 30d old (checked: 28 process(es))"))


class Tmux(unittest.TestCase):
    def test_plain_tmux_ls_against_the_server_wall_clock(self):
        code, found, _ = found_of("--tmux", os.path.join(OWN, "tmux-ls.txt"), "--now", "2026-12-31T09:00:00",
                                  "--older", "0", "--tmux-user", "ops")
        self.assertEqual(code, 1)
        self.assertEqual([(r["key"], r["age_seconds"], r["attached"], r["user"]) for r in found],
                         [("ops", 15 * DAY, True, "ops"), ("render", 3 * DAY, False, "ops"),
                          ("ops-2", 7200, True, "ops")])

    def test_format_and_no_server(self):
        _, found, _ = found_of("--tmux", TMUX, "--now", "@1798707600", "--older", "0")
        self.assertEqual([r["age_seconds"] for r in found], [15 * DAY, 3 * DAY, 7200])
        folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, folder)
        empty = os.path.join(folder, "tmux.txt")
        with open(empty, "w", encoding="utf-8") as handle:
            handle.write("no server running on /tmp/tmux-1000/default\n")
        code, _, err = run("--tmux", empty)
        self.assertEqual(code, 4)
        self.assertIn("nothing to check", err)


class Timers(unittest.TestCase):
    def test_systemctl_show_blocks(self):
        _, found, _ = found_of("--timers", TIMERS, "--now", TAKEN, "--names", "timer", "--older", "0")
        self.assertEqual(pairs(found), [("timer", "apt-daily.timer", 40 * DAY), ("timer", "logrotate.timer", 40 * DAY),
                                        ("timer", "run-r3f9c2a7d.timer", 15 * DAY + 600)])   # old-report: inactive
        self.assertEqual(runners.systemd_time("@1797411000"), 1797411000.0)
        self.assertEqual(runners.systemd_time("Wed 2026-12-16 08:50:00 UTC"), 1797411000.0)
        wall = runners.systemd_time("Wed 2026-12-16 09:50:00 CET")   # a zone name: the server's wall clock
        self.assertEqual(runners.Clock("2026-12-31T10:00:00+01:00").age(wall), 15 * DAY + 600)

    def test_list_timers_has_no_start_time(self):
        code, found, _ = found_of("--timers", os.path.join(OWN, "list-timers.txt"))
        # Only the transient timer counts by default; its age is unknown, so it counts. run-u77 has no
        # next run: it will not fire again.
        self.assertEqual((code, pairs(found)), (1, [("timer", "run-r3f9c2a7d.timer", None)]))
        _, found, _ = found_of("--timers", os.path.join(OWN, "list-timers.txt"), "--names", ".")
        self.assertEqual([r["key"] for r in found], ["apt-daily-upgrade.timer", "logrotate.timer",
                                                     "run-r3f9c2a7d.timer"])
        self.assertEqual(found[0]["activates"], "apt-daily-upgrade.service")


class Errors(unittest.TestCase):
    def test_bad_input_and_usage(self):
        folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, folder)
        garbage = os.path.join(folder, "timers.txt")
        with open(garbage, "w", encoding="utf-8") as handle:
            handle.write("some other text\n")
        for argv, stdin_text, code, message in (
                ([], "root 1 0.0 100 systemd\n", 4, "ps line 1 is not"),
                ([], "ops 4242 0.0 5200 1296000 while true; do curl -s localhost; sleep 60; done\n", 4,
                 "like a command line"),
                ([], "", 4, "nothing to check"),
                (["--timers", garbage], "", 4, "neither systemctl show"),
                (["--tmux", PS], "", 4, "tmux line 1 is not"),
                (["--ps", os.path.join(folder, "missing")], "", 4, "cannot read"),
                (["--older", "soon"], "", 2, "is not a duration"),
                (["--now", "tomorrow"], "", 2, "is not a time"),
                (["--names", "("], "", 2, "--names"),
                (["--ps", "-", "--tmux", "-"], "", 2, "standard input")):
            with self.subTest(argv=argv):
                got, out, err = run(*argv, stdin_text=stdin_text)
                self.assertEqual(got, code, err)
                self.assertIn(message, err)
                self.assertNotIn("curl", err + out)

    def test_a_short_command_line_is_refused_too(self):
        for name in ("sh -c x=hunter", "mysql -pS3cret1", "a=b", "php /srv/x.php"):
            with self.subTest(name=name):
                code, out, err = run(stdin_text=f"ops 13 0.0 100 99999 {name}\n")
                self.assertEqual((code, out), (4, ""))
                self.assertIn("like a command line", err)
                self.assertNotIn(name.split()[-1], err)
        code, out, err = run("--names", "tmux", stdin_text="ops 13 0.0 100 9999999 tmux: server\n")
        self.assertEqual(code, 1, err)
        self.assertIn("tmux: server", out)

    def test_help_is_the_docstring(self):
        code, out, _ = run("--help")
        self.assertEqual(code, 0)
        self.assertIn("Exit codes: 0 no long runner", out)


def run_recipe(*args, folder=SNAP, cwd=None, **settings):
    env = {key: value for key, value in os.environ.items()
           if key not in ("TOP", "OLDER", "NAMES", "BOOT_IGNORE", "TAKEN")}
    env.update(PYTHON=sys.executable, TAKEN=TAKEN)
    env.update(settings)
    done = subprocess.run([SH, RECIPE, folder] + list(args), env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False, cwd=cwd)
    return done.returncode, done.stdout, done.stderr


@unittest.skipIf(SH is None, "no POSIX sh on PATH")
class PreRestartSnapshot(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, self.folder)

    def test_the_three_steps_and_what_will_not_come_back(self):
        code, out, err = run_recipe(TOP="3")
        self.assertEqual(code, 1, err)
        self.assertRegex(out, r"^== pre-restart snapshot of .*, made \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ, "
                              r"files taken 2026-12-31T09:00:00\+00:00\n")
        self.assertIn("users (top 3 of 7, by CPU)", out)
        self.assertIn("390.0  2832.0          1  blender     ops", out)
        self.assertIn("6 long runner(s) at least 24h old", out)
        self.assertIn("2 tmux sessions attached at once (ops, ops-2)", out)   # standard error, kept in order
        self.assertIn("pm2 app-user/worker: now online, at boot not restored", out)
        self.assertIn("unit webhook.service: now active, at boot does not start", out)
        self.assertIn("is cut off by a reboot and stays down", out)
        sections = [line for line in out.splitlines() if line.startswith("== ")]
        self.assertEqual([line.split(" (")[0] for line in sections[1:]],
                         ["== load per user and program", "== long runners", "== what comes back at boot",
                          "== before the restart"])

    def test_settings_reach_the_pieces(self):
        code, out, _ = run_recipe(OLDER="30d", BOOT_IGNORE="webhook.service app-user/*")
        self.assertEqual(code, 0, out)
        self.assertIn("no long runner at least 30d old", out)
        self.assertIn("clean: what runs now is what starts at boot", out)
        code, out, _ = run_recipe(OLDER="30d", NAMES="blender", BOOT_IGNORE="*")
        self.assertEqual(code, 0)
        _, out, _ = run_recipe(OLDER="1d", NAMES="blender", BOOT_IGNORE="*")
        self.assertIn("blender (pid 5010)", out)

    def test_boot_ignore_globs_are_not_matched_against_the_current_folder(self):
        with open(os.path.join(self.folder, "webhook.service.txt"), "w", encoding="utf-8") as handle:
            handle.write("x\n")
        _, out, _ = run_recipe(cwd=self.folder, BOOT_IGNORE="webhook*")
        self.assertNotIn("unit webhook.service", out)
        self.assertIn("pm2 app-user/worker: now online, at boot not restored", out)

    def fake_python(self, code):
        path = os.path.join(self.folder, "fake-python")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(f"#!/bin/sh\nexit {code}\n")
        os.chmod(path, 0o755)
        return path

    def test_any_other_exit_code_of_a_step_is_bad_input(self):
        for code in (3, 126, 127, 137):
            with self.subTest(code=code):
                self.assertEqual(run_recipe(PYTHON=self.fake_python(code))[0], 4)

    def test_no_python_is_exit_4_before_any_step(self):
        code, out, err = run_recipe(PYTHON=os.path.join(self.folder, "no-such-python"))
        self.assertEqual((code, out), (4, ""))
        self.assertIn("no Python found", err)
        bin_dir = os.path.join(self.folder, "bin")
        os.mkdir(bin_dir)
        os.symlink(shutil.which("dirname"), os.path.join(bin_dir, "dirname"))
        code, out, err = run_recipe(PYTHON="", PATH=bin_dir)
        self.assertEqual((code, out), (4, ""), err)
        self.assertIn("no Python found", err)

    def test_only_ps_needed(self):
        shutil.copy(PS, os.path.join(self.folder, "ps.txt"))
        code, out, err = run_recipe(folder=self.folder, OLDER="30d")
        self.assertEqual(code, 0, err)
        self.assertIn("not checked: no inventory.jsonl", out)
        self.assertIn("(checked: 28 process(es))", out)

    def test_out_is_written_only_with_apply_and_never_over_a_file(self):
        target = os.path.join(self.folder, "snapshot.txt")
        code, out, err = run_recipe("--out", target)
        self.assertEqual(code, 1)
        self.assertFalse(os.path.exists(target))
        self.assertIn(f"dry run: would write {target}", err)
        code, out, err = run_recipe("--out", target, "--apply")
        self.assertEqual(code, 1, err)
        with open(target, encoding="utf-8") as handle:
            written = handle.read()
        self.assertEqual(written, out)
        self.assertIn("written to", err)
        code, out, err = run_recipe("--out", target, "--apply")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("refused", err)
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), written)

    def test_usage_and_bad_input(self):
        code, out, _ = run_recipe(folder="--help")
        self.assertEqual(code, 0)
        self.assertIn("pre-restart-snapshot: before a restart", out)
        self.assertEqual(run_recipe("--apply")[0], 2)
        self.assertEqual(run_recipe("--out")[0], 2)
        self.assertEqual(run_recipe("--bogus")[0], 2)
        code, _, err = run_recipe(folder=self.folder)
        self.assertEqual(code, 4)
        self.assertIn("ps.txt", err)
        done = subprocess.run([SH, RECIPE], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 2)


if __name__ == "__main__":
    unittest.main()
