"""Tests for train-holds. GitHub is faked; no network."""
import unittest

from helpers import FakeRun, fake_pull, gh_get, lines_of, load_piece, records, run_main

piece = load_piece("train-holds")
TRAIN = "t" * 40
A, B, C = "a" * 40, "b" * 40, "c" * 40
RECORD = lines_of([{"number": 1, "head": A, "held": True}, {"number": 2, "head": B, "held": True},
                   {"number": 3, "head": C, "held": False, "reason": "conflict"},
                   {"train": "train", "head": TRAIN, "held": [1, 2], "pushed": True}])


def fake(branch_head=TRAIN, pull_two_head=B, compare_two="ahead"):
    return FakeRun({
        gh_get("repos/owner/repo/branches/train"): {"commit": {"sha": branch_head}},
        gh_get(f"repos/owner/repo/compare/{A}...{TRAIN}"): {"status": "ahead"},
        gh_get(f"repos/owner/repo/compare/{B}...{TRAIN}"): {"status": compare_two},
        gh_get("repos/owner/repo/pulls/1"): fake_pull(1, A),
        gh_get("repos/owner/repo/pulls/2"): fake_pull(2, pull_two_head)})


class TrainHolds(unittest.TestCase):
    def test_only_held_and_still_true(self):
        code, out, _ = run_main(piece, ["--repo", "owner/repo"], fake(), RECORD)
        self.assertEqual(code, 0)
        self.assertEqual([r["number"] for r in records(out)], [1, 2])

    def test_a_moved_head_or_a_head_not_in_the_train_is_left_out(self):
        for runner in (fake(pull_two_head=C), fake(compare_two="diverged")):
            code, out, err = run_main(piece, ["--repo", "owner/repo"], runner, RECORD)
            self.assertEqual(code, 1)
            self.assertEqual([r["number"] for r in records(out)], [1])
            self.assertIn("#2: left out", err)

    def test_moved_train_branch_stops_everything(self):
        code, out, _ = run_main(piece, ["--repo", "owner/repo"], fake(branch_head=C), RECORD)
        self.assertEqual((code, out), (1, ""))

    def test_a_train_never_pushed_is_refused(self):
        unpushed = RECORD.replace('"pushed": true', '"pushed": false')
        self.assertEqual(run_main(piece, ["--repo", "owner/repo"], fake(), unpushed)[0], 4)


if __name__ == "__main__":
    unittest.main()
