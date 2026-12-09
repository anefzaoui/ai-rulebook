"""Tests for regenerate-after-merge, against temporary local git repositories (no network).

The generator is a tiny Python script committed to the test repository: it writes out/data.txt from
src.txt, and also writes a marker file when it runs, so a test can tell whether it ran at all.
"""
import json
import os
import unittest

from helpers import GitRepos, load_piece, records, run_main

piece = load_piece("regenerate-after-merge")

GENERATOR = (
    "import pathlib\n"
    "pathlib.Path('out').mkdir(exist_ok=True)\n"
    "pathlib.Path('out/data.txt').write_text(pathlib.Path('src.txt').read_text().upper())\n"
    "pathlib.Path('ran.marker').write_text('ran')\n"
)


class RegenerateAfterMerge(unittest.TestCase):
    def setUp(self):
        self.repos = GitRepos()
        files = {"src.txt": "hello\n", "out/data.txt": "HELLO\n", "tools/gen.py": GENERATOR,
                 ".gitignore": "ran.marker\n"}
        os.makedirs(os.path.join(self.repos.checkout, "out"))
        os.makedirs(os.path.join(self.repos.checkout, "tools"))
        self.base = self.repos.commit(files, "base")
        self.config = os.path.join(self.repos.root, "regen.json")
        self.write_config({})

    def tearDown(self):
        self.repos.cleanup()

    def write_config(self, changes):
        entry = {"name": "data", "command": ["{python}", "tools/gen.py"], "generator_files": ["tools/"],
                 "generator_from": "base", "generated": ["out/*.txt"]}
        entry.update(changes)
        entry = {key: value for key, value in entry.items() if value is not None}
        with open(self.config, "w", encoding="utf-8") as handle:
            json.dump({"generators": [entry]}, handle)

    def topic(self, files):
        return self.repos.commit(files, "topic", branch="topic", start=self.base)

    def regen(self, *argv, config=True):
        source = ["--config", self.config] if config else []
        code, out, err = run_main(piece, ["--worktree", self.repos.checkout, "--base", "main"] + source + list(argv))
        return code, records(out), err

    def ran(self):
        return os.path.exists(os.path.join(self.repos.checkout, "ran.marker"))

    def staged(self):
        return self.repos.git(self.repos.checkout, "diff", "--cached", "--name-only").split()

    def test_dry_run_runs_nothing(self):
        self.topic({"src.txt": "changed\n"})
        code, out, _ = self.regen()
        self.assertEqual(code, 0)
        self.assertEqual(out[0]["action"], "would-run")
        self.assertEqual(out[0]["generator_check"], "same-as-base")
        self.assertFalse(self.ran())

    def test_apply_runs_and_stages_the_generated_file(self):
        self.topic({"src.txt": "changed\n"})
        code, out, err = self.regen("--apply")
        self.assertEqual(code, 0, err)
        self.assertEqual(out[0]["action"], "ran")
        self.assertEqual(out[0]["changed"], ["out/data.txt"])
        self.assertEqual(out[0]["unexpected"], [])
        self.assertEqual(self.staged(), ["out/data.txt"])
        with open(os.path.join(self.repos.checkout, "out", "data.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "CHANGED\n")

    def test_generator_changed_by_the_branch_never_runs(self):
        self.topic({"src.txt": "changed\n", "tools/gen.py": GENERATOR + "# changed by the branch\n"})
        code, out, _ = self.regen("--apply")
        self.assertEqual(code, 1)
        self.assertEqual(out[0]["generator_check"], "changed-by-branch")
        self.assertEqual(out[0]["action"], "refused")
        self.assertFalse(self.ran())

    def test_config_without_generator_from_base_never_runs(self):
        self.topic({"src.txt": "changed\n"})
        self.write_config({"generator_from": None})
        code, out, _ = self.regen("--apply")
        self.assertEqual(code, 1)
        self.assertEqual(out[0]["generator_check"], "not-from-base")
        self.assertFalse(self.ran())

    def test_files_outside_generated_are_reported_and_not_staged(self):
        self.topic({"src.txt": "changed\n"})
        self.write_config({"generated": ["nothing/"]})
        code, out, _ = self.regen("--apply")
        self.assertEqual(code, 1)
        self.assertEqual(out[0]["changed"], [])
        self.assertEqual(out[0]["unexpected"], ["out/data.txt"])
        self.assertEqual(self.staged(), [])

    def test_config_from_base(self):
        with open(self.config, encoding="utf-8") as handle:
            config_text = handle.read()
        self.base = self.repos.commit({"regen.json": config_text}, "config")
        self.topic({"src.txt": "changed\n"})
        code, out, err = self.regen("--config-from-base", "regen.json", "--apply", config=False)
        self.assertEqual(code, 0, err)
        self.assertEqual(out[0]["changed"], ["out/data.txt"])

    def test_dirty_worktree_is_an_error(self):
        self.topic({"src.txt": "changed\n"})
        with open(os.path.join(self.repos.checkout, "src.txt"), "w", encoding="utf-8") as handle:
            handle.write("edited\n")
        code, _, err = self.regen("--apply")
        self.assertEqual(code, 4)
        self.assertIn("uncommitted", err)
        self.assertFalse(self.ran())


if __name__ == "__main__":
    unittest.main()
