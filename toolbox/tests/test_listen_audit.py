"""Tests for listen-audit. Addresses are documentation and private ranges only; no network."""
import json
import os
import tempfile
import unittest

from helpers import TOOLBOX, lines_of, load_piece, records, run_main

piece = load_piece("listen-audit")
FIXTURES = os.path.join(TOOLBOX, "tests", "fixtures", "listen-audit")
SS = os.path.join(FIXTURES, "ss.txt")
ALLOW = os.path.join(FIXTURES, "allow.txt")
DAEMON = os.path.join(FIXTURES, "daemon.json")
COMPOSE = os.path.join(FIXTURES, "compose.json")


def found(out):
    return sorted((record["finding"], record["port"]) for record in records(out))


class Scopes(unittest.TestCase):
    def test_each_kind_of_address(self):
        cases = {"0.0.0.0": "public", "::": "public", "[::]": "public", "*": "public", "": "public",
                 "127.0.0.1": "loopback", "127.0.0.53%lo": "loopback", "::1": "loopback", "[::1]": "loopback",
                 "::ffff:127.0.0.1": "loopback", "localhost": "loopback",
                 "10.0.0.5": "private", "172.16.4.1": "private", "192.168.1.20": "private", "100.64.1.1": "private",
                 "169.254.1.1": "private", "fe80::1%eth0": "private", "fd00::1": "private",
                 "192.0.2.10": "public", "198.51.100.7": "public", "2001:db8::1": "public"}
        for addr, scope in cases.items():
            self.assertEqual(piece.scope_of(addr), scope, addr)

    def test_a_name_that_is_not_an_address_is_bad_input(self):
        with self.assertRaises(piece.common.ToolError):
            piece.scope_of("host-a")


class ReadingSs(unittest.TestCase):
    def test_the_fixture(self):
        with open(SS, encoding="utf-8") as handle:
            sockets = piece.read_ss(handle.read())
        self.assertEqual(len(sockets), 9)
        self.assertEqual(sockets[1], {"proto": "tcp", "addr": "::", "port": 22, "process": "sshd", "scope": "public"})
        self.assertEqual(sockets[2]["process"], "apache2")   # two workers on one socket: one name
        self.assertEqual(sockets[7]["addr"], "127.0.0.53%lo")
        self.assertEqual(sockets[7]["scope"], "loopback")
        self.assertIsNone(sockets[8]["process"])             # ss without root shows no process
        self.assertEqual(sockets[8]["proto"], "udp")

    def test_a_header_is_skipped_and_a_strange_line_stops_it(self):
        text = "State  Recv-Q Send-Q Local Address:Port Peer Address:Port Process\n" \
               "LISTEN 0 128 0.0.0.0:22 0.0.0.0:*\n"
        self.assertEqual(piece.read_ss(text)[0]["port"], 22)
        with self.assertRaises(piece.common.ToolError):
            piece.read_ss("ESTAB 0 0 192.0.2.1:22 192.0.2.9:5555\n")


class Audit(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()

    def tearDown(self):
        for name in os.listdir(self.folder):
            os.remove(os.path.join(self.folder, name))
        os.rmdir(self.folder)

    def write(self, name, text):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text if isinstance(text, str) else json.dumps(text))
        return path

    def test_the_fixture_host(self):
        code, out, err = run_main(piece, ["--ss", SS, "--allow", ALLOW, "--daemon-json", DAEMON,
                                          "--compose-json", COMPOSE])
        self.assertEqual(code, 1)
        self.assertEqual(found(out), [("allowed-not-listening", 443), ("compose-all-interfaces", 5432),
                                      ("narrower-than-allowed", 8080), ("unexpected-listener", 5432)])
        first = records(out)[0]
        self.assertEqual(set(first), {"proto", "addr", "port", "process", "scope", "allowed", "purpose", "finding", "why"})
        self.assertIn("docker-proxy", first["why"])
        self.assertIn("4 finding(s) (9 socket(s), 7 allow line(s), 3 compose port(s) checked)", err)

    def test_text_format(self):
        _, out, _ = run_main(piece, ["--ss", SS, "--allow", ALLOW, "--format", "text"])
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("unexpected-listener: 0.0.0.0:5432/tcp docker-proxy  "))
        self.assertTrue(lines[1].startswith("allowed-not-listening: -:443/tcp  "))

    def test_loopback_listeners_need_no_allow_line(self):
        allow = self.write("allow.txt", "")
        stdin = lines_of([{"kind": "sockets", "proto": "tcp", "addr": "127.0.0.1", "port": 6379, "process": "redis"},
                          {"kind": "sockets", "proto": "tcp6", "addr": "::1", "port": 6379, "process": "redis"}])
        code, out, err = run_main(piece, ["--allow", allow], stdin_text=stdin)
        self.assertEqual((code, out), (0, ""))
        self.assertIn("nothing found (2 socket(s), 0 allow line(s) checked)", err)

    def test_wider_than_allowed_and_ipv6_wildcards(self):
        allow = self.write("allow.txt", "3306/tcp loopback database\n")
        stdin = lines_of([{"kind": "sockets", "proto": "tcp", "addr": "::", "port": 3306, "process": "mariadbd"}])
        code, out, _ = run_main(piece, ["--allow", allow], stdin_text=stdin)
        self.assertEqual(code, 1)
        record = records(out)[0]
        self.assertEqual((record["finding"], record["scope"], record["allowed"], record["purpose"]),
                         ("wider-than-allowed", "public", "loopback", "database"))

    def test_a_record_with_a_list_and_other_kinds_are_read(self):
        allow = self.write("allow.txt", "22/tcp public ssh\n60000-61000/udp public mosh\n")
        stdin = lines_of([{"kind": "packages", "names": ["x"]},
                          {"kind": "sockets", "sockets": [{"proto": "tcp", "addr": "0.0.0.0", "port": 22},
                                                          {"proto": "udp", "addr": "*", "port": 60001}]}])
        code, out, err = run_main(piece, ["--allow", allow], stdin_text=stdin)
        self.assertEqual((code, out), (0, ""), err)

    def test_host_inventory_records(self):
        # The shape host-inventory writes: key "PROTO ADDRESS:PORT", value the programs ("-": none shown).
        allow = self.write("allow.txt", "22/tcp public ssh\n")
        rows = [{"label": "host-a", "kind": "sockets", "key": "tcp [::]:22", "value": "sshd", "unit": None},
                {"label": "host-a", "kind": "sockets", "key": "tcp 127.0.0.53%lo:53", "value": "systemd-resolve", "unit": None},
                {"label": "host-a", "kind": "sockets", "key": "udp 0.0.0.0:5353", "value": "-", "unit": None},
                {"label": "host-a", "kind": "units", "key": "ssh.service", "value": "active enabled", "unit": None},
                {"label": "host-b", "kind": "sockets", "key": "tcp 0.0.0.0:3306", "value": "mariadbd", "unit": None}]
        code, out, err = run_main(piece, ["--allow", allow, "--label", "host-a"], stdin_text=lines_of(rows))
        self.assertEqual(code, 1, err)
        self.assertEqual([(r["finding"], r["proto"], r["port"], r["process"]) for r in records(out)],
                         [("unexpected-listener", "udp", 5353, None)])
        code, _, err = run_main(piece, ["--allow", allow], stdin_text=lines_of(rows))
        self.assertEqual(code, 4)
        self.assertIn("--label", err)

    def test_the_same_socket_twice_is_one_finding(self):
        allow = self.write("allow.txt", "")
        same = {"kind": "sockets", "proto": "tcp", "addr": "0.0.0.0", "port": 9000, "process": "app"}
        _, out, _ = run_main(piece, ["--allow", allow], stdin_text=lines_of([same, same]))
        self.assertEqual(found(out), [("unexpected-listener", 9000)])

    def test_bad_allow_lines_stop_it(self):
        for line in ("22 public ssh", "22/tcp everywhere ssh", "0/tcp public x", "70000/udp public x"):
            with self.subTest(line=line):
                allow = self.write("allow.txt", line + "\n")
                code, out, err = run_main(piece, ["--allow", allow], stdin_text="")
                self.assertEqual((code, out), (4, ""))
                self.assertIn("allow file line 1", err)

    def test_bad_input_stops_it(self):
        allow = self.write("allow.txt", "22/tcp public ssh\n")
        self.assertEqual(run_main(piece, ["--allow", allow], stdin_text="not json\n")[0], 4)
        self.assertEqual(run_main(piece, ["--allow", allow], stdin_text=lines_of([{"kind": "sockets"}]))[0], 4)
        self.assertEqual(run_main(piece, ["--allow", os.path.join(self.folder, "missing.txt")], stdin_text="")[0], 4)
        compose = self.write("compose.json", "{not json")
        self.assertEqual(run_main(piece, ["--ss", SS, "--allow", allow, "--compose-json", compose])[0], 4)

    def test_compose_with_a_loopback_default(self):
        # daemon.json "ip": 127.0.0.1 makes a port with no host ip safe, and can hide one that must be public.
        daemon = self.write("daemon.json", {"ip": "127.0.0.1"})
        allow = self.write("allow.txt", "8443/tcp public the app\n")
        compose = self.write("compose.json", {"services": {
            "db": {"ports": [{"target": 5432, "published": "5432", "protocol": "tcp"}]},
            "app": {"ports": ["8443:443"]}}})
        stdin = lines_of([{"kind": "sockets", "proto": "tcp", "addr": "0.0.0.0", "port": 8443, "process": "docker-proxy"}])
        code, out, _ = run_main(piece, ["--allow", allow, "--daemon-json", daemon, "--compose-json", compose],
                                stdin_text=stdin)
        self.assertEqual(code, 1)
        self.assertEqual(found(out), [("compose-narrower-than-allowed", 8443)])

    def test_compose_short_syntax_and_explicit_wildcards(self):
        allow = self.write("allow.txt", "443/tcp public web\n")
        compose = self.write("compose.json", {"services": {"web": {"ports": [
            "443:443", "127.0.0.1:8080:80", "[::1]:8081:80", "0.0.0.0:9000:9000/udp", "3000"]}}})
        stdin = lines_of([{"kind": "sockets", "proto": "tcp", "addr": "0.0.0.0", "port": 443}])
        code, out, err = run_main(piece, ["--allow", allow, "--compose-json", compose], stdin_text=stdin)
        self.assertEqual(found(out), [("compose-all-interfaces", 9000)])
        self.assertEqual(records(out)[0]["proto"], "udp")
        self.assertIn("every interface", records(out)[0]["why"])
        self.assertIn("4 compose port(s)", err)

    def test_help_works(self):
        code, out, _ = run_main(piece, ["--help"])
        self.assertEqual(code, 0)
        self.assertIn("Exit codes", out)


if __name__ == "__main__":
    unittest.main()
