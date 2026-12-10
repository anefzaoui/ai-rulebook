#!/usr/bin/env python3
"""ci-is-infra: does a failed job look like a broken runner or network, or like a real failure?

What it does
  Reads job records with their error lines (from ci-log-errors) and adds two fields to each:
  "infra": true when a line matches a known infrastructure failure (a download cut off, a rate
  limit, a runner that lost contact, a full disk, a server error from a package mirror (curl's
  "returned error: 502/503/504" too), apt not finding a package right after reading its lists, a
  crash of the Dependabot updater), and "reason": the name of what matched. Anything it does not
  recognise is "infra": false.
  --format text prints the verdict per job with the error lines it judged, so a person can check.
  It is a first sort, not a ruling: read the lines before you act on it.

Why
  The rule is "no rerun until green": a red job is a finding, and rerunning it until it passes hides
  a flaky test or a real bug. The one exception is an infrastructure failure, which may be rerun
  once, said as such. Deciding which is which by reading logs each time is slow and uneven; the
  known shapes of infrastructure failures are few and stable, so a script can sort them first.

Usage
  ci-runs-for-commit.py <SHA> | ci-failed-jobs.py | ci-log-errors.py | ci-is-infra.py --format text
  ... | ci-is-infra.py --pattern "mirror.example.org.*timed out=our mirror"

Options
  --pattern "REGEX=NAME"   one more infrastructure shape of your own (repeat for several).

Reads: standard input only. Changes nothing. Calls: nothing. No network.
Exit codes: 0 every failed job looks like infrastructure, 1 at least one looks real (or unknown),
or there was no job in the input, 2 bad command line, 4 bad input.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

INFRA_SHAPES = [
    ("download cut off", r"Premature EOF|unexpected EOF|Connection reset by peer|ECONNRESET"),
    ("network timeout", r"ETIMEDOUT|i/o timeout|TLS handshake timeout|Operation timed out|Connection timed out"),
    ("name resolution", r"Could not resolve host|Temporary failure in name resolution|getaddrinfo ENOTFOUND"),
    ("rate limit", r"rate limit|429 Too Many Requests|secondary rate limit"),
    ("server error", r"\b(500 Internal Server Error|502 Bad Gateway|503 Service Unavailable|504 Gateway Time-?out)\b"),
    # curl -f's own words for a server error. Only 502, 503 and 504 (a proxy or mirror that is down
    # or overloaded): a 404 or 403 for a file the project itself names is a real failure.
    ("server error", r"curl: \(22\) The requested URL returned error: 50[234]\b"),
    # apt's package lists are a mirror's snapshot: while a mirror syncs, a package it lists elsewhere
    # is missing for a while. Only right after apt read its lists, so a bare "Unable to locate
    # package" printed by something else is not taken.
    ("package mirror out of step", r"^E: Unable to locate package \S+", {"after": r"^Reading package lists"}),
    # The updater itself crashed (GitHub's dynamic Dependabot run), not the project's files: not when
    # the log names an error type that the project's own manifests cause.
    ("dependabot updater crash", r"Dependabot encountered an error performing the update",
     {"unless": r"dependency_file_not_(found|parseable|resolvable|supported|evaluatable)"
                r"|git_dependencies_not_reachable|private_source_authentication_failure"}),
    ("runner lost", r"lost communication with the server|runner has received a shutdown signal|The hosted runner"),
    ("disk full", r"No space left on device|ENOSPC"),
]

def parse_extra(pairs):
    extra = []
    for pair in pairs:
        regex, _, name = pair.rpartition("=")
        if not regex or not name:
            raise common.ToolError(f'--pattern needs "REGEX=NAME", got "{pair}"')
        extra.append((name, regex))
    return extra


def shape_parts(shape):
    """(name, regex, conditions) of a shape written as (name, regex) or (name, regex, conditions)."""
    name, regex = shape[0], shape[1]
    return name, regex, (shape[2] if len(shape) > 2 else {})


def all_texts(job):
    """Every line of the job's record that was judged: each entry's "before" lines, then its text."""
    return [text for entry in job.get("lines") or [] for text in (entry.get("before") or []) + [entry["text"]]]


def matches_shape(texts, index, regex, conditions):
    """Whether texts[index] matches the shape, with its conditions: "after", a line that must come
    earlier in the same entry's lines."""
    if not re.search(regex, texts[index], re.IGNORECASE):
        return False
    after = conditions.get("after")
    return not after or any(re.search(after, text, re.IGNORECASE) for text in texts[:index])


def classify(job, shapes):
    """The job record with "infra" and "reason" added."""
    if job.get("job_id") is None and not job.get("lines"):
        # The whole run failed before any job ran (a broken workflow file, a refused start). There
        # are no lines to judge, so it is not called infrastructure: a person reads the run page.
        return dict(job, infra=False, reason="the whole run failed with no job log; read the run page")
    everything = all_texts(job)
    for entry in job.get("lines") or []:
        texts = (entry.get("before") or []) + [entry["text"]]   # "before": what the step printed above
        for index in range(len(texts)):
            for shape in shapes:
                name, regex, conditions = shape_parts(shape)
                if not matches_shape(texts, index, regex, conditions):
                    continue
                unless = conditions.get("unless")
                if unless and any(re.search(unless, text, re.IGNORECASE) for text in everything):
                    continue   # the log also says the project's own files caused it: not taken
                return dict(job, infra=True, reason=name)
    return dict(job, infra=False, reason="no known infrastructure shape in its error lines")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--pattern", action="append", default=[], metavar="REGEX=NAME")
    common.add_format_option(parser)
    args = parser.parse_args()
    shapes = INFRA_SHAPES + parse_extra(args.pattern)
    jobs = common.read_records(sys.stdin)
    # No jobs at all is not "all infrastructure": there is nothing to rerun, so the answer is no.
    all_infra = bool(jobs)
    for job in jobs:
        result = classify(job, shapes)
        all_infra = all_infra and result["infra"]
        if args.format == "text":
            label = "INFRA" if result["infra"] else "REAL?"
            print(f"{label} {result.get('workflow', '')} / {result.get('job', result.get('job_id'))}: {result['reason']}")
            for entry in result.get("lines") or []:  # the error lines it judged, for the reader
                for above in entry.get("before") or []:   # the step's own last lines, when the error is generic
                    print(f"    (above) {above}")
                print(f"    {entry['line']}: {entry['text']}")
                for context in entry.get("context") or []:   # where it points: --> path:line:col
                    print(f"        {context}")
        else:
            common.write_record(result)
    return common.OK if all_infra else common.NO


if __name__ == "__main__":
    common.main_wrapper(main)
