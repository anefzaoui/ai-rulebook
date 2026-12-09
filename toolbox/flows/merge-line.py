#!/usr/bin/env python3
"""merge-line: a merge queue that runs for hours. It merges reviewed pull requests one at a time,
each through the merge-pinned recipe, from a queue file you can append to while it runs. A pause
file holds it; it exits when it has been idle long enough. A dry run unless you add --apply.

What it does
  With --apply:
  1. Takes the machine-wide "merge-line" lock (lock-take, waiting up to --lock-wait seconds), so
     two merge lines, or a line and a merge train, never merge at once.
  2. Over and over:
     - if the hold file exists, takes no new entry (event "paused"; "resumed" when it is gone);
     - otherwise takes the first queue entry not in the done file (queue-next) and merges it with
       merge-pinned --apply (head still at the pin, stamp ready, CI green on that commit, merge at
       that commit, stamp posted). The entry is added to the done file, merged or not;
     - when there is nothing to do (queue finished, or held), waits --poll seconds and looks again,
       until it has been idle --idle-exit seconds: then it exits (event "idle-exit").
  3. Gives the lock back (lock-release), also after an error or Ctrl+C.
  Without --apply: runs merge-pinned's dry run on the first entry only, takes no lock, writes nothing.

  Every event is one JSON line on standard output (and in --log FILE, appended):
  {"time": "...", "flow": "merge-line", "event": "merged", "number": 123, "head": "<sha>"}
  Events: started, lock-taken, paused, resumed, merging, merged, not-merged, skipped, idle-exit,
  lock-released, dry-run. merge-pinned's own output goes to standard error.

Why
  Two agents were each told "merge the ready pull requests" and both started on the same list: one
  merged onto a base the other's CI had never seen, and the base was red for an hour. Another time a
  merge line stopped at its first refusal and the rest of the queue waited all night. And a line
  that never ends holds its lock forever, so nothing else can merge. Hence: one lock, a data file
  as the queue, go on past a refusal, a pause file instead of killing the process, and an exit when
  there is nothing left to do.

Usage
  merge-line.py --queue queue.txt --done queue.done --stamps stamps/                 dry run
  merge-line.py --queue queue.txt --done queue.done --stamps stamps/ --apply --log line.log
  merge-line.py ... --apply --idle-exit 1800 --hold line.hold      stay up 30 minutes for new entries
  touch line.hold     pause the line after the merge in progress; delete the file to resume

Options
  --queue FILE          "NUMBER FULL_SHA" per line, in merge order (# comments allowed). Append freely.
  --done FILE           the entries handled so far; the flow appends to it. Delete a line to retry it.
  --stamps DIR          DIR/NUMBER.md, the "Verified: / Not verified:" stamp of each pull request.
                        An entry with no stamp is skipped (and marked done).
  --hold FILE           the pause file (default: none, never paused).
  --log FILE            also append every event to this file.
  --idle-exit SECONDS   exit after this long with nothing to do (default 0: as soon as the queue is
                        finished). A held line is idle too, so a long hold ends the line and frees
                        the lock (a merge train waiting for the lock relies on that).
  --poll SECONDS        how often an idle line looks again (default 30).
  --lock-wait SECONDS   how long to wait for another merge line's lock (default 3600).
  --lock-dir DIR        the locks folder (default: lock-take's).
  --repo, --method, --allow-red-file, --ci-args
                        passed to merge-pinned as REPO, METHOD, ALLOW_RED and CI_ARGS.
  --shell PATH          the POSIX shell that runs the recipe (default: sh).

Reads: the queue, done and stamp files; through merge-pinned, the pull requests and their CI.
Changes (only with --apply): the lock; the done file and the log (appended); through merge-pinned,
merges and stamp comments.
Calls: lock-take, queue-next, lock-release, and the merge-pinned recipe (gh through its pieces).
Exit codes: 0 finished (or the dry run passed), 2 bad command line, 3 the lock stayed taken for
--lock-wait seconds (nothing was done), 4 a piece failed. In a dry run, merge-pinned's exit code.
A refusal of one entry does not change the exit code: read the events.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "components"))
from lib import common, flow  # noqa: E402

LOCK_NAME = "merge-line"


def lock_options(args):
    return ["--dir", args.lock_dir] if args.lock_dir else []


def take_lock(args):
    """The lock's id, or None when another holder kept it for --lock-wait seconds."""
    note = f"merge-line on {os.path.basename(args.queue)}"
    code, out = common.run_piece("lock-take", [LOCK_NAME, "--wait", str(args.lock_wait), "--note", note,
                                               "--format", "text", "--apply"] + lock_options(args))
    return out.strip() if code == common.OK else None


def release_lock(args, lock_id):
    common.run_piece("lock-release", [LOCK_NAME, "--id", lock_id, "--apply"] + lock_options(args))


def next_entry(args):
    """(number, head) of the first queue entry not done yet, or None."""
    code, out = common.run_piece("queue-next", [args.queue, "--done", args.done])
    if code != common.OK:
        return None
    record = json.loads(out.splitlines()[0])
    return record["number"], record["head"]


def stamp_path(args, number):
    return os.path.join(args.stamps, f"{number}.md")


def merge_pinned(args, number, head, apply):
    """Run the merge-pinned recipe on one entry; return its exit code."""
    settings = {"REPO": args.repo, "METHOD": args.method, "ALLOW_RED": args.allow_red_file,
                "CI_ARGS": args.ci_args}
    argv = (["--apply"] if apply else []) + [number, head, stamp_path(args, number)]
    return flow.recipe("merge-pinned", argv, settings, shell=args.shell)


def handle_entry(args, log, number, head):
    """Merge one entry (or skip it), then mark it done."""
    if not os.path.exists(stamp_path(args, number)):
        log.event("skipped", number=number, head=head, reason=f"no stamp {number}.md")
    else:
        log.event("merging", number=number, head=head)
        code = merge_pinned(args, number, head, apply=True)
        log.event("merged" if code == common.OK else "not-merged", number=number, head=head, exit_code=code)
    with open(args.done, "a", encoding="utf-8") as handle:
        handle.write(f"{number} {head}\n")


def run_line(args, log):
    """The loop: one entry at a time, paused while held, until idle for --idle-exit seconds."""
    idle_since, paused = None, False
    while True:
        entry = None
        if flow.is_held(args.hold):
            if not paused:
                log.event("paused", hold=args.hold)
                paused = True
        else:
            if paused:
                log.event("resumed")
                paused = False
            entry = next_entry(args)
        if entry is None:
            idle_since = flow.clock() if idle_since is None else idle_since
            idle = flow.clock() - idle_since
            if idle >= args.idle_exit:
                log.event("idle-exit", idle_seconds=round(idle), held=paused)
                return
            flow.sleep(min(args.poll, args.idle_exit - idle))
            continue
        idle_since = None
        handle_entry(args, log, *entry)


def dry_run(args, log):
    """merge-pinned's dry run on the first entry only; nothing taken, nothing written."""
    if flow.is_held(args.hold):
        log.event("dry-run", held=True, note="the hold file exists: the line would pause")
    entry = next_entry(args)
    if entry is None:
        log.event("dry-run", note="the queue is finished: nothing to merge")
        return common.OK
    number, head = entry
    if not os.path.exists(stamp_path(args, number)):
        log.event("dry-run", number=number, head=head, note=f"no stamp {number}.md: it would be skipped")
        return common.OK
    code = merge_pinned(args, number, head, apply=False)
    log.event("dry-run", number=number, head=head, exit_code=code,
              note="merge-pinned's dry run; nothing was merged or marked done")
    return code


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--queue", required=True, metavar="FILE")
    parser.add_argument("--done", required=True, metavar="FILE")
    parser.add_argument("--stamps", required=True, metavar="DIR")
    parser.add_argument("--hold", metavar="FILE")
    parser.add_argument("--log", metavar="FILE")
    parser.add_argument("--idle-exit", type=float, default=0, metavar="SECONDS")
    parser.add_argument("--poll", type=float, default=30, metavar="SECONDS")
    parser.add_argument("--lock-wait", type=int, default=3600, metavar="SECONDS")
    parser.add_argument("--lock-dir", metavar="DIR")
    parser.add_argument("--repo", metavar="OWNER/NAME")
    parser.add_argument("--method", choices=("squash", "merge", "rebase"))
    parser.add_argument("--allow-red-file", metavar="FILE")
    parser.add_argument("--ci-args", metavar="TEXT")
    parser.add_argument("--shell", default="sh", metavar="PATH")
    common.add_apply_option(parser, "take the lock, merge every entry and mark them done")
    args = parser.parse_args()
    log = flow.EventLog("merge-line", args.log if args.apply else None)
    if not args.apply:
        return dry_run(args, log)
    log.event("started", queue=args.queue)
    lock_id = take_lock(args)
    if lock_id is None:
        log.event("lock-busy", waited_seconds=args.lock_wait)
        return common.NOT_YET
    log.event("lock-taken")
    try:
        run_line(args, log)
    finally:
        release_lock(args, lock_id)
        log.event("lock-released")
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
