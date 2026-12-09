"""appendonly: which files are append-only by name (changelogs, roadmaps), where a conflict can be
resolved by keeping both sides.

keep-both-sides resolves such files and refuses all others; pr-sync asks the same question before
it merges, to know whether a conflict is one it may resolve. Both read the rule from here, so they
can never disagree about which file is safe to resolve.
"""
import fnmatch
import os

# File names (case ignored) whose conflicts are only ever "both sides added lines".
DEFAULT_ALLOWED = ["changelog*", "changes*", "history*", "news*", "roadmap*"]


def is_allowed(path, extra_patterns=()):
    """Whether the file at `path` is append-only by its name: a default pattern or one of yours."""
    name = os.path.basename(path).lower()
    patterns = DEFAULT_ALLOWED + list(extra_patterns)
    return any(fnmatch.fnmatch(name, pattern.lower()) for pattern in patterns)
