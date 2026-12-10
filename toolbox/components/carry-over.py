#!/usr/bin/env python3
"""carry-over: is a pull request's own change the same after a sync with the main branch? If it is,
the verification of the old head carries over to the new one; if not, it needs a new check.

What it does
  Takes two commits of one pull request, the head that was verified (OLD) and the head it has now
  (NEW), and the main branch (--base). For each it computes the pull request's own change: the
  diff from where it meets the main branch (git merge-base) to the commit. A sync that only merged
  main in leaves that change as it was; a sync that resolved a conflict differently, or any new
  commit of the author's, changes it.
  The two changes are compared as their changed lines: for each file, the removed and added lines
  in order, without line numbers and without the unchanged context lines around them (main moving
  code near the change shifts both, and that is not a change of this pull request). `git patch-id
  --stable` of each is reported too, for a person comparing by hand.
  When the changed lines differ, one more test: is NEW exactly git's own merge of OLD with the main
  commit it was synced with (the merge base of NEW and --base)? A merge git makes by itself, with no
  conflict, adds nothing of its own, even when the diffs differ (a branch built on another pull
  request that main has since squash-merged). Then it carries over too ("pure merge").
  Files matching --ignore (generated files a sync regenerates, append-only files whose lines a sync
  rearranges) are left out of the comparison and listed.
  One record:
  {"old": "<sha>", "new": "<sha>", "base": "<sha>", "same": true | false,
   "old_patch_id": "...", "new_patch_id": "...", "differs": ["path", ...], "ignored": ["path", ...],
   "verdict": "carried over" | "re-check needed", "reason": "..."}

Why
  A reviewed pull request was synced with main twice while it waited in the merge queue, and each
  sync asked for a new review of the same change: review time went to changes that had not changed.
  Another time a sync resolved a conflict in the pull request's own lines, and that new code was
  merged on the old review. Comparing the pull request's own change before and after tells the two
  apart, mechanically: same change, the review stands; any difference, it is checked again.

Usage
  carry-over.py OLD NEW --base origin/main
  carry-over.py OLD NEW --base origin/main --ignore 'locales/**' --ignore CHANGELOG.md --format text

Options
  OLD, NEW          the verified head and the current head (commits present in this checkout).
  --base REF        the main branch as this checkout has it (default origin/main). Fetch it first.
  --ignore PATTERN  a path pattern left out of the comparison (repeat); lib/pathmatch's patterns.

Reads: the two commits and the base, with git, in the current folder. Changes nothing.
Calls: git.
Exit codes: 0 the same change (carried over), 1 it differs (re-check needed), 2 bad command line,
4 git failed (a commit is not in this checkout: fetch it first).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common, stack  # noqa: E402
from lib.difflines import changed_lines  # noqa: E402
from lib.pathmatch import matches_any  # noqa: E402


def git(*args, cwd=None):
    return common.run(["git"] + list(args), cwd=cwd)


def own_diff(commit, base, cwd=None):
    """The pull request's own change at `commit`: the diff from its merge base with `base`."""
    fork = git("merge-base", commit, base, cwd=cwd).strip()
    return fork, git("diff", "--no-color", "--no-ext-diff", "--no-renames", "--full-index", fork, commit, cwd=cwd)


def patch_id(diff_text, cwd=None):
    if not diff_text.strip():
        return ""
    out = common.run(["git", "patch-id", "--stable"], stdin_text=diff_text, cwd=cwd)
    return out.split()[0] if out.strip() else ""


def compare(old, new, base, ignore=(), cwd=None):
    """The record described in the docstring."""
    base_sha = git("rev-parse", "--verify", base + "^{commit}", cwd=cwd).strip()
    _, old_diff = own_diff(old, base_sha, cwd)
    _, new_diff = own_diff(new, base_sha, cwd)
    old_files, new_files = changed_lines(old_diff), changed_lines(new_diff)
    ignored = sorted(path for path in set(old_files) | set(new_files) if matches_any(path, ignore))
    differs = sorted(path for path in set(old_files) | set(new_files)
                     if path not in ignored and old_files.get(path) != new_files.get(path))
    record = {"old": old, "new": new, "base": base_sha, "same": not differs,
              "old_patch_id": patch_id(old_diff, cwd), "new_patch_id": patch_id(new_diff, cwd),
              "differs": differs, "ignored": ignored}
    if differs and pure_merge(old, new, base_sha, ignore, cwd):
        record.update(same=True, pure_merge=True, differs=[])
        differs = []
    if differs:
        record.update(verdict="re-check needed",
                      reason=f"its own change differs in {', '.join(differs[:5])}"
                             + (f" and {len(differs) - 5} more" if len(differs) > 5 else ""))
    else:
        record.update(verdict="carried over",
                      reason=("the new head is git's own merge of main into the old head, nothing more"
                              if record.get("pure_merge") else "its own change is the same") + (f" ({len(ignored)} ignored file(s) left out)" if ignored else ""))
    return record


def pure_merge(old, new, base_sha, ignore, cwd=None):
    """Whether NEW's tree is git's own clean merge of OLD with the main commit NEW was synced with,
    apart from ignored files."""
    synced_with = git("merge-base", new, base_sha, cwd=cwd).strip()
    tree, conflicts = stack.merge_tree(old, synced_with, folder=cwd)
    if tree is None:
        return False
    names = git("diff", "--name-only", "--no-renames", tree, new, cwd=cwd).split()
    return all(matches_any(name, ignore) for name in names)


def as_text(record):
    return (f"{record['old'][:12]} -> {record['new'][:12]}: {record['verdict'].upper()}: {record['reason']}"
            f" (patch-id {record['old_patch_id'][:12] or '-'} / {record['new_patch_id'][:12] or '-'})")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("old", metavar="OLD")
    parser.add_argument("new", metavar="NEW")
    parser.add_argument("--base", default="origin/main", metavar="REF")
    parser.add_argument("--ignore", action="append", default=[], metavar="PATTERN")
    common.add_format_option(parser)
    args = parser.parse_args()
    record = compare(args.old, args.new, args.base, args.ignore)
    if args.format == "text":
        print(as_text(record))
    else:
        common.write_record(record)
    return common.OK if record["same"] else common.NO


if __name__ == "__main__":
    common.main_wrapper(main)
