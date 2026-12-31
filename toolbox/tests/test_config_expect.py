"""Tests for config-expect, and for the server-readiness recipe that runs it with listen-audit,
boot-drift, tls-chain-check and dns-expect. Fixtures are made-up hosts; no network."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import TOOLBOX, load_piece, records, run_main

piece = load_piece("config-expect")
FIXTURES = os.path.join(TOOLBOX, "tests", "fixtures", "config-expect")
READY = os.path.join(TOOLBOX, "tests", "fixtures", "server-readiness")
SSHD_EXPECT = os.path.join(FIXTURES, "sshd.expect")
SH = shutil.which("sh")
RECIPE = os.path.join(TOOLBOX, "recipes", "server-readiness.sh")


def fixture(name):
    return os.path.join(FIXTURES, name)


def verdicts(out):
    return [(r["key"], r["verdict"]) for r in records(out)]


class Reading(unittest.TestCase):
    def test_each_shape_of_line(self):
        text = ("PasswordAuthentication  no\n"
                "net.ipv4.ip_local_port_range = 32768\t60999\n"
                "mydestination =\n"
                "display_errors => STDOUT => Off\n"
                "setenv FOO=bar\n"
                "# a comment\n\n"
                "server {\n"
                "    ssl_protocols TLSv1.2 TLSv1.3;\n"
                "}\n")
        config = piece.read_config(text)
        self.assertEqual(config, {"passwordauthentication": ["no"], "net.ipv4.ip_local_port_range": ["32768 60999"],
                                  "mydestination": [""], "display_errors": ["STDOUT"], "setenv": ["FOO=bar"],
                                  "ssl_protocols": ["TLSv1.2 TLSv1.3"]})

    def test_forced_shapes(self):
        self.assertEqual(piece.read_config("a = b\n", "space"), {"a": ["= b"]})
        self.assertEqual(piece.read_config("a b\nc = d\n", "equals"), {"c": ["d"]})

    def test_expectation_lines(self):
        cases = {"PasswordAuthentication = no": ("passwordauthentication", "=", "no"),
                 "x11forwarding != yes": ("x11forwarding", "!=", "yes"),
                 "a=b": ("a", "=", "b"),
                 "PermitRootLogin ~ ^(no|without-password)$": ("permitrootlogin", "~", "^(no|without-password)$"),
                 "HostKey has /etc/ssh/ssh_host_ed25519_key": ("hostkey", "has", "/etc/ssh/ssh_host_ed25519_key"),
                 "relayhost absent": ("relayhost", "absent", None),
                 "banner exists": ("banner", "exists", None),
                 "mydestination =": ("mydestination", "=", "")}
        for line, want in cases.items():
            with self.subTest(line=line):
                item = piece.parse_expectation(line, "e")
                self.assertEqual((item["key"], item["op"], item["value"]), want)
        for line in ("just-a-key", "a ~ (unclosed"):
            with self.subTest(line=line), self.assertRaises(piece.common.ToolError):
                piece.parse_expectation(line, "e")


class Checks(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, self.folder)

    def write(self, name, text):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_sshd_for_each_user_class(self):
        # The cloud-image case: password logins still on in what sshd really uses, for every class.
        code, out, err = run_main(piece, ["--expect", SSHD_EXPECT, "--label", "admin", fixture("sshd-admin.txt")])
        self.assertEqual(code, 1, err)
        self.assertEqual(verdicts(out), [
            ("passwordauthentication", "differs"), ("kbdinteractiveauthentication", "ok"),
            ("pubkeyauthentication", "ok"), ("permitrootlogin", "ok"), ("x11forwarding", "ok"),
            ("hostkey", "ok"), ("allowtcpforwarding", "ok"), ("authenticationmethods", "differs")])
        first = records(out)[0]
        self.assertEqual(first, {"key": "passwordauthentication", "expected": "= no", "seen": ["yes"],
                                 "verdict": "differs", "why": "the program uses yes, not no."})
        self.assertIn("2 problem(s) (8 expectation(s), label admin, 25 key(s) read)", err)
        _, out, _ = run_main(piece, ["--expect", SSHD_EXPECT, "--label", "deploy", fixture("sshd-deploy.txt")])
        self.assertEqual([k for k, v in verdicts(out) if v != "ok"], ["passwordauthentication"])
        self.assertIn(("permittty", "ok"), verdicts(out))

    def test_sections_need_a_label_that_exists(self):
        for argv in ([], ["--label", "nobody"]):
            with self.subTest(argv=argv):
                code, _, err = run_main(piece, ["--expect", SSHD_EXPECT] + argv + [fixture("sshd-admin.txt")])
                self.assertEqual(code, 2)
                self.assertIn("admin, deploy", err)

    def test_a_section_for_several_labels(self):
        expect = self.write("e.expect", "a = 1\n[x, y]\nb = 2\n[z]\nc = 3\n")
        config = self.write("c.txt", "a 1\nb 2\n")
        for label, keys in (("x", ["a", "b"]), ("y", ["a", "b"]), ("z", ["a", "c"])):
            with self.subTest(label=label):
                _, out, _ = run_main(piece, ["--expect", expect, "--label", label, config])
                self.assertEqual([r["key"] for r in records(out)], keys)

    def test_postconf_and_php(self):
        code, out, _ = run_main(piece, ["--expect", fixture("postconf.expect"), fixture("postconf.txt")])
        self.assertEqual(code, 1)
        self.assertEqual([k for k, v in verdicts(out) if v != "ok"], ["smtpd_tls_cert_file"])
        self.assertIn(("relayhost", "ok"), verdicts(out))
        with open(fixture("php.txt"), encoding="utf-8") as handle:
            php = handle.read()
        code, out, _ = run_main(piece, ["--expect", fixture("php.expect"), "--format", "text"], stdin_text=php)
        self.assertEqual(code, 1)
        lines = out.splitlines()
        self.assertEqual(lines[0], "ok         allow_url_include = off  seen Off  as expected.")
        self.assertTrue(lines[1].startswith("differs    display_errors = off  seen STDOUT  "))

    def test_every_operator(self):
        config = self.write("c.txt", "hostkey /k1\nhostkey /k2\nport 22\nx11forwarding no\n")
        expect = self.write("e.expect", "port = 22\nport != 2222\nport ~ ^[0-9]+$\nhostkey has /k2\n"
                                        "hostkey = /k1\nhostkey ~ ^/k\nbanner exists\nbanner absent\n"
                                        "x11forwarding != NO\nmissing = 1\nmissing != 1\n")
        code, out, _ = run_main(piece, ["--expect", expect, config])
        self.assertEqual(code, 1)
        self.assertEqual([r["verdict"] for r in records(out)],
                         ["ok", "ok", "ok", "ok", "differs", "ok", "missing", "ok", "differs", "missing", "ok"])
        self.assertIn("1 of its 2 occurrences", records(out)[4]["why"])

    def test_all_clean_and_bad_input(self):
        config = self.write("c.txt", "port 22\n")
        expect = self.write("e.expect", "Port = 22\n")
        code, out, err = run_main(piece, ["--expect", expect, config])
        self.assertEqual((code, verdicts(out)), (0, [("port", "ok")]))
        self.assertIn("nothing found (1 expectation(s), 1 key(s) read)", err)
        bad = self.write("bad.expect", "port is 22\n")
        self.assertEqual(run_main(piece, ["--expect", bad, config])[0], 4)
        self.assertEqual(run_main(piece, ["--expect", os.path.join(self.folder, "none"), config])[0], 4)
        self.assertEqual(run_main(piece, ["--expect", expect, os.path.join(self.folder, "none")])[0], 4)
        self.assertEqual(run_main(piece, [config])[0], 2)

    def test_help_works(self):
        code, out, _ = run_main(piece, ["--help"])
        self.assertEqual(code, 0)
        self.assertIn("Exit codes", out)


def run_recipe(*args, cwd=None, **settings):
    env = dict(os.environ, PYTHON=sys.executable)
    for name in ("NOW", "MIN_DAYS", "LOCAL_MX_NAMES", "BOOT_IGNORE"):
        env.pop(name, None)
    env.update(settings)
    done = subprocess.run([SH, RECIPE] + list(args), env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False, cwd=cwd)
    return done.returncode, done.stdout, done.stderr


@unittest.skipIf(SH is None, "no POSIX sh on PATH")
class Recipe(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, self.folder)

    def test_the_fixture_server(self):
        code, out, err = run_recipe(READY, NOW="2026-12-31", LOCAL_MX_NAMES="mail.example.org")
        self.assertEqual(code, 1, out + err)
        steps = [part.split("\n", 1)[0] for part in out.split("== ")[1:]]
        self.assertEqual(steps, ["listen-audit: inventory.jsonl against allow.txt", "boot-drift: inventory.jsonl",
                                 "config-expect: sshd-admin.txt against sshd.expect [admin]",
                                 "config-expect: sshd-deploy.txt against sshd.expect [deploy]",
                                 "tls-chain-check: 2 file(s), --min-days 14", "dns-expect: dns.txt against dns.expect",
                                 "summary"])
        self.assertIn("wider-than-allowed: 0.0.0.0:6379/tcp redis-server", out)
        self.assertIn("unit app-api.service", out)
        self.assertIn("fail    smtp.example.org  verify 21", out)
        summary = out.split("== summary\n", 1)[1]
        self.assertEqual(summary.splitlines(), [
            "  FOUND  listen-audit", "  FOUND  boot-drift", "  clean  config-expect sshd-admin.txt",
            "  clean  config-expect sshd-deploy.txt", "  FOUND  tls-chain-check", "  clean  dns-expect"])
        # Each piece's summary line comes right after its own findings, not at the top.
        self.assertLess(out.index("wider-than-allowed"), out.index("1 finding(s) (6 socket(s)"))

    def copy(self, *names):
        for name in names:
            shutil.copy(os.path.join(READY, name), self.folder)

    def test_a_clean_folder_and_skipped_steps(self):
        self.copy("sshd.expect", "sshd-deploy.txt", "dns.txt", "dns.expect")
        with open(os.path.join(self.folder, "notes.txt"), "w", encoding="utf-8") as handle:
            handle.write("free text\n")
        code, out, err = run_recipe(self.folder)
        self.assertEqual(code, 0, out + err)
        self.assertIn("  skipped  listen-audit (needs inventory.jsonl and allow.txt)", out)
        self.assertIn("  skipped  notes.txt (no notes.expect)", out)
        self.assertIn("  skipped  tls-chain-check (no tls-*.txt)", out)
        self.assertIn("  clean  dns-expect", out)

    def test_local_mail_needs_the_mx_names(self):
        self.copy("dns.txt", "dns.expect", "local-mail.txt")
        code, out, _ = run_recipe(self.folder)
        self.assertEqual(code, 2)
        self.assertIn("ERROR (exit 2)  dns-expect", out)
        code, _, _ = run_recipe(self.folder, LOCAL_MX_NAMES="mail.example.org")
        self.assertEqual(code, 0)

    def test_boot_ignore_globs_are_not_matched_against_the_current_folder(self):
        # A file in the current folder that the glob matches must not replace the glob.
        self.copy("inventory.jsonl")
        here = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, here)
        with open(os.path.join(here, "app-api.service.txt"), "w", encoding="utf-8") as handle:
            handle.write("x\n")
        code, out, err = run_recipe(self.folder, cwd=here)
        self.assertIn("unit app-api.service", out)
        code, out, err = run_recipe(self.folder, cwd=here, BOOT_IGNORE="app-api*")
        self.assertNotIn("unit app-api.service", out, err)
        self.assertIn("  clean  boot-drift", out)

    def test_a_plain_txt_next_to_an_expect_with_sections_is_skipped(self):
        self.copy("sshd.expect", "sshd-deploy.txt")
        shutil.copy(os.path.join(READY, "sshd-admin.txt"), os.path.join(self.folder, "sshd.txt"))
        code, out, err = run_recipe(self.folder)
        self.assertEqual(code, 0, out + err)
        self.assertIn("  skipped  sshd.txt (expect file has sections: name the file sshd-LABEL.txt)", out)
        self.assertIn("  clean  config-expect sshd-deploy.txt", out)
        self.assertNotIn("ERROR", out)

    def fake_python(self, code):
        path = os.path.join(self.folder, "fake-python")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(f"#!/bin/sh\nexit {code}\n")
        os.chmod(path, 0o755)
        return path

    def test_any_other_exit_code_of_a_step_is_an_error(self):
        self.copy("dns.txt", "dns.expect")
        for code in (3, 126, 127, 137):
            with self.subTest(code=code):
                got, out, err = run_recipe(self.folder, PYTHON=self.fake_python(code))
                self.assertEqual(got, 4, out + err)
                self.assertIn(f"  ERROR (exit {code})  dns-expect", out)

    def test_no_python_is_exit_4_before_any_step(self):
        self.copy("dns.txt", "dns.expect")
        code, out, err = run_recipe(self.folder, PYTHON=os.path.join(self.folder, "no-such-python"))
        self.assertEqual((code, out), (4, ""))
        self.assertIn("no Python found", err)
        # No python3 or python on PATH, and no PYTHON: only the tools the recipe needs besides.
        bin_dir = os.path.join(self.folder, "bin")
        os.mkdir(bin_dir)
        for tool in ("dirname", "sed", "grep"):
            os.symlink(shutil.which(tool), os.path.join(bin_dir, tool))
        code, out, err = run_recipe(self.folder, PYTHON="", PATH=bin_dir)
        self.assertEqual((code, out), (4, ""), err)
        self.assertIn("no Python found", err)

    def test_nothing_to_check_and_bad_command_lines(self):
        code, _, err = run_recipe(self.folder)
        self.assertEqual(code, 4)
        self.assertIn("nothing to check", err)
        self.assertEqual(run_recipe()[0], 2)
        self.assertEqual(run_recipe(os.path.join(self.folder, "missing"))[0], 4)
        code, out, _ = run_recipe("--help")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("server-readiness: is a server ready?"))


if __name__ == "__main__":
    unittest.main()
