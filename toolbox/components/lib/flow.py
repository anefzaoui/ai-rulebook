"""flow: what the long-running flows (toolbox/flows/) share.

- EventLog: one JSON line per event, on standard output and, if asked, appended to a log file, so a
  flow that runs for hours leaves a record anyone can read with `tail`.
- is_held: the pause file. While it exists, a flow takes no new work. It is a plain file so that a
  person, a script or another flow can pause a flow without knowing anything about it.
- clock, sleep, utc_now: time, in one place, so tests can replace it and never wait.
- recipe: run a recipe (toolbox/recipes/NAME.sh) with a POSIX shell.
- wait_for_pull_head: after a push, wait until GitHub shows the new head.
- triage_run: the failed jobs of a run, their error lines, infrastructure or real.
- lib/worktree.py (beside this file) runs a project's own check inside a temporary worktree.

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
    found = common.posix_shell(shell)
    if found is None:
        raise common.ToolError(f"'{shell}' was not found: recipes need a POSIX shell (on PATH, Git for Windows' "
                               "sh.exe next to git or in C:/Program Files/Git, or pass --shell PATH / \"shell\")")
    argv = [found, os.path.join(RECIPES, name + ".sh")] + [str(arg) for arg in args]
    try:
        return run_to_stderr(argv, env=env)
    except FileNotFoundError:
        raise common.ToolError(f"'{found}' could not be started: recipes need a POSIX shell (pass --shell PATH)")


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


def wait_for_pull_head(number, sha, repo_args=(), seconds=120, poll=5):
    """After a push: wait until GitHub reports the pull request's head as `sha`. True when it does.

    GitHub takes a few seconds to move a pull request's head after a push; a merge started in that
    window would see the old head and refuse (or, worse, check CI on the old commit).
    """
    started = clock()
    while True:
        _, out = common.run_piece("pr-head", [str(number)] + list(repo_args))
        records = common.read_records(out.splitlines())
        if records and records[0]["head"] == sha:
            return True
        if clock() - started >= seconds:
            return False
        sleep(poll)


def triage_run(run_id, repo_args=(), max_lines=10, infra_args=()):
    """The failed jobs of one run, each with its error lines and a first infrastructure-or-real sort:
    the ci-triage recipe's pipe (ci-failed-jobs | ci-log-errors | ci-is-infra), as a list of
    {"job", "job_id", "failed_steps", "infra", "infra_reason", "lines"}. A job with no log (a run
    that never started) goes through with no lines, and ci-is-infra calls it real. `infra_args` go
    to ci-is-infra (--pattern "REGEX=NAME" for shapes of your own)."""
    _, jobs = common.run_piece("ci-failed-jobs", ["--run", str(run_id)] + list(repo_args))
    if not jobs.strip():
        return []
    _, jobs = common.run_piece("ci-log-errors", ["--max", str(max_lines)] + list(repo_args), stdin_text=jobs)
    _, judged = common.run_piece("ci-is-infra", list(infra_args), stdin_text=jobs)
    return [{"job": job.get("job"), "job_id": job.get("job_id"), "failed_steps": job.get("failed_steps", []),
             "infra": bool(job.get("infra")), "infra_reason": job.get("reason"),
             "lines": [text for line in job.get("lines", [])
                       for text in [f"(above) {above}" for above in line.get("before") or []]
                       + [line.get("text") + (f"  (at {line['location']})" if line.get("location") else "")]]}
            for job in common.read_records(judged.splitlines())]
