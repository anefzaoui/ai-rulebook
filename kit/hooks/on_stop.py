#!/usr/bin/env python3
"""on_stop: run the project's checks when an agent tries to finish, and send it back if they fail.

What it does
  Runs one check command (the project's check script). If it passes, the agent may stop. If it
  fails, the agent is sent back with the end of the output, to fix the work. After three failed
  tries in a row it lets the agent stop and says the checks still fail, so a check that can never
  pass doesn't keep a session busy all night. The merge still waits for CI.

  It runs the check only where it is safe to run the project's code from a hook (hooks run outside
  any sandbox): in a cloud or VM session (CLAUDE_CODE_REMOTE=true), or where GUARD_STOP=1 says so.
  Anywhere else it skips the check.

  Before the check, on every machine, it reads the final reply (the harness passes its text as
  last_assistant_message; an older harness that doesn't leaves these two out):
  [secret-in-reply] the reply holds a value shaped like a secret (the same shapes as the toolbox's
                    scan-for-secrets, plus a long token after "password", "token" or "secret"
                    that is not a variable's name or an integrity hash):
                    sent back with the kind and the line, never the value. The reply has already
                    been shown, so the agent is sent back to say a secret was exposed and must be
                    rotated, not to hide it.
  [question-tool]   the reply's last paragraph asks the owner something ("...?") and the project
                    has a question tool: sent back to ask through it, where the owner sees and
                    answers it. Off unless guard.json names the tool ("question_tool").
  Each sends the agent back three times in a row at most (GUARD_TRIES), then lets it stop.

Why exit 2
  In Claude Code a Stop hook that exits 2 sends the agent back with stderr; exit 1 means "the hook
  broke" and the agent just stops. A failing test usually exits 1, so the result is translated here.

Config
  GUARD_CHECK   the check command (default: "bash scripts/check.sh")
  GUARD_TRIES   tries before giving up (default 3)
  GUARD_STOP_TIMEOUT  seconds the check may take (default 540; the hook is cancelled at 600)
  guard.json (at $GUARD_CONFIG, else <project>/.claude/guard.json), the guard's own file:
    "question_tool": "AskUserQuestion"   turns the question check on and names the tool
    "allow": ["secret-in-reply"]         turns a reply check off (GUARD_ALLOW adds ids too)

Usage (Claude Code settings, Stop hook):  python3 .claude/hooks/on_stop.py
Exit codes: 0 stop allowed, 2 sent back (reason on stderr).
"""
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile


def split_command(command):
    """The check command as an argument list, so no shell runs it. Windows paths keep their backslashes."""
    if os.name == "nt":
        return [w[1:-1] if len(w) > 1 and w[0] == w[-1] and w[0] in "'\"" else w
                for w in shlex.split(command, posix=False)]
    return shlex.split(command)


# The secret shapes of toolbox/components/scan-for-secrets.py, copied because the kit is installed
# without the toolbox. Keep the two lists the same. A match means "a secret is likely here".
SECRET_SHAPES = [
    ("GitHub token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("AWS access key id", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("private key block", re.compile(r"-----BEGIN ([A-Z]+ )?PRIVATE KEY( BLOCK)?-----")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}")),
    ("Stripe live key", re.compile(r"\b[sr]k_live_[0-9A-Za-z]{20,}")),
    ("AI provider API key", re.compile(r"\bsk-(ant-|proj-)?[A-Za-z0-9_\-]{32,}")),
    ("npm token", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b")),
    ("JSON web token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("password in a URL", re.compile(r"\b[a-z][a-z0-9+.-]{0,31}://[^/\s:@]+:[^/\s@]{3,}@")),
    ("secret assigned in code", re.compile(
        r"(?i)\b(password|passwd|secret|token|api[_-]?key)\b[\"']?\s*[:=]\s*[\"'][^\"'\s]{8,}[\"']")),
]


class ProseToken:
    """Prose, not code: "the token is 3f9a...", "password: AB12...". Twenty or more token characters
    with a digit in them, so a plain word ("token: required") is not one. Two shapes that follow a
    secret word but hold no secret are skipped: the name of an environment variable or setting
    (DEPLOY_KEY_PRODUCTION_2: capitals and digits joined by underscores) and a subresource
    integrity hash (sha384-...), which is public. A run of capitals without an underscore (a TOTP
    seed) still counts."""
    shape = re.compile(
        r"(?i)\b(password|passwd|secret|token|api[_-]?key)\b\W{0,3}(is\s+|was\s+)?[:=]?\s*[`\"']?"
        r"(?P<value>(?=[A-Za-z+/_=-]*\d)[A-Za-z0-9+/_=-]{20,})")
    name = re.compile(r"[A-Z][A-Z0-9]*(_[A-Z0-9]+)+")
    integrity = re.compile(r"(?i)sha(256|384|512)-")

    def search(self, line):
        for m in self.shape.finditer(line):
            value = m.group("value")
            if not (self.name.fullmatch(value) or self.integrity.match(value)):
                return m
        return None


SECRET_SHAPES.append(("token after a secret word", ProseToken()))


def tries_file(session, kind="tries"):
    key = hashlib.sha256((session or "no-session").encode()).hexdigest()[:16]
    return os.path.join(tempfile.gettempdir(), f"on-stop-{kind}-{key}")


def count_try(counter):
    """Add one to a try counter and return the count."""
    with open(counter, "a", encoding="utf-8") as fh:
        fh.write("try\n")
    with open(counter, encoding="utf-8") as fh:
        return len(fh.readlines())


def load_config(project):
    """The parts of guard.json this hook reads: the question tool's name and the allowed ids."""
    path = os.environ.get("GUARD_CONFIG") or os.path.join(project, ".claude", "guard.json")
    data = {}
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (ValueError, OSError):
            data = {}
    if not isinstance(data, dict):
        data = {}  # an array or a string is not a config: the defaults hold
    allow = data.get("allow", [])
    allow = {x for x in allow if isinstance(x, str)} if isinstance(allow, list) else set()
    allow |= {x.strip() for x in os.environ.get("GUARD_ALLOW", "").split(",") if x.strip()}
    tool = data.get("question_tool")
    return {"question_tool": tool if isinstance(tool, str) else "", "allow": allow}


def secrets_in(message):
    """(kind, line number) for each line of the reply that looks like it holds a secret."""
    found = []
    for number, line in enumerate(message.splitlines(), 1):
        found += [(kind, number) for kind, shape in SECRET_SHAPES if shape.search(line)]
    return found


def ends_with_question(message):
    """Does the reply's last paragraph ask something? Code, inline code and links are not questions."""
    text = re.sub(r"```.*?(```|$)", "", message, flags=re.S)  # fenced code blocks
    text = re.sub(r"`[^`\n]*`", "", text)
    text = re.sub(r"\S+://\S+", "", text)  # a URL's ?query
    paragraphs = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    if not paragraphs:
        return False
    # A sentence that ends in "?" (a closing quote, bracket or bold mark may follow it).
    return bool(re.search(r"\w[^.!?\n]*\?[\"')\]*_]*(\s|$)", paragraphs[-1]))


def reply_problem(message, cfg):
    """(rule, what to tell the agent) for the first reply check that fails, or None."""
    found = secrets_in(message)
    if found and "secret-in-reply" not in cfg["allow"]:
        where = ", ".join(f"{kind} on line {number}" for kind, number in found)
        return "secret-in-reply", (
            f"Your final reply looks like it holds a secret ({where}). It is already in the "
            "transcript. Write a new final reply that names the kind and where it appeared, "
            "without the value, and says it must be rotated. Never repeat the value.")
    tool = cfg["question_tool"]
    if tool and "question-tool" not in cfg["allow"] and ends_with_question(message):
        return "question-tool", (
            f"Your final reply ends with a question for the owner. Ask it with the {tool} tool, "
            "where the owner sees it and answers; a question typed at the end of a reply waits "
            "unseen. If it isn't a question for the owner, end the reply without it.")
    return None


def check_reply(call, project, limit):
    """Exit code 2 when the final reply breaks a reply rule (the reason on stderr), else None."""
    message = call.get("last_assistant_message")
    if not isinstance(message, str) or not message.strip():
        return None
    counter = tries_file(call.get("session_id"), "reply")
    problem = reply_problem(message, load_config(project))
    if problem is None:
        if os.path.exists(counter):
            os.remove(counter)
        return None
    if count_try(counter) > limit:
        os.remove(counter)  # sent back enough times; let it stop rather than loop
        return None
    rule, text = problem
    print(f"on_stop [{rule}]: {text}", file=sys.stderr)
    print("Reply sent back")  # stdout must not be empty, or a missing-file message reads as a broken hook
    return 2


def main():
    try:
        call = json.load(sys.stdin)
    except ValueError:
        call = {}
    if not isinstance(call, dict):
        call = {}  # an array or a string on stdin carries no reply and no session: nothing to judge
    if not isinstance(call.get("session_id"), str):
        call["session_id"] = None
    project = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    limit = int(os.environ.get("GUARD_TRIES", "3"))
    # The reply checks run no project code, so they run on every machine, before the check.
    sent_back = check_reply(call, project, limit)
    if sent_back:
        return sent_back
    if os.environ.get("CLAUDE_CODE_REMOTE") != "true" and os.environ.get("GUARD_STOP") != "1":
        return 0
    command = os.environ.get("GUARD_CHECK", "bash scripts/check.sh")
    timeout = int(os.environ.get("GUARD_STOP_TIMEOUT", "540"))
    counter = tries_file(call.get("session_id"))

    try:
        run = subprocess.run(split_command(command), cwd=project, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        output, passed = run.stdout.decode("utf-8", "replace"), run.returncode == 0
    except subprocess.TimeoutExpired:
        output, passed = f"the check took longer than {timeout} s and was stopped", False
    except OSError as e:
        output, passed = f"the check could not start ({e}); is GUARD_CHECK right?", False

    if passed:
        if os.path.exists(counter):
            os.remove(counter)
        return 0

    tries = count_try(counter)
    if tries > limit:
        os.remove(counter)
        print(json.dumps({"systemMessage": f"The checks still fail after {limit} tries; the agent "
                          "stopped anyway. Run them again before any merge."}))
        return 0

    tail = output[-8000:].splitlines()[-80:]
    print(f"The checks failed ({command}), try {tries} of {limit}:", file=sys.stderr)
    print("\n".join(tail), file=sys.stderr)
    print("Fix the work, not the check. If a check is wrong or you can't reach something, "
          "stop and say what's blocking you.", file=sys.stderr)
    print("Checks failed")  # stdout must not be empty, or a missing-file message reads as a broken hook
    return 2


if __name__ == "__main__":
    sys.exit(main())
