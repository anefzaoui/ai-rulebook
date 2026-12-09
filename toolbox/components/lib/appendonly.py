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


def matches(name, patterns):
    """A git path against patterns: a pattern ending in "/" is a folder, others match with * and ?."""
    return any(name.startswith(pattern) if pattern.endswith("/") else fnmatch.fnmatch(name, pattern)
               for pattern in patterns)


def sort_conflicts(names, config, exists_in_base, allow=()):
    """How a merge's conflicted files would be resolved, in pr-sync's order of preference:
    {"resolve": {resolver name: {"resolver", "files"}}, "take_theirs": [...], "keep_both": [...],
     "refused": [...]}. A resolver claims a file when its "files" match and its "if_exists" path (if
    any) exists in the base (`exists_in_base(path)`); "take_theirs" patterns mark generated files;
    the rest is append-only by name, or refused. Shared by pr-sync and the merge-line flow's plan."""
    plan = {"resolve": {}, "take_theirs": [], "keep_both": [], "refused": []}
    allow = list(allow) + list(config.get("keep_both") or [])
    for name in names:
        resolver = next((item for item in config.get("resolvers") or []
                         if matches(name, item["files"])
                         and (not item.get("if_exists") or exists_in_base(item["if_exists"]))), None)
        if resolver:
            key = resolver.get("name") or " ".join(resolver["command"])
            plan["resolve"].setdefault(key, {"resolver": resolver, "files": []})["files"].append(name)
        elif matches(name, config.get("take_theirs") or []):
            plan["take_theirs"].append(name)
        elif is_allowed(name, allow):
            plan["keep_both"].append(name)
        else:
            plan["refused"].append(name)
    return plan
