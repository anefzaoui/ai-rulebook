"""Tests for load-by-owner, on the made-up process list in fixtures/pre-restart-snapshot/ps.txt (a web
server with a busy site pool, four Node processes and a render). No network, no ps run."""
import os
import unittest

from helpers import load_piece, records, run_main

owner = load_piece("load-by-owner")
PS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "pre-restart-snapshot", "ps.txt")


def run(*argv, stdin_text=""):
    return run_main(owner, list(argv), stdin_text=stdin_text)


def keys(found, kind):
    return [record["key"] for record in found if record["kind"] == kind]


class Sums(unittest.TestCase):
    def test_per_user_and_per_program_busiest_first(self):
        code, out, err = run("--ps", PS)
        self.assertEqual(code, 0, err)
        found = records(out)
        self.assertEqual(keys(found, "user")[:3], ["ops", "site-a", "app-user"])
        site_a = [r for r in found if r["kind"] == "user" and r["key"] == "site-a"][0]
        self.assertEqual(site_a, {"kind": "user", "key": "site-a", "processes": 4, "cpu_percent": 187.6,
                                  "rss_mb": 378.3})
        fpm = [r for r in found if r["kind"] == "process" and r["key"] == "php-fpm8.3"][0]
        self.assertEqual(fpm, {"kind": "process", "key": "php-fpm8.3", "processes": 7, "cpu_percent": 188.3,
                               "rss_mb": 537.0, "users": ["root", "site-a", "site-b"]})
        self.assertIn("28 process(es) of 7 user(s): CPU 613.4%", err)

    def test_never_prints_process_ids(self):
        _, out, _ = run("--ps", PS)
        for record in records(out):
            self.assertNotIn("pid", record)
        self.assertNotIn("4242", out)

    def test_names_with_spaces_and_top(self):
        _, out, _ = run("--ps", PS, "--top", "20")
        self.assertIn("PM2 v5.3.0: God", keys(records(out), "process"))
        self.assertIn("tmux: server", keys(records(out), "process"))
        _, out, _ = run("--ps", PS, "--top", "2")
        self.assertEqual(len(keys(records(out), "user")), 2)
        self.assertEqual(len(keys(records(out), "process")), 2)

    def test_sort_by_memory(self):
        _, out, _ = run("--ps", PS, "--sort", "rss")
        found = records(out)
        self.assertEqual(keys(found, "user")[:2], ["ops", "app-user"])
        self.assertEqual(keys(found, "process")[:3], ["blender", "node", "mariadbd"])

    def test_group_folds_names(self):
        text = ("site-a 10 5.0 1024 60 php-fpm7.4\nsite-b 11 7.0 2048 60 php-fpm8.3\n"
                "root 12 0.0 0 60 kworker/0:1-events\nroot 13 0.0 0 60 kworker/u8:2\n")
        _, out, _ = run("--group", "php-fpm", "--group", "^(kworker)/", stdin_text=text)
        found = records(out)
        self.assertEqual(keys(found, "process"), ["php-fpm", "kworker"])
        self.assertEqual(found[-2]["cpu_percent"], 12.0)
        self.assertEqual(found[-2]["users"], ["site-a", "site-b"])
        self.assertEqual(found[-1]["processes"], 2)

    def test_header_line_and_comma_decimals(self):
        text = "USER PID %CPU RSS ELAPSED COMMAND\nsite-a 10 12,5 2048 60 php-fpm8.3\n"
        code, out, _ = run(stdin_text=text)
        self.assertEqual(code, 0)
        self.assertEqual(records(out)[0]["cpu_percent"], 12.5)

    def test_text_tables(self):
        code, out, _ = run("--ps", PS, "--top", "3", "--format", "text")
        self.assertEqual(code, 0)
        self.assertIn("users (top 3 of 7, by CPU)", out)
        self.assertIn("programs (top 3 of 15, by CPU)", out)
        self.assertIn("php-fpm8.3  root, site-a, site-b", out)
        _, out, _ = run("--ps", PS, "--format", "text", "--sort", "rss")
        self.assertIn("by memory", out)


class Errors(unittest.TestCase):
    def test_bad_input_and_usage(self):
        for argv, stdin_text, code, message in (
                ([], "site-a 10 5.0 1024 php-fpm8.3\n", 4, "ps line 1 is not"),
                ([], "root 9 0.0 0 60 kworker/u24:2-events_unbound\nweb 10 0.1 9 60 node <defunct>\n", 0, ""),
                ([], "", 4, "no process"),
                (["--ps", os.path.join(os.path.dirname(PS), "missing.txt")], "", 4, "cannot read"),
                (["--group", "("], "", 2, "--group"),
                (["--top", "x"], "", 2, "at least 1")):
            with self.subTest(argv=argv, stdin_text=stdin_text):
                got, _, err = run(*argv, stdin_text=stdin_text)
                self.assertEqual(got, code, err)
                self.assertIn(message, err)

    def test_a_command_line_is_refused_and_never_printed(self):
        # ps -o args instead of comm: the arguments can hold a password. Built here, not in a fixture.
        line = "site-a 10 5.0 1024 60 mysqldump --user=backup --password=" + "x" * 12 + " shop\n"
        code, out, err = run(stdin_text=line)
        self.assertEqual((code, out), (4, ""))
        self.assertIn("like a command line", err)
        self.assertNotIn("password", err)
        self.assertNotIn("mysqldump", err)

    def test_a_short_command_line_is_refused_too(self):
        # Within 15 characters, but an option, an = or a path after a space: arguments, not a name.
        for name in ("sh -c x=hunter", "mysql -pS3cret1", "a=b", "php /srv/x.php"):
            with self.subTest(name=name):
                code, out, err = run(stdin_text=f"ops 13 0.0 100 99999 {name}\n")
                self.assertEqual((code, out), (4, ""))
                self.assertIn("like a command line", err)
                self.assertNotIn(name.split()[-1], err)
        # Real process names with spaces still count.
        names = ("tmux: server", "php-fpm: pool w", "Web Content", "PM2 v5.3.0: God", "kworker/0:1-events")
        text = "".join(f"ops {pid} 1.0 100 60 {name}\n" for pid, name in enumerate(names, start=10))
        code, out, err = run(stdin_text=text)
        self.assertEqual(code, 0, err)
        self.assertEqual({r["key"] for r in records(out) if r["kind"] == "process"}, set(names))

    def test_help_is_the_docstring(self):
        code, out, _ = run("--help")
        self.assertEqual(code, 0)
        self.assertIn("never reads command lines", out)


if __name__ == "__main__":
    unittest.main()
