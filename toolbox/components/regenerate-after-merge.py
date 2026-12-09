#!/usr/bin/env python3
"""regenerate-after-merge: after a merge, run the project's own generators for its generated files
(translation catalogues, lock files, indexes), stage what they changed, and report it. Runs a
generator only when its files are the main branch's own copy. A dry run unless you add --apply.

What it does
  Reads a small config (JSON) that lists the generators:
    {"generators": [
      {"name": "translations",
       "command": ["{python}", "tools/i18n/extract.py"],
       "generator_files": ["tools/i18n/"],
       "generator_from": "base",
       "generated": ["locales/*.json", "locales/template.pot"]}
    ]}
  - "command": the program and its arguments, run in the worktree, never through a shell.
    "{python}" stands for the Python running this piece.
  - "generator_files": every file the command runs (scripts, the modules they import), as git
    paths; a path ending in "/" means the whole folder.
  - "generator_from": "base" says the generator must be the base branch's copy. It is required.
  - "generated": the files the command is expected to write (* and ? as usual; "dir/" for a folder).
  For each generator, in order:
  1. Checks that the worktree's generator files are byte for byte the base branch's (git diff
     BASE HEAD -- generator_files), with no local edits. If the branch being merged changed them,
     the generator is refused: running it would run code nobody has reviewed as part of the base.
  2. With --apply: runs the command, lists the files it changed, stages the ones under "generated"
     (git add), and reports any other file it touched as "unexpected" (left as it is, not staged).
  One record per generator:
  {"name", "command", "generator_check": "same-as-base" | "changed-by-branch" | "not-from-base",
   "action": "would-run" | "ran" | "refused", "changed": [...], "unexpected": [...], "dry_run"}
  It never commits and never pushes: look at the staged changes, then commit them yourself.

Why
  Generated files (here: translation catalogues) conflict or go stale on almost every merge, and
  regenerating them by hand after each merge of a long night was easy to forget. The project's own
  generator knows how to make them. But a generator is code, and after a merge the worktree holds
  the pull request's version of it: running that would run unreviewed code on your machine. So the
  config must say the generator comes from the base branch, and the piece checks that it really is
  the base branch's copy before it runs anything.

Usage
  regenerate-after-merge.py --worktree ../work/topic --config ~/regen.json            dry run
  regenerate-after-merge.py --worktree ../work/topic --config ~/regen.json --apply
  regenerate-after-merge.py --worktree . --config-from-base tools/regen.json --base origin/main --apply

Options
  --worktree DIR            the checkout, after the merge (required). Must have no uncommitted
                            changes to tracked files.
  --config FILE             the config, from a file you trust (keep it outside the branch), or
  --config-from-base PATH   the config as the base branch has it (git show BASE:PATH), so a pull
                            request cannot change which commands run.
  --base REF                the main branch the generators must match (default: origin/main).
  --only NAME               run only this generator (repeat).

Reads: the config, the worktree's git history. Changes (only with --apply): whatever the generators
write in the worktree, and git's index (the generated files are staged).
Calls: git, and the generators' commands (only with --apply). No network of its own.
Exit codes: 0 every generator ran (or would run) and changed only its generated files; 1 a generator
was refused or touched other files; 2 bad command line; 4 git or a generator failed, or the config is
unreadable.
"""
import fnmatch
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def git(worktree, *args, allowed_codes=(0,)):
    return common.run(["git", "-C", worktree] + list(args), allowed_codes=allowed_codes)


def load_config(args, worktree):
    """The list of generators, from the trusted file or from the base branch's copy."""
    try:
        if args.config_from_base:
            text = git(worktree, "show", f"{args.base}:{args.config_from_base}")
        else:
            with open(args.config, encoding="utf-8") as handle:
                text = handle.read()
        generators = json.loads(text)["generators"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise common.ToolError(f"the config could not be read: {error}")
    for entry in generators:
        for key in ("name", "command", "generator_files", "generated"):
            if not entry.get(key):
                raise common.ToolError(f"generator {entry.get('name', '?')}: '{key}' is missing or empty")
    return generators


def matches(path, patterns):
    """Whether a repository path matches one of the patterns ("dir/" means everything under it)."""
    for pattern in patterns:
        if pattern.endswith("/") and path.startswith(pattern):
            return True
        if fnmatch.fnmatchcase(path, pattern):
            return True
    return False


def changed_paths(worktree):
    """Every path git sees as changed, staged, or new (untracked) in the worktree."""
    out = git(worktree, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    paths, items = set(), out.split("\0")
    index = 0
    while index < len(items):
        item = items[index]
        if len(item) > 3:
            paths.add(item[3:])
            if item[0] in "RC":  # a rename or copy is followed by its old path, also changed
                index += 1
                paths.add(items[index])
        index += 1
    return paths


def generator_check(worktree, base, entry):
    """same-as-base, changed-by-branch or not-from-base: may this generator run at all?"""
    if entry.get("generator_from") != "base":
        return "not-from-base"
    files = list(entry["generator_files"])
    # Committed differences between the base and this head, then edits or new files not committed.
    committed = git(worktree, "diff", "--name-only", base, "HEAD", "--", *files).strip()
    local = git(worktree, "status", "--porcelain", "--untracked-files=all", "--", *files).strip()
    return "changed-by-branch" if committed or local else "same-as-base"


def run_generator(worktree, entry):
    """Run one generator's command in the worktree; return (changed, unexpected) paths."""
    before = changed_paths(worktree)
    command = [sys.executable if part == "{python}" else part for part in entry["command"]]
    common.run(command, cwd=worktree)
    touched = sorted(changed_paths(worktree) - before)
    changed = [path for path in touched if matches(path, entry["generated"])]
    unexpected = [path for path in touched if not matches(path, entry["generated"])]
    if changed:
        git(worktree, "add", "--", *changed)
    return changed, unexpected


def regenerate(args):
    """Yield one record per generator."""
    worktree = os.path.abspath(args.worktree)
    if git(worktree, "status", "--porcelain", "--untracked-files=no").strip():
        raise common.ToolError("the worktree has uncommitted changes; commit the merge first")
    for entry in load_config(args, worktree):
        if args.only and entry["name"] not in args.only:
            continue
        record = {"name": entry["name"], "command": entry["command"],
                  "generator_check": generator_check(worktree, args.base, entry),
                  "action": None, "changed": [], "unexpected": [], "dry_run": not args.apply}
        if record["generator_check"] != "same-as-base":
            record["action"] = "refused"
        elif not args.apply:
            record["action"] = "would-run"
        else:
            record["changed"], record["unexpected"] = run_generator(worktree, entry)
            record["action"] = "ran"
        yield record


def as_text(record):
    name = record["name"]
    if record["action"] == "refused":
        why = {"not-from-base": "the config does not say \"generator_from\": \"base\"",
               "changed-by-branch": "its files differ from the base branch's copy"}[record["generator_check"]]
        return f"{name}: refused, {why}; nothing was run"
    if record["action"] == "would-run":
        return f"{name}: would run {' '.join(record['command'])} (its files are the base's own). Add --apply."
    line = f"{name}: ran; staged {len(record['changed'])} file(s)"
    if record["changed"]:
        line += ": " + ", ".join(record["changed"])
    if record["unexpected"]:
        line += f"; also touched (not staged): {', '.join(record['unexpected'])}"
    return line


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--worktree", required=True, metavar="DIR")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--config", metavar="FILE")
    source.add_argument("--config-from-base", metavar="PATH")
    parser.add_argument("--base", default="origin/main", metavar="REF")
    parser.add_argument("--only", action="append", default=[], metavar="NAME")
    common.add_format_option(parser)
    common.add_apply_option(parser, "run the generators and stage what they write")
    args = parser.parse_args()
    status = common.OK
    for record in regenerate(args):
        if record["action"] == "refused" or record["unexpected"]:
            status = common.NO
        if args.format == "text":
            print(as_text(record))
        else:
            common.write_record(record)
    return status


if __name__ == "__main__":
    common.main_wrapper(main)
