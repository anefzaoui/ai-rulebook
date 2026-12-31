"""Tests for dns-expect. Names are example.org/.com/.net, addresses documentation ranges; no network."""
import os
import shutil
import tempfile
import unittest

from helpers import TOOLBOX, load_piece, records, run_main

piece = load_piece("dns-expect")
FIXTURES = os.path.join(TOOLBOX, "tests", "fixtures", "dns-expect")
DIG = os.path.join(FIXTURES, "dns.txt")
EXPECT = os.path.join(FIXTURES, "dns.expect")
LOCAL = os.path.join(FIXTURES, "local-mail.txt")


def verdicts(out):
    return [(r["verdict"], r["name"], r["type"]) for r in records(out)]


class Reading(unittest.TestCase):
    def test_answer_lines_with_tabs_and_without_ttl_or_class(self):
        text = ("example.org.\t300\tIN\tA\t192.0.2.10\n"
                "WWW.Example.ORG. CNAME example.org.\n"
                "example.org. 60 MX 10 Mail.Example.org.\n"
                "v6.example.org. 300 IN AAAA 2001:DB8:0::0:1\n"
                ";; Query time: 3 msec\n"
                "; <<>> DiG 9.18 <<>> example.org\n")
        answers, asked = piece.read_answers(text, "t")
        self.assertEqual(answers[("example.org", "A")], ["192.0.2.10"])
        self.assertEqual(answers[("www.example.org", "CNAME")], ["example.org"])
        self.assertEqual(answers[("example.org", "MX")], ["10 mail.example.org"])
        self.assertEqual(answers[("v6.example.org", "AAAA")], ["2001:db8::1"])
        self.assertEqual(asked, set())

    def test_txt_strings_are_joined_and_questions_read(self):
        answers, asked = piece.read_answers(
            ';_dmarc.example.org.   IN  TXT\n_dmarc.example.org. 300 IN TXT "v=DMARC1; " "p=reject"\n', "t")
        self.assertEqual(answers[("_dmarc.example.org", "TXT")], ["v=DMARC1; p=reject"])
        self.assertEqual(asked, {("_dmarc.example.org", "TXT")})
        self.assertEqual(piece.txt_value(r'"say \"hi\""'), 'say "hi"')

    def test_bad_lines_stop_it(self):
        for text in ("this is not dig\n", "example.org. 300 IN A not-an-address\n",
                     "example.org. 300 IN AAAA 192.0.2.1\n", 'example.org. 300 IN TXT "open\n'):
            with self.subTest(text=text), self.assertRaises(piece.common.ToolError):
                piece.read_answers(text, "t")

    def test_bad_expectations_stop_it(self):
        for text in ("example.org A\n", "example.org SOA x\n", "example.org MX 10 a b\n"):
            with self.subTest(text=text), self.assertRaises(piece.common.ToolError):
                piece.read_expectations(text, "e")

    def test_a_note_after_the_value(self):
        text = ('example.org NS * # must have NS records\n'
                'old.example.org A !\t# must have no A record\n'
                'example.org MX 10 mail.example.org   # host name and priority\n'
                'example.org TXT "v=spf1 # not a note" # a note\n'
                'a.example.org TXT "say \\"hi\\" # still inside"\n'
                'b.example.org TXT v=x#y\n'
                'c.example.org TXT v=x # cut here\n')
        values = [item["value"] for item in piece.read_expectations(text, "e")]
        self.assertEqual(values, ["*", "!", "10 mail.example.org", "v=spf1 # not a note",
                                  'say "hi" # still inside', "v=x#y", "v=x"])

    def test_the_documented_expectation_lines_read_as_meant(self):
        doc = os.path.join(TOOLBOX, "docs", "dns-expect.md")
        with open(doc, encoding="utf-8") as handle:
            block = handle.read().split("# NAME              TYPE   VALUE\n", 1)[1].split("```", 1)[0]
        docstring = piece.__doc__.split("outside quotes):\n", 1)[1].split("  TYPE is", 1)[0]
        for source, text in (("doc", block), ("docstring", docstring)):
            with self.subTest(source=source):
                items = piece.read_expectations(text, source)
                by_line = {(item["name"], item["type"], item["value"]) for item in items}
                self.assertIn(("example.org", "NS", "*"), by_line)
                self.assertIn(("old.example.org", "A", "!"), by_line)
                self.assertIn(("example.org", "MX", "10 mail.example.org"), by_line)
                self.assertTrue(all("#" not in item["value"] for item in items), items)


class Checks(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, self.folder)

    def write(self, name, text):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_the_fixture(self):
        code, out, err = run_main(piece, ["--expect", EXPECT, "--local-mail", LOCAL,
                                          "--local-mx-names", "mail.example.org", DIG])
        self.assertEqual(code, 1, err)
        self.assertEqual(verdicts(out), [
            ("ok", "example.org", "NS"), ("ok", "example.org", "A"), ("ok", "www.example.org", "CNAME"),
            ("ok", "www.example.org", "A"), ("differs", "shop.example.org", "A"), ("ok", "blog.example.org", "A"),
            ("unexpected", "blog.example.org", "A"), ("ok", "old.example.org", "A"),
            ("missing", "api.example.org", "AAAA"), ("not-asked", "ftp.example.org", "A"),
            ("ok", "example.org", "MX"), ("ok", "example.org", "TXT"), ("ok", "_dmarc.example.org", "TXT"),
            ("mail-mismatch", "example.com", "MX"), ("mail-mismatch", "example.net", "MX")])
        rows = records(out)
        self.assertEqual(set(rows[0]), {"name", "type", "expected", "seen", "verdict", "why"})
        self.assertEqual(rows[3]["seen"], ["192.0.2.10"])
        self.assertIn("through CNAME example.org", rows[3]["why"])
        self.assertEqual(rows[4]["seen"], ["198.51.100.7"])
        self.assertEqual(rows[6]["seen"], ["198.51.100.7"])
        self.assertIn("points elsewhere", rows[13]["why"])
        self.assertIn("does not deliver mail for it", rows[14]["why"])
        self.assertIn("6 problem(s) (12 expectation(s), 14 answer record(s) read)", err)

    def test_text_format_and_stdin(self):
        with open(DIG, encoding="utf-8") as handle:
            dig = handle.read()
        code, out, _ = run_main(piece, ["--expect", EXPECT, "--format", "text"], stdin_text=dig)
        self.assertEqual(code, 1)
        line = [l for l in out.splitlines() if l.startswith("differs")][0]
        self.assertTrue(line.startswith("differs       shop.example.org A  expected 192.0.2.10  seen 198.51.100.7  "))

    def test_mx_priority_counts_only_when_given(self):
        dig = self.write("d.txt", "example.org. 300 IN MX 20 mail.example.org.\n")
        for value, verdict in (("mail.example.org", "ok"), ("20 mail.example.org", "ok"),
                               ("10 mail.example.org", "differs"), ("mx.example.net", "differs")):
            with self.subTest(value=value):
                expect = self.write("e.txt", f"example.org MX {value}\n")
                _, out, _ = run_main(piece, ["--expect", expect, dig])
                self.assertEqual(records(out)[0]["verdict"], verdict)

    def test_extra_txt_records_are_normal(self):
        dig = self.write("d.txt", 'example.org. 300 IN TXT "v=spf1 mx -all"\nexample.org. 300 IN TXT "other"\n')
        expect = self.write("e.txt", 'example.org TXT "v=spf1 mx -all"\n')
        code, out, _ = run_main(piece, ["--expect", expect, dig])
        self.assertEqual((code, verdicts(out)), (0, [("ok", "example.org", "TXT")]))

    def test_must_not_exist_and_must_exist(self):
        dig = self.write("d.txt", "old.example.org. 300 IN A 198.51.100.7\n")
        expect = self.write("e.txt", "old.example.org A !\nnew.example.org A *\n")
        code, out, _ = run_main(piece, ["--expect", expect, dig])
        self.assertEqual(code, 1)
        self.assertEqual(verdicts(out), [("unexpected", "old.example.org", "A"), ("missing", "new.example.org", "A")])

    def test_notes_do_not_change_the_verdict(self):
        dig = self.write("d.txt", "example.org. 300 IN NS ns1.example.net.\n")
        expect = self.write("e.txt", "example.org NS * # must have NS records\n"
                                     "old.example.org A ! # must have no A record\n")
        code, out, err = run_main(piece, ["--expect", expect, dig])
        self.assertEqual((code, verdicts(out)), (0, [("ok", "example.org", "NS"), ("ok", "old.example.org", "A")]), err)

    def test_several_files_and_all_clean(self):
        one = self.write("one.txt", "example.org. 300 IN A 192.0.2.10\n")
        two = self.write("two.txt", "example.org. 300 IN A 192.0.2.11\n")
        expect = self.write("e.txt", "example.org A 192.0.2.10\nexample.org A 192.0.2.11\n")
        code, out, err = run_main(piece, ["--expect", expect, one, two])
        self.assertEqual(code, 0, out)
        self.assertIn("nothing found (2 expectation(s), 2 answer record(s) read)", err)

    def test_a_local_domain_without_mx(self):
        dig = self.write("d.txt", "example.org. 300 IN A 192.0.2.10\n")
        local = self.write("l.txt", "example.org\n")
        expect = self.write("e.txt", "example.org A 192.0.2.10\n")
        code, out, _ = run_main(piece, ["--expect", expect, "--local-mail", local, "--local-mx-names",
                                        "mail.example.org, mx2.example.org", dig])
        self.assertEqual(code, 1)
        self.assertEqual(records(out)[1]["verdict"], "mail-mismatch")
        self.assertEqual(records(out)[1]["expected"], "mail.example.org, mx2.example.org")

    def test_bad_command_lines_and_input(self):
        expect = self.write("e.txt", "example.org A 192.0.2.10\n")
        local = self.write("l.txt", "example.org\n")
        self.assertEqual(run_main(piece, ["--expect", expect, "--local-mail", local])[0], 2)
        self.assertEqual(run_main(piece, [])[0], 2)
        self.assertEqual(run_main(piece, ["--expect", os.path.join(self.folder, "none")])[0], 4)
        self.assertEqual(run_main(piece, ["--expect", expect], stdin_text="garbage line\n")[0], 4)

    def test_help_works(self):
        code, out, _ = run_main(piece, ["--help"])
        self.assertEqual(code, 0)
        self.assertIn("Exit codes", out)


if __name__ == "__main__":
    unittest.main()
