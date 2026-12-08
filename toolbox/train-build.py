#!/usr/bin/env python3
"""train-build: build one combined branch (a "merge train") from several pull requests' heads, and
record exactly which heads it holds. Pushes only with --apply.

What it does
  In a temporary worktree of the current checkout, starting from the base branch, it merges each
  pull request's head in turn:
  - a pull request that is not open, or whose head moved from the pin you gave (123@<sha>), is left out;
  - a merge without conflicts goes in;
  - conflicts only in append-only files (CHANGELOG, ROADMAP, ... see keep-both-sides) are resolved
    by keeping both sides, and the pull request goes in;
  - any other conflict leaves that pull request out, and the next one is tried.
  It prints one record per pull request, {"number", "head", "held": true|false, "reason"}, then one
  record for the train: {"train": BRANCH, "base": ..., "base_sha": ..., "head": <train head>,
  "held": [numbers]}. Save that output: it is the only true list of what the train holds.
  Without --apply the worktree is thrown away and nothing is pushed. With --apply, the train's head
  is pushed to BRANCH (force: the train branch is rebuilt from scratch each time and belongs to the
  train). The temporary worktree is always removed, even after an error.

Why
  Merging many reviewed pull requests one at a time costs a full CI round each, and every merge moves
  the base under the next one. A train tests them together in one CI run, then each is merged on its
  own at its pinned head. The lesson that shaped this piece: the build step left some pull requests
  out of the train, but the merge step was handed the original list and would have merged pull
  requests no run had tested. So the build writes down what it actually holds, and the merge step
  (train-holds, then merge-at-commit) reads that and nothing else.

Usage (run inside a clean checkout of the repository; "origin" must be GitHub)
  train-build.py 121 122@<sha> 125 --branch merge-train                  dry run: who would go in
  train-build.py 121 122@<sha> 125 --branch merge-train --apply > train.jsonl
  train-build.py 121 122 --branch merge-train --keep-both "credits.md" --base develop --apply

Options
  NUMBER or NUMBER@SHA   pull requests in merge order; with @SHA, only that exact head is accepted.
  --branch NAME          the train branch to push to. Never the base, never main, master or trunk.
  --base NAME            the base branch (default: main).
  --keep-both PATTERN    one more file-name pattern resolved by keeping both sides (repeat).

Reads: the pull requests through GitHub's API; the base and the heads through git fetch.
Changes: a temporary worktree (removed at the end); with --apply, the remote train branch.
Never: the current folder's files, branch or index.
Calls: git, gh, and keep-both-sides.
Exit codes: 0 the train holds at least one pull request, 1 it holds none, 2 bad command line,
4 git or gh failed.
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

PROTECTED_BRANCHES = {"main", "master", "trunk", "develop", "release"}


def git(worktree, *args, allowed_codes=(0,)):
    """Run git inside the temporary worktree."""
    return common.run(["git", "-C", worktree] + list(args), allowed_codes=allowed_codes)


def parse_request(text):
    """"123" or "123@<sha>" -> (123, "<sha>" or None)."""
    number, _, pin = text.partition("@")
    if not number.isdigit() or (pin and len(pin) < 7):
        raise common.ToolError(f'"{text}": expected NUMBER or NUMBER@SHA (7+ hex digits)')
    return int(number), pin.lower() or None


def why_left_out(pull, pin):
    if pull.get("merged_at") or pull["state"] != "open":
        return "not open"
    if pin and not pull["head"]["sha"].startswith(pin):
        return f"head moved from the pin {pin[:12]} to {pull['head']['sha'][:12]}"
    return None


def resolve_append_only(worktree, conflicted, extra_patterns):
    """Keep both sides in append-only files; True if every conflict was resolved that way."""
    args = [os.path.join(worktree, name) for name in conflicted] + ["--apply"]
    for pattern in extra_patterns:
        args += ["--allow", pattern]
    code, _ = common.run_piece("keep-both-sides", args)
    if code != common.OK:
        return False
    git(worktree, "add", "--", *conflicted)
    return True


def merge_one(worktree, number, sha, extra_patterns):
    """Merge one head into the train. Returns None on success, or the reason it was left out."""
    # The head's commit, fetched by its SHA: no branch or FETCH_HEAD of anyone else is touched.
    git(worktree, "fetch", "--quiet", "--no-write-fetch-head", "origin", f"refs/pull/{number}/head")
    try:
        git(worktree, "cat-file", "-e", f"{sha}^{{commit}}")
    except common.ToolError:
        return f"its head {sha[:12]} could not be fetched (it moved while the train was built)"
    git(worktree, "merge", "--no-ff", "--no-edit", "-m", f"train: #{number}", sha,
        allowed_codes=(0, 1, 128))  # 1: conflicts; 128: git refused (judged below by the history)
    conflicted = git(worktree, "diff", "--name-only", "--diff-filter=U").split()
    if conflicted and resolve_append_only(worktree, conflicted, extra_patterns):
        git(worktree, "commit", "--quiet", "--no-edit")
    if is_inside_train(worktree, sha):
        return None
    # Not in the train: a conflict that needs a person, or git refused the merge for another reason
    # (exit code 128, e.g. unrelated histories). Undo any half-done merge.
    if git(worktree, "rev-parse", "-q", "--verify", "MERGE_HEAD", allowed_codes=(0, 1)).strip():
        git(worktree, "merge", "--abort")
    if conflicted:
        return "conflict in " + ", ".join(conflicted[:5])
    return "git did not merge it (no conflict: see git's message by merging it by hand)"


def is_inside_train(worktree, sha):
    """Whether the commit is now part of the train's history. Exit codes and "CONFLICT" messages
    can mislead; the history can't: a head that was merged is its own merge base with HEAD."""
    base = git(worktree, "merge-base", sha, "HEAD", allowed_codes=(0, 1)).strip()
    return base == sha


def build(worktree, requests, args):
    """Merge every request into the worktree; returns the per-pull-request records."""
    results = []
    for number, pin in requests:
        pull = common.gh_api(f"repos/{args.repo}/pulls/{number}")
        sha = pull["head"]["sha"]
        reason = why_left_out(pull, pin) or merge_one(worktree, number, sha, args.keep_both)
        results.append({"number": number, "head": sha, "held": reason is None, "reason": reason or "merged in"})
        print(f"#{number}: {'in' if reason is None else 'OUT, ' + reason}", file=sys.stderr)
    return results


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("requests", nargs="+", metavar="NUMBER[@SHA]")
    parser.add_argument("--branch", required=True)
    parser.add_argument("--base", default="main")
    parser.add_argument("--keep-both", action="append", default=[], metavar="PATTERN")
    common.add_apply_option(parser, "push the train branch")
    common.add_repo_option(parser)
    args = parser.parse_args()
    if args.branch in PROTECTED_BRANCHES | {args.base} or args.branch.startswith("refs/"):
        parser.error(f"--branch {args.branch}: a train never pushes to the base or a main branch")
    requests = [parse_request(text) for text in args.requests]
    common.run(["git", "fetch", "--quiet", "--no-write-fetch-head", "origin",
                f"+refs/heads/{args.base}:refs/remotes/origin/{args.base}"])
    folder = tempfile.mkdtemp(prefix="train-")
    worktree = os.path.join(folder, "worktree")
    try:
        common.run(["git", "worktree", "add", "--quiet", "--detach", worktree, f"origin/{args.base}"])
        base_sha = git(worktree, "rev-parse", "HEAD").strip()
        results = build(worktree, requests, args)
        train_head = git(worktree, "rev-parse", "HEAD").strip()
        held = [r["number"] for r in results if r["held"]]
        if args.apply and held:
            git(worktree, "push", "--quiet", "--force", "origin", f"HEAD:refs/heads/{args.branch}")
        verb = "pushed to" if args.apply and held else "would push to"
        print(f"train {train_head[:12]} holds {held or 'nothing'}; {verb} {args.branch}", file=sys.stderr)
    finally:
        # Always remove the temporary worktree, even after an error or Ctrl+C.
        common.run(["git", "worktree", "remove", "--force", worktree], allowed_codes=(0, 128))
        shutil.rmtree(folder, ignore_errors=True)
    for record in results:
        common.write_record(record)
    common.write_record({"train": args.branch, "base": args.base, "base_sha": base_sha, "head": train_head,
                         "held": held, "pushed": bool(args.apply and held)})
    return common.OK if held else common.NO


if __name__ == "__main__":
    common.main_wrapper(main)
