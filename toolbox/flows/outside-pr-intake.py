#!/usr/bin/env python3
"""outside-pr-intake: take in a contributor's pull request the same way every time: size it, list
the review checks its diff triggers, pin the commit to review, and, once a person has reviewed that
commit, approve its CI runs for that commit only, wait for the CI verdict and draft the stamp. It
never merges. A dry run unless you add --apply.

What it does
  Stage 1, intake (no --approve-reviewed):
  1. pr-head: the pull request's state and head commit. That head is the one to review.
  2. Shape (pr-files | files-by-kind): how much of it is code to read line by line.
  3. review-checks: the sections of the review file its changed files trigger, read from the
     default branch (never the pull request's copy) through the map in --checks-config.
  4. With --apply: writes OUT/NUMBER-checklist.md (the head, the shape, the triggered checks, and
     the command for stage 2) and OUT/NUMBER-intake.json (the head that was pinned). Without it,
     the checklist goes to standard error and nothing is written.
  Stage 2, after the review (--approve-reviewed SHA, the commit the reviewer read):
  5. Refuses unless SHA is the head pinned at intake and is still the pull request's head
     (heads-moved): a review applies to one commit.
  6. ci-approve-for-commit SHA: approves the runs waiting for approval on that commit only (with
     --apply; a dry run lists them).
  7. The CI verdict on SHA: ci-wait with --apply (it waits), one look (ci-runs-for-commit |
     ci-verdict) in a dry run.
  8. stamp-from-pr-body: a stamp draft, OUT/NUMBER-stamp.md (with --apply), for a person to edit
     and post with merge-pinned (recipes/merge-pinned.sh NUMBER SHA OUT/NUMBER-stamp.md).
  Events (JSON Lines on standard output, and in --log FILE): pull-request, shape, checks,
  checklist, refused, head-moved, ci-approval, ci-verdict, stamp-draft, handed-over.

Why
  Contributors' pull requests were taken in by hand, a little differently each time: one review
  used the checklist from the pull request's own branch (which had dropped a check), one approved
  "all waiting runs" and so ran a commit pushed after the review with the repository's CI rights,
  and one stamp was written before CI had finished. The flow ties every step to the commit pinned
  at intake, takes the checks from the default branch, and stops before the merge: merging stays a
  person's decision.

Usage
  outside-pr-intake.py 123 --out runs/ --checks-config-from-base .github/review-map.json            dry run
  outside-pr-intake.py 123 --out runs/ --checks-config ~/review-map.json --apply
  ... a person reviews the pinned commit against runs/123-checklist.md ...
  outside-pr-intake.py 123 --out runs/ --checks-config ~/review-map.json --approve-reviewed <SHA> --apply

Options
  NUMBER                      the pull request.
  --out DIR                   where the checklist, intake state and stamp draft go (required).
  --checks-config FILE | --checks-config-from-base PATH
                              review-checks' map of paths to review sections (one is required).
  --base REF                  read "-from-base" files with git from REF in the current checkout
                              instead of through GitHub.
  --kinds FILE                files-by-kind's own patterns (optional).
  --approve-reviewed SHA      stage 2: the full commit the reviewer read.
  --timeout, --interval, --expect, --allow-red-file
                              passed to ci-wait (and --expect, --allow-red-file to ci-verdict).
  --log FILE                  also append every event to this file (only with --apply).
  --repo OWNER/NAME           the GitHub repository (default: the current folder's).

Reads: the pull request, its files, CI runs and description through gh; the review file and map.
Changes (only with --apply): OUT/NUMBER-checklist.md, OUT/NUMBER-intake.json, OUT/NUMBER-stamp.md,
the log; in stage 2, approves the CI runs waiting on the reviewed commit. Never merges or comments.
Calls: pr-head, pr-files, files-by-kind, review-checks, heads-moved, ci-approve-for-commit,
ci-wait or ci-runs-for-commit and ci-verdict, stamp-from-pr-body (gh and git through them).
Exit codes: 0 intake done, or CI green on the reviewed commit; 1 refused (head moved, not the
pinned head, a review section missing) or CI red; 2 bad command line; 3 CI still pending (or the
wait timed out); 4 a piece failed.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "components"))
from lib import common, flow  # noqa: E402


def repo_options(args):
    return ["--repo", args.repo] if args.repo else []


def checks_options(args):
    """The options review-checks needs to read the map and the review file from the default branch."""
    found = (["--config", args.checks_config] if args.checks_config
             else ["--config-from-base", args.checks_config_from_base])
    return found + (["--base", args.base] if args.base else []) + repo_options(args)


def out_path(args, suffix):
    return os.path.join(args.out, f"{args.number}-{suffix}")


def write_file(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def pull_request(args):
    _, out = common.run_piece("pr-head", [str(args.number)] + repo_options(args))
    return json.loads(out.splitlines()[0])


def shape(args):
    """(kind counts, the text summary) of the pull request's files, and the file records."""
    _, files = common.run_piece("pr-files", [str(args.number)] + repo_options(args))
    kinds = ["--config", args.kinds] if args.kinds else []
    _, kinded = common.run_piece("files-by-kind", kinds, stdin_text=files)
    _, summary = common.run_piece("files-by-kind", kinds + ["--format", "text"], stdin_text=files)
    counts = {}
    for record in common.read_records(kinded.splitlines()):
        counts[record["kind"]] = counts.get(record["kind"], 0) + 1
    return counts, summary.strip(), files


def review_checks(args, files):
    code, records = common.run_piece("review-checks", checks_options(args), stdin_text=files)
    _, text = common.run_piece("review-checks", checks_options(args) + ["--format", "text"], stdin_text=files)
    return code, common.read_records(records.splitlines()), text.strip()


def checklist_text(args, pull, summary, checks):
    head = pull["head"]
    return (f"# Review of pull request #{args.number}: {pull['title']}\n\n"
            f"Review this commit, and only this one: `{head}`\n"
            f"(`git fetch origin pull/{args.number}/head` gives it; a later push needs a new intake.)\n\n"
            f"## Shape\n\n```text\n{summary}\n```\n\n"
            f"## Checks this change triggers\n\n{re.sub(r'(?m)^## ', '### ', checks)}\n\n"
            f"## When the review is done\n\n```text\n"
            f"outside-pr-intake.py {args.number} --out {args.out} ... --approve-reviewed {head} --apply\n```\n")


def intake(args, log):
    pull = pull_request(args)
    log.event("pull-request", number=args.number, state=pull["state"], head=pull["head"], branch=pull["branch"],
              head_repo=pull["head_repo"], title=pull["title"])
    if pull["state"] != "open":
        log.event("refused", reason=f"the pull request is {pull['state']}")
        return common.NO
    counts, summary, files = shape(args)
    log.event("shape", kinds=counts)
    code, sections, text = review_checks(args, files)
    log.event("checks", sections=[{"section": s["section"], "items": len(s["items"]), "found": s["found"]}
                                  for s in sections])
    checklist = checklist_text(args, pull, summary, text)
    if args.apply:
        write_file(out_path(args, "checklist.md"), checklist)
        write_file(out_path(args, "intake.json"),
                   json.dumps({"number": args.number, "head": pull["head"], "taken": flow.iso(flow.utc_now())}) + "\n")
        log.event("checklist", path=out_path(args, "checklist.md"), head=pull["head"])
    else:
        sys.stderr.write(checklist)
        log.event("checklist", dry_run=True, head=pull["head"], note="printed to standard error; nothing written")
    return common.NO if code == common.NO else common.OK


def pinned_head(args):
    try:
        with open(out_path(args, "intake.json"), encoding="utf-8") as handle:
            return json.load(handle)["head"]
    except (OSError, ValueError, KeyError):
        return None


def ci_verdict(args):
    """(exit code, verdict record) on the reviewed commit: a wait with --apply, one look without."""
    verdict_options = sum((["--expect", name] for name in args.expect), [])
    if args.allow_red_file:
        verdict_options += ["--allow-red-file", args.allow_red_file]
    if args.apply:
        code, out = common.run_piece("ci-wait", [args.approve_reviewed, "--timeout", str(args.timeout),
                                                 "--interval", str(args.interval)] + verdict_options + repo_options(args))
    else:
        _, runs = common.run_piece("ci-runs-for-commit", [args.approve_reviewed] + repo_options(args))
        code, out = common.run_piece("ci-verdict", verdict_options + repo_options(args), stdin_text=runs)
    records = common.read_records(out.splitlines())
    return code, records[-1] if records else {}


def after_review(args, log):
    sha = args.approve_reviewed
    pinned = pinned_head(args)
    if pinned != sha:
        log.event("refused", reviewed=sha, pinned=pinned,
                  reason="not the head pinned at intake: run the intake (stage 1) with --apply first, "
                         "and review the commit it pins")
        return common.NO
    code, out = common.run_piece("heads-moved", repo_options(args), stdin_text=f"{args.number} {sha}\n")
    moved = common.read_records(out.splitlines())[0]
    if moved.get("moved") or code != common.OK:
        log.event("head-moved", reviewed=sha, now=moved.get("head"), state=moved.get("state"),
                  note="nothing approved: take the pull request in again and review the new head")
        return common.NO
    # ci-approve-for-commit answers in sentences (one per run it approves, would approve, or leaves).
    _, out = common.run_piece("ci-approve-for-commit", [sha] + repo_options(args) + (["--apply"] if args.apply else []))
    log.event("ci-approval", sha=sha, dry_run=not args.apply, lines=out.strip().splitlines())
    code, verdict = ci_verdict(args)
    log.event("ci-verdict", sha=sha, verdict=verdict.get("verdict"), exit_code=code)
    add = f"Reviewed at {sha[:12]} against the triggered review checks; CI {verdict.get('verdict', 'unknown')} on that commit."
    _, stamp = common.run_piece("stamp-from-pr-body", [str(args.number), "--add", add] + repo_options(args))
    if args.apply:
        write_file(out_path(args, "stamp.md"), stamp)
    else:
        sys.stderr.write(stamp)  # the dry run shows the draft, like the checklist in stage 1
    log.event("stamp-draft", path=out_path(args, "stamp.md") if args.apply else None, dry_run=not args.apply)
    log.event("handed-over", number=args.number, sha=sha,
              next=f"edit the stamp, then recipes/merge-pinned.sh {args.number} {sha} {out_path(args, 'stamp.md')}")
    return code if code in (common.OK, common.NO, common.NOT_YET) else common.FAILED


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("number", type=int)
    parser.add_argument("--out", required=True, metavar="DIR")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--checks-config", metavar="FILE")
    group.add_argument("--checks-config-from-base", metavar="PATH")
    parser.add_argument("--base", metavar="REF")
    parser.add_argument("--kinds", metavar="FILE")
    parser.add_argument("--approve-reviewed", metavar="SHA")
    parser.add_argument("--timeout", type=int, default=5400, metavar="SECONDS")
    parser.add_argument("--interval", type=int, default=120, metavar="SECONDS")
    parser.add_argument("--expect", action="append", default=[], metavar="WORKFLOW")
    parser.add_argument("--allow-red-file", metavar="FILE")
    parser.add_argument("--log", metavar="FILE")
    parser.add_argument("--repo", metavar="OWNER/NAME")
    common.add_apply_option(parser, "write the checklist and stamp files and, in stage 2, approve the CI runs")
    args = parser.parse_args()
    if args.approve_reviewed and len(args.approve_reviewed) != 40:
        parser.error("--approve-reviewed needs the full 40-character SHA")
    log = flow.EventLog("outside-pr-intake", args.log if args.apply else None)
    return after_review(args, log) if args.approve_reviewed else intake(args, log)


if __name__ == "__main__":
    common.main_wrapper(main)
