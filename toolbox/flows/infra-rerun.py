#!/usr/bin/env python3
"""infra-rerun: for a failed CI run, decide whether its failures are infrastructure (a rate limit, a
package mirror's server error, a runner that went away) or real, rerun the run's failed jobs once
when every one of them is infrastructure, and write it down. A real failure is never rerun. A dry
run unless you add --apply.

What it does
  The runs: --run ID (repeat), or every failed run of a commit (--sha, through ci-runs-for-commit).
  For each run:
  1. If the log (--log) already says this run was rerun, it is left alone ("already-rerun"): once
     means once, across invocations too.
  2. Its failed jobs, their error lines and a first sort (ci-failed-jobs | ci-log-errors |
     ci-is-infra). No failed job: "not-failed".
  3. If any failed job looks real, nothing is rerun ("real-failure", with the jobs and their lines).
     GitHub reruns a run's failed jobs together, so rerunning the infrastructure ones would rerun
     the real one too; and the run stays red until the real failure is fixed anyway.
  4. Every failed job looks like infrastructure: ci-rerun-once --run ID reruns them (with --apply),
     and refuses a run that was rerun before ("rerun", "would-rerun" or "refused").
  Events: already-rerun, not-failed, real-failure, would-rerun, rerun, refused, no-failed-runs.
  Every event is one JSON line on standard output and, with --apply, appended to --log: that line
  is the record that the rerun happened and why ("one infrastructure rerun of <jobs>: <reasons>").

Why
  The rule is "no rerun until green". Mirror 503s and API rate limits still failed jobs every day,
  and people reran them by hand, sometimes twice, sometimes along with a real failure in the same
  run, and seldom wrote it down. The exception (one rerun, said as such, only for infrastructure)
  is easy to state and easy to bend; here it is code: the sort is ci-is-infra's, the "once" is
  ci-rerun-once's and the log's, and a real failure has no path to a rerun.

Usage
  infra-rerun.py --run 123456789                                     dry run: what it would do
  infra-rerun.py --run 123456789 --log reruns.log --apply
  infra-rerun.py --sha <full sha> --log reruns.log --apply           every failed run of a commit
  infra-rerun.py --run 123456789 --pattern "mirror.example.org.*timed out=our mirror"

Options
  --run ID          a run to look at (repeat).
  --sha SHA         instead: every failed run of this commit (the latest run of each workflow).
  --log FILE        the rerun log, read for runs already rerun and appended to (required with
                    --apply).
  --pattern TEXT    one more infrastructure shape, "REGEX=NAME", passed to ci-is-infra (repeat).
  --max-lines N     error lines kept per job (default 10).
  --repo OWNER/NAME the GitHub repository (default: the current folder's).

Reads: the runs, their failed jobs and logs through GitHub's API; the log file.
Changes (only with --apply): reruns the failed jobs of runs whose failures are all infrastructure;
appends to the log.
Calls: ci-runs-for-commit, ci-failed-jobs, ci-log-errors, ci-is-infra, ci-rerun-once (gh through them).
Exit codes: 0 every failed run was rerun (or would be), or nothing had failed; 1 at least one run has
a real failure or was refused; 2 bad command line; 4 a piece failed.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "components"))
from lib import common, flow  # noqa: E402


def repo_options(args):
    return ["--repo", args.repo] if args.repo else []


def runs_to_check(args):
    """The run ids: from --run, or the failed runs of --sha."""
    if args.run:
        return list(dict.fromkeys(args.run))
    _, out = common.run_piece("ci-runs-for-commit", [args.sha] + repo_options(args))
    return [run["id"] for run in common.read_records(out.splitlines())
            if run["status"] == "completed" and run["conclusion"] not in common.PASSING_CONCLUSIONS]


def already_rerun(path):
    """The run ids the log says were rerun."""
    if not path or not os.path.exists(path):
        return set()
    done = set()
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            try:
                record = json.loads(line)
            except ValueError:
                continue   # a line a person added by hand: not ours to judge
            if record.get("event") == "rerun":
                done.add(record.get("run"))
    return done


def handle_run(args, log, run_id, rerun_before):
    """Steps 1 to 4 for one run. True when it ended well (rerun, would rerun, nothing failed)."""
    if run_id in rerun_before:
        log.event("already-rerun", run=run_id, note="the log says it was rerun once already")
        return False
    infra_args = []
    for pattern in args.pattern:
        infra_args += ["--pattern", pattern]
    jobs = flow.triage_run(run_id, repo_options(args), args.max_lines, infra_args)
    if not jobs:
        log.event("not-failed", run=run_id)
        return True
    real = [job for job in jobs if not job["infra"]]
    if real:
        log.event("real-failure", run=run_id, jobs=jobs, note="a real failure is never rerun")
        return False
    reasons = sorted({job["infra_reason"] for job in jobs})
    names = [job["job"] for job in jobs]
    code, out = common.run_piece("ci-rerun-once", ["--run", str(run_id)] + repo_options(args)
                                 + (["--apply"] if args.apply else []))
    if code != common.OK:
        log.event("refused", run=run_id, jobs=names, reason=out.strip())
        return False
    log.event("rerun" if args.apply else "would-rerun", run=run_id, jobs=names, reasons=reasons,
              said_as=f"one infrastructure rerun of {', '.join(names)}: {', '.join(reasons)}")
    return True


def main():
    parser = common.new_parser(__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--run", action="append", type=int, metavar="ID")
    source.add_argument("--sha", metavar="SHA")
    parser.add_argument("--log", metavar="FILE")
    parser.add_argument("--pattern", action="append", default=[], metavar="REGEX=NAME")
    parser.add_argument("--max-lines", type=int, default=10, metavar="N")
    parser.add_argument("--repo", metavar="OWNER/NAME")
    common.add_apply_option(parser, "rerun the failed jobs of runs whose failures are all infrastructure")
    args = parser.parse_args()
    if args.apply and not args.log:
        parser.error("--apply needs --log: a rerun is written down, always")
    log = flow.EventLog("infra-rerun", args.log if args.apply else None)
    rerun_before = already_rerun(args.log)
    run_ids = runs_to_check(args)
    if not run_ids:
        log.event("no-failed-runs", sha=args.sha, note="no finished run of this commit failed")
    all_well = True
    for run_id in run_ids:
        all_well = handle_run(args, log, run_id, rerun_before) and all_well
    return common.OK if all_well else common.NO


if __name__ == "__main__":
    common.main_wrapper(main)
