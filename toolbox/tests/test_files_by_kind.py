"""Tests for files-by-kind. GitHub and git are faked (helpers.FakeRun); no network."""
import json
import os
import tempfile
import unittest

from helpers import load_piece, records, run_main

files_by_kind = load_piece("files-by-kind")


class FilesByKind(unittest.TestCase):
    def kind(self, path):
        return files_by_kind.kind_from_path(path)

    def test_built_in_kinds(self):
        expected = {
            "src/main.rs": "code", "config/app.yaml": "code", "tests/test_x.py": "tests",
            "web/a.test.ts": "tests", ".github/workflows/ci.yml": "ci", "Cargo.lock": "lockfile",
            "package.json": "build/deps", "locales/de.json": "catalog", "app/res/values-fr/strings.xml": "catalog",
            "dist/bundle.min.js": "generated", "docs/guide.md": "docs", "CHANGELOG.md": "changelog",
            "img/logo.png": "assets", "vendor/lib/x.c": "vendored", "LICENSE": "other",
        }
        for path, kind in expected.items():
            self.assertEqual(self.kind(path), kind, path)

    def test_globs(self):
        self.assertTrue(files_by_kind.glob_match("i18n/de.tsv", "i18n/*.tsv"))
        self.assertFalse(files_by_kind.glob_match("i18n/x/de.tsv", "i18n/*.tsv"))
        self.assertTrue(files_by_kind.glob_match("src/gen/a/b.rs", "src/gen/**"))
        self.assertTrue(files_by_kind.glob_match("top.rs", "**/top.rs"))

    def test_config_wins_and_summary_counts_lines_to_read(self):
        folder = tempfile.mkdtemp()
        config = os.path.join(folder, "kinds.json")
        with open(config, "w", encoding="utf-8") as handle:
            json.dump({"catalog": ["i18n/*.tsv"]}, handle)
        lines = "".join(json.dumps(r) + "\n" for r in [
            {"path": "i18n/de.tsv", "added": 200, "deleted": 0},
            {"path": "src/app.py", "added": 10, "deleted": 2}])
        try:
            code, out, _ = run_main(files_by_kind, ["--config", config], stdin_text=lines)
            self.assertEqual([r["kind"] for r in records(out)], ["catalog", "code"])
            code, out, _ = run_main(files_by_kind, ["--config", config, "--format", "text"], stdin_text=lines)
            self.assertIn("2 files, 212 lines changed; 12 of them to read line by line", out)
            self.assertIn("code by language: Python 12", out)
        finally:
            os.remove(config)
            os.rmdir(folder)

    def test_a_name_stays_on_its_own_line_in_text(self):
        line = json.dumps({"path": "a\n::error::b.py", "added": 3, "deleted": 1}) + "\n"
        _, out, _ = run_main(files_by_kind, ["--format", "text"], stdin_text=line)
        self.assertIn("code: a\\n::error::b.py (+3/-1)", out)

    def test_gitattributes_generated(self):
        folder = tempfile.mkdtemp()
        attributes = os.path.join(folder, ".gitattributes")
        with open(attributes, "w", encoding="utf-8") as handle:
            handle.write("# comment\nschema.rs linguist-generated=true\n")
        try:
            pairs = files_by_kind.read_gitattributes(folder)
            self.assertEqual(files_by_kind.kind_from_patterns("src/schema.rs", {}, pairs), "generated")
        finally:
            os.remove(attributes)
            os.rmdir(folder)


if __name__ == "__main__":
    unittest.main()
