#!/usr/bin/env python3
"""lock-take: take a named lock that agents and scripts on one machine share. A dry run unless you
add --apply.

What it does
  Creates the folder NAME.lock in the shared locks folder. Creating a folder is atomic, so when two
  processes try at once, exactly one gets the lock. The winner gets a random id, printed as
  {"name": "screen", "id": "...", "path": "..."} (with --format text: the id alone, for a shell
  variable); keep it, lock-release needs it.
  If the lock is held, it prints who holds it, since when, and their note, and exits 1.
  With --wait it tries again every 10 seconds until the lock is free or the time is up.

Why
  Several agents on one machine once shared a screen, a virtual machine and a handful of build
  slots by convention. Two of them typed into the same window; two builds filled a disk. A lock with
  an owner file makes the convention checkable: who holds it, since when, for what. Releasing needs
  the holder's id, so nobody frees a lock that is not theirs.

Stale locks
  A holder that crashed leaves its lock behind. --stale-after SECONDS says how old a lock must be to
  count as stale, and --break-stale takes such a lock over (both are needed, on purpose). Before
  breaking one, make sure its holder is really gone: lock-status shows its host, process id and note.

Usage
  lock-take.py screen --note "checking the settings window"            dry run
  lock-take.py screen --note "checking the settings window" --apply
  LOCK_ID=$(lock-take.py merge-line --wait 3600 --apply --format text)
  lock-take.py build-1 --stale-after 7200 --break-stale --apply

Reads: the locks folder. Changes (only with --apply): creates NAME.lock and its owner.json.
Calls: nothing. No network.
Exit codes: 0 taken (or would be), 1 held by someone else, 2 bad command line, 3 still held when
--wait ran out, 4 the locks folder cannot be written.
"""
import json
import os
import secrets
import shutil
import socket
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common, locks  # noqa: E402

RETRY_SECONDS = 10


def try_take(path, name, note):
    """Create the lock folder and its owner file. Returns the owner record, or None if held."""
    try:
        os.mkdir(path)  # atomic: only one process can create it
    except FileExistsError:
        return None
    owner = {"name": name, "id": secrets.token_hex(8), "note": note, "host": socket.gethostname(),
             "pid": os.getpid(), "taken": locks.now_text()}
    with open(os.path.join(path, locks.OWNER_FILE), "w", encoding="utf-8") as handle:
        json.dump(owner, handle)
    return owner


def break_stale(path, name, note, stale_after):
    """Take over a lock older than stale_after seconds. Returns the new owner, or None.

    Two processes may find the same stale lock at once. Overwriting its owner file would let both
    believe they won, so the stale folder is first renamed out of the way: a rename is atomic, only
    one process can move the folder, and the winner then takes the lock the normal way (mkdir).
    """
    holder = locks.read_owner(path)
    age = locks.age_seconds(holder) if holder else None
    if age is None or age < stale_after:
        return None
    moved = f"{path}.broken-{secrets.token_hex(4)}"
    try:
        os.rename(path, moved)
    except OSError:
        return None  # another process broke it first (or it was just released)
    if (locks.read_owner(moved) or {}).get("id") != holder.get("id"):
        # Between our look and the rename, the old lock was released and someone took a new one:
        # that one is not stale. Put it back and stay out of its way.
        try:
            os.rename(moved, path)
        except OSError:
            pass
        return None
    shutil.rmtree(moved, ignore_errors=True)
    owner = try_take(path, name, note)
    if owner:
        owner["broke"] = holder
        print(f"broke a stale lock held for {age} s by {holder.get('host')} pid {holder.get('pid')}",
              file=sys.stderr)
    return owner


def describe_holder(path):
    holder = locks.read_owner(path) or {}
    age = locks.age_seconds(holder)
    return (f"held by {holder.get('host', '?')} pid {holder.get('pid', '?')} for "
            f"{age if age is not None else '?'} s: {holder.get('note') or 'no note'}")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("name", help="the lock's name: letters, digits, '.', '_' or '-'")
    parser.add_argument("--note", default="", help="what you hold it for (shown to others)")
    parser.add_argument("--wait", type=int, default=0, metavar="SECONDS", help="keep trying this long")
    parser.add_argument("--stale-after", type=int, metavar="SECONDS")
    parser.add_argument("--break-stale", action="store_true")
    locks.add_folder_option(parser)
    common.add_format_option(parser)
    common.add_apply_option(parser, "take the lock")
    args = parser.parse_args()
    if args.break_stale and not args.stale_after:
        parser.error("--break-stale needs --stale-after SECONDS")
    path = locks.lock_path(args.dir, args.name)
    if not args.apply:
        state = describe_holder(path) if os.path.isdir(path) else "free"
        print(f"would take lock '{args.name}' at {path} (now: {state}). Add --apply to take it.")
        return common.OK
    os.makedirs(args.dir, exist_ok=True)
    deadline = time.monotonic() + args.wait
    while True:
        owner = try_take(path, args.name, args.note)
        if owner is None and args.break_stale:
            owner = break_stale(path, args.name, args.note, args.stale_after)
        if owner:
            if args.format == "text":
                print(owner["id"])
            else:
                common.write_record({"name": args.name, "id": owner["id"], "path": path})
            return common.OK
        if time.monotonic() + RETRY_SECONDS > deadline:
            print(f"lock '{args.name}' {describe_holder(path)}", file=sys.stderr)
            return common.NOT_YET if args.wait else common.NO
        time.sleep(RETRY_SECONDS)


if __name__ == "__main__":
    common.main_wrapper(main)
