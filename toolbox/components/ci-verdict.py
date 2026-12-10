#!/usr/bin/env python3
"""ci-verdict: judge a commit's CI runs: green, red, pending, or none.

What it does
  Reads run records (from ci-runs-for-commit) on standard input and prints one verdict:
  {"verdict": "green", "sha": "...", "runs": 4, "waiting": [], "failing": [], "allowed": []}
  - pending: a run is not completed yet, waits for approval, or an --expect'ed workflow has no run;
  - red: a run did not pass, and at least one of its failed jobs is not allowed by --allow-red;
  - green: every run passed (success, skipped or neutral), or failed only in allowed jobs;
  - none: there are no runs at all. That is not green: CI may not have started yet.
  For a run that did not pass, it lists the failed jobs by name.

Why
  Merges went wrong in both directions. A merge went in while most jobs were still queued, because
  "no failing checks" was read as green. A pull request waited a day because one job failed for a
  reason already traced to another change, and nobody could say "allowed, because ..." in a way a
  script would accept. This piece makes the rule explicit: nothing missing, nothing running, and a
  red job only with a written reason.

Usage
  ci-runs-for-commit.py <SHA> | ci-verdict.py
  ci-runs-for-commit.py <SHA> | ci-verdict.py --expect CI --expect Lint
  ci-runs-for-commit.py <SHA> | ci-verdict.py --allow-red "Android emulator=traced to the base, see the PR"
  ci-runs-for-commit.py <SHA> | ci-verdict.py --allow-red "Triage=a bot workflow, fails on every PR"

Options
  --expect WORKFLOW         a workflow that must have a run; until it does, the verdict is pending.
                            Use it for workflows that start late (after another one, or after approval).
  --allow-red "NAME=REASON" a failure that does not block, with the reason. NAME is a job's exact
                            name, a workflow's name (all its jobs), or "workflow / job". The reason
                            is required and is echoed in the verdict, for the merge comment.
  --allow-red-file FILE     the same, one "NAME=REASON" per line (blank lines and # lines skipped).
                            Handy in scripts, where names and reasons hold spaces.
  --running-jobs            also list the jobs still running or queued, by name, in "running":
                            ["CI / android", ...] (a run with no job yet: "CI: queued"). A workflow
                            often holds one slow job; "CI: in_progress" does not say which. Costs
                            one API call per unfinished run, so a waiting loop asks only at the end.

Reads: standard input; for runs that did not pass (and, with --running-jobs, for unfinished runs),
their jobs through GitHub's API. Changes nothing.
Calls: gh (only to list those jobs).
Exit codes: 0 green, 1 red, 2 bad command line, 3 pending or none, 4 gh failed or bad input.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def read_allowed_file(path):
    """The "NAME=REASON" lines of a file, without blank lines and # comments."""
    with open(path, encoding="utf-8") as handle:
        return [line.strip() for line in handle if line.strip() and not line.strip().startswith("#")]


def parse_allowed(pairs):
    """{"name": "reason"} from "name=reason" options; a reason is required."""
    allowed = {}
    for pair in pairs:
        job, _, reason = pair.partition("=")
        if not job.strip() or not reason.strip():
            raise common.ToolError(f'--allow-red needs "NAME=REASON", got "{pair}"')
        allowed[job.strip()] = reason.strip()
    return allowed


def failed_jobs(run, repo):
    """Names of the jobs of one run that did not pass."""
    jobs = common.gh_api(f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100",
                         paginate=True, query=".jobs[]")
    return [job["name"] for job in jobs if job.get("conclusion") not in common.PASSING_CONCLUSIONS]


def running_jobs(runs, repo):
    """"workflow / job" for each job of an unfinished run that is not completed yet."""
    names = []
    for run in runs:
        if run["status"] == "completed" or "action_required" in (run["status"], run.get("conclusion")):
            continue   # finished, or not started until someone approves it ("waiting" says so)
        jobs = common.gh_api(f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100",
                             paginate=True, query=".jobs[]")
        unfinished = [job["name"] for job in jobs if job.get("status") != "completed"]
        names += [f"{run['workflow']} / {name}" for name in unfinished] or [f"{run['workflow']}: {run['status']}"]
    return names


def judge(runs, expected, allowed, repo):
    """The verdict record for a list of runs (all of one commit)."""
    verdict = {"verdict": "green", "sha": runs[0]["sha"] if runs else None, "runs": len(runs),
               "waiting": [], "failing": [], "allowed": []}
    present = {run["workflow"] for run in runs}
    verdict["waiting"] += [f"{name}: no run yet" for name in expected if name not in present]
    for run in runs:
        if run["status"] != "completed" or run["conclusion"] == "action_required":
            state = "waiting for approval" if run["conclusion"] == "action_required" else run["status"]
            verdict["waiting"].append(f"{run['workflow']}: {state}")
        elif run["conclusion"] not in common.PASSING_CONCLUSIONS:
            for job in failed_jobs(run, repo) or [f"(the whole run: {run['conclusion']})"]:
                entry = {"workflow": run["workflow"], "run": run["id"], "job": job}
                # An --allow-red name may be the job's, the workflow's, or "workflow / job".
                key = next((k for k in (f"{run['workflow']} / {job}", job, run["workflow"]) if k in allowed), None)
                if key:
                    verdict["allowed"].append(dict(entry, reason=allowed[key]))
                else:
                    verdict["failing"].append(entry)
    if not runs:
        verdict["verdict"] = "none"
    elif verdict["waiting"]:
        verdict["verdict"] = "pending"
    elif verdict["failing"]:
        verdict["verdict"] = "red"
    return verdict


def print_text(verdict):
    print(f"{verdict['verdict'].upper()}: {verdict['runs']} run(s) on {(verdict['sha'] or '-')[:12]}")
    for line in verdict["waiting"]:
        print(f"  waiting: {line}")
    for line in verdict.get("running", []):
        print(f"  running: {line}")
    for entry in verdict["failing"]:
        print(f"  failed:  {entry['workflow']} / {entry['job']} (run {entry['run']})")
    for entry in verdict["allowed"]:
        print(f"  allowed: {entry['workflow']} / {entry['job']}: {entry['reason']}")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--expect", action="append", default=[], metavar="WORKFLOW")
    parser.add_argument("--allow-red", action="append", default=[], metavar="NAME=REASON")
    parser.add_argument("--allow-red-file", metavar="FILE")
    parser.add_argument("--running-jobs", action="store_true")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    from_file = read_allowed_file(args.allow_red_file) if args.allow_red_file else []
    allowed = parse_allowed(args.allow_red + from_file)
    runs = common.read_records(sys.stdin)
    verdict = judge(runs, args.expect, allowed, args.repo)
    if args.running_jobs:
        verdict["running"] = running_jobs(runs, args.repo)
    if args.format == "text":
        print_text(verdict)
    else:
        common.write_record(verdict)
    codes = {"green": common.OK, "red": common.NO, "pending": common.NOT_YET, "none": common.NOT_YET}
    return codes[verdict["verdict"]]


if __name__ == "__main__":
    common.main_wrapper(main)
