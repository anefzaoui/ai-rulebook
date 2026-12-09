"""pathmatch: one meaning for path patterns in every piece that takes them from a config.

files-by-kind, review-checks and pr-description-gate all match repository paths against patterns a
project writes in its config. They read the rule from here, so "locales/**" means the same thing in
each of them.

- "**/" crosses any number of folders (also none), "**" at the end matches everything below,
- "*" matches anything inside one name, "?" one character,
- a pattern with no "/" also matches that name in any folder ("*.po" matches "po/de.po").
"""
import re


def glob_match(path, pattern):
    """A gitignore-like pattern: "**/" crosses folders, "*" stays inside one name, "?" is one character."""
    regex = (re.escape(pattern).replace(r"\*\*/", "(.*/)?").replace(r"\*\*", ".*")
             .replace(r"\*", "[^/]*").replace(r"\?", "[^/]"))
    return re.fullmatch(regex, path) is not None


def matches_any(path, patterns):
    """Whether a path matches one of the patterns; a pattern without "/" matches in any folder."""
    for pattern in patterns:
        if glob_match(path, pattern) or ("/" not in pattern and glob_match(path, "**/" + pattern)):
            return True
    return False
