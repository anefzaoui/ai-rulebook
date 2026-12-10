#!/usr/bin/env python3
"""merge-train: test several reviewed pull requests together in one CI run, then merge each one on
its own at its tested head, with its stamp. It holds the merge line and waits for it to be free;
when all went well it gives the line back, and when a step failed it keeps the line held for a
person. A dry run unless you add --apply.

What it does
  The cars: the pull requests you name (NUMBER or NUMBER@SHA), or every entry of the merge line's
  queue not done yet (--queue and --done). A car without a stamp (STAMPS/NUMBER.md) is left out.
  With --apply:
  1. Holds the queue: creates the hold file (--hold), so a running merge line takes no new entry and
     exits, freeing its lock. A hold file that was already there is left alone, and kept at the end.
  2. Waits for the line to be free: takes the "merge-line" lock (lock-take --wait), the same lock
     the merge-line flow holds while it runs.
  3. Builds the train (train-build --apply): one branch from the cars' heads, pushed; conflicting
     cars are left out. Its record is written to STAMPS/train.jsonl.
  4. If --pre-check is given: runs that command (your project's own check, a lint script for
     example) inside a temporary worktree of the train's head, with that tree as its working
     folder, never from a copy elsewhere (a check that looks for a sibling tool next to itself must
     find it). If the train's pull requests changed the check's own files (--pre-check-file), the
     base branch's copy of those files is put into the tree for the run, then the train's is
     restored: a pull request cannot change the check that judges it. Fails: nothing is merged.
  5. Waits for CI on the train's head (ci-wait). Not green: nothing is merged.
  6. Merges each car the train really holds (train-holds), at its own head (merge-at-commit), and
     posts its stamp with a note naming the train (comment-stamp). Each merged car is added to the
     done file (in queue mode). A car GitHub refuses (not merge-at-commit's own refusals: closed,
     draft, head moved) is looked at with git merge-tree against the base as it is now: when every
     conflicting file is append-only (keep-both patterns: changelogs, roadmaps, --keep-both), the
     cars merged before it moved the base there. Then, in a temporary worktree: pr-sync merges the
     base in keeping both sides; carry-over proves the car's own change outside those files is the
     one tested; pr-push-fixes pushes (the same repository, or a fork that lets maintainers edit;
     never forced); once GitHub shows the new head, merge-at-commit merges at it and the stamp gets
     a "Carried over: tested at ..." line saying so ("car-synced"). Any other conflict, a refusal
     with no conflict, a changed own change or a branch it may not push to: the car is left out as
     before ("car-sync-refused", then "not-merged").
  7. Always, even after an error, gives the lock back. Then:
     - all went well: the cars it did not merge (left out for conflicts) are put back: they stay in
       the queue, not done, for the merge line or the next train ("put-back"), and the hold file it
       created is removed;
     - a step failed after the queue was held (pre-check, CI, a merge refused, an error): the hold
       file stays, with the reason and the cars not merged written in it ("kept-hold"). Nothing goes
       back into the line by itself; a person (or the next step) decides, and deletes the file.
  Without --apply: builds the train and throws it away (train-build's dry run), runs the pre-check
  on that head (it only checks), and reports which cars it would hold. No hold, no lock, nothing
  pushed, nothing written.

  Every event is one JSON line on standard output (and in --log FILE): started, held, lock-taken,
  train-built, pre-check, ci, car-synced, car-sync-refused, merged, not-merged, lock-released,
  put-back, released-hold, kept-hold, dry-run.

Why
  Merging many reviewed pull requests one at a time costs a CI round each, and every merge moves the
  base under the next. A train tests them together once. Two lessons shaped this flow: the merge
  step once got the list of candidates instead of the list the train held (so it reads train-holds,
  never its own list), and a train and a merge line once merged at the same time onto a base neither
  had tested (so the train takes the merge line's lock and holds the line first). Later, a
  pre-check copied out of the main branch into another folder looked for a sibling tool next to
  itself, found nothing and stopped a good train (so the check runs inside the train's tree); and
  after that failure the held cars went straight back into the line and nearly started a parallel
  merge (so a failure keeps the hold until a person decides). And after a green train, GitHub
  refused two cars as conflicting, each only in a roadmap and a changelog that the train itself
  had resolved by keeping both sides: the cars merged before them had moved the base. So such a
  car is synced the same way, proved unchanged, and merged at its new head.

Usage
  merge-train.py --branch merge-train --stamps stamps/ 121 122@<sha> 125                  dry run
  merge-train.py --branch merge-train --stamps stamps/ --queue queue.txt --done queue.done \\
      --hold line.hold --log train.log --apply
  merge-train.py ... --pre-check "{python} tools/lint.py" --pre-check-file tools/ --apply

Options
  NUMBER[@SHA] ...      the cars, in merge order. Or, instead:
  --queue FILE --done FILE   the merge line's queue: every entry not done yet is a car.
  --branch NAME         the train branch (never main, master or trunk; see train-build).
  --stamps DIR          one stamp per car, NUMBER.md; the train record goes here too.
  --hold FILE           the merge line's hold file, the one the line watches (required with --queue).
  --log FILE            also append every event to this file.
  --lock-wait SECONDS   how long to wait for the merge line to finish (default 3600).
  --lock-dir DIR        the locks folder (default: lock-take's).
  --base NAME           the base branch (default main).
  --keep-both PATTERN   one more append-only file pattern for train-build (repeat).
  --method              squash (default), merge or rebase.
  --allow-red-file FILE and --ci-args TEXT   passed to ci-wait (see ci-verdict and ci-wait).
  --pre-check COMMAND   a check to run in the train's tree before CI (split like a shell would, run
                        without one; "{python}" is this Python).
  --pre-check-file PATH the files the check is made of (repeat; a folder ends in /). Required with
                        --pre-check.
  --head-wait SECONDS   after a car's sync is pushed, how long to wait for GitHub to show the new
                        head (default 120).
  --repo OWNER/NAME     the GitHub repository (default: the current folder's).
  Run it inside a clean checkout of the repository (train-build needs one).

Reads: the queue, done and stamp files; the pull requests, the train branch and its CI.
Changes (only with --apply): the hold file (removed at the end, or kept with the reason when a step
failed) and the lock (taken, then given back); a temporary worktree for the pre-check (removed); the train branch
(pushed); merges and stamp comments; the done file and the log (appended); STAMPS/train.jsonl; for a
car refused only for append-only conflicts: a merge commit of the base pushed to its branch (from a
temporary worktree and branch, removed) and the fetched base and pull request head.
Calls: lock-take, lock-release, queue-next, train-build, ci-wait, train-holds, merge-at-commit,
comment-stamp, pr-sync, carry-over, pr-push-fixes, pr-head (git and gh through them); git fetch,
merge-tree and worktree; your pre-check command, if given.
Exit codes: 0 every car the train held was merged (or the dry run passed), 1 the pre-check or CI
failed, a car was not merged, or the train held nothing, 2 bad command line, 3 the lock stayed taken for --lock-wait seconds, 4 a piece
failed.
"""
import json
import os
import shlex
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "components"))
from lib import common, flow, worktree  # noqa: E402
from lib.appendonly import is_allowed  # noqa: E402  (the same append-only rule as train-build and pr-sync)

LOCK_NAME = "merge-line"
# merge-at-commit's own refusals, made before it asks GitHub (closed, merged, draft, head moved):
# a car refused for one of these is never synced.
OWN_REFUSALS = ("it is ", "its head moved")


def repo_options(args):
    return ["--repo", args.repo] if args.repo else []


def lock_options(args):
    return ["--dir", args.lock_dir] if args.lock_dir else []


def car_number(car):
    return int(car.split("@", 1)[0].lstrip("#"))


def stamp_path(args, number):
    return os.path.join(args.stamps, f"{number}.md")


def cars_of(args):
    """The cars as NUMBER or NUMBER@SHA, from the command line or from the queue's pending entries."""
    if args.cars:
        return list(args.cars)
    code, out = common.run_piece("queue-next", [args.queue, "--done", args.done, "--all"])
    if code != common.OK:
        return []
    return [f"{record['number']}@{record['head']}" for record in common.read_records(out.splitlines())]


def build_train(args, cars, apply):
    """Run train-build; return its records (one per car, then the train)."""
    argv = cars + ["--branch", args.branch, "--base", args.base] + repo_options(args)
    for pattern in args.keep_both:
        argv += ["--keep-both", pattern]
    _, out = common.run_piece("train-build", argv + (["--apply"] if apply else []))
    return common.read_records(out.splitlines())


def wait_for_ci(args, head):
    argv = [head] + repo_options(args)
    if args.allow_red_file:
        argv += ["--allow-red-file", args.allow_red_file]
    argv += shlex.split(args.ci_args or "")
    code, _ = common.run_piece("ci-wait", argv)
    return code


def merge_at(args, number, sha):
    """merge-at-commit --apply; (exit code, its record or {})."""
    code, out = common.run_piece("merge-at-commit", [str(number), "--sha", sha, "--method", args.method,
                                                     "--apply"] + repo_options(args))
    found = common.read_records(out.splitlines()) if out.strip() else []
    return code, (found[0] if found else {})


def merge_held(args, log, record_path, branch_head):
    """Merge each car the train holds, at its own head; return the numbers merged.

    A car GitHub refuses as conflicting, only because the cars merged before it moved the base into
    append-only files, is synced and merged at its new head (sync_conflicting_car)."""
    _, out = common.run_piece("train-holds", [record_path] + repo_options(args))
    merged = []
    for car in common.read_records(out.splitlines()):
        number, head = car["number"], car["head"]
        code, record = merge_at(args, number, head)
        merged_at, carried = head, None
        if code != common.OK:
            synced = sync_conflicting_car(args, log, number, head, record.get("refused"))
            if synced:
                merged_at, carried = synced
                code, record = merge_at(args, number, merged_at)
        if code != common.OK:
            log.event("not-merged", number=number, head=merged_at, exit_code=code, reason=record.get("refused"))
            continue
        note = f"Tested together with the other pull requests of branch {args.branch} at {branch_head[:12]}."
        if carried:
            note += "\n" + carried
        common.run_piece("comment-stamp", [str(number), "--stamp", stamp_path(args, number), "--merged-at",
                                           merged_at, "--note", note, "--apply"] + repo_options(args))
        log.event("merged", number=number, head=merged_at, **({"tested_head": head} if carried else {}))
        merged.append(number)
        if args.done:
            with open(args.done, "a", encoding="utf-8") as handle:
                handle.write(f"{number} {head}\n")   # the queue's own line, as the merge line writes it
    return merged


def git_here(*argv, allowed_codes=(0,)):
    """git in the checkout the train runs in (its worktrees are made from it)."""
    return common.run(["git"] + list(argv), allowed_codes=allowed_codes)


def conflicts_with_base(head, base_ref):
    """The files a merge of the base into `head` would leave conflicted (git merge-tree; no file is
    touched). Empty when it merges cleanly."""
    out = git_here("merge-tree", "--write-tree", "--name-only", "--no-messages", head, base_ref,
                   allowed_codes=(0, 1))
    return sorted({line for line in out.splitlines()[1:] if line.strip()})


def sync_conflicting_car(args, log, number, head, refused):
    """A car the train held and tested, refused by GitHub. When the only conflicts with today's base
    are in append-only files (the cars merged before it added lines there too), merge the base in
    keeping both sides, prove the car's own change outside those files is the one tested, push and
    wait for GitHub to show the new head. Returns (new head, the stamp's line) or None (logged).

    Only where the flow may push (pr-push-fixes: the same repository, or a fork that lets
    maintainers edit). Any other conflict, or a refusal for another reason, leaves the car out."""
    if not refused or refused.startswith(OWN_REFUSALS):
        return None   # not GitHub's refusal (or no record at all): nothing a sync could fix

    def give_up(reason, **fields):
        log.event("car-sync-refused", number=number, head=head, reason=reason, **fields)
        return None   # the car is left out, as before

    try:
        return sync_steps(args, log, number, head, refused, give_up)
    except common.ToolError as error:   # git or a piece failed: this car is left out, the train goes on
        return give_up(f"the sync failed: {error}")


def sync_steps(args, log, number, head, refused, give_up):
    """sync_conflicting_car's steps: merge-tree, pr-sync, carry-over, pr-push-fixes, the head wait."""
    base_ref = f"origin/{args.base}"
    git_here("fetch", "--quiet", "--no-write-fetch-head", "origin",
             f"+refs/heads/{args.base}:refs/remotes/origin/{args.base}")
    git_here("fetch", "--quiet", "--no-write-fetch-head", "origin", f"refs/pull/{number}/head")
    files = conflicts_with_base(head, base_ref)
    if not files:
        return give_up(f"no conflict with {base_ref}: GitHub refused it for another reason ({refused})")
    code_files = [name for name in files if not is_allowed(name, args.keep_both)]
    if code_files:
        return give_up("conflicts outside the append-only files, left for a person", files=code_files)
    with worktree.temporary_worktree(head, branch=f"merge-train-sync-{number}", prefix="merge-train-sync-") as tree:
        sync_argv = ["--worktree", tree, "--base", base_ref, "--apply"]
        for pattern in args.keep_both:
            sync_argv += ["--allow", pattern]
        code, out = common.run_piece("pr-sync", sync_argv)
        synced = (common.read_records(out.splitlines()) or [{}])[0]
        if code != common.OK or synced.get("action") != "merged":
            return give_up(f"pr-sync: {synced.get('reason') or synced.get('action')}", files=files)
        new_head = synced["new_head"]
        # The car's own change, outside the files whose both sides were kept, must be the tested one.
        carry_argv = [head, new_head, "--base", base_ref]
        for name in files:
            carry_argv += ["--ignore", name]
        code, out = common.run_piece("carry-over", carry_argv)
        compared = (common.read_records(out.splitlines()) or [{}])[0]
        if code != common.OK:
            return give_up(f"its own change differs after the sync: {compared.get('reason')}",
                           differs=compared.get("differs"))
        code, out = common.run_piece("pr-push-fixes", [str(number), "--worktree", tree, "--apply"] + repo_options(args))
        pushed = (common.read_records(out.splitlines()) or [{}])[0]
        if code != common.OK or pushed.get("action") != "pushed":
            return give_up(f"not pushed: {pushed.get('reason')}")
    if not flow.wait_for_pull_head(number, new_head, repo_options(args), args.head_wait):
        return give_up(f"GitHub did not show {new_head[:12]} as the head within {args.head_wait} s",
                       new_head=new_head)
    log.event("car-synced", number=number, head=head, new_head=new_head, files=files)
    line = (f"Carried over: tested at {head[:12]} in the train; GitHub then refused it as conflicting "
            f"(the pull requests merged before it moved {args.base}), so {args.base} was merged in keeping "
            f"both sides in {', '.join(files)}; {new_head[:12]} holds the same own change outside those files.")
    return new_head, line


def pre_check(args, log, train):
    """Run the project's own pre-check inside the train's tree. True when it passes (or there is none).

    It runs from inside the tree, never from a copy elsewhere: a check that looks for its sibling
    tools next to itself must find them. If the train's pull requests changed the check's own files,
    the base branch's copy of those files is used for the run (lib/worktree.py).
    """
    if not args.pre_check:
        return True
    result = worktree.run_check_in_tree(train["head"], train["base_sha"], shlex.split(args.pre_check),
                                        args.pre_check_file)
    sys.stderr.write(result["output"])
    log.event("pre-check", head=train["head"], check_files_from="base" if result["changed_by_head"] else "train",
              changed_by_train=result["changed_by_head"], exit_code=result["exit_code"], passed=result["passed"])
    return result["passed"]


def run_train(args, log, cars):
    """Steps 3 to 5, with the lock held. Returns (exit code, numbers merged, failure or None)."""
    records = build_train(args, cars, apply=True)
    record_path = os.path.join(args.stamps, "train.jsonl")
    with open(record_path, "w", encoding="utf-8") as handle:
        handle.write("".join(json.dumps(record) + "\n" for record in records))
    train = records[-1]
    log.event("train-built", head=train.get("head"), held=train.get("held", []), record=record_path,
              left_out=[r["number"] for r in records[:-1] if not r.get("held")])
    if not train.get("held"):
        return common.NO, [], None   # every car conflicted: nothing failed, they all go back
    if not pre_check(args, log, train):
        return common.NO, [], f"the pre-check failed on the train head {train['head'][:12]}"
    code = wait_for_ci(args, train["head"])
    log.event("ci", head=train["head"], green=code == common.OK, exit_code=code)
    if code != common.OK:
        return common.NO, [], f"CI is not green on the train head {train['head'][:12]}"
    merged = merge_held(args, log, record_path, train["head"])
    not_merged = sorted(set(train["held"]) - set(merged))
    if not_merged:
        return common.NO, merged, f"held but not merged: {', '.join('#' + str(n) for n in not_merged)}"
    return common.OK, merged, None


def dry_run(args, log, cars):
    """Build the train and throw it away; run the pre-check on that head (it only checks)."""
    records = build_train(args, cars, apply=False)
    train = records[-1] if records else {}
    log.event("dry-run", cars=[car_number(car) for car in cars], would_hold=train.get("held", []),
              left_out=[{"number": r["number"], "reason": r.get("reason")} for r in records[:-1] if not r.get("held")],
              note="the train was built and thrown away; nothing was pushed, held or merged")
    if train.get("held") and not pre_check(args, log, train):
        return common.NO
    return common.OK


def hold_for_a_person(args, log, reason, cars, merged):
    """A step failed after the queue was held: keep it held, say why in the hold file itself."""
    left = [car_number(car) for car in cars if car_number(car) not in merged]
    if args.hold:
        with open(args.hold, "w", encoding="utf-8") as handle:
            handle.write(f"held by merge-train {args.branch}: {reason}.\n"
                         f"Not merged: {', '.join('#' + str(n) for n in left)}.\n"
                         "Delete this file, then start the merge line again.\n")
    log.event("kept-hold", hold=args.hold, reason=reason, numbers=left)


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("cars", nargs="*", metavar="NUMBER[@SHA]")
    parser.add_argument("--queue", metavar="FILE")
    parser.add_argument("--done", metavar="FILE")
    parser.add_argument("--branch", required=True, metavar="NAME")
    parser.add_argument("--stamps", required=True, metavar="DIR")
    parser.add_argument("--hold", metavar="FILE")
    parser.add_argument("--log", metavar="FILE")
    parser.add_argument("--lock-wait", type=int, default=3600, metavar="SECONDS")
    parser.add_argument("--lock-dir", metavar="DIR")
    parser.add_argument("--base", default="main", metavar="NAME")
    parser.add_argument("--keep-both", action="append", default=[], metavar="PATTERN")
    parser.add_argument("--method", choices=("squash", "merge", "rebase"), default="squash")
    parser.add_argument("--allow-red-file", metavar="FILE")
    parser.add_argument("--ci-args", metavar="TEXT")
    parser.add_argument("--pre-check", metavar="COMMAND")
    parser.add_argument("--pre-check-file", action="append", default=[], metavar="PATH")
    parser.add_argument("--head-wait", type=int, default=120, metavar="SECONDS")
    parser.add_argument("--repo", metavar="OWNER/NAME")
    common.add_apply_option(parser, "hold the line, push the train, wait for CI and merge")
    args = parser.parse_args()
    if bool(args.cars) == bool(args.queue) or bool(args.queue) != bool(args.done):
        parser.error("give the cars, or --queue and --done (not both)")
    if args.queue and not args.hold:
        parser.error("--queue needs --hold: the line must stay held if a step fails")
    if args.pre_check and not args.pre_check_file:
        parser.error("--pre-check needs --pre-check-file: the files the check is made of")
    log = flow.EventLog("merge-train", args.log if args.apply else None)

    cars = []
    for car in cars_of(args):
        if os.path.exists(stamp_path(args, car_number(car))):
            cars.append(car)
        else:
            log.event("skipped", number=car_number(car), reason=f"no stamp {car_number(car)}.md")
    if not cars:
        log.event("nothing-to-do")
        return common.OK
    if not args.apply:
        return dry_run(args, log, cars)

    log.event("started", cars=[car_number(car) for car in cars])
    created_hold = False
    if args.hold and not os.path.exists(args.hold):
        with open(args.hold, "w", encoding="utf-8") as handle:
            handle.write(f"held by merge-train {args.branch}\n")
        created_hold = True
        log.event("held", hold=args.hold)
    lock_id, merged, failure = None, [], "the flow stopped on an error"
    try:
        code, out = common.run_piece("lock-take", [LOCK_NAME, "--wait", str(args.lock_wait), "--note",
                                                   f"merge-train {args.branch}", "--format", "text", "--apply"]
                                     + lock_options(args))
        if code != common.OK:
            log.event("lock-busy", waited_seconds=args.lock_wait)
            failure = None   # nothing was started: the line may go on
            return common.NOT_YET
        lock_id = out.strip()
        log.event("lock-taken")
        code, merged, failure = run_train(args, log, cars)
        return code
    finally:
        if lock_id:
            common.run_piece("lock-release", [LOCK_NAME, "--id", lock_id, "--apply"] + lock_options(args))
            log.event("lock-released")
        if failure:
            hold_for_a_person(args, log, failure, cars, merged)
        else:
            log.event("put-back", numbers=[car_number(car) for car in cars if car_number(car) not in merged])
            if created_hold:
                os.remove(args.hold)
                log.event("released-hold", hold=args.hold)

if __name__ == "__main__":
    common.main_wrapper(main)
