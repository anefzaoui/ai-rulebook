#!/usr/bin/env python3
"""tls-chain-check: does a server send a certificate that a strict client accepts, for the name it
is asked for, with its whole chain and time left?

What it does
  Reads the text `openssl s_client -showcerts` printed (collected before: one file per name, or
  standard input) and prints one record per file:
    {"name": "mail.example.org", "file": "tls-mail.example.org_25.txt", "verify": 21,
     "chain_certs": 1, "name_match": true, "not_after": "2027-03-01T23:59:59Z", "days_left": 60,
     "verdict": "fail", "why": "verify return code 21 (unable to verify the first certificate); ..."}
  Checks, each a reason in "why" when it fails:
    - "Verify return code" is 0;
    - the server sends more than its own certificate (a chain), and each certificate's issuer is
      the next one's subject (a wrong intermediate breaks the chain as surely as none);
    - the name matches the leaf's subject alternative names, or its subject CN when no SAN is known
      (a wildcard covers one label: *.example.org covers mail.example.org, not example.org or
      a.b.example.org);
    - the leaf is valid for more than --min-days days (default 14).
  "verdict" is ok, fail, or unknown when nothing failed but something could not be checked (no
  date, no subject): readiness is not proven then, so it counts as a problem.

  The standard library cannot read X.509, so everything comes from the text openssl prints: the
  "Certificate chain" lines (` 0 s:CN = ...`, `   i:...`, and from OpenSSL 3.0 on
  `   v:NotBefore: ...; NotAfter: ...`), "subject=" and "issuer=" lines, and the count of
  BEGIN CERTIFICATE blocks. Older openssl prints no dates and s_client never prints the SAN: then
  add the text of `openssl x509 -noout -subject -enddate -ext subjectAltName` for the same
  certificate, at the end of the same file or with --x509 FILE.

Why
  A mail server's SNI entry for one name served its certificate without the intermediate. Webmail,
  whose mail client checks strictly, failed to connect for three weeks, while the quick probe
  everyone ran (a browser, a lax client that fills in intermediates) looked fine. What the server
  really sends, read line by line, is the only check that shows it.

Usage
  openssl s_client -showcerts -servername mail.example.org -connect mail.example.org:443 </dev/null > tls-mail.example.org.txt 2>&1
  openssl s_client -showcerts -starttls smtp -servername mail.example.org -connect mail.example.org:25 </dev/null > tls-mail.example.org_25.txt 2>&1
  tls-chain-check.py tls-*.txt --format text
  tls-chain-check.py --name mail.example.org --x509 leaf.txt < s_client.txt

  The name of each file is its name to check: tls-NAME.txt, or tls-NAME_PORT.txt for several ports
  of one name (the _PORT part is dropped: no host name holds "_"). --name NAME overrides it for
  every input, and is needed for standard input.

Options
  --name NAME      the name a client asks for (SNI and the name it checks)
  --x509 FILE      `openssl x509 -noout -subject -enddate -ext subjectAltName` text for the leaf
                   (with one input only)
  --min-days N     fail when the leaf ends in N days or fewer (default 14)
  --now TIME       the time to count from, YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ (default: now, UTC)
  --format jsonl|text

Reads: the files named (default: standard input). Changes nothing.
Calls: nothing. No network: you run openssl yourself. Certificates are text to it; it prints no
certificate body, only names and dates.
Exit codes: 0 every certificate passes; 1 one fails or could not be fully checked; 2 bad command
line; 4 bad input (a file that can't be read): then nothing was checked.
"""
import datetime
import ipaddress
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

# openssl prints English month names whatever the locale, so they are spelled out here.
MONTHS = {name: number for number, name in enumerate(
    ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), start=1)}
# " 0 s:CN = mail.example.org" (and from OpenSSL 3.2 on " 0 s:CN=mail.example.org").
CHAIN_SUBJECT = re.compile(r"^\s*(\d+)\s+s:(.*)$")
CHAIN_ISSUER = re.compile(r"^\s+i:(.*)$")
CHAIN_DATES = re.compile(r"^\s+v:NotBefore:\s*(.+?);\s*NotAfter:\s*(.+?)\s*$")
VERIFY_CODE = re.compile(r"^\s*Verify return code:\s*(\d+)\s*\((.*)\)\s*$")
OPENSSL_DATE = re.compile(r"^([A-Z][a-z]{2})\s+(\d{1,2})\s+(\d{2}):(\d{2}):(\d{2})\s+(\d{4})(?:\s+GMT)?$")
PEM_BEGIN = "-----BEGIN CERTIFICATE-----"


def parse_date(text):
    """'Mar  1 23:59:59 2027 GMT' (how openssl prints a time) -> an aware datetime in UTC, or None."""
    match = OPENSSL_DATE.match(text.strip())
    if not match or match.group(1) not in MONTHS:
        return None
    month, day, hour, minute, second, year = match.groups()
    return datetime.datetime(int(year), MONTHS[month], int(day), int(hour), int(minute), int(second),
                             tzinfo=datetime.timezone.utc)


def name_fields(text):
    """'C = US, O = Example Trust, CN = Example CA R1' -> {'C': 'US', 'O': ..., 'CN': ...}.
    Also the older '/C=US/O=Example Trust/CN=Example CA R1' form."""
    text = text.strip()
    parts = text[1:].split("/") if text.startswith("/") else re.split(r",\s*(?=[A-Za-z.0-9]+\s*=)", text)
    fields = {}
    for part in parts:
        key, sep, value = part.partition("=")
        if sep:
            fields.setdefault(key.strip(), value.strip())
    return fields


def norm_subject(text):
    """A distinguished name in one spelling, so 's:' and 'i:' lines compare ('CN = x' == 'CN=x')."""
    return ", ".join(f"{k}={v}" for k, v in name_fields(text).items())


def parse_s_client(text):
    """The facts of one s_client output: verify code and text, the chain (subject, issuer, not
    after), the count of PEM blocks, the leaf's subject and issuer lines, and any x509 text in it."""
    facts = {"verify": None, "verify_text": None, "chain": [], "pem_blocks": 0, "subject": None,
             "issuer": None, "connected": False}
    current = None
    for line in text.splitlines():
        if line.startswith("CONNECTED("):
            facts["connected"] = True
        if line.strip() == PEM_BEGIN:
            facts["pem_blocks"] += 1
        match = CHAIN_SUBJECT.match(line)
        if match:
            current = {"subject": match.group(2).strip(), "issuer": None, "not_after": None}
            facts["chain"].append(current)
            continue
        match = CHAIN_ISSUER.match(line)
        if match and current is not None and current["issuer"] is None:
            current["issuer"] = match.group(1).strip()
            continue
        match = CHAIN_DATES.match(line)
        if match and current is not None:
            current["not_after"] = parse_date(match.group(2))
            continue
        match = VERIFY_CODE.match(line)
        if match and facts["verify"] is None:   # TLS 1.3 session tickets repeat it; the first counts
            facts["verify"], facts["verify_text"] = int(match.group(1)), match.group(2).strip()
        if line.startswith("subject=") and facts["subject"] is None:
            facts["subject"] = line[len("subject="):].strip()
        if line.startswith("issuer=") and facts["issuer"] is None:
            facts["issuer"] = line[len("issuer="):].strip()
    facts.update(parse_x509(text))
    return facts


def parse_x509(text):
    """From `openssl x509 -noout -subject -enddate -ext subjectAltName` text: not_after and the
    SAN entries (DNS names and IP addresses). Keys are missing when the text has none."""
    found = {}
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("notAfter="):
            date = parse_date(line[len("notAfter="):])
            if date is not None:
                found["x509_not_after"] = date
        if line.strip().startswith("X509v3 Subject Alternative Name"):
            entries = []
            for following in lines[index + 1:]:
                if not following.startswith((" ", "\t")):
                    break
                entries += [entry.strip() for entry in following.split(",") if entry.strip()]
            found["san"] = entries
    return found


def norm_host(name):
    return name.strip().rstrip(".").lower()


def covers(pattern, name):
    """Does a certificate name (perhaps '*.example.org') cover `name`? A wildcard is one whole label."""
    pattern, name = norm_host(pattern), norm_host(name)
    if pattern == name:
        return True
    if pattern.startswith("*."):
        head, _, rest = name.partition(".")
        return bool(head) and rest == pattern[2:] and "." in rest
    return False


def name_matches(name, san, cn):
    """(match or None, what was compared). With a SAN, only the SAN counts, as strict clients do."""
    if san is not None:
        try:
            address = ipaddress.ip_address(name)
        except ValueError:
            address = None
        for entry in san:
            kind, _, value = entry.partition(":")
            if kind == "DNS" and address is None and covers(value, name):
                return True, "SAN"
            if kind in ("IP Address", "IP") and address is not None:
                try:
                    if ipaddress.ip_address(value.strip()) == address:
                        return True, "SAN"
                except ValueError:
                    continue
        return False, "SAN"
    if cn:
        return covers(cn, name), "CN"
    return None, "nothing"


def check(name, facts, min_days, now):
    """The record for one name: each check, then the verdict and its reasons."""
    problems, unknown = [], []
    chain = facts["chain"]
    leaf_subject = chain[0]["subject"] if chain else facts["subject"]
    if not facts["connected"] and not chain and facts["verify"] is None:
        problems.append("no handshake in the output (connection refused or timed out?)")
    if facts["verify"] is None:
        if facts["connected"] or chain:
            unknown.append("no 'Verify return code' line")
    elif facts["verify"] != 0:
        problems.append(f"verify return code {facts['verify']} ({facts['verify_text']})")
    count = len(chain) or facts["pem_blocks"]
    if chain or facts["pem_blocks"]:
        if count < 2:
            self_signed = leaf_subject and chain and norm_subject(leaf_subject) == norm_subject(chain[0]["issuer"] or "")
            problems.append("only its own certificate is sent" + (
                " (self-signed)" if self_signed else
                ": no intermediate. Strict clients fail; browsers that fill in intermediates look fine"))
        for index in range(len(chain) - 1):
            issuer, next_subject = chain[index]["issuer"], chain[index + 1]["subject"]
            if issuer and norm_subject(issuer) != norm_subject(next_subject):
                problems.append(f"certificate {index}'s issuer is not certificate {index + 1}'s subject "
                                "(a wrong or misordered intermediate)")
    cn = name_fields(leaf_subject).get("CN") if leaf_subject else None
    match, compared = name_matches(name, facts.get("san"), cn)
    if match is None:
        unknown.append("no subject or SAN to match the name against")
    elif not match:
        shown = ", ".join(facts["san"]) if compared == "SAN" else f"CN {cn}"
        problems.append(f"{name} is not covered by the certificate's {compared} ({shown})")
    not_after = (chain[0]["not_after"] if chain and chain[0]["not_after"] else None) or facts.get("x509_not_after")
    days_left = None
    if not_after is None:
        unknown.append("no expiry date (OpenSSL before 3.0 prints none: add x509 text)")
    else:
        days_left = int((not_after - now).total_seconds() // 86400)
        if days_left < 0:
            problems.append(f"expired {-days_left} day(s) ago")
        elif days_left <= min_days:
            problems.append(f"ends in {days_left} day(s), within --min-days {min_days}")
    verdict = "fail" if problems else ("unknown" if unknown else "ok")
    why = "; ".join(problems + [f"not checked: {item}" for item in unknown]) or \
        f"verified, {count} certificates, name in the {'SAN' if compared == 'SAN' else 'CN (no SAN in the input)'}, " \
        f"{days_left} days left"
    return {"name": name, "verify": facts["verify"], "chain_certs": count, "name_match": match,
            "not_after": not_after.strftime("%Y-%m-%dT%H:%M:%SZ") if not_after else None,
            "days_left": days_left, "verdict": verdict, "why": why}


def name_from_file(path):
    """tls-mail.example.org_25.txt -> mail.example.org."""
    base = os.path.basename(path)
    for suffix in (".txt", ".out", ".log"):
        if base.endswith(suffix):
            base = base[:-len(suffix)]
    if base.startswith("tls-"):
        base = base[len("tls-"):]
    return re.sub(r"_\d+$", "", base)


def parse_now(text):
    if text is None:
        return datetime.datetime.now(datetime.timezone.utc)
    for shape in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.datetime.strptime(text, shape).replace(tzinfo=datetime.timezone.utc)
        except ValueError:
            continue
    return None


def read_text(path, what):
    try:
        if path == "-":
            return sys.stdin.read()
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError as error:
        raise common.ToolError(f"the {what} {path} could not be read ({error.strerror})")


def text_line(item):
    days = "-" if item["days_left"] is None else f"{item['days_left']}d"
    name = {True: "yes", False: "no", None: "-"}[item["name_match"]]
    return (f"{item['verdict']:<7} {common.shown(item['name'])}  verify {item['verify']}  chain "
            f"{item['chain_certs']}  name {name}  ends {item['not_after'] or '-'} ({days})  "
            f"{common.shown(item['why'])}")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("files", nargs="*", metavar="FILE", help="s_client output (default: standard input)")
    parser.add_argument("--name", help="the name to check (default: from each file's name)")
    parser.add_argument("--x509", metavar="FILE", help="openssl x509 -subject -enddate -ext subjectAltName text")
    parser.add_argument("--min-days", type=int, default=14, metavar="N", help="fail at N days left or fewer")
    parser.add_argument("--now", metavar="TIME", help="count from this time (YYYY-MM-DD[THH:MM:SSZ], UTC)")
    common.add_format_option(parser)
    args = parser.parse_args()
    now = parse_now(args.now)
    if now is None:
        parser.error("--now is YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ")
    paths = args.files or ["-"]
    if "-" in paths and not args.name:
        parser.error("standard input needs --name NAME")
    if args.x509 and len(paths) > 1:
        parser.error("--x509 goes with one input only")
    extra = parse_x509(read_text(args.x509, "x509 text")) if args.x509 else {}
    out = []
    for path in paths:
        facts = parse_s_client(read_text(path, "s_client output"))
        for key, value in extra.items():
            facts.setdefault(key, value)
        item = check(args.name or name_from_file(path), facts, args.min_days, now)
        item = {"name": item.pop("name"), "file": None if path == "-" else os.path.basename(path), **item}
        out.append(item)
        if args.format == "text":
            print(text_line(item))
        else:
            common.write_record(item)
    bad = [item for item in out if item["verdict"] != "ok"]
    head = f"{len(bad)} problem(s)" if bad else "nothing found"
    print(f"{head} ({len(out)} certificate(s) checked, --min-days {args.min_days})", file=sys.stderr)
    return common.NO if bad else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
