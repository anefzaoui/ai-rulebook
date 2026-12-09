"""worktree: temporary git worktrees, and running a project's own check inside one.

- temporary_worktree: a worktree of the current checkout at one commit, in a new temporary folder,
  always removed afterwards (with its local branch, if one was made for it).
- run_check_in_tree: run a check command inside such a tree, with the base branch's copy of the
  check's own files, so a pull request cannot change the check that judges it.

Shared by the merge-train flow (its pre-check), the check-in-tree component, the sync step of the
merge-line flow and the stacked-merge flow. Nothing here reads environment variables; git is the only
command it runs besides the check you give it.
"""
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile

from lib import common


def git(folder, *args, allowed_codes=(0,)):
    """git inside `folder` (a checkout or a worktree)."""
    return common.run(["git", "-C", folder] + list(args), allowed_codes=allowed_codes)


@contextlib.contextmanager
def temporary_worktree(commit, branch=None, prefix="toolbox-tree-", repo=None):
    """A worktree of `repo` (default: the current folder's checkout) at `commit`.

    With `branch`, the worktree is on a new local branch of that name (forced to `commit`), which is
    deleted afterwards; without, it is detached. The folder and the worktree are always removed.
    """
    repo = repo or os.getcwd()
    folder = tempfile.mkdtemp(prefix=prefix)
    tree = os.path.join(folder, "tree")
    try:
        if branch:
            git(repo, "worktree", "add", "--quiet", "-B", branch, tree, commit)
        else:
            git(repo, "worktree", "add", "--quiet", "--detach", tree, commit)
        yield tree
    finally:
        git(repo, "worktree", "remove", "--force", tree, allowed_codes=(0, 128))
        if branch:
            git(repo, "branch", "-D", branch, allowed_codes=(0, 1))
        shutil.rmtree(folder, ignore_errors=True)


def run_command(argv, cwd, env=None):
    """Run a check command in `cwd`, never through a shell; return (exit code, output).
    "{python}" in argv stands for the Python running this code; `env` adds variables."""
    argv = [sys.executable if part == "{python}" else part for part in argv]
    full_env = dict(os.environ, **env) if env else None
    try:
        done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=False, env=full_env)
    except FileNotFoundError:
        raise common.ToolError(f"'{argv[0]}' was not found")
    return done.returncode, done.stdout + done.stderr


def run_check_in_tree(head, base_sha, argv, check_files, repo=None):
    """Run `argv` inside a temporary worktree at `head`; return a record of what happened.

    If the commits between `base_sha` and `head` changed any of `check_files` (git paths; a folder
    ends in "/"), the base's copy of those files is put into the tree for the run: the check that
    runs is the one the base branch has, never one a pull request edited.
    """
    with temporary_worktree(head, prefix="toolbox-check-", repo=repo) as tree:
        return run_check_in_folder(tree, head, base_sha, argv, check_files)


def run_check_in_folder(tree, head, base_sha, argv, check_files, env=None):
    """The same check in a tree that already exists (the merge line's checkout, with its warm build
    cache): the base's copy of the check files for the run, then the tree's own copy back."""
    changed = git(tree, "diff", "--name-only", base_sha, head, "--", *check_files).split() if check_files else []
    if changed:
        git(tree, "restore", f"--source={base_sha}", "--worktree", "--", *check_files)
    try:
        code, output = run_command(argv, tree, env)
    finally:
        if changed:
            git(tree, "restore", "--source=HEAD", "--worktree", "--", *check_files)
    return {"head": head, "check_files_from": "base" if changed else "head", "changed_by_head": changed,
            "exit_code": code, "passed": code == 0, "output": output}
