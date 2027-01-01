"""Tests for host-inventory. Every program it calls (ss, systemctl, pm2, docker, mysql, psql) is
faked with helpers.FakeRun from recorded outputs in fixtures/host-inventory/; files and mail folders
are counted for real in the fixture trees. No network, no server."""
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from helpers import COMPONENTS, FakeRun, load_piece

inventory = load_piece("host-inventory")
FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "host-inventory")
SECRET_LIKE = "fixture-env-value"  # an environment value in the fixtures that must never be printed
SHOW_BOOT = ("systemctl", "show", "--property=LoadState,ActiveState,UnitFileState", "--")


def fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
        return handle.read()


def collect(argv, answers=None, user="root", daemon=True, homes=None, root=False):
    """Run host-inventory's main() with faked programs; return (exit code, records, stderr, fake)."""
    fake = FakeRun(answers or {})
    out, err = io.StringIO(), io.StringIO()
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.object(inventory, "run", fake))
        stack.enter_context(mock.patch.object(inventory, "current_user", lambda: user))
        stack.enter_context(mock.patch.object(inventory, "running_as_root", lambda: root))
        stack.enter_context(mock.patch.object(inventory, "home_of", lambda name: (homes or {}).get(name, "/nonexistent")))
        stack.enter_context(mock.patch.object(inventory, "daemon_running", lambda home: daemon))
        stack.enter_context(contextlib.redirect_stdout(out))
        stack.enter_context(contextlib.redirect_stderr(err))
        try:
            code = inventory.main(["--label", "host-a"] + list(argv))
        except SystemExit as exit_:
            code = exit_.code
    found = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
    return code, found, err.getvalue(), fake


def by_key(found, kind):
    return {item["key"]: item["value"] for item in found if item["kind"] == kind}


class Sockets(unittest.TestCase):
    def test_protocol_address_and_program_names_only(self):
        code, found, _, _ = collect(["--only", "sockets"], {("ss", "-ltnupH"): fixture("ss.txt")})
        self.assertEqual(code, 0)
        sockets = by_key(found, "sockets")
        self.assertEqual(sockets["tcp 0.0.0.0:80"], "nginx")
        self.assertEqual(sockets["udp 127.0.0.53%lo:53"], "systemd-resolve")
        self.assertEqual(sockets["tcp [::]:22"], "sshd")
        self.assertEqual(found[0]["label"], "host-a")
        self.assertNotIn("pid", json.dumps(found))


class Units(unittest.TestCase):
    def setUp(self):
        self.answers = {("systemctl", "list-unit-files"): fixture("unit-files.txt"),
                        ("systemctl", "list-units"): fixture("units.txt"),
                        ("systemctl", "show", "--property=Id,Triggers"): fixture("triggers.txt")}

    def test_running_or_enabled_units_with_their_state(self):
        code, found, _, fake = collect(["--only", "units"], self.answers)
        self.assertEqual(code, 0)
        units = by_key(found, "units")
        self.assertEqual(units["nginx.service"], "active enabled")
        self.assertEqual(units["webhook.service"], "active disabled")        # runs, will not start at boot
        self.assertEqual(units["old-worker.service"], "inactive enabled")    # stopped, starts at boot
        self.assertEqual(units["getty@tty1.service"], "active enabled")      # the template's enablement
        self.assertEqual(units["systemd-journald.service"], "active static")
        self.assertNotIn("rsync.service", units)     # neither running nor starting at boot
        self.assertNotIn("sshd.service", units)      # an alias of ssh.service
        self.assertNotIn("ghost.service", units)     # not found
        self.assertNotIn("certbot.service", units)   # static and inactive: its timer starts it
        self.assertNotIn("Getty on tty1", json.dumps(found))  # descriptions are not kept
        self.assertTrue(fake.called("systemctl", "list-unit-files", "--type=service,socket,timer"))
        self.assertTrue(fake.called("systemctl", "list-units", "--type=service,socket,timer", "--all"))

    def test_sockets_and_timers_too(self):
        # Ubuntu 22.10 and later: ssh.service is disabled and ssh.socket starts it.
        code, found, _, fake = collect(["--only", "units"], self.answers)
        self.assertEqual(code, 0)
        units = by_key(found, "units")
        self.assertEqual(units["ssh.service"], "active disabled")
        self.assertEqual(units["ssh.socket"], "active enabled")
        self.assertEqual(units["certbot.timer"], "active enabled")
        self.assertEqual(units["old-sync.timer"], "inactive enabled")
        self.assertEqual(units["systemd-journald.socket"], "active static")
        # Only a socket or timer that starts a unit of another name gets a record of what it starts.
        self.assertEqual(by_key(found, "unit-triggers"), {"backup.timer": "nightly-backup.service"})
        show = [call for call in fake.calls if call[:2] == ["systemctl", "show"]]
        self.assertEqual(show, [["systemctl", "show", "--property=Id,Triggers", "--", "backup.timer",
                                 "certbot.timer", "old-sync.timer", "ssh.socket", "systemd-journald.socket"]])

    def test_triggers_not_read_is_a_note_and_the_units_stay(self):
        self.answers[("systemctl", "show")] = inventory.ToolError("systemctl show failed: no bus")
        del self.answers[("systemctl", "show", "--property=Id,Triggers")]
        code, found, err, _ = collect(["--only", "units"], self.answers)
        self.assertEqual(code, 0)
        self.assertEqual(by_key(found, "units")["ssh.socket"], "active enabled")
        self.assertEqual(by_key(found, "unit-triggers"), {})
        self.assertIn("units: what the sockets and timers start was not read", err)

    def test_parse_triggers(self):
        self.assertEqual(inventory.parse_triggers("Id=a.socket\nTriggers=b.service c.service\n\nId=d.timer\n"
                                                  "Triggers=\n"),
                         {"a.socket": ["b.service", "c.service"], "d.timer": []})

    def test_a_missing_program_fails_that_kind_only(self):
        answers = {("systemctl",): inventory.ToolError("'systemctl' was not found: is it installed and on PATH?"),
                   ("ss", "-ltnupH"): fixture("ss.txt")}
        code, found, err, _ = collect(["--only", "units,sockets"], answers)
        self.assertEqual(code, 4)
        self.assertEqual({item["kind"] for item in found}, {"sockets"})
        self.assertIn("error: units: 'systemctl' was not found", err)


class Pm2(unittest.TestCase):
    def setUp(self):
        import shutil
        import tempfile
        self.home = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, self.home)
        os.mkdir(os.path.join(self.home, ".pm2"))
        with open(os.path.join(self.home, ".pm2", "dump.pm2"), "w", encoding="utf-8") as handle:
            handle.write(fixture("dump.pm2"))
        self.answers = {("sudo", "-n", "-u", "app-user", "-H", "--", "pm2", "jlist"): fixture("pm2-jlist.txt"),
                        SHOW_BOOT + ("pm2-app-user.service",):
                            "LoadState=loaded\nActiveState=inactive\nUnitFileState=enabled\n"}

    def test_status_and_saved_from_the_saved_list(self):
        code, found, _, fake = collect(["--only", "pm2", "--pm2-user", "app-user"], self.answers,
                                       homes={"app-user": self.home})
        self.assertEqual(code, 0)
        pm2 = by_key(found, "pm2")
        self.assertEqual(pm2["app-user/app-1"], "online saved")
        self.assertEqual(pm2["app-user/app-2"], "online not-saved")
        self.assertEqual(pm2["app-user/app-3"], "stopped saved")
        self.assertEqual(pm2["app-user/app-4"], "absent saved")
        self.assertEqual(pm2["daemon:app-user"], "running")
        self.assertEqual(pm2["boot:pm2-app-user.service"], "inactive enabled")
        self.assertTrue(fake.called("sudo", "-n", "-u", "app-user"))
        text = json.dumps(found)
        self.assertNotIn(SECRET_LIKE, text)
        self.assertNotIn("server.js", text)

    def test_no_daemon_means_pm2_is_not_called(self):
        code, found, _, fake = collect(["--only", "pm2", "--pm2-user", "app-user"], self.answers,
                                       daemon=False, homes={"app-user": self.home})
        self.assertEqual(code, 0)
        self.assertFalse(fake.called("sudo"))
        pm2 = by_key(found, "pm2")
        self.assertEqual(pm2["daemon:app-user"], "not-running")
        self.assertEqual(pm2["app-user/app-1"], "absent saved")

    def test_under_root_it_must_be_told_whose_pm2(self):
        # `ssh host sudo python3 - --only pm2` would read root's pm2 and look clean on both servers.
        code, found, err, fake = collect(["--only", "units,pm2"], self.answers, root=True)
        self.assertEqual((code, found, fake.calls), (2, [], []))
        self.assertIn("say whose pm2 (--pm2-user USER)", err)
        code, found, _, _ = collect(["--only", "pm2", "--pm2-user", "app-user"], self.answers, root=True,
                                    homes={"app-user": self.home})
        self.assertEqual(code, 0)
        self.assertEqual(by_key(found, "pm2")["daemon:app-user"], "running")
        # Not root: the default is still the user running it.
        answers = {("pm2", "jlist"): "[]\n", SHOW_BOOT + ("pm2-app-user.service",): "LoadState=not-found\n"}
        code, found, _, _ = collect(["--only", "pm2"], answers, user="app-user", homes={"app-user": self.home})
        self.assertEqual(code, 0)
        self.assertEqual(by_key(found, "pm2")["daemon:app-user"], "running")

    def test_jlist_banner_lines_are_skipped(self):
        self.assertEqual(inventory.parse_pm2_jlist("[PM2] Spawning\n[]\n"), {})
        with self.assertRaises(inventory.ToolError):
            inventory.parse_pm2_jlist("[PM2] only words\n")


class Containers(unittest.TestCase):
    def test_state_policy_and_ports_never_the_environment(self):
        answers = {("docker", "ps"): "1111\n2222\n3333\n",
                   ("docker", "inspect", "--", "1111", "2222", "3333"): fixture("docker-inspect.json"),
                   SHOW_BOOT + ("docker.service",): "LoadState=loaded\nActiveState=active\nUnitFileState=enabled\n"}
        code, found, _, _ = collect(["--only", "containers"], answers)
        self.assertEqual(code, 0)
        self.assertEqual(by_key(found, "containers"),
                         {"app-web": "running unless-stopped", "app-web-old": "exited always",
                          "one-off": "running no", "boot:docker.service": "active enabled"})
        self.assertEqual(by_key(found, "container-ports"),
                         {"app-web": "127.0.0.1:8080->80/tcp", "app-web-old": "*:8081->80/tcp", "one-off": "-"})
        text = json.dumps(found)
        self.assertNotIn(SECRET_LIKE, text)
        self.assertNotIn("server.js", text)

    def test_no_containers_needs_no_inspect(self):
        answers = {("docker", "ps"): "", SHOW_BOOT + ("docker.service",): "LoadState=not-found\n"}
        code, found, _, fake = collect(["--only", "containers"], answers)
        self.assertEqual(code, 0)
        self.assertFalse(fake.called("docker", "inspect"))
        self.assertEqual(by_key(found, "containers"), {"boot:docker.service": "inactive not-found"})

    def test_compose_services_and_ports_in_their_folder(self):
        seen = {}

        def fake_run(argv, stdin_text=None, cwd=None):
            seen["cwd"] = cwd
            return fixture("compose.json")
        out = io.StringIO()
        with mock.patch.object(inventory, "run", fake_run), contextlib.redirect_stdout(out):
            code = inventory.main(["--label", "host-a", "--compose", "/srv/shop"])
        self.assertEqual(code, 0)
        found = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(seen["cwd"], "/srv/shop")
        self.assertEqual(by_key(found, "compose"), {"shop/web": "127.0.0.1:8090->80/tcp", "shop/worker": "-"})
        self.assertNotIn(SECRET_LIKE, out.getvalue())


class Rows(unittest.TestCase):
    def test_mysql_exact_counts_per_table_views_skipped(self):
        answers = {("mysql", "-N", "-B", "-e", "SHOW DATABASES"): "information_schema\nmysql\nshop\nsys\n",
                   ("mysql", "-N", "-B", "--database=shop", "-e", "SHOW FULL TABLES"):
                       "orders\tBASE TABLE\norder_totals\tVIEW\nusers\tBASE TABLE\n",
                   ("mysql", "-N", "-B", "--database=shop"): "0\t1520\n1\t37\n"}
        code, found, _, fake = collect(["--only", "rows", "--mysql-db", "all"], answers)
        self.assertEqual(code, 0)
        self.assertEqual(by_key(found, "rows"), {"mysql:shop.orders": 1520, "mysql:shop.users": 37})
        self.assertEqual(by_key(found, "tables"), {"mysql:shop": 2})
        self.assertFalse(any("information_schema" in " ".join(call[1:]) and "SELECT" in " ".join(call)
                             for call in fake.calls))

    def test_count_query_goes_on_standard_input_with_quoted_names(self):
        sent = {}

        def fake_run(argv, stdin_text=None, cwd=None):
            if stdin_text:
                sent["query"] = stdin_text
                return "0\t5\n"
            return "we`ird\tBASE TABLE\n"
        with mock.patch.object(inventory, "run", fake_run), contextlib.redirect_stdout(io.StringIO()):
            inventory.main(["--label", "host-a", "--only", "rows", "--mysql-db", "shop"])
        self.assertEqual(sent["query"], "SELECT 0, COUNT(*) FROM `we``ird`;\n")

    def test_postgres_runs_as_its_user(self):
        calls = []

        def fake_run(argv, stdin_text=None, cwd=None):
            calls.append(argv)
            return "0\t9\n" if stdin_text else "public\tinvoices\n"
        with mock.patch.object(inventory, "run", fake_run), mock.patch.object(inventory, "current_user", lambda: "root"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = inventory.main(["--label", "host-a", "--only", "rows", "--pg-db", "books"])
        self.assertEqual(code, 0)
        found = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(by_key(found, "rows"), {"pg:books.public.invoices": 9})
        self.assertTrue(all(call[:7] == ["sudo", "-n", "-u", "postgres", "-H", "--", "psql"] for call in calls))


class FilesAndMail(unittest.TestCase):
    def test_maildir_counts_every_folder_and_the_total(self):
        root = os.path.join(FIXTURES, "mail")
        code, found, _, _ = collect(["--maildir", root])
        self.assertEqual(code, 0)
        mail = by_key(found, "maildir")
        user = os.path.join(root, "example.org", "user-1")
        self.assertEqual(mail[user], 4)                          # cur/ and new/, not dovecot.index
        self.assertEqual(mail[os.path.join(user, ".Sent")], 2)
        self.assertEqual(mail[os.path.join(user, ".Archive.2024")], 4)
        self.assertEqual(mail[os.path.join(root, "example.org", "user-2")], 1)
        self.assertEqual(mail[root], 11)

    def test_files_and_bytes_per_top_level_folder(self):
        root = os.path.join(FIXTURES, "www")
        code, found, _, _ = collect(["--files", root, "--format", "jsonl"])
        self.assertEqual(code, 0)
        files, sizes = by_key(found, "files"), by_key(found, "bytes")
        self.assertEqual(files[os.path.join(root, "site-a")], 2)
        self.assertEqual(files[os.path.join(root, "site-b")], 1)
        self.assertEqual(files[root + "/."], 1)
        self.assertEqual(files[root], 4)
        self.assertEqual(sizes[root], sum(sizes[k] for k in sizes if k != root))
        self.assertNotIn("<p>", json.dumps(found))

    @unittest.skipIf(os.name != "posix" or os.geteuid() == 0, "needs a folder this user cannot read")
    def test_an_unreadable_folder_prints_the_counts_and_fails(self):
        import shutil
        import tempfile
        root = tempfile.mkdtemp(prefix="toolbox-test-")
        self.addCleanup(shutil.rmtree, root)
        for name in ("open", "closed"):
            os.makedirs(os.path.join(root, name, "cur"))
            with open(os.path.join(root, name, "cur", "1.host-a"), "w", encoding="utf-8") as handle:
                handle.write("m\n")
        os.chmod(os.path.join(root, "closed", "cur"), 0)
        self.addCleanup(os.chmod, os.path.join(root, "closed", "cur"), 0o755)
        code, found, err, _ = collect(["--maildir", root])
        self.assertEqual(code, 4)
        self.assertEqual(by_key(found, "maildir")[os.path.join(root, "open")], 1)
        self.assertIn("error: maildir: 1 folder(s) could not be read", err)


class CommandLine(unittest.TestCase):
    def test_usage_errors(self):
        for argv in ([], ["--only", "rows"], ["--only", "nonsense"], ["--only", "maildir"]):
            with self.subTest(argv=argv):
                code, _, _, _ = collect(argv)
                self.assertEqual(code, 2)

    def test_it_runs_from_standard_input_with_nothing_from_the_toolbox(self):
        # This is how it reaches a server: `ssh host sudo python3 - ... < host-inventory.py`.
        path = os.path.join(COMPONENTS, "host-inventory.py")
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("from lib", source)
        done = subprocess.run([sys.executable, "-I", "-", "--help"], input=source, capture_output=True,
                              text=True, cwd=FIXTURES, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("host-inventory.py", done.stdout)


if __name__ == "__main__":
    unittest.main()
