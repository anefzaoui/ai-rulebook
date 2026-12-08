"""Tests for stamp-from-pr-body. Pure text; no network."""
import unittest

from helpers import load_piece

piece = load_piece("stamp-from-pr-body")


class StampFromPrBody(unittest.TestCase):
    def test_both_lines_and_an_addition(self):
        body = "Summary\n\n- **Verified:** real app on Linux.\n**Not verified**: macOS.\n"
        text, found = piece.draft(body, "Reviewed in full.")
        self.assertTrue(found)
        self.assertEqual(text, "Verified: real app on Linux. Reviewed in full.\nNot verified: macOS.\n")

    def test_nothing_stated(self):
        text, found = piece.draft("Just a fix.", None)
        self.assertFalse(found)
        self.assertIn("(no Verified line in the pull request)", text)
        self.assertIn("Not verified: none stated in the pull request", text)

    def test_empty_body(self):
        self.assertFalse(piece.draft(None, None)[1])


if __name__ == "__main__":
    unittest.main()
