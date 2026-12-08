#!/usr/bin/env python3
"""lock-status: who holds which lock, since when, and why.

What it does
  Lists the locks in the shared locks folder (or only the one you name): name, holder's host and
  process id, age in seconds, and note. With --stale-after SECONDS, each lock also says whether it
  is older than that. The holder's id is never printed: it is what lets the holder release the lock.

Why
  Before you wait for a lock, or wonder whether to break one, you need to know who holds it and for
  what. Guessing from folder dates once led to a live lock being treated as left over.

Usage
  lock-status.py --format text
  lock-status.py screen
  lock-status.py --stale-after 7200

Reads: the locks folder. Changes nothing. Calls: nothing. No network.
Exit codes: 0 done (with a name: the lock is held), 1 a named lock is free, 2 bad command line.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common, locks  # noqa: E402


def lock_names(folder, only):
    if only:
        return [only]
    if not os.path.isdir(folder):
        return []
    return sorted(entry[:-5] for entry in os.listdir(folder) if entry.endswith(".lock"))


def status_of(folder, name, stale_after):
    path = locks.lock_path(folder, name)
    if not os.path.isdir(path):
        return {"name": name, "held": False}
    owner = locks.read_owner(path) or {}
    record = {"name": name, "held": True, "host": owner.get("host"), "pid": owner.get("pid"),
              "age_seconds": locks.age_seconds(owner), "note": owner.get("note"), "path": path}
    if stale_after is not None and record["age_seconds"] is not None:
        record["stale"] = record["age_seconds"] >= stale_after
    return record


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("name", nargs="?", help="only this lock")
    parser.add_argument("--stale-after", type=int, metavar="SECONDS")
    locks.add_folder_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    records = [status_of(args.dir, name, args.stale_after) for name in lock_names(args.dir, args.name)]
    for record in records:
        if args.format == "jsonl":
            common.write_record(record)
        elif not record["held"]:
            print(f"{record['name']}: free")
        else:
            stale = " (STALE)" if record.get("stale") else ""
            print(f"{record['name']}: held by {record['host']} pid {record['pid']} for "
                  f"{record['age_seconds']} s{stale}: {record['note'] or 'no note'}")
    if args.format == "text" and not records:
        print(f"no locks in {args.dir}")
    if args.name and not records[0]["held"]:
        return common.NO
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
