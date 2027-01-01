"""Tests for boot-drift: host-inventory records on standard input, and the raw program outputs in
fixtures/host-inventory/ read through host-inventory's own readers. No network, no server."""
import os
import unittest

from helpers import lines_of, load_piece, records, run_main

drift = load_piece("boot-drift")
RAW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "host-inventory")
SECRET_LIKE = "fixture-env-value"


def item(kind, key, value):
    return {"label": "host-a", "kind": kind, "key": key, "value": value, "unit": None}


def check(items, *options):
    code, out, err = run_main(drift, list(options), stdin_text=lines_of(items))
    return code, records(out) if "--format" not in options else out, err


def names(found):
    return {(entry["what"], entry["name"]): entry["at_boot"] for entry in found}


class Units(unittest.TestCase):
    def test_running_but_disabled_and_stopped_but_enabled(self):
        code, found, _ = check([item("units", "nginx.service", "active enabled"),
                                item("units", "webhook.service", "active disabled"),
                                item("units", "tmp-fix.service", "active enabled-runtime"),
                                item("units", "app-worker.service", "inactive enabled"),
                                item("units", "broken.service", "failed enabled"),
                                item("units", "systemd-journald.service", "active static")])
        self.assertEqual(code, 1)
        self.assertEqual(names(found), {("unit", "webhook.service"): "does not start",
                                        ("unit", "tmp-fix.service"): "does not start",
                                        ("unit", "app-worker.service"): "starts",
                                        ("unit", "broken.service"): "starts"})
        self.assertEqual(set(found[0]), {"what", "name", "running", "at_boot", "why"})

    def test_a_service_its_enabled_socket_or_timer_starts(self):
        # Ubuntu 22.10 and later: ssh.service is disabled and ssh.socket starts it at boot.
        ubuntu_ssh = [item("units", "ssh.service", "active disabled"), item("units", "ssh.socket", "active enabled")]
        code, found, _ = check(ubuntu_ssh)
        self.assertEqual((code, found), (0, []))
        code, found, _ = check([item("units", "certbot.service", "active disabled"),
                                item("units", "certbot.timer", "active enabled")])
        self.assertEqual((code, found), (0, []))
        # The socket's or timer's own record of what it starts, when the names differ.
        code, found, _ = check([item("units", "nightly-backup.service", "active disabled"),
                                item("units", "backup.timer", "active enabled"),
                                item("unit-triggers", "backup.timer", "nightly-backup.service")])
        self.assertEqual((code, found), (0, []))
        # Without an enabled socket or timer it is still drift; a masked service never starts.
        for items, expected in (
                ([item("units", "ssh.service", "active disabled")], {("unit", "ssh.service"): "does not start"}),
                ([item("units", "ssh.service", "active disabled"), item("units", "ssh.socket", "active disabled")],
                 {("unit", "ssh.service"): "does not start", ("unit", "ssh.socket"): "does not start"}),
                ([item("units", "nightly-backup.service", "active disabled"), item("units", "backup.timer", "active enabled")],
                 {("unit", "nightly-backup.service"): "does not start"}),
                ([item("units", "ssh.service", "active masked"), item("units", "ssh.socket", "active enabled")],
                 {("unit", "ssh.service"): "does not start"})):
            with self.subTest(items=items):
                code, found, _ = check(items)
                self.assertEqual((code, names(found)), (1, expected))

    def test_a_stopped_enabled_timer_starts_at_boot(self):
        code, found, _ = check([item("units", "old-sync.timer", "inactive enabled")])
        self.assertEqual((code, names(found)), (1, {("unit", "old-sync.timer"): "starts"}))

    def test_clean_and_ignore(self):
        code, found, err = check([item("units", "nginx.service", "active enabled"),
                                  item("units", "e2scrub_reap.service", "inactive enabled")],
                                 "--ignore", "e2scrub*")
        self.assertEqual((code, found), (0, []))
        self.assertIn("not checked: pm2 (no records)", err)


class Pm2(unittest.TestCase):
    def base(self, boot="active enabled", daemon="running"):
        return [item("pm2", "daemon:app-user", daemon), item("pm2", "boot:pm2-app-user.service", boot)]

    def test_online_not_saved_and_saved_not_online(self):
        code, found, _ = check(self.base() + [item("pm2", "app-user/app-1", "online saved"),
                                              item("pm2", "app-user/app-2", "online not-saved"),
                                              item("pm2", "app-user/app-3", "absent saved"),
                                              item("pm2", "app-user/app-4", "errored not-saved")])
        self.assertEqual(code, 1)
        self.assertEqual(names(found), {("pm2", "app-user/app-2"): "not restored", ("pm2", "app-user/app-3"): "restored"})

    def test_boot_unit_disabled_missing_or_started_by_hand(self):
        apps = [item("pm2", "app-user/app-1", "online saved")]
        for boot, at_boot in (("inactive disabled", "does not start"), ("inactive not-found", "does not start"),
                              ("inactive enabled", "starts")):
            with self.subTest(boot=boot):
                code, found, _ = check(self.base(boot=boot) + apps)
                self.assertEqual(code, 1)
                self.assertEqual(names(found), {("boot unit", "pm2-app-user.service"): at_boot})
        code, found, _ = check(self.base() + apps)
        self.assertEqual((code, found), (0, []))

    def test_boot_unit_from_units_records_too(self):
        code, found, _ = check([item("pm2", "daemon:app-user", "running"), item("pm2", "app-user/app-1", "online saved"),
                                item("units", "pm2-app-user.service", "inactive disabled")])
        self.assertEqual(names(found), {("boot unit", "pm2-app-user.service"): "does not start"})

    def test_no_boot_record_is_a_note_not_a_mismatch(self):
        code, found, err = check([item("pm2", "app-user/app-1", "online saved")])
        self.assertEqual((code, found), (0, []))
        self.assertIn("not checked: pm2-app-user.service", err)

    def test_boot_unit_enabled_with_nothing_to_start(self):
        # The user's apps moved away: pm2 holds nothing, its boot unit is still enabled.
        for daemon, boot in (("not-running", "inactive enabled"), ("running", "active enabled")):
            with self.subTest(daemon=daemon):
                code, found, _ = check([item("pm2", "daemon:old-user", daemon),
                                        item("pm2", "boot:pm2-old-user.service", boot),
                                        item("pm2", "old-user/gone", "stopped not-saved")])
                self.assertEqual((code, names(found)), (1, {("boot unit", "pm2-old-user.service"): "starts"}))
                self.assertIn("enabled at boot with nothing to start", found[0]["why"])
        code, found, _ = check([item("pm2", "daemon:old-user", "not-running"),
                                item("pm2", "boot:pm2-old-user.service", "inactive disabled")])
        self.assertEqual((code, found), (0, []))

    def test_boot_unit_of_a_user_without_pm2_records_is_judged_as_a_service(self):
        # pm2 was read for app-user only; old-user's unit is left from a move.
        code, found, err = check(self.base() + [item("pm2", "app-user/app-1", "online saved"),
                                                item("units", "pm2-old-user.service", "inactive enabled"),
                                                item("units", "pm2-app-user.service", "active enabled")])
        self.assertEqual((code, names(found)), (1, {("unit", "pm2-old-user.service"): "starts"}))
        self.assertIn("not checked: the pm2 apps of old-user", err)
        # Units alone: a pm2 unit that runs and is enabled is fine.
        code, found, _ = check([item("units", "pm2-app-user.service", "active enabled")])
        self.assertEqual((code, found), (0, []))


class Containers(unittest.TestCase):
    def test_restart_policies(self):
        code, found, _ = check([item("containers", "web", "running unless-stopped"),
                                item("containers", "one-off", "running no"),
                                item("containers", "web-old", "exited always"),
                                item("containers", "web-older", "exited unless-stopped"),
                                item("containers", "tool", "exited no"),
                                item("containers", "boot:docker.service", "active enabled")])
        self.assertEqual(code, 1)
        self.assertEqual(names(found), {("container", "one-off"): "does not start",
                                        ("container", "web-old"): "starts",
                                        ("container", "web-older"): "may start"})
        self.assertIn("stopped by hand", [e for e in found if e["name"] == "web-older"][0]["why"])

    def test_docker_boot_unit_disabled(self):
        code, found, _ = check([item("containers", "web", "running always"),
                                item("containers", "boot:docker.service", "active disabled")])
        self.assertEqual(names(found), {("boot unit", "docker.service"): "does not start"})


class RawFiles(unittest.TestCase):
    def test_raw_outputs_read_like_host_inventory(self):
        raw = lambda name: os.path.join(RAW, name)  # noqa: E731
        code, out, err = run_main(drift, ["--units", raw("units.txt"), "--unit-files", raw("unit-files.txt"),
                                          "--pm2-jlist", raw("pm2-jlist.txt"), "--pm2-dump", raw("dump.pm2"),
                                          "--pm2-user", "app-user", "--docker-inspect", raw("docker-inspect.json")])
        self.assertEqual(code, 1, err)
        found = records(out)
        # ssh.service is disabled but ssh.socket (enabled) starts it: not drift.
        self.assertEqual(names(found), {
            ("unit", "old-worker.service"): "starts", ("unit", "webhook.service"): "does not start",
            ("unit", "old-sync.timer"): "starts",
            ("pm2", "app-user/app-2"): "not restored", ("pm2", "app-user/app-3"): "restored",
            ("pm2", "app-user/app-4"): "restored", ("container", "app-web-old"): "starts",
            ("container", "one-off"): "does not start", ("boot unit", "pm2-app-user.service"): "starts"})
        self.assertNotIn(SECRET_LIKE, out + err)

    def test_text_format(self):
        code, out, _ = check([item("units", "webhook.service", "active disabled")], "--format", "text")
        self.assertEqual(code, 1)
        self.assertIn("boot drift on host-a", out)
        self.assertIn("unit webhook.service: now active, at boot does not start: runs now, but is disabled", out)
        self.assertIn("1 mismatch(es)", out)


class BadInput(unittest.TestCase):
    def test_usage_and_input_errors(self):
        code, _, _ = run_main(drift, ["--units", os.path.join(RAW, "units.txt")])
        self.assertEqual(code, 2)                                   # --unit-files is missing
        code, _, err = run_main(drift, [], stdin_text="not json\n")
        self.assertEqual(code, 4)
        code, _, err = run_main(drift, [], stdin_text=lines_of([item("rows", "t", 3)]))
        self.assertEqual(code, 4)
        self.assertIn("nothing to check", err)
        code, _, err = run_main(drift, ["--docker-inspect", os.path.join(RAW, "nope.json")])
        self.assertEqual(code, 4)


if __name__ == "__main__":
    unittest.main()
