"""Tests for parity-diff, and for the migration-parity recipe that runs it with boot-drift.

Inventories come from fixtures/parity-diff/ or are written to a temporary folder. No network; the
recipe runs with the `sh` on PATH (skipped when there is none)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import TOOLBOX, load_piece, records, run_main

parity = load_piece("parity-diff")
FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "parity-diff")
OLD, NEW = os.path.join(FIXTURES, "old.jsonl"), os.path.join(FIXTURES, "new.jsonl")
SH = shutil.which("sh")
RECIPE = os.path.join(TOOLBOX, "recipes", "migration-parity.sh")


class Inventories(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, self.folder)

    def write(self, name, items):
        """A JSON Lines inventory from (kind, key, value) triples, or raw text."""
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            if isinstance(items, str):
                handle.write(items)
            else:
                for kind, key, value in items:
                    handle.write(json.dumps({"label": name, "kind": kind, "key": key, "value": value}) + "\n")
        return path

    def diff(self, old, new, *options):
        code, out, err = run_main(parity, [old, new] + list(options))
        found = records(out)
        return code, [item for item in found if "summary" not in item], found[-1] if found else None, err


class Compare(Inventories):
    def test_a_missing_subfolder_shows_although_the_totals_match(self):
        code, found, summary, _ = self.diff(OLD, NEW)
        self.assertEqual(code, 1)
        verdicts = {(item["kind"], item["key"]): item["verdict"] for item in found}
        self.assertEqual(verdicts[("maildir", "/var/vmail/example.org/user-1/.Archive.2024")], "missing")
        self.assertNotIn(("maildir", "/var/vmail"), verdicts)           # the totals agree
        self.assertEqual(verdicts[("rows", "mysql:shop.orders")], "short")
        self.assertEqual(verdicts[("sockets", "tcp 127.0.0.1:9100")], "extra")
        self.assertEqual(verdicts[("pm2", "app-user/app-1")], "differs")
        self.assertEqual(summary["old"], "host-a")
        self.assertEqual(summary["summary"]["maildir"], {"equal": 2, "differ": 2, "within_rules": 0})
        self.assertEqual(summary["differ"], len(found))

    def test_equal_inventories_exit_0(self):
        code, found, summary, _ = self.diff(OLD, OLD)
        self.assertEqual((code, found), (0, []))
        self.assertEqual(summary["equal"], 23)

    def test_rules(self):
        old = self.write("old", [("bytes", "a", 1000), ("rows", "t", 10), ("rows", "u", 10), ("files", "f", 5)])
        new = self.write("new", [("bytes", "a", 1015), ("rows", "t", 12), ("rows", "u", 9), ("rows", "v", 1),
                                 ("files", "f", 6)])
        code, found, summary, _ = self.diff(old, new, "--rule", "bytes=within:2%", "--rule", "rows=at-least")
        self.assertEqual(code, 1)
        self.assertEqual([(item["key"], item["verdict"]) for item in found], [("f", "differs"), ("u", "short")])
        self.assertEqual(summary["within_rules"], 3)   # a within 2%, t larger, v extra under at-least
        code, found, _, _ = self.diff(old, new, "--rule", "bytes=within:1%")
        self.assertIn(("a", "differs"), [(item["key"], item["verdict"]) for item in found])

    def test_ignore_and_map(self):
        old = self.write("old", [("maildir", "/var/vmail/x/.Sent", 3), ("files", "/srv/app/cache", 900)])
        new = self.write("new", [("maildir", "/srv/mail/x/.Sent", 3)])
        code, found, summary, _ = self.diff(old, new, "--map", "/var/vmail=/srv/mail", "--ignore", "*/cache")
        self.assertEqual((code, found), (0, []))
        self.assertEqual((summary["equal"], summary["ignored"]), (1, 1))

    def test_tsv_and_json_numbers_compare_equal(self):
        old = self.write("old.tsv", "# made by hand\nrows\tpg:books.public.invoices\t900\n")
        new = self.write("new", [("rows", "pg:books.public.invoices", 900)])
        code, found, _, _ = self.diff(old, new)
        self.assertEqual((code, found), (0, []))

    def test_text_output(self):
        code, out, _ = run_main(parity, [os.path.join(FIXTURES, "old.tsv"), os.path.join(FIXTURES, "new.tsv"),
                                         "--format", "text"])
        self.assertEqual(code, 1)
        self.assertIn("short    rows             pg:books.public.payments  old 310  new 305  (-5)", out)
        self.assertTrue(out.rstrip().endswith("1 items equal, 1 differ"))


class BadInput(Inventories):
    def test_bad_input_is_exit_4(self):
        good = self.write("good", [("rows", "t", 1)])
        cases = {"not JSON": "{oops\n", "no tabs": "rows t 1\n", "empty": "\n# nothing\n",
                 "twice": "rows\tt\t1\nrows\tt\t2\n"}
        for name, text in cases.items():
            with self.subTest(case=name):
                code, _, _, err = self.diff(self.write(name, text), good)
                self.assertEqual(code, 4)
                self.assertIn("error:", err)
        code, _, _, err = self.diff(os.path.join(self.folder, "nope"), good)
        self.assertEqual(code, 4)

    def test_bad_rule_is_exit_2(self):
        good = self.write("good", [("rows", "t", 1)])
        for rule in ("rows=most", "rows=within:5", "=exact"):
            with self.subTest(rule=rule):
                code, _, _, _ = self.diff(good, good, "--rule", rule)
                self.assertEqual(code, 2)


def run_recipe(*args, boot_ignore=None):
    env = dict(os.environ, PYTHON=sys.executable)
    env.pop("BOOT_IGNORE", None)
    if boot_ignore is not None:
        env["BOOT_IGNORE"] = boot_ignore
    done = subprocess.run([SH, RECIPE] + list(args), env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False)
    return done.returncode, done.stdout, done.stderr


@unittest.skipIf(SH is None, "no POSIX sh on PATH")
class Recipe(Inventories):
    def test_parity_then_boot_drift_on_both_servers(self):
        code, out, err = run_recipe(OLD, NEW, "--rule", "bytes=within:1%")
        self.assertEqual(code, 1, err)
        parts = out.split("== ")
        self.assertTrue(parts[1].startswith("parity:"))
        self.assertIn("missing  maildir", parts[1])
        self.assertIn("(2 within the rules)", parts[1])                      # options reach parity-diff
        self.assertTrue(parts[2].startswith("boot drift on the old server"))
        self.assertIn("unit app-worker.service: now inactive, at boot starts", parts[2])
        self.assertIn("container app-web: now exited, at boot starts", parts[2])
        self.assertTrue(parts[3].startswith("boot drift on the new server"))
        self.assertIn("pm2 app-user/app-1: now online, at boot not restored", parts[3])

    def test_equal_and_clean_is_exit_0(self):
        inventory = self.write("same", [("units", "nginx.service", "active enabled"), ("rows", "t", 3)])
        code, out, err = run_recipe(inventory, inventory)
        self.assertEqual(code, 0, out + err)
        self.assertIn("2 items equal, 0 differ", out)
        self.assertIn("clean: what runs now is what starts at boot", out)

    def test_boot_ignore_and_usage(self):
        inventory = self.write("same", [("units", "e2scrub_reap.service", "inactive enabled")])
        code, out, _ = run_recipe(inventory, inventory, boot_ignore="e2scrub*")
        self.assertEqual(code, 0, out)
        code, _, err = run_recipe(inventory)
        self.assertEqual(code, 2)
        code, out, _ = run_recipe("--help")
        self.assertEqual(code, 0)
        self.assertIn("BOOT_IGNORE", out)
        code, _, err = run_recipe(inventory, os.path.join(self.folder, "nope"))
        self.assertEqual(code, 4)
        self.assertIn("cannot read", err)


if __name__ == "__main__":
    unittest.main()
