#!/usr/bin/env python3
"""daily-numbers: the few numbers that say whether merging is healthy, from the outcome log: merges,
reverts per 100 merges, follow-up fixes, time from open to merge, how long main was red, and each
urgent merge, for the last day and the last 30 days side by side.

What it does
  Reads an outcome log (outcome-log's records, one JSON line per merged pull request) and counts,
  for two windows ending at --until (default now): the last --days days (default 1) and the last
  --long days (default 30):
  - merges; reverts (records with "reverted_by") per 100 merges; follow-up fixes; bug reports;
    merges that turned main's CI red; all of them as "bad" per 100 merges;
  - the median and the 90th percentile of hours from a pull request's opening to its merge;
  - per row or brief (the records' "row"), merges and bad outcomes, where it is known;
  - with --ci, the hours main's CI was red in each window (lib/cistreaks.py, one call per page);
  - with --line-log (the merge line's JSON log), each urgent merge ("urgent" events of pull requests
    that were then merged), to be looked at again, and how many verifications were carried over
    or sent back for a re-check.
  --format text: a short table (about ten lines) for a daily heartbeat; jsonl: one record.

Why
  A rule is kept or dropped on evidence, and the evidence is what happened after merges, counted the
  same way every day. Reverts per 100 merges, not reverts, because the merge count grows; time to
  merge at the median and at p90, because the slow tail is where work waits; urgent merges listed
  one by one, because a lane that skips checks is only safe if every use is looked at afterwards.

Usage
  daily-numbers.py --log outcomes.jsonl --format text
  daily-numbers.py --log outcomes.jsonl --line-log line.log.jsonl --ci --ci-workflow CI --format text
  daily-numbers.py --log outcomes.jsonl --days 7 --until 2026-12-09

Options
  --log FILE          the outcome log (required).
  --days N            the short window in days (default 1); --long N the long one (default 30).
  --until DATE        the end of both windows (YYYY-MM-DD, end of that day UTC; default now).
  --line-log FILE     the merge line's JSON log (merge-line's LOG.jsonl), for urgent merges and
                      carry-overs.
  --ci, --ci-workflow NAME, --ci-exclude NAME, --branch NAME   main's red time (default branch main).

Reads: the log files; with --ci, the branch's runs through GitHub's API. Changes nothing.
Calls: gh (only with --ci).
Exit codes: 0 done, 2 bad command line, 4 a file could not be read or gh failed.
"""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import cistreaks, common  # noqa: E402

UTC = datetime.timezone.utc


def read_jsonl(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return common.read_records(handle)
    except OSError as error:
        raise common.ToolError(f"{path} could not be read: {error}")


def percentile(values, share):
    """The value below which `share` of the values lie (nearest rank), or None."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, int(-(-share * len(ordered) // 1)))   # ceil(share * n), at least 1
    return ordered[min(rank, len(ordered)) - 1]


def window_numbers(records, start, end):
    merged = [r for r in records if start <= cistreaks.parse_time(r["merged_at"]) < end]
    count = len(merged)

    def per_100(n):
        return round(100.0 * n / count, 1) if count else 0.0
    hours = [(cistreaks.parse_time(r["merged_at"]) - cistreaks.parse_time(r["created_at"])).total_seconds() / 3600
             for r in merged if r.get("created_at")]
    rows = {}
    for record in merged:
        row = rows.setdefault(record.get("row") or "unknown", {"merges": 0, "bad": 0})
        row["merges"] += 1
        row["bad"] += 1 if record.get("bad") else 0
    return {"merges": count,
            "reverts": sum(1 for r in merged if r.get("reverted_by")),
            "reverts_per_100": per_100(sum(1 for r in merged if r.get("reverted_by"))),
            "follow_up_fixes": sum(1 for r in merged if r.get("follow_ups")),
            "bugs": sum(1 for r in merged if r.get("bug_issues")),
            "turned_main_red": sum(1 for r in merged if r.get("turned_main_red")),
            "bad_per_100": per_100(sum(1 for r in merged if r.get("bad"))),
            "open_to_merge_hours_median": round(percentile(hours, 0.5), 1) if hours else None,
            "open_to_merge_hours_p90": round(percentile(hours, 0.9), 1) if hours else None,
            "rows": rows}


def line_numbers(events, start, end, merged_numbers):
    def inside(event):
        try:
            return start <= cistreaks.parse_time(event["time"][:19] + "Z") < end
        except (KeyError, ValueError):
            return False
    picked = [event for event in events if inside(event)]
    urgent = sorted({event["number"] for event in picked if event.get("event") == "urgent"
                     and event.get("number") in merged_numbers})
    return {"urgent_merges": urgent,
            "carried_over": sum(1 for event in picked if event.get("event") == "carried-over"),
            "rechecks": sum(1 for event in picked if event.get("event") == "recheck-needed")}


def as_text(report):
    short, long_ = report["short"], report["long"]
    labels = [("merges", "merges"), ("reverts / 100 merges", "reverts_per_100"),
              ("follow-up fixes", "follow_up_fixes"), ("bug reports linked", "bugs"),
              ("turned main red", "turned_main_red"), ("bad outcomes / 100", "bad_per_100"),
              ("open -> merge, median h", "open_to_merge_hours_median"),
              ("open -> merge, p90 h", "open_to_merge_hours_p90")]
    if "main_red_hours" in short:
        labels.append(("main red, hours", "main_red_hours"))
    head = f"{'':<24}{'last ' + str(report['days']) + ' d':>10}{'last ' + str(report['long_days']) + ' d':>12}"
    lines = [head] + [f"{label:<24}{'-' if short.get(key) is None else short[key]!s:>10}"
                      f"{'-' if long_.get(key) is None else long_[key]!s:>12}" for label, key in labels]
    known = {row: value for row, value in long_["rows"].items() if row != "unknown"}
    if known:
        lines.append("rows (30 d): " + "; ".join(f"{row} {v['merges']} merged, {v['bad']} bad"
                                                for row, v in sorted(known.items())))
    if "urgent_merges" in short:
        urgent = long_["urgent_merges"]
        lines.append(f"urgent merges ({report['long_days']} d): " + (", ".join(f"#{n}" for n in urgent) or "none")
                     + f"; carried over {long_['carried_over']}, re-checks {long_['rechecks']}")
    return "\n".join(lines)


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--log", required=True, metavar="FILE")
    parser.add_argument("--days", type=int, default=1, metavar="N")
    parser.add_argument("--long", type=int, default=30, metavar="N")
    parser.add_argument("--until", metavar="DATE")
    parser.add_argument("--line-log", metavar="FILE")
    parser.add_argument("--ci", action="store_true")
    parser.add_argument("--ci-workflow", action="append", default=[], metavar="NAME")
    parser.add_argument("--ci-exclude", action="append", default=[], metavar="NAME")
    parser.add_argument("--branch", default="main", metavar="NAME")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    if args.until:
        try:
            end = datetime.datetime.strptime(args.until, "%Y-%m-%d").replace(tzinfo=UTC) + datetime.timedelta(days=1)
        except ValueError:
            parser.error(f"--until is YYYY-MM-DD, not '{args.until}'")
    else:
        end = datetime.datetime.now(UTC)
    records = read_jsonl(args.log)
    report = {"until": end.strftime("%Y-%m-%dT%H:%M:%SZ"), "days": args.days, "long_days": args.long}
    windows = {"short": end - datetime.timedelta(days=args.days), "long": end - datetime.timedelta(days=args.long)}
    events = read_jsonl(args.line_log) if args.line_log else None
    runs = None
    if args.ci:
        runs = cistreaks.branch_runs_since(args.repo, args.branch, f"{windows['long']:%Y-%m-%d}",
                                           args.ci_workflow, args.ci_exclude)
    for name, start in windows.items():
        numbers = window_numbers(records, start, end)
        if events is not None:
            merged_numbers = {r["number"] for r in records if start <= cistreaks.parse_time(r["merged_at"]) < end}
            numbers.update(line_numbers(events, start, end, merged_numbers))
        if runs is not None:
            numbers["main_red_hours"] = round(cistreaks.red_seconds(runs, start, end) / 3600, 1)
        report[name] = numbers
    if args.format == "text":
        print(as_text(report))
    else:
        print(json.dumps(report))
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
