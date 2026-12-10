#!/usr/bin/env python3
"""ci-wait: wait until a commit's CI is decided (green or red), then print the verdict.

What it does
  Every --interval seconds it runs ci-runs-for-commit and ci-verdict on the commit. It stops when
  the verdict is red, or when it has been green twice in a row, --settle seconds apart. When
  --timeout runs out it looks once more (and, if that look is a first green, once more to confirm
  it): a slow job may have just finished. Then it gives up with "pending" (exit 3), which is never a
  pass, and says so in plain words: "CI wait timed out after N min; still running: CI / android"
  (the record gets "timed_out": true, "minutes" and "still_running").
  With --approve, every look also approves the runs of exactly this commit that wait for a
  maintainer's approval (ci-approve-for-commit --apply), never those of another commit.
  Progress goes to standard error, one line per look; the last verdict goes to standard output.

Why
  Waiting is where agents and scripts lie by accident. A watcher expired and its silence was read as
  success. Another one saw "green" seconds after an approval, when only the first workflow had been
  created and the others had not started yet. This one only says green when nothing is missing,
  nothing runs, and that stayed true for a while; and it says "pending" out loud when it gives up.
  A merge line gave up after ninety minutes because one slow job was still running; a minute later
  CI was green. Hence the last look, and the names of the jobs that were still running.
  Another waited forty minutes on an outside contributor's pull request it had just synced: the
  new head's runs only existed after the push, all of them waited for approval, and the approval
  had been given once, before the push. Approving while waiting fixes that.

Usage
  ci-wait.py <SHA>
  ci-wait.py <SHA> --timeout 3600 --interval 120 --expect CI
  pr-head.py 123 | ci-wait.py                     the commit from the "head" field
  ci-wait.py <SHA> --allow-red "Nightly fuzz=known, tracked in issue 42"
  ci-wait.py <FULL SHA> --approve                  approve this commit's waiting runs at every look

Options
  --interval SECONDS   time between looks (default 120). Each look costs two or more API calls.
  --settle SECONDS     green must be seen again after this long before it counts (default 60).
  --timeout SECONDS    give up after this long, plus the last look (default 5400, an hour and a half).
  --approve            approve this exact commit's runs that wait for approval, at every look (needs
                       the full 40-character SHA). Read the pull request's code first: an approved
                       run executes it with your CI's rights.
  --expect, --allow-red, --allow-red-file  passed to ci-verdict unchanged (see its help).

Reads: the commit's runs and failed jobs through GitHub's API, again at every look; when the time
runs out, the jobs still running. Changes nothing, except with --approve: it approves the waiting
runs of this commit.
Calls: gh (through ci-runs-for-commit, ci-verdict and, with --approve, ci-approve-for-commit).
Exit codes: 0 green, 1 red, 2 bad command line, 3 still pending or no runs when the time ran out, 4 gh failed.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def verdict_now(sha, args, running_jobs=False):
    """Run the two pieces once and return (exit code, verdict record)."""
    _, runs = common.run_piece("ci-runs-for-commit", [sha, "--repo", args.repo])
    verdict_args = ["--repo", args.repo] + (["--running-jobs"] if running_jobs else [])
    for name in args.expect:
        verdict_args += ["--expect", name]
    for pair in args.allow_red:
        verdict_args += ["--allow-red", pair]
    if args.allow_red_file:
        verdict_args += ["--allow-red-file", args.allow_red_file]
    code, out = common.run_piece("ci-verdict", verdict_args, stdin_text=runs)
    return code, common.read_records(out.splitlines())[0]


def waits_for_approval(verdict):
    """Whether a run of this commit waits for a maintainer (ci-verdict's "waiting" says so)."""
    return any(entry.endswith((": waiting for approval", ": action_required")) for entry in verdict["waiting"])


def approve(sha, args):
    """Approve the waiting runs of exactly this commit (ci-approve-for-commit, which leaves others)."""
    _, out = common.run_piece("ci-approve-for-commit", [sha, "--apply", "--repo", args.repo])
    for line in out.splitlines():
        print(f"ci-wait {sha[:12]}: {line}", file=sys.stderr)


def timed_out(verdict, minutes):
    """The pending verdict at the end of the time, with the jobs still running, by name."""
    running = verdict.get("running") or verdict["waiting"]
    final = dict(verdict, verdict="pending", timed_out=True, minutes=minutes, still_running=running)
    final["reason"] = (f"CI wait timed out after {minutes} min; still running: "
                       + (", ".join(running) or "nothing (a first green that could not be confirmed)"))
    return final


def wait_for(sha, args, sleep=time.sleep, clock=time.monotonic):
    """Look until decided; return the last (exit code, verdict). `sleep` and `clock` are for tests."""
    started = clock()
    deadline = started + args.timeout
    green_seen = past_deadline = confirming = False
    while True:
        # The looks after the deadline also ask which jobs still run, for the time-out's message.
        code, verdict = verdict_now(sha, args, running_jobs=past_deadline)
        waiting = "; ".join(verdict["waiting"][:3])  # the first few things it waits for
        print(f"ci-wait {sha[:12]}: {verdict['verdict']}" + (f" ({waiting})" if waiting else ""),
              file=sys.stderr)
        if verdict["verdict"] == "red":
            return code, verdict
        if getattr(args, "approve", False) and waits_for_approval(verdict):
            approve(sha, args)
        if verdict["verdict"] == "green":
            if green_seen:
                return code, verdict
            green_seen = True
            pause = args.settle
        else:
            green_seen = False
            pause = args.interval
        if clock() + pause > deadline:
            # Out of time. One last look first; a first green there still gets its confirming look.
            # A first green that could not be confirmed is still "pending".
            if past_deadline and not (verdict["verdict"] == "green" and not confirming):
                return common.NOT_YET, timed_out(verdict, round((clock() - started) / 60))
            confirming = past_deadline
            past_deadline = True
            print(f"ci-wait {sha[:12]}: the time limit is reached; one last look in {pause} s", file=sys.stderr)
        sleep(pause)


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("sha", nargs="?", help="the commit (default: the 'head' of a record on stdin)")
    parser.add_argument("--interval", type=int, default=120)
    parser.add_argument("--settle", type=int, default=60)
    parser.add_argument("--timeout", type=int, default=5400)
    parser.add_argument("--expect", action="append", default=[], metavar="WORKFLOW")
    parser.add_argument("--allow-red", action="append", default=[], metavar="NAME=REASON")
    parser.add_argument("--allow-red-file", metavar="FILE")
    parser.add_argument("--approve", action="store_true")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    sha = args.sha or next((r["head"] for r in common.read_records(sys.stdin) if r.get("head")), None)
    if not sha:
        parser.error("give a commit SHA, or pipe a record with a 'head' field")
    if args.approve and len(sha) != 40:
        parser.error("--approve needs the full 40-character SHA: a short one could match another commit")
    code, verdict = wait_for(sha, args)
    if args.format == "text":
        print(f"{verdict['verdict'].upper()} on {sha[:12]}")
        if verdict.get("reason"):
            print(f"  {verdict['reason']}")
        # Say what failed (and what was allowed to), so nobody has to ask a second piece.
        for entry in verdict["failing"]:
            print(f"  failed:  {entry['workflow']} / {entry['job']} (run {entry['run']})")
        for entry in verdict["allowed"]:
            print(f"  allowed: {entry['workflow']} / {entry['job']}: {entry['reason']}")
    else:
        common.write_record(verdict)
    return code


if __name__ == "__main__":
    common.main_wrapper(main)
