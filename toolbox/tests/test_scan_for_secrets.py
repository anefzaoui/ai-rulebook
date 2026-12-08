"""Tests for scan-for-secrets. The fake secrets are built at run time from pieces, so this file
itself holds no string that the scanner (or any other scanner) would flag."""
import os
import tempfile
import unittest

from helpers import FakeRun, load_piece, records, run_main

piece = load_piece("scan-for-secrets")

FAKE_GITHUB_TOKEN = "gh" + "p_" + "A1b2C3d4" * 5
FAKE_AWS_KEY = "AKI" + "A" + "ABCDEFGHIJKLMNOP"
FAKE_KEY_BLOCK = "-----BEGIN " + "RSA PRIVATE" + " KEY-----"
FAKE_URL = "https://deploy:" + "hunter22" + "@example.com/repo.git"
FAKE_ASSIGNMENT = "api_key" + ' = "' + "q8w7e6r5t4y3" + '"'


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

    def test_needs_exactly_one_input(self):
        code, _, err = run_main(piece, [])
        self.assertEqual(code, 4)
        self.assertIn("exactly one input", err)


if __name__ == "__main__":
    unittest.main()
