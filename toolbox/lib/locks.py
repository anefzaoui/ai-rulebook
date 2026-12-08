"""locks: where the lock pieces (lock-take, lock-release, lock-status) keep their locks.

A lock is a folder, NAME.lock, inside one shared locks folder. Creating a folder is atomic on every
common file system: when two processes try at once, exactly one succeeds. Inside the lock folder,
owner.json says who holds it:
  {"name": ..., "id": <random id given to the holder>, "note": ..., "host": ..., "pid": ...,
   "taken": "2026-01-01T10:00:00Z"}
Only the holder knows the id, and lock-release needs it, so nobody releases someone else's lock by
mistake.
"""
import json
import os
import re
import tempfile
from datetime import datetime, timezone

from lib import common

OWNER_FILE = "owner.json"
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def default_folder():
    """The machine's temporary folder plus "agent-locks": shared by every user of this machine."""
    return os.path.join(tempfile.gettempdir(), "agent-locks")


def add_folder_option(parser):
    parser.add_argument("--dir", default=default_folder(), metavar="FOLDER",
                        help=f"the shared locks folder (default: {default_folder()})")


def lock_path(folder, name):
    # A name is a plain word, so it can never point outside the locks folder ("../x" is refused).
    if not SAFE_NAME.match(name):
        raise common.ToolError(f"lock name '{name}' must be letters, digits, '.', '_' or '-' (64 at most)")
    return os.path.join(folder, name + ".lock")


def read_owner(path):
    """The owner record of a lock folder, or None if it has none (being created, or damaged)."""
    try:
        with open(os.path.join(path, OWNER_FILE), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def now_text():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def age_seconds(owner):
    """How long ago the lock was taken, or None when unknown."""
    try:
        taken = datetime.strptime(owner["taken"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (KeyError, TypeError, ValueError):
        return None
    return int((datetime.now(timezone.utc) - taken).total_seconds())
