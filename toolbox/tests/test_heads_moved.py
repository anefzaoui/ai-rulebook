"""Tests for heads-moved. GitHub and git are faked (helpers.FakeRun); no network."""
import json
import unittest

from helpers import FakeRun, fake_pull as pull, gh_get, load_piece, records, run_main

SHA_A = "a" * 40
SHA_B = "b" * 40

heads_moved = load_piece("heads-moved")


class HeadsMoved(unittest.TestCase):
    def test_parse_both_forms(self):
        pins = heads_moved.parse_pins(["# pins", "", "12 " + SHA_A, json.dumps({"number": 13, "head": SHA_B})])
        self.assertEqual(pins, [(12, SHA_A), (13, SHA_B)])

    def test_short_or_bad_pin_is_refused(self):
        with self.assertRaises(heads_moved.common.ToolError):
            heads_moved.parse_pins(["12 abc"])

    def test_moved_and_not_open_fail(self):
        fake = FakeRun({gh_get("repos/owner/repo/pulls/1"): pull(1, SHA_A),
                        gh_get("repos/owner/repo/pulls/2"): pull(2, SHA_B)})
        stdin = f"1 {SHA_A[:9]}\n2 {SHA_A}\n"
        code, out, _ = run_main(heads_moved, ["--repo", "owner/repo"], fake, stdin_text=stdin)
        self.assertEqual(code, 1)
        self.assertEqual([r["moved"] for r in records(out)], [False, True])

    def test_all_at_their_pins(self):
        fake = FakeRun({gh_get("repos/owner/repo/pulls/1"): pull(1, SHA_A)})
        code, _, _ = run_main(heads_moved, ["--repo", "owner/repo"], fake, stdin_text=f"1 {SHA_A}\n")
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
