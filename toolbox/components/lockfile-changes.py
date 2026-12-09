#!/usr/bin/env python3
"""lockfile-changes: what moved in the lock files between two commits, package by package.

What it does
  Finds the lock files that changed between BASE and HEAD (git diff), reads both versions of each
  (git show), and prints one record per package whose versions changed:
  {"file": "Cargo.lock", "name": "serde", "old": "1.0.1", "new": "1.0.2", "change": "upgraded"}
  "change" is upgraded, downgraded, changed (versions that do not compare as numbers), added (old is
  null) or removed (new is null). A package can be in a lock file at several versions at once;
  only the versions that came or went are reported, paired when exactly one went and one came.
  Lock files it reads: Cargo.lock, uv.lock and poetry.lock (TOML [[package]] blocks),
  package-lock.json (versions 1 to 3) and go.sum. Others are listed once with "change": "unread".
  --format text prints "file: name old -> new" lines; --format changelog prints one line ready for
  a changelog: "- Dependencies: serde 1.0.1 -> 1.0.2, rand 0.8.5 -> 0.9.0 (#123)" (see --template).

Why
  A bot's pull request says "Bump one package from 1.2 to 1.3", and its lock file moves twenty
  others with it. One of those twenty once added a call to a system function an older operating
  system lacks, and the release broke there. Reviewing a bump starts with the whole list of what
  moved, read from the lock file itself, never from the pull request's title.

Usage
  lockfile-changes.py origin/main HEAD
  lockfile-changes.py origin/main refs/pull/123/head --format text
  lockfile-changes.py BASE HEAD --format changelog --number 123

Options
  BASE HEAD         two commits (or anything git can resolve to one) in the current checkout.
  -C DIR            the checkout (default: the current folder).
  --template TEXT   the changelog line; {moves} is the list, {number} the --number
                    (default "- Dependencies: {moves} (#{number})", or without " (#{number})").
  --number N        the pull request's number, for the changelog line.
  --max N           how many moves the changelog line names before "and K more" (default 6).

Reads: the two commits' lock files through git. Changes nothing. Calls: git. No network.
Exit codes: 0 done (also when nothing moved), 2 bad command line, 4 git failed.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

TOML_LOCKS = ("Cargo.lock", "uv.lock", "poetry.lock")
OTHER_LOCKS = ("package-lock.json", "go.sum")
UNREAD_LOCKS = ("yarn.lock", "pnpm-lock.yaml", "Gemfile.lock", "composer.lock", "Pipfile.lock",
                "packages.lock.json", "gradle.lockfile", "flake.lock", "mix.lock", "pubspec.lock")


def git(folder, *args, allowed_codes=(0,)):
    return common.run(["git", "-C", folder] + list(args), allowed_codes=allowed_codes)


def toml_packages(text):
    """{name: {versions}} from [[package]] blocks: their top-level name = and version = lines.
    Lines inside nested tables or inline tables are indented or start with "{", so never match."""
    packages, current, in_package = {}, {}, False

    def flush():
        if current.get("name") and current.get("version"):
            packages.setdefault(current["name"], set()).add(current["version"])

    for line in text.splitlines():
        if line.startswith("["):
            flush()
            current, in_package = {}, line.strip() == "[[package]]"
            continue
        match = re.match(r'^(name|version) = "([^"]*)"\s*$', line)
        if in_package and match:
            current[match.group(1)] = match.group(2)
    flush()
    return packages


def npm_packages(text):
    """{name: {versions}} from package-lock.json: "packages" (v2, v3) or "dependencies" (v1)."""
    data = json.loads(text) if text.strip() else {}
    packages = {}
    for path, info in (data.get("packages") or {}).items():
        if path and "version" in info:   # "" is the project itself
            packages.setdefault(path.rsplit("node_modules/", 1)[-1], set()).add(info["version"])
    if not data.get("packages"):
        stack = list((data.get("dependencies") or {}).items())
        while stack:
            name, info = stack.pop()
            if "version" in info:
                packages.setdefault(name, set()).add(info["version"])
            stack.extend((info.get("dependencies") or {}).items())
    return packages


def go_packages(text):
    """{module: {versions}} from go.sum lines "module version[/go.mod] hash"."""
    packages = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 3:
            packages.setdefault(parts[0], set()).add(parts[1].split("/go.mod")[0])
    return packages


def parser_for(path):
    name = os.path.basename(path)
    if name in TOML_LOCKS:
        return toml_packages
    if name == "package-lock.json":
        return npm_packages
    if name == "go.sum":
        return go_packages
    return None


def version_key(version):
    """A version as a tuple to compare: numbers as numbers. None when a part is not a plain number."""
    parts = re.split(r"[.+-]", version.lstrip("v"))
    try:
        return tuple(int(part) for part in parts)
    except ValueError:
        return None


def moves(path, old, new):
    """The records of one lock file, from its two {name: {versions}} maps."""
    records = []
    for name in sorted(set(old) | set(new)):
        went = sorted(old.get(name, set()) - new.get(name, set()))
        came = sorted(new.get(name, set()) - old.get(name, set()))
        if len(went) == 1 and len(came) == 1:
            before, after = version_key(went[0]), version_key(came[0])
            change = "changed" if before is None or after is None else ("upgraded" if after > before else "downgraded")
            records.append({"file": path, "name": name, "old": went[0], "new": came[0], "change": change})
            continue
        records += [{"file": path, "name": name, "old": None, "new": v, "change": "added"} for v in came]
        records += [{"file": path, "name": name, "old": v, "new": None, "change": "removed"} for v in went]
    return records


def show(folder, commit, path):
    """A file's text at a commit; empty when it does not exist there."""
    return git(folder, "show", f"{commit}:{path}", allowed_codes=(0, 128))


def changes(folder, base, head):
    """Every record, lock file by lock file."""
    names = git(folder, "diff", "--name-only", base, head).splitlines()
    records = []
    for path in names:
        basename = os.path.basename(path)
        read = parser_for(path)
        if read:
            records += moves(path, read(show(folder, base, path)), read(show(folder, head, path)))
        elif basename in UNREAD_LOCKS:
            records.append({"file": path, "name": None, "old": None, "new": None, "change": "unread"})
    return records


def describe(record):
    if record["change"] == "added":
        return f"{record['name']} {record['new']} (new)"
    if record["change"] == "removed":
        return f"{record['name']} {record['old']} (removed)"
    return f"{record['name']} {record['old']} -> {record['new']}"


def changelog_line(records, template, number, most):
    named = [record for record in records if record["name"]]
    seen, items = set(), []
    for record in named:     # the same move in two lock files is named once
        if describe(record) not in seen:
            seen.add(describe(record))
            items.append(describe(record))
    text = ", ".join(items[:most]) or "lock file refreshed"
    if len(items) > most:
        text += f" and {len(items) - most} more"
    if template is None:
        template = "- Dependencies: {moves} (#{number})" if number else "- Dependencies: {moves}"
    return template.replace("{moves}", text).replace("{number}", str(number or ""))


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("base", metavar="BASE")
    parser.add_argument("head", metavar="HEAD")
    parser.add_argument("-C", dest="folder", default=".", metavar="DIR")
    parser.add_argument("--template", metavar="TEXT")
    parser.add_argument("--number", type=int, metavar="N")
    parser.add_argument("--max", type=int, default=6, metavar="N")
    parser.add_argument("--format", choices=("jsonl", "text", "changelog"), default="jsonl",
                        help="jsonl (default), text, or changelog: one line ready for a changelog")
    args = parser.parse_args()
    records = changes(os.path.abspath(args.folder), args.base, args.head)
    if args.format == "changelog":
        if records:
            print(changelog_line(records, args.template, args.number, args.max))
        else:   # no line at all: a changelog entry for a change that moved nothing would mislead
            print("no lock file changed: no changelog line", file=sys.stderr)
    elif args.format == "text":
        if not records:
            print("no lock file changed")
        for record in records:
            what = "changed, not read by this piece" if record["change"] == "unread" else describe(record)
            print(f"{record['file']}: {what}")
    else:
        for record in records:
            common.write_record(record)
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
