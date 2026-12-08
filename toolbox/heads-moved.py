#!/usr/bin/env python3
"""heads-moved: which pull requests are no longer at the commit that was reviewed?

What it does
  Reads pins: each a pull request number and the full commit SHA that was reviewed or tested.
  For each, it looks up the pull request now and prints:
  {"number": 123, "pinned": "<sha>", "head": "<sha now>", "state": "open", "moved": false}
  A pull request that is no longer open is reported with its state; it cannot be merged as pinned.

Why
  A review applies to one commit. Contributors push after review, bots rebase, and a merge script
  run hours later can merge code nobody looked at. This is the check that stops that, kept separate
  so any queue, train or script can run it right before acting.

Pins
  One per line, either JSON ({"number": 123, "head": "<sha>"}, as pr-head prints them) or plain text
  "123 <sha>". Blank lines and lines starting with # are ignored.

Usage
  heads-moved.py pins.txt
  pr-head.py 123 124 > pins.jsonl   ... review ...   heads-moved.py pins.jsonl --format text
  cat pins.txt | heads-moved.py

Reads: the pins file (or standard input) and each pull request through GitHub's API. Changes nothing.
Calls: gh.
Exit codes: 0 every pull request is open and still at its pin, 1 at least one moved or is not open,
2 bad command line, 4 gh failed or a pin line could not be read.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def parse_pins(lines):
    """(number, sha) pairs from JSON records or "number sha" lines."""
    pins = []
    for number, line in enumerate(lines, start=1):
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if text.startswith("{"):
            record = json.loads(text)
            pins.append((int(record["number"]), record["head"]))
            continue
        parts = text.split()
        if len(parts) != 2 or not parts[0].lstrip("#").isdigit():
            raise common.ToolError(f"pin line {number} is neither JSON nor 'number sha'")
        pins.append((int(parts[0].lstrip("#")), parts[1]))
    for number, sha in pins:
        # Seven characters is the shortest form git itself prints; anything shorter is ambiguous.
        if len(sha) < 7 or any(char not in "0123456789abcdefABCDEF" for char in sha):
            raise common.ToolError(f"the pin of #{number} is not a commit SHA of 7 or more hex digits")
    return pins


def check_pin(number, pinned, repo):
    pull = common.gh_api(f"repos/{repo}/pulls/{number}")
    state = "merged" if pull.get("merged_at") else pull["state"]
    head = pull["head"]["sha"]
    # A short pin ("abc1234") is compared with the start of the full SHA.
    moved = not head.startswith(pinned.lower())
    return {"number": number, "pinned": pinned, "head": head, "state": state, "moved": moved}


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("pins", nargs="?", help="the pins file (default: standard input)")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    if args.pins:
        with open(args.pins, encoding="utf-8") as handle:
            pins = parse_pins(handle.readlines())
    else:
        pins = parse_pins(sys.stdin.readlines())
    all_good = True
    for number, pinned in pins:
        result = check_pin(number, pinned, args.repo)
        all_good = all_good and not result["moved"] and result["state"] == "open"
        if args.format == "text":
            verdict = "MOVED" if result["moved"] else "still at its pin"
            print(f"#{number} {result['state']}: {verdict} (pinned {pinned[:12]}, now {result['head'][:12]})")
        else:
            common.write_record(result)
    return common.OK if all_good else common.NO


if __name__ == "__main__":
    common.main_wrapper(main)
