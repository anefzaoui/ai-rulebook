#!/usr/bin/env python3
"""ci-failed-jobs: the jobs that failed in some CI runs, and the steps they failed in.

What it does
  Reads run records (from ci-runs-for-commit or ci-queue) on standard input, or run ids given with
  --run, and prints one record per job that did not pass:
  {"run": 123, "workflow": "CI", "job_id": 456, "job": "test (ubuntu)", "conclusion": "failure",
   "failed_steps": ["Run tests"], "url": "..."}
  Runs that passed are skipped without an API call. A run that failed but shows no failed job (it
  failed to start, or GitHub no longer keeps its jobs) gets one record with "job_id": null.

Why
  "CI is red" is not a finding. Which job, which step, and then which lines of its log: that is
  what decides between a real bug, a flaky test and a broken runner. Reading a web page of logs costs
  a model thousands of tokens; this lists the failures in a few lines, and ci-log-errors then pulls
  only the error lines out of each job's log.

Usage
  ci-runs-for-commit.py <SHA> | ci-failed-jobs.py
  ci-failed-jobs.py --run 123456789 --format text
  ci-runs-for-commit.py <SHA> | ci-failed-jobs.py | ci-log-errors.py

Reads: the jobs of each run that did not pass, through GitHub's API. Changes nothing.
Calls: gh.
Exit codes: 0 no failed job, 1 at least one failed job, 2 bad command line, 4 gh failed or bad input.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def runs_to_look_at(args, repo):
    """Run records from stdin, or fetched for the --run ids."""
    if args.run:
        return [common.run_record(common.gh_api(f"repos/{repo}/actions/runs/{run_id}")) for run_id in args.run]
    return common.read_records(sys.stdin)


def whole_run_record(run):
    """A run that failed without a failed job to show (it failed to start, or its jobs expired)."""
    return {"run": run["id"], "workflow": run.get("workflow", ""), "job_id": None,
            "job": f"(the whole run: {run.get('conclusion')})", "conclusion": run.get("conclusion"),
            "failed_steps": [], "url": run.get("url")}


def failed_jobs_of(run, repo):
    jobs = common.gh_api(f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100",
                         paginate=True, query=".jobs[]")
    found = False
    for job in jobs:
        if job.get("conclusion") in common.PASSING_CONCLUSIONS or job.get("status") != "completed":
            continue
        found = True
        steps = [step["name"] for step in job.get("steps") or []
                 if step.get("conclusion") not in common.PASSING_CONCLUSIONS + (None,)]
        yield {"run": run["id"], "workflow": run.get("workflow", ""), "job_id": job["id"],
               "job": job["name"], "conclusion": job.get("conclusion"), "failed_steps": steps,
               "url": job.get("html_url")}
    # A finished run that failed with no failed job to show failed as a whole; a running one
    # may simply not have failed anywhere yet.
    if not found and run.get("status") == "completed":
        yield whole_run_record(run)


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--run", action="append", type=int, default=[], metavar="ID",
                        help="a run id (repeat for several); default: run records on stdin")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    found = 0
    for run in runs_to_look_at(args, args.repo):
        # A finished run that passed has no failed job. A running one may already have some
        # (a matrix keeps going after one of its jobs failed): those are listed now.
        if run.get("status") == "completed" and run.get("conclusion") in common.PASSING_CONCLUSIONS:
            continue
        for job in failed_jobs_of(run, args.repo):
            found += 1
            if args.format == "text":
                steps = ", ".join(job["failed_steps"]) or "no failed step recorded"
                where = f" (job {job['job_id']})" if job["job_id"] else ""
                print(f"{job['workflow']} / {job['job']}: {job['conclusion']} in {steps}{where}")
            else:
                common.write_record(job)
    return common.NO if found else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
