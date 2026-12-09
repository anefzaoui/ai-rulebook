#!/usr/bin/env python3
"""queue-next: the next entry of a merge queue file that is not marked done yet.

What it does
  A queue is a plain text file you edit by hand: one pull request per line, with the commit that was
  reviewed, in merge order ("123 <sha>"; JSON records {"number", "head"} work too). A done file holds
  the lines already handled, in the same form. queue-next prints the first queue entry not in the
  done file, as {"number": 123, "head": "<sha>"} (with --format text: "123 <sha>"), or nothing when
  the queue is finished.
  It reads both files again at every call, so you can append to or reorder the queue while a merge
  line runs; the running script never needs editing.

Why
  The merge line was once a series of small scripts with the numbers written into them ("merge B
  once A is done"), and editing a running script made the shell execute a mix of old and new lines.
  The queue belongs in a data file that a loop reads, one entry at a time.

Usage
  queue-next.py queue.txt --done queue.done
  queue-next.py queue.txt --done queue.done | pr-head.py
  queue-next.py queue.txt --done queue.done --all      every entry not done yet (a merge train's list)
  echo "123 <sha>" >> queue.done            mark it handled (the merge-line flow does this)

Reads: the two files. Changes nothing. Calls: nothing. No network.
Exit codes: 0 printed the next entry (with --all: every pending one), 1 the queue is finished, 2 bad command line, 4 a line could not
be read.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def entries(path):
    """(number, head) pairs from a queue or done file; a missing done file is an empty one."""
    if not os.path.exists(path):
        return []
    pairs = []
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            text = line.strip()
            if not text or text.startswith("#"):
                continue
            if text.startswith("{"):
                record = json.loads(text)
                pairs.append((int(record["number"]), record["head"]))
                continue
            parts = text.split()
            if len(parts) != 2 or not parts[0].lstrip("#").isdigit():
                raise common.ToolError(f"{path} line {number}: expected '<number> <sha>'")
            pairs.append((int(parts[0].lstrip("#")), parts[1]))
    return pairs


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("queue", help="the queue file")
    parser.add_argument("--done", required=True, metavar="FILE", help="the file of handled entries")
    parser.add_argument("--all", action="store_true", help="print every entry not done yet, in order")
    common.add_format_option(parser)
    args = parser.parse_args()
    done = set(entries(args.done))
    pending = [(number, head) for number, head in entries(args.queue) if (number, head) not in done]
    for number, head in pending if args.all else pending[:1]:
        if args.format == "text":
            print(f"{number} {head}")
        else:
            common.write_record({"number": number, "head": head})
    return common.OK if pending else common.NO


if __name__ == "__main__":
    common.main_wrapper(main)
