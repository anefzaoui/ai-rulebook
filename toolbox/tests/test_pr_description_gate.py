"""Tests for pr-description-gate: required lines, images when listed paths change, issue keywords."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from helpers import FakeRun, gh_get, lines_of, load_piece, records, run_main
from lib import common

piece = load_piece("pr-description-gate")

CONFIG = {"required_lines": ["Verified:", "Not verified:"], "images_when_changed": ["ui/**", "website/**"],
          "issue_keywords": ["Fixes", "Refs", "Part of"]}
GOOD = "Adds a button.\n\nFixes #12\n\n- **Verified:** on Linux.\n- Not verified: macOS.\n"


class DescriptionGate(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.config = self.write("gate.json", json.dumps(CONFIG))

    def tearDown(self):
        shutil.rmtree(self.folder)

    def write(self, name, text):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def gate(self, body, paths=(), config=None):
        argv = ["--body-file", self.write("body.md", body), "--config", config or self.config]
        if paths:
            argv += ["--files", self.write("files.jsonl", lines_of([{"path": p} for p in paths]))]
        code, out, _ = run_main(piece, argv, FakeRun({}))
        return code, records(out)[0]

    def test_a_complete_description_passes(self):
        self.assertEqual(self.gate(GOOD), (0, {"number": None, "ok": True, "problems": []}))

    def test_missing_lines_are_named(self):
        code, record = self.gate("Adds a button.\nVerified: yes.\n")
        self.assertEqual(code, 1)
        self.assertEqual(record["problems"], ['add a line starting "Not verified:"'])

    def test_a_hint_in_an_html_comment_does_not_count(self):
        code, record = self.gate("<!--\nVerified:\nNot verified:\n-->\nAdds a button.\n")
        self.assertEqual(len(record["problems"]), 2)

    def test_an_image_is_needed_only_when_listed_paths_change(self):
        self.assertEqual(self.gate(GOOD, ["src/core.rs"])[0], 0)
        code, record = self.gate(GOOD, ["ui/main.rs", "src/core.rs"])
        self.assertEqual(code, 1)
        self.assertIn("add at least one image", record["problems"][0])
        self.assertIn("ui/main.rs", record["problems"][0])
        self.assertEqual(self.gate(GOOD + "\n![after](https://example.com/a.png)\n", ["ui/main.rs"])[0], 0)
        self.assertEqual(self.gate(GOOD + '\n<img src="a.png" width="400">\n', ["ui/main.rs"])[0], 0)

    def test_closing_keywords_not_allowed_are_refused(self):
        code, record = self.gate(GOOD + "\nThis closes #13 and resolves owner/repo#14.\n")
        self.assertEqual(code, 1)
        self.assertEqual(len(record["problems"]), 2)
        self.assertIn('"closes" is not an allowed keyword', record["problems"][0])

    def test_other_words_before_a_reference_are_fine(self):
        self.assertEqual(self.gate(GOOD + "\nSee #13; this is part of #20.\n")[0], 0)

    def test_quoted_code_is_not_what_the_description_says(self):
        # GitHub closes nothing for a keyword in code, so an example of a refusal is fine.
        self.assertEqual(self.gate(GOOD + "\nIt refuses `Closes #13`.\n\n```text\nresolves #14\n```\n")[0], 0)
        code, record = self.gate("Adds a button.\n```text\nVerified: x\nNot verified: y\n```\n")
        self.assertEqual(len(record["problems"]), 2)

    def test_a_reference_can_be_required(self):
        config = self.write("strict.json", json.dumps(dict(CONFIG, require_issue_reference=True)))
        self.assertEqual(self.gate(GOOD, config=config)[0], 0)
        code, record = self.gate(GOOD.replace("Fixes #12", "No issue."), config=config)
        self.assertEqual(code, 1)
        self.assertIn("reference an issue with one of: Fixes, Refs, Part of", record["problems"])

    def test_a_pull_request_number_reads_body_and_files_through_gh(self):
        fake = FakeRun({gh_get("repos/owner/repo/pulls/7"): {"body": "Fixes #1"}})
        pieces = mock.patch.object(common, "run_piece", lambda name, args, stdin_text=None:
                                   (0, lines_of([{"path": "website/index.html"}])))
        with pieces:
            code, out, _ = run_main(piece, ["7", "--repo", "owner/repo", "--config", self.config, "--format", "text"], fake)
        self.assertEqual(code, 1)
        self.assertIn("#7: the description needs work", out)
        self.assertIn('- add a line starting "Verified:"', out)

    def test_number_or_body_file(self):
        code, _, _ = run_main(piece, ["--config", self.config], FakeRun({}))
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
