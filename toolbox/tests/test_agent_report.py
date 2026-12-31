"""Tests for report.py and the loop's report check: the fields a role's report format names, the one
nudge when they are missing, JSON lines, the summary's score, and what the transcript records."""
import json
import os
import unittest

from agent_testkit import AgentCase, final, tool_calls

import report  # noqa: E402

BRIEF = """You are a tester. Do the work.

Report, in this format:
- Task (one line); the link.
- Evidence: the real output,
  line by line.
- A table: item, verdict.
- For lists: the file path.
- Hand-over: the exact command.
- Verified: <how>. Not verified: <what, why>.

That is all."""


class Fields(unittest.TestCase):
    def test_labels_under_the_report_line_plus_verified_and_not_verified(self):
        self.assertEqual(report.fields_of(BRIEF), ["Evidence", "Hand-over", "Verified", "Not verified"])
        self.assertEqual(report.fields_of(BRIEF.replace("in this format", "in this shape")),
                         ["Evidence", "Hand-over", "Verified", "Not verified"])
        self.assertEqual(report.fields_of("You are a tester.\n- Evidence: x"), [])  # no "Report ...:" line
        self.assertEqual(report.parse_list(" A, B,,a "), ["A", "B"])

    def test_not_verified_does_not_stand_in_for_verified(self):
        check = report.AnswerCheck(["Verified", "Not verified"])
        self.assertEqual(check.missing_fields("Done.\nNot verified: the release."), ["Verified"])
        self.assertEqual(check.missing_fields("**Verified:** tests. Not verified: the release."), [])
        self.assertEqual(check.missing_fields("## Verified\ntests\n## Not verified\nnone"), [])
        self.assertEqual(check.missing_fields("I verified it and it was not verified elsewhere."),
                         ["Verified", "Not verified"])

    def test_json_lines_and_citations(self):
        check = report.AnswerCheck(jsonl_keys=["path", "line"])
        answer = '```json\n{"path": "a", "line": 1}\n{"path": "b"}\nnot json\n```'
        self.assertEqual(check.problems(answer), ["line 3 lacks line", "line 4 is not JSON"])
        self.assertEqual(check.score(answer), ["JSON lines: 1/3"])
        cites = report.AnswerCheck(chunk_ids=["chunk-0001", "chunk-0002"])
        self.assertEqual(cites.problems("See chunk-0002 and chunk-0009."),
                         ["it cites chunk ids that are not in the input: chunk-0009"])
        self.assertEqual(cites.problems("Nothing cited."), ["it cites no chunk id (like chunk-0001)"])
        self.assertEqual(cites.score("chunk-0001, chunk-0002"), ["chunks cited: 2/2"])


class TheLoop(AgentCase):
    def test_one_nudge_names_the_missing_fields_then_the_answer_is_taken(self):
        self.script(final("All good."), final("Evidence: none.\nStill short."))
        code, reason, text, totals = self.run_in_process(answer_check=report.AnswerCheck(["Evidence", "Verified"]))
        self.assertEqual((code, reason, text), (0, "answered", "Evidence: none.\nStill short."))
        self.assertEqual(len(self.server.requests), 2)  # one nudge only: never refused
        nudge = self.server.requests[1]["body"]["messages"][-1]["content"]
        self.assertIn("missing report parts: Evidence, Verified", nudge)
        self.assertEqual((totals.report_nudges, totals.checks), (1, ["report: 1/2 fields"]))
        self.assertIn("report: 1/2 fields, 1 report nudge(s)", totals.summary("answered"))

    def test_the_report_nudge_is_apart_from_the_announce_nudges(self):
        self.script(final("I will read it."), final("I'll look."), final("Plain."), final("Evidence: x"))
        code, _, text, totals = self.run_in_process(answer_check=report.AnswerCheck(["Evidence"]))
        self.assertEqual((code, text, totals.steps, totals.checks), (0, "Evidence: x", 4, ["report: 1/1 fields"]))

    def test_a_role_brings_its_fields_and_the_transcript_records_what_was_missing(self):
        rulebook = os.path.join(self.root, "rulebook")
        os.makedirs(os.path.join(rulebook, "agents", "roles"))
        self.write(os.path.join(rulebook, "agents", "roles", "tester.md"),
                   "# Tester\n\n> A fake row.\n\n## The prompt\n\n```text\n" + BRIEF + "\n```\n")
        self.script(tool_calls(("list_dir", {})), final("Verified: listed."),
                    final("Evidence: notes.txt\nHand-over: none\nVerified: listed.\nNot verified: nothing."))
        code, out, err = self.run_agent("--rulebook", rulebook, "--role", "tester", "--transcript", "run.jsonl", task=None)
        self.assertEqual(code, 0, err)
        self.assertIn("report: 4/4 fields, 1 report nudge(s)", err)
        with open(os.path.join(self.workspace, "run.jsonl"), encoding="utf-8") as handle:
            records = [json.loads(line) for line in handle]
        self.assertEqual([r.get("report_missing") for r in records if r["role"] == "assistant"],
                         [None, ["missing report parts: Evidence, Hand-over, Not verified"], None])

    def test_report_fields_and_answer_jsonl_on_a_plain_task(self):
        self.script(final('{"path": "a"}'))
        code, out, err = self.run_agent("--report-fields", "Summary", "--answer-jsonl", "path")
        self.assertEqual(code, 0, err)
        self.assertIn("report: 0/1 fields, JSON lines: 1/1, 1 report nudge(s)", err)


if __name__ == "__main__":
    unittest.main()
