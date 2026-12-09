#!/usr/bin/env python3
"""translation-catalog-sync: after a merge, bring the generated translation catalogs in step: run the
project's own generator from the default branch's copy, report the new untranslated texts of each
language, and refuse any catalog where the run changed a row the reviewers protected. A dry run
unless you add --apply.

What it does
  In --worktree, a checkout right after a merge, with nothing uncommitted:
  1. regenerate-after-merge: runs the generators of the config, only when their files are the base
     branch's own copy, and stages the files they write (with --apply; a dry run says what would
     run). A refused generator stops the flow.
  2. catalog-diff --before HEAD: compares each catalog with the last commit: per language, the
     texts that became untranslated, and any protected row whose text changed.
  3. With --apply, a catalog with a changed protected row is put back as it was at HEAD (git
     restore --staged --worktree): the generator does not get to overwrite a reviewer's text. The
     flow then exits 1, so a person fixes the generator's source.
  The staged catalogs are left for you to commit. Nothing is committed or pushed.
  The config is one JSON file with regenerate-after-merge's "generators" and catalog-diff's
  "catalogs", "source_language" and "protected" (see their pages). The protected list itself is
  always read from the base branch.
  Events (JSON Lines on standard output, and in --log FILE): generator, catalog, protected-changed,
  restored, summary.

Why
  Twenty-odd catalogs went stale after almost every merge of a busy night. Regenerating them by
  hand was forgotten; when it was not, nobody could say which new texts each language still
  lacked, and twice the generator emptied texts a reviewer had just corrected. One flow after each
  merge regenerates them the project's own way, lists the gaps per language for the translators,
  and keeps the reviewed rows.

Usage
  translation-catalog-sync.py --worktree . --config ~/i18n.json                          dry run
  translation-catalog-sync.py --worktree . --config-from-base tools/i18n.json --apply --log sync.log
  then: git -C . commit -m "Translations: regenerate the catalogs"

Options
  --worktree DIR    the checkout after the merge (required).
  --config FILE | --config-from-base PATH   the config (one is required).
  --base REF        the default branch the generators and the protected list must come from
                    (default: origin/main).
  --only NAME       run only this generator (repeat).
  --log FILE        also append every event to this file (only with --apply).

Reads: the config, the catalogs, the worktree's history. Changes (only with --apply): what the
generators write, git's index, and the catalogs it puts back.
Calls: regenerate-after-merge, catalog-diff (git and the generators through them).
Exit codes: 0 regenerated (or would be), no protected row touched; 1 a generator was refused or
touched other files, or a protected row changed (that catalog was put back); 2 bad command line;
4 a piece failed.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "components"))
from lib import common, flow  # noqa: E402


def config_options(args):
    found = ["--config", args.config] if args.config else ["--config-from-base", args.config_from_base]
    return found + ["--base", args.base]


def regenerate(args, log):
    """Run (or dry-run) the generators; True when every one ran or would run cleanly."""
    argv = ["--worktree", args.worktree] + config_options(args)
    for name in args.only:
        argv += ["--only", name]
    code, out = common.run_piece("regenerate-after-merge", argv + (["--apply"] if args.apply else []))
    for record in common.read_records(out.splitlines()):
        log.event("generator", generator=record["name"], action=record["action"], check=record["generator_check"],
                  changed=record["changed"], unexpected=record["unexpected"])
    return code == common.OK


def compare(args, log):
    """The catalog-diff records, one event per catalog."""
    _, out = common.run_piece("catalog-diff", ["--worktree", args.worktree, "--before", "HEAD"] + config_options(args))
    records = common.read_records(out.splitlines())
    for record in records:
        log.event("catalog", catalog=record["catalog"], language=record["language"],
                  untranslated=record["untranslated"], new_untranslated=record["new_untranslated"])
    return records


def put_back(args, log, catalogs):
    """Put catalogs back to HEAD's copy, in the index and on disk (only what this run changed)."""
    common.run(["git", "-C", args.worktree, "restore", "--source=HEAD", "--staged", "--worktree", "--"] + catalogs)
    log.event("restored", catalogs=catalogs, note="a protected row changed; fix the generator's source")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--worktree", required=True, metavar="DIR")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--config", metavar="FILE")
    group.add_argument("--config-from-base", metavar="PATH")
    parser.add_argument("--base", default="origin/main", metavar="REF")
    parser.add_argument("--only", action="append", default=[], metavar="NAME")
    parser.add_argument("--log", metavar="FILE")
    common.add_apply_option(parser, "run the generators, stage the catalogs, put back protected ones")
    args = parser.parse_args()
    args.worktree = os.path.abspath(args.worktree)
    log = flow.EventLog("translation-catalog-sync", args.log if args.apply else None)
    status = common.OK if regenerate(args, log) else common.NO
    if status == common.NO:
        log.event("summary", status="refused", note="a generator was refused or touched other files: nothing compared")
        return status
    records = compare(args, log)
    touched = [record["catalog"] for record in records if record["protected_changed"]]
    for record in records:
        if record["protected_changed"]:
            log.event("protected-changed", catalog=record["catalog"], language=record["language"],
                      keys=record["protected_changed"])
    if touched:
        status = common.NO
        if args.apply:
            put_back(args, log, touched)
    new_counts = {}  # a language may have several catalogs (one per format): add them up
    for record in records:
        new_counts[record["language"]] = new_counts.get(record["language"], 0) + len(record["new_untranslated"])
    log.event("summary", status="ok" if status == common.OK else "protected-rows", dry_run=not args.apply,
              new_untranslated=new_counts, catalogs=len(records))
    return status


if __name__ == "__main__":
    common.main_wrapper(main)
