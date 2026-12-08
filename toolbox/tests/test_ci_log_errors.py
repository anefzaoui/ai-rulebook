"""Tests for ci-log-errors. The job log is a fake text; no network."""
import unittest

from helpers import FakeRun, load_piece, records, run_main

piece = load_piece("ci-log-errors")
LOG = ("2026-01-01T10:00:00.0000000Z Compiling app\n"
       "2026-01-01T10:00:01.0000000Z \x1b[31merror[E0308]: mismatched types\x1b[0m\n"
       "2026-01-01T10:00:02.0000000Z all good here\n"
       "2026-01-01T10:00:03.0000000Z ##[error]Process completed with exit code 101.\n")


class CiLogErrors(unittest.TestCase):
    def test_keeps_error_lines_cleaned(self):
        fake = FakeRun({("gh", "api", "--allow-escape-sequences", "repos/owner/repo/actions/jobs/9/logs"): LOG})
        code, out, _ = run_main(piece, ["--job", "9", "--repo", "owner/repo"], fake)
        lines = records(out)[0]["lines"]
        self.assertEqual(lines, [{"line": 2, "text": "error[E0308]: mismatched types"},
                                 {"line": 4, "text": "##[error]Process completed with exit code 101."}])

    def test_max_and_own_pattern(self):
        self.assertEqual(len(piece.error_lines(LOG, [piece.re.compile("error")], 1)), 1)

    def test_whole_run_records_pass_through_without_a_log(self):
        fake = FakeRun({})
        code, out, _ = run_main(piece, ["--repo", "owner/repo"], fake, '{"job_id": null}\n')
        self.assertEqual((code, records(out), fake.calls), (0, [{"job_id": None, "lines": []}], []))


if __name__ == "__main__":
    unittest.main()
