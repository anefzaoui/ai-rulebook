#!/usr/bin/env python3
"""files-by-kind: sort changed files by kind (code, tests, CI, translations, generated, ...).

What it does
  Reads file records ({"path", "added", "deleted"}, as pr-files prints them) and gives each one a
  kind and the check that kind needs. With --format text it prints a summary instead: how many
  files and lines of each kind, and how many lines need a line-by-line read.

Why
  A change of two hundred files can be one code file plus translations, generated files and docs.
  Review effort follows the logic lines; every other kind has its own cheaper check (a generated file
  is regenerated and diffed, a lockfile says which packages moved). Sorting by kind is mechanical,
  so no model has to read a file list to find that out.

The kinds, and what each needs instead of a line-by-line read
  code        read line by line: this is the review (configuration counts as code: it is behaviour)
  tests       read: would they fail if the feature broke?
  ci          strict review against the base branch's rules
  build/deps  which dependencies moved, and why
  lockfile    which packages moved; regenerate if in doubt
  generated   regenerate with its generator and diff; never read by hand
  catalog     the project's translation checks, plus a spot-read of a few rows
  docs        read for accuracy and public-safe wording
  changelog   read the entry
  assets      look at them (images, fonts, media)
  vendored    confirm the source and version; don't review the copy
  other       look at what it is

Usage
  pr-files.py 123 | files-by-kind.py --format text
  pr-files.py 123 | files-by-kind.py                    one record per file, with "kind" and "check"
  pr-files.py 123 | files-by-kind.py --config kinds.json --repo-root .

Options
  --config FILE    your own patterns per kind, tried before the built-in rules, for example
                   {"catalog": ["i18n/*.tsv"], "generated": ["src/gen/**"]}. A new kind name is fine.
  --repo-root DIR  read DIR/.gitattributes: files marked linguist-generated or linguist-vendored
                   get those kinds.

Patterns: "**" matches any number of folders, "*" anything inside one name, "?" one character.
Reads: standard input, and the config and .gitattributes files you point to. Changes nothing.
Calls: nothing. No network.
Exit codes: 0 done, 2 bad command line, 4 the input was not JSON Lines.
"""
import json
import os
import re
import sys
from collections import OrderedDict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

CHECKS = OrderedDict([
    ("code", "read line by line: this is the review"),
    ("tests", "read: would they fail if the feature broke?"),
    ("ci", "strict review against the base branch's rules"),
    ("build/deps", "which dependencies moved, and why"),
    ("lockfile", "which packages moved; regenerate if in doubt"),
    ("generated", "regenerate with its generator and diff; never read by hand"),
    ("catalog", "the project's translation checks + spot-read a few rows"),
    ("docs", "read for accuracy and public-safe wording"),
    ("changelog", "read the entry"),
    ("assets", "look at them (images, fonts, media)"),
    ("vendored", "confirm the source and version; don't review the copy"),
    ("other", "look at what it is"),
])
# The kinds whose lines need a line-by-line read.
READ_LINE_BY_LINE = ("code", "tests", "ci", "build/deps")

LANGUAGE_OF_EXTENSION = {
    ".rs": "Rust", ".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript",
    ".jsx": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".go": "Go", ".java": "Java",
    ".kt": "Kotlin", ".kts": "Kotlin", ".swift": "Swift", ".c": "C", ".h": "C", ".cc": "C++",
    ".cpp": "C++", ".hpp": "C++", ".cs": "C#", ".rb": "Ruby", ".php": "PHP", ".scala": "Scala",
    ".dart": "Dart", ".lua": "Lua", ".sh": "Shell", ".bash": "Shell", ".ps1": "PowerShell",
    ".psm1": "PowerShell", ".bat": "Batch", ".cmd": "Batch", ".sql": "SQL", ".vue": "Vue",
    ".svelte": "Svelte", ".html": "HTML", ".css": "CSS", ".scss": "CSS", ".less": "CSS",
    ".ex": "Elixir", ".exs": "Elixir", ".erl": "Erlang", ".hs": "Haskell", ".ml": "OCaml",
    ".clj": "Clojure", ".zig": "Zig", ".nim": "Nim", ".r": "R", ".jl": "Julia", ".m": "Objective-C",
    ".mm": "Objective-C", ".pl": "Perl", ".iss": "Inno Setup", ".nsi": "NSIS",
}
CONFIG_EXTENSIONS = {".toml", ".yml", ".yaml", ".json", ".ini", ".cfg", ".xml"}
LOCKFILE_NAMES = {
    "cargo.lock", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb", "poetry.lock",
    "pipfile.lock", "uv.lock", "gemfile.lock", "composer.lock", "go.sum", "flake.lock",
    "packages.lock.json", "podfile.lock", "pubspec.lock", "mix.lock", "gradle.lockfile",
}
BUILD_FILE_NAMES = {
    "cargo.toml", "package.json", "pyproject.toml", "setup.py", "setup.cfg", "requirements.txt",
    "go.mod", "gemfile", "composer.json", "pom.xml", "build.gradle", "build.gradle.kts",
    "settings.gradle", "settings.gradle.kts", "cmakelists.txt", "makefile", "meson.build",
    "dockerfile", "pubspec.yaml", "mix.exs", "deno.json", "tsconfig.json", "vcpkg.json",
}
ASSET_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".icns", ".bmp", ".ttf",
                    ".otf", ".woff", ".woff2", ".mp3", ".wav", ".ogg", ".mp4", ".webm", ".pdf"}
CATALOG_EXTENSIONS = {".po", ".pot", ".mo", ".xliff", ".xlf", ".arb", ".resx", ".resw", ".strings",
                      ".stringsdict", ".ftl"}
CATALOG_DATA_EXTENSIONS = {".json", ".tsv", ".csv", ".yml", ".yaml", ".properties", ".xml", ".ini", ".toml"}
DOC_EXTENSIONS = {".md", ".mdx", ".rst", ".adoc", ".txt", ".org"}

LOCALE_FOLDER = re.compile(r"(^|/)(i18n|l10n|locales?|translations?|lang|langs|_locales|po)(/|$)", re.I)
ANDROID_STRINGS = re.compile(r"(^|/)values-[a-z]{2}(-r?[A-Za-z]{2})?/[^/]*\.xml$")
TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|spec|specs|testdata|fixtures|e2e)(/|$)"
    r"|(^|/)test_[^/]+\.py$|_test\.(py|go|rs|rb|exs)$|\.(test|spec)\.[cm]?[jt]sx?$|Tests?\.(cs|java|kt|swift)$")
CI_PATH = re.compile(r"^(\.github/|\.gitlab-ci\.yml|\.circleci/|\.buildkite/|\.travis\.yml|azure-pipelines"
                     r"|Jenkinsfile|\.woodpecker|\.drone\.yml|appveyor\.yml|bitbucket-pipelines\.yml)", re.I)
DOC_FOLDER = re.compile(r"(^|/)(docs?|documentation|website|site|wiki)(/|$)", re.I)
CHANGELOG_PATH = re.compile(r"(^|/)(changelog|changes|history|news|release[-_]?notes)(\.[a-z]+)?$"
                            r"|(^|/)(changes|changelog\.d|\.changeset)/", re.I)
GENERATED_PATH = re.compile(r"(^|/)(gen|generated|__generated__|dist|build)(/|$)"
                            r"|\.(pb|g|gen|generated)\.[a-z]+$|\.min\.(js|css)$|\.snap$", re.I)
VENDORED_PATH = re.compile(r"(^|/)(vendor|third[-_]?party|node_modules|external)(/|$)", re.I)


def glob_match(path, pattern):
    """A gitignore-like pattern: "**/" crosses folders, "*" stays inside one name, "?" is one character."""
    regex = (re.escape(pattern).replace(r"\*\*/", "(.*/)?").replace(r"\*\*", ".*")
             .replace(r"\*", "[^/]*").replace(r"\?", "[^/]"))
    return re.fullmatch(regex, path) is not None


def read_gitattributes(root):
    """(pattern, kind) pairs for files .gitattributes marks as generated or vendored."""
    path = os.path.join(root, ".gitattributes") if root else ""
    if not path or not os.path.isfile(path):
        return []
    pairs = []
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            parts = line.split()
            if len(parts) < 2 or parts[0].startswith("#"):
                continue
            for attribute in parts[1:]:
                if attribute in ("linguist-generated", "linguist-generated=true"):
                    pairs.append((parts[0].lstrip("/"), "generated"))
                elif attribute in ("linguist-vendored", "linguist-vendored=true"):
                    pairs.append((parts[0].lstrip("/"), "vendored"))
    return pairs


def kind_from_patterns(path, config, attributes):
    """The kind your config or .gitattributes gives this path, or None."""
    for kind, patterns in config.items():
        if any(glob_match(path, pattern) for pattern in patterns):
            return kind
    for pattern, kind in attributes:
        # A .gitattributes pattern without a "/" matches at any depth, as git does.
        if glob_match(path, pattern) or ("/" not in pattern and glob_match(path, "**/" + pattern)):
            return kind
    return None


def kind_from_path(path):
    """The built-in rules. Order matters: a lockfile under a docs folder is still a lockfile."""
    name = os.path.basename(path).lower()
    extension = os.path.splitext(name)[1]
    in_locale_folder = LOCALE_FOLDER.search(path) and extension in CATALOG_DATA_EXTENSIONS
    rules = [
        ("lockfile", name in LOCKFILE_NAMES),
        ("ci", CI_PATH.search(path)),
        ("vendored", VENDORED_PATH.search(path)),
        ("changelog", CHANGELOG_PATH.search(path)),
        ("catalog", extension in CATALOG_EXTENSIONS or ANDROID_STRINGS.search(path) or in_locale_folder),
        ("generated", GENERATED_PATH.search(path)),
        ("tests", TEST_PATH.search(path)),
        ("build/deps", name in BUILD_FILE_NAMES),
        ("assets", extension in ASSET_EXTENSIONS),
        ("docs", extension in DOC_EXTENSIONS or (DOC_FOLDER.search(path) and extension not in LANGUAGE_OF_EXTENSION)),
        ("code", extension in LANGUAGE_OF_EXTENSION or extension in CONFIG_EXTENSIONS),
    ]
    return next((kind for kind, matches in rules if matches), "other")


def language_of(path):
    return LANGUAGE_OF_EXTENSION.get(os.path.splitext(path)[1].lower(), "configuration")


def print_summary(files):
    """The human summary: totals, code by language, one line per kind, then the files to read."""
    kinds = OrderedDict()
    for record in files:
        totals = kinds.setdefault(record["kind"], {"files": 0, "lines": 0})
        totals["files"] += 1
        totals["lines"] += record["added"] + record["deleted"]
    all_lines = sum(totals["lines"] for totals in kinds.values())
    to_read = sum(kinds[kind]["lines"] for kind in READ_LINE_BY_LINE if kind in kinds)
    print(f"{len(files)} files, {all_lines} lines changed; {to_read} of them to read line by line")
    languages = {}
    for record in files:
        if record["kind"] == "code":
            language = language_of(record["path"])
            languages[language] = languages.get(language, 0) + record["added"] + record["deleted"]
    if languages:
        ranked = sorted(languages.items(), key=lambda item: -item[1])
        print("code by language: " + ", ".join(f"{name} {lines}" for name, lines in ranked))
    order = [kind for kind in CHECKS if kind in kinds] + [kind for kind in kinds if kind not in CHECKS]
    for kind in order:
        check = CHECKS.get(kind, "your own kind: see your config")
        print(f"  {kind:11} {kinds[kind]['files']:5} files {kinds[kind]['lines']:7} lines   -> {check}")
    for record in files:
        if record["kind"] in ("code", "ci", "build/deps", "other"):
            print(f"      {record['kind']}: {record['path']} (+{record['added']}/-{record['deleted']})")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--config", metavar="FILE", help="your own patterns per kind (JSON)")
    parser.add_argument("--repo-root", metavar="DIR", help="read .gitattributes in this folder")
    common.add_format_option(parser)
    args = parser.parse_args()
    config = {}
    if args.config:
        with open(args.config, encoding="utf-8") as handle:
            config = json.load(handle)
    attributes = read_gitattributes(args.repo_root)
    files = common.read_records(sys.stdin)
    for record in files:
        path = record["path"].replace("\\", "/")
        record["kind"] = kind_from_patterns(path, config, attributes) or kind_from_path(path)
        record["check"] = CHECKS.get(record["kind"], "your own kind: see your config")
    if args.format == "text":
        print_summary(files)
    else:
        for record in files:
            common.write_record(record)
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
