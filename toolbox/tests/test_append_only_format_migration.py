"""Tests for append-only-format-migration, against temporary local git repositories (no network).

The story: main had one CHANGELOG.md; a pull request added two entries (one with a continuation
line) and extended an older one; then main moved to one file per entry in changes/ and froze the
old file. The migration must keep main's old file and turn only the pull request's own entries
into files.
"""
import json
import os
import unittest

from helpers import GitRepos, load_piece, records, run_main

piece = load_piece("append-only-format-migration")

OLD = "# Changelog\n\n## Unreleased\n\n- Older entry.\n  Its second line.\n\n## 1.0\n\n- First release.\n"
PR = ("# Changelog\n\n## Unreleased\n\n- Older entry.\n  Its second line.\n\n"
      "- Resume downloads after a restart.\n  Works with every mirror.\n- Faster start.\n\n## 1.0\n\n- First release.\n")
FROZEN = "# Changelog\n\nNew entries go in changes/, one file each.\n"
CONFIG = {"file": "CHANGELOG.md", "section_heading": "^## ", "entry": "^[-*] ", "target_dir": "changes",
          "file_name": "{number}-{index}-{slug}.md", "template": "{section}: {text}\n"}


class Migration(unittest.TestCase):
    def setUp(self):
        self.repos = GitRepos()
        self.base = self.repos.commit({"CHANGELOG.md": OLD}, "base")
        self.pr = self.repos.commit({"CHANGELOG.md": PR}, "pull request", branch="topic", start=self.base)
        os.makedirs(os.path.join(self.repos.checkout, "changes"), exist_ok=True)
        self.main = self.repos.commit({"CHANGELOG.md": FROZEN, "changes/1-x.md": "x\n"}, "one file per entry",
                                      branch="main")
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "topic")
        self.config = os.path.join(self.repos.root, "migrate.json")
        self.write_config(CONFIG)

    def tearDown(self):
        self.repos.cleanup()

    def write_config(self, config):
        with open(self.config, "w", encoding="utf-8") as handle:
            json.dump(config, handle)

    def migrate(self, *argv):
        code, out, err = run_main(piece, ["--worktree", self.repos.checkout, "--number", "42", "--config", self.config,
                                          "--base", "main"] + list(argv))
        return code, (records(out) if out.startswith("{") else out), err

    def read(self, path):
        with open(os.path.join(self.repos.checkout, path), encoding="utf-8") as handle:
            return handle.read()

    def test_dry_run_finds_only_the_pull_requests_own_entries(self):
        code, out, _ = self.migrate()
        entries, summary = out[:-1], out[-1]
        self.assertEqual([(e["line"], e["target"], e["action"]) for e in entries],
                         [(8, "changes/42-1-resume-downloads-after-a-restart-works.md", "would-write"),
                          (10, "changes/42-2-faster-start.md", "would-write")])
        self.assertEqual(entries[0]["content"], "Unreleased: Resume downloads after a restart.\nWorks with every mirror.\n")
        self.assertEqual(summary["entries"], 2)
        self.assertEqual(summary["edited_existing"], [])
        self.assertEqual(code, 0)
        self.assertEqual(self.read("CHANGELOG.md"), PR)  # nothing written
        self.assertFalse(os.path.exists(os.path.join(self.repos.checkout, "changes", "42-2-faster-start.md")))

    def test_apply_writes_the_files_keeps_mains_old_file_and_stages_both(self):
        code, out, _ = self.migrate("--apply")
        self.assertEqual(code, 0)
        self.assertEqual(self.read("CHANGELOG.md"), FROZEN)
        self.assertEqual(self.read("changes/42-2-faster-start.md"), "Unreleased: Faster start.\n")
        staged = self.repos.git(self.repos.checkout, "diff", "--cached", "--name-only").split()
        self.assertEqual(sorted(staged), ["CHANGELOG.md", "changes/42-1-resume-downloads-after-a-restart-works.md",
                                          "changes/42-2-faster-start.md"])
        # Merging main afterwards is clean: both sides now hold the same old file.
        self.repos.git(self.repos.checkout, "commit", "--quiet", "-m", "migrate")
        self.repos.git(self.repos.checkout, "merge", "--quiet", "--no-edit", "main")

    def test_an_extended_older_entry_needs_a_person(self):
        extended = PR.replace("  Its second line.\n", "  Its second line.\n  And a third, from the PR.\n", 1)
        self.repos.commit({"CHANGELOG.md": extended}, "extend", branch="topic")
        code, out, _ = self.migrate()
        self.assertEqual(code, 1)
        self.assertEqual(out[-1]["edited_existing"], [{"line": 5, "added_lines": [7]}])

    def test_an_existing_target_is_never_overwritten(self):
        self.write_config(dict(CONFIG, file_name="1-x.md"))
        self.repos.commit({"CHANGELOG.md": PR.replace("- Faster start.\n", "")}, "one entry", branch="topic")
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "main", "--", "changes/1-x.md")
        self.repos.git(self.repos.checkout, "commit", "--quiet", "-m", "have it")
        code, out, _ = self.migrate("--apply")
        self.assertEqual(code, 1)
        self.assertEqual(out[0]["action"], "exists")
        self.assertEqual(self.read("changes/1-x.md"), "x\n")

    def test_when_main_removed_the_old_file_it_is_removed(self):
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "main")
        self.repos.git(self.repos.checkout, "rm", "--quiet", "CHANGELOG.md")
        self.repos.git(self.repos.checkout, "commit", "--quiet", "-m", "remove")
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "topic")
        code, _, _ = self.migrate("--apply")
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(os.path.join(self.repos.checkout, "CHANGELOG.md")))

    def test_text_format_and_a_dirty_worktree(self):
        code, out, _ = self.migrate("--format", "text")
        self.assertIn("line 10 (Unreleased): would write changes/42-2-faster-start.md", out)
        self.assertIn("Dry run: nothing was written.", out)
        with open(os.path.join(self.repos.checkout, "CHANGELOG.md"), "a", encoding="utf-8") as handle:
            handle.write("- local\n")
        self.assertEqual(self.migrate()[0], 4)


if __name__ == "__main__":
    unittest.main()
