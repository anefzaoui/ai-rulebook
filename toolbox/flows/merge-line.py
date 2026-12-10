#!/usr/bin/env python3
"""merge-line: a merge queue that runs for hours. It merges reviewed pull requests one at a time,
each through the merge-pinned recipe, from a queue file you can append to while it runs. A hold
file ends it after the merge in progress; it exits when it has been idle long enough. A dry run
unless you add --apply.

What it does
  With --apply:
  1. Takes the machine-wide "merge-line" lock (lock-take, waiting up to --lock-wait seconds), so
     two merge lines, or a line and a merge train, never merge at once.
  2. Over and over:
     - if the hold file exists, takes no new entry and exits at once, giving the lock back (event
       "held-exit"): the hold is checked between entries, so none is in progress then. Start the
       line again once the hold is gone;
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
  Events: started, lock-taken, held-exit, merging, merged, not-merged, skipped, idle-exit,
  lock-released, dry-run; with --sync: sync-not-needed, synced, sync-refused, sync-dry-run.
  merge-pinned's own output goes to standard error.

Why
  Two agents were each told "merge the ready pull requests" and both started on the same list: one
  merged onto a base the other's CI had never seen, and the base was red for an hour. Another time a
  merge line stopped at its first refusal and the rest of the queue waited all night. And a line
  that never ends holds its lock forever, so nothing else can merge. Hence: one lock, a data file
  as the queue, go on past a refusal, a hold file instead of killing the process, and an exit when
  there is nothing left to do. A held line once waited for its hold to go with the lock still taken,
  so the merge train that had held it waited half an hour for that lock: a held line now exits at
  once. Later the line had to merge pull requests that were behind the main branch, with generated
  translation files out of date; syncing each one by hand, in the middle of the line, was the step
  most often forgotten or done on the wrong branch. Hence the sync step.

Usage
  merge-line.py --queue queue.txt --done queue.done --stamps stamps/                 dry run
  merge-line.py --queue queue.txt --done queue.done --stamps stamps/ --apply --log line.log
  merge-line.py ... --apply --idle-exit 1800 --hold line.hold      stay up 30 minutes for new entries
  merge-line.py ... --sync sync.json --apply        sync each pull request with main before merging
  touch line.hold     end the line after the merge in progress (lock freed); delete it, start again
  merge-line.py --config line.json plan            the config mode's dry run (see below)
  merge-line.py --config line.json run --apply
  merge-line.py --config line.json add 123 --top

Options
  --queue FILE          "NUMBER FULL_SHA" per line, in merge order (# comments allowed). Append freely.
  --done FILE           the entries handled so far; the flow appends to it. Delete a line to retry it.
  --stamps DIR          DIR/NUMBER.md, the "Verified: / Not verified:" stamp of each pull request.
                        An entry with no stamp is skipped (and marked done).
  --hold FILE           the hold file (default: none, never held): while it exists the line takes no
                        new entry and exits, freeing the lock.
  --log FILE            also append every event to this file.
  --idle-exit SECONDS   exit after this long with nothing to do (default 0: as soon as the queue is
                        finished). A held line does not wait for it: it exits at once and frees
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

The config mode: merge-line.py --config LINE.json COMMAND
  A whole project's line from one config file (JSON, kept outside any branch), with commands:
    plan                 the dry run: for each queued pull request, what the line would do now:
                         stack wait, sync needed and why, how each conflict would be resolved
                         (resolver, generated, append-only, or CODE CONFLICT), the hooks, the
                         merged-tree check, CI at its head, the merge. Changes nothing but fetches.
    run --apply          the line: takes the lock; reads the queue top-down at every step; per
                         pull request: refused when closed or without a stamp; waits while it is
                         stacked on an open one (the next entry goes first); merges main in (pr-sync
                         with the config's resolvers, take-theirs and keep-both files; any other
                         conflict: "CODE CONFLICT, left for a human", the line goes on); runs the
                         sync hooks; commits; runs the merged-tree check (red: nothing is pushed,
                         "RED" with the first error's file:line); pushes (pr-push-fixes);
                         merge-pinned (CI green on that commit, merge at it, stamp), which with
                         approve_runs approves that head's waiting runs at every look of its CI
                         wait (they only appear after the push); main moved under it: another
                         round (up to "rounds"). A CI wait that runs out of time (ci_wait_minutes)
                         is looked at once more (merge-pinned again, same head) before "not
                         merged: CI wait timed out after N min; still running: <jobs>".
                         An entry leaves the queue when handled. A stacked one, once the one below
                         is merged, is synced the way stacked-merge does (lib/stack.py).
    rehearse N           the sync, hooks and check for real in this checkout, the result kept on a
                         local branch merge-line-try-N; nothing pushed or merged.
    list, add N [SHA] [--top | --after M] [--urgent], remove N, top N, move N POSITION, pin N SHA
                         read or edit the queue (atomically; the running line sees it next step).
                         pin N SHA: the stamp was renewed for that head (after "RE-CHECK NEEDED").
    status               the lock, held ("paused") or stopping, the entry in progress, the queue, the log's tail.
    pause, resume, stop  the hold file (the line exits after the entry in progress, "held-exit", and
                         a line started while it exists exits at once; resume removes it, then start
                         the line again) and the stop file (exit after it, "stopped").
  The config (every key but queue and stamps optional):
    {"repo": "owner/name", "base": "origin/main", "queue": "queue.txt",
     "stamps": "stamps/{number}.md", "log": "line.log", "hold": "line.hold", "stop": "line.stop",
     "state": "line.state.json", "idle_exit": 1800, "poll": 60, "method": "squash",
     "approve_runs": false, "rounds": 3, "ci_args": null, "allow_red_file": null,
     "ci_wait_minutes": 120,                   the CI wait's limit per try (default: ci-wait's 90)
     "after_merge": [["sh", "/path/after.sh", "{number}"]],
     "sync": {"when": "behind" | "needed",      behind: sync whenever main is not in it; needed:
                                               only on a conflict or a "sync_if" rule
              "sync_if": [{"base_changed": ["po/*.tsv"], "pr_changed": [...], "why": "..."}],
              "sync_in": "worktree" | "checkout",   checkout: in the clean checkout the line runs
                                               in (its warm build cache), restored afterwards
              "keep_both": [...], "migration_markers": [...], "take_theirs": [...],
              "resolvers": [...],              as pr-sync's --config
              "hooks": [{"name", "command": [...], "stage": [...], "if_exists": "path"},
                        {"name", "from_base": [paths], "inputs": [...], "commands": [[...]],
                         "outputs": [...], "if_exists": "path"}],
              "commit_message": "...", "push_url": null, "head_wait": 120,
              "check": {"command": [...], "check_files": [...], "env": {...}, "tail": 15}}}
    Four optional checks around each merge (all off by default):
     "carry_over": {"on": true, "ignore": ["locales/**", "CHANGELOG.md"], "stamp_head": REGEX}
        the stamp was verified at one head (the queue line's pin, or a "Head: <sha>" line in the
        stamp); the pull request is at another now (someone synced it), or the line's own sync made
        a new one. The carry-over component compares its own change before and after (ignoring the
        listed generated or append-only files): the same -> "CARRIED OVER", a line is added to the
        stamp and the new head is merged (pinned to that exact SHA); any difference -> "RE-CHECK
        NEEDED": it is not merged (left queued; `pin N SHA` once the stamp is renewed). Stacked
        syncs (the one below merged) are the stacked merge's own and are not compared.
        A head that moves while the line waits on CI (a bot pushed during the sync; the newer head
        cancelled the older runs) is "superseded", never "FAIL": the queue is read again at once and
        this same check decides. Without carry-over (or a verified head, or for a stacked one):
        "RE-CHECK NEEDED" and the entry leaves the queue; the new head is never merged unchecked.
     "main_red": {"wait": true, "exclude_workflows": ["Nightly probe"], "infra_waits": false}
        before each pass, main's own CI (ci-first-red, the named workflows left out). Red from a
        real failure (flow.triage_run: not every failed job infrastructure): "main RED, waiting",
        no sync and no merge until it is green again ("main green again"). Branches never fix main.
     "urgent": {"label": "urgent", "relax": ["order", "main_red", "merged_tree_check", "carry_over"]}
        an entry marked "urgent" in the queue (`add N --urgent`) or carrying the label: each check
        named in "relax" is skipped for it ("order": taken first; "main_red": goes while main is
        red, for the fix itself). Every use is logged ("URGENT"), for the daily numbers.
     "risk_config": "risk.json"
        the risk-tier component's config: each taken entry's tier and reasons are logged ("risk").
    A "command" hook runs in the tree after main is merged in, before the commit ({tree},
    {number}, {owner}, {branch}, {base}, {python} are filled in). A "from_base" hook runs the base
    branch's copy of a tool in a temporary folder holding only that tool and the tree's "inputs",
    then copies its "outputs" back and stages them: a pull request's own copy never runs.
  The log file gets one "HH:MM sentence" per event, with fixed words a monitor can grep: start,
  exit, MERGED, FAIL, CONFLICT, stopped, refused, RED, not merged, idle, CARRIED OVER, RE-CHECK
  NEEDED, main RED, URGENT, CI wait timed out, superseded; LOG.jsonl keeps the JSON.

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
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "components"))
from lib import appendonly, common, errorlines, flow, linequeue, stack, worktree  # noqa: E402

LOCK_NAME = "merge-line"
HELD_EXIT_NOTE = "the hold file exists: the line exits and frees its lock; start it again once the hold is gone"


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
    """The loop: one entry at a time, until held or idle for --idle-exit seconds."""
    idle_since = None
    while True:
        if flow.is_held(args.hold):
            # Between entries, so none is in progress: exit now and give the lock back (the caller's
            # finally). Waiting for the hold to go kept the lock that a merge train was waiting for.
            log.event("held-exit", hold=args.hold, note=HELD_EXIT_NOTE)
            return
        entry = next_entry(args)
        if entry is None:
            idle_since = flow.clock() if idle_since is None else idle_since
            idle = flow.clock() - idle_since
            if idle >= args.idle_exit:
                log.event("idle-exit", idle_seconds=round(idle))
                return
            flow.sleep(min(args.poll, args.idle_exit - idle))
            continue
        idle_since = None
        handle_entry(args, log, *entry)


def dry_run(args, log):
    """merge-pinned's dry run on the first entry only; nothing taken, nothing written."""
    if flow.is_held(args.hold):
        log.event("dry-run", held=True, note="the hold file exists: the line would exit at once (held-exit)")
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


# The config mode (--config FILE COMMAND): a whole merge line from one per-project config, with
# commands to drive it. Everything project-specific (paths, hooks, the check) lives in the config.

COMMANDS = ("run", "plan", "rehearse", "list", "add", "remove", "top", "move", "pin", "status", "pause", "resume",
            "stop")

LINE_DEFAULTS = {"repo": None, "base": "origin/main", "queue": None, "stamps": None, "log": None, "hold": None,
                 "stop": None, "state": None, "lock_dir": None, "lock_wait": 3600, "idle_exit": 1800, "poll": 60,
                 "method": "squash", "ci_args": None, "allow_red_file": None, "approve_runs": False,
                 "ci_wait_minutes": None, "rounds": 3, "after_merge": [], "shell": "sh", "sync": {}, "carry_over": {}, "main_red": {},
                 "urgent": {}, "risk_config": None}
# Carry-over: a stamp verified at one head carries over to a synced head with the same own change.
# "stamp_head" finds the verified head in a stamp when the queue line pins none.
CARRY_DEFAULTS = {"on": False, "ignore": [],
                  "stamp_head": r"(?im)^(?:head|verified at|reviewed head)\b[^:\n]*:\s*`?([0-9a-f]{40})"}
# Main red: before any sync or merge, main's own CI (ci-first-red); red from a real failure waits.
MAIN_RED_DEFAULTS = {"wait": False, "exclude_workflows": [], "infra_waits": False, "limit": 50}
# The urgent lane: a queue line's "urgent" word or a label; "relax" names the checks it may skip.
URGENT_DEFAULTS = {"label": None, "relax": []}
URGENT_RELAXABLE = ("order", "main_red", "merged_tree_check", "carry_over")
LINE_SYNC_DEFAULTS = {"when": "behind", "sync_if": [], "sync_in": "worktree", "keep_both": [],
                      "migration_markers": [], "take_theirs": [], "resolvers": [], "hooks": [],
                      "commit_message": None, "push_url": None, "head_wait": 120, "check": None}


def load_line_config(path):
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as error:
        raise common.ToolError(f"the config {path} could not be read: {error}")
    config = dict(LINE_DEFAULTS, **{key: value for key, value in raw.items() if not key.startswith("_")})
    config["sync"] = dict(LINE_SYNC_DEFAULTS, **(raw.get("sync") or {}))
    config["carry_over"] = dict(CARRY_DEFAULTS, **(raw.get("carry_over") or {}))
    config["main_red"] = dict(MAIN_RED_DEFAULTS, **(raw.get("main_red") or {}))
    config["urgent"] = dict(URGENT_DEFAULTS, **(raw.get("urgent") or {}))
    unknown = [name for name in config["urgent"]["relax"] if name not in URGENT_RELAXABLE]
    if unknown:
        raise common.ToolError(f"urgent.relax: unknown check(s) {', '.join(unknown)}; "
                               f"one of {', '.join(URGENT_RELAXABLE)}")
    config["path"] = os.path.abspath(path)
    for key in ("queue", "stamps"):
        if not config[key]:
            raise common.ToolError(f"the config {path} needs \"{key}\"")
    if "/" not in config["base"]:
        raise common.ToolError(f"the config's base must be REMOTE/BRANCH, not '{config['base']}'")
    if config["sync"]["sync_in"] not in ("worktree", "checkout"):
        raise common.ToolError("sync.sync_in is \"worktree\" or \"checkout\"")
    if config["ci_wait_minutes"] is not None:
        if not isinstance(config["ci_wait_minutes"], (int, float)) or config["ci_wait_minutes"] <= 0:
            raise common.ToolError("ci_wait_minutes is a number of minutes above 0")
        if "--timeout" in (config["ci_args"] or ""):
            raise common.ToolError("give the CI wait's limit once: ci_wait_minutes or --timeout in ci_args")
    return config


def cfg_repo(config):
    return ["--repo", config["repo"]] if config["repo"] else []


def cfg_stamp(config, number):
    template = config["stamps"]
    return template.format(number=number) if "{number}" in template else os.path.join(template, f"{number}.md")


def pull_record(config, number):
    _, out = common.run_piece("pr-head", [str(number)] + cfg_repo(config))
    return common.read_records(out.splitlines())[0]


def branch_owner_lookup(config, records):
    """branch name -> open pull request number. `records` is this pass's {number: pr-head record}
    cache of the queue (looked up as needed, so a pull request queued below the one built on it is
    still found), then GitHub's list of pull requests with that branch."""

    def lookup(branch):
        for number in [n for n, _ in linequeue.entries(config["queue"])] + list(records):
            record = records.get(number) or records.setdefault(number, pull_record(config, number))
            if record["branch"] == branch and record["state"] == "open":
                return number
        if not config["repo"]:
            return None
        owner = config["repo"].split("/")[0]
        found = common.gh_api(f"repos/{config['repo']}/pulls?state=open&head={owner}:{branch}")
        return found[0]["number"] if found else None
    return lookup


def fetch_for(config, numbers):
    remote, branch = config["base"].split("/", 1)
    git_here("fetch", "--quiet", remote, branch)
    for number in numbers:
        git_here("fetch", "--quiet", remote, f"+refs/pull/{number}/head:refs/remotes/{remote}/pr/{number}")
    return git_here("rev-parse", "--verify", config["base"] + "^{commit}").strip()


def changed_between(older, newer, patterns):
    if not patterns:
        return False
    names = git_here("diff", "--name-only", older, newer).split()
    return any(appendonly.matches(name, patterns) for name in names)


def sync_reasons(config, head, base_sha, conflicts):
    """Why this pull request needs main merged in before its merge (empty: it does not)."""
    if contains(base_sha, head):
        return []
    reasons = []
    if conflicts:
        reasons.append("it conflicts with main")
    if config["sync"]["when"] == "behind":
        reasons.append("it is behind main")
    fork = git_here("merge-base", head, base_sha).strip()
    for rule in config["sync"]["sync_if"]:
        main_moved = changed_between(fork, base_sha, rule.get("base_changed"))
        pr_touched = not rule.get("pr_changed") or changed_between(fork, head, rule.get("pr_changed"))
        if main_moved and pr_touched:
            reasons.append(rule.get("why") or f"main changed {', '.join(rule['base_changed'])}")
    return reasons


def exists_at(commit, path):
    return contains_object(f"{commit}:{path}")


def contains_object(spec):
    try:
        git_here("cat-file", "-e", spec)
        return True
    except common.ToolError:
        return False


def hooks_that_run(config, base_sha):
    return [hook.get("name", "hook") for hook in config["sync"]["hooks"]
            if not hook.get("if_exists") or exists_at(base_sha, hook["if_exists"])]


def first_error(output):
    """(location, text) of the first error in a check's output (lib/errorlines.py), for one line."""
    found = errorlines.first_location(errorlines.error_lines(output, errorlines.compile_patterns(), 20))
    if found:
        return found
    lines = [line for line in output.splitlines() if line.strip()]
    return None, (lines[-1] if lines else "no output")


# Building the merged tree: main merged into the pull request, the hooks, the commit, the check.

def fill(part, values):
    return sys.executable if part == "{python}" else part.format(**values) if "{" in part else part


def run_hook(hook, tree, values, base_sha):
    """One sync hook in the tree. A "command" hook runs there; a "from_base" hook runs the base
    branch's copy of a tool in a temporary folder that holds only that tool and the tree's "inputs"
    (data), then copies its "outputs" back: the pull request's own copy of the tool never runs."""
    if hook.get("if_exists") and not os.path.exists(os.path.join(tree, hook["if_exists"])):
        return "skipped"
    commands = hook.get("commands") or [hook["command"]]
    if not hook.get("from_base"):
        for command in commands:
            code, output = worktree.run_command([fill(part, values) for part in command], tree)
            if code != 0:
                raise common.ToolError(f"hook {hook.get('name')} failed: {(output.strip().splitlines() or ['?'])[-1]}")
        if hook.get("stage"):
            common.run(["git", "-C", tree, "add", "-A", "--"] + hook["stage"])
        return "ran"
    scratch = tempfile.mkdtemp(prefix="merge-line-hook-")
    try:
        for name in common.run(["git", "-C", tree, "ls-tree", "-r", "--name-only", base_sha, "--"]
                               + hook["from_base"]).splitlines():
            target = os.path.join(scratch, name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            blob = subprocess.run(["git", "-C", tree, "show", f"{base_sha}:{name}"], capture_output=True, check=True)
            with open(target, "wb") as handle:
                handle.write(blob.stdout)
        for name in hook.get("inputs", []):
            source = os.path.join(tree, name)
            if os.path.isdir(source):
                shutil.copytree(source, os.path.join(scratch, name), dirs_exist_ok=True)
            elif os.path.isfile(source):
                os.makedirs(os.path.dirname(os.path.join(scratch, name)) or scratch, exist_ok=True)
                shutil.copy2(source, os.path.join(scratch, name))
        for command in commands:
            code, output = worktree.run_command([fill(part, values) for part in command], scratch)
            if code != 0:
                raise common.ToolError(f"hook {hook.get('name')} failed: {(output.strip().splitlines() or ['?'])[-1]}")
        for name in hook.get("outputs", []):
            produced, target = os.path.join(scratch, name), os.path.join(tree, name)
            if os.path.isdir(produced):
                shutil.rmtree(target, ignore_errors=True)
                shutil.copytree(produced, target)
            elif os.path.isfile(produced):
                shutil.copy2(produced, target)
        if hook.get("outputs"):
            common.run(["git", "-C", tree, "add", "-A", "--"] + hook["outputs"])
        return "ran"
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def build_merged_tree(config, log, pull, tree, base_sha, below_pin=None, below_number=None):
    """In `tree` (on a branch at the pull request's head): main merged in, conflicts resolved,
    hooks run, committed. Returns ("ok", new head), or ("conflict" | "refused", detail)."""
    number, head = pull["number"], pull["head"]
    if below_pin:
        # Stacked: the one below is merged; the same merge stacked-merge computes (lib/stack.py).
        base = stack.stacked_merge_base(base_sha, head, below_number, below_pin)
        tree_id, conflicts = stack.own_change_onto(base_sha, head, below_pin, merge_base=base)
        if tree_id is None:
            return "conflict", conflicts
        commit = stack.sync_commit(tree_id, head, base_sha, pull["branch"], below_number)
        common.run(["git", "-C", tree, "reset", "--quiet", "--hard", commit])
        return "ok", commit
    sync_argv = ["--worktree", tree, "--base", base_sha, "--config", config["path"], "--no-commit", "--apply"]
    for marker in config["sync"]["migration_markers"]:
        sync_argv += ["--migration-marker", marker]
    code, out = common.run_piece("pr-sync", sync_argv)
    synced = common.read_records(out.splitlines())[0]
    if synced["action"] == "refused":
        if synced.get("refused"):
            return "conflict", synced["refused"]
        return "refused", synced.get("reason")
    if synced["action"] == "up-to-date":
        return "ok", head
    values = {"tree": tree, "number": number, "owner": (pull.get("head_repo") or "/").split("/")[0],
              "branch": pull["branch"], "base": base_sha}
    try:
        for hook in config["sync"]["hooks"]:
            log.event("hook", number=number, hook=hook.get("name"), result=run_hook(hook, tree, values, base_sha))
    except (common.ToolError, OSError, subprocess.CalledProcessError) as error:
        common.run(["git", "-C", tree, "merge", "--abort"], allowed_codes=(0, 128))
        return "refused", str(error)
    message = config["sync"]["commit_message"] or f"Merge {config['base']} ({base_sha[:12]}) into {pull['branch']}"
    common.run(["git", "-C", tree, "commit", "--quiet", "--no-verify", "-m", message])
    return "ok", common.run(["git", "-C", tree, "rev-parse", "HEAD"]).strip()


def merged_tree_check(config, tree, new_head, base_sha):
    """The configured check in the merged tree. Returns (passed, location, error text, tail)."""
    check = config["sync"]["check"]
    result = worktree.run_check_in_folder(tree, new_head, base_sha, list(check["command"]),
                                          list(check.get("check_files") or []), check.get("env"))
    if result["passed"]:
        return True, None, None, []
    location, text = first_error(result["output"])
    return False, location or "?", text, result["output"].splitlines()[-int(check.get("tail", 15)):]


class SyncTree:
    """Where the merged tree is built: a temporary worktree, or the checkout itself (its warm build
    cache), on a local branch merge-line-sync-N at the pull request's head. The checkout's own
    branch (or commit) is checked out again afterwards and the sync branch deleted."""

    def __init__(self, config, number, head, keep_branch=None):
        self.config, self.number, self.head = config, number, head
        self.branch = f"merge-line-sync-{number}"

    def __enter__(self):
        if self.config["sync"]["sync_in"] == "worktree":
            self.context = worktree.temporary_worktree(self.head, branch=self.branch, prefix="merge-line-sync-")
            return self.context.__enter__()
        self.context = None
        self.tree = git_here("rev-parse", "--show-toplevel").strip()
        if git_here("status", "--porcelain", "--untracked-files=no").strip():
            raise common.ToolError(f"the checkout {self.tree} has uncommitted changes: the line syncs in it")
        self.previous = (git_here("symbolic-ref", "-q", "--short", "HEAD", allowed_codes=(0, 1)).strip()
                         or git_here("rev-parse", "HEAD").strip())
        git_here("checkout", "--quiet", "-B", self.branch, self.head)
        return self.tree

    def __exit__(self, *exc):
        if self.context is not None:
            return self.context.__exit__(*exc)
        git_here("merge", "--abort", allowed_codes=(0, 128))
        git_here("checkout", "--quiet", "--force", self.previous)
        git_here("branch", "-D", self.branch, allowed_codes=(0, 1))
        return False


def prepare(config, log, pull, base_sha, below_pin, apply, keep_branch=None, below_number=None):
    """Merge main in, run the hooks and the check; with `apply`, push the result. Returns the head
    to merge (the pin when nothing had to change), or None (the event says why)."""
    number, head = pull["number"], pull["head"]
    with SyncTree(config, number, head) as tree:
        state, detail = build_merged_tree(config, log, pull, tree, base_sha, below_pin, below_number)
        if state == "conflict":
            log.event("conflict", number=number, head=head, files=", ".join(detail))
            return None
        if state == "refused":
            log.event("refused", number=number, head=head, reason=f"sync: {detail}")
            return None
        new_head = detail
        if config["sync"]["check"]:
            passed, location, error, tail = merged_tree_check(config, tree, new_head, base_sha)
            if not passed:
                log.event("red", number=number, head=head, merged_tree=new_head, location=location, error=error,
                          tail=tail)
                return None
            log.event("check-green", number=number, merged_tree=new_head)
        carried = None
        if config["carry_over"]["on"] and new_head != head and below_pin is None and (apply or keep_branch):
            # The line's own sync, when it is pushed (or rehearsed): the pull request's own change must
            # come out of it unchanged (ignored generated and append-only files aside), or it goes back
            # for a new check. A merged tree built only for the check is never pushed: not compared.
            carried = carry_over_check(config, head, new_head, base_sha)
            if not carried["same"]:
                log.event("recheck-needed", number=number, old=head, new=new_head, reason=carried["reason"])
                return None
        if keep_branch:
            git_here("branch", "--force", keep_branch, new_head)   # kept for a look; nothing is pushed
            log.event("rehearsed", number=number, head=head, merged_tree=new_head, branch=keep_branch,
                      diff=common.run(["git", "-C", tree, "diff", "--stat", head, new_head]).splitlines()[-1:])
            return new_head
        if not apply or new_head == head:
            return new_head
        argv = [str(number), "--worktree", tree, "--apply"] + cfg_repo(config)
        if config["sync"]["push_url"]:
            argv += ["--push-url", config["sync"]["push_url"]]
        try:
            code, out = common.run_piece("pr-push-fixes", argv)
            pushed = common.read_records(out.splitlines())[0]
        except common.ToolError as error:
            pushed = {"action": "refused", "reason": str(error)}
        if pushed["action"] != "pushed":
            log.event("refused", number=number, head=head, reason=f"push: {pushed.get('reason')}")
            return None
    if not flow.wait_for_pull_head(number, new_head, cfg_repo(config), config["sync"]["head_wait"]):
        log.event("not-merged", number=number, head=head, reason=f"GitHub did not show {new_head[:12]} in time")
        return None
    log.event("synced", number=number, head=head, new_head=new_head, base_sha=base_sha)
    if carried is not None:
        log.event("carried-over", number=number, old=head, new=new_head, reason=carried["reason"])
        note_carry_over(config, number, head, new_head, carried["reason"])
    return new_head


# Carry-over, main red, the urgent lane and the risk tier: the line's checks around each merge.

def verified_head(config, number, queued_sha):
    """The head the stamp was verified at: the queue line's pin, else a "Head: <sha>" line of the stamp."""
    if queued_sha:
        return queued_sha
    try:
        with open(cfg_stamp(config, number), encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return None
    match = re.search(config["carry_over"]["stamp_head"], text)
    return match.group(1) if match else None


def carry_over_check(config, old, new, base_sha):
    """The carry-over component's record for OLD -> NEW (fetching OLD when this checkout lacks it)."""
    if not contains_object(old + "^{commit}"):
        git_here("fetch", "--quiet", config["base"].split("/", 1)[0], old, allowed_codes=(0, 1, 128))
    argv = [old, new, "--base", base_sha]
    for pattern in config["carry_over"]["ignore"]:
        argv += ["--ignore", pattern]
    try:
        _, out = common.run_piece("carry-over", argv)
        return common.read_records(out.splitlines())[0]
    except (common.ToolError, IndexError) as error:
        return {"same": False, "verdict": "re-check needed", "reason": f"could not compare: {error}"}


def note_carry_over(config, number, old, new, reason):
    """Add one line to the stamp saying the verification was carried over (once per new head)."""
    path = cfg_stamp(config, number)
    line_text = (f"Carried over: verified at {old[:12]}; {new[:12]} holds the same own change after a sync "
                 f"with main ({reason}).")
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    if line_text not in text:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(("" if text.endswith("\n") or not text else "\n") + line_text + "\n")


def main_red_state(config, log, memo):
    """The main branch's red workflows that hold the line (red from a real failure), or []. Logs
    "main-red" / "main-green" / "main-red-infra" only when the state changes."""
    settings = config["main_red"]
    if not settings["wait"]:
        return []
    argv = ["--branch", config["base"].split("/", 1)[1], "--limit", str(settings["limit"])] + cfg_repo(config)
    for name in settings["exclude_workflows"]:
        argv += ["--exclude-workflow", name]
    try:
        _, out = common.run_piece("ci-first-red", argv)
    except common.ToolError as error:
        log.event("not-merged", number=0, reason=f"main's CI could not be read: {error}")
        return [{"workflow": "unknown"}]   # unknown is not green: wait
    real, infra = [], []
    for record in [r for r in common.read_records(out.splitlines()) if r.get("state") == "red"]:
        if settings["infra_waits"]:
            real.append(record)
            continue
        run_id = record["latest"]["id"]
        if run_id not in memo.setdefault("triage", {}):
            memo["triage"][run_id] = flow.triage_run(run_id, cfg_repo(config))
        jobs = memo["triage"][run_id]
        (infra if jobs and all(job["infra"] for job in jobs) else real).append(record)
    key = tuple(sorted((r["workflow"], (r.get("latest") or {}).get("id")) for r in real))
    if real and memo.get("red") != key:
        first = real[0].get("first_red") or {}
        pull = real[0].get("pull_request") or {}
        log.event("main-red", workflows=", ".join(r["workflow"] for r in real), first_red_sha=first.get("sha"),
                  after_pull_request=pull.get("number"))
    elif not real and memo.get("red"):
        log.event("main-green")
    infra_key = tuple(sorted(r["workflow"] for r in infra))
    if infra and memo.get("infra") != infra_key:
        log.event("main-red-infra", workflows=", ".join(infra_key))
    memo["red"], memo["infra"] = (key or None), (infra_key or None)
    return real


def urgent_numbers(config, entries, records):
    """The queued numbers in the urgent lane: marked "urgent" in the queue, or carrying the label."""
    numbers = linequeue.urgent(config["queue"])
    label = config["urgent"]["label"]
    if label:
        for number, _ in entries:
            record = records.get(number) or records.setdefault(number, pull_record(config, number))
            if label in (record.get("labels") or []):
                numbers.add(number)
    return numbers


def risk_tier(config, number):
    """The risk-tier component's record for one pull request, or None (no risk config, or it failed)."""
    if not config["risk_config"]:
        return None
    try:
        _, out = common.run_piece("risk-tier", [str(number), "--config", config["risk_config"]] + cfg_repo(config))
        return (common.read_records(out.splitlines()) or [None])[0]
    except common.ToolError as error:
        return {"tier": "unknown", "reasons": [str(error)]}


def stack_state(config, pull, records):
    """(below number, below record) when the pull request is stacked on another, else (None, None)."""
    below_number = stack.below(pull, config["base"].split("/", 1)[1], branch_owner_lookup(config, records))
    if below_number is None:
        return None, None
    return below_number, pull_record(config, below_number)


def ci_record(config, sha, extra=()):
    """ci-verdict's record for one commit (ci-runs-for-commit | ci-verdict), {} when it says nothing."""
    _, runs = common.run_piece("ci-runs-for-commit", [sha] + cfg_repo(config))
    _, verdict = common.run_piece("ci-verdict", cfg_repo(config) + list(extra), stdin_text=runs)
    return (common.read_records(verdict.splitlines()) or [{}])[0]


def ci_verdict(config, sha):
    """green, red, pending or none: the CI verdict on one commit."""
    return ci_record(config, sha).get("verdict")


def merge_pinned_settings(config):
    """merge-pinned's settings from the line's config: the CI wait's limit and approval included."""
    ci_args = config["ci_args"]
    if config["ci_wait_minutes"] is not None:
        ci_args = f"{ci_args or ''} --timeout {int(config['ci_wait_minutes'] * 60)}".strip()
    return {"REPO": config["repo"], "METHOD": config["method"], "ALLOW_RED": config["allow_red_file"],
            "CI_ARGS": ci_args, "APPROVE": "1" if config["approve_runs"] else None}


def run_merge_pinned(config, log, number, head):
    """merge-pinned --apply on one head. A CI wait that ran out of time (exit 3) while the pull
    request stays open at that head and CI is not red is looked at once more: merge-pinned again,
    same head (a slow job may have finished). Returns (exit code, why it timed out or None)."""
    argv = ["--apply", number, head, cfg_stamp(config, number)]
    started = flow.clock()
    code = flow.recipe("merge-pinned", argv, merge_pinned_settings(config), shell=config["shell"])
    if code != common.NOT_YET:
        return code, None
    pull = pull_record(config, number)
    if pull["state"] != "open" or pull["head"] != head or ci_verdict(config, head) == "red":
        return code, None
    log.event("ci-wait-again", number=number, head=head, minutes=round((flow.clock() - started) / 60))
    code = flow.recipe("merge-pinned", argv, merge_pinned_settings(config), shell=config["shell"])
    if code != common.NOT_YET:
        return code, None
    running = ci_record(config, head, ["--running-jobs"])
    jobs = running.get("running") or running.get("waiting") or []
    return code, (f"CI wait timed out after {round((flow.clock() - started) / 60)} min; still running: "
                  + (", ".join(jobs) or "nothing now (CI is " + str(running.get("verdict")) + ")"))


def merge_one(config, log, pull, below_pin, base_sha, below_number=None):
    """Sync if needed, check, approve, wait for CI, merge at the head, stamp. True when merged;
    "superseded" when the pull request's head moved away from the commit the line was merging."""
    number = pull["number"]
    for round_number in range(1, int(config["rounds"]) + 1):
        _, conflicts = stack.merge_tree(pull["head"], base_sha)
        reasons = ["stacked: the one below is merged"] if below_pin else sync_reasons(config, pull["head"], base_sha, conflicts)
        head = pull["head"]
        main_branch = config["base"].split("/", 1)[1]
        if below_pin and pull["base"] != main_branch:
            # Point it at main first (stacked-merge's step c): the branch below is merged.
            common.run_piece("pr-retarget", [str(number), "--base", main_branch, "--from", pull["base"], "--apply"]
                             + cfg_repo(config))
        if reasons or config["sync"]["check"]:
            head = prepare(config, log, pull, base_sha, below_pin, apply=bool(reasons), below_number=below_number)
            if head is None:
                return False
            if not reasons:
                head = pull["head"]   # checked only: nothing to push, merge the pin itself
        # Approval (approve_runs) happens inside merge-pinned's CI wait, at every look, for this head
        # only: after a sync's push the new head's runs do not exist yet, so approving once here
        # found nothing and the line waited on runs nobody approved.
        code, timed_out = run_merge_pinned(config, log, number, head)
        if code == common.OK:
            log.event("merged", number=number, head=head)
            for command in config["after_merge"]:
                worktree.run_command([fill(part, {"number": number, "head": head}) for part in command], os.getcwd())
            return True
        pull = pull_record(config, number)
        if pull["state"] == "open" and pull["head"] != head:
            # Superseded, not failed: a newer push (a bot, a person) replaced the commit the line was
            # waiting on, so its runs were cancelled or ran on code that is no longer the change.
            # The caller decides what the new head needs (handle_queued, after_superseded).
            verdict = ci_verdict(config, head)
            log.event("superseded", number=number, old=head, new=pull["head"], verdict=verdict or "unknown")
            return "superseded"
        if timed_out and pull["state"] == "open":
            log.event("not-merged", number=number, head=head, reason=timed_out)
            return False
        base_sha = fetch_for(config, [number])
        verdict = ci_verdict(config, head) if pull["state"] == "open" else None
        if verdict == "red":
            log.event("ci-fail", number=number, head=head)
            return False
        if pull["state"] != "open" or contains(base_sha, pull["head"]) or below_pin:
            log.event("not-merged", number=number, head=head,
                      reason=f"merge-pinned exit code {code} (CI {verdict or 'unknown'}, {pull['state']})")
            return False
        log.event("round", number=number, round=round_number + 1)
    log.event("not-merged", number=number, head=pull["head"], reason=f"main kept moving for {config['rounds']} rounds")
    return False


def handle_queued(config, log, number, records, pin=None, urgent=False, memo=None):
    """One queue entry. Returns "done" (taken off the queue) or "wait" (left: stacked, or its head
    moved since the stamp and its own change differs: re-check needed)."""
    memo = {} if memo is None else memo
    pull = records[number] = pull_record(config, number)
    if pull["state"] != "open":
        log.event("refused", number=number, reason=f"it is {pull['state']}")
        return "done"
    if not os.path.exists(cfg_stamp(config, number)):
        log.event("refused", number=number, reason=f"no stamp {cfg_stamp(config, number)}")
        return "done"
    below_number, below = stack_state(config, pull, records)
    if below is not None and below["state"] == "open":
        log.event("stack-wait", number=number, below=below_number)
        return "wait"
    if urgent:
        relaxed = [name for name in config["urgent"]["relax"] if name in URGENT_RELAXABLE]
        if (number, pull["head"]) not in memo.setdefault("urgent", set()):
            memo["urgent"].add((number, pull["head"]))
            log.event("urgent", number=number, head=pull["head"], relaxed=", ".join(relaxed) or "nothing")
        if "merged_tree_check" in relaxed:
            config = dict(config, sync=dict(config["sync"], check=None))
        if "carry_over" in relaxed:
            config = dict(config, carry_over=dict(config["carry_over"], on=False))
    base_sha = fetch_for(config, [number] + ([below_number] if below else []))
    verified = verified_head(config, number, pin) if config["carry_over"]["on"] else None
    if verified and verified != pull["head"] and below is None:
        record = carry_over_check(config, verified, pull["head"], base_sha)
        if not record["same"]:
            if (number, pull["head"]) not in memo.setdefault("recheck", set()):
                memo["recheck"].add((number, pull["head"]))
                log.event("recheck-needed", number=number, old=verified, new=pull["head"], reason=record["reason"])
            return "wait"
        log.event("carried-over", number=number, old=verified, new=pull["head"], reason=record["reason"])
        note_carry_over(config, number, verified, pull["head"], record["reason"])
    log.event("taken", number=number, head=pull["head"])
    tier = risk_tier(config, number)
    if tier:
        log.event("risk", number=number, tier=tier.get("tier"), reasons="; ".join(tier.get("reasons") or []) or "-")
    below_pin = below["head"] if below is not None and below["state"] == "merged" else None
    # The merge base for the sync is merge-base(below's head, this head) (lib/stack.py): the commit
    # of the one below that this branch was built on, even when the one below moved on afterwards.
    # A pull request named in the text only shares no such commit: then it is an ordinary sync.
    if merge_one(config, log, pull, below_pin, base_sha, below_number) == "superseded":
        return after_superseded(config, log, number, pin, stacked=below is not None, memo=memo)
    return "done"


def after_superseded(config, log, number, pin, stacked, memo):
    """The head moved while the line waited on CI. The new head is never merged unchecked. With
    carry-over on, a known verified head and no stack below, "again": the queue is read again at
    once and handle_queued's own moved-head check (carry-over) decides, the same path as a head
    that moved before the line took it. Otherwise nothing can carry the verification over: RE-CHECK
    NEEDED, and the entry leaves the queue until someone queues the new head again. A head that
    keeps moving gets "again" at most `rounds` times."""
    times = memo.setdefault("superseded", {})
    times[number] = times.get(number, 0) + 1
    can_carry = config["carry_over"]["on"] and verified_head(config, number, pin) and not stacked
    if can_carry and times[number] <= int(config["rounds"]):
        return "again"
    new = pull_record(config, number)["head"]
    why = ("stacked on another pull request" if stacked else
           "carry-over is off" if not config["carry_over"]["on"] else
           "no verified head is known" if not can_carry else f"it moved {times[number]} times")
    log.event("recheck-needed", number=number, old=pin or "-", new=new,
              reason=f"the head moved while CI ran and {why}: verify {new[:12]}, then add it again with that SHA")
    return "done"


def write_state(config, **fields):
    if config["state"]:
        with open(config["state"], "w", encoding="utf-8") as handle:
            json.dump(dict(fields, pid=os.getpid(), time=flow.iso(flow.utc_now())), handle)


def run_config_line(config, log):
    """The loop: the first queue entry not waiting on a stack, one at a time, until idle or stopped."""
    idle_since, memo = None, {}
    while True:
        if config["stop"] and os.path.exists(config["stop"]):
            log.event("stopped")
            os.remove(config["stop"])
            return
        if flow.is_held(config["hold"]):
            # Between entries, so none is in progress: exit now and give the lock back (the caller's
            # finally). Waiting for the hold to go kept the lock that a merge train was waiting for.
            log.event("held-exit", hold=config["hold"], note=HELD_EXIT_NOTE)
            return
        worked, records = False, {}
        entries = linequeue.entries(config["queue"])
        urgent = urgent_numbers(config, entries, records) if entries else set()
        relax = config["urgent"]["relax"]
        if "order" in relax:
            entries = sorted(entries, key=lambda entry: entry[0] not in urgent)   # urgent first, stable
        # Main red from a real failure: no sync or merge (branches never fix main), but an urgent
        # entry allowed to pass ("main_red" relaxed) still goes: it may be the fix.
        main_red = bool(entries) and bool(main_red_state(config, log, memo))
        for number, pin in entries:
            if main_red and not (number in urgent and "main_red" in relax):
                continue
            write_state(config, current=number)
            outcome = handle_queued(config, log, number, records, pin, number in urgent, memo)
            if outcome == "done":
                linequeue.remove(config["queue"], number)
            if outcome in ("done", "again"):
                worked = True
                break   # the queue is read again from the top after every merge (or superseded head)
        write_state(config, current=None)
        if worked:
            idle_since = None
            continue
        idle_since = flow.clock() if idle_since is None else idle_since
        idle = flow.clock() - idle_since
        if idle >= config["idle_exit"]:
            log.event("idle-exit", minutes=round(idle / 60))
            return
        flow.sleep(min(config["poll"], max(config["idle_exit"] - idle, 0)))


def plan_entry(config, number, records, base_sha, pin=None):
    """What the line would do with one entry, from what GitHub and git say now. Changes nothing."""
    pull = records[number] = pull_record(config, number)
    plan = {"number": number, "state": pull["state"], "head": pull["head"], "title": pull["title"]}
    if pull["state"] != "open":
        return dict(plan, would=f"take it off the queue: it is {pull['state']}")
    plan["stamp"] = os.path.exists(cfg_stamp(config, number))
    if not plan["stamp"]:
        return dict(plan, would="refuse it: no stamp")
    below_number, below = stack_state(config, pull, records)
    if below is not None:
        plan["stacked_on"] = below_number
        if below["state"] == "open":
            return dict(plan, would=f"wait until #{below_number} is merged, then sync onto main and merge")
    below_pin = below["head"] if below is not None and below["state"] == "merged" else None
    fetch_for(config, [number] + ([below_number] if below_pin else []))
    verified = verified_head(config, number, pin) if config["carry_over"]["on"] else None
    if verified and verified != pull["head"] and below is None:
        record = carry_over_check(config, verified, pull["head"], base_sha)
        plan["carry_over"] = f"{record['verdict']}: {record['reason']}"
        if not record["same"]:
            return dict(plan, would=f"wait: re-check needed (verified at {verified[:12]}, head {pull['head'][:12]})")
    if below_pin:
        base = stack.stacked_merge_base(base_sha, pull["head"], below_number, below_pin)
        _, conflicts = stack.own_change_onto(base_sha, pull["head"], below_pin, merge_base=base)
        plan["stack"] = f"#{below_number} is merged: main plus this pull request's own change (stacked-merge's merge)"
    else:
        _, conflicts = stack.merge_tree(pull["head"], base_sha)
    sort = appendonly.sort_conflicts(conflicts, config["sync"], lambda path: exists_at(base_sha, path))
    plan["conflicts"] = {"resolvers": {key: entry["files"] for key, entry in sort["resolve"].items()},
                         "take_theirs": sort["take_theirs"], "keep_both": sort["keep_both"],
                         "code": sort["refused"]}
    if sort["refused"]:
        return dict(plan, would=f"stop it: CODE CONFLICT in {', '.join(sort['refused'])}, left for a human")
    reasons = (["stacked: the one below is merged"] if below_pin else []) + sync_reasons(config, pull["head"], base_sha, conflicts)
    plan["sync"] = reasons or "not needed"
    if reasons:
        plan["hooks"] = hooks_that_run(config, base_sha)
    plan["check"] = " ".join(config["sync"]["check"]["command"]) if config["sync"]["check"] else None
    plan["ci_at_head"] = ci_verdict(config, pull["head"])
    target = "the synced head (main merged in)" if reasons else f"{pull['head'][:12]}"
    check = "; merged-tree check first" if plan["check"] else ""
    return dict(plan, would=f"{'sync, push, ' if reasons else ''}wait for CI, {config['method']}-merge at "
                            f"{target}{check}; stamp from {cfg_stamp(config, number)}")


def config_command(args, rest):
    config = load_line_config(args.config)
    events = flow.EventLog("merge-line", None)
    queue = config["queue"]
    command = rest[0] if rest else "plan"
    if command not in COMMANDS:
        raise common.ToolError(f"unknown command '{command}': one of {', '.join(COMMANDS)}")
    numbers = [int(word.lstrip("#")) for word in rest[1:] if word.lstrip("#").isdigit()]
    if command == "list":
        for position, (number, sha) in enumerate(linequeue.entries(queue), start=1):
            print(f"{position}. #{number}" + (f" @ {sha[:12]}" if sha else "")
                  + ("" if os.path.exists(cfg_stamp(config, number)) else "   (no stamp yet)"))
        return common.OK
    if command == "add":
        top = "--top" in rest
        after = rest[rest.index("--after") + 1] if "--after" in rest else None
        sha = next((word for word in rest[1:] if re.fullmatch(r"[0-9a-f]{40}", word)), None)
        for number in [n for n in numbers if after is None or n != int(after.lstrip("#"))]:
            print(linequeue.add(queue, number, sha=sha, top=top, after=int(after.lstrip("#")) if after else None,
                                urgent_flag="--urgent" in rest))
        return common.OK
    if command == "pin":
        sha = next((word for word in rest[1:] if re.fullmatch(r"[0-9a-f]{40}", word)), None)
        if not numbers or sha is None:
            raise common.ToolError("usage: pin N FULL_SHA (after the stamp was renewed for that head)")
        print(linequeue.pin(queue, numbers[0], sha))
        return common.OK
    if command == "remove":
        for number in numbers:
            print(f"#{number} removed" if linequeue.remove(queue, number) else f"#{number} was not queued")
        return common.OK
    if command in ("top", "move"):
        if not numbers or (command == "move" and len(numbers) != 2):
            raise common.ToolError("usage: top N, or move N POSITION")
        print(linequeue.move(queue, numbers[0], 1 if command == "top" else numbers[1]))
        return common.OK
    if command in ("pause", "resume", "stop"):
        target = config["stop"] if command == "stop" else config["hold"]
        if not target:
            raise common.ToolError(f"the config names no {'stop' if command == 'stop' else 'hold'} file")
        if command == "resume":
            if os.path.exists(target):
                os.remove(target)
            print("hold removed: start the line again (run --apply); a held line has exited")
        else:
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(flow.iso(flow.utc_now()) + "\n")
            print("held: the line exits after the entry in progress and frees its lock" if command == "pause"
                  else "the line stops after the entry in progress")
        return common.OK
    if command == "status":
        _, held = common.run_piece("lock-status", [LOCK_NAME] + (["--dir", config["lock_dir"]] if config["lock_dir"] else []))
        state = {}
        if config["state"] and os.path.exists(config["state"]):
            with open(config["state"], encoding="utf-8") as handle:
                state = json.load(handle)
        status = {"lock": (common.read_records(held.splitlines()) or [None])[0],
                  "paused": flow.is_held(config["hold"]), "stopping": bool(config["stop"]) and os.path.exists(config["stop"]),
                  "current": state.get("current"), "queue": [number for number, _ in linequeue.entries(queue)]}
        if config["log"] and os.path.exists(config["log"]):
            status["log_tail"] = linequeue.read_lines(config["log"])[-5:]
        print(json.dumps(status, indent=1))
        return common.OK
    if command == "plan":
        base_sha = fetch_for(config, [])
        records = {}
        if config["main_red"]["wait"]:
            red = main_red_state(config, events, {})
            events.event("plan-main", state="red: the line would wait" if red else "not red: the line goes on",
                         workflows=", ".join(record["workflow"] for record in red))
        urgent = urgent_numbers(config, linequeue.entries(queue), records)
        for number, pin in linequeue.entries(queue):
            entry = plan_entry(config, number, records, base_sha, pin)
            if number in urgent:
                entry["urgent"] = config["urgent"]["relax"] or "marked, nothing relaxed"
            events.event("plan", **entry)
        return common.OK
    if command == "rehearse":
        # The sync, the hooks and the check for real, in this checkout, kept on a local branch for a
        # look; nothing is pushed or merged.
        if len(numbers) != 1:
            raise common.ToolError("usage: rehearse N")
        pull = pull_record(config, numbers[0])
        below_number, below = stack_state(config, pull, {pull["number"]: pull})
        base_sha = fetch_for(config, [numbers[0]] + ([below_number] if below else []))
        below_pin = below["head"] if below is not None and below["state"] == "merged" else None
        head = prepare(config, events, pull, base_sha, below_pin, apply=False,
                       keep_branch=f"merge-line-try-{numbers[0]}", below_number=below_number)
        return common.OK if head else common.NO
    # run
    log = linequeue.WordsLog(flow.EventLog("merge-line", config["log"] + ".jsonl" if config["log"] else None),
                             config["log"])
    if "--apply" not in rest:
        print("run needs --apply (the plan command is its dry run)", file=sys.stderr)
        return common.USAGE
    log.event("started", queue=queue)
    lock_args = argparse.Namespace(queue=queue, lock_wait=config["lock_wait"], lock_dir=config["lock_dir"])
    lock_id = take_lock(lock_args)
    if lock_id is None:
        log.event("lock-busy", waited_seconds=config["lock_wait"])
        return common.NOT_YET
    try:
        run_config_line(config, log)
    finally:
        release_lock(lock_args, lock_id)
        log.event("exit")
    return common.OK


def main():
    if "--config" in sys.argv[1:]:
        # The config mode: merge-line.py --config FILE COMMAND [ARGS]. Its own small parser, so the
        # commands' arguments (add 12 --top, move 12 3) pass through as they are.
        argv = sys.argv[1:]
        at = argv.index("--config")
        if at + 1 >= len(argv):
            print("usage: merge-line.py --config FILE COMMAND [ARGS]", file=sys.stderr)
            return common.USAGE
        args = argparse.Namespace(config=argv[at + 1])
        return config_command(args, argv[:at] + argv[at + 2:])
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
