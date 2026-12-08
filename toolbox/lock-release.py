#!/usr/bin/env python3
"""lock-release: give back a lock taken with lock-take. Needs the holder's id. A dry run unless you
add --apply.

What it does
  Checks that the lock's owner file carries the id you give (the one lock-take printed), then
  removes the owner file and the lock folder. A wrong id is refused, so a script never frees a lock
  that someone else holds. A lock folder holding anything besides its owner file is left alone and
  reported: it is not a lock this piece made.

Why
  A cleanup step once removed "every lock folder newer than my start", which included another
  agent's live lock; that agent's next step then ran at the same time as a second one. Before
  removing a lock, prove it is yours: the id does that.

Usage
  lock-release.py screen --id 3f2a9c0d1e4b5a67               dry run
  lock-release.py screen --id 3f2a9c0d1e4b5a67 --apply

Release in a step that always runs (a `finally`, a shell `trap ... EXIT`), so a stopped job does not
leave its lock behind.

Reads: the lock's owner file. Changes (only with --apply): removes the owner file and the lock folder.
Calls: nothing. No network.
Exit codes: 0 released (or would be), 1 refused (wrong id, not held, or not a lock this toolbox made),
2 bad command line, 4 the folder could not be removed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common, locks  # noqa: E402


def refusal(path, lock_id):
    """Why this lock may not be released with this id, or None when it may."""
    if not os.path.isdir(path):
        return "not held (no lock folder)"
    extra = [name for name in os.listdir(path) if name != locks.OWNER_FILE]
    if extra:
        return f"the lock folder holds other files too ({', '.join(sorted(extra)[:3])}); left alone"
    owner = locks.read_owner(path)
    if owner is None:
        return "it has no readable owner file; check it with lock-status and remove it by hand"
    if owner.get("id") != lock_id:
        return f"the id does not match: it is held by {owner.get('host')} pid {owner.get('pid')}"
    return None


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("name", help="the lock's name")
    parser.add_argument("--id", required=True, help="the id lock-take printed when you took it")
    locks.add_folder_option(parser)
    common.add_apply_option(parser, "release the lock")
    args = parser.parse_args()
    path = locks.lock_path(args.dir, args.name)
    why_not = refusal(path, args.id)
    if why_not:
        print(f"lock '{args.name}': refused, {why_not}")
        return common.NO
    if not args.apply:
        print(f"would release lock '{args.name}' at {path}. Add --apply to release it.")
        return common.OK
    os.remove(os.path.join(path, locks.OWNER_FILE))
    os.rmdir(path)  # only an empty folder can be removed this way: nothing else is ever deleted
    print(f"released lock '{args.name}'")
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
