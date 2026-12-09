#!/usr/bin/env python3
"""pr-sync: bring a pull request's branch up to date by merging the main branch into it, in a
worktree you name. Conflicts in append-only files (changelogs, roadmaps) are resolved by keeping
both sides; any other conflict is refused and nothing changes. A dry run unless you add --apply.

What it does
  In the worktree (which must be on a branch, with no uncommitted changes to tracked files):
  1. If --fetch is given, fetches the base branch first (git fetch REMOTE BRANCH).
  2. If the branch already contains the base, says so and stops.
  3. Asks git what the merge would do, without touching any file (git merge-tree): which files
     would conflict.
  4. Sorts the conflicts: append-only files by name (see keep-both-sides; --allow adds patterns)
     can be resolved by keeping both sides; every other conflict is refused, and then nothing is
     merged, with or without --apply.
  5. With --apply: merges the base (pinned to the commit seen in step 2), runs keep-both-sides on
     the conflicted append-only files, checks that no conflict is left, and commits the merge.
  It prints one record:
  {"worktree", "branch", "base", "base_sha", "head", "behind", "conflicts", "keep_both", "refused",
   "action": "up-to-date" | "would-merge" | "merged" | "refused", "new_head", "dry_run"}
  It never pushes: run the pre-push recipe, then push the branch yourself.

Why
  A merge script once did two jobs: sync a pull request with the main branch, then merge it. When
  only the first job was needed, it had to be cut out of the script by hand, in the middle of the
  night. Syncing is its own job: it is how a stale pull request gets a fresh CI run on today's base,
  and how a changelog conflict gets fixed without a person, while a conflict in code still goes to
  a person.

Usage
  pr-sync.py --worktree ../work/topic                         dry run against origin/main
  pr-sync.py --worktree ../work/topic --fetch --apply         fetch origin main, merge, commit
  pr-sync.py --worktree ../work/topic --base upstream/develop --allow "credits.md" --apply

Options
  --worktree DIR    the checkout of the pull request's branch (required; nothing else is touched).
  --base REF        what to merge in (default: origin/main).
  --fetch           fetch the base first. The base must then be REMOTE/BRANCH. This updates the
                    remote-tracking branch even in a dry run; it is the only change a dry run makes.
  --allow PATTERN   one more file-name pattern that counts as append-only (repeat).
  --migration-marker TEXT  passed to keep-both-sides: a line that says a file's format was migrated.
                    keep-both-sides also refuses a side that removed many of the base's lines; then
                    the merge is undone and the record is "refused", naming the file and the
                    append-only-format-migration piece to use instead.

Reads: the worktree's git history. Changes (only with --apply): the worktree (a merge commit on its
branch). With --fetch: the remote-tracking branch of the base.
Calls: git (merge-tree needs git 2.38 or newer), and keep-both-sides. Network only with --fetch.
Exit codes: 0 up to date, merged, or would merge; 1 refused (a conflict that is not append-only, a
dirty worktree, no branch checked out); 2 bad command line; 4 git failed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402
from lib.appendonly import is_allowed  # noqa: E402  (the same rule keep-both-sides applies)


def git(worktree, *args, allowed_codes=(0,)):
    """Run git inside the worktree and return its output."""
    return common.run(["git", "-C", worktree] + list(args), allowed_codes=allowed_codes)


def why_not_ready(worktree):
    """The reason the worktree cannot be synced now, or None. Checked before anything else."""
    if not git(worktree, "symbolic-ref", "-q", "--short", "HEAD", allowed_codes=(0, 1)).strip():
        return "no branch is checked out (detached HEAD)"
    if git(worktree, "rev-parse", "-q", "--verify", "MERGE_HEAD", allowed_codes=(0, 1)).strip():
        return "a merge is already in progress"
    if git(worktree, "status", "--porcelain", "--untracked-files=no").strip():
        return "it has uncommitted changes to tracked files"
    return None


def fetch_base(worktree, base):
    """git fetch REMOTE BRANCH, for a base written as REMOTE/BRANCH."""
    remote, _, branch = base.partition("/")
    if not branch:
        raise common.ToolError(f"--fetch needs a base like origin/main, not '{base}'")
    git(worktree, "fetch", "--quiet", remote, branch)


def preview_conflicts(worktree, base_sha):
    """The files a merge of base_sha into HEAD would leave conflicted, without touching any file."""
    # Exit code 1 means "there are conflicts"; the first line is a tree id, then one name per line.
    out = git(worktree, "merge-tree", "--write-tree", "--name-only", "--no-messages", "HEAD", base_sha,
              allowed_codes=(0, 1))
    names = [line for line in out.splitlines()[1:] if line.strip()]
    return sorted(set(names))


class Refused(Exception):
    """keep-both-sides refused a file (its format changed on one side): the merge is undone."""


def merge_and_resolve(worktree, base, base_sha, branch, conflicts, allow, markers=()):
    """Merge, keep both sides in the append-only files, commit. Returns the new head."""
    message = f"Merge {base} ({base_sha[:12]}) into {branch}"
    git(worktree, "merge", "--no-ff", "--no-edit", "-m", message, base_sha, allowed_codes=(0, 1))
    left = sorted(git(worktree, "diff", "--name-only", "--diff-filter=U").splitlines())
    if left != conflicts:
        # The merge did something the preview did not foresee: undo it rather than guess.
        git(worktree, "merge", "--abort")
        raise common.ToolError(f"the merge conflicted in {left}, not in {conflicts} as foreseen; "
                               "nothing was changed")
    if conflicts:
        args = [os.path.join(worktree, name) for name in conflicts] + ["--apply"]
        for pattern in allow:
            args += ["--allow", pattern]
        for marker in markers:
            args += ["--migration-marker", marker]
        code, out = common.run_piece("keep-both-sides", args)
        if code != common.OK:
            git(worktree, "merge", "--abort")
            reasons = [line for line in out.splitlines() if ": refused, " in line]
            raise Refused("; ".join(reasons) or "keep-both-sides could not resolve every file")
        git(worktree, "add", "--", *conflicts)
        git(worktree, "commit", "--quiet", "--no-edit")
    return git(worktree, "rev-parse", "HEAD").strip()


def sync(args):
    """The whole job; returns the record to print."""
    worktree = os.path.abspath(args.worktree)
    record = {"worktree": worktree, "branch": None, "base": args.base, "base_sha": None, "head": None,
              "behind": 0, "conflicts": [], "keep_both": [], "refused": [], "action": None,
              "new_head": None, "dry_run": not args.apply}
    reason = why_not_ready(worktree)
    if reason:
        record.update(action="refused", reason=f"the worktree is not ready: {reason}")
        return record
    if args.fetch:
        fetch_base(worktree, args.base)
    record["branch"] = git(worktree, "symbolic-ref", "--short", "HEAD").strip()
    record["head"] = git(worktree, "rev-parse", "HEAD").strip()
    record["base_sha"] = git(worktree, "rev-parse", "--verify", args.base + "^{commit}").strip()
    record["behind"] = int(git(worktree, "rev-list", "--count", f"HEAD..{record['base_sha']}").strip())
    if record["behind"] == 0:
        record.update(action="up-to-date", new_head=record["head"])
        return record
    conflicts = preview_conflicts(worktree, record["base_sha"])
    record["conflicts"] = conflicts
    record["keep_both"] = [name for name in conflicts if is_allowed(name, args.allow)]
    record["refused"] = [name for name in conflicts if not is_allowed(name, args.allow)]
    if record["refused"]:
        record.update(action="refused", reason="a conflict that is not in an append-only file needs a person")
        return record
    if not args.apply:
        record["action"] = "would-merge"
        return record
    try:
        record["new_head"] = merge_and_resolve(worktree, args.base, record["base_sha"], record["branch"],
                                               conflicts, args.allow, args.migration_marker)
    except Refused as refusal:
        record.update(action="refused", reason=f"keep-both-sides refused (the merge was undone): {refusal}")
        return record
    record["action"] = "merged"
    return record


def as_text(record):
    """One line for people."""
    where = f"{record['branch'] or record['worktree']}"
    if record["action"] == "refused":
        extra = f" ({', '.join(record['refused'])})" if record["refused"] else ""
        return f"{where}: refused, {record['reason']}{extra}"
    if record["action"] == "up-to-date":
        return f"{where}: already contains {record['base']} ({record['base_sha'][:12]})"
    kept = f"; keeping both sides in {', '.join(record['keep_both'])}" if record["keep_both"] else ""
    if record["action"] == "would-merge":
        return (f"{where}: would merge {record['base']} ({record['base_sha'][:12]}, "
                f"{record['behind']} commit(s) behind){kept}. Add --apply to merge.")
    return f"{where}: merged {record['base']} ({record['base_sha'][:12]}){kept}; new head {record['new_head'][:12]}"


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--worktree", required=True, metavar="DIR")
    parser.add_argument("--base", default="origin/main", metavar="REF")
    parser.add_argument("--fetch", action="store_true", help="fetch the base (REMOTE/BRANCH) first")
    parser.add_argument("--allow", action="append", default=[], metavar="PATTERN")
    parser.add_argument("--migration-marker", action="append", default=[], metavar="TEXT")
    common.add_format_option(parser)
    common.add_apply_option(parser, "merge and commit in the worktree")
    args = parser.parse_args()
    record = sync(args)
    if args.format == "text":
        print(as_text(record))
    else:
        common.write_record(record)
    return common.NO if record["action"] == "refused" else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
