#!/usr/bin/env python3
"""probe-outside: look at a site or a mail server from outside, the way a visitor's machine sees it:
its name, its port, its certificate and its web answer. One record per check.

What it does
  For each target named on the command line or in a file, runs the checks asked for and prints:
    {"target": "https://example.org/", "check": "http", "ok": true,
     "detail": {"status": 301, "location": "https://www.example.org/", ...}, "ms": 84}
  "ok" is true (passed), false (failed: the answer was wrong, or there was none) or null (the probe
  could not run here, for example this machine has no route to the address). Checks:
    dns   the A and AAAA addresses of the name, through this machine's resolver
          (socket.getaddrinfo), looked up once per target and used by all its checks and redirects.
          With --expect-ip, ok only when every address found is one of them. MX, TXT and NS are not
          in Python's standard library: collect them with `dig` at the delegated nameservers and
          check them with dns-expect.
    tcp   a TCP connection to the port (each address of the name in turn, until one answers).
    tls   a TLS handshake with SNI = the name, the certificate verified against this machine's
          CA certificates, the name checked: subject, issuer, SAN, notBefore, notAfter, days left,
          SHA-256 fingerprint, TLS version; on Python 3.13 or newer also how many certificates the
          server sent and how many the verified chain has. A failed verification says why ("unable
          to get local issuer certificate" is a missing intermediate). With --starttls smtp (or an
          smtp:// target) the SMTP dance comes first: banner, EHLO, STARTTLS.
    http  a HEAD (or --method GET) of the URL's path: status, the redirect it gives, and the headers
          server, strict-transport-security, location, cache-control, expires, age, last-modified,
          etag, content-type. Never cookies, never the body (unless --body-sample: its first 512
          bytes). A redirect to the same host (another port or scheme too) is followed, up to 3
          times; one to another host is reported and not followed.

Targets
  host                a name or an address: dns, tcp and tls on port 443 (25 with --starttls smtp)
  host:port, [v6]:port the same on that port
  https://host[:port]/path   dns, tcp, tls and http        http://host[:port]/path   dns, tcp, http
  smtp://host[:port]  dns, tcp and tls after STARTTLS, port 25 by default (587 for submission)
  --check dns,tcp,tls,http picks the checks for every target. Refused, before anything is sent:
  wildcards (*, ?), address ranges and networks (192.0.2.0/24, 192.0.2.1-9), addresses in a short
  or hex form (0x7f000001, 127.1), user names or passwords in a URL, query strings (they can carry
  a token), a target left with no check (http://... with --check tls), more than --max-targets
  targets (at most 200).
  A NAME that resolves to a non-public address (loopback, private, link-local and cloud metadata,
  CGNAT, unspecified, multicast, IPv6 ULA) is not probed: every check of it fails with "resolves to
  a non-public address". Name the address itself to probe it. Documentation ranges (192.0.2.0/24,
  198.51.100.0/24, 203.0.113.0/24, 2001:db8::/32) are allowed.

Why
  After every cutover a site and its mail had to be checked from outside: the status and the
  redirect chain, the certificate for the right name with its whole chain, STARTTLS on the mail
  ports. A lax check (certificate verification off) once said "fine" for a server that sent no
  intermediate certificate, which strict clients refused. And seven sites still pointed at a dead
  server after a move. This piece does those checks the same strict way every time, and only to
  the hosts you name.

Usage
  probe-outside.py --target https://example.org/ --target https://www.example.org/ --format text
  probe-outside.py --target smtp://mail.example.org:25 --target smtp://mail.example.org:587 --target mail.example.org:993
  probe-outside.py --targets sites.txt --check dns --expect-ip 192.0.2.10 --expect-ip 2001:db8::10
  probe-outside.py --targets sites.txt --check dns --format dig | dns-expect.py --expect dns.expect
  probe-outside.py --targets sites.txt --dry-run --format text      what would go out; sends nothing

Options
  --target T          a target (repeatable)          --targets FILE   one target a line ("-": stdin)
  --check LIST        dns,tcp,tls,http (default: by the kind of target, as above)
  --starttls smtp     for host[:port] targets: SMTP STARTTLS before the TLS handshake
  --timeout SECONDS   for each connection and each read (default 5); each check also stops after
                      6 times this in all
  --method HEAD|GET   the http request (default HEAD)   --body-sample  with GET: the first 512 bytes
  --expect-status N,M http is ok only with one of these final statuses (default: any below 400)
  --expect-ip ADDR    dns is ok only when every address found is one of these (repeatable)
  --max-targets N     refuse more targets than this (default 50, at most 200)
  --dry-run           print what each check would send, send nothing, look nothing up
  --format jsonl|text|dig   dig: the dns answers as `dig` answer lines, for dns-expect

What goes out, exactly
  dns   one getaddrinfo() call per named host, to this machine's resolver (none for an address).
  tcp   a TCP connect, then close. Nothing is written.
  tls   a ClientHello with SNI = the name, then close. On mail targets (smtp:// or --starttls smtp)
        SMTP first: "EHLO ai-rulebook-probe.invalid", "STARTTLS", and after the handshake "QUIT".
  http  "HEAD /path HTTP/1.1" (or GET) with only these headers: Host, User-Agent: ai-rulebook-probe,
        Accept: */*, Accept-Encoding: identity, Connection: close. No cookie, no Authorization, no
        body, no proxy. Each redirect followed on the host (to another port or scheme too) is the
        same request for the new path, percent-encoded.

Reads: the targets file, if named; OpenSSL's built-in CA file and CA folder (not SSL_CERT_FILE or
SSL_CERT_DIR: no environment variable is used, proxies included). Changes nothing.
Calls: the network, only to the targets named (see above). Nothing else.
Exit codes: 0 every check passed (or --dry-run); 1 a check failed (also when another could not
run); 2 bad command line or a refused target (then nothing was sent); 4 a probe could not run here
and none failed, or the targets file can't be read.
"""
import errno
import hashlib
import http.client
import ipaddress
import os
import re
import socket
import sys
import threading
import time
import urllib.parse

try:
    import ssl
except ImportError:  # a Python built without OpenSSL: tls and https checks can't run
    ssl = None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

CHECKS = ("dns", "tcp", "tls", "http")
NOT_IN_STDLIB = ("mx", "txt", "ns", "cname", "soa", "srv", "caa", "ptr")
USER_AGENT = "ai-rulebook-probe"
EHLO_NAME = "ai-rulebook-probe.invalid"
REDIRECTS = (301, 302, 303, 307, 308)
MAX_REDIRECTS = 3
BODY_SAMPLE_BYTES = 512
SHOWN_HEADERS = ("server", "strict-transport-security", "location", "cache-control", "expires", "age",
                 "last-modified", "etag", "content-type")
DEFAULT_PORTS = {"https": 443, "http": 80, "smtp": 25}
MAX_SMTP_REPLY = 65536        # bytes in one SMTP reply, all its lines together
MAX_SMTP_LINES = 100          # lines in one SMTP reply ("250-..." lines and the last)
MAX_TARGETS = 200             # the ceiling of --max-targets: probes check named hosts, they do not scan
DEADLINE_TIMEOUTS = 6         # a check's overall deadline, in --timeout's: a server that drips can't hold it
# Path and query characters sent as they are; everything else (spaces, controls, non-ASCII) is %XX.
URL_SAFE = "/?%:@!$&'()*+,;=-._~"
# Errors that say something about this machine, not about the target: then the probe "could not run".
LOCAL_ERRNOS = {errno.ENETUNREACH, errno.EACCES, errno.EPERM, errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL}
CERT_NAMES = {"commonName": "CN", "organizationName": "O", "organizationalUnitName": "OU",
              "countryName": "C", "stateOrProvinceName": "ST", "localityName": "L"}
LABEL = re.compile(r"^[A-Za-z0-9_](?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9_])?$")
# Where a NAME must not lead: this machine, the local network, the cloud's metadata service. An
# address written as the target is probed anyway (the operator named it). Documentation ranges
# (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24, 2001:db8::/32) are not here: they reach nothing
# internal, and the tests use them.
NON_PUBLIC = tuple(ipaddress.ip_network(network) for network in (
    "0.0.0.0/8",        # "this network", 0.0.0.0 included
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",  # private
    "100.64.0.0/10",    # CGNAT
    "127.0.0.0/8",      # loopback
    "169.254.0.0/16",   # link-local, cloud metadata (169.254.169.254) included
    "224.0.0.0/4",      # multicast
    "240.0.0.0/4",      # reserved, 255.255.255.255 included
    "::/96",            # :: and ::1, and the old IPv4-compatible form
    "fc00::/7",         # unique local
    "fe80::/10", "fec0::/10",  # link-local, the old site-local
    "ff00::/8"))        # multicast
# Networks a NAME may lead to although they are in NON_PUBLIC. Empty: only the tests put 127.0.0.1
# here, to reach their local servers by name. No option or environment variable sets it.
ALLOW_NON_PUBLIC = ()

# The resolver every check uses, so tests can put a fake one here and no test ever asks real DNS.
RESOLVE = socket.getaddrinfo


class Failed(Exception):
    """A check that got a wrong answer or none: ok false. `facts` go into the record's detail."""

    def __init__(self, message, **facts):
        super().__init__(message)
        self.facts = facts


class CouldNotRun(Failed):
    """A check this machine could not make (no route, not allowed, no ssl module): ok null."""


# ---------------------------------------------------------------- targets


class Target:
    """One named target: what was written, its kind (host, http, https, smtp), host, port, path.
    `resolved` keeps its one lookup (see resolve())."""

    def __init__(self, text, kind, host, port, path):
        self.text, self.kind, self.host, self.port, self.path = text, kind, host, port, path
        self.literal = is_address(host)
        self.resolved = None

    def port_for(self, starttls):
        """The port for tcp and tls: the one written, else the kind's default."""
        if self.port:
            return self.port
        if self.kind == "host":
            return 25 if starttls else 443
        return DEFAULT_PORTS[self.kind]

    def url(self):
        """The URL the http check starts from: the target's own, or https://host[:port]/."""
        if self.kind in ("http", "https"):
            scheme = self.kind
        else:
            scheme = "http" if self.port == 80 else "https"
        port = self.port if self.port and self.port != DEFAULT_PORTS[scheme] else None
        return f"{scheme}://{netloc(self.host, port)}{self.path or '/'}"


def is_address(host):
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def netloc(host, port=None):
    """host[:port] as a URL or a Host header writes it (an IPv6 address in brackets)."""
    shown = f"[{host}]" if ":" in host else host
    return f"{shown}:{port}" if port else shown


def check_host(host):
    """The host, lower case, if it names one host; ValueError saying why it is refused otherwise."""
    if not host:
        raise ValueError("no host")
    if any(char in host for char in "*?/,[]% \t"):
        raise ValueError("only a name or one address: no wildcards, ranges or networks")
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    name = host.rstrip(".").lower()
    labels = name.split(".")
    if len(name) > 253 or not all(LABEL.match(label) for label in labels):
        raise ValueError("not a host name")
    if all(re.fullmatch(r"[0-9-]+", label) for label in labels):
        raise ValueError("looks like an address range or a part of an address, not one address")
    if labels[-1].isdigit():
        raise ValueError("not a full address and not a name (a name's last part is not a number)")
    try:
        socket.inet_aton(name)  # a local parse, nothing is sent: is it 0x7f000001, 0x7f.0x1 ...?
    except (OSError, ValueError):
        return name
    raise ValueError("an address in a short or hex form: write it as a dotted address (a.b.c.d)")


def parse_target(text):
    """A Target from one written target; ValueError saying why it is refused."""
    text = text.strip()
    if "://" in text:
        parts = urllib.parse.urlsplit(text)
        kind = parts.scheme.lower()
        if kind not in DEFAULT_PORTS:
            raise ValueError("only http://, https:// and smtp:// URLs")
        if "@" in parts.netloc:
            raise ValueError("a user name or password in the URL: probes send no credentials")
        if parts.query:
            raise ValueError("a query string can carry a token: probe the path without it")
        try:
            port = parts.port
        except ValueError:
            raise ValueError("a bad port")
        if port == 0:
            raise ValueError("a bad port")
        if kind == "smtp" and parts.path not in ("", "/"):
            raise ValueError("an smtp:// target has no path")
        path = "" if kind == "smtp" else (parts.path or "/")
        return Target(text.split("#", 1)[0], kind, check_host(parts.hostname or ""), port, path)
    match = re.fullmatch(r"\[([0-9A-Fa-f:.]+)\](?::(\d+))?", text)
    if match:
        host, port = match.group(1), match.group(2)
    elif text.count(":") == 1:
        host, port = text.split(":")
    else:
        host, port = text, None  # a name, an IPv4 address, or an IPv6 address without a port
    if port is not None and not (port.isdigit() and 0 < int(port) < 65536):
        raise ValueError("a bad port")
    return Target(text, "host", check_host(host), int(port) if port else None, "")


def read_target_lines(path):
    """The targets in a file, one a line; blank lines and # comments skipped."""
    try:
        if path == "-":
            text = sys.stdin.read()
        else:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
    except (OSError, UnicodeDecodeError) as error:
        raise common.ToolError(f"can't read {path}: {getattr(error, 'strerror', None) or error}")
    lines = []
    for number, line in enumerate(text.splitlines(), start=1):
        line = re.split(r"\s#", line, maxsplit=1)[0].strip()  # "#" after a space starts a comment
        if line and not line.startswith("#"):
            lines.append((f"{path} line {number}", line))
    return lines


def checks_for(target, chosen, starttls):
    """The checks one target gets: --check's, else the kind's own. tls never on plain http://."""
    if chosen:
        checks = list(chosen)
    elif target.kind in ("http", "https"):
        checks = ["dns", "tcp", "tls", "http"]
    else:
        checks = ["dns", "tcp", "tls"]
    if target.kind == "http" and "tls" in checks:
        checks.remove("tls")
    if (target.kind == "smtp" or (target.kind == "host" and starttls)) and "http" in checks:
        checks.remove("http")
    return checks


# ---------------------------------------------------------------- the network, in one place


def describe(error):
    """(could this machine not run it, a one-line reason) for an error a probe met."""
    if ssl is not None and isinstance(error, ssl.SSLCertVerificationError):
        return False, f"certificate not verified: {error.verify_message or error.reason or error}"
    if ssl is not None and isinstance(error, ssl.SSLError):
        return False, f"TLS failed: {error.reason or error}"
    if isinstance(error, socket.gaierror):
        return False, f"name does not resolve: {error.strerror or error}"
    if isinstance(error, (socket.timeout, TimeoutError)):
        return False, "timed out"
    if isinstance(error, ConnectionRefusedError):
        return False, "connection refused"
    if isinstance(error, ConnectionResetError):
        return False, "connection reset"
    if isinstance(error, http.client.HTTPException):
        return False, f"not an HTTP answer: {type(error).__name__}"
    if isinstance(error, OSError) and error.errno in LOCAL_ERRNOS:
        return True, f"could not run here: {error.strerror or error}"
    return False, getattr(error, "strerror", None) or str(error) or type(error).__name__


class Deadline:
    """One check's overall deadline. When it passes, every socket the check opened is shut down,
    so a read waiting on a server that drips its answer returns at once."""

    def __init__(self, seconds):
        self.seconds, self.at = seconds, time.monotonic() + seconds
        self.expired, self.done, self.sockets = False, False, []
        self.lock = threading.Lock()
        self.timer = threading.Timer(seconds, self.expire)
        self.timer.daemon = True
        self.timer.start()

    def remaining(self, timeout):
        """`timeout`, or less when the deadline is nearer."""
        return max(0.001, min(timeout, self.at - time.monotonic()))

    def watch(self, sock):
        with self.lock:
            self.sockets.append(sock)
            if self.expired:
                shut(sock)
        return sock

    def expire(self):
        with self.lock:
            if self.done:
                return
            self.expired = True
            for sock in self.sockets:
                shut(sock)

    def finish(self):
        with self.lock:
            self.done = True
        self.timer.cancel()


def shut(sock):
    """Shut a socket's connection down from another thread (TLS or not); a closed one is left alone."""
    try:
        socket.socket.shutdown(sock, socket.SHUT_RDWR)
    except (OSError, ValueError):
        pass


def non_public(address):
    """Whether a name must not lead to `address` (see NON_PUBLIC)."""
    ip = ipaddress.ip_address(address)
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if any(ip in network for network in ALLOW_NON_PUBLIC):
        return False
    return any(ip in network for network in NON_PUBLIC)


def look_up(target):
    """The target's one lookup: {"order": [(family, address)], "a", "aaaa", "error"}."""
    found = {"order": [], "a": [], "aaaa": [], "error": None}
    if target.literal:
        family = socket.AF_INET6 if ":" in target.host else socket.AF_INET
        found["order"].append((family, target.host))
        found["aaaa" if family == socket.AF_INET6 else "a"].append(target.host)
        return found
    try:
        infos = RESOLVE(target.host, None, 0, socket.SOCK_STREAM)
    except OSError as error:
        local, reason = describe(error)
        found["error"] = (CouldNotRun if local else Failed, reason)
        return found
    for family, _kind, _proto, _name, sockaddr in infos:
        if family not in (socket.AF_INET, socket.AF_INET6):
            continue
        address = str(ipaddress.ip_address(sockaddr[0].split("%")[0]))
        bucket = found["aaaa" if family == socket.AF_INET6 else "a"]
        if address not in bucket:
            bucket.append(address)
            found["order"].append((family, address))
    refused = [address for _family, address in found["order"] if non_public(address)]
    if refused:
        found["error"] = (Failed, f"resolves to a non-public address {refused[0]}: name the address "
                                  f"itself to probe it")
    return found


def resolve(target):
    """The target's addresses, looked up once and kept for all its checks and redirects. Raises
    Failed (or CouldNotRun) with name, a and aaaa when the lookup failed or led somewhere refused."""
    if target.resolved is None:
        target.resolved = look_up(target)
    found = target.resolved
    if found["error"]:
        kind, message = found["error"]
        raise kind(message, name=target.host, a=list(found["a"]), aaaa=list(found["aaaa"]))
    return found


def connect(target, port, timeout, deadline=None):
    """A connected socket to the first address of the target that answers on `port`.

    Returns (socket, address). Raises Failed when none answers (each address with its reason in
    "tried"), CouldNotRun when every reason is about this machine."""
    found = resolve(target)
    tried, all_local = [], True
    for family, address in found["order"]:
        if deadline is not None and deadline.expired:
            break
        sockaddr = (address, port, 0, 0) if family == socket.AF_INET6 else (address, port)
        try:
            sock = socket.socket(family, socket.SOCK_STREAM)
        except OSError as error:  # this machine has no IPv6, for example
            local, reason = describe(error)
            all_local = all_local and local
            tried.append({"address": address, "error": reason})
            continue
        sock.settimeout(timeout if deadline is None else deadline.remaining(timeout))
        try:
            if deadline is not None:
                deadline.watch(sock)
            sock.connect(sockaddr)
            sock.settimeout(timeout)
            return sock, address
        except OSError as error:
            sock.close()
            local, reason = describe(error)
            all_local = all_local and local
            tried.append({"address": address, "error": reason})
        except BaseException:
            sock.close()  # never leave a socket open, whatever stopped the connect
            raise
    if not tried:
        raise Failed("the name has no address")
    reasons = "; ".join(f"{item['address']}: {item['error']}" for item in tried)
    raise (CouldNotRun if all_local else Failed)(f"could not connect to port {port}: {reasons}", tried=tried)


def tls_context():
    """The strict context every handshake uses: TLS client, the name checked, the certificate
    verified against OpenSSL's built-in CA file and CA folder (and on Windows the system stores).
    Never SSL_CERT_FILE or SSL_CERT_DIR: OpenSSL reads those only through set_default_verify_paths(),
    which create_default_context() calls and this does not. CouldNotRun when no CA certificate is
    there at all (a python.org macOS build before its Install Certificates command)."""
    if ssl is None:
        raise CouldNotRun("this Python has no ssl module")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # verify_mode CERT_REQUIRED, check_hostname on
    paths = ssl.get_default_verify_paths()
    cafile = paths.openssl_cafile if paths.openssl_cafile and os.path.isfile(paths.openssl_cafile) else None
    capath = paths.openssl_capath if paths.openssl_capath and os.path.isdir(paths.openssl_capath) else None
    if capath is not None:
        try:
            if not os.listdir(capath):
                capath = None  # an empty folder holds no CA
        except OSError:
            capath = None
    loaded = False
    if cafile or capath:
        try:
            context.load_verify_locations(cafile=cafile, capath=capath)
            loaded = True
        except (OSError, ValueError):
            pass
    if sys.platform == "win32":
        loaded = load_windows_stores(context) or loaded
    if not loaded:
        raise CouldNotRun("no CA certificates found: install them, e.g. the Install Certificates command "
                          "of a python.org macOS Python, or the ca-certificates package")
    return context


def load_windows_stores(context):
    """The Windows CA and ROOT stores' server-authentication certificates into `context`."""
    certs = bytearray()
    for store in ("CA", "ROOT"):
        try:
            for cert, encoding, trust in ssl.enum_certificates(store):
                if encoding == "x509_asn" and (trust is True or ssl.Purpose.SERVER_AUTH.oid in trust):
                    certs.extend(cert)
        except OSError:
            continue
    if not certs:
        return False
    try:
        context.load_verify_locations(cadata=bytes(certs))
        return True
    except (OSError, ValueError):
        return False


def handshake(sock, host, context, deadline=None):
    """The TLS handshake on a connected socket, SNI = host, verified. Failed says why it was refused."""
    try:
        tls = context.wrap_socket(sock, server_hostname=host)
    except OSError as error:
        local, reason = describe(error)
        facts = {"verified": False}
        if ssl is not None and isinstance(error, ssl.SSLCertVerificationError):
            facts["verify_code"] = error.verify_code
        raise (CouldNotRun if local else Failed)(reason, **facts)
    if deadline is not None:
        deadline.watch(tls)
    return tls


# ---------------------------------------------------------------- checks


def check_dns(target, options, deadline=None):
    """The name's A and AAAA addresses; with --expect-ip, every one must be expected."""
    found = resolve(target)
    a, aaaa = list(found["a"]), list(found["aaaa"])
    detail = {"name": target.host, "a": a, "aaaa": aaaa}
    if not a and not aaaa:
        raise Failed("no A or AAAA address", **detail)
    if options.expect_ip:
        unexpected = [address for address in a + aaaa if address not in options.expect_ip]
        detail["unexpected"] = unexpected
        if unexpected:
            raise Failed(f"addresses nobody expected: {', '.join(unexpected)}", **detail)
    return detail


def check_tcp(target, options, deadline=None):
    """A TCP connection to the port, then close."""
    port = target.port_for(options.starttls)
    sock, address = connect(target, port, options.timeout, deadline)
    sock.close()
    return {"name": target.host, "port": port, "address": address}


class SmtpReader:
    """Reads SMTP replies from a socket byte by byte up to each reply's end, so nothing the TLS
    handshake needs is read into a buffer. One reply: at most MAX_SMTP_LINES lines and
    MAX_SMTP_REPLY bytes; the check's deadline bounds the time."""

    def __init__(self, sock):
        self.sock = sock

    def line(self, budget):
        data = b""
        while not data.endswith(b"\n"):
            chunk = self.sock.recv(1)
            if not chunk:
                raise Failed("the server closed the connection during SMTP")
            data += chunk
            if len(data) > budget:
                raise Failed(f"an SMTP reply of more than {MAX_SMTP_REPLY} bytes")
        return data.decode("ascii", errors="replace").rstrip("\r\n"), len(data)

    def reply(self):
        """(code, [text of each line]) of one reply (multi-line: "250-..." up to "250 ...")."""
        lines, budget = [], MAX_SMTP_REPLY
        while True:
            if len(lines) >= MAX_SMTP_LINES:
                raise Failed(f"an SMTP reply of more than {MAX_SMTP_LINES} lines")
            line, size = self.line(budget)
            budget -= size
            if len(line) < 3 or not line[:3].isdigit():
                raise Failed(f"not an SMTP reply: {common.shown(line[:80])}")
            lines.append(line[4:])
            if len(line) == 3 or line[3] == " ":
                return int(line[:3]), lines


def smtp_starttls(sock):
    """Banner, EHLO, STARTTLS on a connected socket. Returns the banner (shown), or raises Failed."""
    reader = SmtpReader(sock)
    code, lines = reader.reply()
    banner = common.shown(lines[0][:200]) if lines else ""
    if code != 220:
        raise Failed(f"SMTP banner {code}, not 220", smtp_banner=banner)
    sock.sendall(f"EHLO {EHLO_NAME}\r\n".encode("ascii"))
    code, lines = reader.reply()
    if code != 250:
        raise Failed(f"EHLO answered {code}, not 250", smtp_banner=banner)
    extensions = [line.split()[0].upper() for line in lines[1:] if line.split()]
    if "STARTTLS" not in extensions:
        raise Failed("the server does not offer STARTTLS", smtp_banner=banner, smtp_extensions=extensions)
    sock.sendall(b"STARTTLS\r\n")
    code, _lines = reader.reply()
    if code != 220:
        raise Failed(f"STARTTLS answered {code}, not 220", smtp_banner=banner)
    return banner


def name_of(rdns):
    """A certificate subject or issuer, as getpeercert() gives it, as "CN=example.org, O=..."."""
    parts = []
    for rdn in rdns or ():
        for key, value in rdn:
            parts.append(f"{CERT_NAMES.get(key, key)}={value}")
    return ", ".join(parts)


def iso_time(text):
    """A certificate time ("Mar  1 12:00:00 2027 GMT") as seconds and as ISO 8601 UTC."""
    seconds = ssl.cert_time_to_seconds(text)
    return seconds, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def certificate_facts(peer, der, now):
    """The facts of a verified peer certificate (getpeercert() and its DER bytes) at time `now`."""
    not_after_seconds, not_after = iso_time(peer["notAfter"])
    facts = {"subject": name_of(peer.get("subject")), "issuer": name_of(peer.get("issuer")),
             "san": [f"{kind}:{value}" for kind, value in peer.get("subjectAltName") or ()],
             "not_before": iso_time(peer["notBefore"])[1] if peer.get("notBefore") else None,
             "not_after": not_after, "days_left": int((not_after_seconds - now) // 86400),
             "sha256": hashlib.sha256(der).hexdigest() if der else None}
    return facts


def chain_lengths(tls):
    """(certificates the server sent, certificates in the verified chain), or None each where this
    Python can't tell (both need 3.13 or newer)."""
    lengths = []
    for method in ("get_unverified_chain", "get_verified_chain"):
        function = getattr(tls, method, None)
        try:
            lengths.append(len(function()) if function else None)
        except (OSError, ValueError, TypeError):
            lengths.append(None)
    return tuple(lengths)


def check_tls(target, options, deadline=None):
    """A verified TLS handshake with SNI = the name (after STARTTLS for smtp), and the certificate."""
    port = target.port_for(options.starttls)
    starttls = "smtp" if target.kind == "smtp" or (target.kind == "host" and options.starttls) else None
    context = tls_context()  # before connecting: with no CA certificates nothing is sent
    sock, address = connect(target, port, options.timeout, deadline)
    facts = {"name": target.host, "port": port, "address": address, "starttls": starttls}
    try:
        if starttls:
            try:
                facts["smtp_banner"] = smtp_starttls(sock)
            except Failed as failed:
                failed.facts = dict(facts, **failed.facts)
                raise
            except OSError as error:
                raise Failed(describe(error)[1], **facts)
        try:
            tls = handshake(sock, target.host, context, deadline)
        except Failed as failed:
            failed.facts = dict(facts, **failed.facts)
            raise
        try:
            facts["verified"], facts["verify_code"] = True, 0
            facts["version"] = tls.version()
            facts.update(certificate_facts(tls.getpeercert(), tls.getpeercert(binary_form=True), time.time()))
            facts["chain_certs"], facts["verified_chain"] = chain_lengths(tls)
            if starttls:
                try:
                    tls.sendall(b"QUIT\r\n")
                except OSError:
                    pass  # the answer is already in hand; a server that hangs up first is fine
        finally:
            tls.close()
    finally:
        sock.close()
    return facts


def shown_url(url):
    """A URL to print: never its fragment (a redirect can carry a token there), a user name or
    password as [credentials], a query's values as "..."."""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return "(not a URL)"
    where = parts.netloc
    if "@" in where:
        where = "[credentials]@" + where.rsplit("@", 1)[1]
    query = parts.query
    if query:
        query = "&".join(f"{pair.split('=', 1)[0]}=..." for pair in query.split("&") if pair)
    return common.shown(urllib.parse.urlunsplit((parts.scheme, where, parts.path, query, "")))


def on_the_wire(text):
    """A path or query as sent: spaces, controls and non-ASCII percent-encoded (a Location's raw
    bytes, kept in surrogates, as they were; other text as UTF-8)."""
    return urllib.parse.quote(text, safe=URL_SAFE, errors="surrogateescape")


def from_header(value):
    """A header value as text: http.client decodes header bytes as latin-1; this takes them back
    and reads them as UTF-8, keeping bytes that are not UTF-8 (as surrogates)."""
    return value.encode("latin-1", "replace").decode("utf-8", "surrogateescape")


def request_once(url, options, target, context, deadline=None):
    """One HEAD or GET of `url`, with only the headers listed in the docstring. Returns its facts."""
    parts = urllib.parse.urlsplit(url)
    scheme, host = parts.scheme, parts.hostname
    try:
        port = parts.port or DEFAULT_PORTS[scheme]
    except ValueError:
        raise Failed("a bad port")
    path = on_the_wire(parts.path or "/") + (f"?{on_the_wire(parts.query)}" if parts.query else "")
    sock, address = connect(target, port, options.timeout, deadline)
    try:
        if scheme == "https":
            sock = handshake(sock, host, context, deadline)
        connection = http.client.HTTPConnection(host, port, timeout=options.timeout)
        connection.sock = sock  # our own socket: connected to a resolved address, TLS already done
        connection.putrequest(options.method, path, skip_host=True, skip_accept_encoding=True)
        connection.putheader("Host", netloc(host, None if port == DEFAULT_PORTS[scheme] else port))
        connection.putheader("User-Agent", USER_AGENT)
        connection.putheader("Accept", "*/*")
        connection.putheader("Accept-Encoding", "identity")
        connection.putheader("Connection", "close")
        connection.endheaders()
        response = connection.getresponse()
        hop = {"url": shown_url(url), "address": address, "status": response.status,
               "reason": common.shown(response.reason or "")[:100], "headers": {}}
        for name in SHOWN_HEADERS:
            value = response.getheader(name)
            if value is not None:
                hop["headers"][name] = shown_url(value) if name == "location" else common.shown(value)[:300]
        location = response.getheader("location")
        if options.method == "GET" and options.body_sample:
            hop["body_sample"] = common.shown(response.read(BODY_SAMPLE_BYTES).decode("utf-8", errors="replace"))
        connection.close()
        return hop, location
    finally:
        sock.close()


def check_http(target, options, deadline=None):
    """The request, and the redirects on the same host (up to 3). ok: --expect-status, else < 400."""
    url = target.url()
    hops = []
    facts = {"url": shown_url(url), "method": options.method, "hops": hops}
    context = None
    while True:
        try:
            if url.startswith("https:") and context is None:
                context = tls_context()
            hop, location = request_once(url, options, target, context, deadline)
        except Failed as failed:
            failed.facts = dict(facts, **failed.facts)
            raise
        except (OSError, http.client.HTTPException, ValueError) as error:
            local, reason = describe(error)
            raise (CouldNotRun if local else Failed)(reason, **facts)
        hops.append(hop)
        facts.update(status=hop["status"], location=hop["headers"].get("location"), headers=hop["headers"])
        if hop["status"] not in REDIRECTS or not location:
            break
        try:
            parts = urllib.parse.urlsplit(urllib.parse.urljoin(url, from_header(location.strip())))
            host = parts.hostname or ""
        except ValueError:
            raise Failed("a redirect to something that is not a URL", **facts)
        if parts.scheme not in ("http", "https") or host != target.host or "@" in parts.netloc:
            facts["stopped"] = "a redirect off the named host, not followed (name it as a target to probe it)"
            break
        try:
            port = parts.port
        except ValueError:
            port = 0
        if port == 0:
            raise Failed("a redirect with a bad port", **facts)
        if len(hops) > MAX_REDIRECTS:
            raise Failed(f"more than {MAX_REDIRECTS} redirects on the host", **facts)
        url = urllib.parse.urlunsplit((parts.scheme, parts.netloc, on_the_wire(parts.path or "/"),
                                       on_the_wire(parts.query), ""))
    if "body_sample" in hops[-1]:
        facts["body_sample"] = hops[-1]["body_sample"]
    status = facts["status"]
    if options.expect_status:
        if status not in options.expect_status:
            raise Failed(f"status {status}, expected {', '.join(map(str, options.expect_status))}", **facts)
    elif status >= 400:
        raise Failed(f"status {status}", **facts)
    return facts


CHECK_FUNCTIONS = {"dns": check_dns, "tcp": check_tcp, "tls": check_tls, "http": check_http}


def run_check(target, check, options):
    """One record: the check's facts, ok true / false / null, and how long it took. Whatever goes
    wrong in one check becomes its record; the other checks and targets still run."""
    started = time.monotonic()
    deadline = Deadline(DEADLINE_TIMEOUTS * options.timeout)
    try:
        detail, ok = CHECK_FUNCTIONS[check](target, options, deadline), True
    except CouldNotRun as failed:
        detail, ok = dict(failed.facts, error=str(failed)), None
    except Failed as failed:
        detail, ok = dict(failed.facts, error=str(failed)), False
    except (OSError, http.client.HTTPException) as error:
        local, reason = describe(error)
        detail, ok = {"error": reason}, None if local else False
    except (ValueError, UnicodeError) as error:  # an answer this piece could not read
        detail, ok = {"error": f"an answer that could not be read: {common.shown(str(error))[:200]}"}, False
    finally:
        deadline.finish()
    if deadline.expired:  # its sockets were shut: what it read may be cut short, so never "ok"
        detail, ok = dict(detail, error=f"took longer than the check's deadline ({deadline.seconds:g} s): "
                                        f"the server answers too slowly or drips its answer"), False
    return {"target": target.text, "check": check, "ok": ok, "detail": detail,
            "ms": int(round((time.monotonic() - started) * 1000))}


# ---------------------------------------------------------------- dry run and output


def would_send(target, check, options):
    """What a check would send, in words, without sending or looking up anything."""
    port = target.port_for(options.starttls)
    reach = f"TCP connect to each address of {target.host} in turn, port {port}"
    if check == "dns":
        if target.literal:
            return [f"nothing: {target.host} is an address, not looked up"]
        return [f"getaddrinfo({target.host}) to this machine's resolver: A and AAAA, once for all the "
                f"target's checks; a non-public address refuses the target"]
    if check == "tcp":
        return [reach + ", then close"]
    if check == "tls":
        steps = [reach]
        if target.kind == "smtp" or (target.kind == "host" and options.starttls):
            steps.append(f"SMTP: read the banner, send 'EHLO {EHLO_NAME}', send 'STARTTLS'")
        steps.append(f"TLS ClientHello, SNI {target.host}, certificate verified against OpenSSL's built-in CA "
                     f"certificates")
        if len(steps) == 3:
            steps.append("after the handshake: 'QUIT'")
        return steps
    parts = urllib.parse.urlsplit(target.url())
    port = parts.port or DEFAULT_PORTS[parts.scheme]
    steps = [f"TCP connect to each address of {target.host} in turn, port {port}"]
    if parts.scheme == "https":
        steps.append(f"TLS ClientHello, SNI {target.host}, certificate verified")
    steps.append(f"{options.method} {on_the_wire(parts.path or '/')} HTTP/1.1 with Host: "
                 f"{netloc(target.host, None if port == DEFAULT_PORTS[parts.scheme] else port)}, "
                 f"User-Agent: {USER_AGENT}, Accept: */*, Accept-Encoding: identity, Connection: close")
    steps.append(f"each redirect to {target.host} (any port, at most {MAX_REDIRECTS}): the same request for "
                 f"the new path; a redirect to another host is not followed")
    return steps


def text_line(record):
    """One line for people: verdict, check, target, the facts that matter."""
    word = {True: "ok", False: "FAIL", None: "COULD NOT RUN"}[record["ok"]]
    detail, check = record["detail"], record["check"]
    facts = []
    if check == "dns" and "a" in detail:
        facts.append(" ".join(detail["a"] + detail["aaaa"]) or "no address")
    elif check == "tcp" and detail.get("address"):
        facts.append(f"{detail['address']} port {detail['port']}")
    elif check == "tls" and detail.get("verified"):
        chain = f", chain {detail['verified_chain']}" if detail.get("verified_chain") else ""
        facts.append(f"{detail['subject']}, {detail['days_left']} days left, {detail['version']}{chain}"
                     + (", after STARTTLS" if detail.get("starttls") else ""))
    elif check == "http" and detail.get("hops"):
        facts.append(" -> ".join(f"{hop['status']} {hop['url']}" for hop in detail["hops"]))
        if detail.get("location") and detail.get("stopped"):
            facts.append(f"redirects to {detail['location']} (not followed)")
    if detail.get("error"):
        facts.append(detail["error"])
    return f"{word:<4}  {check:<4}  {common.shown(record['target'])}  {'; '.join(facts)}  ({record['ms']} ms)"


def dig_lines(record):
    """A dns record as `dig +noall +question +answer +nottlid` would print it, for dns-expect."""
    detail = record["detail"]
    name = detail.get("name")
    if not name:
        return []
    lines = [f";{name}.\t\tIN\tA", f";{name}.\t\tIN\tAAAA"]
    lines += [f"{name}.\t\tIN\tA\t{address}" for address in detail.get("a", [])]
    lines += [f"{name}.\t\tIN\tAAAA\t{address}" for address in detail.get("aaaa", [])]
    return lines


# ---------------------------------------------------------------- command line


def parse_args(parser):
    parser.add_argument("--target", action="append", default=[], metavar="T", help="a target (repeatable)")
    parser.add_argument("--targets", metavar="FILE", help="a file of targets, one a line ('-': standard input)")
    parser.add_argument("--check", metavar="LIST", help="dns,tcp,tls,http (default: by kind of target)")
    parser.add_argument("--starttls", choices=("smtp",), help="SMTP STARTTLS before the handshake, for host targets")
    parser.add_argument("--timeout", type=float, default=5.0, metavar="SECONDS", help="per connection and read (default 5)")
    parser.add_argument("--method", choices=("HEAD", "GET"), default="HEAD", help="the http request (default HEAD)")
    parser.add_argument("--body-sample", action="store_true", help="with GET: keep the body's first 512 bytes")
    parser.add_argument("--expect-status", metavar="N,M", help="http is ok only with one of these statuses")
    parser.add_argument("--expect-ip", action="append", default=[], metavar="ADDR",
                        help="dns is ok only when every address found is one of these (repeatable)")
    parser.add_argument("--max-targets", type=int, default=50, metavar="N",
                        help=f"refuse more targets (default 50, at most {MAX_TARGETS})")
    parser.add_argument("--dry-run", action="store_true", help="print what would be sent; send nothing")
    parser.add_argument("--format", choices=("jsonl", "text", "dig"), default="jsonl",
                        help="jsonl (default), text for people, dig: dns answers for dns-expect")
    return parser.parse_args()


def checked_options(parser, args):
    """The options, checked and converted; parser.error (exit 2) on anything wrong."""
    chosen = None
    if args.check:
        chosen = [name.strip().lower() for name in args.check.split(",") if name.strip()]
        for name in chosen:
            if name in NOT_IN_STDLIB:
                parser.error(f"{name.upper()} lookups are not in Python's standard library: collect them with "
                             f"`dig +noall +answer @NAMESERVER NAME {name.upper()}` and check them with dns-expect")
            if name not in CHECKS:
                parser.error(f"unknown check {name!r}: the checks are {', '.join(CHECKS)}")
    args.chosen = chosen
    if not 0 < args.timeout <= 120:
        parser.error("--timeout must be more than 0 and at most 120 seconds")
    if args.body_sample and args.method != "GET":
        parser.error("--body-sample needs --method GET (a HEAD answer has no body)")
    if args.format == "dig" and chosen != ["dns"]:
        parser.error("--format dig needs --check dns")
    try:
        args.expect_status = [int(code) for code in args.expect_status.split(",")] if args.expect_status else []
    except ValueError:
        parser.error("--expect-status takes status codes: 200,301")
    try:
        args.expect_ip = [str(ipaddress.ip_address(address.strip())) for address in args.expect_ip]
    except ValueError:
        parser.error("--expect-ip takes one address each time")
    if args.max_targets < 1:
        parser.error("--max-targets must be at least 1")
    if args.max_targets > MAX_TARGETS:
        parser.error(f"--max-targets is at most {MAX_TARGETS}: probes check named hosts, they do not scan")
    return args


def named_targets(parser, args):
    """Every target, parsed and refused before anything is sent; duplicates once."""
    written = [("--target", text) for text in args.target]
    if args.targets:
        written += read_target_lines(args.targets)
    if not written:
        parser.error("name at least one target (--target or --targets)")
    targets, seen = [], set()
    for where, text in written:
        try:
            target = parse_target(text)
        except ValueError as why:
            parser.error(f"refused target {common.shown(text)!r} ({where}): {why}")
        if target.text not in seen:
            seen.add(target.text)
            targets.append(target)
    if len(targets) > args.max_targets:
        parser.error(f"{len(targets)} targets, more than --max-targets {args.max_targets}: probes check named "
                     f"hosts, they do not scan")
    for target in targets:
        if not checks_for(target, args.chosen, args.starttls):
            parser.error(f"target {common.shown(target.text)!r} gets none of the checks {args.check}: "
                         f"no tls on http://, no http on a mail target")
    return targets


def main():
    parser = common.new_parser(__doc__)
    args = checked_options(parser, parse_args(parser))
    targets = named_targets(parser, args)
    counts = {True: 0, False: 0, None: 0}
    for target in targets:
        for check in checks_for(target, args.chosen, args.starttls):
            if args.dry_run:
                steps = would_send(target, check, args)
                if args.format == "text":
                    print(f"would  {check:<4}  {common.shown(target.text)}  {'; '.join(steps)}")
                else:
                    common.write_record({"target": target.text, "check": check, "dry_run": True, "sends": steps})
                continue
            record = run_check(target, check, args)
            counts[record["ok"]] += 1
            if args.format == "text":
                print(text_line(record))
            elif args.format == "dig":
                for line in dig_lines(record):
                    print(line)
            else:
                common.write_record(record)
            sys.stdout.flush()
    sys.stdout.flush()  # the records first, then the summary line, also when both go to one terminal
    if args.dry_run:
        print(f"dry run: {len(targets)} target(s), nothing sent", file=sys.stderr)
        return common.OK
    print(f"{sum(counts.values())} check(s) of {len(targets)} target(s): {counts[True]} ok, {counts[False]} failed, "
          f"{counts[None]} could not run", file=sys.stderr)
    if counts[False]:
        return common.NO  # a failure is never hidden behind "could not run"
    return common.FAILED if counts[None] else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
