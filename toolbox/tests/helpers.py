"""Shared test helpers: load a piece by its file name, and fake `git` / `gh` without any network.

Pieces have hyphens in their names (pr-files.py), so they cannot be imported with `import`.
load_piece() loads one from its path instead, the way Python itself would run it.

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
sys.path.insert(0, TOOLBOX)

from lib import common  # noqa: E402


def load_piece(name):
    """Load toolbox/<name>.py as a module named after it (hyphens become underscores)."""
    path = os.path.join(TOOLBOX, name + ".py")
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeRun:
    """A fake for common.run. `answers` maps a tuple of leading arguments to an output.

    The longest matching prefix wins, so ("gh", "api", "-X", "GET", "repos/o/r/pulls/7") can answer
    differently from ("gh", "api"). An answer may be a string, a Python object (sent as JSON), a
    list of objects for a paginated `-q` call (sent as JSON Lines), or an exception to raise.
    """

    def __init__(self, answers):
        self.answers = {tuple(key): value for key, value in answers.items()}
        self.calls = []

    def __call__(self, argv, stdin_text=None):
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
