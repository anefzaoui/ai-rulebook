#!/usr/bin/env python3
"""ci-job-times: where a CI run's time goes, job by job and step by step, in minutes.

What it does
  For a run (--run ID), or for the latest successful run of a workflow (--workflow NAME), prints one
  record per job: {"run", "job", "minutes", "labels", "steps": [{"name", "minutes"}]}. Only steps of
  --min-step seconds or more are listed (default 30), so the slow ones stand out. --format text
  prints the jobs slowest first.

Why
  When runners are the bottleneck, the question is which jobs and steps eat the time: a cold cache,
  a toolchain download, a test suite that grew. Guessing from memory picks the wrong target. The
  numbers are in the API; this prints them.

Usage
  ci-job-times.py --workflow CI --format text
  ci-job-times.py --run 123456789
  ci-job-times.py --workflow ci.yml --min-step 60

Options
  --run ID          a run id.
  --workflow NAME   a workflow's name or file name; its latest successful run is used.
  --min-step SECS   list steps that took at least this long (default 30).

Reads: the run (or the workflow's latest successful run) and its jobs through GitHub's API.
Changes nothing. Calls: gh.
Exit codes: 0 done, 2 bad command line, 4 gh failed or no successful run of that workflow.
"""
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def parse_time(text):
    """One of GitHub's timestamps, such as "2026-01-01T10:00:00Z"."""
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")


def minutes_between(start, end):
    """Minutes from start to end, one decimal; None when either is missing (not started yet)."""
    if not start or not end:
        return None
    return round((parse_time(end) - parse_time(start)).total_seconds() / 60, 1)


def latest_successful_run(repo, workflow):
    """The id of a workflow's newest successful run; the workflow is found by name or file name."""
    workflows = common.gh_api(f"repos/{repo}/actions/workflows?per_page=100", paginate=True, query=".workflows[]")
    match = [w for w in workflows if workflow in (w["name"], os.path.basename(w["path"]))]
    if not match:
        raise common.ToolError(f"no workflow named '{workflow}'")
    runs = common.gh_api(f"repos/{repo}/actions/workflows/{match[0]['id']}/runs?status=success&per_page=1")
    if not runs["workflow_runs"]:
        raise common.ToolError(f"'{workflow}' has no successful run")
    return runs["workflow_runs"][0]["id"]


def job_times(repo, run_id, min_step_seconds):
    jobs = common.gh_api(f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100", paginate=True, query=".jobs[]")
    for job in jobs:
        steps = []
        for step in job.get("steps") or []:
            minutes = minutes_between(step.get("started_at"), step.get("completed_at"))
            if minutes is not None and minutes * 60 >= min_step_seconds:
                steps.append({"name": step["name"], "minutes": minutes})
        yield {"run": run_id, "job": job["name"], "labels": job.get("labels") or [],
               "minutes": minutes_between(job.get("started_at"), job.get("completed_at")), "steps": steps}


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--run", type=int, metavar="ID")
    parser.add_argument("--workflow", metavar="NAME")
    parser.add_argument("--min-step", type=int, default=30, metavar="SECS")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    if (args.run is None) == (args.workflow is None):
        parser.error("give --run ID or --workflow NAME (one of them)")
    run_id = args.run or latest_successful_run(args.repo, args.workflow)
    jobs = list(job_times(args.repo, run_id, args.min_step))
    if args.format == "jsonl":
        for job in jobs:
            common.write_record(job)
        return common.OK
    print(f"run {run_id}: {len(jobs)} job(s), slowest first")
    for job in sorted(jobs, key=lambda job: -(job["minutes"] or 0)):
        print(f"  {job['minutes']} min  {job['job']}  [{', '.join(job['labels'])}]")
        for step in job["steps"]:
            print(f"      {step['minutes']} min  {step['name']}")
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
