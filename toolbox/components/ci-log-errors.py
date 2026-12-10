#!/usr/bin/env python3
"""ci-log-errors: the error lines of a CI job's log, without the rest of the log.

What it does
  Reads job records (from ci-failed-jobs) on standard input, or job ids given with --job, downloads
  each job's log, and keeps only the lines that look like errors: a failed assertion, a panic, a
  compiler error, an "##[error]" annotation, a test runner's FAILED line, a traceback. Each record
  gets "lines": [{"line": 812, "text": "...", "location": "src/a.rs:12:5", "context": [...]}], at
  most --max errors per job. "context" keeps the lines right under an error that belong to it (a
  compiler's "--> path:line:col" arrow, its "|" code excerpt, "= note:" lines; at most 6, trimmed),
  and "location" is where it points (from the arrow, or from the error line itself), or null.
  Colour codes and GitHub's timestamp prefix are removed from each line.
  When the only lines found are a generic "Process completed with exit code 1", the cause is what
  the step printed just above it: each such entry also gets "before", the step's last few
  meaningful lines (group markers, "[command]" echoes, git configuration noise, timestamps-only
  lines, post-job cleanup and stack frames skipped). --format text prints them above the error
  line.

Why
  A job log is often tens of thousands of lines. Handing it to a model to "find why it failed" costs
  a lot and invites a guess from the first scary line. The error lines are found by pattern, the
  same way every time, and the model (or the person) reads twenty lines instead of twenty thousand.

Usage
  ci-runs-for-commit.py <SHA> | ci-failed-jobs.py | ci-log-errors.py
  ci-log-errors.py --job 456789 --format text
  ci-log-errors.py --job 456789 --pattern "Segmentation fault" --max 40

Options
  --pattern REGEX   one more pattern of your own (repeat for several), added to the built-in ones.
  --max N           keep at most N errors per job (default 20). The first ones are kept.

Note: a log can hold anything a job printed. GitHub masks the secrets it knows about, but not values
it was never told were secret. Treat the output like the log itself.

Reads: each job's log through GitHub's API. Changes nothing.
Calls: gh.
Exit codes: 0 done, 2 bad command line, 4 gh failed (an expired log, a job id that does not exist).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common, errorlines  # noqa: E402

# The patterns, the cleaning and the context lines live in lib/errorlines.py (shared with the
# merge-line flow's merged-tree check); these names stay for anyone importing them from here.
ERROR_PATTERNS = errorlines.ERROR_PATTERNS
clean = errorlines.clean
error_lines = errorlines.error_lines


def jobs_to_read(args):
    if args.job:
        return [{"job_id": job_id} for job_id in args.job]
    return common.read_records(sys.stdin)


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--job", action="append", type=int, default=[], metavar="ID")
    parser.add_argument("--pattern", action="append", default=[], metavar="REGEX")
    parser.add_argument("--max", type=int, default=20, metavar="N")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    patterns = errorlines.compile_patterns(args.pattern)
    for job in jobs_to_read(args):
        if job.get("job_id") is None:
            # A whole-run failure from ci-failed-jobs: there is no job log to read. Pass it on with
            # no lines, so the next piece (and the reader) still sees that this run failed.
            job["lines"] = []
            if args.format == "text":
                print(f"== {job.get('workflow', '')} / {job.get('job', '')}: no job log to read")
            else:
                common.write_record(job)
            continue
        # The logs endpoint answers with the log as plain text (gh follows GitHub's redirect). Logs
        # hold colour codes; newer gh refuses to print those unless allowed, and clean() removes them.
        log_text = common.run(["gh", "api", "--allow-escape-sequences",
                               f"repos/{args.repo}/actions/jobs/{job['job_id']}/logs"])
        job["lines"] = error_lines(log_text, patterns, args.max)
        if args.format == "text":
            print(f"== {job.get('workflow', '')} / {job.get('job', '')} (job {job['job_id']})")
            for entry in job["lines"] or [{"line": "-", "text": "(no line matched the error patterns)"}]:
                for above in entry.get("before", []):
                    print(f"  (above) {above}")
                print(f"  {entry['line']}: {entry['text']}")
                for context in entry.get("context", []):
                    print(f"      {context}")
        else:
            common.write_record(job)
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
