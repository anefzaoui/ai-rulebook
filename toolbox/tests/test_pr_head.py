"""Tests for pr-head. GitHub and git are faked (helpers.FakeRun); no network."""
import unittest

from helpers import FakeRun, fake_pull as pull, gh_get, load_piece, records, run_main

SHA_A = "a" * 40
SHA_B = "b" * 40

pr_head = load_piece("pr-head")


class PrHead(unittest.TestCase):
    def test_states_and_fields(self):
        fake = FakeRun({gh_get("repos/owner/repo/pulls/1"): pull(1, SHA_A),
                        gh_get("repos/owner/repo/pulls/2"): pull(2, SHA_B, state="closed", merged=True)})
        code, out, _ = run_main(pr_head, ["1", "2", "--repo", "owner/repo"], fake)
        got = records(out)
        self.assertEqual([(r["number"], r["state"], r["head"]) for r in got],
                         [(1, "open", SHA_A), (2, "merged", SHA_B)])

    def test_numbers_from_standard_input(self):
        fake = FakeRun({gh_get("repos/owner/repo/pulls/5"): pull(5, SHA_A)})
        code, out, _ = run_main(pr_head, ["--repo", "owner/repo"], fake, stdin_text='{"number": 5}\n')
        self.assertEqual(records(out)[0]["number"], 5)


if __name__ == "__main__":
    unittest.main()
