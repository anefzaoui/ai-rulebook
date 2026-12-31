#!/usr/bin/env python3
"""config-expect: does the configuration a program really uses say what it should, key by key?

What it does
  Reads the effective configuration a program printed (collected before: `sshd -T -C user=NAME`,
  `postconf -n`, `php -i`, `sysctl -a`, `nginx -T`, any `key value` or `key = value` lines) and an
  expectations file, and prints one record per expectation:
    {"key": "passwordauthentication", "expected": "= no", "seen": ["yes"], "verdict": "differs",
     "why": "..."}
  Expectations, one per line:
    key = value        every occurrence of the key has this value (and there is one)
    key != value       no occurrence has this value (a missing key passes)
    key ~ regex        every occurrence matches the regular expression (Python re.search)
    key has value      at least one occurrence has this value (keys that repeat: sshd's hostkey,
                       listenaddress; nginx's server_name)
    key exists         the key is there, whatever its value
    key absent         the key is not there
  Keys compare without case (sshd prints them in lower case, people write PasswordAuthentication);
  values compare without case and with runs of blanks as one space; a regex is used as written
  (add (?i) yourself). A `[label]` line starts a section that applies only with --label label
  (`[admin, deploy]` for several), so one file serves several user classes of `sshd -T -C`; lines
  before the first section apply to every label.
  Verdicts: ok, differs (a value that is not the expected one), missing (no such key),
  unexpected (a key that should be absent).

  Input lines: `key value` (sshd -T, nginx -T: a trailing ";" is dropped, block lines with { or }
  are skipped), `key = value` (postconf, sysctl) or `key => value => master` (php -i: the local
  value counts). --format-in auto (default) tells them apart line by line; space or equals forces
  one. Blank lines and lines starting with # are skipped.

Why
  A cloud image's SSH drop-in, sorted first, kept password logins on: sshd keeps the first value it
  reads for most keywords, so the line the owner added later in another file changed nothing, and
  reading the files said "off". The rule is to verify the effective configuration (what the
  program prints it uses), not the file, and for each class of user that a Match block treats
  differently.

Usage
  sshd -T -C user=deploy,host=client.example.org,addr=192.0.2.50 > sshd-deploy.txt
  config-expect.py --expect sshd.expect --label deploy sshd-deploy.txt
  postconf -n | config-expect.py --expect postfix.expect --format text
  sysctl -a 2>/dev/null > sysctl.txt; config-expect.py --expect sysctl.expect sysctl.txt

An expectations file:
  # every user class
  PasswordAuthentication = no
  PermitRootLogin ~ ^(no|prohibit-password)$
  X11Forwarding != yes
  [deploy]
  AllowTcpForwarding = no
  [admin, backup]
  AuthenticationMethods = publickey

Reads: the file named (default: standard input) and the expectations file. Changes nothing.
Calls: nothing. No network: you run sshd -T, postconf and the others yourself. Only the values of
the keys the expectations name are printed, as read: write no expectation on a key that holds a
secret (php -i can show passwords set in the environment).
Exit codes: 0 every expectation holds; 1 one does not; 2 bad command line (a --label the file has
no section for, or a file with sections and no --label); 4 bad input (an unreadable file, a bad
expectation line or regex): then nothing was checked.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

SECTION = re.compile(r"^\[([^\]]+)\]$")
# "key = value", "key != value", "key ~ regex", "key has value"; "key exists", "key absent".
WITH_VALUE = re.compile(r"^([^\s=!~]+)\s*(!=|=|~)\s*(.*)$")
WORD_OP = re.compile(r"^(\S+)\s+(has)\s+(.*)$")
NO_VALUE = re.compile(r"^(\S+)\s+(exists|absent)$")
EQUALS_LINE = re.compile(r"^([^\s=]+)\s*=(?!>)\s*(.*)$")
PHP_LINE = re.compile(r"^(.+?)\s+=>\s+(.*?)(?:\s+=>\s+.*)?$")


def norm_key(key):
    return key.strip().lower()


def norm_value(value):
    return " ".join(value.split()).lower()


def read_config(text, shape="auto"):
    """{key: [values in the order printed]} from a program's configuration output."""
    config = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key = value = None
        if shape in ("auto", "equals") and " => " in line:
            match = PHP_LINE.match(line)
            if match:
                key, value = match.groups()
        if key is None and shape in ("auto", "equals"):
            match = EQUALS_LINE.match(line)
            if match:
                key, value = match.groups()
        if key is None and shape in ("auto", "space"):
            if line.endswith("{") or line.startswith("}") or line == "}":
                continue   # nginx -T: the start or end of a block, not a directive
            key, _, value = line.partition(" ")
            value = value.strip()
            if value.endswith(";"):
                value = value[:-1].rstrip()
        if key is None:
            continue   # --format-in equals: a line without "=" is not a setting
        config.setdefault(norm_key(key), []).append(" ".join(value.split()))
    return config


def read_expectations(text, source, label):
    """[{key, op, value, text, line}] that apply to `label` (or to every label: no section)."""
    found, sections, current = [], set(), None
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = SECTION.match(line)
        if match:
            current = {name.strip() for name in match.group(1).split(",") if name.strip()}
            sections |= current
            continue
        item = parse_expectation(line, f"{source} line {number}")
        item["line"] = number
        if current is None or (label is not None and label in current):
            found.append(item)
    if sections and label is None:
        raise UsageError(f"{source} has sections ({', '.join(sorted(sections))}): pick one with --label NAME")
    if sections and label is not None and label not in sections:
        raise UsageError(f"{source} has no section [{label}] (it has: {', '.join(sorted(sections))})")
    return found


class UsageError(Exception):
    """A command line that does not fit the file: exit code 2."""


def parse_expectation(line, where):
    match = NO_VALUE.match(line)
    if match:
        key, op = match.groups()
        return {"key": norm_key(key), "op": op, "value": None, "text": op}
    match = WORD_OP.match(line) or WITH_VALUE.match(line)
    if not match:
        raise common.ToolError(f"{where} is not 'key = value', 'key != value', 'key ~ regex', "
                               "'key has value', 'key exists' or 'key absent'")
    key, op, value = match.groups()
    value = value.strip()
    if op == "~":
        try:
            re.compile(value)
        except re.error as error:
            raise common.ToolError(f"{where}: the regex does not compile ({error})")
    return {"key": norm_key(key), "op": op, "value": value, "text": f"{op} {value}"}


def judge(item, seen):
    """(verdict, why) for one expectation against the values of its key."""
    op, value = item["op"], item["value"]
    if op == "exists":
        return ("ok", "present.") if seen else ("missing", "the key is not in the output.")
    if op == "absent":
        return ("unexpected", "the key should not be set.") if seen else ("ok", "not set, as expected.")
    if op == "!=":
        bad = [v for v in seen if norm_value(v) == norm_value(value)]
        return ("differs", f"has the value it must not have ({len(bad)} time(s)).") if bad else ("ok", "as expected.")
    if not seen:
        return "missing", "the key is not in the output (a program prints only what it knows: check the key's name)."
    if op == "has":
        if any(norm_value(v) == norm_value(value) for v in seen):
            return "ok", "as expected."
        return "differs", f"none of its {len(seen)} value(s) is {value}."
    if op == "=":
        bad = [v for v in seen if norm_value(v) != norm_value(value)]
    else:
        bad = [v for v in seen if not re.search(value, v)]
    if not bad:
        return "ok", "as expected."
    if len(seen) > 1:
        return "differs", f"{len(bad)} of its {len(seen)} occurrences do not fit."
    if op == "~":
        return "differs", "the value the program uses does not match."
    return "differs", f"the program uses {seen[0]}, not {value}."


def read_text(path, what):
    try:
        if path == "-":
            return sys.stdin.read()
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError as error:
        raise common.ToolError(f"the {what} {path} could not be read ({error.strerror})")


def text_line(item):
    seen = " | ".join(item["seen"]) if item["seen"] else "-"
    return (f"{item['verdict']:<10} {common.shown(item['key'])} {common.shown(item['expected'])}  "
            f"seen {common.shown(seen)}  {common.shown(item['why'])}")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("file", nargs="?", default="-", metavar="FILE", help="the configuration output (default: standard input)")
    parser.add_argument("--expect", required=True, metavar="FILE", help="the expectations file")
    parser.add_argument("--label", metavar="NAME", help="the section of the expectations file to use as well")
    parser.add_argument("--format-in", choices=("auto", "space", "equals"), default="auto",
                        help="how the input writes a setting (default: auto, line by line)")
    common.add_format_option(parser)
    args = parser.parse_args()
    try:
        expectations = read_expectations(read_text(args.expect, "expectations file"), args.expect, args.label)
    except UsageError as error:
        parser.error(str(error))
    config = read_config(read_text(args.file, "configuration output"), args.format_in)
    out = []
    for item in expectations:
        seen = config.get(item["key"], [])
        verdict, why = judge(item, seen)
        out.append({"key": item["key"], "expected": item["text"], "seen": seen, "verdict": verdict, "why": why})
    for item in out:
        if args.format == "text":
            print(text_line(item))
        else:
            common.write_record(item)
    problems = [item for item in out if item["verdict"] != "ok"]
    head = f"{len(problems)} problem(s)" if problems else "nothing found"
    where = f", label {args.label}" if args.label else ""
    print(f"{head} ({len(out)} expectation(s){where}, {len(config)} key(s) read)", file=sys.stderr)
    return common.NO if problems else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
