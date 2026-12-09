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
  4. Sorts the conflicts: files a resolver from --config claims, generated files (take_theirs),
     append-only files by name (see keep-both-sides; --allow adds patterns) can be resolved; every
     other conflict is refused ("code conflict, left for a human"), and then nothing is merged,
     with or without --apply.
  5. With --apply: merges the base (pinned to the commit seen in step 2), runs keep-both-sides on
     the conflicted append-only files, checks that no conflict is left, and commits the merge.
  It prints one record:
  {"worktree", "branch", "base", "base_sha", "head", "behind", "conflicts", "keep_both", "refused",
   "resolvers", "take_theirs",
   "action": "up-to-date" | "would-merge" | "merged" | "merged-not-committed" | "refused", "new_head",
   "dry_run"}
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
  --config FILE     more settings, as JSON (top level, or a "sync" section):
                    {"keep_both": ["credits.md"],       more append-only patterns, like --allow
                     "migration_markers": ["..."],      like --migration-marker
                     "take_theirs": ["po/*.po"],        generated files: a conflict takes the base's
                                                        side (regenerate them afterwards)
                     "resolvers": [{"name": "changelog", "files": ["CHANGELOG.md"],
                                    "if_exists": "changes", "command": ["{python}", "/path/fix.py"]}]}
                    A resolver claims its conflicted files when "if_exists" (optional) exists in
                    the base; its command runs in the worktree in the middle of the merge and must
                    leave those files without markers (they are then staged). Name only commands
                    you trust: they run on your machine.
  --no-commit       stop before the merge commit, with everything resolved and staged (action
                    "merged-not-committed"), so a caller can run its own steps and commit.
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
import fnmatch
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402
from lib.appendonly import is_allowed  # noqa: E402  (the same rule keep-both-sides applies)

CONFIG_KEYS = {"keep_both": [], "migration_markers": [], "take_theirs": [], "resolvers": []}


def load_config(path):
    """The sync settings from a JSON file: at its top level, or in its "sync" section (the
    merge-line flow's config can be passed as it is)."""
    if not path:
        return dict(CONFIG_KEYS)
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        raise common.ToolError(f"the config {path} could not be read: {error}")
    data = data.get("sync", data) if isinstance(data, dict) else {}
    config = {key: list(data.get(key) or default) for key, default in CONFIG_KEYS.items()}
    for resolver in config["resolvers"]:
        if not resolver.get("files") or not resolver.get("command"):
            raise common.ToolError(f"{path}: each resolver needs \"files\" and \"command\"")
    return config


def matches(name, patterns):
    """A git path against patterns: a pattern ending in "/" is a folder, others match with * and ?."""
    return any(name.startswith(pattern) if pattern.endswith("/") else fnmatch.fnmatch(name, pattern)
               for pattern in patterns)


def resolver_for(worktree, name, resolvers, base_sha):
    """The first resolver that claims a conflicted file (its "files" match, and its "if_exists" path,
    if any, exists in the base being merged in), or None."""
    for resolver in resolvers:
        if not matches(name, resolver["files"]):
            continue
        needed = resolver.get("if_exists")
        if needed and not exists_in(worktree, base_sha, needed):
            continue
        return resolver
    return None


def exists_in(worktree, commit, path):
    try:
        git(worktree, "cat-file", "-e", f"{commit}:{path}")
        return True
    except common.ToolError:
        return False


def run_resolver(worktree, resolver, files):
    """Run a resolver's command in the worktree, in the middle of the merge; it must leave its files
    without conflict markers. "{python}" is this Python, "{worktree}" the worktree."""
    argv = [sys.executable if part == "{python}" else part.replace("{worktree}", worktree)
            for part in resolver["command"]]
    done = subprocess.run(argv, cwd=worktree, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=False)
    name = resolver.get("name") or os.path.basename(str(resolver["command"][-1]))
    if done.returncode != 0:
        tail = (done.stderr or done.stdout).strip().splitlines()[-1:] or [f"exit code {done.returncode}"]
        raise Refused(f"the resolver {name} failed on {', '.join(files)}: {tail[0]}")
    return name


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


def merge_and_resolve(worktree, base, base_sha, branch, conflicts, allow, markers=(), plan=None, commit=True):
    """Merge, resolve (resolvers, take-theirs files, keep both sides in the append-only files),
    commit unless `commit` is False. Returns the new head (or HEAD, when the merge is left staged)."""
    plan = plan or {"resolve": {}, "take_theirs": []}
    message = f"Merge {base} ({base_sha[:12]}) into {branch}"
    git(worktree, "merge", "--no-ff", "--no-commit", "-m", message, base_sha, allowed_codes=(0, 1))
    left = sorted(git(worktree, "diff", "--name-only", "--diff-filter=U").splitlines())
    if left != conflicts:
        # The merge did something the preview did not foresee: undo it rather than guess.
        git(worktree, "merge", "--abort")
        raise common.ToolError(f"the merge conflicted in {left}, not in {conflicts} as foreseen; "
                               "nothing was changed")
    try:
        for name, files in plan["resolve"].items():
            resolver = files["resolver"]
            run_resolver(worktree, resolver, files["files"])
            left = [path for path in files["files"] if has_markers(worktree, path)]
            if left:
                raise Refused(f"the resolver {resolver.get('name', '')} left conflict markers in {', '.join(left)}")
            git(worktree, "add", "-A", "--", *files["files"])
        for name in plan["take_theirs"]:
            # A generated file: take the base's side (regenerate it afterwards); gone there: drop it.
            if exists_in(worktree, base_sha, name):
                git(worktree, "checkout", "--theirs", "--", name)
                git(worktree, "add", "--", name)
            else:
                git(worktree, "rm", "--quiet", "--cached", "--ignore-unmatch", "--", name)
    except Refused:
        git(worktree, "merge", "--abort")
        raise
    claimed = set(plan["take_theirs"]) | {path for entry in plan["resolve"].values() for path in entry["files"]}
    conflicts = [name for name in conflicts if name not in claimed]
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
    if commit:
        git(worktree, "commit", "--quiet", "--no-edit")
    return git(worktree, "rev-parse", "HEAD").strip()


def has_markers(worktree, path):
    full = os.path.join(worktree, path)
    if not os.path.isfile(full):
        return False
    with open(full, encoding="utf-8", errors="replace") as handle:
        return any(line.startswith(("<<<<<<< ", ">>>>>>> ")) or line.rstrip("\r\n") == "<<<<<<<"
                   for line in handle)


def sync(args):
    """The whole job; returns the record to print."""
    config = load_config(args.config)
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
    plan = {"resolve": {}, "take_theirs": []}
    for name in conflicts:
        resolver = resolver_for(worktree, name, config["resolvers"], record["base_sha"])
        if resolver:
            key = resolver.get("name") or " ".join(resolver["command"])
            plan["resolve"].setdefault(key, {"resolver": resolver, "files": []})["files"].append(name)
        elif matches(name, config["take_theirs"]):
            plan["take_theirs"].append(name)
    claimed = set(plan["take_theirs"]) | {path for entry in plan["resolve"].values() for path in entry["files"]}
    allow = args.allow + config["keep_both"]
    record["resolvers"] = {key: entry["files"] for key, entry in plan["resolve"].items()}
    record["take_theirs"] = plan["take_theirs"]
    record["keep_both"] = [name for name in conflicts if name not in claimed and is_allowed(name, allow)]
    record["refused"] = [name for name in conflicts if name not in claimed and not is_allowed(name, allow)]
    if record["refused"]:
        record.update(action="refused", reason="code conflict, left for a human: a conflict that is not in "
                                               "an append-only, generated or resolver-claimed file")
        return record
    if not args.apply:
        record["action"] = "would-merge"
        return record
    try:
        record["new_head"] = merge_and_resolve(worktree, args.base, record["base_sha"], record["branch"],
                                               conflicts, allow, args.migration_marker + config["migration_markers"],
                                               plan, commit=not args.no_commit)
    except Refused as refusal:
        record.update(action="refused", reason=f"the merge was undone: {refusal}")
        return record
    record["action"] = "merged-not-committed" if args.no_commit else "merged"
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
    parser.add_argument("--config", metavar="FILE", help="keep_both, take_theirs, resolvers, migration_markers")
    parser.add_argument("--no-commit", action="store_true", help="leave the resolved merge staged, not committed")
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
