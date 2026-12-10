#!/usr/bin/env python3
"""main-red: when the main branch's CI turns red, hold the merge line and say why. It finds the first
red run and the pull request merged just before it, writes the merge line's hold file with that
reason, and reports the failing jobs with their error lines. The hold file is the only thing it
ever writes, and only with --apply.

What it does
  One look (or, with --watch, a look every --poll seconds until main is red or --until runs out):
  1. ci-first-red on the branch: per workflow, green or red, and for a red one the first run of the
     red streak, the pull request that merged just before it, and the newest red run.
  2. Main is green: event "green". Nothing else happens; an existing hold file is left alone (a
     person, or the step that fixed main, removes it).
  3. Main is red:
     - event "red" per red workflow (first red run, its commit, the pull request, how many runs);
     - the failing jobs of the newest red run, with their error lines and a first sort into
       infrastructure or real (ci-failed-jobs | ci-log-errors | ci-is-infra): event "failing-jobs";
     - with --apply, the hold file (--hold) is written with the reason, and the merge line, which
       watches it, takes no new entry and exits: event "held". A hold file that is already there
       is left as it is ("already-held"): someone else holds the line, maybe for this same reason.
       Without --apply: event "would-hold" and the text it would write.
  Events (JSON Lines): green, red, failing-jobs, held, already-held, would-hold, no-runs, watching,
  watch-ended.

Why
  The main branch turned red on a busy night, and the merge line kept merging onto it for an hour:
  each new merge was tested against a red base, and finding which merge broke it got harder with
  every one. Holding the line the moment main is red, with the reason written where the next
  person looks, stops that; finding the first red run (not the newest) points at the merge that
  broke it. It never reverts, reruns or fixes anything: that is a person's (or another flow's) call.

Usage
  main-red.py --hold line.hold                                 one look, dry run
  main-red.py --hold line.hold --apply --log main-red.log      one look; hold the line if red
  main-red.py --hold line.hold --watch --poll 300 --until 86400 --apply     watch for a day

Options
  --hold FILE         the merge line's hold file (the one merge-line --hold watches).
  --branch NAME       the main branch (default main).
  --workflow NAME     only these workflows (repeat); passed to ci-first-red.
  --limit N           how many finished runs ci-first-red reads (default 50).
  --max-lines N       error lines kept per failing job (default 10).
  --watch             look again every --poll seconds (default 300) until red, or --until seconds
                      (default 3600) have passed.
  --log FILE          also append every event to this file (only with --apply).
  --repo OWNER/NAME   the GitHub repository (default: the current folder's).

Reads: the branch's runs, the failing jobs and their logs, through GitHub's API.
Changes (only with --apply): the hold file, written once when main is red and no hold file exists.
Calls: ci-first-red, ci-failed-jobs, ci-log-errors, ci-is-infra (gh through them).
Exit codes: 0 green (or the watch ended green), 1 red, 2 bad command line, 3 no finished run found,
4 a piece failed.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "components"))
from lib import common, flow  # noqa: E402


def repo_options(args):
    return ["--repo", args.repo] if args.repo else []


def look(args):
    """(exit code of ci-first-red, its records)."""
    argv = ["--branch", args.branch, "--limit", str(args.limit)] + repo_options(args)
    for name in args.workflow:
        argv += ["--workflow", name]
    code, out = common.run_piece("ci-first-red", argv)
    return code, common.read_records(out.splitlines())


def failing_jobs(args, run_id):
    """The failing jobs of one run, with their error lines and an infrastructure verdict."""
    return flow.triage_run(run_id, repo_options(args), args.max_lines)


def hold_text(args, reds, jobs_by_workflow):
    """What the hold file says: why the line is held, and how to let it go on."""
    lines = [f"held by main-red: CI on {args.branch} is red.\n"]
    for record in reds:
        first, pull = record["first_red"], record["pull_request"]
        after = f", first red after #{pull['number']} ({pull['url']})" if pull else ", not after a pull request"
        lines.append(f"{record['workflow']}: red for {record['red_runs']} run(s) since run {first['id']} "
                     f"at {first['sha'][:12]} ({first['created']}){after}.\n")
        for job in jobs_by_workflow.get(record["workflow"], []):
            steps = ", ".join(job["failed_steps"]) or "no step named"
            kind = "looks like infrastructure" if job["infra"] else "looks real"
            lines.append(f"  failing: {job['job']} ({steps}); {kind}\n")
    lines.append(f"Delete this file when {args.branch} is green again, then start the merge line again.\n")
    return "".join(lines)


def handle_red(args, log, reds):
    """Report the red workflows and their failing jobs; hold the line (with --apply)."""
    jobs_by_workflow = {}
    for record in reds:
        log.event("red", workflow=record["workflow"], first_red=record["first_red"], red_runs=record["red_runs"],
                  pull_request=record["pull_request"], latest=record["latest"], last_green=record["last_green"])
        jobs = failing_jobs(args, record["latest"]["id"])
        jobs_by_workflow[record["workflow"]] = jobs
        log.event("failing-jobs", workflow=record["workflow"], run=record["latest"]["id"], jobs=jobs)
    text = hold_text(args, reds, jobs_by_workflow)
    if not args.apply:
        log.event("would-hold", hold=args.hold, text=text, note="dry run: the hold file was not written")
    elif os.path.exists(args.hold):
        log.event("already-held", hold=args.hold, note="a hold file is already there; it was left as it is")
    else:
        with open(args.hold, "w", encoding="utf-8") as handle:
            handle.write(text)
        log.event("held", hold=args.hold)


def look_once(args, log):
    """One look. Returns the exit code."""
    code, records = look(args)
    if code == common.NOT_YET:
        log.event("no-runs", branch=args.branch)
        return common.NOT_YET
    reds = [record for record in records if record["state"] == "red"]
    if not reds:
        log.event("green", branch=args.branch, workflows=[record["workflow"] for record in records])
        return common.OK
    handle_red(args, log, reds)
    return common.NO


def watch(args, log):
    """Look every --poll seconds until main is red or --until seconds have passed."""
    started = flow.clock()
    log.event("watching", branch=args.branch, poll=args.poll, until=args.until)
    while True:
        code, records = look(args)
        if any(record["state"] == "red" for record in records):
            handle_red(args, log, [record for record in records if record["state"] == "red"])
            return common.NO
        if flow.clock() - started >= args.until:
            log.event("watch-ended", branch=args.branch, red=False)
            return common.OK if code == common.OK else code
        flow.sleep(args.poll)


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--hold", required=True, metavar="FILE")
    parser.add_argument("--branch", default="main", metavar="NAME")
    parser.add_argument("--workflow", action="append", default=[], metavar="NAME")
    parser.add_argument("--limit", type=int, default=50, metavar="N")
    parser.add_argument("--max-lines", type=int, default=10, metavar="N")
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--poll", type=float, default=300, metavar="SECONDS")
    parser.add_argument("--until", type=float, default=3600, metavar="SECONDS")
    parser.add_argument("--log", metavar="FILE")
    parser.add_argument("--repo", metavar="OWNER/NAME")
    common.add_apply_option(parser, "write the hold file when the branch is red")
    args = parser.parse_args()
    log = flow.EventLog("main-red", args.log if args.apply else None)
    return watch(args, log) if args.watch else look_once(args, log)


if __name__ == "__main__":
    common.main_wrapper(main)
