"""Tests for roles.py, with a fake row in a temporary rulebook folder (and the real rulebook's list)."""
import json
import os
import subprocess
import sys
import unittest

from agent_testkit import AGENT, AgentCase, final

import prompt  # noqa: E402


class Roles(AgentCase):
    def setUp(self):
        super().setUp()
        self.rulebook = os.path.join(self.root, "rulebook")
        roles = os.path.join(self.rulebook, "agents", "roles")
        os.makedirs(roles)
        self.write(os.path.join(roles, "test-row.md"), "# Test row\n\n> A fake row for tests.\n\n"
                   "## What the coordinator fills in\n\n```text\nnot this {OTHER}\n```\n\n## The prompt\n\n"
                   "```text\nYou are a tester. Find {GOAL} in {WORKSPACE}.\n```\n\n## Tools\n\n```text\nnor this\n```\n")
        self.write(os.path.join(roles, "_TEMPLATE.md"), "# <Role name>\n\n> <One sentence>\n")
        self.write(os.path.join(self.rulebook, "agents", "voice.md"), "# Voice\n\n```text\nWrite terse.\n```\n")
        self.slots = os.path.join(self.root, "slots.json")
        self.write(self.slots, json.dumps({"WORKSPACE": "the workspace", "UNUSED": "fine"}))

    def role(self, *extra):
        return self.run_agent("--rulebook", self.rulebook, "--role", "test-row", *extra, task=None)

    def test_a_role_prompt_with_its_slots_filled(self):
        self.script(final("ok"))
        code, _, err = self.role("--slots", self.slots, "--slot", "GOAL=bugs {WORKSPACE}")
        self.assertEqual(code, 0, err)
        messages = self.server.requests[0]["body"]["messages"]
        # The safety prompt stays on top; common.md is absent and skipped; a value is never filled again.
        self.assertEqual(messages[0]["content"], prompt.SAFETY + "\n\nYour brief: the role you take on.\n"
                         "You are a tester. Find bugs {WORKSPACE} in the workspace.\n\nWrite terse.")
        self.assertEqual(messages[1]["content"], prompt.DEFAULT_TASK)

    def test_common_rules_go_between_the_row_and_the_voice(self):
        self.write(os.path.join(self.rulebook, "agents", "common.md"), "# Common\n\n```text\nShared rules.\n```\n")
        self.script(final("ok"))
        self.assertEqual(self.role("--slots", self.slots, "--slot", "GOAL=x")[0], 0)
        self.assertTrue(self.server.requests[0]["body"]["messages"][0]["content"].endswith(
            "in the workspace.\n\nShared rules.\n\nWrite terse."))

    def test_an_unfilled_slot_is_refused_before_any_request(self):
        self.script(final("never asked"))
        code, _, err = self.role("--slot", "GOAL=bugs")
        self.assertEqual(code, 2)
        self.assertIn("unfilled slots: {WORKSPACE}", err)
        self.assertEqual(self.server.requests, [])

    def test_a_slot_with_a_control_character_is_refused(self):
        for value in ("bugs\x1b[2J", "bugs\u202e"):
            with self.subTest(repr(value)):
                code, _, err = self.role("--slots", self.slots, "--slot", "GOAL=" + value)
                self.assertEqual(code, 2)
                self.assertIn("slot GOAL: the value holds a control or invisible character", err)

    def test_an_unknown_role_is_refused(self):
        code, _, err = self.run_agent("--rulebook", self.rulebook, "--role", "../roles/x")
        self.assertEqual(code, 2)
        self.assertIn("a role's name is lower case letters, digits and -", err)

    def test_only_the_slot_tables_names_are_slots(self):
        # The proof of the fix in roles.listed_slots: a row whose prose names {DONE_WHEN} and {TIME}
        # (slots of other rows) while its own table lists only {OWNER}. Without the fix, {DONE_WHEN}
        # counts as unfilled (exit 2) and --slot TIME=... rewrites the prose; with it, the prose stays.
        # The real coordinator row no longer holds such prose, so this synthetic row is what keeps it.
        self.write(os.path.join(self.rulebook, "agents", "roles", "lead.md"),
                   "# Lead\n\n> A fake lead.\n\n## What the coordinator works from\n\n| Slot | What goes there |\n"
                   "|---|---|\n| `{OWNER}` | Who the work is for |\n\n## The prompt\n\n```text\nYou work for {OWNER}. "
                   "Fill {DONE_WHEN} and {TIME} in every brief.\n```\n")
        self.script(final("ok"))
        code, _, err = self.run_agent("--rulebook", self.rulebook, "--role", "lead", "--slot", "OWNER=the owner",
                                      "--slot", "TIME=never used", task=None)
        self.assertEqual(code, 0, err)
        self.assertTrue(self.server.requests[0]["body"]["messages"][0]["content"].endswith(
            "You work for the owner. Fill {DONE_WHEN} and {TIME} in every brief.\n\nWrite terse."))
        code, _, err = self.run_agent("--rulebook", self.rulebook, "--role", "lead", task=None)
        self.assertEqual(code, 2)
        self.assertIn("unfilled slots: {OWNER} (", err)  # a listed slot is still required

    def test_the_real_coordinator_builds_with_only_its_tables_slots(self):
        # A smoke test of the real row: it has a slot table, and filling just those names builds its
        # brief. Its prose changed and names no other row's slot now, so this passes with or without
        # the listed-slots fix; test_only_the_slot_tables_names_are_slots above is what proves the fix.
        import agent  # noqa: E402  (the agent's own parts; role_brief makes no request)
        import roles  # noqa: E402
        listed = roles.listed_slots(os.path.join(agent.RULEBOOK, "agents", "roles", "coordinator.md"))
        self.assertTrue(listed)
        brief = roles.role_brief(agent.RULEBOOK, "coordinator",
                                 pairs=[f"{name}=the {name.lower()}" for name in sorted(listed)])
        self.assertIn("the owner", brief)
        self.assertFalse(listed & set(roles.SLOT.findall(brief)))  # every listed slot was filled

    def test_list_roles(self):
        done = subprocess.run([sys.executable, "-I", AGENT, "--list-roles", "--rulebook", self.rulebook],
                              capture_output=True, text=True, encoding="utf-8", check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.split(), ["test-row", "A", "fake", "row", "for", "tests."])

    def test_the_real_rulebook_lists_its_roles(self):
        done = subprocess.run([sys.executable, "-I", AGENT, "--list-roles"], capture_output=True, text=True,
                              encoding="utf-8", check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("web-researcher", done.stdout)


if __name__ == "__main__":
    unittest.main()
