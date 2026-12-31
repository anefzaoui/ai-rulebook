#!/usr/bin/env python3
"""parity-diff: compare two server inventories item by item; every missing, short or different
item is listed, also when the totals match.

What it does
  Reads two inventories, OLD and NEW (JSON Lines from host-inventory, or TSV lines
  "KIND<TAB>KEY<TAB>VALUE"), matches their items by kind and key, and prints one record per
  difference:
    {"kind": "maildir", "key": "/var/vmail/example.org/user-1/.Sent", "old": 1204, "new": null,
     "verdict": "missing"}
  verdict: "missing" (only in OLD), "extra" (only in NEW), "short" (a number smaller in NEW),
  "differs" (any other change). Then one summary record:
    {"summary": {"maildir": {"equal": 12, "differ": 1, "within_rules": 0}, ...},
     "equal": 40, "differ": 1, "within_rules": 0, "ignored": 3, "old": "host-a", "new": "host-b"}
  Every folder, table and service is its own item, so a dropped subfolder shows even when the
  totals of both sides agree (a moved message elsewhere can hide it in a total).

Why
  A migration's totals hid thousands of missing mail messages in subfolders the copy had dropped,
  and a bulk restore reported OK while it skipped data. A person comparing two long lists by eye
  misses exactly those lines. This compares every item, the same way every time.

Usage
  parity-diff.py old.jsonl new.jsonl --format text
  parity-diff.py old.jsonl new.jsonl --rule bytes=within:2% --rule rows=at-least --ignore '*.log'
  parity-diff.py old.jsonl new.jsonl --map /var/vmail=/srv/mail      the mail moved folder
  parity-diff.py counts-old.tsv counts-new.tsv                       hand-made TSV inventories

Options
  --rule KIND=RULE   how the numbers of one kind compare (can repeat; default exact for all):
                     exact      equal, or it is a difference ("short" when NEW is smaller);
                     at-least   NEW may be larger (more rows, more messages), and NEW may hold extra
                                items of that kind; smaller is "short";
                     within:N%  NEW may differ from OLD by up to N percent of OLD.
                     A state (not a number) is always compared exactly.
  --ignore GLOB      leave out the items whose key matches (can repeat; "*" also crosses "/").
  --map OLD=NEW      read OLD's keys that start with OLD as starting with NEW (can repeat): for a
                     folder, a database or a user that has another name on the new server.

Reads: the two files ("-" for standard input, for one of them). Changes nothing.
Calls: nothing. No network.
Exit codes: 0 the inventories are equal (inside the rules); 1 something differs; 2 bad command
line; 4 bad input (an unreadable file, a line that is neither JSON nor KIND<TAB>KEY<TAB>VALUE, an
item listed twice, or an empty inventory).
"""
import fnmatch
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

NUMBER = re.compile(r"^-?\d+(\.\d+)?$")  # "12", "-3", "4.5": not "inf", "1e5" or "0x10"
RULE = re.compile(r"^(exact|at-least|within:(\d+(?:\.\d+)?)%)$")


def as_number(value):
    """An int or float as itself, a string that holds one as that number, anything else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str) and NUMBER.match(value.strip()):
        return float(value) if "." in value else int(value)
    return None


def parse_line(line, where):
    """One inventory line -> (kind, key, value, label)."""
    if line.lstrip().startswith("{"):
        try:
            item = json.loads(line)
        except ValueError:
            raise common.ToolError(f"{where} is not JSON")
        if "summary" in item:
            return None  # a parity-diff summary piped back in
        if not all(field in item for field in ("kind", "key", "value")):
            raise common.ToolError(f"{where} has no kind, key and value")
        return str(item["kind"]), str(item["key"]), item["value"], item.get("label")
    fields = line.rstrip("\n").split("\t")
    if len(fields) < 3:
        raise common.ToolError(f"{where} is neither JSON nor KIND<TAB>KEY<TAB>VALUE")
    value = fields[2]
    number = as_number(value)
    return fields[0], fields[1], value if number is None else number, None


def read_inventory(path, maps):
    """{(kind, key): value} and the set of labels, from a file or "-" (standard input)."""
    try:
        if path == "-":
            lines = sys.stdin.readlines()
        else:
            with open(path, encoding="utf-8", errors="replace") as handle:
                lines = handle.readlines()
    except OSError as error:
        raise common.ToolError(f"cannot read {path}: {error.strerror}")
    items, labels = {}, set()
    for number, line in enumerate(lines, start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parsed = parse_line(line, f"{path} line {number}")
        if parsed is None:
            continue
        kind, key, value, label = parsed
        for old_prefix, new_prefix in maps:
            if key.startswith(old_prefix):
                key = new_prefix + key[len(old_prefix):]
                break
        if (kind, key) in items:
            raise common.ToolError(f"{path} line {number}: {kind} {key} is listed twice")
        items[(kind, key)] = value
        if label:
            labels.add(str(label))
    if not items:
        raise common.ToolError(f"{path} holds no inventory items (did host-inventory fail?)")
    return items, labels


def same(old, new):
    """Equal values; a number read from TSV ("12") equals the same number from JSON (12)."""
    if old == new:
        return True
    old_number, new_number = as_number(old), as_number(new)
    return old_number is not None and old_number == new_number


def verdict(old, new, rule):
    """(verdict, within_rule) for an item on both sides whose values are not equal."""
    old_number, new_number = as_number(old), as_number(new)
    if old_number is None or new_number is None:
        return "differs", False
    smaller = new_number < old_number
    if rule == "at-least":
        return ("short", False) if smaller else ("differs", True)
    if rule.startswith("within:"):
        margin = float(rule[len("within:"):-1]) / 100 * abs(old_number)
        if abs(new_number - old_number) <= margin:
            return ("short" if smaller else "differs"), True
    return ("short" if smaller else "differs"), False


def compare(old, new, rules, ignores):
    """The differences (records) and the counts per kind."""
    differences, counts, ignored = [], {}, 0
    for kind, key in sorted(set(old) | set(new)):
        if any(fnmatch.fnmatchcase(key, pattern) for pattern in ignores):
            ignored += 1
            continue
        tally = counts.setdefault(kind, {"equal": 0, "differ": 0, "within_rules": 0})
        rule = rules.get(kind, "exact")
        if (kind, key) not in new:
            result, allowed = "missing", False
        elif (kind, key) not in old:
            result, allowed = "extra", rule == "at-least"
        elif same(old[(kind, key)], new[(kind, key)]):
            tally["equal"] += 1
            continue
        else:
            result, allowed = verdict(old[(kind, key)], new[(kind, key)], rule)
        if allowed:
            tally["within_rules"] += 1
            continue
        tally["differ"] += 1
        differences.append({"kind": kind, "key": key, "old": old.get((kind, key)), "new": new.get((kind, key)),
                            "verdict": result})
    return differences, counts, ignored


def text_line(item):
    old = "-" if item["old"] is None else item["old"]
    new = "-" if item["new"] is None else item["new"]
    change = ""
    if as_number(item["old"]) is not None and as_number(item["new"]) is not None:
        change = f"  ({as_number(item['new']) - as_number(item['old']):+})"
    return f"{item['verdict']:<8} {item['kind']:<16} {common.shown(item['key'])}  old {old}  new {new}{change}"


def parse_rules(parser, values):
    rules = {}
    for value in values:
        kind, _, rule = value.partition("=")
        if not kind or not RULE.match(rule):
            parser.error(f"--rule {value}: expected KIND=exact, KIND=at-least or KIND=within:N%")
        rules[kind] = rule
    return rules


def parse_maps(parser, values):
    maps = []
    for value in values:
        old, sep, new = value.partition("=")
        if not sep or not old:
            parser.error(f"--map {value}: expected OLD=NEW")
        maps.append((old, new))
    return maps


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("old", help="the old server's inventory (JSON Lines or TSV; - for standard input)")
    parser.add_argument("new", help="the new server's inventory")
    parser.add_argument("--rule", action="append", default=[], metavar="KIND=RULE")
    parser.add_argument("--ignore", action="append", default=[], metavar="GLOB")
    parser.add_argument("--map", action="append", default=[], metavar="OLD=NEW")
    common.add_format_option(parser)
    args = parser.parse_args()
    if args.old == "-" and args.new == "-":
        parser.error("only one of OLD and NEW can be standard input")
    rules, maps = parse_rules(parser, args.rule), parse_maps(parser, args.map)
    old, old_labels = read_inventory(args.old, maps)
    new, new_labels = read_inventory(args.new, [])
    differences, counts, ignored = compare(old, new, rules, args.ignore)
    totals = {name: sum(tally[name] for tally in counts.values()) for name in ("equal", "differ", "within_rules")}
    old_name, new_name = ",".join(sorted(old_labels)) or args.old, ",".join(sorted(new_labels)) or args.new
    if args.format == "text":
        print(f"old {common.shown(old_name)} ({len(old)} items), new {common.shown(new_name)} ({len(new)} items)")
        for item in differences:
            print(text_line(item))
        extra = [f"{totals['within_rules']} within the rules"] if totals["within_rules"] else []
        extra += [f"{ignored} ignored"] if ignored else []
        print(f"{totals['equal']} items equal, {totals['differ']} differ" + (f" ({', '.join(extra)})" if extra else ""))
    else:
        for item in differences:
            common.write_record(item)
        common.write_record(dict({"summary": counts}, **totals, ignored=ignored, old=old_name, new=new_name))
    return common.NO if differences else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
