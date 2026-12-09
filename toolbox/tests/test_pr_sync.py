"""Tests for pr-sync, against temporary local git repositories (no network, nothing faked)."""
import json
import os
import unittest

from helpers import GitRepos, load_piece, records, run_main

piece = load_piece("pr-sync")


class PrSync(unittest.TestCase):
    def setUp(self):
        self.repos = GitRepos()
        self.base = self.repos.commit({"CHANGELOG.md": "# Changes\n- base\n", "app.py": "x = 1\n",
                                       "notes.txt": "a\n"}, "base")

    def tearDown(self):
        self.repos.cleanup()

    def topic(self, files):
        """A pull request's branch 'topic' with these changes, made from the base commit."""
        return self.repos.commit(files, "topic", branch="topic", start=self.base)

    def main_moves(self, files):
        """The main branch gets a new commit; the checkout goes back to 'topic' afterwards."""
        sha = self.repos.commit(files, "main moves", branch="main")
        self.repos.git(self.repos.checkout, "checkout", "--quiet", "topic")
        return sha

    def sync(self, *argv):
        code, out, err = run_main(piece, ["--worktree", self.repos.checkout, "--base", "main"] + list(argv))
        return code, records(out)[0] if out.strip() else None, err

    def head(self):
        return self.repos.git(self.repos.checkout, "rev-parse", "HEAD")

    def test_a_migrated_changelog_is_refused_and_the_merge_undone(self):
        before = self.topic({"CHANGELOG.md": "# Changes\n- topic\n- base\n"})
        self.main_moves({"CHANGELOG.md": "# Changes\nEntries now live in changes/.\n"})
        code, record, _ = self.sync("--apply", "--migration-marker", "Entries now live in changes/")
        self.assertEqual(code, 1, record)
        self.assertEqual(record["action"], "refused")
        self.assertIn("migration marker", record["reason"])
        self.assertIn("append-only-format-migration", record["reason"])
        self.assertEqual(self.head(), before)
        self.assertEqual(self.repos.git(self.repos.checkout, "status", "--porcelain", "--untracked-files=no"), "")

    def config(self, data):
        path = os.path.join(self.repos.root, "sync.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"sync": data}, handle)
        return path

    def test_resolver_and_take_theirs_then_no_commit_leaves_it_staged(self):
        # A resolver script (written by the test, outside the repository) that keeps the base's
        # changelog plus a line; a generated file whose conflict takes the base's side.
        script = os.path.join(self.repos.root, "resolve.py")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write("import subprocess\n"
                         "text = subprocess.run(['git', 'show', 'MERGE_HEAD:CHANGELOG.md'], capture_output=True,"
                         " text=True).stdout\n"
                         "open('CHANGELOG.md', 'w', newline=chr(10)).write(text + '- moved by the resolver' + chr(10))\n")
        before = self.topic({"CHANGELOG.md": "# Changes\n- topic\n- base\n", "gen.po": "topic\n"})
        self.main_moves({"CHANGELOG.md": "# Changes\nmoved\n", "gen.po": "main\n", "entries": "x\n"})
        config = self.config({"take_theirs": ["*.po"], "resolvers": [
            {"name": "entries", "files": ["CHANGELOG.md"], "if_exists": "entries", "command": ["{python}", script]}]})
        code, record, err = self.sync("--apply", "--config", config, "--no-commit")
        self.assertEqual(code, 0, (record, err))
        self.assertEqual(record["action"], "merged-not-committed")
        self.assertEqual(record["resolvers"], {"entries": ["CHANGELOG.md"]})
        self.assertEqual(record["take_theirs"], ["gen.po"])
        self.assertEqual(self.head(), before)   # not committed
        status = self.repos.git(self.repos.checkout, "diff", "--cached", "--name-only")
        self.assertIn("CHANGELOG.md", status)
        with open(os.path.join(self.repos.checkout, "gen.po"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "main\n")
        with open(os.path.join(self.repos.checkout, "CHANGELOG.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "# Changes\nmoved\n- moved by the resolver\n")

    def test_a_resolver_waits_for_its_if_exists_path(self):
        self.topic({"CHANGELOG.md": "# Changes\n- topic\n- base\n", "app.py": "x = 2\n"})
        self.main_moves({"app.py": "x = 3\n"})
        config = self.config({"resolvers": [{"files": ["app.py"], "if_exists": "nowhere", "command": ["x"]}]})
        code, record, _ = self.sync("--apply", "--config", config)
        self.assertEqual(code, 1)
        self.assertIn("code conflict, left for a human", record["reason"])
        self.assertEqual(record["refused"], ["app.py"])

    def test_up_to_date(self):
        self.topic({"app.py": "x = 2\n"})
        code, record, _ = self.sync()
        self.assertEqual(code, 0)
        self.assertEqual(record["action"], "up-to-date")

    def test_dry_run_of_a_clean_merge_changes_nothing(self):
        before = self.topic({"app.py": "x = 2\n"})
        base_sha = self.main_moves({"notes.txt": "b\n"})
        code, record, _ = self.sync()
        self.assertEqual(code, 0)
        self.assertEqual(record["action"], "would-merge")
        self.assertEqual(record["base_sha"], base_sha)
        self.assertEqual(record["behind"], 1)
        self.assertTrue(record["dry_run"])
        self.assertEqual(self.head(), before)

    def test_apply_merges_and_keeps_both_changelog_lines(self):
        before = self.topic({"CHANGELOG.md": "# Changes\n- topic\n- base\n"})
        base_sha = self.main_moves({"CHANGELOG.md": "# Changes\n- main\n- base\n"})
        code, record, _ = self.sync("--apply")
        self.assertEqual(code, 0, record)
        self.assertEqual(record["action"], "merged")
        self.assertEqual(record["keep_both"], ["CHANGELOG.md"])
        self.assertNotEqual(record["new_head"], before)
        parents = self.repos.git(self.repos.checkout, "rev-list", "--parents", "-n", "1", "HEAD").split()
        self.assertEqual(parents[1:], [before, base_sha])
        changelog = self.repos.git(self.repos.checkout, "show", "HEAD:CHANGELOG.md")
        self.assertIn("- topic", changelog)
        self.assertIn("- main", changelog)
        self.assertNotIn("<<<<<<<", changelog)

    def test_code_conflict_is_refused_and_nothing_changes(self):
        before = self.topic({"app.py": "x = 2\n", "CHANGELOG.md": "# Changes\n- topic\n- base\n"})
        self.main_moves({"app.py": "x = 3\n", "CHANGELOG.md": "# Changes\n- main\n- base\n"})
        code, record, _ = self.sync("--apply")
        self.assertEqual(code, 1)
        self.assertEqual(record["action"], "refused")
        self.assertEqual(record["refused"], ["app.py"])
        self.assertEqual(record["keep_both"], ["CHANGELOG.md"])
        self.assertEqual(self.head(), before)
        self.assertFalse(os.path.exists(os.path.join(self.repos.checkout, ".git", "MERGE_HEAD")))
        self.assertEqual(self.repos.git(self.repos.checkout, "status", "--porcelain"), "")

    def test_allow_pattern_makes_a_file_append_only(self):
        self.topic({"notes.txt": "a\ntopic\n"})
        self.main_moves({"notes.txt": "a\nmain\n"})
        code, record, _ = self.sync()
        self.assertEqual(code, 1)
        code, record, _ = self.sync("--allow", "notes.txt", "--apply")
        self.assertEqual(code, 0, record)
        notes = self.repos.git(self.repos.checkout, "show", "HEAD:notes.txt")
        self.assertIn("topic", notes)
        self.assertIn("main", notes)

    def test_dirty_worktree_is_refused(self):
        self.topic({"app.py": "x = 2\n"})
        self.main_moves({"notes.txt": "b\n"})
        with open(f"{self.repos.checkout}/app.py", "w", encoding="utf-8") as handle:
            handle.write("x = 9\n")
        code, record, _ = self.sync("--apply")
        self.assertEqual(code, 1)
        self.assertIn("uncommitted", record["reason"])

    def test_text_format(self):
        self.topic({"app.py": "x = 2\n"})
        self.main_moves({"notes.txt": "b\n"})
        code, out, _ = run_main(piece, ["--worktree", self.repos.checkout, "--base", "main", "--format", "text"])
        self.assertEqual(code, 0)
        self.assertIn("would merge main", out)
        self.assertIn("Add --apply", out)


if __name__ == "__main__":
    unittest.main()
