"""Tests for probe-outside. No real network, by construction:

- Every test runs under NoNetwork: socket.socket.connect and socket.create_connection refuse any
  address but 127.0.0.1 and ::1 (AssertionError, which no probe catches), and socket.getaddrinfo,
  gethostbyname, gethostbyaddr and getfqdn raise, so nothing can reach a real resolver.
- Names resolve through a fake resolver put in the piece's RESOLVE: example.org is 127.0.0.1.
  A name that resolves to a non-public address is refused by the piece; the guard lets exactly
  127.0.0.1 through (ALLOW_NON_PUBLIC) so names reach the local servers. NonPublic puts it back.
- The servers (TCP, HTTP, SMTP) are threads bound to 127.0.0.1 inside the test.
- Python's standard library cannot make a certificate, so a successful TLS handshake is replaced by
  a fake context that hands back a peer certificate in getpeercert()'s shape (a fixture); a real
  handshake is tried only against a local server that does not speak TLS, and must fail.
"""
import errno
import http.server
import ipaddress
import json
import os
import shutil
import socket
import socketserver
import ssl
import tempfile
import threading
import time
import unittest
from unittest import mock

from helpers import COMPONENTS, TOOLBOX, load_piece, records, run_main

piece = load_piece("probe-outside")
FIXTURES = os.path.join(TOOLBOX, "tests", "fixtures", "probe-outside")
LOOPBACK = ("127.0.0.1", "::1")
REAL_CONNECT = socket.socket.connect
REAL_CREATE_CONNECTION = socket.create_connection


def guarded_connect(sock, address):
    """socket.connect for tests: loopback only."""
    if address[0] not in LOOPBACK:
        raise AssertionError(f"a test tried to connect to {address[0]}")
    return REAL_CONNECT(sock, address)


def guarded_create_connection(address, *args, **kwargs):
    if address[0] not in LOOPBACK:
        raise AssertionError(f"a test tried to connect to {address[0]}")
    return REAL_CREATE_CONNECTION(address, *args, **kwargs)


def no_real_dns(*args, **kwargs):
    raise AssertionError("a test asked the real resolver")


def fake_resolver(table):
    """A getaddrinfo stand-in: {name: [addresses]}; an unknown name does not resolve."""
    def resolve(host, port, family=0, kind=0, proto=0, flags=0):
        if host not in table:
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        answers = []
        for address in table[host]:
            if ":" in address:
                answers.append((socket.AF_INET6, socket.SOCK_STREAM, 6, "", (address, port or 0, 0, 0)))
            else:
                answers.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port or 0)))
        return answers
    return resolve


NAMES = {"example.org": ["127.0.0.1"], "www.example.org": ["127.0.0.1"],
         "mail.example.org": ["127.0.0.1"], "other.example.org": ["192.0.2.99"],
         "dead.example.org": ["192.0.2.7"], "localhost": ["127.0.0.1"]}


class NoNetwork(unittest.TestCase):
    """The guard every test here runs under (see the module's docstring)."""

    def setUp(self):
        self.resolved = []
        resolver = fake_resolver(NAMES)

        def recording_resolver(host, *args, **kwargs):
            self.resolved.append(host)
            return resolver(host, *args, **kwargs)
        patches = [mock.patch.object(socket.socket, "connect", guarded_connect),
                   mock.patch.object(socket, "create_connection", guarded_create_connection),
                   mock.patch.object(socket, "getaddrinfo", no_real_dns),
                   mock.patch.object(socket, "gethostbyname", no_real_dns),
                   mock.patch.object(socket, "gethostbyaddr", no_real_dns),
                   mock.patch.object(socket, "getfqdn", no_real_dns),
                   mock.patch.object(piece, "RESOLVE", recording_resolver),
                   mock.patch.object(piece, "ALLOW_NON_PUBLIC", (ipaddress.ip_network("127.0.0.1/32"),))]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def run_piece(self, *argv):
        return run_main(piece, list(argv) + (["--timeout", "3"] if "--timeout" not in argv else []))


class Server:
    """A threaded server on 127.0.0.1, port chosen by the system; stopped by the test's cleanup."""

    def __init__(self, test, handler, server_class=socketserver.ThreadingTCPServer):
        server_class.allow_reuse_address = True
        server_class.daemon_threads = True
        self.server = server_class(("127.0.0.1", 0), handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        test.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class QuietHTTPServer(http.server.ThreadingHTTPServer):
    """http.server without its reverse lookup of its own address (getfqdn) on bind."""

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "localhost", self.server_address[1]


def free_port():
    """A port nothing listens on (bound, then closed)."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class TheGuard(NoNetwork):
    def test_a_connection_beyond_loopback_is_refused(self):
        with socket.socket() as sock, self.assertRaises(AssertionError):
            sock.connect(("192.0.2.1", 80))
        with self.assertRaises(AssertionError):
            socket.create_connection(("192.0.2.1", 80))
        with self.assertRaises(AssertionError):
            socket.getaddrinfo("example.org", 443)

    def test_the_piece_connects_through_the_guarded_socket(self):
        with self.assertRaises(AssertionError):
            piece.connect(piece.parse_target("dead.example.org"), 443, 1)
        self.assertEqual(self.resolved, ["dead.example.org"])

    def test_the_guard_lets_only_127_0_0_1_through_by_name(self):
        self.assertFalse(piece.non_public("127.0.0.1"))
        self.assertTrue(piece.non_public("127.0.0.2"))
        self.assertTrue(piece.non_public("::1"))


class Targets(unittest.TestCase):
    def test_kinds_and_ports(self):
        cases = {"example.org": ("host", "example.org", None, 443),
                 "Example.ORG.": ("host", "example.org", None, 443),
                 "example.org:8443": ("host", "example.org", 8443, 8443),
                 "192.0.2.10": ("host", "192.0.2.10", None, 443),
                 "2001:db8::1": ("host", "2001:db8::1", None, 443),
                 "[2001:db8::1]:993": ("host", "2001:db8::1", 993, 993),
                 "https://example.org/": ("https", "example.org", None, 443),
                 "http://example.org/a": ("http", "example.org", None, 80),
                 "smtp://mail.example.org": ("smtp", "mail.example.org", None, 25),
                 "smtp://mail.example.org:587": ("smtp", "mail.example.org", 587, 587)}
        for text, (kind, host, port, used) in cases.items():
            target = piece.parse_target(text)
            self.assertEqual((target.kind, target.host, target.port, target.port_for(None)),
                             (kind, host, port, used), text)
        self.assertEqual(piece.parse_target("mail.example.org").port_for("smtp"), 25)

    def test_the_http_url_of_each_kind(self):
        self.assertEqual(piece.parse_target("https://example.org/a/b").url(), "https://example.org/a/b")
        self.assertEqual(piece.parse_target("example.org").url(), "https://example.org/")
        self.assertEqual(piece.parse_target("example.org:80").url(), "http://example.org/")
        self.assertEqual(piece.parse_target("example.org:8443").url(), "https://example.org:8443/")
        self.assertEqual(piece.parse_target("[2001:db8::1]:8443").url(), "https://[2001:db8::1]:8443/")

    def test_what_is_refused(self):
        # A URL with a password, built from parts so the secret scanner does not flag this file.
        with_password = "@".join(("https://user:pw", "example.org/"))
        for text in ("*.example.org", "exa?ple.org", "192.0.2.0/24", "192.0.2.1-9", "192.0.2",
                     "10.0.0.1,10.0.0.2", with_password, "https://user@example.org/", "https://example.org/?token=x",
                     "ftp://example.org/", "example.org:99999", "example.org:http", "smtp://example.org/x",
                     "exa mple.org", "", "-bad-.example.org", "https://example.org:0/"):
            with self.assertRaises(ValueError, msg=text):
                piece.parse_target(text)

    def test_an_address_in_a_short_or_hex_form_is_refused(self):
        # inet_aton (a local parse) reads these as 127.0.0.1 or 0.0.190.239: not names, not dotted.
        for text in ("0x7f000001", "0x7f.0x1", "https://0x7f000001/", "0xbeef:443", "smtp://0x7f.0x0.0x0.0x1"):
            with self.assertRaises(ValueError, msg=text) as caught:
                piece.parse_target(text)
            self.assertIn("dotted address", str(caught.exception))
        self.assertEqual(piece.parse_target("127.0.0.1").host, "127.0.0.1")
        self.assertEqual(piece.parse_target("beef.example.org").host, "beef.example.org")

    def test_default_checks_by_kind(self):
        def checks(text, chosen=None, starttls=None):
            return piece.checks_for(piece.parse_target(text), chosen, starttls)
        self.assertEqual(checks("https://example.org/"), ["dns", "tcp", "tls", "http"])
        self.assertEqual(checks("http://example.org/"), ["dns", "tcp", "http"])
        self.assertEqual(checks("example.org:993"), ["dns", "tcp", "tls"])
        self.assertEqual(checks("smtp://mail.example.org", ["tls", "http"]), ["tls"])
        self.assertEqual(checks("http://example.org/", ["tls"]), [])


class CommandLine(NoNetwork):
    def test_help(self):
        code, out, _err = self.run_piece("--help")
        self.assertEqual(code, 0)
        self.assertIn("What goes out, exactly", out)
        self.assertIn("ai-rulebook-probe", out)

    def test_refusals_are_usage_errors_and_nothing_is_sent(self):
        for argv in (["--target", "*.example.org"], ["--target", "192.0.2.0/24"], [],
                     ["--target", "example.org", "--check", "mx"],
                     ["--target", "example.org", "--check", "ping"],
                     ["--target", "example.org", "--body-sample"],
                     ["--target", "example.org", "--format", "dig"],
                     ["--target", "example.org", "--expect-ip", "192.0.2.0/24"],
                     ["--target", "a.example.org", "--target", "b.example.org", "--max-targets", "1"],
                     ["--target", "example.org", "--max-targets", "201"],
                     ["--target", "0x7f000001"],
                     ["--target", "http://example.org/", "--check", "tls"],
                     ["--target", "smtp://mail.example.org", "--check", "http"]):
            code, _out, err = self.run_piece(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("error", err)
        self.assertEqual(self.resolved, [])

    def test_max_targets_has_a_ceiling(self):
        code, _out, err = self.run_piece("--target", "example.org", "--max-targets", "1000000", "--dry-run")
        self.assertEqual(code, 2)
        self.assertIn("--max-targets is at most 200", err)
        code, _out, _err = self.run_piece("--target", "example.org", "--max-targets", "200", "--dry-run")
        self.assertEqual(code, 0)

    def test_a_target_left_with_no_check_is_refused(self):
        code, out, err = self.run_piece("--target", "https://example.org/", "--target", "http://example.org/",
                                        "--check", "tls")
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("'http://example.org/' gets none of the checks tls", err)
        self.assertNotIn("0 check(s)", err)
        self.assertEqual(self.resolved, [])

    def test_mx_points_to_dig_and_dns_expect(self):
        _code, _out, err = self.run_piece("--target", "example.org", "--check", "mx")
        self.assertIn("not in Python's standard library", err)
        self.assertIn("dns-expect", err)

    def test_more_than_fifty_targets_by_default(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "many.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("".join(f"site{number}.example.org\n" for number in range(51)))
        code, _out, err = self.run_piece("--targets", path, "--dry-run")
        self.assertEqual(code, 2)
        self.assertIn("they do not scan", err)

    def test_dry_run_sends_and_resolves_nothing(self):
        with mock.patch.object(socket.socket, "connect", no_real_dns):
            code, out, err = self.run_piece("--targets", os.path.join(FIXTURES, "targets.txt"), "--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual(self.resolved, [])
        lines = records(out)
        self.assertEqual(len({line["target"] for line in lines}), 5)  # the duplicate once
        self.assertTrue(all(line["dry_run"] for line in lines))
        smtp = [line for line in lines if line["target"] == "smtp://mail.example.org:587" and line["check"] == "tls"][0]
        self.assertIn("SMTP: read the banner, send 'EHLO ai-rulebook-probe.invalid', send 'STARTTLS'", smtp["sends"])
        http_line = [line for line in lines if line["check"] == "http"][0]
        self.assertIn("User-Agent: ai-rulebook-probe", " ".join(http_line["sends"]))
        self.assertIn("nothing sent", err)

    def test_an_unreadable_targets_file(self):
        code, _out, err = self.run_piece("--targets", os.path.join(FIXTURES, "no-such-file.txt"))
        self.assertEqual(code, 4)
        self.assertIn("can't read", err)


class Dns(NoNetwork):
    def setUp(self):
        super().setUp()
        resolver = fake_resolver({"example.org": ["192.0.2.10", "2001:db8::10", "192.0.2.10"],
                                  "moved.example.org": ["192.0.2.10", "198.51.100.7"]})
        patch = mock.patch.object(piece, "RESOLVE", resolver)
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_and_aaaa(self):
        code, out, err = self.run_piece("--target", "example.org", "--check", "dns")
        self.assertEqual(code, 0)
        record = records(out)[0]
        self.assertEqual(sorted(record), ["check", "detail", "ms", "ok", "target"])
        self.assertEqual(record["detail"], {"name": "example.org", "a": ["192.0.2.10"], "aaaa": ["2001:db8::10"]})
        self.assertIn("1 check(s) of 1 target(s): 1 ok", err)

    def test_a_site_still_pointing_at_the_old_server(self):
        code, out, _err = self.run_piece("--target", "moved.example.org", "--target", "example.org", "--check", "dns",
                                         "--expect-ip", "192.0.2.10", "--expect-ip", "2001:DB8::10")
        self.assertEqual(code, 1)
        moved, fine = records(out)
        self.assertFalse(moved["ok"])
        self.assertEqual(moved["detail"]["unexpected"], ["198.51.100.7"])
        self.assertTrue(fine["ok"])

    def test_a_name_that_does_not_resolve(self):
        code, out, _err = self.run_piece("--target", "gone.example.org", "--check", "dns")
        self.assertEqual(code, 1)
        record = records(out)[0]
        self.assertFalse(record["ok"])
        self.assertIn("does not resolve", record["detail"]["error"])

    def test_dig_lines(self):
        code, out, _err = self.run_piece("--target", "example.org", "--check", "dns", "--format", "dig")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [";example.org.\t\tIN\tA", ";example.org.\t\tIN\tAAAA",
                                            "example.org.\t\tIN\tA\t192.0.2.10",
                                            "example.org.\t\tIN\tAAAA\t2001:db8::10"])

    @unittest.skipUnless(os.path.exists(os.path.join(COMPONENTS, "dns-expect.py")), "dns-expect not here")
    def test_dns_expect_reads_the_dig_lines(self):
        _code, out, _err = self.run_piece("--target", "example.org", "--check", "dns", "--format", "dig")
        answers, asked = load_piece("dns-expect").read_answers(out, "probe")
        self.assertEqual(answers[("example.org", "A")], ["192.0.2.10"])
        self.assertIn(("example.org", "AAAA"), asked)


class Tcp(NoNetwork):
    def test_a_port_that_answers(self):
        server = Server(self, socketserver.BaseRequestHandler)
        code, out, _err = self.run_piece("--target", f"example.org:{server.port}", "--check", "tcp")
        self.assertEqual(code, 0)
        self.assertEqual(records(out)[0]["detail"], {"name": "example.org", "port": server.port, "address": "127.0.0.1"})

    def test_a_port_nobody_listens_on(self):
        code, out, _err = self.run_piece("--target", f"example.org:{free_port()}", "--check", "tcp")
        self.assertEqual(code, 1)
        detail = records(out)[0]["detail"]
        self.assertIn("connection refused", detail["error"])
        self.assertEqual(detail["tried"], [{"address": "127.0.0.1", "error": "connection refused"}])

    def test_this_machine_has_no_route_could_not_run(self):
        def unreachable(sock, address):
            raise OSError(errno.ENETUNREACH, "Network is unreachable")
        with mock.patch.object(socket.socket, "connect", unreachable):
            code, out, err = self.run_piece("--target", "example.org:443", "--check", "tcp", "--format", "text")
        self.assertEqual(code, 4)
        self.assertTrue(out.startswith("COULD NOT RUN  tcp"))
        self.assertIn("1 could not run", err)

    def test_a_failure_is_not_hidden_by_one_that_could_not_run(self):
        unreachable_port, refused_port = 1001, 1002  # connect is faked: no port is really tried

        def connect(sock, address):
            if address[1] == unreachable_port:
                raise OSError(errno.ENETUNREACH, "Network is unreachable")
            raise ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
        with mock.patch.object(socket.socket, "connect", connect):
            code, out, err = self.run_piece("--target", f"example.org:{unreachable_port}",
                                            "--target", f"example.org:{refused_port}", "--check", "tcp")
        self.assertEqual([record["ok"] for record in records(out)], [None, False])
        self.assertIn("1 failed, 1 could not run", err)
        self.assertEqual(code, 1)


class PeerCertificate(unittest.TestCase):
    def test_facts_from_a_recorded_certificate(self):
        with open(os.path.join(FIXTURES, "peercert-example.org.json"), encoding="utf-8") as handle:
            peer = json.load(handle)
        now = ssl.cert_time_to_seconds("Dec 31 00:00:00 2026 GMT")
        facts = piece.certificate_facts(peer, b"der bytes", now)
        self.assertEqual(facts["subject"], "CN=example.org")
        self.assertEqual(facts["issuer"], "C=XX, O=Example Test CA, CN=Example Test CA R1")
        self.assertEqual(facts["san"], ["DNS:example.org", "DNS:www.example.org"])
        self.assertEqual(facts["not_before"], "2026-12-01T00:00:00Z")
        self.assertEqual(facts["not_after"], "2027-03-01T23:59:59Z")
        self.assertEqual(facts["days_left"], 60)
        self.assertEqual(len(facts["sha256"]), 64)


class FakeTls:
    """What a handshake would hand back: the recorded certificate; send goes to the real socket."""

    def __init__(self, sock, peer):
        self.sock, self.peer = sock, peer

    def getpeercert(self, binary_form=False):
        return b"der bytes" if binary_form else self.peer

    def version(self):
        return "TLSv1.3"

    def get_unverified_chain(self):
        return [b"leaf", b"intermediate"]

    def get_verified_chain(self):
        return [b"leaf", b"intermediate", b"root"]

    def sendall(self, data):
        self.sock.sendall(data)

    def recv(self, size):
        return self.sock.recv(size)

    def makefile(self, *args, **kwargs):
        return self.sock.makefile(*args, **kwargs)

    def close(self):
        pass


class FakeContext:
    """tls_context() for tests: records each handshake's SNI, then hands back a FakeTls or raises."""

    def __init__(self, error=None):
        with open(os.path.join(FIXTURES, "peercert-example.org.json"), encoding="utf-8") as handle:
            self.peer = json.load(handle)
        self.error, self.names = error, []

    def wrap_socket(self, sock, server_hostname=None):
        self.names.append(server_hostname)
        if self.error:
            raise self.error
        return FakeTls(sock, self.peer)


def verify_error(message):
    error = ssl.SSLCertVerificationError(1, f"[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: {message}")
    error.verify_message, error.verify_code, error.reason = message, 20, "CERTIFICATE_VERIFY_FAILED"
    return error


class Tls(NoNetwork):
    def use_context(self, context):
        patch = mock.patch.object(piece, "tls_context", lambda: context)
        patch.start()
        self.addCleanup(patch.stop)
        return context

    def test_a_verified_certificate(self):
        server = Server(self, socketserver.BaseRequestHandler)
        context = self.use_context(FakeContext())
        code, out, _err = self.run_piece("--target", f"example.org:{server.port}", "--check", "tls")
        self.assertEqual(code, 0)
        detail = records(out)[0]["detail"]
        self.assertEqual(context.names, ["example.org"])  # SNI is the name, not the address
        self.assertEqual((detail["verified"], detail["subject"], detail["version"]), (True, "CN=example.org", "TLSv1.3"))
        self.assertEqual((detail["chain_certs"], detail["verified_chain"], detail["verify_code"]), (2, 3, 0))
        self.assertIsNone(detail["starttls"])

    def test_a_missing_intermediate_fails_with_its_reason(self):
        server = Server(self, socketserver.BaseRequestHandler)
        self.use_context(FakeContext(verify_error("unable to get local issuer certificate")))
        code, out, _err = self.run_piece("--target", f"example.org:{server.port}", "--check", "tls", "--format", "text")
        self.assertEqual(code, 1)
        self.assertIn("certificate not verified: unable to get local issuer certificate", out)

    def test_a_real_handshake_with_a_server_that_does_not_speak_tls(self):
        class NotTls(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.recv(4096)
                self.request.sendall(b"HTTP/1.0 400 Bad Request\r\n\r\n")
        server = Server(self, NotTls)
        code, out, _err = self.run_piece("--target", f"localhost:{server.port}", "--check", "tls")
        self.assertEqual(code, 1)
        record = records(out)[0]
        self.assertFalse(record["ok"])
        self.assertFalse(record["detail"]["verified"])
        self.assertEqual(record["detail"]["address"], "127.0.0.1")

    def smtp_server(self, extensions=("PIPELINING", "STARTTLS")):
        """A local SMTP server that offers `extensions`; returns (server, the commands it got, an
        event set once a session ended with QUIT or without STARTTLS)."""
        seen, finished = [], threading.Event()

        class Smtp(socketserver.StreamRequestHandler):
            def handle(self):
                try:
                    self.wfile.write(b"220 mail.example.org ESMTP test\r\n")
                    ehlo = self.rfile.readline().decode().strip()
                    if not ehlo:
                        return  # the tcp check: connect, then close
                    seen.append(ehlo)
                    lines = ["mail.example.org"] + list(extensions)
                    for number, line in enumerate(lines):
                        self.wfile.write(f"250{' ' if number == len(lines) - 1 else '-'}{line}\r\n".encode())
                    command = self.rfile.readline().decode().strip()
                    if command:
                        seen.append(command)
                        self.wfile.write(b"220 2.0.0 Ready to start TLS\r\n")
                        seen.append(self.rfile.readline().decode().strip())  # QUIT, "inside" the fake TLS
                    finished.set()
                except OSError:
                    return
        return Server(self, Smtp), seen, finished

    def test_starttls_smtp(self):
        server, seen, finished = self.smtp_server()
        context = self.use_context(FakeContext())
        code, out, _err = self.run_piece("--target", f"smtp://mail.example.org:{server.port}")
        self.assertEqual(code, 0)
        self.assertTrue(finished.wait(5))
        tls = [record for record in records(out) if record["check"] == "tls"][0]
        self.assertEqual(seen, ["EHLO ai-rulebook-probe.invalid", "STARTTLS", "QUIT"])
        self.assertEqual(context.names, ["mail.example.org"])
        self.assertEqual(tls["detail"]["starttls"], "smtp")
        self.assertEqual(tls["detail"]["smtp_banner"], "mail.example.org ESMTP test")

    def test_starttls_option_on_a_host_target(self):
        server, seen, finished = self.smtp_server()
        self.use_context(FakeContext())
        code, _out, _err = self.run_piece("--target", f"mail.example.org:{server.port}", "--starttls", "smtp",
                                          "--check", "tls")
        self.assertEqual(code, 0)
        self.assertTrue(finished.wait(5))
        self.assertEqual(seen[:2], ["EHLO ai-rulebook-probe.invalid", "STARTTLS"])

    def test_a_mail_server_without_starttls(self):
        server, seen, finished = self.smtp_server(extensions=("PIPELINING", "8BITMIME"))
        context = self.use_context(FakeContext())
        code, out, _err = self.run_piece("--target", f"smtp://mail.example.org:{server.port}", "--check", "tls")
        self.assertEqual(code, 1)
        self.assertTrue(finished.wait(5))
        detail = records(out)[0]["detail"]
        self.assertEqual(detail["error"], "the server does not offer STARTTLS")
        self.assertEqual(detail["smtp_extensions"], ["PIPELINING", "8BITMIME"])
        self.assertEqual(context.names, [])  # no handshake was tried
        self.assertEqual(seen, ["EHLO ai-rulebook-probe.invalid"])

    def endless_smtp(self, line, pause=0.0, banner=b"220 mail.example.org ESMTP test\r\n"):
        """A local SMTP server that answers EHLO with `line` again and again, never ending the reply
        (with `banner` None it drips `line` straight away, as a banner that never ends)."""
        class Endless(socketserver.StreamRequestHandler):
            def handle(self):
                try:
                    if banner:
                        self.wfile.write(banner)
                        if not self.rfile.readline():
                            return
                    while True:
                        self.wfile.write(line)
                        if pause:
                            time.sleep(pause)
                except OSError:
                    return
        return Server(self, Endless)

    def test_a_multi_line_reply_that_never_ends_stops_at_100_lines(self):
        server = self.endless_smtp(b"250-x\r\n")
        context = self.use_context(FakeContext())
        code, out, _err = self.run_piece("--target", f"smtp://mail.example.org:{server.port}", "--check", "tls")
        self.assertEqual(code, 1)
        self.assertEqual(records(out)[0]["detail"]["error"], "an SMTP reply of more than 100 lines")
        self.assertEqual(context.names, [])

    def test_a_reply_too_big_in_all_stops(self):
        server = self.endless_smtp(b"250-" + b"x" * 1000 + b"\r\n")  # 64 lines are already 64 KiB
        self.use_context(FakeContext())
        code, out, _err = self.run_piece("--target", f"smtp://mail.example.org:{server.port}", "--check", "tls")
        self.assertEqual(code, 1)
        self.assertEqual(records(out)[0]["detail"]["error"], "an SMTP reply of more than 65536 bytes")

    def test_a_server_that_drips_its_banner_meets_the_deadline(self):
        server = self.endless_smtp(b"2", pause=0.1, banner=None)  # a byte well inside each --timeout
        self.use_context(FakeContext())
        with mock.patch.object(piece, "DEADLINE_TIMEOUTS", 2):
            started = time.monotonic()
            code, out, _err = self.run_piece("--target", f"smtp://mail.example.org:{server.port}", "--check", "tls",
                                             "--timeout", "0.5")
        self.assertLess(time.monotonic() - started, 4)
        self.assertEqual(code, 1)
        record = records(out)[0]
        self.assertFalse(record["ok"])
        self.assertIn("took longer than the check's deadline (1 s)", record["detail"]["error"])


def verify_paths(cafile, capath):
    """ssl.get_default_verify_paths() as it would be with these built-in CA paths."""
    return ssl.DefaultVerifyPaths(None, None, "SSL_CERT_FILE", cafile, "SSL_CERT_DIR", capath)


class CaCertificates(NoNetwork):
    def setUp(self):
        super().setUp()
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        # Both variables name things that exist: the piece must not use them.
        environ = mock.patch.dict(os.environ, {"SSL_CERT_FILE": os.path.join(FIXTURES, "targets.txt"),
                                               "SSL_CERT_DIR": FIXTURES})
        never_default = mock.patch.object(ssl, "create_default_context",
                                          mock.Mock(side_effect=AssertionError("create_default_context")))
        for patch in (environ, never_default):
            patch.start()
            self.addCleanup(patch.stop)

    def built_in(self, cafile, capath):
        patch = mock.patch.object(ssl, "get_default_verify_paths", lambda: verify_paths(cafile, capath))
        patch.start()
        self.addCleanup(patch.stop)

    def test_no_ca_certificates_could_not_run_and_nothing_is_sent(self):
        connections = []

        class Count(socketserver.BaseRequestHandler):
            def handle(self):
                connections.append(1)
        server = Server(self, Count)
        self.built_in(os.path.join(self.folder, "cert.pem"), os.path.join(self.folder, "certs"))
        code, out, err = self.run_piece("--target", f"example.org:{server.port}",
                                        "--target", f"https://example.org:{server.port}/", "--check", "tls,http")
        self.assertEqual(code, 4)
        lines = records(out)
        self.assertEqual([record["ok"] for record in lines], [None, None, None, None])
        for record in lines:
            self.assertTrue(record["detail"]["error"].startswith("no CA certificates found: install them, e.g. the "
                                                                 "Install Certificates command"))
        self.assertEqual(connections, [])
        self.assertIn("0 failed, 4 could not run", err)

    def test_an_empty_ca_folder_is_no_ca(self):
        self.built_in(None, self.folder)
        with self.assertRaises(piece.CouldNotRun):
            piece.tls_context()

    def test_the_built_in_ca_folder_gives_a_strict_context(self):
        with open(os.path.join(self.folder, "0123abcd.0"), "w", encoding="utf-8") as handle:
            handle.write("not read until a handshake\n")
        self.built_in(os.path.join(self.folder, "no-cert.pem"), self.folder)
        context = piece.tls_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)


class Http(NoNetwork):
    def setUp(self):
        super().setUp()
        self.requests = requests = []
        other_port = []  # the second server's port, once it is up
        # Locations with a password and with a token in the fragment, built from parts so the
        # secret scanner does not flag this file.
        with_password = "@".join(("http://user:" + "hunter2", "other.example/"))
        with_fragment = "http://other.example/cb#" + "access_token=" + "SECRETTOKEN"

        class Site(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def version_string(self):
                return "test-server"

            def answer(self, with_body):
                requests.append({"method": self.command, "path": self.path, "headers": dict(self.headers)})
                port = self.server.server_address[1]
                routes = {"/": (301, {"Location": "/home"}),
                          "/abs": (301, {"Location": f"http://example.org:{port}/home"}),
                          "/home": (200, {"Strict-Transport-Security": "max-age=63072000",
                                          "Cache-Control": "max-age=60", "Set-Cookie": "session=s3cr3t"}),
                          "/away": (302, {"Location": "http://other.example.org/login?token=abc123&next=/"}),
                          "/loop": (302, {"Location": "/loop"}),
                          "/broken": (503, {}),
                          "/badport": (301, {"Location": "http://example.org:99999/"}),
                          "/badport-abc": (301, {"Location": "http://example.org:abc/"}),
                          "/badport-literal": (301, {"Location": "http://127.0.0.1:99999/"}),
                          # The bytes c3 a9 (UTF-8 for e-acute): send_header writes this text as latin-1.
                          "/cafe": (301, {"Location": "/caf\u00c3\u00a9 x"}),
                          "/caf%C3%A9%20x": (200, {}),
                          "/credentials": (302, {"Location": with_password}),
                          "/fragment": (302, {"Location": with_fragment}),
                          "/otherport": (301, {"Location": f"http://example.org:{other_port[0] if other_port else 1}"
                                                           f"/home#top"})}
                status, headers = routes.get(self.path.split("?")[0], (404, {}))
                body = b"<html>" + b"x" * 2000 + b"</html>"
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if with_body:
                    self.wfile.write(body)

            def do_HEAD(self):
                self.answer(False)

            def do_GET(self):
                self.answer(True)

        self.server = Server(self, Site, QuietHTTPServer)
        self.other = Server(self, Site, QuietHTTPServer)
        other_port.append(self.other.port)
        self.base = f"http://example.org:{self.server.port}"

    def probe(self, path, *argv):
        code, out, err = self.run_piece("--target", self.base + path, "--check", "http", *argv)
        return code, records(out)[0] if out.strip() else None, err

    def test_an_on_host_redirect_is_followed(self):
        code, record, _err = self.probe("/")
        self.assertEqual(code, 0)
        detail = record["detail"]
        self.assertEqual([hop["status"] for hop in detail["hops"]], [301, 200])
        self.assertEqual(detail["status"], 200)
        self.assertEqual(detail["headers"]["server"], "test-server")
        self.assertEqual(detail["headers"]["strict-transport-security"], "max-age=63072000")
        self.assertEqual(detail["headers"]["cache-control"], "max-age=60")
        self.assertNotIn("set-cookie", json.dumps(record).lower())
        self.assertNotIn("s3cr3t", json.dumps(record))

    def test_exactly_what_is_sent(self):
        self.probe("/abs")
        self.assertEqual([request["path"] for request in self.requests], ["/abs", "/home"])
        for request in self.requests:
            self.assertEqual(request["method"], "HEAD")
            self.assertEqual(request["headers"], {"Host": f"example.org:{self.server.port}",
                                                  "User-Agent": "ai-rulebook-probe", "Accept": "*/*",
                                                  "Accept-Encoding": "identity", "Connection": "close"})

    def test_a_redirect_off_the_named_host_is_not_followed(self):
        code, record, _err = self.probe("/away")
        self.assertEqual(code, 0)  # the site answered; whether 302 is right is --expect-status's job
        detail = record["detail"]
        self.assertEqual(len(self.requests), 1)
        self.assertIn("not followed", detail["stopped"])
        self.assertEqual(detail["location"], "http://other.example.org/login?token=...&next=...")
        self.assertNotIn("abc123", json.dumps(record))
        self.assertNotIn("other.example.org", self.resolved)
        code, _record, _err = self.probe("/away", "--expect-status", "200")
        self.assertEqual(code, 1)

    def test_more_than_three_redirects(self):
        code, record, _err = self.probe("/loop")
        self.assertEqual(code, 1)
        self.assertIn("more than 3 redirects", record["detail"]["error"])
        self.assertEqual(len(self.requests), 4)

    def test_an_error_status(self):
        code, record, _err = self.probe("/broken", "--format", "jsonl")
        self.assertEqual(code, 1)
        self.assertEqual(record["detail"]["error"], "status 503")
        code, _out, _err = self.run_piece("--target", self.base + "/broken", "--check", "http", "--expect-status", "503")
        self.assertEqual(code, 0)

    def test_get_reads_no_body_unless_asked(self):
        _code, record, _err = self.probe("/home", "--method", "GET")
        self.assertNotIn("body_sample", record["detail"])
        _code, record, _err = self.probe("/home", "--method", "GET", "--body-sample")
        self.assertEqual(len(record["detail"]["body_sample"]), 512)
        self.assertTrue(record["detail"]["body_sample"].startswith("<html>xxx"))

    def test_https_uses_the_name_for_sni(self):
        context = FakeContext()
        # The fake "handshake" hands the plain socket back, so the local plain HTTP server answers.
        context.wrap_socket = lambda sock, server_hostname=None: context.names.append(server_hostname) or sock
        with mock.patch.object(piece, "tls_context", lambda: context):
            code, out, _err = self.run_piece("--target", f"https://example.org:{self.server.port}/home", "--check", "http")
        self.assertEqual(code, 0)
        self.assertEqual(context.names, ["example.org"])
        self.assertEqual(records(out)[0]["detail"]["status"], 200)

    def test_text_output(self):
        code, out, err = self.run_piece("--target", self.base + "/", "--check", "http", "--format", "text")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"^ok    http  http://example\.org:\d+/  301 http://example\.org:\d+/ -> 200 "
                              r"http://example\.org:\d+/home  \(\d+ ms\)\n$")
        self.assertIn("1 ok, 0 failed, 0 could not run", err)

    def test_a_redirect_with_a_bad_port_fails_and_the_next_target_still_runs(self):
        code, out, err = self.run_piece("--target", self.base + "/badport", "--target", self.base + "/badport-abc",
                                        "--target", f"http://127.0.0.1:{self.server.port}/badport-literal",
                                        "--target", self.base + "/home", "--check", "http")
        self.assertEqual(code, 1)
        bad, abc, literal, fine = records(out)
        for record in (bad, abc, literal):
            self.assertFalse(record["ok"])
            self.assertEqual(record["detail"]["error"], "a redirect with a bad port")
        self.assertTrue(fine["ok"])
        self.assertIn("4 check(s) of 4 target(s): 1 ok, 3 failed", err)

    def test_a_location_in_raw_utf8_is_sent_percent_encoded(self):
        code, record, _err = self.probe("/cafe")
        self.assertEqual(code, 0)
        self.assertEqual([request["path"] for request in self.requests], ["/cafe", "/caf%C3%A9%20x"])
        self.assertEqual(record["detail"]["status"], 200)
        self.assertTrue(record["detail"]["hops"][1]["url"].endswith("/caf%C3%A9%20x"))

    def test_an_error_no_check_expected_is_its_record_and_the_run_goes_on(self):
        def unreadable(target, options, deadline=None):
            raise UnicodeEncodeError("ascii", "caf\xe9", 3, 4, "ordinal not in range(128)")
        with mock.patch.dict(piece.CHECK_FUNCTIONS, {"http": unreadable}):
            code, out, _err = self.run_piece("--target", self.base + "/", "--target", self.base + "/home",
                                             "--check", "http")
        self.assertEqual(code, 1)
        lines = records(out)
        self.assertEqual([record["ok"] for record in lines], [False, False])
        self.assertIn("an answer that could not be read", lines[0]["detail"]["error"])

    def test_credentials_and_fragments_in_a_location_are_never_printed(self):
        for path, shown in (("/credentials", "http://[credentials]@other.example/"),
                            ("/fragment", "http://other.example/cb")):
            for form in ("jsonl", "text"):
                code, out, _err = self.run_piece("--target", self.base + path, "--check", "http", "--format", form)
                self.assertEqual(code, 0)
                self.assertNotIn("hunter2", out)
                self.assertNotIn("SECRETTOKEN", out)
                self.assertNotIn("access_token", out)
                self.assertIn(shown, out)
                if form == "jsonl":
                    detail = records(out)[0]["detail"]
                    self.assertEqual(detail["location"], shown)
                    self.assertEqual(detail["hops"][0]["headers"]["location"], shown)
        self.assertEqual(piece.shown_url("/next#code=" + "abc"), "/next")

    def test_one_lookup_for_every_check_and_a_redirect_to_another_port(self):
        code, out, _err = self.run_piece("--target", self.base + "/otherport")  # dns, tcp and http
        self.assertEqual(code, 0)
        self.assertEqual(self.resolved, ["example.org"])
        http_record = [record for record in records(out) if record["check"] == "http"][0]
        self.assertEqual([hop["status"] for hop in http_record["detail"]["hops"]], [301, 200])
        self.assertEqual(http_record["detail"]["hops"][1]["url"], f"http://example.org:{self.other.port}/home")
        self.assertEqual([request["path"] for request in self.requests], ["/otherport", "/home"])
        self.assertEqual(self.requests[1]["headers"]["Host"], f"example.org:{self.other.port}")

    def test_a_server_that_drips_its_headers_meets_the_deadline(self):
        class Drip(socketserver.BaseRequestHandler):
            def handle(self):
                try:
                    self.request.recv(4096)
                    self.request.sendall(b"HTTP/1.1 200 OK\r\nX-Slow: ")
                    while True:
                        self.request.sendall(b"a")
                        time.sleep(0.1)
                except OSError:
                    return
        server = Server(self, Drip)
        with mock.patch.object(piece, "DEADLINE_TIMEOUTS", 2):
            started = time.monotonic()
            code, out, _err = self.run_piece("--target", f"http://example.org:{server.port}/", "--check", "http",
                                             "--timeout", "0.5")
        self.assertLess(time.monotonic() - started, 4)
        self.assertEqual(code, 1)
        self.assertIn("took longer than the check's deadline (1 s)", records(out)[0]["detail"]["error"])


class NonPublic(NoNetwork):
    """A name that resolves to a non-public address is refused, in every check; an address named
    as the target is probed. This class takes the tests' 127.0.0.1 allowance away again."""

    NAMES = {"lo.example.org": ["127.0.0.1"], "lo2.example.org": ["127.8.9.10"], "ten.example.org": ["10.1.2.3"],
             "p172.example.org": ["172.16.5.5"], "p192.example.org": ["192.168.1.10"],
             "metadata.example.org": ["169.254.169.254"], "cgnat.example.org": ["100.64.0.1"],
             "zero.example.org": ["0.0.0.0"], "mcast.example.org": ["224.0.0.251"],
             "bcast.example.org": ["255.255.255.255"], "v6lo.example.org": ["::1"], "v6zero.example.org": ["::"],
             "ula.example.org": ["fd12:3456::1"], "ll6.example.org": ["fe80::1"], "mcast6.example.org": ["ff02::1"],
             "mapped.example.org": ["::ffff:192.168.1.1"],
             "mixed.example.org": ["192.0.2.10", "192.168.1.10"],
             "docs.example.org": ["192.0.2.10", "198.51.100.7", "203.0.113.5", "2001:db8::10"],
             "public.example.org": ["93.184.215.14", "2606:2800:21f:cb07:6820:80da:af6b:8b2c"]}

    def setUp(self):
        super().setUp()
        resolver = fake_resolver(self.NAMES)

        def recording_resolver(host, *args, **kwargs):
            self.resolved.append(host)
            return resolver(host, *args, **kwargs)
        self.connected = []

        def no_connect(sock, address):
            self.connected.append(address)
            raise AssertionError(f"the piece connected to {address[0]}")
        for patch in (mock.patch.object(piece, "RESOLVE", recording_resolver),
                      mock.patch.object(piece, "ALLOW_NON_PUBLIC", ()),
                      mock.patch.object(piece, "tls_context", lambda: FakeContext())):
            patch.start()
            self.addCleanup(patch.stop)
        self.no_connect = no_connect

    def test_every_check_of_such_a_name_is_refused_and_nothing_connects(self):
        refused = [name for name in self.NAMES if name not in ("docs.example.org", "public.example.org")]
        with mock.patch.object(socket.socket, "connect", self.no_connect):
            for name in refused:
                self.resolved.clear()
                code, out, err = self.run_piece("--target", f"https://{name}/")
                self.assertEqual(code, 1, name)
                lines = records(out)
                self.assertEqual([record["check"] for record in lines], ["dns", "tcp", "tls", "http"], name)
                for record in lines:
                    self.assertFalse(record["ok"], name)
                    self.assertIn("resolves to a non-public address", record["detail"]["error"], name)
                    self.assertIn("name the address itself to probe it", record["detail"]["error"], name)
                self.assertEqual(self.resolved, [name])  # looked up once, for all four checks
        self.assertEqual(self.connected, [])

    def test_the_refusal_names_the_address(self):
        with mock.patch.object(socket.socket, "connect", self.no_connect):
            _code, out, _err = self.run_piece("--target", "metadata.example.org", "--target", "mixed.example.org",
                                              "--check", "dns,tcp")
        metadata_dns, metadata_tcp, mixed_dns, _mixed_tcp = records(out)
        self.assertIn("non-public address 169.254.169.254", metadata_dns["detail"]["error"])
        self.assertEqual(metadata_dns["detail"]["a"], ["169.254.169.254"])
        self.assertIn("non-public address 169.254.169.254", metadata_tcp["detail"]["error"])
        self.assertIn("non-public address 192.168.1.10", mixed_dns["detail"]["error"])

    def test_documentation_and_public_addresses_are_allowed(self):
        code, out, _err = self.run_piece("--target", "docs.example.org", "--target", "public.example.org",
                                         "--check", "dns")
        self.assertEqual(code, 0)
        docs, public = records(out)
        self.assertEqual(docs["detail"]["a"], ["192.0.2.10", "198.51.100.7", "203.0.113.5"])
        self.assertTrue(public["ok"])

    def test_an_address_named_as_the_target_is_probed_without_a_lookup(self):
        server = Server(self, socketserver.BaseRequestHandler)
        code, out, _err = self.run_piece("--target", f"127.0.0.1:{server.port}", "--check", "dns,tcp")
        self.assertEqual(code, 0)
        dns_record, tcp_record = records(out)
        self.assertEqual(dns_record["detail"], {"name": "127.0.0.1", "a": ["127.0.0.1"], "aaaa": []})
        self.assertEqual(tcp_record["detail"]["address"], "127.0.0.1")
        self.assertEqual(self.resolved, [])

    def test_the_networks(self):
        for address in ("127.0.0.1", "10.0.0.1", "172.31.255.255", "192.168.0.1", "169.254.169.254", "100.127.0.1",
                        "0.0.0.0", "224.0.0.1", "255.255.255.255", "::", "::1", "fc00::1", "fdff::1", "fe80::1",
                        "ff02::1", "::ffff:10.0.0.1", "::ffff:127.0.0.1"):
            self.assertTrue(piece.non_public(address), address)
        for address in ("192.0.2.1", "198.51.100.1", "203.0.113.1", "2001:db8::1", "1.1.1.1", "172.32.0.1",
                        "100.128.0.1", "2606:4700::1111", "::ffff:192.0.2.1"):
            self.assertFalse(piece.non_public(address), address)


if __name__ == "__main__":
    unittest.main()
