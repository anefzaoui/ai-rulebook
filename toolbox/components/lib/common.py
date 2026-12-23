"""common: the few helpers every piece of the toolbox shares.

Every piece imports this file, so it stays small enough to read in a few minutes. It does five things:

1. Runs `git`, `gh` and other components of the toolbox with a list of arguments (never through a
   shell), and turns a failure into a clear message instead of a stack trace.
2. Reads and writes JSON Lines: one JSON object per line. That is how pieces talk to each other
   through pipes, for example `pr-files.py 123 | files-by-kind.py`.
3. Adds the options most pieces share (--repo, --format, --apply) with the same names and help.
4. Defines the exit codes, so every piece means the same thing by the same number.
5. Gives GitHub Actions runs one shape (run_record), so the CI pieces can pass them to each other.

It never reads environment variables, never opens a network connection itself, and never writes
files. Network access happens only inside `git` and `gh`, which the pieces call by name.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

# Exit codes, the same in every piece (each piece's doc says which ones it uses).
OK = 0          # done, or the answer is "yes" (green, clean, nothing found)
NO = 1          # the answer is "no": something was found, a check is red, a merge was refused
USAGE = 2       # the command line was wrong (this is also what argparse uses)
NOT_YET = 3     # not decided yet: CI still running, or a wait timed out
FAILED = 4      # a command it needed (git, gh) failed, or the input could not be read

# Placeholders that `gh api` fills in from the git remote of the current folder.
CURRENT_REPO = "{owner}/{repo}"


class ToolError(Exception):
    """A failure we can explain in one line (a command failed, input was not JSON, ...)."""


def run(argv, stdin_text=None, allowed_codes=(0,), cwd=None, exact=False):
    """Run a command given as a list (no shell), return its standard output as text.

    Raises ToolError with the command's own error message when its exit code is not one of
    `allowed_codes` (some git commands answer "no" with exit code 1, which is not a failure).
    `cwd` is the folder the command runs in (default: the current one).
    With `exact`, carriage returns stay in the output: by default Python turns "\\r\\n" and a lone
    "\\r" into "\\n", which makes two lines of what git counts as one.
    Tests replace this function with a fake, so no piece ever needs the network in a test.
    """
    try:
        if exact:
            done = subprocess.run(argv, input=None if stdin_text is None else stdin_text.encode("utf-8"),
                                  capture_output=True, cwd=cwd, check=False)
            done.stdout = done.stdout.decode("utf-8", errors="replace")
            done.stderr = done.stderr.decode("utf-8", errors="replace")
        else:
            done = subprocess.run(argv, input=stdin_text, capture_output=True, text=True, cwd=cwd,
                                  encoding="utf-8", errors="replace", check=False)
    except FileNotFoundError:
        raise ToolError(f"'{argv[0]}' was not found: is it installed and on PATH?")
    if done.returncode not in allowed_codes:
        message = (done.stderr or done.stdout).strip().splitlines()
        first = message[0] if message else f"exit code {done.returncode}"
        raise ToolError(f"{argv[0]} {argv[1] if len(argv) > 1 else ''} failed: {first}")
    return done.stdout


def run_piece(name, args, stdin_text=None):
    """Run a component of the toolbox (toolbox/components/<name>.py) with this same Python.

    Returns (exit code, standard output). A piece's "no" or "not yet" answer is an exit code, not
    an error, so this does not raise on a non-zero code; it raises only if the piece itself failed.
    """
    folder = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    argv = [sys.executable, os.path.join(folder, name + ".py")] + list(args)
    done = subprocess.run(argv, input=stdin_text, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False)
    if done.returncode in (USAGE, FAILED):
        raise ToolError(f"{name} failed: {done.stderr.strip() or 'exit code ' + str(done.returncode)}")
    return done.returncode, done.stdout


# Where Git for Windows keeps its POSIX shell, relative to its install folder, and that folder when
# git itself is not on PATH either. Used only when "sh" is not on PATH (a plain PowerShell or cmd).
GIT_SHELLS = ("bin/sh.exe", "usr/bin/sh.exe", "bin/bash.exe", "usr/bin/bash.exe")
GIT_HOMES = ("C:/Program Files/Git", "C:/Program Files (x86)/Git")


def posix_shell(shell="sh"):
    """The POSIX shell that runs the recipes: `shell` itself when it is a path or on PATH, else
    (on Windows, started from PowerShell or cmd, where "sh" is not on PATH) Git for Windows' own
    sh.exe, found next to the git on PATH or in its usual install folder. None when there is none.
    No environment variable is read: only PATH lookups (shutil.which) and fixed folders."""
    if os.path.isfile(shell):
        return shell
    found = shutil.which(shell)
    if found or os.name != "nt" or shell not in ("sh", "bash"):
        return found
    homes = []
    git = shutil.which("git")
    if git:
        # git.exe is in <home>/cmd, <home>/bin or <home>/mingw64/bin.
        folder = os.path.dirname(os.path.abspath(git))
        homes += [os.path.dirname(folder), os.path.dirname(os.path.dirname(folder))]
    for home in homes + list(GIT_HOMES):
        for relative in GIT_SHELLS:
            candidate = os.path.join(home, relative)
            if os.path.isfile(candidate):
                return os.path.normpath(candidate)
    return None


def gh_api(path, method="GET", fields=None, query=None, paginate=False):
    """Call GitHub's REST API through the gh CLI and return the parsed JSON.

    `fields` become `-f name=value` pairs (strings). With `paginate`, `query` must be a jq filter
    that prints one JSON value per line (for example '.[]'); the result is then a list of them.
    """
    argv = ["gh", "api", "-X", method, path]
    for name, value in (fields or {}).items():
        argv += ["-f", f"{name}={value}"]
    if paginate:
        argv.append("--paginate")
    if query:
        argv += ["-q", query]
    out = run(argv)
    if query:
        return [json.loads(line) for line in out.splitlines() if line.strip()]
    return json.loads(out) if out.strip() else None


# A CI run or job that ended with one of these did not fail. Anything else (failure, cancelled,
# timed_out, action_required, startup_failure, stale) needs a look.
PASSING_CONCLUSIONS = ("success", "skipped", "neutral")


def run_record(raw):
    """The fields of a GitHub Actions run that the CI pieces pass to each other, in one shape."""
    return {
        "id": raw["id"],
        "sha": raw["head_sha"],
        "workflow": raw.get("name") or "",
        "workflow_id": raw.get("workflow_id"),
        "status": raw["status"],              # queued, in_progress, waiting, pending, requested, completed
        "conclusion": raw.get("conclusion"),  # null until completed
        "event": raw.get("event"),            # push, pull_request, schedule, ...
        "branch": raw.get("head_branch"),
        "head_repo": (raw.get("head_repository") or {}).get("full_name"),
        "pull_requests": [pull["number"] for pull in raw.get("pull_requests") or []],
        "attempt": raw.get("run_attempt", 1),
        "url": raw.get("html_url"),
    }


def read_records(stream):
    """Read JSON Lines from a stream: one object per line, blank lines skipped."""
    records = []
    for number, line in enumerate(stream, start=1):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except ValueError:
            raise ToolError(f"input line {number} is not JSON (did you pipe --format text?)")
    return records


def write_record(record):
    """Write one JSON object as one line. ASCII only, so any terminal or pipe can carry it."""
    print(json.dumps(record, sort_keys=False))


def shown(name):
    """A file's name for text output, on one line: a line feed in it would start a line of its own (in
    a CI log, one the runner may read as a command), and an escape character would reach the terminal.
    Characters that can't be printed become escapes. For the same reason a name that begins with "::"
    gets "./" in front, and "##[" is broken up: GitHub's runner reads that older form anywhere in a
    line. The JSON output keeps the exact name."""
    line = "".join(char if char.isprintable() else ascii(char)[1:-1] for char in name).replace("##[", "##\\[")
    return "./" + line if line.lstrip().startswith("::") else line


def add_repo_option(parser):
    parser.add_argument("--repo", default=CURRENT_REPO, metavar="OWNER/NAME",
                        help="the GitHub repository (default: the one of the current folder's git remote)")


def add_format_option(parser):
    parser.add_argument("--format", choices=("jsonl", "text"), default="jsonl",
                        help="jsonl (default): one JSON object per line, for pipes; text: for people")


def add_apply_option(parser, what):
    parser.add_argument("--apply", action="store_true",
                        help=f"really {what}. Without it, the piece only prints what it would do.")


def main_wrapper(main):
    """Run a piece's main(), turning ToolError into a one-line message and exit code FAILED."""
    # A piece's text output may hold any character (a pull request title); never crash on it.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        sys.exit(main())
    except ToolError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(FAILED)
    except KeyboardInterrupt:
        sys.exit(FAILED)


def new_parser(doc):
    """An argument parser whose --help shows the piece's whole docstring, unchanged."""
    return argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
