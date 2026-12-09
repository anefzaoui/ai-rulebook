"""Tests for claims-list and claims-check: a description becomes numbered claims, and a filled list
passes only when every claim is answered (FAIL and NOT CHECKED with a reason) and none is missing."""
import os
import shutil
import tempfile
import unittest

from helpers import FakeRun, gh_get, load_piece, records, run_main

claims_list = load_piece("claims-list")
claims_check = load_piece("claims-check")
HEAD = "a" * 40

BODY = """## Summary

Downloads now resume after a restart. It is about 30 % faster on large files.
Also works on Linux and macOS.

<!-- template hint: say what you tested -->
```text
cargo test
```
![after](https://example.com/after.png)

- [x] Tests pass on Windows
- Thanks for the review!
- Does this need a doc?

| Case | Before | After |
|---|---|---|
| 1 GB file | 40 s | 28 s |

Verified: tested on Windows 11.
"""


class ClaimsList(unittest.TestCase):
    def test_sentences_that_claim_something_become_numbered_claims(self):
        claims = claims_list.claims_of(BODY)
        self.assertEqual(claims, ["Downloads now resume after a restart.", "It is about 30 % faster on large files.",
                                  "Also works on Linux and macOS.", "Tests pass on Windows",
                                  "1 GB file; 40 s; 28 s", "Verified: tested on Windows 11."])

    def test_all_lists_every_sentence(self):
        self.assertIn("Case; Before; After", claims_list.claims_of(BODY, every_sentence=True))

    def test_text_is_a_checklist_with_the_head(self):
        fake = FakeRun({gh_get("repos/owner/repo/pulls/5"): {"body": BODY, "head": {"sha": HEAD}}})
        code, out, _ = run_main(claims_list, ["5", "--repo", "owner/repo", "--format", "text"], fake)
        self.assertEqual(code, 0)
        self.assertIn(f"# Claims to verify: pull request #5\nHead: {HEAD}\nThis list has 6 claims.", out)
        self.assertIn("3. Also works on Linux and macOS.\n   - Result:\n   - Reason:\n", out)

    def test_jsonl_is_one_record_per_claim(self):
        fake = FakeRun({gh_get("repos/owner/repo/pulls/5"): {"body": "Fixes the crash.", "head": {"sha": HEAD}}})
        code, out, _ = run_main(claims_list, ["5", "--repo", "owner/repo"], fake)
        self.assertEqual(records(out), [{"n": 1, "claim": "Fixes the crash."}])


class ClaimsCheck(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")

    def tearDown(self):
        shutil.rmtree(self.folder)

    def checklist(self, answers, count=None, head=HEAD[:12]):
        lines = ["# Claims to verify: pull request #5", f"Head: {head}",
                 f"This list has {len(answers) if count is None else count} claims. Write PASS ...", ""]
        for number, (result, reason) in enumerate(answers, start=1):
            lines += [f"{number}. Claim {number}.", f"   - Result: {result}", f"   - Reason: {reason}", ""]
        path = os.path.join(self.folder, "claims.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines))
        return path

    def check(self, path, *argv):
        return run_main(claims_check, [path] + list(argv))

    def test_a_complete_list_passes_and_writes_a_stamp(self):
        path = self.checklist([("PASS", ""), ("**pass**", ""), ("NOT CHECKED", "no macOS machine")])
        code, out, _ = self.check(path, "--head", HEAD, "--format", "stamp")
        self.assertEqual(code, 0)
        self.assertEqual(out, f"Verified: claims 1-2 of the description, at {HEAD[:12]}.\n"
                              "Not verified: claim 3 (NOT CHECKED: no macOS machine).\n")

    def test_unanswered_and_reasonless_claims_are_refused(self):
        path = self.checklist([("PASS", ""), ("", ""), ("NOT CHECKED", ""), ("maybe", "")])
        code, out, _ = self.check(path)
        self.assertEqual(code, 1)
        problems = records(out)[0]["problems"]
        self.assertEqual(problems, ["claim 2: Result is empty; write PASS, FAIL or NOT CHECKED",
                                    "claim 3: NOT CHECKED needs a Reason",
                                    "claim 4: Result is MAYBE; write PASS, FAIL or NOT CHECKED"])

    def test_a_deleted_claim_is_caught_by_the_count(self):
        path = self.checklist([("PASS", "")], count=2)
        code, out, _ = self.check(path)
        self.assertEqual(code, 1)
        self.assertIn("a claim was deleted", records(out)[0]["problems"][0])

    def test_a_fail_refuses_unless_allowed_and_is_then_stamped(self):
        path = self.checklist([("PASS", ""), ("FAIL", "still slow on 4 GB files")])
        self.assertEqual(self.check(path)[0], 1)
        code, out, _ = self.check(path, "--allow-fail", "--format", "stamp")
        self.assertEqual(code, 0)
        self.assertIn("Failed: claim 2 (still slow on 4 GB files).", out)
        self.assertIn("Not verified: none.", out)

    def test_another_head_is_refused_and_no_stamp_is_printed(self):
        path = self.checklist([("PASS", "")])
        code, out, err = self.check(path, "--head", "b" * 40, "--format", "stamp")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("not for bbbb", err)

    def test_a_file_that_is_not_a_checklist_fails(self):
        path = os.path.join(self.folder, "other.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("hello\n")
        self.assertEqual(self.check(path)[0], 4)


if __name__ == "__main__":
    unittest.main()
