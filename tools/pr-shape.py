#!/usr/bin/env python3
"""pr-shape: size a change by the kind of files it touches, not by how many files it touches.

A change of two hundred files can be one code file and the rest translations, generated files and
docs. Review effort follows the logic lines; every other kind gets its own cheap check (see KINDS).
This sorts the files mechanically, so no model has to read a file list to find that out.

Input (pick one):
  pr-shape.py --gh 123 [--repo owner/name]   a GitHub pull request (needs the gh CLI)
  pr-shape.py --git main...feature           a git range, run inside the checkout
  git diff --numstat A...B | pr-shape.py     numstat lines on stdin
Options:
  --config shape.json   extra patterns per kind, tried before the built-in ones:
                        {"catalog": ["i18n/*.tsv"], "generated": ["src/gen/**"]}
  --json                machine-readable output
  --repo-root PATH      read .gitattributes there (linguist-generated / linguist-vendored)

Standard library only. No network access except through the gh CLI when --gh is used.
"""
import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
from collections import OrderedDict

# kind -> (what it needs instead of a line-by-line read)
KINDS = OrderedDict([
    ("code", "read line by line: this is the review"),
    ("tests", "read: would they fail if the feature broke?"),
    ("ci", "strict review against the base branch's rules"),
    ("build/deps", "which dependencies moved, and why"),
    ("lockfile", "which packages moved; regenerate if in doubt"),
    ("generated", "regenerate with its generator and diff; never read by hand"),
    ("catalog", "the project's translation checks (placeholders, protected rows) + spot-read a few"),
    ("docs", "read for accuracy and public-safe wording"),
    ("changelog", "read the entry"),
    ("assets", "look at them (images, fonts, media)"),
    ("vendored", "confirm the source and version; don't review the copy"),
    ("other", "look at what it is"),
])

CODE_EXT = {
    ".rs": "Rust", ".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".jsx": "JavaScript", ".go": "Go", ".java": "Java",
    ".kt": "Kotlin", ".kts": "Kotlin", ".swift": "Swift", ".c": "C", ".h": "C", ".cc": "C++",
    ".cpp": "C++", ".hpp": "C++", ".cs": "C#", ".rb": "Ruby", ".php": "PHP", ".scala": "Scala",
    ".dart": "Dart", ".lua": "Lua", ".sh": "Shell", ".bash": "Shell", ".ps1": "PowerShell",
    ".psm1": "PowerShell", ".bat": "Batch", ".cmd": "Batch", ".sql": "SQL", ".vue": "Vue",
    ".svelte": "Svelte", ".html": "HTML", ".css": "CSS", ".scss": "CSS", ".less": "CSS",
    ".ex": "Elixir", ".exs": "Elixir", ".erl": "Erlang", ".hs": "Haskell", ".ml": "OCaml",
    ".clj": "Clojure", ".zig": "Zig", ".nim": "Nim", ".r": "R", ".jl": "Julia", ".m": "Objective-C",
    ".mm": "Objective-C", ".pl": "Perl", ".iss": "Inno Setup", ".nsi": "NSIS",
}
LOCKFILES = {
    "cargo.lock", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb", "poetry.lock",
    "pipfile.lock", "uv.lock", "gemfile.lock", "composer.lock", "go.sum", "flake.lock",
    "packages.lock.json", "podfile.lock", "pubspec.lock", "mix.lock", "gradle.lockfile",
}
BUILD_FILES = {
    "cargo.toml", "package.json", "pyproject.toml", "setup.py", "setup.cfg", "requirements.txt",
    "go.mod", "gemfile", "composer.json", "pom.xml", "build.gradle", "build.gradle.kts",
    "settings.gradle", "settings.gradle.kts", "cmakelists.txt", "makefile", "meson.build",
    "dockerfile", "pubspec.yaml", "mix.exs", "deno.json", "tsconfig.json", "vcpkg.json",
}
ASSET_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".icns", ".bmp", ".ttf",
             ".otf", ".woff", ".woff2", ".mp3", ".wav", ".ogg", ".mp4", ".webm", ".pdf"}
CATALOG_EXT = {".po", ".pot", ".mo", ".xliff", ".xlf", ".arb", ".resx", ".resw", ".strings",
               ".stringsdict", ".ftl", ".ts_qt"}
LOCALE_DIR = re.compile(r"(^|/)(i18n|l10n|locales?|translations?|lang|langs|_locales|po)(/|$)", re.I)
ANDROID_STRINGS = re.compile(r"(^|/)values-[a-z]{2}(-r?[A-Za-z]{2})?/[^/]*\.xml$")
TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|spec|specs|testdata|fixtures|e2e)(/|$)"
    r"|(^|/)test_[^/]+\.py$|_test\.(py|go|rs|rb|exs)$|\.(test|spec)\.[cm]?[jt]sx?$|Tests?\.(cs|java|kt|swift)$")
CI_PATH = re.compile(r"^(\.github/|\.gitlab-ci\.yml|\.circleci/|\.buildkite/|\.travis\.yml|azure-pipelines"
                     r"|Jenkinsfile|\.woodpecker|\.drone\.yml|appveyor\.yml|bitbucket-pipelines\.yml)", re.I)
DOC_EXT = {".md", ".mdx", ".rst", ".adoc", ".txt", ".org"}
DOC_DIR = re.compile(r"(^|/)(docs?|documentation|website|site|wiki)(/|$)", re.I)
CHANGELOG = re.compile(r"(^|/)(changelog|changes|history|news|release[-_]?notes)(\.[a-z]+)?$|(^|/)(changes|changelog\.d|\.changeset)/", re.I)
GENERATED = re.compile(r"(^|/)(gen|generated|__generated__|dist|build)(/|$)|\.(pb|g|gen|generated)\.[a-z]+$|\.min\.(js|css)$|\.snap$", re.I)
VENDORED = re.compile(r"(^|/)(vendor|third[-_]?party|node_modules|external)(/|$)", re.I)


def glob_match(path, pattern):
    """A gitignore-ish glob: '**' crosses folders, '*' does not."""
    rx = re.escape(pattern).replace(r"\*\*/", "(.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
    return re.fullmatch(rx, path) is not None


def read_gitattributes(root):
    out = []
    p = os.path.join(root, ".gitattributes") if root else None
    if not p or not os.path.isfile(p):
        return out
    for line in open(p, encoding="utf-8", errors="replace"):
        parts = line.split()
        if len(parts) < 2 or parts[0].startswith("#"):
            continue
        for attr in parts[1:]:
            if attr in ("linguist-generated", "linguist-generated=true"):
                out.append((parts[0], "generated"))
            elif attr in ("linguist-vendored", "linguist-vendored=true"):
                out.append((parts[0], "vendored"))
    return out


def kind_of(path, extra, attrs):
    for k, globs in extra.items():
        if any(glob_match(path, g) for g in globs):
            return k
    for pat, k in attrs:
        pat2 = pat.lstrip("/")
        if glob_match(path, pat2) or glob_match(path, "**/" + pat2) or fnmatch.fnmatch(os.path.basename(path), pat2):
            return k
    name = os.path.basename(path).lower()
    ext = os.path.splitext(name)[1]
    if name in LOCKFILES:
        return "lockfile"
    if CI_PATH.search(path):
        return "ci"
    if VENDORED.search(path):
        return "vendored"
    if CHANGELOG.search(path):
        return "changelog"
    if ext in CATALOG_EXT or ANDROID_STRINGS.search(path) or (LOCALE_DIR.search(path) and ext in {".json", ".tsv", ".csv", ".yml", ".yaml", ".properties", ".xml", ".ini", ".toml"}):
        return "catalog"
    if GENERATED.search(path):
        return "generated"
    if TEST_PATH.search(path):
        return "tests"
    if name in BUILD_FILES:
        return "build/deps"
    if ext in ASSET_EXT:
        return "assets"
    if ext in DOC_EXT or (DOC_DIR.search(path) and ext not in CODE_EXT):
        return "docs"
    if ext in CODE_EXT:
        return "code"
    if ext in {".toml", ".yml", ".yaml", ".json", ".ini", ".cfg", ".xml"}:
        return "code"  # configuration is behaviour: read it
    return "other"


def numstat_from_gh(n, repo):
    # `gh pr view --json files` stops at 100 files; the REST list pages through all of them (max 3000).
    repo = repo or "{owner}/{repo}"
    cmd = ["gh", "api", "--paginate", f"repos/{repo}/pulls/{n}/files?per_page=100",
           "-q", r'.[] | "\(.additions)\t\(.deletions)\t\(.filename)"']
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    return parse_numstat(out)


def numstat_from_git(rng):
    out = subprocess.run(["git", "diff", "--numstat", "-M", rng], capture_output=True, text=True, check=True).stdout
    return parse_numstat(out)


def parse_numstat(text):
    rows = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        a, d, p = parts[0], parts[1], parts[-1]
        if " => " in p:  # renames: keep the new path
            p = re.sub(r"\{[^{}]* => ([^{}]*)\}", r"\1", p)
            p = p.split(" => ")[-1]
        rows.append((0 if a == "-" else int(a), 0 if d == "-" else int(d), p.replace("//", "/")))
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--gh", type=int)
    ap.add_argument("--repo")
    ap.add_argument("--git")
    ap.add_argument("--config")
    ap.add_argument("--repo-root", default=".")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    rows = numstat_from_gh(a.gh, a.repo) if a.gh else numstat_from_git(a.git) if a.git else parse_numstat(sys.stdin.read())
    extra = json.load(open(a.config, encoding="utf-8")) if a.config else {}
    attrs = read_gitattributes(a.repo_root)
    kinds = OrderedDict((k, {"files": 0, "lines": 0, "paths": []}) for k in list(extra) + list(KINDS))
    langs = {}
    for add, dele, path in rows:
        k = kind_of(path, extra, attrs)
        kinds.setdefault(k, {"files": 0, "lines": 0, "paths": []})
        kinds[k]["files"] += 1
        kinds[k]["lines"] += add + dele
        kinds[k]["paths"].append({"path": path, "added": add, "deleted": dele})
        if k == "code":
            lang = CODE_EXT.get(os.path.splitext(path)[1].lower(), "config")
            langs[lang] = langs.get(lang, 0) + add + dele
    review = sum(kinds[k]["lines"] for k in ("code", "tests", "ci", "build/deps") if k in kinds)
    total_files = sum(v["files"] for v in kinds.values())
    total_lines = sum(v["lines"] for v in kinds.values())
    if a.json:
        print(json.dumps({"files": total_files, "lines": total_lines, "review_lines": review,
                          "languages": langs, "kinds": {k: v for k, v in kinds.items() if v["files"]}}, indent=1))
        return
    print(f"{total_files} files, {total_lines} lines changed; {review} of them to read line by line")
    if langs:
        print("code by language: " + ", ".join(f"{l} {n}" for l, n in sorted(langs.items(), key=lambda x: -x[1])))
    for k, v in kinds.items():
        if v["files"]:
            print(f"  {k:11} {v['files']:5} files {v['lines']:7} lines   -> {KINDS.get(k, 'project-specific: see its config')}")
    for k in ("code", "ci", "build/deps", "other"):
        for p in (kinds.get(k) or {"paths": []})["paths"]:
            print(f"      {k}: {p['path']} (+{p['added']}/-{p['deleted']})")


if __name__ == "__main__":
    main()
