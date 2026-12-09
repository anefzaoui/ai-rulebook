#!/usr/bin/env python3
"""claims-check: check a filled claims checklist (from claims-list) before a stamp is written: every
claim answered PASS, FAIL or NOT CHECKED, each FAIL and NOT CHECKED with a reason, none deleted.

What it does
  Reads the checklist claims-list wrote and the verifier filled in. It refuses the list when:
  - a claim has no Result, or one that is not PASS, FAIL or NOT CHECKED;
  - a FAIL or NOT CHECKED has no Reason;
  - the number of claims is not the one the list's header states (a claim was deleted or added);
  - --head is given and the list's "Head:" line names another commit (the claims were checked on
    a different commit);
  - a claim FAILED, unless --allow-fail (a false claim is fixed, or taken out of the description,
    before the merge; --allow-fail writes it into the stamp instead).
  --format stamp prints, when the list passes, a stamp draft for comment-stamp:
    Verified: claims 1, 2 and 4 of the description, at <head>.
    Not verified: claim 3 (NOT CHECKED: no macOS machine).
  and nothing (exit 1) when it does not.

Why
  A verifier's list came back with three of nine claims blank, and the stamp said "Verified: all
  claims". Another had "FAIL" with no word on what failed, and the author could not act on it. A
  checklist is only evidence when it is complete, so the stamp is written from the list, and only
  after this check passes.

Usage
  claims-check.py claims-123.md --format text
  claims-check.py claims-123.md --head <SHA> --format stamp > stamp-123.md
  claims-check.py claims-123.md                 one record: {"ok", "claims", "results", "problems"}

Reads: the checklist file. Changes nothing (the stamp goes to standard output). Calls: nothing.
Exit codes: 0 complete (and, without --allow-fail, nothing failed); 1 refused, with the reasons;
2 bad command line; 4 the file is unreadable or is not a claims checklist.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import basefile, common  # noqa: E402

CLAIM = re.compile(r"^(\d+)\.\s+(.+)$")
RESULT = re.compile(r"^\s*-?\s*Result:\s*(.*)$", re.IGNORECASE)
REASON = re.compile(r"^\s*-?\s*Reason:\s*(.*)$", re.IGNORECASE)
COUNT = re.compile(r"^This list has (\d+) claims?\.", re.MULTILINE)
HEAD = re.compile(r"^Head:\s*([0-9a-fA-F]{7,40})\s*$", re.MULTILINE)
ANSWERS = ("PASS", "FAIL", "NOT CHECKED")


def parse(text):
    """(stated count, head, [{"n", "claim", "result", "reason"}]) from a checklist."""
    count = COUNT.search(text)
    if not count:
        raise common.ToolError('this is not a claims checklist: no "This list has N claims." line')
    head = HEAD.search(text)
    results, current = [], None
    for line in text.splitlines():
        claim, result, reason = CLAIM.match(line), RESULT.match(line), REASON.match(line)
        if claim:
            current = {"n": int(claim.group(1)), "claim": claim.group(2).strip(), "result": "", "reason": ""}
            results.append(current)
        elif current and result:
            # "pass", "Pass." and "**PASS**" all mean PASS.
            current["result"] = re.sub(r"[^A-Za-z ]", "", result.group(1)).strip().upper()
        elif current and reason:
            current["reason"] = reason.group(1).strip()
    return int(count.group(1)), head.group(1).lower() if head else None, results


def same_commit(stated, expected):
    """Whether two SHAs name the same commit (one may be the short form of the other)."""
    if not stated:
        return False
    stated, expected = stated.lower(), expected.lower()
    return expected.startswith(stated) or stated.startswith(expected)


def problems_of(count, head, results, expected_head, allow_fail):
    problems = []
    if len(results) != count or [item["n"] for item in results] != list(range(1, count + 1)):
        problems.append(f"the header says {count} claims, the list holds {len(results)} numbered 1 to N in order: "
                        "a claim was deleted, added or renumbered")
    if expected_head and not same_commit(head, expected_head):
        problems.append(f"the list was made for {head or 'no stated commit'}, not for {expected_head}")
    for item in results:
        if item["result"] not in ANSWERS:
            problems.append(f"claim {item['n']}: Result is {item['result'] or 'empty'}; write PASS, FAIL or NOT CHECKED")
        elif item["result"] != "PASS" and not item["reason"]:
            problems.append(f"claim {item['n']}: {item['result']} needs a Reason")
        elif item["result"] == "FAIL" and not allow_fail:
            problems.append(f"claim {item['n']} FAILED ({item['reason']}): fix it or take it out of the "
                            "description first (or pass --allow-fail to stamp it as failed)")
    return problems


def numbers(items):
    """Claim numbers as people write them: "1-45 and 47", "1, 3 and 5"."""
    runs = []  # [first, last] of each run of consecutive numbers
    for number in (item["n"] for item in items):
        if runs and number == runs[-1][1] + 1:
            runs[-1][1] = number
        else:
            runs.append([number, number])
    names = [str(a) if a == b else f"{a}-{b}" for a, b in runs]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def stamp(results, head):
    passed = [item for item in results if item["result"] == "PASS"]
    failed = [item for item in results if item["result"] == "FAIL"]
    unchecked = [item for item in results if item["result"] == "NOT CHECKED"]
    at = f", at {head}" if head else ""
    word = "claim" if len(passed) == 1 else "claims"
    lines = [f"Verified: {word} {numbers(passed)} of the description{at}." if passed
             else "Verified: none of the description's claims (see below)."]
    if failed:
        lines.append("Failed: " + "; ".join(f"claim {item['n']} ({item['reason']})" for item in failed) + ".")
    lines.append("Not verified: " + ("; ".join(f"claim {item['n']} (NOT CHECKED: {item['reason']})"
                                               for item in unchecked) + "." if unchecked else "none."))
    return "\n".join(lines) + "\n"


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("checklist", help="the filled claims checklist")
    parser.add_argument("--head", metavar="SHA", help="the commit that was verified; the list must name it")
    parser.add_argument("--allow-fail", action="store_true", help="a FAIL (with its reason) does not refuse the list")
    parser.add_argument("--format", choices=("jsonl", "text", "stamp"), default="jsonl",
                        help="jsonl (default): one record; text: for people; stamp: a stamp draft when it passes")
    args = parser.parse_args()
    count, head, results = parse(basefile.read_trusted_file(args.checklist))
    problems = problems_of(count, head, results, args.head, args.allow_fail)
    if args.format == "stamp":
        if problems:
            print("claims-check: no stamp, the list is not complete:\n" + "\n".join(f"- {p}" for p in problems),
                  file=sys.stderr)
        else:
            sys.stdout.write(stamp(results, head))
    elif args.format == "text":
        tally = {answer: sum(item["result"] == answer for item in results) for answer in ANSWERS}
        print(f"{args.checklist}: {len(results)} claims; " + ", ".join(f"{n} {a}" for a, n in tally.items()))
        print("\n".join(f"- {p}" for p in problems) if problems else "complete: a stamp may be written from it")
    else:
        common.write_record({"ok": not problems, "claims": len(results), "head": head,
                             "results": results, "problems": problems})
    return common.NO if problems else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
