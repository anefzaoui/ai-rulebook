"""stack: pull requests built on other pull requests ("stacks"), found and synced one way.

Shared by the stacked-merge flow (a stack given bottom first) and the merge-line flow (a queue that
may hold stacked pull requests in any order), so both detect a stack, and compute the merge that
brings a stacked pull request onto the main branch after the one below it was merged, the same way.

- refs_in_body(text): the numbers a description says it is built on ("builds on #12",
  "stacked on #12", "depends on #12", "on top of #12").
- below(pull, base_branch, branch_owner): the number of the pull request this one is stacked on, or
  None. Two signs: its base branch is not the main branch but another pull request's branch (the
  sign stacked-merge always checked), or its description names one (pr-head's "stacked_on").
- merge_tree, own_change_onto, sync_commit: the git side, unchanged from stacked-merge: the tree of
  the main branch plus this pull request's own change, computed with the pin of the pull request
  below as the merge base, so the lower one's commits (already in main as one squash commit) are not
  merged a second time; and the merge commit whose parents are the pin and the main branch.
"""
import re

from lib import common

STACK_REF = re.compile(r"(?i)\b(?:builds?|built|stacked|based|depends?|sits?)\s+(?:on\s+top\s+of|on)\s+#(\d+)"
                       r"|\bon\s+top\s+of\s+#(\d+)")


def refs_in_body(text):
    """The pull request numbers a description says this one is built on, in order, without repeats."""
    numbers = []
    for match in STACK_REF.finditer(text or ""):
        number = int(match.group(1) or match.group(2))
        if number not in numbers:
            numbers.append(number)
    return numbers


def below(pull, base_branch, branch_owner):
    """The number of the pull request `pull` (a pr-head record) is stacked on, or None.

    `branch_owner` maps a branch name to the number of the open pull request whose branch it is
    (the queue's own pull requests, or a lookup). The base branch is the stronger sign: when it is
    another pull request's branch, that pull request is the one below, whatever the text says.
    """
    if pull.get("base") and pull["base"] != base_branch:
        owner = branch_owner(pull["base"])
        if owner is not None:
            return owner
    refs = [number for number in pull.get("stacked_on") or [] if number != pull.get("number")]
    return refs[0] if refs else None


def git(*args, allowed_codes=(0,), folder=None):
    argv = ["git"] + (["-C", folder] if folder else []) + list(args)
    return common.run(argv, allowed_codes=allowed_codes).strip()


def merge_tree(ours, theirs, merge_base=None, folder=None):
    """(tree, []) for a clean merge of two commits, or (None, conflicted paths). Touches no files."""
    argv = ["merge-tree", "--write-tree", "--name-only", "--no-messages"]
    if merge_base:
        argv.append(f"--merge-base={merge_base}")
    # Exit code 1 means conflicts: the first line is a tree id either way, then one path per line.
    lines = git(*(argv + [ours, theirs]), allowed_codes=(0, 1), folder=folder).splitlines()
    conflicts = [line for line in lines[1:] if line.strip()]
    return (None, conflicts) if conflicts else (lines[0].strip(), [])


def squash_commit_of(number, main_sha, folder=None, depth=400):
    """The commit on the main branch that merged pull request `number` (GitHub's squash or merge
    commit names it: "... (#N)" at the end of its subject), or None."""
    out = git("log", f"-{depth}", "--format=%H %s", main_sha, folder=folder)
    for line in out.splitlines():
        sha, _, subject = line.partition(" ")
        if subject.rstrip().endswith(f"(#{number})"):
            return sha
    return None


def stacked_merge_base(main_sha, pin, below_number, below_pin, folder=None):
    """The merge base that brings a stacked pull request onto main after the one below was merged:
    that one's squash commit on main when it can be found (its changes then count as already there,
    whichever of its heads this branch was built on), else where this branch left the one below."""
    return (squash_commit_of(below_number, main_sha, folder=folder)
            or git("merge-base", below_pin, pin, folder=folder))


def own_change_onto(main_sha, pin, below_pin, folder=None, merge_base=None):
    """The tree of the main branch plus this pull request's own change, or (None, conflicts).

    The merge base is where this branch left the one below (git merge-base of the two pins), not
    where it left the main branch: the lower pull request's commits then count as already merged,
    which they are, as the squash commit in the main branch.
    """
    base = merge_base or git("merge-base", below_pin, pin, folder=folder)
    return merge_tree(main_sha, pin, merge_base=base, folder=folder)


def sync_commit(tree, pin, main_sha, branch, below_number, folder=None):
    """The merge commit: parents the pin (so the push is a fast-forward) and the main branch."""
    message = f"Merge the main branch into {branch} after #{below_number} was merged"
    return git("commit-tree", tree, "-p", pin, "-p", main_sha, "-m", message, folder=folder)
