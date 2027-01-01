"""Tests for field-parity. The pages come from fixtures/field-parity/ (a made-up workshop's "about"
page in English, French and Arabic) or are written to a temporary folder. No network."""
import json
import os
import shutil
import tempfile
import unittest

from helpers import load_piece, records, run_main

parity = load_piece("field-parity")
FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "field-parity")
EN, FR, AR = (os.path.join(FIXTURES, f"about.{lang}.html") for lang in ("en", "fr", "ar"))
FIELDS = os.path.join(FIXTURES, "fields.json")
EM_DASH = "\u2014"


class FieldParity(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, self.folder)

    def write(self, name, text):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text if isinstance(text, str) else json.dumps(text))
        return path

    def check(self, *argv):
        code, out, err = run_main(parity, list(argv))
        return code, records(out) if "--format" not in argv else out, err

    def differences(self, found):
        return [(os.path.basename(r["file"]), r["field"], r["verdict"], r["base"], r["seen"])
                for r in found if r["verdict"] != "ok"]


class Fixtures(FieldParity):
    def test_the_three_pages(self):
        code, found, _ = self.check(EN, FR, AR, "--config", FIELDS, "--banned", EM_DASH)
        self.assertEqual(code, 1)
        self.assertEqual(self.differences(found), [
            ("about.fr.html", "images", "order", "/media/workshop-front.webp", "/media/bench.jpg"),
            ("about.fr.html", "banned", "extra", None, "U+2014 EM DASH"),
            ("about.ar.html", "slugs", "missing", "/team/", None),
            ("about.ar.html", "dates", "missing", "2026-11-02", None),
            ("about.ar.html", "dates", "extra", None, "2026-12-02"),
        ])
        by_key = {(os.path.basename(r["file"]), r["field"], r["verdict"]): r for r in found}
        self.assertEqual(by_key[("about.ar.html", "slugs", "missing")]["base_at"], "6:66")
        self.assertEqual(by_key[("about.ar.html", "dates", "extra")]["seen_at"], "3:36")
        self.assertEqual(by_key[("about.fr.html", "banned", "extra")]["seen_at"], "5:30")
        # Every field of every translation has its record, "ok" ones with the counts on both sides.
        ok = by_key[("about.fr.html", "slugs", "ok")]
        self.assertEqual((ok["base"], ok["seen"]), (3, 3))
        self.assertEqual(by_key[("about.en.html", "banned", "ok")]["seen"], 0)

    def test_a_file_against_itself_is_equal(self):
        code, found, _ = self.check(EN, EN, "--config", FIELDS, "--banned", EM_DASH)
        self.assertEqual(code, 0)
        self.assertEqual({r["verdict"] for r in found}, {"ok"})
        self.assertEqual(len(found), 1 + 5 + 1)    # the base's banned check, five fields, the copy's banned check

    def test_text_lists_the_differences_then_a_summary(self):
        code, out, _ = self.check(EN, FR, AR, "--config", FIELDS, "--banned", EM_DASH, "--format", "text")
        lines = out.splitlines()
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith("order    "), lines[0])
        self.assertIn("seen /media/bench.jpg (4:13)", lines[0])
        self.assertEqual(lines[-1], "5 difference(s) in 2 of 3 file(s); 9 of 13 check(s) ok")
        self.assertNotIn(EM_DASH, out)    # the character is named, never printed

    def test_text_when_all_equal(self):
        code, out, _ = self.check(EN, EN, "--config", FIELDS, "--format", "text")
        self.assertEqual((code, out), (0, "all 5 check(s) ok in 2 file(s)\n"))


class Fields(FieldParity):
    def test_values_counted_with_their_repeats(self):
        config = self.write("c.json", {"slugs": r"href=\"([^\"]+)\""})
        base = self.write("en.md", '<a href="/a/">a</a> <a href="/b/">b</a> <a href="/a/">a</a>\n')
        once = self.write("fr.md", '<a href="/a/">a</a> <a href="/b/">b</a>\n')
        code, found, _ = self.check(base, once, "--config", config)
        self.assertEqual(code, 1)
        self.assertEqual([(r["verdict"], r["base"], r["base_at"]) for r in found], [("missing", "/a/", "1:50")])

    def test_order_reports_the_first_place_the_files_part(self):
        config = self.write("c.json", {"codes": r"\[[a-z_]+[^\]]*\]"})
        base = self.write("en.md", "[intro]\n[gallery ids=\"1\"]\n[cta]\n[footer]\n")
        moved = self.write("ar.md", "[intro]\n[cta]\n[gallery ids=\"1\"]\n[footer]\n")
        code, found, _ = self.check(base, moved, "--config", config)
        self.assertEqual(code, 1)
        self.assertEqual(found, [{"file": moved, "field": "codes", "verdict": "order", "base": '[gallery ids="1"]',
                                  "seen": "[cta]", "base_at": "2:1", "seen_at": "2:1"}])

    def test_without_a_group_the_whole_match_counts(self):
        config = self.write("c.json", {"dates": r"\d{4}-\d{2}-\d{2}"})
        base = self.write("en.json", '{"published": "2026-01-05", "updated": "2026-02-01"}')
        same = self.write("fr.json", '{"published": "2026-01-05", "updated": "2026-02-01", "title": "Atelier"}')
        code, found, _ = self.check(base, same, "--config", config)
        self.assertEqual((code, found[0]["verdict"], found[0]["base"]), (0, "ok", 2))

    def test_php_arrays(self):
        config = self.write("c.json", {"keys": r"'([a-z_.]+)'\s*=>"})
        base = self.write("en.php", "<?php return [\n  'nav.home' => 'Home',\n  'nav.about' => 'About',\n];\n")
        fr = self.write("fr.php", "<?php return [\n  'nav.home' => 'Accueil',\n];\n")
        code, found, _ = self.check(base, fr, "--config", config, "--same-count-of", "=>")
        self.assertEqual(code, 1)
        self.assertEqual([(r["field"], r["verdict"], r["base"], r["seen"]) for r in found],
                         [("keys", "missing", "nav.about", None), ("count of =>", "missing", 2, 1)])

    def test_same_count_of(self):
        base = self.write("en.html", "<h2>A</h2><p>x</p><p>y</p>")
        more = self.write("fr.html", "<h2>A</h2><p>x</p><p>y</p><p>z</p>")
        code, found, _ = self.check(base, more, "--same-count-of", "<p>", "--same-count-of", "<h2>")
        self.assertEqual(code, 1)
        self.assertEqual([(r["field"], r["verdict"], r["base"], r["seen"]) for r in found],
                         [("count of <p>", "extra", 2, 3), ("count of <h2>", "ok", 1, 1)])

    def test_banned_characters_are_found_in_the_base_too(self):
        base = self.write("en.md", f"One {EM_DASH} two\n")
        fr = self.write("fr.md", f"Un {EM_DASH} deux {EM_DASH} trois\u2013\n")
        code, found, _ = self.check(base, fr, "--banned", EM_DASH + "\u2013")
        self.assertEqual(code, 1)
        self.assertEqual([(os.path.basename(r["file"]), r["seen"], r["seen_at"]) for r in found],
                         [("en.md", "U+2014 EM DASH", "1:5"), ("fr.md", "U+2014 EM DASH", "1:4"),
                          ("fr.md", "U+2014 EM DASH", "1:11"), ("fr.md", "U+2013 EN DASH", "1:18")])

    def test_a_byte_order_mark_is_not_text(self):
        config = self.write("c.json", {"slugs": r"href=\"([^\"]+)\""})
        base = self.write("en.html", '<a href="/a/">a</a>\n')
        with_bom = self.write("fr.html", '\ufeff<a href="/a/">a</a>\n')
        code, found, _ = self.check(base, with_bom, "--config", config)
        self.assertEqual((code, found[0]["verdict"]), (0, "ok"))


class Errors(FieldParity):
    def test_usage(self):
        base = self.write("en.md", "x")
        for argv in ([base, base],                                  # nothing to compare
                     [base],                                        # no translation
                     [base, base, "--same-count-of", "("]):         # a bad regex on the command line
            with self.subTest(argv=argv):
                code, _, _ = self.check(*argv)
                self.assertEqual(code, 2)

    def test_bad_input(self):
        base = self.write("en.md", "x")
        latin1 = os.path.join(self.folder, "fr.md")
        with open(latin1, "wb") as handle:
            handle.write("café".encode("latin-1"))
        cases = {"not JSON": self.write("a.json", "{"), "a list": self.write("b.json", ["x"]),
                 "a bad regex": self.write("c.json", {"slugs": "("}), "an empty object": self.write("d.json", {})}
        for why, config in cases.items():
            with self.subTest(config=why):
                code, _, err = self.check(base, base, "--config", config)
                self.assertEqual(code, 4)
                self.assertIn("error:", err)
        code, _, err = self.check(base, latin1, "--banned", EM_DASH)
        self.assertEqual(code, 4)
        self.assertIn("is not UTF-8", err)
        code, _, err = self.check(base, os.path.join(self.folder, "missing.md"), "--banned", EM_DASH)
        self.assertEqual(code, 4)


if __name__ == "__main__":
    unittest.main()
