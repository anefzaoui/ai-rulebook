"""Tests for the translation-catalog-sync flow, end to end with its real pieces (regenerate-after-merge
and catalog-diff) on a temporary local git repository. No network.

The project's generator (tools/gen.py, committed) writes locales/de.json from the keys in
src/keys.txt: it keeps the German texts it has, adds new keys untranslated, and (to play a
generator with stale wording) overwrites the keys listed in src/stale.txt.
"""
import json
import os
import unittest

from helpers import GitRepos, load_flow, records, run_main

sync = load_flow("translation-catalog-sync")

GENERATOR = (
    "import json, pathlib\n"
    "keys = pathlib.Path('src/keys.txt').read_text().split()\n"
    "stale = pathlib.Path('src/stale.txt').read_text().split() if pathlib.Path('src/stale.txt').exists() else []\n"
    "old = json.loads(pathlib.Path('locales/de.json').read_text(encoding='utf-8'))\n"
    "new = {key: ('OLD WORDING' if key in stale else old.get(key, '')) for key in keys}\n"
    "pathlib.Path('locales/de.json').write_text(json.dumps(new, indent=1, sort_keys=True) + '\\n', encoding='utf-8')\n"
)
CONFIG = {"generators": [{"name": "catalogs", "command": ["{python}", "tools/gen.py"], "generator_files": ["tools/"],
                          "generator_from": "base", "generated": ["locales/*.json"]}],
          "catalogs": [{"paths": ["locales/*.json"], "format": "json"}],
          "protected": {"path": "i18n/reviewed.txt", "format": "key"}}
DE = json.dumps({"open": "Öffnen", "save": "Speichern"}, indent=1, sort_keys=True) + "\n"


class TranslationCatalogSync(unittest.TestCase):
    def setUp(self):
        self.repos = GitRepos()
        for folder in ("tools", "src", "locales", "i18n"):
            os.makedirs(os.path.join(self.repos.checkout, folder))
        self.repos.commit({"tools/gen.py": GENERATOR, "src/keys.txt": "open\nsave\n", "locales/de.json": DE,
                           "i18n/reviewed.txt": "save\n"}, "base")
        self.config = os.path.join(self.repos.root, "i18n.json")
        with open(self.config, "w", encoding="utf-8") as handle:
            json.dump(CONFIG, handle)

    def tearDown(self):
        self.repos.cleanup()

    def merge_in(self, files):
        """Play "a pull request was merged": commit on main (the base) itself."""
        self.repos.commit(files, "merged pull request")

    def run_sync(self, *argv):
        code, out, err = run_main(sync, ["--worktree", self.repos.checkout, "--config", self.config,
                                         "--base", "main"] + list(argv))
        return code, records(out), err

    def staged(self):
        return self.repos.git(self.repos.checkout, "diff", "--cached", "--name-only").split()

    def catalog(self):
        with open(os.path.join(self.repos.checkout, "locales", "de.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_dry_run_runs_nothing(self):
        self.merge_in({"src/keys.txt": "open\nsave\nexport\n"})
        code, out, _ = self.run_sync()
        self.assertEqual(code, 0)
        self.assertEqual([r["event"] for r in out], ["generator", "catalog", "summary"])
        self.assertEqual(out[0]["action"], "would-run")
        self.assertTrue(out[-1]["dry_run"])
        self.assertEqual(self.staged(), [])

    def test_apply_regenerates_stages_and_reports_new_untranslated_per_language(self):
        self.merge_in({"src/keys.txt": "open\nsave\nexport\n"})
        code, out, _ = self.run_sync("--apply")
        self.assertEqual(code, 0)
        self.assertEqual(self.staged(), ["locales/de.json"])
        catalog = [r for r in out if r["event"] == "catalog"][0]
        self.assertEqual((catalog["language"], catalog["new_untranslated"]), ("de", ["export"]))
        self.assertEqual(out[-1]["new_untranslated"], {"de": 1})
        self.assertEqual(self.catalog()["save"], "Speichern")

    def test_a_protected_row_is_put_back_and_the_flow_says_no(self):
        self.merge_in({"src/keys.txt": "open\nsave\nexport\n", "src/stale.txt": "save\n"})
        code, out, _ = self.run_sync("--apply")
        self.assertEqual(code, 1)
        events = [r["event"] for r in out]
        self.assertIn("protected-changed", events)
        self.assertIn("restored", events)
        self.assertEqual(self.staged(), [])
        self.assertEqual(self.catalog(), json.loads(DE))

    def test_a_generator_changed_by_the_merge_is_refused(self):
        self.repos.commit({"tools/gen.py": GENERATOR + "# changed\n"}, "topic", branch="topic", start="main")
        code, out, _ = self.run_sync("--apply")
        self.assertEqual(code, 1)
        self.assertEqual(out[0]["action"], "refused")
        self.assertEqual(out[-1]["status"], "refused")
        self.assertEqual(self.staged(), [])


if __name__ == "__main__":
    unittest.main()
