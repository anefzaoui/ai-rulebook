"""Tests for review-checks and lib/basefile: the checks come from the default branch's copy (git or
GitHub, faked), only triggered sections are listed, and a missing heading is a "no"."""
import base64
import json
import os
import shutil
import tempfile
import unittest

from helpers import FakeRun, gh_get, lines_of, load_piece, records, run_main

piece = load_piece("review-checks")

REVIEW = """# Review checklist

## Every change
- The description says Verified and Not verified.

## CI workflows
- No new secrets in the workflow.
- Actions pinned to a full SHA,
  never a tag.

## Translations
1. Every new text is in the source catalog.

### Right to left
- [ ] Shown in a right-to-left language.

## Docs
Read it aloud.
"""
CONFIG = {"review_file": "REVIEW.md", "always": ["Every change"],
          "sections": [{"heading": "CI workflows", "paths": [".github/workflows/**"]},
                       {"heading": "Translations", "paths": ["locales/**", "*.po"]},
                       {"heading": "Docs", "paths": ["docs/**"]}]}


def contents(text):
    return {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()}


def files(*paths):
    return lines_of([{"path": path, "added": 1, "deleted": 0} for path in paths])


class ReviewChecks(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.config = os.path.join(self.folder, "map.json")
        with open(self.config, "w", encoding="utf-8") as handle:
            json.dump(CONFIG, handle)
        # GitHub: the repository's default branch is "trunk", and its REVIEW.md is the one above.
        self.fake = FakeRun({gh_get("repos/owner/repo"): {"default_branch": "trunk"},
                             gh_get("repos/owner/repo/contents/REVIEW.md?ref=trunk"): contents(REVIEW)})

    def tearDown(self):
        shutil.rmtree(self.folder)

    def run_checks(self, stdin, *argv):
        return run_main(piece, ["--config", self.config, "--repo", "owner/repo"] + list(argv), self.fake, stdin)

    def test_only_triggered_sections_are_listed_from_the_default_branch(self):
        code, out, _ = self.run_checks(files(".github/workflows/ci.yml", "po/de.po"))
        self.assertEqual(code, 0)
        found = records(out)
        self.assertEqual([r["section"] for r in found], ["Every change", "CI workflows", "Translations"])
        self.assertEqual(found[1]["items"], ["No new secrets in the workflow.", "Actions pinned to a full SHA, never a tag."])
        # A subsection's items belong to its parent section too.
        self.assertEqual(found[2]["items"], ["Every new text is in the source catalog.", "Shown in a right-to-left language."])
        self.assertEqual(found[2]["triggered_by"], ["po/de.po"])
        self.assertTrue(self.fake.called(*gh_get("repos/owner/repo/contents/REVIEW.md?ref=trunk")))

    def test_text_is_a_markdown_checklist(self):
        code, out, _ = self.run_checks(files("locales/de.json"), "--format", "text")
        self.assertEqual(code, 0)
        self.assertIn("## Translations\nTriggered by: locales/de.json\n\n- [ ] Every new text is in the source catalog.", out)
        self.assertNotIn("CI workflows", out)

    def test_a_name_stays_on_its_own_line_in_text(self):
        _, out, _ = self.run_checks(files("docs/a\n::error::b.md"), "--format", "text")
        self.assertIn("Triggered by: docs/a\\n::error::b.md\n", out)

    def test_no_files_no_sections(self):
        code, out, _ = self.run_checks("", "--format", "text")
        self.assertEqual(code, 0)
        self.assertIn("No review section is triggered", out)

    def test_a_heading_missing_from_the_review_file_is_a_no(self):
        CONFIG_MISSING = dict(CONFIG, sections=[{"heading": "Installer", "paths": ["setup/**"]}])
        with open(self.config, "w", encoding="utf-8") as handle:
            json.dump(CONFIG_MISSING, handle)
        code, out, _ = self.run_checks(files("setup/x.iss"))
        self.assertEqual(code, 1)
        self.assertEqual(records(out)[-1], {"section": "Installer", "triggered_by": ["setup/x.iss"],
                                            "items": [], "found": False})

    def test_with_base_it_reads_git_not_github(self):
        fake = FakeRun({("git", "show", "origin/main:REVIEW.md"): REVIEW})
        code, out, _ = run_main(piece, ["--config", self.config, "--base", "origin/main"], fake, files("docs/a.md"))
        self.assertEqual(code, 0)
        self.assertEqual(records(out)[-1]["items"], ["Read it aloud."])  # no list: its paragraphs
        self.assertFalse(fake.called("gh"))

    def test_the_config_can_come_from_the_base_too(self):
        fake = FakeRun({("git", "show", "origin/main:tools/map.json"): json.dumps(CONFIG),
                        ("git", "show", "origin/main:REVIEW.md"): REVIEW})
        code, out, _ = run_main(piece, ["--config-from-base", "tools/map.json", "--base", "origin/main"], fake,
                                files(".github/workflows/x.yml"))
        self.assertEqual(code, 0)
        self.assertEqual(len(records(out)), 2)

    def test_a_config_is_required(self):
        code, _, err = run_main(piece, [], FakeRun({}), "")
        self.assertEqual(code, 2)
        self.assertIn("--config", err)


if __name__ == "__main__":
    unittest.main()
