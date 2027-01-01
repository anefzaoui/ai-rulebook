"""Tests for scan-for-secrets. The fake secrets are built at run time from pieces, so this file
itself holds no string that the scanner (or any other scanner) would flag."""
import os
import sys
import tempfile
import time
import unittest

from helpers import FakeRun, GitRepos, load_piece, records, run_main

piece = load_piece("scan-for-secrets")

FAKE_GITHUB_TOKEN = "gh" + "p_" + "A1b2C3d4" * 5
FAKE_AWS_KEY = "AKI" + "A" + "ABCDEFGHIJKLMNOP"
FAKE_KEY_BLOCK = "-----BEGIN " + "RSA PRIVATE" + " KEY-----"
FAKE_URL = "https://deploy:" + "hunter22" + "@example.com/repo.git"
FAKE_ASSIGNMENT = "api_key" + ' = "' + "q8w7e6r5t4y3" + '"'


class MissingPaths(unittest.TestCase):
    """A named path that isn't there is a failure (exit 4), never "nothing found (0 file(s))"."""

    def test_a_missing_path_stops_both_scanners(self):
        with tempfile.TemporaryDirectory() as folder:
            real = os.path.join(folder, "a.txt")
            with open(real, "w", encoding="utf-8") as handle:
                handle.write("plain text\n")
            # A shell that passes a whole list as one word names a path that doesn't exist.
            glued = real + " " + os.path.join(folder, "b.txt")
            for name in ("scan-for-secrets", "scan-control-chars"):
                code, out, err = run_main(load_piece(name), [glued, "--format", "text"])
                self.assertEqual(code, 4, (name, out, err))
                self.assertIn("does not exist", err)
                self.assertNotIn("nothing found", out + err)
                code, _, _ = run_main(load_piece(name), [real, "--format", "text"])
                self.assertEqual(code, 0, name)

    def test_a_missing_path_after_one_with_findings_prints_nothing(self):
        # Every path is checked before the first line is read: no finding is printed, then exit 4.
        with tempfile.TemporaryDirectory() as folder:
            leaky = os.path.join(folder, "leaky.txt")
            with open(leaky, "w", encoding="utf-8") as handle:
                handle.write("token " + FAKE_GITHUB_TOKEN + "\nbell \a here\n")
            missing = os.path.join(folder, "missing.txt")
            for name in ("scan-for-secrets", "scan-control-chars"):
                for fmt in ("jsonl", "text"):
                    with self.subTest(name=name, fmt=fmt):
                        code, out, err = run_main(load_piece(name), [leaky, missing, "--format", fmt])
                        self.assertEqual((code, out), (4, ""), (name, err))
                        self.assertIn("missing.txt does not exist", err)
                        self.assertNotIn("leaky.txt", err)
                # The same file alone, and the folder that holds it, are scanned (exit 1: a finding).
                for target in (leaky, folder):
                    with self.subTest(name=name, target=target):
                        code, out, _ = run_main(load_piece(name), [target])
                        self.assertEqual(code, 1, name)
                        self.assertEqual([r["path"] for r in records(out)][:1], [leaky.replace(os.sep, "/")])


class KindsInLine(unittest.TestCase):
    def test_each_shape_is_found(self):
        cases = {
            FAKE_GITHUB_TOKEN: "GitHub token",
            FAKE_AWS_KEY: "AWS access key id",
            FAKE_KEY_BLOCK: "private key block",
            FAKE_URL: "password in a URL",
            FAKE_ASSIGNMENT: "secret assigned in code",
        }
        for text, kind in cases.items():
            self.assertIn(kind, piece.kinds_in_line("x " + text + " y", []), kind)

    def test_ordinary_text_is_clean(self):
        for text in ["password: see the manual", "token = os.environ.get(name)",
                     "https://example.com/path", "def secret_santa(): pass"]:
            self.assertEqual(piece.kinds_in_line(text, []), [], text)

    def test_user_folders(self):
        personal = "C:" + "\\Users\\" + "alice\\notes.txt"
        self.assertIn("path into a user folder", piece.kinds_in_line(personal, []))
        self.assertIn("path into a user folder", piece.kinds_in_line("see /home/" + "bob/x", []))
        self.assertEqual(piece.kinds_in_line("C:" + "\\Users\\" + "<user>\\x", []), [])
        self.assertEqual(piece.kinds_in_line("cd /home/" + "runner/work", []), [])
        # A test's placeholder user is not a person (a false alarm seen on a real pull request).
        self.assertEqual(piece.kinds_in_line('Path::new(r"C:' + '\\Users\\' + 'someone\\Downloads")', []), [])
        self.assertEqual(piece.kinds_in_line('PathBuf::from("/home/' + 'someone/Videos")', []), [])

    def test_passwords_in_real_urls_are_still_found(self):
        secret = ":" + "hunter22" + "@"
        for scheme in ("https", "ftp", "git+ssh", "postgresql", "mongodb+srv", "redis", "chrome-extension",
                       "s" * 32, "x." + "y" * 30):
            self.assertIn("password in a URL", piece.kinds_in_line(scheme + "://deploy" + secret + "host/", []), scheme)
        # A scheme of 33 characters or more is no real scheme; its last 32 still are (a match is "look here").
        self.assertIn("password in a URL", piece.kinds_in_line("a." + "b" * 40 + ".svn://u" + secret + "h", []))
        self.assertEqual(piece.kinds_in_line("s" * 33 + "://deploy" + secret + "host/", []), [])

    def test_a_long_run_of_scheme_characters_scans_fast(self):
        # The URL shape once read every start in "a.a.a..." to the end: 200,000 characters took 15 s.
        for text in ("a." * 100000, "a-" * 100000, "a+" * 100000, "a" * 200000, "a.:" * 70000):
            started = time.monotonic()
            self.assertEqual(piece.kinds_in_line(text, []), [])
            self.assertLess(time.monotonic() - started, 2.0, text[:6])

    def test_private_words_report_the_list_line_not_the_word(self):
        words = [(3, "acme corp")]
        self.assertEqual(piece.kinds_in_line("Built for ACME Corp.", words), ["private word (list line 3)"])


class CommandLine(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.file = os.path.join(self.folder, "config.txt")
        with open(self.file, "w", encoding="utf-8") as handle:
            handle.write("fine line\n" + "token " + FAKE_GITHUB_TOKEN + "\n")

    def tearDown(self):
        os.remove(self.file)
        os.rmdir(self.folder)

    def test_report_has_place_and_kind_but_never_the_value(self):
        code, out, _ = run_main(piece, [self.file])
        self.assertEqual(code, 1)
        self.assertEqual(records(out), [{"path": self.file.replace(os.sep, "/"), "line": 2, "kind": "GitHub token"}])
        self.assertNotIn(FAKE_GITHUB_TOKEN, out)

    def test_clean_file_exits_zero(self):
        with open(self.file, "w", encoding="utf-8") as handle:
            handle.write("nothing here\n")
        self.assertEqual(run_main(piece, [self.file])[0], 0)

    def test_diff_scans_only_added_lines_with_new_line_numbers(self):
        diff = ("diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -4,0 +5,2 @@\n"
                "+ok\n+" + FAKE_AWS_KEY + "\n-" + FAKE_GITHUB_TOKEN + "\n")
        fake = FakeRun({("git", "diff"): diff})
        code, out, _ = run_main(piece, ["--diff", "main...HEAD"], fake)
        self.assertEqual(code, 1)
        self.assertEqual(records(out), [{"path": "a.py", "line": 6, "kind": "AWS access key id"}])

    def test_history_finds_a_secret_a_later_commit_deleted(self):
        # The case this option exists for: the tree is clean today, the history is not.
        repos = GitRepos()
        here = os.getcwd()
        try:
            leaked = repos.commit({"app.cfg": "name = demo\ntoken " + FAKE_GITHUB_TOKEN + "\n"}, "add config")
            repos.commit({"app.cfg": "name = demo\n"}, "remove the token")
            os.chdir(repos.checkout)
            self.assertEqual(run_main(piece, ["--git-files"])[0], 0, "today's files are clean")
            code, out, err = run_main(piece, ["--history"])
            self.assertEqual(code, 1)
            self.assertEqual(records(out), [{"path": leaked[:12] + ":app.cfg", "line": 2, "kind": "GitHub token"}])
            self.assertNotIn(FAKE_GITHUB_TOKEN, out + err)
            self.assertIn("added", err)
        finally:
            os.chdir(here)
            repos.cleanup()

    def test_history_reads_one_log_stream_and_refuses_options_as_revisions(self):
        log = ("commit " + "a" * 40 + "\n\ndiff --git a/x.txt b/x.txt\n--- /dev/null\n+++ b/x.txt\n@@ -0,0 +1,2 @@\n"
               "+fine\n+" + FAKE_AWS_KEY + "\n")
        fake = FakeRun({("git", "log"): log})
        code, out, _ = run_main(piece, ["--history", "main"], fake)
        self.assertEqual(records(out), [{"path": "a" * 12 + ":x.txt", "line": 2, "kind": "AWS access key id"}])
        self.assertTrue(fake.called("git", "log", "-p"))
        # An option where a revision belongs never reaches git log (the command line or the guard refuses it).
        fake = FakeRun({("git", "log"): log})
        code, _, _ = run_main(piece, ["--history", "--output=/tmp/x"], fake)
        self.assertNotEqual(code, 0)
        self.assertFalse(fake.called("git", "log"))

    def test_needs_exactly_one_input(self):
        code, _, err = run_main(piece, [])
        self.assertEqual(code, 4)
        self.assertIn("exactly one input", err)


class EveryAddedLineIsRead(unittest.TestCase):
    """--diff, --history and --git-files against real repositories: no added line is passed over,
    whatever its file is called, whatever characters it holds and however it begins."""

    def setUp(self):
        self.repos, self.here = GitRepos(), os.getcwd()
        self.repos.commit({"start.txt": "start\n"}, "start")
        os.chdir(self.repos.checkout)

    def tearDown(self):
        os.chdir(self.here)
        self.repos.cleanup()

    def assert_found(self, argv, path, lines):
        code, out, err = run_main(piece, argv)
        self.assertEqual(records(out), [{"path": path, "line": line, "kind": "GitHub token"} for line in lines])
        self.assertEqual(code, 1)
        self.assertNotIn(FAKE_GITHUB_TOKEN, out + err)

    def assert_found_in_a_commit(self, path, text, lines):
        """Commit one file, then look for the token on these lines through each git input."""
        sha = self.repos.commit({path: text}, "a change")
        with self.subTest(input="--diff"):
            self.assert_found(["--diff", "HEAD~1...HEAD"], path, lines)
        with self.subTest(input="--history"):
            self.assert_found(["--history"], f"{sha[:12]}:{path}", lines)
        with self.subTest(input="--git-files"):
            self.assert_found(["--git-files"], path, lines)

    def test_a_file_name_outside_ascii(self):
        name = chr(0x65E5) + chr(0x672C) + ".txt"
        self.assert_found_in_a_commit(name, "fine\n" + FAKE_GITHUB_TOKEN + "\n", [2])

    def test_a_file_name_with_a_space(self):
        self.assert_found_in_a_commit("my notes.txt", "fine\n" + FAKE_GITHUB_TOKEN + "\n", [2])

    def test_only_a_line_feed_ends_a_line(self):
        # Python also splits at these; git, editors and GitHub's line numbers do not.
        # The parent is an empty file each time, so every line of the text counts as added.
        for code in (0x0B, 0x0C, 0x0D, 0x1C, 0x1D, 0x1E, 0x85, 0x2028, 0x2029):
            with self.subTest(character=f"U+{code:04X}"):
                text = "first\nbefore" + chr(code) + FAKE_GITHUB_TOKEN + "\nfine\n" + FAKE_GITHUB_TOKEN + "\n"
                self.repos.commit({"start.txt": ""}, "emptied")
                sha = self.repos.commit({"start.txt": text}, "a change")
                self.assert_found(["--diff", "HEAD~1...HEAD"], "start.txt", [2, 4])
                self.assert_found(["--history", f"{sha}~1..{sha}"], f"{sha[:12]}:start.txt", [2, 4])
                self.assert_found(["--git-files"], "start.txt", [2, 4])

    def test_windows_line_endings(self):
        self.repos.git(self.repos.checkout, "config", "core.autocrlf", "false")
        self.assert_found_in_a_commit("a.txt", "fine\r\n" + FAKE_GITHUB_TOKEN + "\r\n", [2])

    def test_an_added_line_that_looks_like_a_file_header(self):
        text = "++ counter\n" + FAKE_GITHUB_TOKEN + "\n++ b/other.txt\n" + FAKE_GITHUB_TOKEN + "\n"
        self.assert_found_in_a_commit("a.txt", text, [2, 4])

    def test_a_removed_line_that_looks_like_a_file_header(self):
        self.repos.commit({"a.txt": "-- a/note\nkept\n"}, "a comment")
        self.repos.commit({"a.txt": FAKE_GITHUB_TOKEN + "\nkept\n" + FAKE_GITHUB_TOKEN + "\n"}, "a change")
        self.assert_found(["--diff", "HEAD~1...HEAD"], "a.txt", [1, 3])

    def test_diff_settings_of_the_person_do_not_change_what_is_read(self):
        # Each of these changes how `git diff` writes its headers or how much it shows.
        text = "".join(f"line {number}\n" for number in range(1, 7))
        self.repos.commit({"a.txt": text}, "six lines")
        changed = text.replace("line 2\n", "changed\n").replace("line 5\n", FAKE_GITHUB_TOKEN + "\n")
        sha = self.repos.commit({"a.txt": changed}, "a change")
        for setting, value in (("diff.noprefix", "true"), ("diff.interHunkContext", "9")):
            with self.subTest(setting=setting):
                self.repos.git(self.repos.checkout, "config", setting, value)
                try:
                    self.assert_found(["--diff", "HEAD~1...HEAD"], "a.txt", [5])
                    self.assert_found(["--history"], f"{sha[:12]}:a.txt", [5])
                finally:
                    self.repos.git(self.repos.checkout, "config", "--unset", setting)
        with self.subTest(setting="diff.mnemonicPrefix"):   # "w/" instead of "b/", for uncommitted changes
            self.repos.git(self.repos.checkout, "config", "diff.mnemonicPrefix", "true")
            self.repos.git(self.repos.checkout, "reset", "--quiet", "--soft", "HEAD~1")
            self.assert_found(["--diff", "HEAD"], "a.txt", [5])

    def test_textconv_relative_and_show_root_do_not_hide_added_lines(self):
        # All three settings active at once: root token, outside-subfolder token, and textconv on *.txt.
        with open(os.path.join(self.repos.checkout, "start.txt"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write("fine\n" + FAKE_GITHUB_TOKEN + "\n")
        self.repos.git(self.repos.checkout, "commit", "--quiet", "--amend", "-a", "-m", "start")
        root = self.repos.git(self.repos.checkout, "rev-parse", "HEAD")
        os.mkdir(os.path.join(self.repos.checkout, "sub"))
        sha = self.repos.commit({"start.txt": "clean\n", ".gitattributes": "*.txt diff=hide\n",
                                 "sub/in.txt": "in\n", "a.txt": "fine\n" + FAKE_GITHUB_TOKEN + "\n"}, "add")
        py = sys.executable.replace("\\", "/")
        self.repos.git(self.repos.checkout, "config", "diff.hide.textconv", f'"{py}" -c "print(0)"')
        self.repos.git(self.repos.checkout, "config", "diff.relative", "true")
        self.repos.git(self.repos.checkout, "config", "log.showRoot", "false")
        os.chdir(os.path.join(self.repos.checkout, "sub"))
        self.assert_found(["--diff", "HEAD~1...HEAD"], "a.txt", [2])
        code, out, err = run_main(piece, ["--history"])
        self.assertEqual(code, 1)
        self.assertEqual(records(out), [{"path": f"{sha[:12]}:a.txt", "line": 2, "kind": "GitHub token"},
                                        {"path": f"{root[:12]}:start.txt", "line": 2, "kind": "GitHub token"}])
        self.assertNotIn(FAKE_GITHUB_TOKEN, out + err)

    def test_a_merge_against_all_its_parents(self):
        # `<merge>^!` makes git write a combined diff: one sign column per parent, "@@@" headers.
        base = self.repos.git(self.repos.checkout, "rev-parse", "HEAD")
        self.repos.commit({"a.txt": "one\nours\nend\n"}, "ours", branch="ours", start=base)
        self.repos.commit({"a.txt": "one\ntheirs\nend\n"}, "theirs", branch="theirs", start=base)
        self.repos.git(self.repos.checkout, "merge", "--quiet", "--strategy=ours", "--no-commit", "ours")
        self.repos.commit({"a.txt": "one\n" + FAKE_GITHUB_TOKEN + "\nend\n"}, "resolved", branch="theirs")
        self.assert_found(["--diff", "HEAD^!"], "a.txt", [2])


class FileNamesInADiff(unittest.TestCase):
    def test_names_git_quotes_come_back_as_they_are(self):
        # Quotes, tabs and line breaks can't be in a Windows file name, so this diff is written out.
        names = {'"b/say \\"hi\\".txt"': 'say "hi".txt',
                 '"b/tab\\there.txt"': "tab\there.txt",
                 '"b/back\\\\slash.txt"': "back\\slash.txt",
                 '"b/\\346\\227\\245 \\001.txt"\t': chr(0x65E5) + " \x01.txt",
                 "b/two words.txt\t": "two words.txt"}
        for written, name in names.items():
            with self.subTest(name=ascii(name)):
                diff = ("diff --git a/x b/x\n--- /dev/null\n+++ " + written + "\n@@ -0,0 +1 @@\n+"
                        + FAKE_AWS_KEY + "\n\\ No newline at end of file\n")
                _, out, _ = run_main(piece, ["--diff", "main...HEAD"], FakeRun({("git", "diff"): diff}))
                self.assertEqual([record["path"] for record in records(out)], [name.replace(os.sep, "/")])

    def test_a_name_stays_on_its_own_line_in_text(self):
        # A line feed in a name would start a line of its own, and a CI runner reads "::error::" there
        # as a command. An escape character would reach the terminal.
        diff = ('diff --git a/x b/x\n--- /dev/null\n+++ "b/a\\n::error::b\\033[2J.txt"\n@@ -0,0 +1 @@\n+'
                + FAKE_AWS_KEY + "\n")
        fake = FakeRun({("git", "diff"): diff})
        _, out, _ = run_main(piece, ["--diff", "main...HEAD", "--format", "text"], fake)
        self.assertEqual(out, "a\\n::error::b\\x1b[2J.txt:1: AWS access key id\n")
        _, out, _ = run_main(piece, ["--diff", "main...HEAD"], fake)   # JSON keeps the exact name
        self.assertEqual(records(out)[0]["path"], "a\n::error::b\x1b[2J.txt")

    def test_a_name_that_begins_like_a_command_does_not_begin_its_line_in_text(self):
        for name in ("::error::b.txt", "  ::error::b.txt"):   # a runner skips the spaces
            diff = f"diff --git a/x b/x\n--- /dev/null\n+++ b/{name}\n@@ -0,0 +1 @@\n+{FAKE_AWS_KEY}\n"
            _, out, _ = run_main(piece, ["--diff", "main...HEAD", "--format", "text"], FakeRun({("git", "diff"): diff}))
            self.assertEqual(out, f"./{name}:1: AWS access key id\n")

    def test_a_name_that_holds_the_runners_older_command_is_broken_up_in_text(self):
        # GitHub's runner looks for this form anywhere in a line, not only where it begins.
        diff = f"diff --git a/x b/x\n--- /dev/null\n+++ b/e##[error]f.txt\n@@ -0,0 +1 @@\n+{FAKE_AWS_KEY}\n"
        fake = FakeRun({("git", "diff"): diff})
        _, out, _ = run_main(piece, ["--diff", "main...HEAD", "--format", "text"], fake)
        self.assertEqual(out, "e##\\[error]f.txt:1: AWS access key id\n")
        _, out, _ = run_main(piece, ["--diff", "main...HEAD"], fake)   # JSON keeps the exact name
        self.assertEqual(records(out)[0]["path"], "e##[error]f.txt")

    def test_a_name_outside_ascii_is_shown_as_it_is(self):
        name = chr(0xE9) + "t" + chr(0xE9) + " " + chr(0x65E5) + ".txt"
        diff = f"diff --git a/x b/x\n--- /dev/null\n+++ b/{name}\t\n@@ -0,0 +1 @@\n+{FAKE_AWS_KEY}\n"
        _, out, _ = run_main(piece, ["--diff", "main...HEAD", "--format", "text"], FakeRun({("git", "diff"): diff}))
        self.assertEqual(out, f"{name}:1: AWS access key id\n")


if __name__ == "__main__":
    unittest.main()
