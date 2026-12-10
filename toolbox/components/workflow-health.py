#!/usr/bin/env python3
"""workflow-health: the latest finished run of each workflow on a repository's default branch, and
the ones that need a look: red, too old, or green without a job they exist for.

What it does
  Lists the repository's active workflows, and for each one reads its latest finished runs on the
  default branch (or --branch). Pull request runs are left out (a fork's branch can share the
  name), and so are GitHub's own generated jobs (Dependabot updates, path "dynamic/..."). With
  --events, only runs started by those events count (one look per workflow and event).
  The run it judges is the newest decisive one: cancelled, skipped and stale runs are passed over,
  as ci-first-red does (a newer push often cancels a run). It flags the workflow when:
  - that run failed: "red";
  - with --max-age, that run is older than the limit, or every run read was cancelled or
    skipped: "stale" (a workflow with no finished run at all is "none", not flagged);
  - with --expect-jobs, that run went green but a named job is missing from it, or was skipped:
    "job missing: NAME" / "job skipped: NAME". A job matches by its exact name, or as a matrix
    job ("sign (windows)" matches "sign").
  A workflow named in --expect-jobs with no run at all is flagged too ("no run").
  One record per workflow:
  {"workflow", "path", "branch", "state": "green" | "red" | "none", "run": {run} | null,
   "newest": {run} | null, "age_hours": 5.2 | null, "problems": ["red", ...]}
  where {run} is {"id", "sha", "conclusion", "event", "created", "url"}; "newest" is the newest
  finished run whatever its conclusion (it may be a cancelled one).

Why
  Only pull request checks were watched, so a failed run of the release workflow sat red for days:
  workflows that never run on a pull request (release, scheduled, started by hand) need their own
  look. And a manual release run went green without its signing jobs: the workflow signs only
  versions of a release's shape, the branch carried a pre-release version, the signing jobs were
  skipped, and "the release run passed" was true of everything but the step it was for. A colour
  does not say which jobs ran; this piece checks the job list.

Usage
  workflow-health.py --format text
  workflow-health.py --events push,schedule,workflow_dispatch --max-age 8d
  workflow-health.py --expect-jobs "Release=sign windows,sign macos" --events workflow_dispatch
  workflow-health.py --workflow Release --workflow Nightly --format text

Options
  --branch NAME          the branch (default: the repository's default branch, one API call).
  --events LIST          only runs started by these events, comma-separated (push, schedule,
                         workflow_dispatch, release, ...). Default: every event but pull requests.
  --max-age AGE          flag a workflow whose judged run is older than this: 90m, 36h, 7d.
                         Default: no age limit.
  --expect-jobs "WORKFLOW=job one,job two"
                         a green run of WORKFLOW (its name, or its file name such as release.yml)
                         must hold these jobs, not skipped. Repeat for several workflows.
  --workflow NAME        only this workflow (name or file name); repeat.
  --exclude-workflow NAME   leave this workflow out; repeat.
  --limit N              finished runs read per workflow (and event), newest first (default 20,
                         at most 100). Raise it when a workflow is cancelled more often than not.

Reads: the repository, its workflows, their runs and, for green runs with --expect-jobs, their jobs,
through GitHub's API. Changes nothing.
Calls: gh.
Exit codes: 0 nothing flagged, 1 at least one workflow flagged, 2 bad command line, 3 no workflow
has a finished run on the branch (nothing to judge), 4 gh failed.
"""
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common, flow  # noqa: E402
# The same rules as ci-first-red: cancelled, skipped and stale runs are not decisive, pull request
# runs are not the branch's own (lib/cistreaks.py).
from lib.cistreaks import NOT_DECISIVE, PULL_REQUEST_EVENTS, parse_time  # noqa: E402

GITHUB_JOB_EVENTS = {"dynamic"}   # GitHub's own generated runs (Dependabot updates): nothing to judge
AGE = re.compile(r"^(\d+)([mhd])$")
AGE_UNITS = {"m": 60, "h": 3600, "d": 86400}


def parse_age(text):
    """Seconds from "90m", "36h" or "7d"."""
    match = AGE.match(text.strip())
    if not match or int(match.group(1)) == 0:
        raise ValueError(f'--max-age takes a number and m, h or d, such as 36h or 7d; got "{text}"')
    return int(match.group(1)) * AGE_UNITS[match.group(2)]


def parse_expected(pairs):
    """{"workflow": ["job", ...]} from "WORKFLOW=job one,job two" options."""
    expected = {}
    for pair in pairs:
        workflow, _, jobs = pair.partition("=")
        names = [name.strip() for name in jobs.split(",") if name.strip()]
        if not workflow.strip() or not names:
            raise ValueError(f'--expect-jobs needs "WORKFLOW=job,job", got "{pair}"')
        expected.setdefault(workflow.strip(), []).extend(names)
    return expected


def names_of(workflow):
    """The names a workflow answers to on the command line: its name and its file name."""
    return {workflow.get("name") or "", os.path.basename(workflow.get("path") or "")} - {""}


def run_brief(raw):
    return {"id": raw["id"], "sha": raw["head_sha"], "conclusion": raw.get("conclusion"),
            "event": raw.get("event"), "created": raw.get("created_at"), "url": raw.get("html_url")}


def default_branch(repo):
    return (common.gh_api(f"repos/{repo}") or {}).get("default_branch") or "main"


def workflows_of(repo):
    """The active workflows, without GitHub's generated ones."""
    found = common.gh_api(f"repos/{repo}/actions/workflows?per_page=100", paginate=True, query=".workflows[]")
    return [workflow for workflow in found
            if workflow.get("state") == "active" and not (workflow.get("path") or "").startswith("dynamic/")]


def finished_runs(repo, workflow, branch, events, limit):
    """The workflow's own finished runs on the branch, newest first."""
    base = f"repos/{repo}/actions/workflows/{workflow['id']}/runs?branch={branch}&status=completed&per_page={limit}"
    raw_runs = []
    for event in events or [None]:
        raw_runs += common.gh_api(base + (f"&event={event}" if event else ""), query=".workflow_runs[]")
    own = [raw for raw in raw_runs
           if raw.get("head_branch") == branch and raw.get("event") not in PULL_REQUEST_EVENTS
           and raw.get("event") not in GITHUB_JOB_EVENTS and (not events or raw.get("event") in events)]
    return sorted(own, key=lambda raw: raw.get("created_at") or "", reverse=True)


def job_problems(repo, run_id, wanted):
    """"job missing: X" / "job skipped: X" for each wanted job the run lacks or skipped."""
    jobs = common.gh_api(f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100", paginate=True, query=".jobs[]")
    problems = []
    for name in wanted:
        # Exact name, or a matrix job: "sign (windows)" is one of the "sign" jobs.
        matching = [job for job in jobs if job.get("name") == name or (job.get("name") or "").startswith(name + " (")]
        if not matching:
            problems.append(f"job missing: {name}")
        elif all(job.get("conclusion") == "skipped" for job in matching):
            problems.append(f"job skipped: {name}")
    return problems


def judge(repo, workflow, branch, runs, now, max_age, wanted):
    """The record of one workflow, from its finished runs (newest first)."""
    decisive = [raw for raw in runs if raw.get("conclusion") not in NOT_DECISIVE]
    judged = decisive[0] if decisive else None
    record = {"workflow": workflow.get("name"), "path": workflow.get("path"), "branch": branch,
              "state": "none", "run": run_brief(judged) if judged else None,
              "newest": run_brief(runs[0]) if runs else None, "age_hours": None, "problems": []}
    if judged is None:
        if wanted:
            record["problems"].append("no run")
        elif max_age is not None and runs:
            record["problems"].append("stale: no decisive run (every one read was cancelled or skipped)")
        return record
    green = judged.get("conclusion") in common.PASSING_CONCLUSIONS
    record["state"] = "green" if green else "red"
    if not green:
        record["problems"].append("red")
    age = (now - parse_time(judged["created_at"])).total_seconds()
    record["age_hours"] = round(age / 3600, 1)
    if max_age is not None and age > max_age:
        record["problems"].append(f"stale: {age_text(age)} old")
    if green and wanted:
        record["problems"] += job_problems(repo, judged["id"], wanted)
    return record


def age_text(seconds):
    return f"{seconds / 86400:.1f} days" if seconds >= 86400 else f"{seconds / 3600:.1f} hours"


def as_text(record):
    run = record["run"]
    where = (f"run {run['id']} ({run['event']}, {age_text(record['age_hours'] * 3600)} ago)" if run
             else "no decisive run")
    if not record["problems"]:
        return f"ok    {record['workflow']} on {record['branch']}: {record['state']}, {where}"
    link = f" {run['url']}" if run and run.get("url") else ""
    return f"LOOK  {record['workflow']} on {record['branch']}: {'; '.join(record['problems'])}; {where}{link}"


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--branch", metavar="NAME")
    parser.add_argument("--events", default="", metavar="LIST")
    parser.add_argument("--max-age", metavar="AGE")
    parser.add_argument("--expect-jobs", action="append", default=[], metavar='"WORKFLOW=job,job"')
    parser.add_argument("--workflow", action="append", default=[], metavar="NAME")
    parser.add_argument("--exclude-workflow", action="append", default=[], metavar="NAME")
    parser.add_argument("--limit", type=int, default=20, metavar="N")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    if not 1 <= args.limit <= 100:
        parser.error("--limit must be between 1 and 100 (one page of GitHub's answer)")
    try:
        max_age = parse_age(args.max_age) if args.max_age else None
        expected = parse_expected(args.expect_jobs)
    except ValueError as error:
        parser.error(str(error))
    events = [event.strip() for event in args.events.split(",") if event.strip()]
    branch = args.branch or default_branch(args.repo)
    workflows = workflows_of(args.repo)
    if args.workflow:
        workflows = [w for w in workflows if names_of(w) & set(args.workflow)]
    workflows = [w for w in workflows if not names_of(w) & set(args.exclude_workflow)]
    unknown = set(expected) - set().union(*[names_of(w) for w in workflows])
    if unknown:
        parser.error(f"--expect-jobs names no workflow checked here: {', '.join(sorted(unknown))}")
    now = flow.utc_now()
    found_runs, flagged = False, False
    for workflow in workflows:
        wanted = [job for name in sorted(names_of(workflow)) for job in expected.get(name, [])]
        runs = finished_runs(args.repo, workflow, branch, events, args.limit)
        found_runs = found_runs or bool(runs)
        record = judge(args.repo, workflow, branch, runs, now, max_age, wanted)
        flagged = flagged or bool(record["problems"])
        if args.format == "text":
            print(as_text(record))
        else:
            common.write_record(record)
    if args.format == "text":
        print(f"{len(workflows)} workflow(s) on {branch}, {'some need a look' if flagged else 'nothing flagged'}")
    if flagged:
        return common.NO
    return common.OK if found_runs else common.NOT_YET


if __name__ == "__main__":
    common.main_wrapper(main)
