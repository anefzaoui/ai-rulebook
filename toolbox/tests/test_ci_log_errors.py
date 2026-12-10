"""Tests for ci-log-errors. The job log is a fake text; no network."""
import os
import re
import unittest

from helpers import FakeRun, load_piece, records, run_main

piece = load_piece("ci-log-errors")
infra = load_piece("ci-is-infra")
NL = chr(10)
FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture(name):
    """A real CI job log excerpt (trimmed; colour codes and the checkout path removed)."""
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
        return handle.read()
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

    def test_a_plain_message_above_exit_code_1_is_kept(self):
        # A catalog check printed what differs and a hint, then exited 1: no known error shape.
        found = piece.error_lines(fixture("ci-log-plain-message-then-exit-1.txt"), re_list(), 20)
        self.assertEqual([entry["text"] for entry in found], ["##[error]Process completed with exit code 1."])
        before = found[0]["before"]
        self.assertEqual(len(before), 5)
        self.assertEqual(before[1], "i18n/po/ru.po: 9 entr(y/ies) differ from i18n/ru.tsv")
        self.assertTrue(before[-1].startswith("the PO files are made from the catalogs: run python"))
        # Nothing from the step's header (command, shell, env) or from the git noise above it.
        self.assertFalse([line for line in before if "git" in line or "env" in line or "Run " in line])

    def test_a_gate_job_keeps_the_last_lines_of_its_step_only(self):
        found = piece.error_lines(fixture("ci-log-gate-job-exit-1.txt"), re_list(), 20)
        self.assertEqual(found[0]["before"], ["flaky: skipped", "plan: success", "rust: skipped",
                                              "translations: failure", "windows-7: skipped", "windows-link: skipped"])

    def test_a_known_error_shape_gets_no_before_lines(self):
        self.assertNotIn("before", piece.error_lines(LOG, re_list(), 20)[1])

    def test_noise_and_markers_are_skipped_not_stopped_at(self):
        log = NL.join(["##[group]Run make check", "make check", "##[endgroup]", "checking 3 files",
                       "##[group]details", "file b: stale", "##[endgroup]", "2026-01-01T10:00:00.0000000Z",
                       "[command]/usr/bin/git config --local x", "", "##[error]Process completed with exit code 2."])
        self.assertEqual(piece.error_lines(log, re_list(), 5)[0]["before"], ["checking 3 files", "file b: stale"])

    def test_text_and_triage_show_the_lines_above(self):
        log = fixture("ci-log-plain-message-then-exit-1.txt")
        fake = FakeRun({("gh", "api", "--allow-escape-sequences", "repos/owner/repo/actions/jobs/9/logs"): log})
        _, out, _ = run_main(piece, ["--job", "9", "--repo", "owner/repo", "--format", "text"], fake)
        self.assertIn("  (above) i18n/po/ru.po: 9 entr(y/ies) differ from i18n/ru.tsv" + NL
                      + "  (above) i18n/po/sv.po", out)
        _, records_out, _ = run_main(piece, ["--job", "9", "--repo", "owner/repo"], fake)
        code, judged, _ = run_main(infra, ["--format", "text"], None, records_out)
        self.assertEqual(code, 1)
        self.assertIn("    (above) i18n/po/vi.po: 9 entr(y/ies) differ from i18n/vi.tsv", judged)

    def test_an_infrastructure_cause_above_a_generic_exit_is_seen(self):
        log = NL.join(["##[group]Run fetch", "##[endgroup]", "curl: (56) Connection reset by peer",
                       "##[error]Process completed with exit code 56."])
        lines = piece.error_lines(log, re_list(), 5)
        self.assertEqual(infra.classify({"job_id": 1, "lines": lines}, infra.INFRA_SHAPES)["reason"], "download cut off")


if __name__ == "__main__":
    unittest.main()
