#!/usr/bin/env python3
"""install: put the kit into a repository, without overwriting anything that is already there.

What it does
  Copies the guard and stop hooks into <repo>/.claude/hooks/, and the project templates (settings
  with deny rules and hooks, guard config, check script, CI workflow, CODEOWNERS, REVIEW.md, the
  verify skill) to the same paths in <repo>. A file that already exists is never overwritten: it is
  listed, so you merge it by hand (a settings file especially: its deny rules apply at once).

Usage
  python3 kit/install.py /path/to/repo            dry run: what would be copied, what exists
  python3 kit/install.py /path/to/repo --apply    copy

After installing: fill in scripts/check.sh, REVIEW.md's first line, CODEOWNERS' owner and the verify
skill; then require the "check" job and code-owner review in the branch rules (see enforcement.md).
Exit codes: 0 done, 2 bad command line. Changes nothing without --apply. No network.
"""
import argparse
import os
import shutil
import sys

KIT = os.path.dirname(os.path.abspath(__file__))


def plan(repo):
    items = []
    for name in ("guard.py", "on_stop.py"):
        items.append((os.path.join(KIT, "hooks", name), os.path.join(repo, ".claude", "hooks", name)))
    base = os.path.join(KIT, "project")
    for folder, _, files in os.walk(base):
        for f in files:
            src = os.path.join(folder, f)
            items.append((src, os.path.join(repo, os.path.relpath(src, base))))
    return sorted(items, key=lambda x: x[1])


def main(argv=None):
    ap = argparse.ArgumentParser(description="Put the kit into a repository.")
    ap.add_argument("repo")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    repo = os.path.abspath(a.repo)
    if not os.path.isdir(os.path.join(repo, ".git")) and not os.path.isfile(os.path.join(repo, ".git")):
        print(f"{repo} is not a git checkout", file=sys.stderr)
        return 2
    copied, kept = 0, []
    for src, dst in plan(repo):
        rel = os.path.relpath(dst, repo).replace("\\", "/")
        if os.path.exists(dst):
            kept.append(rel)
            continue
        print(("copy  " if a.apply else "would copy  ") + rel)
        if a.apply:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
        copied += 1
    for rel in kept:
        print(f"exists, merge by hand: {rel}")
    print(f"{copied} file(s) {'copied' if a.apply else 'to copy'}, {len(kept)} already there.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
