#!/usr/bin/env python3
"""listen-audit: what a host exposes that nobody allowed, and what is allowed but not listening.

What it does
  Compares the sockets a host listens on with an allow file that says, port by port, how far each
  one may reach, and prints one record per mismatch:
  {"proto": "tcp", "addr": "0.0.0.0", "port": 3306, "process": "mariadbd", "scope": "public",
   "allowed": null, "purpose": null, "finding": "unexpected-listener", "why": "..."}
  "scope" is how far the address reaches: loopback (this host only), private (a private network:
  10/8, 172.16/12, 192.168/16, 100.64/10, link-local, IPv6 fc00::/7 and fe80::/10) or public (any
  other address, and the wildcards 0.0.0.0, :: and *, which mean every interface). "allowed" is the
  scope the allow file gives that port (null when it does not list it).

  Findings:
    unexpected-listener     a listener beyond loopback on a port the allow file does not list
    wider-than-allowed      a listener that reaches further than its allow line says (a loopback-only
                            database on 0.0.0.0)
    allowed-not-listening   an allow line with no listener at all on its port
    narrower-than-allowed   an allow line whose port listens, but not as far as it should (an app that
                            needs to be public hidden on 127.0.0.1 by a "safe" default)
    compose-all-interfaces  a port a compose project publishes on every interface (no host ip, and
                            Docker's default bind address is all interfaces; or an explicit 0.0.0.0)
                            while the allow file does not allow it public
    compose-narrower-than-allowed
                            a published port with no host ip that Docker's default bind address
                            (daemon.json "ip") keeps narrower than its allow line wants
  Listeners on loopback that the allow file does not list are not findings: nothing outside the host
  reaches them. docker-proxy listeners are ports Docker publishes; their "why" says so.

Why
  Published container ports go through Docker's own firewall rules, before the host firewall's
  input chain sees them: a firewall that "only allows 22, 80 and 443" does not stop them. A vendor's
  compose file can publish a database on every interface, and a safe localhost default can hide a
  port an app needs public. What the host really listens on, against a list someone wrote down, is
  the only check that catches both.

Usage
  host-inventory.py --label host-a --only sockets | listen-audit.py --allow allow.txt
  listen-audit.py --ss ss.txt --allow allow.txt --format text            (ss -ltnupH > ss.txt)
  listen-audit.py --ss ss.txt --allow allow.txt --daemon-json daemon.json --compose-json compose.json

  Sockets come either from records on standard input, or with --ss FILE from the text
  `ss -ltnupH` prints ("-" reads it from standard input). Records are those of kind "sockets"
  (others are skipped): host-inventory's {"label", "kind", "key": "tcp 0.0.0.0:443", "value":
  "nginx"}, or {"proto", "addr", "port", "process"} one per socket, or a "sockets" list of those.
  Records of several hosts need --label NAME.

The allow file, one line per port (or range), blank lines and # comments skipped:
  22/tcp      public    ssh
  80/tcp      public    web
  3306/tcp    loopback  database, local apps only
  60000-61000/udp public mosh
  The scope is the furthest the port may reach: loopback < private < public.

--compose-json takes `docker compose config --format json` (its services' "ports"); --daemon-json
takes Docker's /etc/docker/daemon.json, whose "ip" is the address a port with no host ip binds to
(every interface when it is missing).

Reads: standard input or the files you name. Changes nothing.
Calls: nothing. No network.
Exit codes: 0 nothing found, 1 a finding, 2 bad command line, 4 bad input (a line of the allow file,
the ss text, a record or a JSON file that can't be read): then nothing was checked.
"""
import ipaddress
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

SCOPES = ("loopback", "private", "public")   # in order: each reaches further than the one before
WILDCARDS = {"", "*", "0.0.0.0", "::", "[::]"}
# Private networks: RFC 1918, shared address space (carrier-grade NAT, also tailnets), link-local,
# and their IPv6 counterparts. Everything else counts as public, documentation ranges included.
PRIVATE_NETWORKS = [ipaddress.ip_network(net) for net in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16",
    "fc00::/7", "fe80::/10")]
PROTOS = {"tcp": "tcp", "tcp6": "tcp", "tcp4": "tcp", "udp": "udp", "udp6": "udp", "udp4": "udp"}
ALLOW_LINE = re.compile(r"^(\d+)(?:-(\d+))?/(tcp|udp)\s+(loopback|private|public)(?:\s+(.*))?$")
# One `ss -ltnupH` line: netid, state, queues, local address:port, peer, then the process if shown.
SS_LINE = re.compile(r"^(?:(tcp|udp|tcp6|udp6)\s+)?(LISTEN|UNCONN)\s+\d+\s+\d+\s+(\S+)\s+\S+(?:\s+(.*))?$")
SS_PROCESS = re.compile(r'\("([^"]+)"')


def scope_of(addr):
    """loopback, private or public, for an address as ss or a record writes it."""
    addr = addr.strip("[]").split("%", 1)[0]   # "[::1]" and "127.0.0.53%lo" -> the address alone
    if addr in WILDCARDS:
        return "public"
    if addr == "localhost":
        return "loopback"
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        raise common.ToolError(f"'{addr}' is not an IP address")
    if getattr(ip, "ipv4_mapped", None):   # ::ffff:127.0.0.1 is the IPv4 address in IPv6 clothes
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return "loopback"
    if ip.is_unspecified:
        return "public"
    return "private" if any(ip in net for net in PRIVATE_NETWORKS if net.version == ip.version) else "public"


def socket_record(proto, addr, port, process):
    """One socket in the shape every check below reads."""
    proto_name = PROTOS.get(str(proto).lower())
    if proto_name is None:
        raise common.ToolError(f"'{proto}' is not tcp or udp")
    try:
        port = int(port)
    except (TypeError, ValueError):
        raise common.ToolError(f"'{port}' is not a port number")
    addr = "*" if addr in (None, "") else str(addr).strip("[]")
    return {"proto": proto_name, "addr": addr, "port": port, "process": process or None,
            "scope": scope_of(addr)}


def read_ss(text):
    """Sockets from `ss -ltnupH` text (a header line, from ss without -H, is skipped)."""
    sockets = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.split()[0] in ("Netid", "State"):
            continue
        match = SS_LINE.match(line.strip())
        if not match:
            raise common.ToolError(f"ss line {number} is not a listening socket line (use ss -ltnupH)")
        netid, state, local, process = match.groups()
        addr, _, port = local.rpartition(":")
        if not addr or not port.isdigit():
            raise common.ToolError(f"ss line {number}: '{common.shown(local)}' has no port")
        names = sorted(set(SS_PROCESS.findall(process or "")))   # every program sharing the socket
        sockets.append(socket_record(netid or ("tcp" if state == "LISTEN" else "udp"), addr, port,
                                     ",".join(names)))
    return sockets


def read_socket_records(stream, label=None):
    """Sockets from JSON Lines records of kind "sockets", in any of three shapes:
    host-inventory's {"label", "kind", "key": "tcp 0.0.0.0:443", "value": "nginx"}; one socket per
    record {"proto", "addr", "port", "process"}; or a record with a "sockets" list of those.
    Records of one host only: with several labels, --label picks one."""
    sockets, labels = [], set()
    for record in common.read_records(stream):
        if not isinstance(record, dict) or record.get("kind", "sockets") != "sockets":
            continue
        if label is not None and record.get("label") != label:
            continue
        labels.add(record.get("label"))
        items = record["sockets"] if isinstance(record.get("sockets"), list) else [record]
        for item in items:
            if isinstance(item, dict) and "port" not in item and isinstance(item.get("key"), str):
                proto, _, local = item["key"].partition(" ")
                addr, _, port = local.rpartition(":")
                value = item.get("value")
                item = {"proto": proto, "addr": addr, "port": port,
                        "process": None if value in (None, "-") else str(value)}
            if not isinstance(item, dict) or "port" not in item:
                raise common.ToolError("a sockets record has no port")
            sockets.append(socket_record(item.get("proto", "tcp"), item.get("addr"), item.get("port"),
                                         item.get("process")))
    if len(labels) > 1:
        raise common.ToolError(f"sockets of {len(labels)} hosts in the input; pick one with --label NAME")
    return sockets


def read_allow(path):
    """The allow file as entries {proto, low, high, scope, purpose, line}."""
    entries = []
    for number, raw in enumerate(read_text(path, "allow file").splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        match = ALLOW_LINE.match(line)
        if not match:
            raise common.ToolError(f"allow file line {number} is not 'PORT/PROTO SCOPE PURPOSE' "
                                   "(scope: loopback, private or public)")
        low, high, proto, scope, purpose = match.groups()
        low, high = int(low), int(high or low)
        if not 0 < low <= high <= 65535:
            raise common.ToolError(f"allow file line {number}: the port is out of range")
        entries.append({"proto": proto, "low": low, "high": high, "scope": scope,
                        "purpose": (purpose or "").strip() or None, "line": number})
    return entries


def read_text(path, what):
    try:
        if path == "-":
            return sys.stdin.read()
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError as error:
        raise common.ToolError(f"the {what} {path} could not be read ({error.strerror})")


def read_json(path, what):
    try:
        value = json.loads(read_text(path, what) or "{}")
    except ValueError:
        raise common.ToolError(f"the {what} {path} is not JSON")
    if not isinstance(value, dict):
        raise common.ToolError(f"the {what} {path} is not a JSON object")
    return value


def entry_for(entries, proto, port):
    """The allow line for a port, the widest when several cover it; None when none does."""
    matching = [e for e in entries if e["proto"] == proto and e["low"] <= port <= e["high"]]
    return max(matching, key=lambda e: SCOPES.index(e["scope"])) if matching else None


def wider(scope, than):
    return SCOPES.index(scope) > SCOPES.index(than)


def finding(item, entry, name, why):
    return {"proto": item["proto"], "addr": item["addr"], "port": item["port"], "process": item.get("process"),
            "scope": item.get("scope"), "allowed": entry["scope"] if entry else None,
            "purpose": entry["purpose"] if entry else None, "finding": name, "why": why}


def check_listeners(sockets, entries):
    """unexpected-listener and wider-than-allowed, one per distinct socket."""
    found, seen = [], set()
    for item in sockets:
        key = (item["proto"], item["addr"], item["port"])
        if key in seen:
            continue
        seen.add(key)
        entry = entry_for(entries, item["proto"], item["port"])
        proxy = " docker-proxy: a port Docker publishes, which the host firewall does not filter." \
            if "docker-proxy" in (item.get("process") or "") else ""
        if entry is None and item["scope"] != "loopback":
            found.append(finding(item, None, "unexpected-listener",
                                 f"listens beyond this host ({item['scope']}) and no allow line lists it." + proxy))
        elif entry is not None and wider(item["scope"], entry["scope"]):
            found.append(finding(item, entry, "wider-than-allowed",
                                 f"reaches {item['scope']}; allow line {entry['line']} says {entry['scope']}." + proxy))
    return found


def check_allowed(sockets, entries):
    """allowed-not-listening and narrower-than-allowed, one per allow line."""
    found = []
    for entry in entries:
        heard = [s for s in sockets if s["proto"] == entry["proto"] and entry["low"] <= s["port"] <= entry["high"]]
        ports = str(entry["low"]) if entry["low"] == entry["high"] else f"{entry['low']}-{entry['high']}"
        item = {"proto": entry["proto"], "addr": None, "port": entry["low"], "process": None, "scope": None}
        if not heard:
            found.append(finding(item, entry, "allowed-not-listening",
                                 f"allow line {entry['line']} lists {ports}/{entry['proto']}; nothing listens on it."))
            continue
        widest = max(heard, key=lambda s: SCOPES.index(s["scope"]))
        if wider(entry["scope"], widest["scope"]):
            found.append(finding(widest, entry, "narrower-than-allowed",
                                 f"allow line {entry['line']} wants it {entry['scope']}; it listens only on "
                                 f"{widest['scope']} addresses."))
    return found


def published_ports(compose):
    """(service, proto, host ip or "", published port) for each port a compose project publishes.

    `docker compose config --format json` writes the long form ({"published", "host_ip", "protocol"});
    the short form ("127.0.0.1:8080:80/tcp") is read too, for a file written by hand."""
    for service, spec in sorted((compose.get("services") or {}).items()):
        for port in (spec or {}).get("ports") or []:
            if isinstance(port, dict):
                published, host_ip = str(port.get("published") or ""), str(port.get("host_ip") or "")
                proto = str(port.get("protocol") or "tcp")
            else:
                text, _, proto = str(port).partition("/")
                host_ip = ""
                if text.startswith("["):   # "[::1]:8080:80": an IPv6 host ip in brackets
                    host_ip, _, text = text[1:].partition("]:")
                parts = text.split(":")
                if len(parts) == 3:
                    host_ip, published = parts[0], parts[1]
                elif len(parts) == 2:
                    published = parts[0]
                else:
                    published = ""   # only a container port: Docker picks a random one
                proto = proto or "tcp"
            if not published:
                continue
            if not re.match(r"^\d+(-\d+)?$", published):
                raise common.ToolError(f"service {service}: published port '{published}' is not a number or range")
            for number in range(int(published.split("-")[0]), int(published.split("-")[-1]) + 1):
                yield service, proto, host_ip, number


def check_compose(compose, daemon, entries):
    """compose-all-interfaces and compose-narrower-than-allowed."""
    default_ip = str(daemon.get("ip") or "0.0.0.0")
    found, count = [], 0
    for service, proto, host_ip, port in published_ports(compose):
        count += 1
        addr = host_ip or default_ip
        item = {"proto": PROTOS.get(proto.lower(), proto), "addr": addr, "port": port,
                "process": f"compose:{service}", "scope": scope_of(addr)}
        entry = entry_for(entries, item["proto"], port)
        if item["scope"] == "public" and (entry is None or entry["scope"] != "public"):
            if not host_ip:
                how = f"has no host ip, and Docker's default bind address is {default_ip}"
            else:
                how = "is published on every interface" if addr in WILDCARDS else "is published on a public address"
            allowed = f"allow line {entry['line']} says {entry['scope']}" if entry else "no allow line lists it"
            found.append(finding(item, entry, "compose-all-interfaces",
                                 f"{how}; {allowed}. Published ports bypass the host firewall: give it a host ip "
                                 "(127.0.0.1:PORT:PORT)."))
        elif not host_ip and entry is not None and wider(entry["scope"], item["scope"]):
            found.append(finding(item, entry, "compose-narrower-than-allowed",
                                 f"has no host ip, so Docker's default bind address {default_ip} keeps it "
                                 f"{item['scope']}; allow line {entry['line']} wants it {entry['scope']}."))
    return found, count


def text_line(record):
    addr = record["addr"]
    where = "-" if addr is None else (f"[{addr}]" if ":" in addr else addr)
    place = f"{where}:{record['port']}/{record['proto']}"
    who = f" {common.shown(record['process'])}" if record.get("process") else ""
    return f"{record['finding']}: {place}{who}  {common.shown(record['why'])}"


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--allow", required=True, metavar="FILE", help="the allow file (PORT/PROTO SCOPE PURPOSE)")
    parser.add_argument("--ss", metavar="FILE", help="read sockets from `ss -ltnupH` text instead of records ('-': stdin)")
    parser.add_argument("--label", metavar="NAME", help="with records of several hosts, the host-inventory label to audit")
    parser.add_argument("--daemon-json", metavar="FILE", help="Docker's daemon.json (its \"ip\" is the default bind address)")
    parser.add_argument("--compose-json", metavar="FILE", help="`docker compose config --format json` output")
    common.add_format_option(parser)
    args = parser.parse_args()
    entries = read_allow(args.allow)
    sockets = read_ss(read_text(args.ss, "ss output")) if args.ss else read_socket_records(sys.stdin, args.label)
    found = check_listeners(sockets, entries) + check_allowed(sockets, entries)
    compose_count = 0
    if args.compose_json:
        daemon = read_json(args.daemon_json, "daemon.json") if args.daemon_json else {}
        compose_found, compose_count = check_compose(read_json(args.compose_json, "compose JSON"), daemon, entries)
        found += compose_found
    for record in found:
        if args.format == "text":
            print(text_line(record))
        else:
            common.write_record(record)
    # Always one summary line on standard error, as the scanners do: a clean audit is not silence.
    head = f"{len(found)} finding(s)" if found else "nothing found"
    extra = f", {compose_count} compose port(s)" if args.compose_json else ""
    print(f"{head} ({len(sockets)} socket(s), {len(entries)} allow line(s){extra} checked)", file=sys.stderr)
    return common.NO if found else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
