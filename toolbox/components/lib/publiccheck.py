"""publiccheck: may this file be posted publicly? Both comment pieces (comment-stamp, comment-post)
ask the same two scanners the same way, so a comment is never posted by one that the other would
have refused.
"""
from lib import common


def scan_problems(path):
    """What scan-for-secrets and scan-control-chars found in the file (where and what kind, never the
    text itself), as a list of short sentences; empty when it may be posted."""
    problems = []
    for scanner in ("scan-for-secrets", "scan-control-chars"):
        code, out = common.run_piece(scanner, [path, "--format", "text"])
        if code != common.OK:
            problems.append(f"{scanner} found: {'; '.join(out.splitlines()[:3])}")
    return problems
