"""Tests for catalog-diff, against temporary local git repositories (no network): the three catalog
formats, new untranslated texts per language, and protected rows read from the base branch."""
import json
import os
import unittest

from helpers import GitRepos, load_piece, records, run_main

piece = load_piece("catalog-diff")

PO_BEFORE = ('msgid ""\nmsgstr "Language: fr\\n"\n\n'
             'msgid "Open"\nmsgstr "Ouvrir"\n\n'
             'msgctxt "menu"\nmsgid "Save"\nmsgstr "Enregistrer"\n')
CONFIG = {"catalogs": [{"paths": ["locales/*.json"], "format": "json"},
                       {"paths": ["po/*.po"], "format": "po"},
                       {"paths": ["tsv/*/strings.tsv"], "format": "tsv", "language": "^tsv/([^/]+)/"}],
          "source_language": "en",
          "protected": {"path": "i18n/reviewed.tsv", "format": "language-key"}}


class CatalogDiff(unittest.TestCase):
    def setUp(self):
        self.repos = GitRepos()
        for folder in ("locales", "po", "tsv/de", "i18n"):
            os.makedirs(os.path.join(self.repos.checkout, folder), exist_ok=True)
        self.repos.commit({
            "locales/en.json": json.dumps({"menu": {"open": "Open", "save": "Save"}}),
            "locales/de.json": json.dumps({"menu": {"open": "Öffnen", "save": "Speichern"}}),
            "po/fr.po": PO_BEFORE,
            "tsv/de/strings.tsv": "# key\ttext\nhello\tHallo\nbye\t\n",
            "i18n/reviewed.tsv": "# reviewed rows\nde\tmenu.save\n*\tmenu|Save\n",
        }, "base")
        self.config = os.path.join(self.repos.root, "i18n.json")
        with open(self.config, "w", encoding="utf-8") as handle:
            json.dump(CONFIG, handle)

    def tearDown(self):
        self.repos.cleanup()

    def write(self, path, text):
        with open(os.path.join(self.repos.checkout, path), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    def diff(self, *argv):
        code, out, _ = run_main(piece, ["--worktree", self.repos.checkout, "--config", self.config,
                                        "--base", "main"] + list(argv))
        return code, {r["catalog"]: r for r in records(out)} if not argv else out

    def test_unchanged_catalogs_report_their_untranslated_counts_only(self):
        code, found = self.diff()
        self.assertEqual(code, 0)
        self.assertEqual(sorted(found), ["locales/de.json", "po/fr.po", "tsv/de/strings.tsv"])  # en is the source
        self.assertEqual(found["tsv/de/strings.tsv"]["untranslated"], 1)
        self.assertEqual(found["tsv/de/strings.tsv"]["language"], "de")
        self.assertEqual(found["tsv/de/strings.tsv"]["new_untranslated"], [])

    def test_new_and_emptied_texts_are_new_untranslated(self):
        self.write("locales/de.json", json.dumps({"menu": {"open": "", "save": "Speichern", "export": ""}}))
        self.write("po/fr.po", PO_BEFORE + '\n#, fuzzy\nmsgid "Close"\nmsgstr "Fermer"\n')
        code, found = self.diff()
        self.assertEqual(code, 0)
        self.assertEqual(found["locales/de.json"]["new_untranslated"], ["menu.export", "menu.open"])
        self.assertEqual(found["po/fr.po"]["new_untranslated"], ["Close"])  # fuzzy counts as untranslated
        self.assertEqual(found["po/fr.po"]["keys"], 3)

    def test_a_changed_protected_row_is_a_no(self):
        self.write("locales/de.json", json.dumps({"menu": {"open": "Öffnen", "save": "Sichern"}}))
        self.write("po/fr.po", PO_BEFORE.replace("Enregistrer", ""))
        code, found = self.diff()
        self.assertEqual(code, 1)
        self.assertEqual(found["locales/de.json"]["protected_changed"], ["menu.save"])
        self.assertEqual(found["po/fr.po"]["protected_changed"], ["menu|Save"])

    def test_the_protected_list_comes_from_the_base_not_the_worktree(self):
        # A branch that drops the row from its own copy of the list does not unprotect it.
        self.repos.commit({"i18n/reviewed.tsv": "# emptied\n"}, "unprotect", branch="topic", start="main")
        self.write("locales/de.json", json.dumps({"menu": {"open": "Öffnen", "save": "Sichern"}}))
        code, found = self.diff()
        self.assertEqual(code, 1)

    def test_text_format(self):
        self.write("locales/de.json", json.dumps({"menu": {"open": "Öffnen", "save": "Sichern", "export": ""}}))
        code, out = self.diff("--format", "text")
        self.assertIn("de (locales/de.json): 1 of 3 untranslated, 1 new: menu.export", out)
        self.assertIn("PROTECTED rows changed: menu.save", out)


if __name__ == "__main__":
    unittest.main()
