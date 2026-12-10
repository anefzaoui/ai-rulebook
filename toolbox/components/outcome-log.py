#!/usr/bin/env python3
"""outcome-log: what became of every pull request merged in a date range: reverted, followed by a
fix, a bug report linked to it, main's CI turned red by it, or clean. One record per merged pull
request, ready to be kept as a log and read back by daily-numbers and the risk replay.

What it does
  1. The merged pull requests: GitHub's list of closed pull requests, newest updated first, one call
     per page of 100, until the pages are older than --since. Kept: those merged in [--since, --until].
     Pull requests merged after --until are read too, as possible fixes of earlier ones.
  2. The main branch's history in this checkout (git log --base, fetch it first): each merged pull
     request's merge commit, and the later commits.
  3. For each merged pull request, mechanically:
     - "reverted_by": a later commit on main that says "This reverts commit <its merge commit>", or a
       later pull request whose title starts with "Revert" and names it (#N or its title);
     - "follow_ups": a later merged pull request or main commit within --fix-days whose title or
       body ties a fix to it (--fix-ref patterns, e.g. "regression from #N"), or a later main commit
       within --fix-days whose subject says "fix" and that changes lines this pull request wrote
       (git blame of the fix's parent on the lines the fix removed or changed: "same lines");
     - "bug_issues": issues labelled --bug-label, opened after the merge, whose text names it (an
       issue naming many pull requests: only through the --fix-ref patterns);
     - "turned_main_red": with --ci, the workflows whose red streak on main began at its merge
       commit (lib/cistreaks.py, the same rules as ci-first-red);
     - "row": the brief or role that produced it, when its stamp (--stamps) or description has a
       line matching --row-pattern;
     - "outcome": the worst of reverted, follow-up fix, bug, main red, else clean; "bad": not clean;
     - "caught_by": always empty here: "which check would have caught it" is a person's answer.
  With --update FILE, the records are merged into FILE (one JSON line per pull request, sorted by
  number): new ones added, known ones refreshed, and whatever a person wrote in "caught_by" or in a
  field starting with "note" kept. That is how a log is backfilled and then kept up day by day.

Why
  Review comments are opinions, and a rule judged by how many comments it produced keeps growing.
  What happened after a merge has one source of truth: it was reverted, or fixed again, or reported,
  or it turned main red. Counting those per merge tells which checks earn their keep and which
  rules can go, and points at the misses that need a better design, a test or a checklist line.

Usage
  outcome-log.py --since 2026-11-10 --format text
  outcome-log.py --since 2026-11-10 --until 2026-12-09 --ci --ci-workflow CI --update outcomes.jsonl
  outcome-log.py --since 2026-12-09 --stamps 'stamps/{number}.md' --update outcomes.jsonl   daily

Options
  --since DATE, --until DATE   the merge dates (YYYY-MM-DD, UTC; --until is inclusive, default today).
  --base REF            the main branch in this checkout (default origin/main).
  --fix-days N          how long after a merge a fix still counts as its follow-up (default 14).
  --fix-ref REGEX       a pattern whose group 1 is the number of the pull request a later one fixes
                        (repeat; default: "regression/broke/caused by/introduced in/follow-up to ...
                        #N" and "fix ... from #N").
  --fix-word REGEX      what a main commit's subject must hold to count as a fix (default: "fix" as
                        a verb, or "regression"; not "fixes #12", an issue the change closes).
  --blame-skip PATTERN  files whose lines are never blamed (repeat; default changelogs, roadmaps,
                        lock files, translation catalogs: append-only or generated).
  --bug-label NAME      the label of bug reports (default "bug"); "" to skip issues.
  --bug-max-refs N      an issue naming more pull requests than this (a collecting list) links only
                        through the --fix-ref patterns, never by a bare "#N" (default 3).
  --ci                  read main's runs for red streaks (one call per page of 100 runs).
  --ci-workflow NAME, --ci-exclude NAME   only / not these workflows (repeat).
  --stamps TEMPLATE     where stamps are, "{number}" filled in (optional).
  --row-pattern REGEX   group 1 names the row or brief (default "^(?:row|role|brief)\\s*:\\s*([\\w./-]+)").
  --update FILE         merge into this log file (written atomically) instead of printing records.

Reads: pull requests, issues and (with --ci) runs through GitHub's API, list calls only; git log,
git diff and git blame in this checkout; stamp files. Changes nothing, except FILE with --update.
Calls: gh, git.
Exit codes: 0 done, 2 bad command line, 4 gh or git failed.
"""
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import cistreaks, common  # noqa: E402
from lib.difflines import old_ranges  # noqa: E402
from lib.pathmatch import matches_any  # noqa: E402

DEFAULT_FIX_REFS = [
    r"(?i)(?:regress\w*|\bbroke\b|\bbroken\b|caused by|introduced (?:in|by)|follow[- ]?up (?:to|of|for))"
    r"[^\n]{0,60}?(?:#|/pull/)(\d+)",
    r"(?i)\bfix\w*\b[^\n]{0,40}?\bfrom\s+(?:#|/pull/)(\d+)",
]
DEFAULT_BLAME_SKIP = ["CHANGELOG*", "ROADMAP*", "changes/**", "*.lock", "package-lock.json", "*.po", "*.pot",
                      "*.tsv", "_locales/**"]
# "fix" as a verb about this code, not "fixes #12" (an issue the change closes).
DEFAULT_FIX_WORD = r"^(?:fix|hotfix)\b|\bfix(?:es|ed)?\b(?!\s*\(?#\d)(?!\s+(?:for|to) #)|\bregress"
DEFAULT_ROW = r"(?im)^(?:row|role|brief)\s*:\s*([\w./-]+)"
OUTCOME_ORDER = ("reverted", "follow-up fix", "bug", "main red")
KEPT_FIELDS = ("caught_by",)   # and every field starting with "note": a person's answers
REVERTS = re.compile(r"This reverts commit ([0-9a-f]{7,40})")


def day(text, end=False):
    moment = datetime.datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc)
    return moment + datetime.timedelta(days=1) if end else moment


def merged_pulls(repo, since):
    """Every pull request merged since `since` (a datetime), from the closed list, newest updated first."""
    found, page = [], 1
    while True:
        batch = common.gh_api(f"repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100&page={page}")
        for raw in batch or []:
            if raw.get("merged_at") and cistreaks.parse_time(raw["merged_at"]) >= since:
                found.append(raw)
        # A pull request merged since `since` was updated since then too: older pages hold none.
        if not batch or len(batch) < 100 or cistreaks.parse_time(batch[-1]["updated_at"]) < since:
            return found
        page += 1


def bug_issues(repo, label, since):
    if not label:
        return []
    raw = common.gh_api(f"repos/{repo}/issues?state=all&labels={label}&since={since:%Y-%m-%dT%H:%M:%SZ}"
                        "&per_page=100", query=".[]", paginate=True)
    return [issue for issue in raw if "pull_request" not in issue]


def main_commits(base, since):
    """[(sha, unix time, subject, body)] of the main branch since `since`, oldest first."""
    out = common.run(["git", "log", "--reverse", "--format=%H%x1f%ct%x1f%s%x1f%b%x1e",
                      f"--since={since:%Y-%m-%dT%H:%M:%SZ}", base])
    commits = []
    for chunk in out.split("\x1e"):
        parts = chunk.strip("\n").split("\x1f")
        if len(parts) == 4:
            commits.append((parts[0], int(parts[1]), parts[2], parts[3]))
    return commits


def blamed_commits(fix_sha, skip):
    """The commits that wrote the lines a fix commit removed or changed (git blame of its parent)."""
    diff = common.run(["git", "diff", "-U0", "--no-color", "--no-renames", f"{fix_sha}^", fix_sha])
    owners = set()
    for path, ranges in old_ranges(diff).items():
        if matches_any(path, skip):
            continue
        argv = ["git", "blame", "--porcelain", f"{fix_sha}^"]
        for start, count in ranges[:20]:
            argv += ["-L", f"{start},+{count}"]
        try:
            out = common.run(argv + ["--", path])
        except common.ToolError:
            continue   # the file did not exist in the parent, or the range moved: nothing to blame
        owners.update(line.split()[0] for line in out.splitlines() if re.match(r"^[0-9a-f]{40} ", line))
    return owners


def row_of(pull, stamps, pattern):
    texts = []
    if stamps:
        path = stamps.format(number=pull["number"])
        if os.path.exists(path):
            with open(path, encoding="utf-8") as handle:
                texts.append(handle.read())
    texts.append(pull.get("body") or "")
    for text in texts:
        match = re.search(pattern, text)
        if match:
            return match.group(1)
    return None


def build(args):
    since, until = day(args.since), day(args.until, end=True)
    pulls = merged_pulls(args.repo, since)
    by_sha = {pull["merge_commit_sha"]: pull for pull in pulls if pull.get("merge_commit_sha")}
    merged = {pull["number"]: pull for pull in pulls}
    records = {}
    for pull in pulls:
        if cistreaks.parse_time(pull["merged_at"]) < until:
            records[pull["number"]] = {
                "number": pull["number"], "title": pull.get("title"), "author": (pull.get("user") or {}).get("login"),
                "author_association": pull.get("author_association"), "created_at": pull.get("created_at"),
                "merged_at": pull["merged_at"], "merge_sha": pull.get("merge_commit_sha"),
                "labels": [label.get("name") for label in pull.get("labels") or []],
                "row": row_of(pull, args.stamps, args.row_pattern), "reverted_by": [], "follow_ups": [],
                "bug_issues": [], "turned_main_red": [], "outcome": "clean", "bad": False, "caught_by": ""}

    def merged_time(number):
        return cistreaks.parse_time(merged[number]["merged_at"])

    def within_fix_days(number, moment):
        return merged_time(number) < moment <= merged_time(number) + datetime.timedelta(days=args.fix_days)

    # Later pull requests: reverts by title, fixes by reference.
    for later in pulls:
        later_time = cistreaks.parse_time(later["merged_at"])
        text = f"{later.get('title') or ''}\n{later.get('body') or ''}"
        if (later.get("title") or "").lower().startswith("revert"):
            for number, record in records.items():
                if number != later["number"] and merged_time(number) < later_time and (
                        f"#{number}" in later["title"] or (record["title"] and record["title"] in later["title"])):
                    record["reverted_by"].append({"number": later["number"], "sha": later.get("merge_commit_sha"),
                                                  "subject": later["title"]})
        for pattern in args.fix_ref or DEFAULT_FIX_REFS:
            for match in re.finditer(pattern, text):
                number = int(match.group(1))
                if number in records and number != later["number"] and within_fix_days(number, later_time):
                    entry = {"number": later["number"], "sha": later.get("merge_commit_sha"), "how": "names it",
                             "subject": later.get("title")}
                    if entry not in records[number]["follow_ups"]:
                        records[number]["follow_ups"].append(entry)

    # Main's commits: "This reverts commit X", and fix commits that change lines a merge wrote.
    fix_word = re.compile(args.fix_word, re.IGNORECASE)
    for sha, stamp, subject, body in main_commits(args.base, since):
        moment = datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc)
        fixer = by_sha.get(sha)
        for reverted in REVERTS.findall(body):
            for merge_sha, pull in by_sha.items():
                if merge_sha.startswith(reverted) and pull["number"] in records:
                    entry = {"number": fixer and fixer["number"], "sha": sha, "subject": subject}
                    if not any(item["sha"] == sha or (fixer and item["number"] == fixer["number"])
                               for item in records[pull["number"]]["reverted_by"]):
                        records[pull["number"]]["reverted_by"].append(entry)
        if not fix_word.search(subject) or subject.lower().startswith("revert"):
            continue
        for owner in blamed_commits(sha, args.blame_skip or DEFAULT_BLAME_SKIP):
            pull = by_sha.get(owner)
            if pull is None or pull["number"] not in records or owner == sha:
                continue
            if not within_fix_days(pull["number"], moment):
                continue
            entry = {"number": fixer and fixer["number"], "sha": sha, "how": "same lines", "subject": subject}
            known = records[pull["number"]]["follow_ups"]
            same = [item for item in known if item["sha"] == sha]
            if same and "same lines" not in same[0]["how"]:
                same[0]["how"] += ", same lines"   # named it and changed its lines: one fix, both signs
            elif not same:
                known.append(entry)

    # Bug reports that name a merged pull request and were opened after its merge.
    for issue in bug_issues(args.repo, args.bug_label, since):
        text = f"{issue.get('title') or ''}\n{issue.get('body') or ''}"
        opened = cistreaks.parse_time(issue["created_at"])
        named = set(int(n) for n in re.findall(r"(?:#|/pull/)(\d+)\b", text))
        if len(named) > args.bug_max_refs:
            # A collecting issue (a list of many items) names many pull requests in passing: only
            # its regression-style references count, never a bare mention.
            named = set(int(match.group(1)) for pattern in (args.fix_ref or DEFAULT_FIX_REFS)
                        for match in re.finditer(pattern, text))
        for number in named:
            if number in records and opened > merged_time(number) and issue["number"] not in records[number]["bug_issues"]:
                records[number]["bug_issues"].append(issue["number"])

    # Main's CI: the merges at which a red streak began.
    if args.ci:
        runs = cistreaks.branch_runs_since(args.repo, args.base.split("/", 1)[-1], f"{since:%Y-%m-%d}",
                                           args.ci_workflow, args.ci_exclude)
        for workflow, workflow_runs in runs.items():
            for streak in cistreaks.streaks(workflow_runs):
                pull = by_sha.get(streak["first_red"]["head_sha"])
                if pull and pull["number"] in records:
                    records[pull["number"]]["turned_main_red"].append(
                        {"workflow": workflow, "run": streak["first_red"]["id"],
                         "green_again": (streak["green_again"] or {}).get("created_at")})

    for record in records.values():
        kinds = [kind for kind, field in zip(OUTCOME_ORDER, ("reverted_by", "follow_ups", "bug_issues",
                                                             "turned_main_red")) if record[field]]
        record["outcome"] = kinds[0] if kinds else "clean"
        record["bad"] = bool(kinds)
    return [records[number] for number in sorted(records)]


def update_file(path, fresh):
    """Merge fresh records into the log at `path`, keeping a person's fields; atomic write."""
    known = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            known = {record["number"]: record for record in common.read_records(handle)}
    for record in fresh:
        old = known.get(record["number"], {})
        kept = {key: value for key, value in old.items() if (key in KEPT_FIELDS or key.startswith("note")) and value}
        known[record["number"]] = dict(record, **kept)
    temporary = f"{path}.{os.getpid()}.tmp"
    with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
        for number in sorted(known):
            handle.write(json.dumps(known[number]) + "\n")
    os.replace(temporary, path)
    return len(fresh), len(known)


def as_text(records):
    counts = {}
    for record in records:
        counts[record["outcome"]] = counts.get(record["outcome"], 0) + 1
    lines = [f"{len(records)} merged: " + ", ".join(f"{counts[kind]} {kind}" for kind in ("clean",) + OUTCOME_ORDER
                                                    if kind in counts)]
    for record in records:
        if record["bad"]:
            how = "; ".join(
                [f"reverted by {item['number'] and '#' + str(item['number']) or item['sha'][:12]}" for item in record["reverted_by"]]
                + [f"fix {item['number'] and '#' + str(item['number']) or item['sha'][:12]} ({item['how']})" for item in record["follow_ups"]]
                + [f"bug #{number}" for number in record["bug_issues"]]
                + [f"main red ({item['workflow']})" for item in record["turned_main_red"]])
            lines.append(f"#{record['number']} {record['outcome']}: {how}  [{(record['title'] or '')[:60]}]")
    return "\n".join(lines)


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--since", required=True, metavar="DATE")
    parser.add_argument("--until", default=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"),
                        metavar="DATE")
    parser.add_argument("--base", default="origin/main", metavar="REF")
    parser.add_argument("--fix-days", type=int, default=14, metavar="N")
    parser.add_argument("--fix-ref", action="append", default=[], metavar="REGEX")
    parser.add_argument("--fix-word", default=DEFAULT_FIX_WORD, metavar="REGEX")
    parser.add_argument("--bug-max-refs", type=int, default=3, metavar="N")
    parser.add_argument("--blame-skip", action="append", default=[], metavar="PATTERN")
    parser.add_argument("--bug-label", default="bug", metavar="NAME")
    parser.add_argument("--ci", action="store_true")
    parser.add_argument("--ci-workflow", action="append", default=[], metavar="NAME")
    parser.add_argument("--ci-exclude", action="append", default=[], metavar="NAME")
    parser.add_argument("--stamps", metavar="TEMPLATE")
    parser.add_argument("--row-pattern", default=DEFAULT_ROW, metavar="REGEX")
    parser.add_argument("--update", metavar="FILE")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    for value in (args.since, args.until):
        try:
            day(value)
        except ValueError:
            parser.error(f"dates are YYYY-MM-DD, not '{value}'")
    records = build(args)
    if args.update:
        fresh, total = update_file(args.update, records)
        print(f"{fresh} record(s) written into {args.update} ({total} in all)", file=sys.stderr)
    if args.format == "text":
        print(as_text(records))
    elif not args.update:
        for record in records:
            common.write_record(record)
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
