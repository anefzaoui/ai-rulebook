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

  The sync step (only with --sync CONFIG): before merging an entry that is still at its pin, it
  checks whether the pull request contains the main branch. If not (behind, or conflicting):
  a. pr-sync merges the main branch into it, in a temporary worktree (append-only files such as a
     changelog keep both sides; any other conflict: the entry is not merged, "sync-refused");
  b. regenerate-after-merge runs the project's generators (their base branch's copy) and the
     regenerated files are committed;
  c. pr-push-fixes pushes the result to the pull request's branch: its own repository, or its fork
     when the fork lets maintainers edit (otherwise "sync-refused"). Never forced;
  d. it waits until GitHub shows the new head, then merge-pinned waits for CI on that new head and
     merges at it. The events name the new head; the done file keeps the queue's line.
  The sync merge holds only the main branch's commits and generated files, so the review of the
  pinned head still covers the pull request's own change. In a dry run, the sync merge is made in
  a temporary worktree and thrown away with it; regenerate-after-merge and pr-push-fixes run their
  dry runs on it (which generators would run, which commits would be pushed where). Nothing is
  pushed.

  Every event is one JSON line on standard output (and in --log FILE, appended):
  {"time": "...", "flow": "merge-line", "event": "merged", "number": 123, "head": "<sha>"}
  Events: started, lock-taken, paused, resumed, merging, merged, not-merged, skipped, idle-exit,
  lock-released, dry-run; with --sync: sync-not-needed, synced, sync-refused, sync-dry-run.
  merge-pinned's own output goes to standard error.

Why
  Two agents were each told "merge the ready pull requests" and both started on the same list: one
  merged onto a base the other's CI had never seen, and the base was red for an hour. Another time a
  merge line stopped at its first refusal and the rest of the queue waited all night. And a line
  that never ends holds its lock forever, so nothing else can merge. Hence: one lock, a data file
  as the queue, go on past a refusal, a pause file instead of killing the process, and an exit when
  there is nothing left to do. Later the line had to merge pull requests that were behind the main
  branch, with generated translation files out of date; syncing each one by hand, in the middle of
  the line, was the step most often forgotten or done on the wrong branch. Hence the sync step.

Usage
  merge-line.py --queue queue.txt --done queue.done --stamps stamps/                 dry run
  merge-line.py --queue queue.txt --done queue.done --stamps stamps/ --apply --log line.log
  merge-line.py ... --apply --idle-exit 1800 --hold line.hold      stay up 30 minutes for new entries
  merge-line.py ... --sync sync.json --apply        sync each pull request with main before merging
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
  --sync FILE           turn the sync step on, with this config (JSON, keep it outside any branch):
      {"base": "origin/main",              what to merge in, REMOTE/BRANCH (fetched each time)
       "keep_both": ["credits.md"],        more append-only patterns for pr-sync (optional)
       "regenerate_config": "regen.json",  regenerate-after-merge's config (optional), or
       "regenerate_config_from_base": "tools/regen.json"   that config as the base branch has it
       "push_url": "origin",               where to push, for every entry (optional; default:
                                           the pull request's own repository or fork on GitHub)
       "head_wait": 120}                   seconds to wait for GitHub to show the new head
      Run the line inside a clean checkout of the repository: the worktrees are made from it.

Reads: the queue, done and stamp files; through merge-pinned, the pull requests and their CI.
Changes (only with --apply): the lock; the done file and the log (appended); through merge-pinned,
merges and stamp comments. With --sync: temporary worktrees and branches (removed), the fetched
remote-tracking branch (also in a dry run), and sync commits pushed to pull requests' branches.
Calls: lock-take, queue-next, lock-release, and the merge-pinned recipe (gh through its pieces);
with --sync: pr-head, pr-sync, regenerate-after-merge, pr-push-fixes and git.
Exit codes: 0 finished (or the dry run passed), 2 bad command line, 3 the lock stayed taken for
--lock-wait seconds (nothing was done), 4 a piece failed. In a dry run, merge-pinned's exit code.
A refusal of one entry does not change the exit code: read the events.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "components"))
from lib import common, flow, worktree  # noqa: E402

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
        merge_head = sync_entry(args, log, number, head, apply=True) if args.sync else head
        if merge_head is None:
            log.event("not-merged", number=number, head=head, reason="the sync step refused it")
        else:
            # After a sync, the new head is merged; the events name it. The done file keeps the
            # queue's own line, so queue-next knows this entry was handled.
            log.event("merging", number=number, head=merge_head)
            code = merge_pinned(args, number, merge_head, apply=True)
            log.event("merged" if code == common.OK else "not-merged", number=number, head=merge_head,
                      exit_code=code)
    with open(args.done, "a", encoding="utf-8") as handle:
        handle.write(f"{number} {head}\n")


# The sync step (--sync CONFIG). Everything below runs only when the config is given.

SYNC_DEFAULTS = {"base": "origin/main", "keep_both": [], "regenerate_config": None,
                 "regenerate_config_from_base": None, "push_url": None, "head_wait": 120}


def load_sync_config(path):
    try:
        with open(path, encoding="utf-8") as handle:
            config = dict(SYNC_DEFAULTS, **json.load(handle))
    except (OSError, ValueError, TypeError) as error:
        raise common.ToolError(f"the sync config {path} could not be read: {error}")
    if "/" not in config["base"]:
        raise common.ToolError(f"the sync config's base must be REMOTE/BRANCH, not '{config['base']}'")
    return config


def repo_options(args):
    return ["--repo", args.repo] if args.repo else []


def git_here(*args, allowed_codes=(0,)):
    """git in the checkout the line runs in (the worktrees are made from it)."""
    return common.run(["git"] + list(args), allowed_codes=allowed_codes)


def contains(older, newer):
    """Whether `older` is in `newer`'s history (git answers with its exit code only)."""
    try:
        git_here("merge-base", "--is-ancestor", older, newer)
        return True
    except common.ToolError:
        return False


def still_at_pin(args, number, head):
    _, out = common.run_piece("pr-head", [str(number)] + repo_options(args))
    record = common.read_records(out.splitlines())[0]
    return record["state"] == "open" and record["head"] == head


def sync_in_tree(args, log, config, number, head, tree, apply):
    """Steps a to c inside the temporary worktree. Returns the head to merge, or None (logged).

    pr-sync always really merges here: the worktree is temporary, so in a dry run the merge is
    thrown away with it, and the next two pieces can show what they would do with a real merge.
    """
    sync_argv = ["--worktree", tree, "--base", config["base"], "--apply"]
    for pattern in config["keep_both"]:
        sync_argv += ["--allow", pattern]
    code, out = common.run_piece("pr-sync", sync_argv)
    synced = common.read_records(out.splitlines())[0]
    if code != common.OK:
        log.event("sync-refused", number=number, head=head, step="pr-sync", reason=synced.get("reason"),
                  conflicts=synced.get("refused"))
        return None
    try:
        generators = regenerate(config, tree, apply)
    except common.ToolError as error:   # a generator that fails stops this entry, not the line
        log.event("sync-refused", number=number, head=head, step="regenerate-after-merge", reason=str(error))
        return None
    if any(record["action"] == "refused" or record["unexpected"] for record in generators):
        log.event("sync-refused", number=number, head=head, step="regenerate-after-merge", generators=generators)
        return None
    pushed = push_fixes(args, config, number, tree, apply)
    if pushed["action"] == "refused":
        log.event("sync-refused", number=number, head=head, step="pr-push-fixes", reason=pushed["reason"])
        return None
    if not apply:
        log.event("sync-dry-run", number=number, head=head, behind=synced["behind"], keep_both=synced["keep_both"],
                  generators=[(record["name"], record["action"]) for record in generators],
                  would_push=[commit["subject"] for commit in pushed["commits"]],
                  push_to=f"{pushed['head_repo']}:{pushed['branch']}",
                  note="merged in a temporary worktree and thrown away; nothing was pushed")
        return head
    return pushed["new_head"]


def regenerate(config, tree, apply):
    """regenerate-after-merge on the merged tree (its records), and with --apply a commit of what it
    staged. No generator config: nothing to do."""
    if not (config["regenerate_config"] or config["regenerate_config_from_base"]):
        return []
    source = (["--config", config["regenerate_config"]] if config["regenerate_config"]
              else ["--config-from-base", config["regenerate_config_from_base"]])
    _, out = common.run_piece("regenerate-after-merge", ["--worktree", tree, "--base", config["base"]] + source
                              + (["--apply"] if apply else []))
    records = common.read_records(out.splitlines())
    if apply and common.run(["git", "-C", tree, "diff", "--cached", "--name-only"]).strip():
        common.run(["git", "-C", tree, "commit", "--quiet", "-m",
                    "Regenerate generated files after merging the main branch"])
    return records


def push_fixes(args, config, number, tree, apply):
    """pr-push-fixes' record. A push git rejects (the branch moved meanwhile) is a refusal here, not
    the end of the line."""
    argv = [str(number), "--worktree", tree] + repo_options(args)
    if config["push_url"]:
        argv += ["--push-url", config["push_url"]]
    try:
        _, out = common.run_piece("pr-push-fixes", argv + (["--apply"] if apply else []))
    except common.ToolError as error:
        return {"action": "refused", "reason": str(error)}
    return common.read_records(out.splitlines())[0]


def sync_entry(args, log, number, head, apply):
    """The sync step for one entry. Returns the head to merge (the pin, or the new head), or None."""
    config = load_sync_config(args.sync)
    if not still_at_pin(args, number, head):
        return head   # merge-pinned refuses it and says why; nothing to sync
    remote, branch = config["base"].split("/", 1)
    git_here("fetch", "--quiet", remote, branch)
    git_here("fetch", "--quiet", remote, f"refs/pull/{number}/head")
    base_sha = git_here("rev-parse", "--verify", config["base"] + "^{commit}").strip()
    if contains(base_sha, head):
        log.event("sync-not-needed", number=number, head=head, base_sha=base_sha)
        return head
    with worktree.temporary_worktree(head, branch=f"merge-line-sync-{number}", prefix="merge-line-sync-") as tree:
        new_head = sync_in_tree(args, log, config, number, head, tree, apply)
    if new_head is None or not apply:
        return new_head
    if not flow.wait_for_pull_head(number, new_head, repo_options(args), config["head_wait"]):
        log.event("sync-refused", number=number, head=head, step="wait",
                  reason=f"GitHub did not show {new_head[:12]} as the head within {config['head_wait']} s")
        return None
    log.event("synced", number=number, head=head, new_head=new_head, base_sha=base_sha)
    return new_head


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
    if args.sync and sync_entry(args, log, number, head, apply=False) is None:
        return common.NO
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
    parser.add_argument("--sync", metavar="FILE")
    common.add_apply_option(parser, "take the lock, merge every entry and mark them done")
    args = parser.parse_args()
    if args.sync:
        load_sync_config(args.sync)   # a bad config stops the line before it takes anything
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
