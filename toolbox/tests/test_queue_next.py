"""Tests for queue-next, with temporary files."""
import os
import tempfile
import unittest

from helpers import load_piece, records, run_main

piece = load_piece("queue-next")
A, B = "a" * 40, "b" * 40


class QueueNext(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.queue = os.path.join(self.folder, "queue.txt")
        self.done = os.path.join(self.folder, "queue.done")
        with open(self.queue, "w", encoding="utf-8") as handle:
            handle.write(f"# merge order\n12 {A}\n\n{{\"number\": 13, \"head\": \"{B}\"}}\n")

    def tearDown(self):
        for name in os.listdir(self.folder):
            os.remove(os.path.join(self.folder, name))
        os.rmdir(self.folder)

    def test_first_not_done_then_finished(self):
        code, out, _ = run_main(piece, [self.queue, "--done", self.done])
        self.assertEqual(records(out), [{"number": 12, "head": A}])
        with open(self.done, "a", encoding="utf-8") as handle:
            handle.write(f"12 {A}\n13 {B}\n")
        self.assertEqual(run_main(piece, [self.queue, "--done", self.done])[0], 1)

    def test_all_lists_every_pending_entry_in_order(self):
        with open(self.done, "w", encoding="utf-8") as handle:
            handle.write(f"99 {A}\n")
        code, out, _ = run_main(piece, [self.queue, "--done", self.done, "--all", "--format", "text"])
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [f"12 {A}", f"13 {B}"])

    def test_a_new_head_for_the_same_number_is_a_new_entry(self):
        with open(self.done, "w", encoding="utf-8") as handle:
            handle.write(f"12 {B}\n")
        code, out, _ = run_main(piece, [self.queue, "--done", self.done])
        self.assertEqual(records(out)[0]["head"], A)


if __name__ == "__main__":
    unittest.main()
