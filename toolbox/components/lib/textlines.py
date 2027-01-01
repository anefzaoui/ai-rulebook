"""textlines: the lines a scanner should look at, from files, from tracked files, or from a diff.

The two scanners (scan-for-secrets and scan-control-chars) share this, so they always agree on
what "the branch" or "these files" means. Each function yields (path, line_number, text) tuples.

- lines_of_paths: every line of the given files, and of every file inside the given folders
  (the .git folder is skipped).
- lines_of_tracked_files: every line of every file git tracks in the current folder.
- lines_of_diff: only the lines a diff adds, with their line numbers in the new file. That is what
  a push would publish that was not public before.
- lines_of_history: every line any commit ever added, reachable from the given revisions (all
  branches and tags by default), reported as "<commit>:<path>". That is what pushing a repository's
  whole history publishes, including what later commits deleted.

Binary files (a zero byte in the first 8 KB) are skipped: they have no lines to report.
Files that are not valid UTF-8 are read with replacement characters, so scanning never stops.
"""
import os
import re

from lib import common

BINARY_PROBE_BYTES = 8192


def is_binary(path):
    """A file with a zero byte near its start is treated as binary (git uses the same rule)."""
    with open(path, "rb") as handle:
        return b"\0" in handle.read(BINARY_PROBE_BYTES)


def lines_of_file(path):
    """Every line of one text file, numbered from 1, without its line ending."""
    if not os.path.isfile(path) or is_binary(path):
        return
    # newline="\n": a line ends only at a line feed, as for git (newline="" also ends one at a lone "\r").
    with open(path, encoding="utf-8", errors="replace", newline="\n") as handle:
        for number, line in enumerate(handle, start=1):
            yield path, number, line.rstrip("\r\n")


def files_under(folder):
    """Every file inside a folder, in a stable order, skipping .git."""
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        for name in sorted(files):
            yield os.path.join(root, name)


def lines_of_paths(paths):
    """The lines of the named files and folders. Every path is checked before any line is read."""
    # A named path that isn't there must stop the scan: "nothing found (0 file(s))" would read as
    # clean. A shell that passed a whole file list as one word gave exactly that false clean. Checked
    # here, up front (this is not a generator), so no finding of an earlier path is printed first.
    missing = [path for path in paths if not os.path.exists(path)]
    if missing:
        raise common.ToolError(f"{', '.join(missing)} does not exist: nothing was scanned")
    return lines_of_existing_paths(paths)


def lines_of_existing_paths(paths):
    for path in paths:
        targets = files_under(path) if os.path.isdir(path) else [path]
        for target in targets:
            yield from lines_of_file(target)


def lines_of_tracked_files():
    # -z separates names with a zero byte, so names with spaces or quotes come through intact.
    names = common.run(["git", "ls-files", "-z"]).split("\0")
    for name in names:
        if name:
            yield from lines_of_file(name)


# A hunk header in a zero-context diff: "@@ -12,0 +13,2 @@" means new lines start at 13.
HUNK_HEADER = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


# The same header in full, for reading a hunk by its line counts. A combined diff (a merge against
# several parents) has one more "@" and one more "-start,count" for each extra parent.
HUNK_COUNTS = re.compile(r"^@@+((?: -\d+(?:,\d+)?)+) \+(\d+)(?:,(\d+))? @@+")

# How a diff is asked for, so that a person's own git settings can't change what comes back: file
# names always start with a/ and b/, also under diff.noprefix or diff.mnemonicPrefix.
DIFF_OPTIONS = ["-U0", "--no-color", "--no-ext-diff", "--no-textconv", "--no-relative",
                "--src-prefix=a/", "--dst-prefix=b/"]

# Git writes a name with quotes, backslashes, control characters or (by default) letters outside
# ASCII as a C string: "b/caf\303\251.txt", each byte outside ASCII as three octal digits.
C_ESCAPE = re.compile(rb"\\([0-7]{3}|.)")
C_LETTERS = {b"a": b"\a", b"b": b"\b", b"t": b"\t", b"n": b"\n", b"v": b"\v", b"f": b"\f", b"r": b"\r"}


def name_in_header(written):
    """The file name a "+++ " line gives, or None for "/dev/null" (the file was deleted)."""
    if written.endswith("\t"):   # git ends a name that holds a space with a tab
        written = written[:-1]
    if written.startswith('"') and written.endswith('"'):
        def byte_of(match):
            code = match.group(1)
            return bytes([int(code, 8) & 0xFF]) if len(code) == 3 else C_LETTERS.get(code, code)
        written = C_ESCAPE.sub(byte_of, written[1:-1].encode("utf-8")).decode("utf-8", errors="replace")
    return written[2:] if written.startswith("b/") else None


def added_lines(out):
    """The added lines of `git diff` or `git log -p` output, as (commit or None, path, line number, text).

    A hunk is read by the line counts in its header, so what a line of a file begins with ("++ ",
    "-- ", "@@") is never taken for a header. Lines end only at a line feed, as they do for git:
    str.splitlines() also splits at form feeds, Unicode line separators and others, and the rest of
    such a line would come without its "+".
    """
    commit, path, number = None, None, 0
    old_left, new_left = [], 0   # lines still to come in this hunk: from each parent, and in the new file
    for line in out.split("\n"):
        if new_left > 0 or any(left > 0 for left in old_left):
            if line.startswith("\\"):   # "\ No newline at end of file" is not a line of either file
                continue
            signs = line[:len(old_left)].ljust(len(old_left))   # one column per parent
            removed = "-" in signs
            old_left = [left - (sign == ("-" if removed else " ")) for left, sign in zip(old_left, signs)]
            if removed:
                continue
            if "+" in signs and path is not None:
                yield commit, path, number, line[len(signs):].rstrip("\r")
            number, new_left = number + 1, new_left - 1
        elif line.startswith("commit "):
            commit, path = line[7:19], None
        elif line.startswith("diff "):
            path = None
        elif line.startswith("+++ "):
            path = name_in_header(line[4:])
        elif line.startswith("@@"):
            match = HUNK_COUNTS.match(line)
            if not match:   # guessing here would mean lines nobody scanned
                raise common.ToolError("git wrote a diff header this scan can't read")
            old_left = [int(part.partition(",")[2] or "1") for part in match.group(1).split()]
            number, new_left = int(match.group(2)), int(match.group(3) or "1")


def lines_of_diff(diff_range):
    """Only the added lines of `git diff <range>`, numbered as in the new version of the file."""
    out = common.run(["git", "diff", *DIFF_OPTIONS, diff_range], exact=True)
    for _, path, number, text in added_lines(out):
        yield path, number, text


def lines_of_history(revisions):
    """Every line each commit added (merges left out), from one `git log -p` stream, path "<commit>:<path>".

    One stream instead of one `git diff` per commit: a history of thousands of commits scans in
    seconds. A merge commit is left out because what it brings was added by the commits it merges;
    lines written only while resolving a merge conflict are the one thing this does not see (scan
    such a merge with --diff <merge>^1..<merge>).
    """
    # --root keeps the first commit's diff even when log.showRoot=false is set in git config.
    out = common.run(["git", "log", "-p", *DIFF_OPTIONS, "--root", "--no-merges", "--format=commit %H", *revisions],
                     exact=True)
    for commit, path, number, text in added_lines(out):
        yield f"{commit}:{path}", number, text


def add_input_options(parser):
    """The input options both scanners offer, with the same names and help."""
    parser.add_argument("paths", nargs="*", help="files or folders to scan")
    parser.add_argument("--git-files", action="store_true",
                        help="scan every file git tracks in the current folder")
    parser.add_argument("--diff", metavar="RANGE",
                        help="scan only the lines a diff adds, e.g. origin/main...HEAD")
    parser.add_argument("--history", nargs="*", metavar="REV",
                        help="scan every line any commit ever added, reachable from these revisions "
                             "(default: all branches and tags); paths are reported as <commit>:<path>")


class Tally:
    """Counts the files and lines a scanner looked at, so a clean scan can say how much it read:
    "nothing found" alone reads like a crash or an empty input."""

    def __init__(self):
        self.paths, self.lines = set(), 0

    def count(self, lines):
        for path, number, text in lines:
            self.paths.add(path)
            self.lines += 1
            yield path, number, text

    def summary(self, found, what):
        """One line for standard error: "nothing found (3 files, 120 lines scanned)" or "2 finding(s) ..."."""
        head = f"{found} finding(s)" if found else "nothing found"
        return f"{head} ({len(self.paths)} file(s), {self.lines} line(s) {what} scanned)"


def chosen_lines(args):
    """The lines the command line asked for (exactly one input kind must be given)."""
    history = getattr(args, "history", None)
    given = [bool(args.paths), args.git_files, bool(args.diff), history is not None]
    if sum(given) != 1:
        raise common.ToolError("give exactly one input: paths, --git-files, --diff RANGE, or --history [REV ...]")
    if history is not None:
        # A revision never starts with "-": that would be an option for git log, not a place in history.
        if any(rev.startswith("-") for rev in history):
            raise common.ToolError("--history takes revisions (branches, tags, commits), not options")
        return lines_of_history(history or ["--all"])
    if args.git_files:
        return lines_of_tracked_files()
    if args.diff:
        return lines_of_diff(args.diff)
    return lines_of_paths(args.paths)
