"""flow: what the long-running flows (toolbox/flows/) share.

- EventLog: one JSON line per event, on standard output and, if asked, appended to a log file, so a
  flow that runs for hours leaves a record anyone can read with `tail`.
- is_held: the pause file. While it exists, a flow takes no new work. It is a plain file so that a
  person, a script or another flow can pause a flow without knowing anything about it.
- clock, sleep, utc_now: time, in one place, so tests can replace it and never wait.
- recipe: run a recipe (toolbox/recipes/NAME.sh) with a POSIX shell.
- command: run a project's own command (a pre-check) in a given folder.

Nothing here reads environment variables or opens a network connection.
"""
import datetime
import json
import os
import subprocess
import sys
import time

from lib import common

# Replaced by tests: a flow never calls time functions directly.
clock = time.monotonic
sleep = time.sleep


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


def iso(moment):
    """A UTC time as GitHub writes it: 2026-01-01T00:00:00Z."""
    return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class EventLog:
    """Writes {"time", "flow", "event", ...} lines to standard output and to an optional file."""

    def __init__(self, flow_name, path=None):
        self.flow_name = flow_name
        self.path = path

    def event(self, name, **fields):
        record = {"time": iso(utc_now()), "flow": self.flow_name, "event": name}
        record.update(fields)
        line = json.dumps(record)
        print(line, flush=True)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        return record


def is_held(path):
    """Whether the pause file exists (no path given: never held)."""
    return bool(path) and os.path.exists(path)


RECIPES = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "recipes")


def recipe(name, args, settings=None, shell="sh"):
    """Run toolbox/recipes/<name>.sh with `shell` and return its exit code.

    `settings` are the recipe's documented variables (REPO, METHOD, ...). The recipe gets this
    process's environment plus those settings; nothing is read from the environment here. The
    recipe's output goes to standard error, so a flow's standard output stays one event per line.
    """
    env = None
    if settings:
        env = dict(os.environ)
        env.update({key: str(value) for key, value in settings.items() if value is not None})
    argv = [shell, os.path.join(RECIPES, name + ".sh")] + [str(arg) for arg in args]
    try:
        return run_to_stderr(argv, env=env)
    except FileNotFoundError:
        raise common.ToolError(f"'{shell}' was not found: recipes need a POSIX shell (pass --shell PATH)")


def command(argv, cwd):
    """Run a project's own command (a pre-check) in `cwd`, never through a shell; return its exit
    code. "{python}" in argv stands for the Python running the flow. Output goes to standard error."""
    argv = [sys.executable if part == "{python}" else part for part in argv]
    try:
        return run_to_stderr(argv, cwd=cwd)
    except FileNotFoundError:
        raise common.ToolError(f"'{argv[0]}' was not found")


def run_to_stderr(argv, cwd=None, env=None):
    """Run a command; its output goes to standard error, live when that is a real stream (a long CI
    wait shows its progress), copied afterwards when it is not (inside tests). Returns the exit code."""
    try:
        sys.stderr.fileno()
    except (AttributeError, OSError):
        done = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=False)
        sys.stderr.write(done.stdout + done.stderr)
        return done.returncode
    return subprocess.run(argv, cwd=cwd, env=env, stdout=sys.stderr, check=False).returncode
