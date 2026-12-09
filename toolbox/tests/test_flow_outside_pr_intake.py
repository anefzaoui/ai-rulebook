"""Tests for the outside-pr-intake flow. Its pieces are faked by name (no gh, no network, no waiting);
the checklist, intake and stamp files are real, in a temporary folder."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from helpers import lines_of, load_flow, records, run_main
from lib import common

intake = load_flow("outside-pr-intake")
HEAD, LATER = "a" * 40, "b" * 40


class FakePieces:
    """Answers run_piece(name, args, stdin) from a table; remembers every call."""

    def __init__(self, head=HEAD, moved=False, verdict="green"):
        self.calls = []
        self.answers = {
            "pr-head": (0, lines_of([{"number": 7, "state": "open", "draft": False, "head": head, "branch": "topic",
                                      "head_repo": "contrib/repo", "base": "main", "mergeable": True,
                                      "title": "Add a button"}])),
            "pr-files": (0, lines_of([{"path": "ui/button.rs", "added": 30, "deleted": 2}])),
            "files-by-kind": (0, lines_of([{"path": "ui/button.rs", "kind": "code"}])),
            "review-checks": (0, lines_of([{"section": "UI", "triggered_by": ["ui/button.rs"],
                                            "items": ["Screenshots in light and dark."], "found": True}])),
            "heads-moved": (1 if moved else 0, lines_of([{"number": 7, "pinned": HEAD, "head": LATER if moved else HEAD,
                                                          "state": "open", "moved": moved}])),
            # The real piece answers in sentences, not records.
            "ci-approve-for-commit": (0, "would approve run 11 CI on aaaaaaaaaaaa. Add --apply to do it.\n"),
            "ci-runs-for-commit": (0, lines_of([{"id": 11}])),
            "ci-verdict": (0 if verdict == "green" else 1, lines_of([{"verdict": verdict, "sha": HEAD}])),
            "ci-wait": (0 if verdict == "green" else 1, lines_of([{"verdict": verdict, "sha": HEAD}])),
            "stamp-from-pr-body": (0, "Verified: tested by the author. Reviewed at aaaaaaaaaaaa.\nNot verified: macOS.\n"),
        }

    def __call__(self, name, args, stdin_text=None):
        self.calls.append((name, list(args), stdin_text))
        code, out = self.answers[name]
        if name in ("files-by-kind", "review-checks") and "--format" in args:
            return code, "TEXT of " + name + "\n"
        return code, out

    def names(self):
        return [call[0] for call in self.calls]

    def args_of(self, name):
        return [call[1] for call in self.calls if call[0] == name]


class OutsidePrIntake(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.out = os.path.join(self.folder, "runs")

    def tearDown(self):
        shutil.rmtree(self.folder)

    def run_flow(self, pieces, *argv):
        base = ["7", "--out", self.out, "--checks-config-from-base", "tools/map.json", "--repo", "owner/repo"]
        with mock.patch.object(common, "run_piece", pieces):
            code, out, err = run_main(intake, base + list(argv))
        return code, records(out), err

    def path(self, name):
        return os.path.join(self.out, f"7-{name}")

    def events(self, out):
        return [record["event"] for record in out]

    def test_intake_dry_run_prints_the_checklist_and_writes_nothing(self):
        pieces = FakePieces()
        code, out, err = self.run_flow(pieces)
        self.assertEqual(code, 0)
        self.assertEqual(self.events(out), ["pull-request", "shape", "checks", "checklist"])
        self.assertEqual(out[1]["kinds"], {"code": 1})
        self.assertIn(f"Review this commit, and only this one: `{HEAD}`", err)
        self.assertIn("TEXT of review-checks", err)
        self.assertFalse(os.path.exists(self.out))
        # The checks are read from the default branch's copy, never from the pull request.
        self.assertIn("--config-from-base", pieces.args_of("review-checks")[0])

    def test_intake_apply_writes_the_checklist_and_pins_the_head(self):
        code, out, _ = self.run_flow(FakePieces(), "--apply", "--log", os.path.join(self.folder, "intake.log"))
        self.assertEqual(code, 0)
        with open(self.path("intake.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["head"], HEAD)
        with open(self.path("checklist.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn(f"--approve-reviewed {HEAD} --apply", text)

    def test_after_review_approves_ci_for_that_commit_only_and_drafts_the_stamp(self):
        self.run_flow(FakePieces(), "--apply")
        pieces = FakePieces()
        code, out, _ = self.run_flow(pieces, "--approve-reviewed", HEAD, "--apply", "--expect", "CI")
        self.assertEqual(code, 0)
        self.assertEqual(self.events(out), ["ci-approval", "ci-verdict", "stamp-draft", "handed-over"])
        self.assertEqual(pieces.args_of("ci-approve-for-commit"), [[HEAD, "--repo", "owner/repo", "--apply"]])
        self.assertEqual(out[0]["lines"], ["would approve run 11 CI on aaaaaaaaaaaa. Add --apply to do it."])
        self.assertIn("ci-wait", pieces.names())
        self.assertIn("--expect", pieces.args_of("ci-wait")[0])
        with open(self.path("stamp.md"), encoding="utf-8") as handle:
            self.assertTrue(handle.read().startswith("Verified:"))
        self.assertNotIn("merge-at-commit", pieces.names())  # it never merges
        self.assertIn(f"recipes/merge-pinned.sh 7 {HEAD}", out[-1]["next"])

    def test_after_review_dry_run_approves_nothing_and_looks_once(self):
        self.run_flow(FakePieces(), "--apply")
        pieces = FakePieces()
        code, out, _ = self.run_flow(pieces, "--approve-reviewed", HEAD)
        self.assertEqual(code, 0)
        self.assertNotIn("--apply", pieces.args_of("ci-approve-for-commit")[0])
        self.assertNotIn("ci-wait", pieces.names())
        self.assertIn("ci-verdict", pieces.names())
        self.assertFalse(os.path.exists(self.path("stamp.md")))

    def test_a_commit_other_than_the_pinned_one_is_refused(self):
        self.run_flow(FakePieces(), "--apply")
        pieces = FakePieces()
        code, out, _ = self.run_flow(pieces, "--approve-reviewed", LATER, "--apply")
        self.assertEqual(code, 1)
        self.assertEqual(self.events(out), ["refused"])
        self.assertEqual(pieces.calls, [])

    def test_no_intake_no_approval(self):
        code, out, _ = self.run_flow(FakePieces(), "--approve-reviewed", HEAD, "--apply")
        self.assertEqual(code, 1)
        self.assertEqual(self.events(out), ["refused"])

    def test_a_moved_head_stops_before_any_approval(self):
        self.run_flow(FakePieces(), "--apply")
        pieces = FakePieces(moved=True)
        code, out, _ = self.run_flow(pieces, "--approve-reviewed", HEAD, "--apply")
        self.assertEqual(code, 1)
        self.assertEqual(self.events(out), ["head-moved"])
        self.assertNotIn("ci-approve-for-commit", pieces.names())

    def test_red_ci_is_a_no_and_still_drafts_the_stamp(self):
        self.run_flow(FakePieces(), "--apply")
        code, out, _ = self.run_flow(FakePieces(verdict="red"), "--approve-reviewed", HEAD, "--apply")
        self.assertEqual(code, 1)
        self.assertEqual(out[1]["verdict"], "red")
        self.assertTrue(os.path.exists(self.path("stamp.md")))

    def test_a_short_sha_is_a_usage_error(self):
        code, _, _ = self.run_flow(FakePieces(), "--approve-reviewed", "abc123")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
