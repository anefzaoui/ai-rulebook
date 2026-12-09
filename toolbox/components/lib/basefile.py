"""basefile: read a file as the default branch has it, never as a pull request has it.

The rules that judge a pull request (a review checklist, a description config, a list of reviewed
translations) must not come from that pull request: a change could loosen the very checks that
judge it. Every piece that reads such a file reads it through here, in one of three ways:

- a FILE you trust (kept outside the branch being judged): read from disk;
- with a git REF (`--base origin/main`): `git show REF:PATH` in a local checkout;
- with neither: GitHub's copy on the repository's default branch, through `gh api`.

add_options() gives a piece the same three options with the same names and help; read() picks the
way the command line asked for.
"""
import base64
import urllib.parse

from lib import common


def default_branch(repo):
    """The repository's default branch, as GitHub has it (usually "main")."""
    return common.gh_api(f"repos/{repo}")["default_branch"]


def read_from_github(repo, path, ref=None):
    """The text of PATH on REF (default: the default branch), through GitHub's contents API."""
    ref = ref or default_branch(repo)
    quoted = urllib.parse.quote(path.lstrip("/"))
    data = common.gh_api(f"repos/{repo}/contents/{quoted}?ref={urllib.parse.quote(ref)}")
    if not isinstance(data, dict) or data.get("encoding") != "base64":
        raise common.ToolError(f"{path} on {ref} is not a file GitHub can send whole")
    return base64.b64decode(data["content"]).decode("utf-8", errors="replace")


def read_from_git(ref, path, folder=None):
    """The text of PATH at REF in a local checkout (git show REF:PATH)."""
    argv = ["git"] + (["-C", folder] if folder else []) + ["show", f"{ref}:{path}"]
    return common.run(argv)


def read_trusted_file(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError as error:
        raise common.ToolError(f"{path} could not be read: {error.strerror}")


def add_options(parser, name, what):
    """--NAME FILE and --NAME-from-base PATH (at most one of them)."""
    group = parser.add_mutually_exclusive_group()
    group.add_argument(f"--{name}", metavar="FILE",
                       help=f"{what}, from a file you trust (keep it outside the branch being judged)")
    group.add_argument(f"--{name}-from-base", metavar="PATH",
                       help=f"{what}, as the default branch has it: git show BASE:PATH with --base, "
                            "else GitHub's copy on the default branch")


def add_base_option(parser):
    """--base REF: read the default branch's files with git instead of through GitHub."""
    parser.add_argument("--base", metavar="REF",
                        help="read the default branch's files with git from this ref (e.g. origin/main) "
                             "instead of through GitHub")


def read(args, name, repo=None, folder=None, default_path=None):
    """The text the options --NAME / --NAME-from-base asked for (default_path if neither was given).

    Returns (text, where): `where` says where it came from, for the record a piece prints.
    """
    attr = name.replace("-", "_")
    trusted = getattr(args, attr, None)
    if trusted:
        return read_trusted_file(trusted), trusted
    path = getattr(args, attr + "_from_base", None) or default_path
    if not path:
        raise common.ToolError(f"give --{name} FILE or --{name}-from-base PATH")
    if getattr(args, "base", None):
        return read_from_git(args.base, path, folder), f"{args.base}:{path}"
    return read_from_github(repo or common.CURRENT_REPO, path), f"default branch:{path}"
