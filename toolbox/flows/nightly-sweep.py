#!/usr/bin/env python3
"""nightly-sweep: once a day (or night), what happened in a repository since the last sweep, in one
dated report: new issues and pull requests, comments that look like paste-and-run lures, pull
requests whose heads moved since they were reviewed and, with --workflow-health, the default
branch's workflows that need a look. Writes the report and remembers where it stopped only with
--apply.

What it does
  1. Reads its state file: the last issue or pull request number handled, and the time of the last
     sweep. (First run: give --start-after N; comments are then scanned from 24 hours back.)
  2. New items: issues-since --after N. Every number above the last one, whatever its state or
     labels; never a search filter.
  3. Lures: comment-lure-scan --since <last sweep> over every issue and pull request comment.
  4. Moved heads: heads-moved over the pins file (--pins), "NUMBER SHA" per reviewed pull request:
     the ones whose head moved, or that were merged or closed since.
  4b. With --workflow-health: workflow-health on the default branch (with --health-events,
     --health-max-age, --health-expect-jobs): workflows whose latest run is red, too old, or green
     without a job it exists for (release, scheduled and manual workflows never run on a pull
     request, so nothing else watches them).
  5. The report, Markdown, with links: OUT/sweep-YYYY-MM-DD.md (a second sweep the same day gets
     -2, -3, ...). With --apply it is written, and the state file is updated to the highest number
     seen and this sweep's start time. Without --apply nothing is written: the events say what
     would be, and --format text prints the report itself.
  Events (JSON Lines on standard output): new-items, lures, heads-moved, workflow-health (with
  --workflow-health), report, state-saved.

Why
  A morning sweep that used a search filter missed an issue opened and closed overnight, and a
  lure ("paste this PowerShell to fix the freeze") sat under a crash report for hours before anyone
  saw it. Remembering the last number and the last time makes the sweep complete; one report makes
  it quick to read; and the lure check runs every time, not when someone remembers. A failed run of
  a release workflow once sat red for days because only pull request checks were watched: hence the
  workflow check.

Usage
  nightly-sweep.py --state sweep.json --out reports/ --start-after 2290       first run, dry run
  nightly-sweep.py --state sweep.json --out reports/ --pins pins.txt --apply
  nightly-sweep.py --state sweep.json --out reports/ --format text           read the report now
  nightly-sweep.py ... --workflow-health --health-events push,schedule,workflow_dispatch --health-max-age 8d

Options
  --state FILE        {"last_number": N, "last_sweep": "2026-01-01T00:00:00Z"}; written with --apply.
  --out DIR           where the dated reports go.
  --start-after N     the last number already handled, when there is no state file yet.
  --pins FILE         reviewed heads, for heads-moved (optional).
  --trust LOGIN       comment authors comment-lure-scan skips (repeat), for example your own account.
  --workflow-health   also check the default branch's workflows (workflow-health).
  --health-events LIST, --health-max-age AGE, --health-expect-jobs "WORKFLOW=job,job" (repeat)
                      passed to workflow-health as --events, --max-age and --expect-jobs.
  --repo OWNER/NAME   the GitHub repository (default: the current folder's).
  --format            jsonl (default): the events; text: the report.

Reads: the state and pins files; issues, comments, accounts and pull requests through gh.
Changes (only with --apply): the report file and the state file. Never comments, labels or closes.
Calls: issues-since, comment-lure-scan, heads-moved, workflow-health (gh through them).
Exit codes: 0 swept, nothing needs a look; 1 swept, and a lure, a moved head or a workflow needs a look;
2 bad command line (no state file and no --start-after); 4 a piece failed.
"""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "components"))
from lib import common, flow  # noqa: E402


def load_state(args, started):
    """(last number, last sweep time) from the state file, or from --start-after on a first run."""
    if os.path.exists(args.state):
        with open(args.state, encoding="utf-8") as handle:
            state = json.load(handle)
        return int(state["last_number"]), state["last_sweep"]
    return args.start_after, flow.iso(started - datetime.timedelta(days=1))


def repo_options(args):
    return ["--repo", args.repo] if args.repo else []


def new_items(args, last_number):
    _, out = common.run_piece("issues-since", ["--after", str(last_number)] + repo_options(args))
    return common.read_records(out.splitlines())


def lures(args, since):
    argv = ["--since", since] + repo_options(args)
    for login in args.trust:
        argv += ["--trust", login]
    _, out = common.run_piece("comment-lure-scan", argv)
    return common.read_records(out.splitlines())


def moved_heads(args):
    if not args.pins:
        return []
    _, out = common.run_piece("heads-moved", [args.pins] + repo_options(args))
    return [r for r in common.read_records(out.splitlines()) if r.get("moved") or r.get("state") != "open"]


def workflow_health(args):
    """workflow-health's flagged records, or [] when --workflow-health is not given."""
    if not args.workflow_health:
        return []
    argv = repo_options(args)
    if args.health_events:
        argv += ["--events", args.health_events]
    if args.health_max_age:
        argv += ["--max-age", args.health_max_age]
    for pair in args.health_expect_jobs:
        argv += ["--expect-jobs", pair]
    _, out = common.run_piece("workflow-health", argv)
    return [record for record in common.read_records(out.splitlines()) if record.get("problems")]


def report_path(out_dir, day):
    """OUT/sweep-DAY.md, or -2, -3 ... when a sweep already wrote one that day."""
    path, count = os.path.join(out_dir, f"sweep-{day}.md"), 1
    while os.path.exists(path):
        count += 1
        path = os.path.join(out_dir, f"sweep-{day}-{count}.md")
    return path


def report(day, last_number, since, items, found, moved, workflows=None):
    """The Markdown report. Titles are other people's text: shown as code, never as links or HTML."""
    lines = [f"# Sweep {day}", "", f"Since #{last_number} and {since}.", ""]

    lines += [f"## New issues and pull requests ({len(items)})", ""]
    for item in items:
        title = (item.get("title") or "").replace("`", "'")
        lines.append(f"- [#{item['number']}]({item['url']}) {item['kind']}, {item['state']}, "
                     f"by {item['author']} ({item.get('author_association')}): `{title}`")

    lines += ([] if items else ["None."]) + ["", f"## Comments that look like paste-and-run lures ({len(found)})", ""]
    if found:
        lines += ["Do not run anything from them. Read each one, then hide or report it by hand.", ""]
    for record in found:
        age = record["account_age_days"]
        age_text = "account age unknown" if age is None else f"account {age} day(s) old"
        lines.append(f"- [comment {record['id']}]({record['url']}) on #{record['issue']} by {record['author']} "
                     f"({age_text}): {', '.join(record['rules'])}")

    lines += ([] if found else ["None."]) + ["",
              f"## Reviewed pull requests that moved or are no longer open ({len(moved)})", ""]
    for record in moved:
        lines.append(f"- #{record['number']} {record['state']}: pinned {record['pinned'][:12]}, "
                     f"now {(record.get('head') or '')[:12]}")
    if not moved:
        lines.append("None.")
    if workflows is not None:
        lines += ["", f"## Workflows on the default branch that need a look ({len(workflows)})", ""]
        for record in workflows:
            run = record.get("run") or {}
            link = f"[run {run['id']}]({run['url']})" if run.get("url") else "no decisive run"
            name = (record.get("workflow") or "").replace("`", "'")
            lines.append(f"- `{name}` on {record['branch']}: {'; '.join(record['problems'])} ({link})")
        if not workflows:
            lines.append("None.")
    return "\n".join(lines).rstrip("\n") + "\n"


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--state", required=True, metavar="FILE")
    parser.add_argument("--out", required=True, metavar="DIR")
    parser.add_argument("--start-after", type=int, metavar="N")
    parser.add_argument("--pins", metavar="FILE")
    parser.add_argument("--trust", action="append", default=[], metavar="LOGIN")
    parser.add_argument("--repo", metavar="OWNER/NAME")
    parser.add_argument("--workflow-health", action="store_true")
    parser.add_argument("--health-events", metavar="LIST")
    parser.add_argument("--health-max-age", metavar="AGE")
    parser.add_argument("--health-expect-jobs", action="append", default=[], metavar='"WORKFLOW=job,job"')
    common.add_format_option(parser)
    common.add_apply_option(parser, "write the report and update the state file")
    args = parser.parse_args()
    if not os.path.exists(args.state) and args.start_after is None:
        parser.error(f"{args.state} does not exist yet: give --start-after N for the first run")
    started = flow.utc_now()
    last_number, since = load_state(args, started)
    quiet = args.format == "text"
    log = flow.EventLog("nightly-sweep") if not quiet else None

    def event(name, **fields):
        if log:
            log.event(name, **fields)

    items = new_items(args, last_number)
    event("new-items", after=last_number, count=len(items), numbers=[item["number"] for item in items])
    found = lures(args, since)
    event("lures", since=since, count=len(found), comments=[record["id"] for record in found])
    moved = moved_heads(args)
    event("heads-moved", count=len(moved), numbers=[record["number"] for record in moved])
    flagged = workflow_health(args)
    if args.workflow_health:
        event("workflow-health", count=len(flagged), workflows=[record["workflow"] for record in flagged])

    day = started.strftime("%Y-%m-%d")
    text = report(day, last_number, since, items, found, moved, flagged if args.workflow_health else None)
    path = report_path(args.out, day)
    if quiet:
        print(text, end="")
    if args.apply:
        os.makedirs(args.out, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        state = {"last_number": max([last_number] + [item["number"] for item in items]),
                 "last_sweep": flow.iso(started)}
        with open(args.state, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
            handle.write("\n")
        event("report", path=path, written=True)
        event("state-saved", **state)
    else:
        event("report", path=path, written=False, note="dry run: nothing written; --format text shows it")
    return common.NO if found or moved or flagged else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
