"""Tests for tls-chain-check, on s_client text written by hand (fake certificate bodies, example.org
names); no network, no openssl."""
import datetime
import os
import shutil
import tempfile
import unittest

from helpers import TOOLBOX, load_piece, records, run_main

piece = load_piece("tls-chain-check")
FIXTURES = os.path.join(TOOLBOX, "tests", "fixtures", "tls-chain-check")
GOOD = os.path.join(FIXTURES, "tls-mail.example.org.txt")
NO_CHAIN = os.path.join(FIXTURES, "tls-smtp.example.org_25.txt")
LEGACY = os.path.join(FIXTURES, "tls-legacy.example.org.txt")
NOW = ["--now", "2026-12-31"]

# OpenSSL 3.2 and later: no spaces around "=" in names.
COMPACT = """CONNECTED(00000003)
---
Certificate chain
 0 s:CN=www.example.org
   i:C=US, O=Example Trust Services, CN=Example Intermediate R3
   a:PKEY: EC, (prime256v1); sigalg: sha256WithRSAEncryption
   v:NotBefore: Dec  1 08:00:00 2026 GMT; NotAfter: Mar  1 08:00:00 2027 GMT
-----BEGIN CERTIFICATE-----
MIIFAKE
-----END CERTIFICATE-----
 1 s:C=US, O=Example Trust Services, CN=Other Intermediate
   i:C=US, O=Example Trust Services, CN=Example Root CA X1
   a:PKEY: RSA, 2048 (bit); sigalg: sha256WithRSAEncryption
   v:NotBefore: Sep  4 00:00:00 2025 GMT; NotAfter: Sep 15 16:00:00 2030 GMT
-----BEGIN CERTIFICATE-----
MIIFAKE
-----END CERTIFICATE-----
---
Verify return code: 0 (ok)
"""


class Parsing(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(piece.parse_date("Mar  1 08:00:00 2027 GMT"),
                         datetime.datetime(2027, 3, 1, 8, 0, 0, tzinfo=datetime.timezone.utc))
        self.assertIsNone(piece.parse_date("2027-03-01"))

    def test_names_in_both_spellings(self):
        self.assertEqual(piece.name_fields("C = US, O = Example Trust, CN = Example CA"),
                         {"C": "US", "O": "Example Trust", "CN": "Example CA"})
        self.assertEqual(piece.name_fields("/C=US/CN=mail.example.org"), {"C": "US", "CN": "mail.example.org"})
        self.assertEqual(piece.norm_subject("CN = a, O = b"), piece.norm_subject("CN=a,O=b"))

    def test_wildcards_cover_one_label(self):
        self.assertTrue(piece.covers("*.example.org", "mail.example.org"))
        self.assertTrue(piece.covers("Mail.Example.org.", "mail.example.org"))
        self.assertFalse(piece.covers("*.example.org", "example.org"))
        self.assertFalse(piece.covers("*.example.org", "a.b.example.org"))
        self.assertFalse(piece.covers("*.org", "example.org"))

    def test_the_san_wins_over_the_cn(self):
        self.assertEqual(piece.name_matches("www.example.org", ["DNS:example.org"], "www.example.org"), (False, "SAN"))
        self.assertEqual(piece.name_matches("192.0.2.10", ["IP Address:192.0.2.10"], None), (True, "SAN"))
        self.assertEqual(piece.name_matches("www.example.org", None, "www.example.org"), (True, "CN"))
        self.assertEqual(piece.name_matches("www.example.org", None, None), (None, "nothing"))

    def test_file_names(self):
        self.assertEqual(piece.name_from_file("/x/tls-mail.example.org_25.txt"), "mail.example.org")
        self.assertEqual(piece.name_from_file("web-2.example.org.txt"), "web-2.example.org")


class Checks(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, self.folder)

    def write(self, name, text):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_a_good_chain(self):
        code, out, err = run_main(piece, NOW + [GOOD])
        self.assertEqual(code, 0, out)
        self.assertEqual(records(out), [{
            "name": "mail.example.org", "file": "tls-mail.example.org.txt", "verify": 0, "chain_certs": 2,
            "name_match": True, "not_after": "2027-03-01T08:00:00Z", "days_left": 60, "verdict": "ok",
            "why": "verified, 2 certificates, name in the CN (no SAN in the input), 60 days left"}])
        self.assertIn("nothing found (1 certificate(s) checked, --min-days 14)", err)

    def test_the_missing_intermediate(self):
        code, out, _ = run_main(piece, NOW + [NO_CHAIN])
        self.assertEqual(code, 1)
        row = records(out)[0]
        self.assertEqual((row["name"], row["verify"], row["chain_certs"], row["verdict"]),
                         ("smtp.example.org", 21, 1, "fail"))
        self.assertIn("unable to verify the first certificate", row["why"])
        self.assertIn("no intermediate", row["why"])

    def test_old_openssl_with_x509_text_appended(self):
        code, out, _ = run_main(piece, NOW + [LEGACY])
        self.assertEqual(code, 1)
        row = records(out)[0]
        self.assertEqual((row["name_match"], row["not_after"], row["days_left"], row["verdict"]),
                         (True, "2027-01-08T12:00:00Z", 8, "fail"))
        self.assertIn("within --min-days 14", row["why"])
        _, out, _ = run_main(piece, NOW + ["--min-days", "7", LEGACY])
        self.assertEqual(records(out)[0]["verdict"], "ok")
        self.assertIn("name in the SAN", records(out)[0]["why"])
        _, out, _ = run_main(piece, NOW + ["--name", "example.org", LEGACY, "--min-days", "7"])
        self.assertEqual(records(out)[0]["name_match"], True)    # the SAN lists the bare name too
        _, out, _ = run_main(piece, NOW + ["--name", "a.b.example.org", LEGACY, "--min-days", "7"])
        self.assertEqual(records(out)[0]["name_match"], False)

    def test_no_dates_is_unknown_and_x509_fills_it(self):
        with open(LEGACY, encoding="utf-8") as handle:
            s_client = handle.read().split("DONE\n")[0] + "DONE\n"
        path = self.write("tls-legacy.example.org.txt", s_client)
        code, out, _ = run_main(piece, NOW + [path])
        self.assertEqual(code, 1)
        row = records(out)[0]
        self.assertEqual((row["verdict"], row["days_left"]), ("unknown", None))
        self.assertIn("not checked: no expiry date", row["why"])
        x509 = self.write("leaf.txt", "subject=CN = *.example.org\nnotAfter=Jun  1 00:00:00 2027 GMT\n"
                                      "X509v3 Subject Alternative Name: \n    DNS:*.example.org\n")
        code, out, _ = run_main(piece, NOW + ["--x509", x509, path])
        self.assertEqual((code, records(out)[0]["days_left"]), (0, 152))

    def test_a_wrong_intermediate_and_compact_names(self):
        path = self.write("tls-www.example.org.txt", COMPACT)
        code, out, _ = run_main(piece, NOW + [path])
        self.assertEqual(code, 1)
        row = records(out)[0]
        self.assertEqual((row["name_match"], row["chain_certs"]), (True, 2))
        self.assertIn("certificate 0's issuer is not certificate 1's subject", row["why"])

    def test_expired_mismatch_and_text(self):
        code, out, _ = run_main(piece, ["--now", "2027-04-01T00:00:00Z", "--name", "shop.example.org",
                                        "--format", "text", GOOD])
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("fail    shop.example.org  verify 0  chain 2  name no  ends 2027-03-01T08:00:00Z (-31d)  "))
        self.assertIn("is not covered by the certificate's CN (CN mail.example.org)", out)
        self.assertIn("expired 31 day(s) ago", out)

    def test_a_failed_connection(self):
        path = self.write("tls-down.example.org.txt", "connect: Connection refused\nconnect:errno=111\n")
        code, out, _ = run_main(piece, NOW + [path])
        self.assertEqual(code, 1)
        self.assertEqual(records(out)[0]["verdict"], "fail")
        self.assertIn("no handshake", records(out)[0]["why"])

    def test_standard_input_needs_a_name(self):
        with open(GOOD, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(run_main(piece, NOW, stdin_text=text)[0], 2)
        code, out, _ = run_main(piece, NOW + ["--name", "mail.example.org"], stdin_text=text)
        self.assertEqual((code, records(out)[0]["file"]), (0, None))

    def test_bad_command_lines_and_input(self):
        self.assertEqual(run_main(piece, ["--now", "tomorrow", GOOD])[0], 2)
        self.assertEqual(run_main(piece, ["--x509", GOOD, GOOD, LEGACY])[0], 2)
        self.assertEqual(run_main(piece, [os.path.join(self.folder, "missing.txt")])[0], 4)

    def test_help_works(self):
        code, out, _ = run_main(piece, ["--help"])
        self.assertEqual(code, 0)
        self.assertIn("Exit codes", out)


if __name__ == "__main__":
    unittest.main()
