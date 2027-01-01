#!/usr/bin/env python3
"""dns-expect: do the DNS answers someone collected say what they should, name by name?

What it does
  Reads the answer lines of `dig` (collected before, one or many queries one after the other) and
  an expectations file, and prints one record per expectation:
    {"name": "www.example.org", "type": "A", "expected": "192.0.2.10", "seen": ["198.51.100.7"],
     "verdict": "differs", "why": "..."}
  Verdicts:
    ok             the expected value is in the answers ("*": the name has records of the type;
                   "!": it has none)
    missing        nothing of that type at that name in the answers
    differs        other values than the expected one (a site still pointing at the old server)
    unexpected     a value no expectation lists, next to the expected ones (one record per value;
                   not for TXT, where other records are normal), or any value at a "!" name
    not-asked      the input has question lines (dig +question) and none asks for this name and
                   type, so "missing" could only mean "not collected"
    mail-mismatch  with --local-mail: a domain this box delivers mail for whose MX points
                   elsewhere (mail sent from the box to it stays here and never reaches the
                   mailbox people read), or a domain whose MX points here that the box does not
                   deliver for (its mail bounces)
  Names and host names compare without case and trailing dots, addresses in their canonical form
  (2001:DB8::0:1 is 2001:db8::1), TXT strings joined as DNS joins them. An MX expectation without
  a priority compares host names only; with one ("10 mail.example.org"), both. A name with a
  CNAME and no records of the asked type is followed to its target, as a resolver does.

Why
  Conclusions were drawn twice from a registrar's zone page that the domain no longer used: its
  delegated nameservers said something else. Seven sites still pointed at a dead server after a
  move. Five domains were set up to receive mail on the box while their MX pointed to an outside
  mail provider: mail sent from the box to them was delivered locally and nobody read it. Each of
  these is one line here, from answers taken at the nameservers that are really delegated.

Usage
  dig +noall +question +answer @ns1.example.net example.org MX > dns.txt
  dns-expect.py --expect dns.expect dns.txt
  dns-expect.py --expect dns.expect --local-mail domains.txt --local-mx-names mail.example.org dns.txt
  cat answers/*.txt | dns-expect.py --expect dns.expect --format text

The expectations file, one line each, `NAME TYPE VALUE`, blank lines and lines starting with # skipped;
a note after the value starts with " #" (a # after a space, outside quotes):
  example.org        A      192.0.2.10
  www.example.org    CNAME  example.org
  example.org        MX     mail.example.org
  example.org        MX     10 mail.example.org          # the priority counts too
  example.org        TXT    "v=spf1 mx -all"
  _dmarc.example.org TXT    v=DMARC1; p=reject*          # a TXT value with * is a pattern
  example.org        NS     *                            # must have NS records
  old.example.org    A      !                            # must have no A record
  TYPE is A, AAAA, CNAME, MX, TXT, NS or PTR. Several lines of one name and type list all the
  values it may have. A TXT value with " #" in it is written in quotes.

Options
  --expect FILE           the expectations file (required)
  --local-mail FILE       the domains this box delivers mail for, one per line
  --local-mx-names NAMES  the host names that mean "this box" in an MX (comma or space separated;
                          required with --local-mail)
  --format jsonl|text

Reads: the files named (default: standard input). Changes nothing.
Calls: nothing. No network: you run dig yourself, against the delegated nameservers.
Exit codes: 0 every expectation holds; 1 one does not; 2 bad command line; 4 bad input (an
unreadable file, a line that is neither an answer nor a comment, a bad expectation): then nothing
was checked.
"""
import fnmatch
import ipaddress
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

TYPES = ("A", "AAAA", "CNAME", "MX", "TXT", "NS", "PTR")
CLASSES = ("IN", "CH", "HS")
# A question line, as `dig +question` prints it: ";example.org.   IN  MX".
QUESTION = re.compile(r"^;([^\s;]\S*)\s+(?:IN|CH|HS)\s+([A-Za-z0-9]+)\s*$")
MAX_CNAME_HOPS = 8


def norm_name(name):
    """A DNS name the way it compares: lower case, no trailing dot."""
    return name.strip().rstrip(".").lower()


def txt_value(text):
    """TXT data as one string: '"v=spf1 " "mx -all"' -> 'v=spf1 mx -all' (DNS joins the strings).
    Unquoted text (as someone writes it in an expectation) is taken as it is."""
    text = text.strip()
    if not text.startswith('"'):
        return text
    parts, current, inside, escape = [], [], False, False
    for char in text:
        if escape:
            current.append(char)
            escape = False
        elif char == "\\" and inside:
            escape = True
        elif char == '"':
            if inside:
                parts.append("".join(current))
                current = []
            inside = not inside
        elif inside:
            current.append(char)
    if inside:
        raise common.ToolError(f"an unclosed quote in TXT data {common.shown(text)}")
    return "".join(parts)


def norm_value(rtype, value, where):
    """A record's data the way it compares; ToolError when it is not data of that type."""
    value = value.strip()
    if rtype in ("A", "AAAA"):
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            raise common.ToolError(f"{where}: '{common.shown(value)}' is not an address")
        if (address.version == 4) != (rtype == "A"):
            raise common.ToolError(f"{where}: '{common.shown(value)}' is not an {rtype} address")
        return str(address)
    if rtype == "MX":
        words = value.split()
        if len(words) == 2 and words[0].isdigit():
            return f"{int(words[0])} {norm_name(words[1])}"
        if len(words) == 1:
            return norm_name(words[0])
        raise common.ToolError(f"{where}: '{common.shown(value)}' is not 'PRIORITY HOST' or 'HOST'")
    if rtype == "TXT":
        return txt_value(value)
    if rtype in ("CNAME", "NS", "PTR"):
        return norm_name(value)
    return " ".join(value.split())


def read_answers(text, source):
    """({(name, TYPE): [values]}, {(name, TYPE) asked}) from dig output.

    An answer line is NAME [TTL] [CLASS] TYPE DATA (+nottlid and +noclass leave the TTL or class
    out). Lines starting with ";" are comments or, with +question, the questions."""
    answers, asked = {}, set()
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(";"):
            match = QUESTION.match(stripped)
            if match:
                asked.add((norm_name(match.group(1)), match.group(2).upper()))
            continue
        words = stripped.split(None, 4)
        name, rest = words[0], words[1:]
        if rest and rest[0].isdigit():
            rest = rest[1:]
        if rest and rest[0] in CLASSES:
            rest = rest[1:]
        # dig writes the type in capitals and the name absolute (a trailing dot), TTL and class
        # unless told not to: a line that has none of these is not an answer line.
        if len(rest) < 2 or not re.match(r"^[A-Z][A-Z0-9]*$", rest[0]) or \
                (len(words) - len(rest) == 1 and not name.endswith(".")):
            raise common.ToolError(f"{source} line {number} is not a dig answer line (use dig +noall +answer)")
        rtype = rest[0]
        # The data is everything after the type, with its own spacing (TXT strings keep theirs).
        data = stripped.split(None, len(words) - len(rest) + 1)[-1]
        value = norm_value(rtype, data, f"{source} line {number}")
        values = answers.setdefault((norm_name(name), rtype), [])
        if value not in values:
            values.append(value)
    return answers, asked


def strip_note(line):
    """The line without a trailing note: from a "#" after whitespace, outside double quotes, to the
    end. A "#" inside a TXT value in quotes, or right after other text (a#b), is kept."""
    inside, escape = False, False
    for at, char in enumerate(line):
        if escape:
            escape = False
        elif char == "\\" and inside:
            escape = True
        elif char == '"':
            inside = not inside
        elif char == "#" and not inside and at > 0 and line[at - 1].isspace():
            return line[:at].rstrip()
    return line


def read_expectations(text, source):
    """[{name, type, value, line}] from the expectations file."""
    found = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = strip_note(raw.strip())
        if not line or line.startswith("#"):
            continue
        words = line.split(None, 2)
        if len(words) < 3:
            raise common.ToolError(f"{source} line {number} is not 'NAME TYPE VALUE'")
        name, rtype, value = norm_name(words[0]), words[1].upper(), words[2].strip()
        if rtype not in TYPES:
            raise common.ToolError(f"{source} line {number}: type '{common.shown(words[1])}' is not one of "
                                   + ", ".join(TYPES))
        if value not in ("*", "!") and not (rtype == "TXT" and "*" in value):
            value = norm_value(rtype, value, f"{source} line {number}")
        elif rtype == "TXT" and value not in ("*", "!"):
            value = txt_value(value)
        found.append({"name": name, "type": rtype, "value": value, "line": number})
    return found


def lookup(answers, name, rtype):
    """The values of `rtype` at `name`, following CNAMEs as a resolver would: (values, via)."""
    via = []
    for _ in range(MAX_CNAME_HOPS):
        values = answers.get((name, rtype))
        if values or rtype == "CNAME":
            return list(values or []), via
        target = answers.get((name, "CNAME"))
        if not target:
            return [], via
        via.append(target[0])
        name = target[0]
    return [], via


def mx_host(value):
    return value.split()[-1]


def matches(rtype, expected, seen):
    """Does one seen value satisfy one expected value?"""
    if rtype == "MX" and " " not in expected:
        return mx_host(seen) == expected
    if rtype == "TXT" and "*" in expected:
        return fnmatch.fnmatchcase(seen, expected)
    return seen == expected


def record(name, rtype, expected, seen, verdict, why):
    return {"name": name, "type": rtype, "expected": expected, "seen": seen, "verdict": verdict, "why": why}


def check_group(name, rtype, expectations, answers, asked):
    """The records for all expectations of one name and type."""
    seen, via = lookup(answers, name, rtype)
    hop = f" (through CNAME {' -> '.join(via)})" if via else ""
    if not seen and asked and (name, rtype) not in asked and not via:
        return [record(name, rtype, e["value"], [], "not-asked",
                       f"no question for {name} {rtype} in the input: not collected, so not checked.")
                for e in expectations]
    out, used = [], set()
    values = [e for e in expectations if e["value"] not in ("*", "!")]
    for item in expectations:
        if item["value"] == "*":
            out.append(record(name, rtype, "*", seen, "ok" if seen else "missing",
                              f"{len(seen)} record(s){hop}." if seen else f"no {rtype} record at all."))
        elif item["value"] == "!":
            out.append(record(name, rtype, "!", seen, "unexpected" if seen else "ok",
                              f"must have no {rtype} record, has {len(seen)}{hop}." if seen else f"no {rtype} record, as expected."))
            used.update(seen)
    for item in values:
        hits = [value for value in seen if matches(rtype, item["value"], value)]
        used.update(hits)
        if hits:
            out.append(record(name, rtype, item["value"], hits, "ok", f"as expected{hop}."))
        elif not seen:
            out.append(record(name, rtype, item["value"], [], "missing", f"no {rtype} record at {name}."))
        else:
            others = [value for value in seen if not any(matches(rtype, e["value"], value) for e in values)]
            out.append(record(name, rtype, item["value"], others or seen, "differs",
                              f"{rtype} is {', '.join(others or seen)}{hop}, not {item['value']}."))
    # Extra values next to expected ones: an A record of the old server left beside the new one.
    if values and rtype != "TXT" and all(r["verdict"] == "ok" for r in out):
        for value in seen:
            if value not in used:
                out.append(record(name, rtype, "-", [value], "unexpected",
                                  f"{value} is not in the expectations for {name} {rtype}{hop}."))
    return out


def check_mail(answers, domains, here):
    """mail-mismatch records: local domains whose MX points elsewhere, and MX here for other domains."""
    out = []
    label = ", ".join(sorted(here))
    for domain in domains:
        hosts = [mx_host(value) for value in answers.get((domain, "MX"), [])]
        if not hosts:
            out.append(record(domain, "MX", label, [], "mail-mismatch",
                              "this box delivers mail for it, and it has no MX in the answers "
                              "(not collected, or mail goes to its A record)."))
        elif not set(hosts) & here:
            out.append(record(domain, "MX", label, answers[(domain, "MX")], "mail-mismatch",
                              "this box delivers mail for it, but its MX points elsewhere: mail sent from "
                              "this box to it stays here, unread. Remove the domain here, or point its MX here."))
    for (name, rtype), values in sorted(answers.items()):
        if rtype == "MX" and name not in domains and {mx_host(value) for value in values} & here:
            out.append(record(name, "MX", label, values, "mail-mismatch",
                              "its MX points here, but this box does not deliver mail for it: its mail is "
                              "refused or relayed."))
    return out


def read_text(path, what):
    try:
        if path == "-":
            return sys.stdin.read()
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError as error:
        raise common.ToolError(f"the {what} {path} could not be read ({error.strerror})")


def text_line(item):
    seen = ", ".join(item["seen"]) or "-"
    return (f"{item['verdict']:<13} {common.shown(item['name'])} {item['type']}  expected "
            f"{common.shown(item['expected'])}  seen {common.shown(seen)}  {common.shown(item['why'])}")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("files", nargs="*", metavar="FILE", help="dig output (default: standard input)")
    parser.add_argument("--expect", required=True, metavar="FILE", help="the expectations file (NAME TYPE VALUE)")
    parser.add_argument("--local-mail", metavar="FILE", help="the domains this box delivers mail for, one per line")
    parser.add_argument("--local-mx-names", metavar="NAMES", help="host names that mean this box in an MX")
    common.add_format_option(parser)
    args = parser.parse_args()
    if args.local_mail and not args.local_mx_names:
        parser.error("--local-mail needs --local-mx-names")
    expectations = read_expectations(read_text(args.expect, "expectations file"), args.expect)
    answers, asked = {}, set()
    for path in args.files or ["-"]:
        found, questions = read_answers(read_text(path, "dig output"), "standard input" if path == "-" else path)
        for key, values in found.items():
            answers.setdefault(key, []).extend(v for v in values if v not in answers.get(key, []))
        asked |= questions
    groups = {}
    for item in expectations:
        groups.setdefault((item["name"], item["type"]), []).append(item)
    out = []
    for (name, rtype), items in groups.items():
        out += check_group(name, rtype, items, answers, asked)
    if args.local_mail:
        domains = [norm_name(line) for line in read_text(args.local_mail, "local mail list").splitlines()
                   if line.strip() and not line.strip().startswith("#")]
        here = {norm_name(name) for name in re.split(r"[,\s]+", args.local_mx_names) if name.strip()}
        out += check_mail(answers, domains, here)
    for item in out:
        if args.format == "text":
            print(text_line(item))
        else:
            common.write_record(item)
    problems = [item for item in out if item["verdict"] != "ok"]
    head = f"{len(problems)} problem(s)" if problems else "nothing found"
    records_read = sum(len(values) for values in answers.values())
    print(f"{head} ({len(expectations)} expectation(s), {records_read} answer record(s) read)", file=sys.stderr)
    return common.NO if problems else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
