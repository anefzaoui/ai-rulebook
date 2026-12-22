"""Shared test helpers: load a component or a flow by its file name, and fake `git` / `gh` without
any network.

Pieces have hyphens in their names (pr-files.py), so they cannot be imported with `import`.
load_piece() loads a component from toolbox/components/ by its path instead, the way Python itself
would run it; load_flow() does the same for a flow in toolbox/flows/.

FakeRun stands in for lib.common.run: it answers each command from a table of canned outputs and
remembers every command it was asked to run, so a test can check what a piece would have called.
"""
import contextlib
import importlib.util
import io
import json
import os
import sys
from unittest import mock

TOOLBOX = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMPONENTS = os.path.join(TOOLBOX, "components")
FLOWS = os.path.join(TOOLBOX, "flows")
sys.path.insert(0, COMPONENTS)  # lib/ lives next to the components

from lib import common  # noqa: E402


def load_piece(name, folder=COMPONENTS):
    """Load toolbox/components/<name>.py as a module named after it (hyphens become underscores)."""
    path = os.path.join(folder, name + ".py")
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_flow(name):
    """Load toolbox/flows/<name>.py the same way."""
    return load_piece(name, FLOWS)


class FakeRun:
    """A fake for common.run. `answers` maps a tuple of leading arguments to an output.

    The longest matching prefix wins, so ("gh", "api", "-X", "GET", "repos/o/r/pulls/7") can answer
    differently from ("gh", "api"). An answer may be a string, a Python object (sent as JSON), a
    list of objects for a paginated `-q` call (sent as JSON Lines), or an exception to raise.
    """

    def __init__(self, answers):
        self.answers = {tuple(key): value for key, value in answers.items()}
        self.calls = []

    def __call__(self, argv, stdin_text=None, allowed_codes=(0,), cwd=None, exact=False):
        self.calls.append(list(argv))
        best = None
        for key in self.answers:
            if tuple(argv[:len(key)]) == key and (best is None or len(key) > len(best)):
                best = key
        if best is None:
            raise AssertionError(f"unexpected command: {argv}")
        answer = self.answers[best]
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, str):
            return answer
        if isinstance(answer, list) and "-q" in argv:
            return "".join(json.dumps(item) + "\n" for item in answer)
        return json.dumps(answer)

    def called(self, *prefix):
        """True if some command started with these arguments."""
        return any(call[:len(prefix)] == list(prefix) for call in self.calls)


def gh_get(path):
    """The argument prefix of a `gh api` GET call, as common.gh_api builds it."""
    return ("gh", "api", "-X", "GET", path)


def run_main(module, argv, fake=None, stdin_text=""):
    """Run a piece's main() with these arguments; return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    patches = [mock.patch.object(sys, "argv", [module.__name__] + list(argv)),
               mock.patch.object(sys, "stdin", io.StringIO(stdin_text))]
    if fake is not None:
        patches.append(mock.patch.object(common, "run", fake))
    with contextlib.ExitStack() as stack:
        for patch in patches:
            stack.enter_context(patch)
        stack.enter_context(contextlib.redirect_stdout(out))
        stack.enter_context(contextlib.redirect_stderr(err))
        try:
            code = module.main()
        except SystemExit as exit_:
            code = exit_.code
        except common.ToolError as error:
            print(f"error: {error}", file=sys.stderr)
            code = common.FAILED
    return code, out.getvalue(), err.getvalue()


def records(text):
    """Parse JSON Lines output into a list of objects."""
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def fake_pull(number, sha, state="open", merged=False, ref="topic", head_repo="owner/repo"):
    """A pull request as GitHub's REST API returns it (only the fields the pieces read)."""
    return {"number": number, "state": state, "merged_at": "2026-01-01T00:00:00Z" if merged else None,
            "draft": False, "head": {"sha": sha, "ref": ref, "repo": {"full_name": head_repo}},
            "base": {"ref": "main"}, "mergeable": True, "title": "A change"}


def fake_run(run_id, sha, workflow="CI", status="completed", conclusion="success", workflow_id=None,
             event="pull_request", branch="topic", head_repo="owner/repo", attempt=1):
    """A GitHub Actions run as the REST API returns it (only the fields the pieces read)."""
    return {"id": run_id, "head_sha": sha, "name": workflow, "workflow_id": workflow_id or workflow,
            "status": status, "conclusion": conclusion, "event": event, "head_branch": branch,
            "head_repository": {"full_name": head_repo}, "pull_requests": [], "run_attempt": attempt,
            "html_url": f"https://example.invalid/runs/{run_id}"}


def lines_of(records_list):
    """Records as JSON Lines text, ready to be piped into a piece's standard input."""
    return "".join(json.dumps(item) + "\n" for item in records_list)


class GitRepos:
    """Temporary git repositories for the pieces that run git: a bare "origin" and a checkout.

    Everything lives in one temporary folder that cleanup() removes. Nothing touches the network:
    "origin" is a folder on disk.
    """

    def __init__(self):
        import tempfile
        self.root = tempfile.mkdtemp(prefix="toolbox-test-")
        self.origin = os.path.join(self.root, "origin.git")
        self.checkout = os.path.join(self.root, "checkout")
        self.git(self.root, "init", "--quiet", "--bare", "--initial-branch=main", self.origin)
        self.git(self.root, "clone", "--quiet", self.origin, self.checkout)
        self.git(self.checkout, "config", "user.name", "Test")
        self.git(self.checkout, "config", "user.email", "test@example.invalid")
        self.git(self.checkout, "checkout", "--quiet", "-b", "main")

    def git(self, folder, *args):
        import subprocess
        done = subprocess.run(["git", "-C", folder] + list(args), capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def commit(self, files, message, branch="main", start=None):
        """Commit files ({path: text}) on a branch (made from `start` if new); return its SHA."""
        if start:
            self.git(self.checkout, "checkout", "--quiet", "-B", branch, start)
        elif self.git(self.checkout, "symbolic-ref", "--short", "HEAD") != branch:
            self.git(self.checkout, "checkout", "--quiet", branch)
        for path, text in files.items():
            full = os.path.join(self.checkout, path)
            with open(full, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            self.git(self.checkout, "add", path)
        self.git(self.checkout, "commit", "--quiet", "-m", message)
        return self.git(self.checkout, "rev-parse", "HEAD")

    def publish_pull(self, number, sha):
        """Make the commit reachable as refs/pull/N/head on origin, as GitHub does."""
        self.git(self.checkout, "push", "--quiet", "origin", f"{sha}:refs/pull/{number}/head")

    def cleanup(self):
        import shutil
        import stat

        def make_writable_and_retry(function, path, _info):
            os.chmod(path, stat.S_IWRITE)  # git marks its object files read-only on Windows
            function(path)
        shutil.rmtree(self.root, onerror=make_writable_and_retry)


class GitPassThrough(FakeRun):
    """A FakeRun for gh that lets git commands run for real (against GitRepos' local folders)."""

    def __init__(self, answers, real_run):
        super().__init__(answers)
        self.real_run = real_run

    def __call__(self, argv, stdin_text=None, allowed_codes=(0,), cwd=None, exact=False):
        if argv[0] == "git":
            self.calls.append(list(argv))
            return self.real_run(argv, stdin_text, allowed_codes, cwd=cwd, exact=exact)
        return super().__call__(argv, stdin_text, allowed_codes)
