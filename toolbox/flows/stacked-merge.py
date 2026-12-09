#!/usr/bin/env python3
"""stacked-merge: merge a stack of pull requests, each one's branch built on the one below, bottom
first, each at its pinned head, without force-pushing anyone's branch. A dry run unless you add
--apply.

What it does
  The stack: NUMBER@SHA ... from the bottom up. The bottom one's base is the main branch (--base);
  each other one's base is the branch of the one below it. Every one needs a stamp (STAMPS/N.md).
  1. Checks the stack: each pull request open, at its pin, with the base described above.
  2. With --apply, takes the "merge-line" lock (lock-take --wait), so no merge line or train merges
     at the same time.
  3. The bottom one: waits for CI on its pin (ci-wait), merges it there (merge-at-commit, squash by
     default) and posts its stamp (comment-stamp).
  4. Each next one, after the one below is merged:
     a. fetches the main branch, which now holds the squash commit of the one below;
     b. makes a merge commit whose parents are this pull request's pin and the main branch, and
        whose tree is the main branch plus this pull request's own change: git computes it with the
        pin of the pull request below as the merge base (git merge-tree --merge-base), so the lower
        pull request's commits, already in the main branch as one squash commit, are not merged a
        second time. A conflict stops the stack here;
     c. points the pull request at the main branch (pr-retarget --from the branch below), then
        pushes the merge commit to its branch (pr-push-fixes: a fast-forward, never forced);
     d. waits until GitHub shows the new head, waits for CI on it, merges it there, posts the stamp
        (with a note saying which commit it was synced to).
  5. Gives the lock back, also after an error. A step that fails stops the stack: the pull requests
     above it are left as they were, and the "stopped" event names them.
  Without --apply: step 1, then the whole stack is simulated locally: each merge is computed with
  git merge-tree onto a simulated main branch (commit objects only, no branch moves), so a conflict
  shows up before anything is merged. No lock, nothing pushed, nothing merged.
  Events (JSON Lines): checked, refused, lock-taken, merged, synced, not-merged, stopped,
  lock-released, simulated, dry-run.

Why
  Stacks of pull requests came up again and again (a feature split into reviewable steps). When the
  bottom one was squash-merged, the next one's branch still held the bottom's original commits: its
  diff showed both changes, and merging the main branch into it conflicted on every line both had
  touched, because git saw the squash commit and the original commits as two different changes.
  The usual fix, a rebase and a force-push, rewrites the author's branch under them. A merge commit
  computed against the right merge base records the same result as a fast-forward: nobody's work
  is replaced, and the pull request's diff against the main branch is its own change again.

Usage
  stacked-merge.py 121@<sha> 122@<sha> 123@<sha> --stamps stamps/                     dry run
  stacked-merge.py 121@<sha> 122@<sha> 123@<sha> --stamps stamps/ --log stack.log --apply
  Run it inside a clean checkout of the repository (worktrees and commits are made from it).

Options
  NUMBER@SHA ...        the stack, bottom first, each at its reviewed full commit SHA.
  --stamps DIR          one stamp per pull request, NUMBER.md.
  --base NAME           the main branch (default main).
  --remote NAME         the remote it lives on (default origin).
  --method M            how the bottom (and each next) one is merged: squash (default), merge, rebase.
  --log FILE            also append every event to this file.
  --lock-wait SECONDS   how long to wait for the merge line's lock (default 3600).
  --lock-dir DIR        the locks folder (default: lock-take's).
  --head-wait SECONDS   how long to wait for GitHub to show a pushed head (default 120).
  --push-url URL        where pr-push-fixes pushes (default: each pull request's own repository
                        or fork on GitHub); a remote name works too.
  --allow-red-file FILE and --ci-args TEXT   passed to ci-wait.
  --repo OWNER/NAME     the GitHub repository (default: the current folder's).

Reads: the pull requests, the main branch and the pull requests' heads (git fetch), their CI.
Changes (only with --apply): the lock (taken, then given back); merges and stamp comments; the base
branch of each pull request above the bottom (retargeted to the main branch) and a merge commit
pushed on top of its branch; a temporary worktree per push (removed). Also in a dry run: the fetched
refs, and unreferenced commit objects of the simulation in the local repository (git gc removes them).
Calls: pr-head, lock-take, lock-release, ci-wait, merge-at-commit, comment-stamp, pr-retarget,
pr-push-fixes; git (fetch, merge-base, merge-tree, commit-tree, worktree).
Exit codes: 0 every pull request merged (or the dry run found no problem), 1 a check failed, a
conflict, a red CI, a refused merge or push: the stack stopped there, 2 bad command line, 3 the lock
stayed taken for --lock-wait seconds, 4 a piece failed.
"""
import os
import shlex
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "components"))
from lib import common, flow, worktree  # noqa: E402

LOCK_NAME = "merge-line"


def repo_options(args):
    return ["--repo", args.repo] if args.repo else []


def lock_options(args):
    return ["--dir", args.lock_dir] if args.lock_dir else []


def git(*args, allowed_codes=(0,)):
    """git in the checkout the flow runs in."""
    return common.run(["git"] + list(args), allowed_codes=allowed_codes).strip()


def parse_cars(parser, cars):
    """[(number, sha)] from NUMBER@SHA arguments."""
    parsed = []
    for car in cars:
        number, _, sha = car.partition("@")
        if not number.lstrip("#").isdigit() or len(sha) != 40:
            parser.error(f"'{car}': each pull request is NUMBER@SHA, with the full 40-character SHA")
        parsed.append((int(number.lstrip("#")), sha))
    return parsed


def check_stack(args, log, cars):
    """Step 1: each pull request open, at its pin, based on the one below. Returns their records."""
    _, out = common.run_piece("pr-head", [str(number) for number, _ in cars] + repo_options(args))
    pulls = common.read_records(out.splitlines())
    problems = []
    for index, ((number, pin), pull) in enumerate(zip(cars, pulls)):
        expected_base = args.base if index == 0 else pulls[index - 1]["branch"]
        if pull["state"] != "open":
            problems.append(f"#{number} is {pull['state']}")
        elif pull["head"] != pin:
            problems.append(f"#{number} moved: it is at {pull['head'][:12]}, not the pinned {pin[:12]}")
        elif pull["base"] != expected_base:
            problems.append(f"#{number} is based on {pull['base']}, not {expected_base}")
        if not os.path.exists(os.path.join(args.stamps, f"{number}.md")):
            problems.append(f"#{number} has no stamp {number}.md")
    if problems:
        log.event("refused", problems=problems)
        return None
    log.event("checked", stack=[number for number, _ in cars], branches=[pull["branch"] for pull in pulls])
    return pulls


def fetch(args, cars):
    """The main branch and these pull requests' heads, from the remote; returns the main branch's SHA."""
    git("fetch", "--quiet", args.remote, args.base)
    for number, _ in cars:
        git("fetch", "--quiet", args.remote, f"refs/pull/{number}/head")
    return git("rev-parse", "--verify", f"{args.remote}/{args.base}^{{commit}}")


def merge_tree(ours, theirs, merge_base=None):
    """(tree, []) for a clean merge of two commits, or (None, conflicted paths). Touches no files."""
    argv = ["git", "merge-tree", "--write-tree", "--name-only", "--no-messages"]
    if merge_base:
        argv.append(f"--merge-base={merge_base}")
    # Exit code 1 means conflicts: the first line is a tree id either way, then one path per line.
    lines = common.run(argv + [ours, theirs], allowed_codes=(0, 1)).splitlines()
    conflicts = [line for line in lines[1:] if line.strip()]
    return (None, conflicts) if conflicts else (lines[0].strip(), [])


def own_change_onto(main_sha, pin, below_pin):
    """The tree of the main branch plus this pull request's own change, or None on a conflict.

    The merge base is where this branch left the one below (git merge-base of the two pins), not
    where it left the main branch: the lower pull request's commits then count as already merged,
    which they are, as the squash commit in the main branch.
    """
    return merge_tree(main_sha, pin, merge_base=git("merge-base", below_pin, pin))


def sync_commit(tree, pin, main_sha, branch, below_number):
    """The merge commit: parents the pin (so the push is a fast-forward) and the main branch."""
    message = f"Merge the main branch into {branch} after #{below_number} was merged"
    return git("commit-tree", tree, "-p", pin, "-p", main_sha, "-m", message)


def simulate(args, log, cars):
    """The dry run's step: every merge computed onto a simulated main branch (objects only)."""
    main_sha = fetch(args, cars)
    for index, (number, pin) in enumerate(cars):
        if index == 0:
            tree, conflicts = merge_tree(main_sha, pin)   # what GitHub's squash of the bottom computes
        else:
            tree, conflicts = own_change_onto(main_sha, pin, cars[index - 1][1])
        log.event("simulated", number=number, clean=tree is not None, conflicts=conflicts)
        if tree is None:
            return False
        # What the main branch would look like after this squash: a commit object nobody refers to.
        main_sha = git("commit-tree", tree, "-p", main_sha, "-m", f"simulated squash of #{number}")
    return True


def wait_and_merge(args, log, number, head, note):
    """ci-wait, merge-at-commit, comment-stamp on one head. True when merged."""
    ci_argv = [head] + repo_options(args) + shlex.split(args.ci_args or "")
    if args.allow_red_file:
        ci_argv += ["--allow-red-file", args.allow_red_file]
    code, _ = common.run_piece("ci-wait", ci_argv)
    if code != common.OK:
        log.event("not-merged", number=number, head=head, reason="CI is not green", exit_code=code)
        return False
    code, _ = common.run_piece("merge-at-commit", [str(number), "--sha", head, "--method", args.method,
                                                   "--apply"] + repo_options(args))
    if code != common.OK:
        log.event("not-merged", number=number, head=head, reason="the merge was refused", exit_code=code)
        return False
    stamp = os.path.join(args.stamps, f"{number}.md")
    stamp_argv = [str(number), "--stamp", stamp, "--merged-at", head, "--apply"] + repo_options(args)
    common.run_piece("comment-stamp", stamp_argv + (["--note", note] if note else []))
    log.event("merged", number=number, head=head)
    return True


def sync_and_push(args, log, number, pin, branch, below):
    """Step 4 a to c for one pull request. Returns the new head, or None (logged)."""
    below_number, below_pin, below_branch = below
    main_sha = fetch(args, [])   # the main branch now holds the squash commit of the one below
    tree, conflicts = own_change_onto(main_sha, pin, below_pin)
    if tree is None:
        log.event("not-merged", number=number, head=pin, reason="its own change conflicts with the main branch",
                  conflicts=conflicts)
        return None
    head = sync_commit(tree, pin, main_sha, branch, below_number)
    code, out = common.run_piece("pr-retarget", [str(number), "--base", args.base, "--from", below_branch,
                                                 "--apply"] + repo_options(args))
    if code != common.OK:
        log.event("not-merged", number=number, head=pin, reason="it could not be pointed at the main branch",
                  detail=common.read_records(out.splitlines()))
        return None
    push_argv = [str(number), "--apply"] + repo_options(args)
    if args.push_url:
        push_argv += ["--push-url", args.push_url]
    try:
        with worktree.temporary_worktree(head, prefix="stacked-merge-") as tree_folder:
            code, out = common.run_piece("pr-push-fixes", push_argv + ["--worktree", tree_folder])
        refusal = common.read_records(out.splitlines())[0].get("reason") if code != common.OK else None
    except common.ToolError as error:   # git rejected the push: the branch moved meanwhile
        code, refusal = common.NO, str(error)
    if code != common.OK:
        log.event("not-merged", number=number, head=pin, reason=f"the push was refused: {refusal}")
        return None
    if not flow.wait_for_pull_head(number, head, repo_options(args), args.head_wait):
        log.event("not-merged", number=number, head=pin, reason=f"GitHub did not show {head[:12]} in time")
        return None
    log.event("synced", number=number, pin=pin, new_head=head, main=main_sha)
    return head


def run_stack(args, log, cars, pulls):
    """Steps 3 and 4. Returns the numbers merged."""
    merged = []
    for index, (number, pin) in enumerate(cars):
        head, note = pin, None
        if index > 0:
            below_number, below_pin = cars[index - 1]
            head = sync_and_push(args, log, number, pin, pulls[index]["branch"],
                                 (below_number, below_pin, pulls[index - 1]["branch"]))
            if head is None:
                break
            note = (f"Merged as part of a stack, after #{below_number}: the reviewed head {pin[:12]} plus "
                    f"a merge of the main branch ({head[:12]}), nothing else.")
        if not wait_and_merge(args, log, number, head, note):
            break
        merged.append(number)
    return merged


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("cars", nargs="+", metavar="NUMBER@SHA")
    parser.add_argument("--stamps", required=True, metavar="DIR")
    parser.add_argument("--base", default="main", metavar="NAME")
    parser.add_argument("--remote", default="origin", metavar="NAME")
    parser.add_argument("--method", choices=("squash", "merge", "rebase"), default="squash")
    parser.add_argument("--log", metavar="FILE")
    parser.add_argument("--lock-wait", type=int, default=3600, metavar="SECONDS")
    parser.add_argument("--lock-dir", metavar="DIR")
    parser.add_argument("--head-wait", type=float, default=120, metavar="SECONDS")
    parser.add_argument("--push-url", metavar="URL")
    parser.add_argument("--allow-red-file", metavar="FILE")
    parser.add_argument("--ci-args", metavar="TEXT")
    parser.add_argument("--repo", metavar="OWNER/NAME")
    common.add_apply_option(parser, "take the lock, merge, retarget and push")
    args = parser.parse_args()
    cars = parse_cars(parser, args.cars)
    log = flow.EventLog("stacked-merge", args.log if args.apply else None)
    pulls = check_stack(args, log, cars)
    if pulls is None:
        return common.NO
    if not args.apply:
        clean = simulate(args, log, cars)
        log.event("dry-run", stack=[number for number, _ in cars], clean=clean,
                  note="simulated locally; nothing was pushed, retargeted or merged")
        return common.OK if clean else common.NO
    code, out = common.run_piece("lock-take", [LOCK_NAME, "--wait", str(args.lock_wait), "--note",
                                               f"stacked-merge of #{cars[0][0]}", "--format", "text",
                                               "--apply"] + lock_options(args))
    if code != common.OK:
        log.event("lock-busy", waited_seconds=args.lock_wait)
        return common.NOT_YET
    lock_id = out.strip()
    log.event("lock-taken")
    merged = []
    try:
        fetch(args, cars)   # every pin must be here to compute the merges above the bottom
        merged = run_stack(args, log, cars, pulls)
    finally:
        common.run_piece("lock-release", [LOCK_NAME, "--id", lock_id, "--apply"] + lock_options(args))
        log.event("lock-released")
    left = [number for number, _ in cars if number not in merged]
    if left:
        log.event("stopped", merged=merged, not_merged=left)
        return common.NO
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
