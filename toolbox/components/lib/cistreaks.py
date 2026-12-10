"""cistreaks: a branch's own CI runs over a time window, and its red streaks.

ci-first-red answers "is it red now, since when"; outcome-log asks "which merges turned it red" over
a month; daily-numbers asks "how long was it red". They read runs and judge them the same way, from
here: a run the branch itself started (never a pull request's run whose branch name only looks the
same), cancelled and skipped runs passed over (a newer push often cancels a run), and a red streak
that starts at the first failed run after a passing one.

- NOT_DECISIVE, PULL_REQUEST_EVENTS: the shared rules.
- branch_runs_since(repo, branch, since, ...): {workflow: [raw runs, oldest first]}.
- streaks(runs): [{"first_red", "last_red", "green_again"}] of one workflow's runs, oldest first.
- red_seconds(by_workflow, start, end): how long any workflow was red inside [start, end].
"""
import datetime

from lib import common

NOT_DECISIVE = ("cancelled", "skipped", "stale")
PULL_REQUEST_EVENTS = ("pull_request", "pull_request_target")


def parse_time(text):
    return datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)


def branch_runs_since(repo, branch, since, workflows=(), exclude=(), max_pages=10):
    """The branch's own finished runs created since `since` (YYYY-MM-DD), by workflow, oldest first.
    One API call per page of 100 runs, at most `max_pages`."""
    by_workflow = {}
    for page in range(1, max_pages + 1):
        raw_runs = common.gh_api(f"repos/{repo}/actions/runs?branch={branch}&status=completed&per_page=100"
                                 f"&created=%3E%3D{since}&page={page}", query=".workflow_runs[]")
        for raw in raw_runs:
            name = raw.get("name") or str(raw.get("workflow_id"))
            if raw.get("event") in PULL_REQUEST_EVENTS or raw.get("head_branch") != branch:
                continue
            if (workflows and name not in workflows) or name in exclude:
                continue
            by_workflow.setdefault(name, []).append(raw)
        if len(raw_runs) < 100:
            break
    for runs in by_workflow.values():
        runs.sort(key=lambda raw: raw.get("created_at") or "")
    return by_workflow


def streaks(runs):
    """The red streaks of one workflow's runs (oldest first): first and last red run, and the
    passing run that ended it (None: still red at the end of the list)."""
    found, current = [], None
    for raw in runs:
        conclusion = raw.get("conclusion")
        if conclusion in NOT_DECISIVE:
            continue
        if conclusion in common.PASSING_CONCLUSIONS:
            if current is not None:
                current["green_again"] = raw
                found.append(current)
                current = None
        elif current is None:
            current = {"first_red": raw, "last_red": raw, "green_again": None}
        else:
            current["last_red"] = raw
    if current is not None:
        found.append(current)
    return found


def red_seconds(by_workflow, start, end):
    """Seconds inside [start, end] (datetimes) during which at least one workflow was red: from a
    streak's first red run to the passing run that ended it (or `end`)."""
    spans = []
    for runs in by_workflow.values():
        for streak in streaks(runs):
            begin = max(parse_time(streak["first_red"]["created_at"]), start)
            finish = min(parse_time(streak["green_again"]["created_at"]) if streak["green_again"] else end, end)
            if finish > begin:
                spans.append((begin, finish))
    total, covered_until = 0.0, None   # overlapping streaks of two workflows count once
    for begin, finish in sorted(spans):
        if covered_until is not None:
            begin = max(begin, covered_until)
        if finish > begin:
            total += (finish - begin).total_seconds()
        covered_until = finish if covered_until is None else max(covered_until, finish)
    return total
