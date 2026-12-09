"""Tests for issues-since (gh faked, no network)."""
import unittest

from helpers import FakeRun, gh_get, load_piece, records, run_main

piece = load_piece("issues-since")


def page_path(page):
    return f"repos/owner/repo/issues?state=all&sort=created&direction=desc&per_page=100&page={page}"


def item(number, pull=False, state="open"):
    raw = {"number": number, "state": state, "title": f"item {number}", "user": {"login": "someone"},
           "author_association": "NONE", "created_at": "2026-01-01T00:00:00Z",
           "html_url": f"https://example.invalid/{number}"}
    if pull:
        raw["pull_request"] = {"url": "https://example.invalid"}
    return raw


class IssuesSince(unittest.TestCase):
    def test_lists_everything_above_the_number_oldest_first(self):
        fake = FakeRun({gh_get(page_path(1)): [item(13, pull=True), item(12, state="closed"), item(10), item(9)]})
        code, out, _ = run_main(piece, ["--after", "10", "--repo", "owner/repo"], fake)
        self.assertEqual(code, 0)
        found = records(out)
        self.assertEqual([r["number"] for r in found], [12, 13])
        self.assertEqual([r["kind"] for r in found], ["issue", "pr"])
        self.assertEqual(found[0]["state"], "closed")

    def test_reads_the_next_page_only_when_needed(self):
        first = [item(n) for n in range(300, 200, -1)]
        fake = FakeRun({gh_get(page_path(1)): first, gh_get(page_path(2)): [item(200), item(199)]})
        code, out, _ = run_main(piece, ["--after", "199", "--repo", "owner/repo"], fake)
        self.assertEqual(len(records(out)), 101)
        self.assertFalse(fake.called(*gh_get(page_path(3))))

    def test_max_pages_stops_the_listing(self):
        first = [item(n) for n in range(300, 200, -1)]
        fake = FakeRun({gh_get(page_path(1)): first})
        code, out, _ = run_main(piece, ["--after", "1", "--max-pages", "1", "--repo", "owner/repo"], fake)
        self.assertEqual(len(records(out)), 100)

    def test_nothing_new(self):
        fake = FakeRun({gh_get(page_path(1)): [item(5)]})
        code, out, _ = run_main(piece, ["--after", "5", "--repo", "owner/repo", "--format", "text"], fake)
        self.assertEqual(code, 0)
        self.assertIn("nothing new after #5", out)


if __name__ == "__main__":
    unittest.main()
