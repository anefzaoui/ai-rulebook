"""Tests for access-log-hotspots, on the made-up logs in fixtures/access-log-hotspots/ (a combined log
of one site with a scanner in it, and a vhost_combined log of two sites). No network, no server."""
import gzip
import os
import shutil
import tempfile
import unittest

from helpers import load_piece, records, run_main

hotspots = load_piece("access-log-hotspots")
FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "access-log-hotspots")
SITE_A = os.path.join(FIXTURES, "site-a_access_log")
VHOSTS = os.path.join(FIXTURES, "other_vhosts_access.log")
SCANNER, VISITOR, DOWNLOADER = "203.0.113.7", "198.51.100.23", "192.0.2.10"


def run(*argv, stdin_text=""):
    return run_main(hotspots, list(argv), stdin_text=stdin_text)


def by_kind(found, kind):
    return {record["key"]: record for record in found if record["kind"] == kind}


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class Combined(unittest.TestCase):
    def test_addresses_ranked_with_peak_and_404_share(self):
        code, out, err = run(SITE_A)
        self.assertEqual(code, 0, err)
        found = records(out)
        addresses = [r for r in found if r["kind"] == "address"]
        self.assertEqual([r["key"] for r in addresses], [SCANNER, VISITOR, DOWNLOADER])
        self.assertEqual(addresses[0], {"kind": "address", "key": SCANNER, "requests": 11, "per_minute_peak": 10,
                                        "status_404_share": 0.909, "bytes": 497420})
        statuses = by_kind(found, "status")
        self.assertEqual(statuses["404"]["requests"], 11)
        self.assertEqual(statuses["404"]["share"], round(11 / 17, 3))
        self.assertNotIn("status_404_share", statuses["404"])
        self.assertEqual(by_kind(found, "vhost"), {})   # a combined log names no site
        self.assertIn("17 request(s) from 2026-12-30 10:00:05 +0000 to 2026-12-30 10:09:40 +0000", err)
        self.assertIn("1 line(s) not in combined format skipped", err)

    def test_never_prints_the_line_the_user_agent_or_the_query(self):
        code, out, _ = run(SITE_A, "--path", "^/files/")
        self.assertEqual(code, 0)
        for private in ("scanner/1.0", "Mozilla", "https://example.org/", "one-time-link", "?t="):
            self.assertNotIn(private, out)
        matches = [r for r in records(out) if r["kind"] == "match"]
        self.assertEqual(matches, [
            {"kind": "match", "path": "/files/report.pdf", "status": 200, "bytes": 52430,
             "ts": "2026-12-30T10:02:11+00:00"},
            {"kind": "match", "path": "/files/report.pdf", "status": 206, "bytes": 16384,
             "ts": "2026-12-30T10:02:40+00:00"}])

    def test_keep_query_keeps_it_on_request(self):
        _, out, _ = run(SITE_A, "--path", "report", "--keep-query")
        paths = [r["path"] for r in records(out) if r["kind"] == "match"]
        self.assertEqual(paths, ["/files/report.pdf?t=one-time-link-1234"] * 2)
        _, out, _ = run(SITE_A, "--path", "one-time")   # without it the query is not even matched
        self.assertEqual([r for r in records(out) if r["kind"] == "match"], [])

    def test_top_and_text(self):
        code, out, _ = run(SITE_A, "--top", "1", "--format", "text", "--path", "report")
        self.assertEqual(code, 0)
        self.assertIn("addresses (top 1 of 3, by requests)", out)
        self.assertIn(SCANNER, out)
        self.assertNotIn(VISITOR, out.split("statuses")[0])
        self.assertIn("matches (2; bytes as logged)", out)
        self.assertIn("91%", out)

    def test_standard_input(self):
        code, out, _ = run(stdin_text=read(SITE_A))
        self.assertEqual(code, 0)
        self.assertEqual(records(out), records(run(SITE_A)[1]))


class VhostCombined(unittest.TestCase):
    def test_sites_without_port_ipv6_and_quoted_user(self):
        code, out, err = run(VHOSTS)
        self.assertEqual(code, 0, err)
        found = records(out)
        self.assertEqual(set(by_kind(found, "vhost")), {"example.org", "shop.example.org"})
        self.assertEqual(by_kind(found, "vhost")["shop.example.org"]["requests"], 4)
        self.assertEqual(by_kind(found, "address")["2001:db8::5"]["requests"], 2)
        self.assertNotIn("user-1", out)
        self.assertNotIn("session", out)
        self.assertNotIn("skipped", err)

    def test_vhost_from_filename(self):
        code, out, _ = run("--vhost-from-filename", SITE_A, VHOSTS)
        self.assertEqual(code, 0)
        # A vhost_combined line keeps its own site; the file name names the lines that have none.
        self.assertEqual(set(by_kind(records(out), "vhost")), {"site-a", "example.org", "shop.example.org"})
        for name, site in (("site-a_access_log", "site-a"), ("site-a_access_log.1", "site-a"),
                           ("site-a-access.log.2.gz", "site-a"), ("site-b.access.log", "site-b"),
                           ("site-b_access_log-20261230", "site-b"), ("site-c.log", "site-c"),
                           ("/var/log/apache2/site-d_access_log.3.gz", "site-d"), ("access.log", "access.log")):
            with self.subTest(name=name):
                self.assertEqual(hotspots.site_of(name), site)

    def test_vhost_from_filename_needs_files(self):
        code, _, err = run("--vhost-from-filename", stdin_text=read(SITE_A))
        self.assertEqual(code, 2)
        self.assertIn("needs the log files", err)


class Gzip(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, self.folder)

    def test_gzip_files_by_their_first_bytes(self):
        plain = records(run(SITE_A)[1])
        for name in ("site-a_access_log.2.gz", "rotated-without-suffix"):
            path = os.path.join(self.folder, name)
            with gzip.open(path, "wt", encoding="utf-8") as handle:
                handle.write(read(SITE_A))
            with self.subTest(name=name):
                code, out, _ = run(path)
                self.assertEqual((code, records(out)), (0, plain))

    def test_truncated_gzip_is_bad_input(self):
        path = os.path.join(self.folder, "broken.gz")
        with gzip.open(path, "wt", encoding="utf-8") as handle:
            handle.write(read(SITE_A) * 50)
        with open(path, "rb") as handle:
            data = handle.read()
        with open(path, "wb") as handle:
            handle.write(data[:len(data) // 2])
        code, _, err = run(path)
        self.assertEqual(code, 4)
        self.assertIn("cannot read", err)


class Since(unittest.TestCase):
    def requests(self, since, path=SITE_A):
        code, out, err = run(path, "--since", since)
        self.assertEqual(code, 0, err)
        return sum(r["requests"] for r in records(out) if r["kind"] == "status")

    def test_forms_of_since(self):
        self.assertEqual(self.requests("30/Dec/2026:10:02:00 +0000"), 5)
        self.assertEqual(self.requests("2026-12-30T10:02:00+00:00"), 5)
        self.assertEqual(self.requests("2026-12-30T11:02:00+01:00"), 5)   # the same moment
        self.assertEqual(self.requests("2026-12-30T10:02"), 5)            # the log's own wall clock
        self.assertEqual(self.requests("2026-12-30T10:02:00Z"), 5)
        self.assertEqual(self.requests("10000w"), 17)                    # a duration back from now
        self.assertEqual(self.requests("2027-01-01T00:00+00:00"), 0)

    def test_before_since_is_counted_apart(self):
        _, _, err = run(SITE_A, "--since", "30/Dec/2026:10:02:00 +0000")
        self.assertIn("5 request(s) from 2026-12-30 10:02:01 +0000", err)
        self.assertIn("12 before --since", err)

    def test_bad_since_is_a_usage_error(self):
        code, _, err = run(SITE_A, "--since", "yesterday")
        self.assertEqual(code, 2)
        self.assertIn("is not a time", err)

    def test_a_bare_number_needs_a_unit(self):
        # 2026 reads as a year, but was 2026 seconds ago: refused, with the forms that are meant.
        for text in ("2026", "90", "20261230"):
            with self.subTest(text=text):
                code, out, err = run(SITE_A, "--since", text)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("give a duration a unit", err)
        self.assertEqual(self.requests("10000w"), 17)                    # with a unit it is a duration


class Errors(unittest.TestCase):
    def test_bad_input_and_usage(self):
        folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, folder)
        garbage = os.path.join(folder, "error.log")
        with open(garbage, "w", encoding="utf-8") as handle:
            handle.write("[Wed Dec 30 10:00:00 2026] [error] not an access log\n")
        for argv, stdin_text, code, message in (
                ([garbage], "", 4, "is an access-log line"),
                ([os.path.join(folder, "missing")], "", 4, "cannot read"),
                ([], "", 4, "no access-log lines"),
                ([SITE_A, "--path", "("], "", 2, "--path"),
                ([SITE_A, "--top", "0"], "", 2, "at least 1")):
            with self.subTest(argv=argv):
                got, _, err = run(*argv, stdin_text=stdin_text)
                self.assertEqual(got, code, err)
                self.assertIn(message, err)

    def test_help_is_the_docstring(self):
        code, out, _ = run("--help")
        self.assertEqual(code, 0)
        self.assertIn("Exit codes: 0 done", out)


if __name__ == "__main__":
    unittest.main()
