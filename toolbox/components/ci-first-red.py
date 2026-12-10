#!/usr/bin/env python3
"""ci-first-red: is a branch's CI red, since which run, and which pull request merged just before?

What it does
  Lists the branch's finished runs (newest first, up to --limit) that the branch itself started:
  pushes, schedules, manual starts; never pull request runs, whose branch name only looks the same.
  For each workflow, it reads its runs from the newest back:
  - the newest decisive run passed: the workflow is green;
  - it failed: the workflow is red, and it walks back through the failures to the first one of this
    red streak (the run just after the last green one). That run's commit is where it broke.
  Cancelled and skipped runs are not decisive (a newer push often cancels a run): they are passed over.
  For the first red run's commit it asks GitHub which pull request it belongs to (the merge commit
  of a pull request, usually): the pull request that merged just before CI turned red.
  One record per workflow:
  {"workflow", "branch", "state": "red" | "green", "latest": {run}, "first_red": {run} | null,
   "last_green": {run} | null, "red_runs": 3, "pull_request": {"number", "title", "url"} | null}
  where {run} is {"id", "sha", "conclusion", "event", "created", "url"}. "last_green": null with a
  red state means every run looked at was red: raise --limit to see further back.

Why
  When the main branch turns red, every merge waits on it, and the first question is always the
  same: since when, and after which merge? Answering it by scrolling the Actions page took long
  enough that more merges landed on the red base in the meantime. The newest run is not the answer
  (it shows that it is red, not where it broke), and a cancelled run is not a failure.

Usage
  ci-first-red.py                                   the main branch of the current repository
  ci-first-red.py --branch develop --format text
  ci-first-red.py --workflow CI --limit 100
  ci-first-red.py --exclude-workflow "Nightly probe" --format text

Options
  --branch NAME     the branch (default main).
  --workflow NAME   only this workflow (repeat for several).
  --exclude-workflow NAME   leave this workflow out (repeat): scheduled or probe workflows that do
                    not gate merges, whose red says nothing about the code being merged.
  --limit N         how many finished runs to read, newest first (default 50, at most 100).

Reads: the branch's runs and one commit's pull requests through GitHub's API. Changes nothing.
Calls: gh.
Exit codes: 0 every workflow is green, 1 at least one is red, 2 bad command line, 3 no finished run
was found, 4 gh failed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402
# Runs that say nothing about the code (a newer push cancelled them, or a condition skipped them),
# and the events of pull request runs: the same rules as outcome-log and daily-numbers (lib/cistreaks.py).
from lib.cistreaks import NOT_DECISIVE, PULL_REQUEST_EVENTS  # noqa: E402,F401

GITHUB_JOB_EVENTS = {"dynamic"}


def run_brief(raw):
    return {"id": raw["id"], "sha": raw["head_sha"], "conclusion": raw.get("conclusion"),
            "event": raw.get("event"), "created": raw.get("created_at"), "url": raw.get("html_url")}


def branch_runs(repo, branch, limit):
    """The branch's own finished runs, newest first, grouped by workflow (in order of appearance)."""
    raw_runs = common.gh_api(f"repos/{repo}/actions/runs?branch={branch}&status=completed&per_page={limit}",
                             query=".workflow_runs[]")
    by_workflow = {}
    for raw in raw_runs:
        if raw.get("event") in PULL_REQUEST_EVENTS or raw.get("head_branch") != branch:
            continue
        # GitHub's own jobs (Dependabot's update runs, event "dynamic") test nothing in the
        # branch's code, and each one is named after its update, so no name can exclude them.
        if raw.get("event") in GITHUB_JOB_EVENTS:
            continue
        by_workflow.setdefault(raw.get("name") or str(raw.get("workflow_id")), []).append(raw)
    for runs in by_workflow.values():
        runs.sort(key=lambda raw: raw.get("created_at") or "", reverse=True)
    return by_workflow


def judge(workflow, branch, runs):
    """The record of one workflow, from its runs (newest first)."""
    decisive = [raw for raw in runs if raw.get("conclusion") not in NOT_DECISIVE]
    record = {"workflow": workflow, "branch": branch, "state": "green", "latest": run_brief(runs[0]),
              "first_red": None, "last_green": None, "red_runs": 0, "pull_request": None}
    if not decisive or decisive[0].get("conclusion") in common.PASSING_CONCLUSIONS:
        return record
    reds = []
    for raw in decisive:
        if raw.get("conclusion") in common.PASSING_CONCLUSIONS:
            record["last_green"] = run_brief(raw)
            break
        reds.append(raw)
    record.update(state="red", latest=run_brief(decisive[0]), first_red=run_brief(reds[-1]), red_runs=len(reds))
    return record


def pull_request_of(repo, sha):
    """The merged pull request a commit belongs to, or None (a direct push)."""
    pulls = common.gh_api(f"repos/{repo}/commits/{sha}/pulls")
    for pull in pulls or []:
        if pull.get("merged_at"):
            return {"number": pull["number"], "title": pull.get("title"), "url": pull.get("html_url")}
    return None


def as_text(record):
    if record["state"] == "green":
        return f"{record['workflow']} on {record['branch']}: green (run {record['latest']['id']})"
    first = record["first_red"]
    pull = record["pull_request"]
    after = f", first red after #{pull['number']} {pull['title']}" if pull else ", not from a pull request"
    since = "" if record["last_green"] else f" (red in all {record['red_runs']} runs read; raise --limit)"
    return (f"{record['workflow']} on {record['branch']}: RED for {record['red_runs']} run(s) since run "
            f"{first['id']} at {first['sha'][:12]} ({first['created']}){after}{since}")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--branch", default="main", metavar="NAME")
    parser.add_argument("--workflow", action="append", default=[], metavar="NAME")
    parser.add_argument("--exclude-workflow", action="append", default=[], metavar="NAME")
    parser.add_argument("--limit", type=int, default=50, metavar="N")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    if not 1 <= args.limit <= 100:
        parser.error("--limit must be between 1 and 100 (one page of GitHub's answer)")
    by_workflow = branch_runs(args.repo, args.branch, args.limit)
    if args.workflow:
        by_workflow = {name: runs for name, runs in by_workflow.items() if name in args.workflow}
    by_workflow = {name: runs for name, runs in by_workflow.items() if name not in args.exclude_workflow}
    if not by_workflow:
        print(f"no finished run on {args.branch}", file=sys.stderr)
        return common.NOT_YET
    red = False
    for workflow, runs in by_workflow.items():
        record = judge(workflow, args.branch, runs)
        if record["state"] == "red":
            red = True
            record["pull_request"] = pull_request_of(args.repo, record["first_red"]["sha"])
        if args.format == "text":
            print(as_text(record))
        else:
            common.write_record(record)
    return common.NO if red else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
