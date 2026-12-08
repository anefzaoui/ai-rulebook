"""Tests for lock-take, lock-release and lock-status, in a temporary locks folder."""
import json
import os
import shutil
import tempfile
import unittest

from helpers import load_piece, records, run_main

take = load_piece("lock-take")
release = load_piece("lock-release")
status = load_piece("lock-status")


class Locks(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.folder)  # the temporary folder this test made, nothing else

    def run_piece(self, piece, *argv):
        return run_main(piece, list(argv) + ["--dir", self.folder])

    def test_dry_run_takes_nothing(self):
        code, out, _ = self.run_piece(take, "screen")
        self.assertIn("would take", out)
        self.assertEqual(os.listdir(self.folder), [])

    def test_take_is_exclusive_and_release_needs_the_id(self):
        code, out, _ = self.run_piece(take, "screen", "--note", "a test", "--apply")
        lock_id = records(out)[0]["id"]
        self.assertEqual(code, 0)
        code, _, err = self.run_piece(take, "screen", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("a test", err)
        self.assertEqual(self.run_piece(release, "screen", "--id", "wrong", "--apply")[0], 1)
        self.assertEqual(self.run_piece(release, "screen", "--id", lock_id, "--apply")[0], 0)
        self.assertEqual(os.listdir(self.folder), [])

    def test_stale_lock_is_broken_only_when_asked(self):
        path = os.path.join(self.folder, "build.lock")
        os.mkdir(path)
        with open(os.path.join(path, "owner.json"), "w", encoding="utf-8") as handle:
            json.dump({"id": "old", "host": "h", "pid": 1, "taken": "2000-01-01T00:00:00Z"}, handle)
        self.assertEqual(self.run_piece(take, "build", "--apply")[0], 1)
        code, out, _ = self.run_piece(take, "build", "--stale-after", "60", "--break-stale", "--apply")
        self.assertEqual(code, 0)
        code, out, _ = self.run_piece(status, "build", "--stale-after", "60")
        self.assertFalse(records(out)[0]["stale"])

    def test_names_cannot_leave_the_folder(self):
        self.assertEqual(self.run_piece(take, "../escape", "--apply")[0], 4)

    def test_release_leaves_a_folder_with_other_files(self):
        path = os.path.join(self.folder, "x.lock")
        os.mkdir(path)
        with open(os.path.join(path, "owner.json"), "w", encoding="utf-8") as handle:
            json.dump({"id": "abc"}, handle)
        with open(os.path.join(path, "notes.txt"), "w", encoding="utf-8") as handle:
            handle.write("someone's")
        self.assertEqual(self.run_piece(release, "x", "--id", "abc", "--apply")[0], 1)
        self.assertTrue(os.path.exists(os.path.join(path, "notes.txt")))

    def test_status_never_prints_the_id(self):
        code, out, _ = self.run_piece(take, "screen", "--apply")
        lock_id = records(out)[0]["id"]
        code, out, _ = self.run_piece(status)
        self.assertNotIn(lock_id, out)
        self.assertEqual(self.run_piece(status, "free-one")[0], 1)


if __name__ == "__main__":
    unittest.main()
