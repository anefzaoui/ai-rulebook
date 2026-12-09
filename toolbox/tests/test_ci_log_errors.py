"""Tests for ci-log-errors. The job log is a fake text; no network."""
import re
import unittest

from helpers import FakeRun, load_piece, records, run_main

piece = load_piece("ci-log-errors")
LOG = ("2026-01-01T10:00:00.0000000Z Compiling app\n"
       "2026-01-01T10:00:01.0000000Z \x1b[31merror[E0308]: mismatched types\x1b[0m\n"
       "2026-01-01T10:00:02.0000000Z all good here\n"
       "2026-01-01T10:00:03.0000000Z ##[error]Process completed with exit code 101.\n")


def re_list():
    return [re.compile(text) for text in piece.ERROR_PATTERNS]


class CiLogErrors(unittest.TestCase):
    def test_keeps_error_lines_cleaned(self):
        fake = FakeRun({("gh", "api", "--allow-escape-sequences", "repos/owner/repo/actions/jobs/9/logs"): LOG})
        code, out, _ = run_main(piece, ["--job", "9", "--repo", "owner/repo"], fake)
        lines = records(out)[0]["lines"]
        self.assertEqual(lines, [{"line": 2, "text": "error[E0308]: mismatched types", "location": None,
                                  "context": []},
                                 {"line": 4, "text": "##[error]Process completed with exit code 101.",
                                  "location": None, "context": []}])

    def test_max_and_own_pattern(self):
        self.assertEqual(len(piece.error_lines(LOG, [re.compile("error")], 1)), 1)

    def test_keeps_the_location_and_code_lines_under_an_error(self):
        # rustc's shape: the error, its "-->" arrow, the code excerpt, a note; then unrelated lines.
        log = ("error[E0308]: mismatched types\n"
               "  --> crates/app/src/view.rs:12:18\n"
               "   |\n"
               "12 |     let size: u32 = name;\n"
               "   |               ---   ^^^^ expected `u32`, found `&str`\n"
               "   = note: expected type `u32`\n"
               "   Compiling other v0.1.0\n"
               "error: could not compile `app` (lib test) due to 1 previous error\n")
        found = piece.error_lines(log, re_list(), 5)
        self.assertEqual(found[0]["location"], "crates/app/src/view.rs:12:18")
        self.assertEqual(found[0]["context"][0], "  --> crates/app/src/view.rs:12:18")
        self.assertEqual(len(found[0]["context"]), 5)
        self.assertNotIn("Compiling", " ".join(found[0]["context"]))
        self.assertEqual(found[1]["text"], "error: could not compile `app` (lib test) due to 1 previous error")

    def test_context_is_trimmed(self):
        log = "error: x\n  --> a.rs:1:1\n" + "".join(f"{n} | {'y' * 300}\n" for n in range(20))
        context = piece.error_lines(log, re_list(), 1)[0]["context"]
        self.assertEqual(len(context), 6)
        self.assertTrue(all(len(line) <= 160 for line in context))

    def test_inline_and_python_locations(self):
        log = ("src/a.c:7:3: error: bad\n"
               "Traceback (most recent call last)\n"
               'ValueError: File "x.py", line 4\n')
        found = piece.error_lines(log, re_list(), 5)
        self.assertEqual([entry["location"] for entry in found], ["src/a.c:7:3", None, "x.py:4"])

    def test_text_format_prints_the_context(self):
        log = "error[E0599]: no method\n --> src/lib.rs:3:7\n  |\n"
        fake = FakeRun({("gh", "api", "--allow-escape-sequences", "repos/owner/repo/actions/jobs/9/logs"): log})
        _, out, _ = run_main(piece, ["--job", "9", "--repo", "owner/repo", "--format", "text"], fake)
        self.assertIn("      --> src/lib.rs:3:7", out)

    def test_whole_run_records_pass_through_without_a_log(self):
        fake = FakeRun({})
        code, out, _ = run_main(piece, ["--repo", "owner/repo"], fake, '{"job_id": null}\n')
        self.assertEqual((code, records(out), fake.calls), (0, [{"job_id": None, "lines": []}], []))


if __name__ == "__main__":
    unittest.main()
