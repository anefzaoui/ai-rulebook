#!/usr/bin/env python3
"""guard: block, every time, the agent actions a prompt can only ask an agent not to take.

What it does
  Reads one tool call and refuses it when it breaks a rule that must hold every time: a rule whose
  mistake can't be taken back (lost work, a secret in a transcript, a merge) or one that agents broke
  even though their brief said not to. Each refusal says which rule, why, and what to do instead, so
  the agent can carry on the right way.

  Rules (ids in brackets; `allow` in the config turns one off for a role that needs it):
  [stash]           git stash: the stash list is shared by every checkout of a repository.
  [discard-work]    git reset --hard, clean -f, checkout -- / checkout ., restore without --staged:
                    they throw away uncommitted work with no way back.
  [force-push]      git push --force / -f / --force-with-lease / +ref: rewrites shared history.
  [skip-hooks]      --no-verify, commit.gpgsign=false: skips the project's own checks.
  [merge]           gh pr merge, gh api .../merge, git merge into main: merging is the coordinator's act.
  [closing-word]    a commit message with "Fixes #N" / "Closes #N" / "Resolves #N": closing an issue
                    is the maintainer's act. Write "Refs #N".
  [env-dump]        env, printenv, set, export -p, declare -x/-p, Get-ChildItem env: and the like:
                    they print every secret in the environment.
  [process-args]    process listings with command lines (ps aux, ps -ef, pgrep -a, pgrep -fl,
                    pgrep --list-full, wmic ... commandline, Win32_Process ... CommandLine): a secret
                    passed as an argument would be printed.
  [secret-read]     reading a configured secret path (by the file tools or cat/type/Get-Content/...).
  [wildcard-delete] a delete with a wildcard, a delete through find -delete or xargs: it can hit
                    files the agent did not create.
  [relative-delete] a delete by a relative path: it resolves against whatever folder the shell is in.
  [outside-workspace] a write, edit or delete outside the configured workspace.
  [protected-path]  a write or edit to a file that decides what passes (tests, check script, CI,
                    hooks, settings, review checklist): fix the work, not the check.
  [kill-by-name]    pkill, killall, taskkill /IM, Stop-Process -Name: can stop other people's
                    processes. Stop by the process id you started.
  [alias-name]      a PowerShell function or variable-invoked helper named after a built-in alias
                    (cli, rd, rm, del, sc, ri, mv...): the alias runs instead.
  [public-bind]     a server started on 0.0.0.0 or :: (--host/--bind/--listen/-b/-l 0.0.0.0,
                    0.0.0.0:PORT, HOST=0.0.0.0 before the program): test servers listen on
                    127.0.0.1 only. Programs that read, filter or inspect (grep, ss, curl, docker
                    ps...) are not judged: `ss -tln | grep 0.0.0.0:22` is an audit.
  [remote-reboot]   reboot, shutdown, poweroff, halt, systemctl reboot/poweroff/halt/kexec, init 0/6,
                    Restart-Computer, also scheduled (systemd-run ..., shutdown -r +5): nobody may be
                    at the machine to bring it back. List the reboot for the owner instead.
  [firewall-restart] starting (enable --now too), stopping, restarting or reloading nftables or
                    netfilter-persistent (also as `netfilter-persistent reload`), `nft -f FILE` and
                    `nft flush ruleset`, unless a later command on the same line restarts Docker on
                    the same machine (both local, or both over ssh to the same host): loading the
                    firewall's file can delete the rules Docker (and fail2ban) added. `nft -c -f`
                    only checks the file and passes; so does `ufw reload` (it rebuilds ufw's own
                    chains, not the whole rule set).

  Commands sent to another machine (remote-command): the command line of `ssh [options] host cmd`
  is judged by the same rules, through sudo, bash -c, bash -lc, $( ) and backticks inside it. A
  refusal names the inner rule and says it was the remote command; that rule's id in `allow` lets
  it through. The rules about local paths (outside-workspace, protected-path) don't apply there. A
  script sent on standard input (`ssh host 'bash -s' < script`, or a heredoc) is data to the guard
  and is not judged: lint it with the toolbox's ops-script-lint first. Nesting (shells, ssh, $( ))
  is followed eight levels deep; a substitution the guard can't match up is not followed.

  It reads what the command says, not what a program does once it runs: a script that writes a
  protected file or reads a secret gets past it. The sandbox, a separate machine and CI catch those.

Config (all optional), JSON at $GUARD_CONFIG, else <project>/.claude/guard.json:
  {"workspace": "/abs/root",                      writes and deletes must stay inside it
   "protected": ["tests/acceptance/**", "scripts/check.sh", ".claude/**", ".github/workflows/**"],
   "secrets":   [".env", ".env.*", "~/.ssh/**", "~/.aws/**"],
   "allow":     ["merge"],                         rule ids this role may break
   "question_tool": "AskUserQuestion"}             read by on_stop.py only (see there)
  Environment overrides: GUARD_WORKSPACE, GUARD_ALLOW (comma-separated ids).

Usage
  As a Claude Code PreToolUse hook (matcher: Bash|PowerShell|Edit|Write|MultiEdit|NotebookEdit|Read):
      python3 guard.py --hook            reads the hook's JSON on stdin
  For any other tool or a git hook:
      python3 guard.py --command "git stash pop"
      python3 guard.py --write path/to/file

Exit codes: 0 allowed, 2 refused (the reason is on stderr; Claude Code shows it to the agent),
  1 the guard itself failed (bad input). Changes nothing. No network.
"""
import argparse
import fnmatch
import json
import os
import re
import shlex
import sys

HOME = os.path.expanduser("~")

DEFAULT_PROTECTED = [
    "tests/acceptance/**", "scripts/check.sh", ".claude/hooks/**", ".claude/settings*.json",
    ".claude/guard.json", ".github/workflows/**", ".github/CODEOWNERS", "REVIEW.md",
]
DEFAULT_SECRETS = [".env", ".env.*", "**/.env", "**/.env.*", "~/.ssh/**", "~/.aws/**",
                   "~/.config/gh/hosts.yml", "~/.netrc", "~/.git-credentials"]

# PowerShell's built-in aliases that have shadowed helpers in real runs, plus the common rest.
PS_ALIASES = {
    "cli", "clc", "clear", "cls", "cp", "cpi", "del", "dir", "echo", "erase", "gc", "gci", "gl", "gm",
    "gp", "gps", "gsv", "h", "history", "kill", "ls", "md", "mi", "mount", "move", "mv", "ni", "nv",
    "popd", "ps", "pushd", "pwd", "r", "rd", "ren", "ri", "rm", "rmdir", "rni", "rnp", "rp", "rv", "sc",
    "set", "si", "sl", "sleep", "sort", "sp", "spps", "start", "sv", "tee", "type", "where", "write",
}

DELETERS = {"rm", "rmdir", "del", "erase", "rd", "ri", "remove-item", "unlink", "shred"}
READERS = {"cat", "type", "get-content", "gc", "head", "tail", "less", "more", "bat", "sed", "awk",
           "grep", "rg", "strings", "xxd", "od", "base64", "source", ".", "cp", "copy", "copy-item",
           "scp", "curl", "nl", "sort", "uniq", "diff"}
SHELLS = {"bash", "sh", "zsh", "dash", "powershell", "powershell.exe", "pwsh", "pwsh.exe", "cmd",
          "cmd.exe"}
SHELL_FLAGS = {"-c", "-command", "/c", "/k", "-encodedcommand"}
POSIX_SHELLS = {"bash", "sh", "zsh", "dash"}
# Programs that run the command after them: VAR=value, sudo and these are skipped to reach it.
# Each has its own options: the one-letter ones and the long ones that take the next word as value.
WRAPPER_OPTIONS = {
    "env": ("uCS", {"--unset", "--chdir", "--split-string"}), "nohup": ("", set()),
    "time": ("fo", {"--format", "--output"}), "timeout": ("sk", {"--signal", "--kill-after"}),
    "nice": ("n", {"--adjustment"}), "exec": ("a", set()), "command": ("", set()),
    "builtin": ("", set()), "setsid": ("", set()), "stdbuf": ("ioe", {"--input", "--output", "--error"}),
    "&": ("", set()),
}
# The one-letter options that take the next word as their value (ssh -p 22, sudo -u app).
SSH_VALUE_OPTIONS = set("BbcDEeFIiJLlmOoPpQRSWw")
SUDO_VALUE_OPTIONS = set("CDghpRrTtUu")
SUDO_LONG_VALUES = {"--user", "--group", "--host", "--prompt", "--chdir", "--role", "--type",
                    "--other-user", "--close-from", "--command-timeout"}
# systemctl's and loginctl's options with a value (systemctl -H host reboot), so the verb is found.
SYSTEMCTL_VALUES = set("HMtpPson")
SYSTEMCTL_LONG_VALUES = {"--host", "--machine", "--type", "--property", "--signal", "--output",
                         "--lines", "--state", "--job-mode", "--kill-whom", "--kill-value", "--root",
                         "--image", "--message", "--boot-loader-entry", "--boot-loader-menu",
                         "--reboot-argument", "--timestamp", "--preset-mode", "--what", "--when",
                         "--drop-in", "--wait-for"}
# systemd-run's options with a value; the first word after them is the command it runs.
SYSTEMD_RUN_VALUES = set("upEHMC")
SYSTEMD_RUN_LONG_VALUES = {"--unit", "--property", "--description", "--slice", "--uid", "--gid",
                           "--nice", "--working-directory", "--setenv", "--on-active", "--on-boot",
                           "--on-startup", "--on-unit-active", "--on-unit-inactive", "--on-calendar",
                           "--timer-property", "--path-property", "--socket-property",
                           "--service-type", "--host", "--machine", "--capsule"}
# pgrep's options with a value (procps and BSD), so a bundle like -d, or -u app is read right.
PGREP_VALUES = set("dgGOPstuUFrQ")
PGREP_LONG_VALUES = {"--delimiter", "--pgroup", "--group", "--older", "--parent", "--session",
                     "--terminal", "--euid", "--uid", "--pidfile", "--runstates", "--ns", "--nslist",
                     "--cgroup", "--env", "--signal", "--queue"}
MAX_DEPTH = 8  # nested shells, ssh calls and $( ) followed; deeper ones are not judged

# Commands that reboot or power off the machine, and the systemctl/loginctl verbs that do.
POWER_COMMANDS = {"reboot", "poweroff", "halt", "restart-computer", "stop-computer"}
POWER_VERBS = {"reboot", "poweroff", "halt", "kexec", "soft-reboot"}
POWER_TARGETS = {"reboot.target", "poweroff.target", "halt.target", "kexec.target"}
# Firewall services whose start, stop or reload loads (or flushes) the whole rule set.
FIREWALLS = {"nftables", "netfilter-persistent"}
FIREWALL_VERBS = {"start", "stop", "restart", "reload", "try-restart", "reload-or-restart",
                  "try-reload-or-restart", "force-reload", "condrestart", "flush"}
# Programs that read, filter or print text, or inspect what listens: an address in their words is
# something they look for, not a server they start (ss -tln | grep 0.0.0.0:22).
BIND_READERS = {
    "grep", "egrep", "fgrep", "rg", "ag", "awk", "gawk", "mawk", "sed", "ss", "netstat", "lsof",
    "journalctl", "cat", "less", "more", "head", "tail", "echo", "printf", "curl", "wget", "sort",
    "uniq", "wc", "cut", "tr", "jq", "yq", "diff", "column", "tee", "nmap", "ping", "dig", "host",
    "nslookup", "ip", "iptables", "ip6tables", "nft", "ufw", "systemctl", "select-string",
    "write-output", "write-host", "get-content", "test-netconnection",
}
DOCKER_READS = {"ps", "port", "inspect", "logs", "images", "stats", "top", "events", "info",
                "version"}
BIND_ADDRESS = r"(0\.0\.0\.0|::|\[::\])"


class Refusal(Exception):
    def __init__(self, rule, why, instead):
        super().__init__(rule)
        self.rule, self.why, self.instead = rule, why, instead

    def text(self):
        return f"guard [{self.rule}]: {self.why} Instead: {self.instead}"


# ---------------------------------------------------------------------------------------------
# Config


def load_config(project_dir):
    cfg = {"workspace": None, "protected": list(DEFAULT_PROTECTED), "secrets": list(DEFAULT_SECRETS),
           "allow": []}
    path = os.environ.get("GUARD_CONFIG") or (
        os.path.join(project_dir, ".claude", "guard.json") if project_dir else None)
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            data = {}  # not an object: the defaults hold, rather than no guard at all
        for key in ("protected", "secrets"):
            if key in data:
                cfg[key] = list(data[key])
        cfg["workspace"] = data.get("workspace") or cfg["workspace"]
        cfg["allow"] = list(data.get("allow", []))
    if os.environ.get("GUARD_WORKSPACE"):
        cfg["workspace"] = os.environ["GUARD_WORKSPACE"]
    if os.environ.get("GUARD_ALLOW"):
        cfg["allow"] += [x.strip() for x in os.environ["GUARD_ALLOW"].split(",") if x.strip()]
    cfg["project"] = project_dir
    return cfg


# ---------------------------------------------------------------------------------------------
# Paths


def norm(path, cwd):
    """An absolute, slash-separated, lower-case-drive path for comparisons."""
    p = os.path.expanduser(path.strip().strip("'\""))
    if not is_absolute(p):
        p = os.path.join(cwd or os.getcwd(), p)
    p = os.path.normpath(p).replace("\\", "/")
    if re.match(r"^[A-Za-z]:", p):
        p = p[0].lower() + p[1:]
    m = re.match(r"^/([a-zA-Z])/(.*)", p)  # Git Bash's /c/... form
    if m and os.name == "nt":
        p = f"{m.group(1).lower()}:/{m.group(2)}"
    return p


def unknown(path):
    """A path the guard can't know before the shell expands it ($var, $(...), %VAR%, `...`)."""
    return bool(re.search(r"[$%`]", path))


def is_absolute(path):
    p = path.strip().strip("'\"")
    return (p.startswith(("/", "~", "\\\\")) or bool(re.match(r"^[A-Za-z]:[\\/]", p))
            or p.startswith("$HOME") or p.startswith("$env:"))


def repo_root(path_abs):
    """The nearest folder above a path that holds .git (a checkout or a worktree), or None."""
    d = os.path.dirname(path_abs)
    while d and d != os.path.dirname(d):
        if os.path.exists(os.path.join(d, ".git")):
            return d.replace("\\", "/")
        d = os.path.dirname(d)
    return None


def matches(path_abs, patterns, project):
    """Does an absolute path match a pattern? A relative pattern is read from the root of the
    repository the file is in (any checkout or worktree), or from the project folder."""
    roots = [r for r in (repo_root(path_abs), norm(project, None) if project else None) if r]
    for pat in patterns:
        if pat.startswith("~") or is_absolute(pat):
            candidates = [norm(pat, project)]
        else:
            candidates = [norm(pat, r) for r in roots]
            if pat.startswith("**/"):
                candidates.append("*/" + pat[3:])
        for c in candidates:
            if fnmatch.fnmatch(path_abs, c) or fnmatch.fnmatch(path_abs, c.rstrip("*").rstrip("/")):
                return True
            if c.endswith("/**") and (path_abs + "/").startswith(c[:-2]):
                return True
    return False


def inside(path_abs, root, cwd):
    r = norm(root, cwd).rstrip("/") + "/"
    return (path_abs.rstrip("/") + "/").startswith(r)


# ---------------------------------------------------------------------------------------------
# Splitting a command line into simple commands


def strip_heredocs(text):
    """Drop the bodies of shell heredocs and PowerShell here-strings: they are data, not commands."""
    out, lines, i = [], text.split("\n"), 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        m = re.search(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1", line)
        if m:
            end = m.group(2)
            i += 1
            while i < len(lines) and lines[i].strip() != end:
                i += 1
        elif re.search(r"@['\"]\s*$", line):
            closer = line.rstrip()[-1] + "@"
            i += 1
            while i < len(lines) and not lines[i].startswith(closer):
                i += 1
        i += 1
    return "\n".join(out)


def segments(text):
    """Split on unquoted ; & | && || and newlines. Quotes and backslash escapes are respected; in a
    Windows path (C:\\out\\; next) the backslash is a separator, not an escape."""
    segs, cur, q, i = [], [], None, 0
    while i < len(text):
        ch = text[i]
        if q:
            cur.append(ch)
            if ch == q:
                q = None
            elif ch == "\\" and q == '"' and i + 1 < len(text):
                cur.append(text[i + 1])
                i += 1
        elif ch in "'\"":
            q = ch
            cur.append(ch)
        elif ch == "\\" and i + 1 < len(text) and text[i + 1] != "\n" and not re.search(
                r"(^|[\s=,'\"(])[A-Za-z]:\S*$", "".join(cur[-300:])):
            cur.append(ch + text[i + 1])
            i += 1
        elif ch in ";&|\n" or (ch == "(" and not cur) or ch == ")":
            if "".join(cur).strip():
                segs.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    if "".join(cur).strip():
        segs.append("".join(cur).strip())
    return segs


def redirect_targets(seg):
    """The files a simple command redirects into. A > inside quotes, -> and => are text, not redirections."""
    out, q, i = [], None, 0
    while i < len(seg):
        ch = seg[i]
        if q:
            if ch == "\\" and q == '"':
                i += 1
            elif ch == q:
                q = None
        elif ch in "'\"":
            q = ch
        elif ch == ">" and (i == 0 or seg[i - 1] not in "0123456789&-=<"):
            m = re.match(r">>?\s*(\"[^\"]*\"|'[^']*'|[^\s;&|<>()]+)", seg[i:])
            if m:
                out.append(m.group(1))
                i += m.end() - 1
        i += 1
    return out


def words(seg):
    """Split one simple command into words. Windows paths keep their backslashes."""
    windows = bool(re.search(r"[A-Za-z]:\\", seg))
    try:
        out = shlex.split(seg, posix=not windows)
    except ValueError:
        out = seg.split()
    if windows:
        out = [w[1:-1] if len(w) > 1 and w[0] == w[-1] and w[0] in "'\"" else w for w in out]
    return out


# PowerShell parameters that take no value; every other -Parameter takes the next word.
PS_SWITCHES = {"-recurse", "-force", "-whatif", "-confirm", "-confirm:$false", "-passthru",
               "-verbose", "-r", "-rf", "-fr", "-f", "-q", "-s", "-v"}
PS_PATH_PARAMS = {"-path", "-literalpath", "-lp"}
NOT_A_PATH = re.compile(r"^(\d*>.*|<.*|[{}()]|\d*>&\d|(env|variable|function|alias):.*)$", re.I)


def targets_of(argv):
    """The file arguments of a delete: skips options, their values, redirections and braces."""
    out, args, j = [], argv[1:], 0
    powershell = argv[0].lower() in ("remove-item", "ri", "del", "erase", "rd", "rmdir")
    while j < len(args):
        a = args[j]
        al = a.lower().rstrip(",")
        if NOT_A_PATH.match(al):
            pass
        elif al in PS_PATH_PARAMS and j + 1 < len(args):
            out += [x for x in args[j + 1].split(",") if x]
            j += 1
        elif a.startswith("-"):
            if powershell and al not in PS_SWITCHES and ":" not in al and j + 1 < len(args) \
                    and not args[j + 1].startswith("-"):
                j += 1  # -ErrorAction SilentlyContinue: the value is not a target
        elif re.match(r"^/[a-z]$", al):  # cmd's /s /q switches
            pass
        else:
            out += [x for x in a.split(",") if x]
        j += 1
    return out


def after_options(args, with_value, long_with_value=()):
    """The index of the first operand after getopt-style options (-tt, -p 22, -p22, --x=y,
    --signal KILL when --signal is in long_with_value, --)."""
    j = 0
    while j < len(args):
        a = args[j]
        if a == "--":
            return j + 1
        if not a.startswith("-") or a == "-":
            return j
        if a.startswith("--"):
            if "=" not in a and a in long_with_value:
                j += 1  # "--signal KILL": the value is the next word
        else:
            for k, ch in enumerate(a[1:], 1):
                if ch in with_value:
                    if k == len(a) - 1:
                        j += 1  # "-p 22": the value is the next word; "-p22" holds it already
                    break
        j += 1
    return j


def operands(args, with_value, long_with_value=()):
    """The words that are not options or option values, wherever the options stand."""
    out, j = [], 0
    while j < len(args):
        a = args[j]
        if a == "--":
            return out + list(args[j + 1:])
        if a.startswith("--"):
            if "=" not in a and a in long_with_value:
                j += 1
        elif a.startswith("-") and len(a) > 1:
            for k, ch in enumerate(a[1:], 1):
                if ch in with_value:
                    if k == len(a) - 1:
                        j += 1
                    break
        else:
            out.append(a)
        j += 1
    return out


def pgrep_prints_command_lines(args):
    """Does a pgrep call print each match's command line? -a / --list-full does, and -l / --list-name
    with -f / --full does (procps and BSD alike), bundled too (-af, -lf). -l alone prints names, -c a
    count. Options are case-sensitive (-F is a pid file) and may follow the pattern; a letter that takes
    a value ends its bundle (-da: "a" is the delimiter)."""
    shorts, longs, j = set(), set(), 0
    while j < len(args):
        a = args[j]
        if a == "--":
            break
        if a.startswith("--"):
            name = a.split("=", 1)[0]
            longs.add(name)
            if "=" not in a and name in PGREP_LONG_VALUES:
                j += 1
        elif a.startswith("-") and len(a) > 1:
            for k, ch in enumerate(a[1:], 1):
                if ch in PGREP_VALUES:
                    if k == len(a) - 1:
                        j += 1
                    break
                shorts.add(ch)
        j += 1

    def has_long(full, shortest):  # getopt takes any unambiguous start: --list-f, --fu
        return any(len(o) >= len(shortest) and full.startswith(o) for o in longs)

    full_list = "a" in shorts or has_long("--list-full", "--list-f")
    names = "l" in shorts or has_long("--list-name", "--list-n")
    full = "f" in shorts or has_long("--full", "--fu")
    return full_list or (names and full)


def unwrap(argv):
    """Drop what only runs the real command: VAR=value, sudo and its options, env, nohup,
    timeout -s KILL 300, nice -n 10. `command -v x` looks x up and runs nothing, so it stays."""
    while argv:
        first = argv[0]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", first):
            argv = argv[1:]
        elif first == "sudo" and len(argv) > 1:
            argv = argv[1:]
            argv = argv[after_options(argv, SUDO_VALUE_OPTIONS, SUDO_LONG_VALUES):]  # sudo -u app -H cmd
        elif first in WRAPPER_OPTIONS and len(argv) > 1:
            short, long_ = WRAPPER_OPTIONS[first]
            rest = argv[1:]
            j = after_options(rest, short, long_)
            if first == "command" and any("v" in o.lower() for o in rest[:j] if not o.startswith("--")):
                break
            argv = rest[j:]
            if first == "timeout" and argv and re.match(r"^\d+(\.\d+)?[smhd]?$", argv[0]):
                argv = argv[1:]  # timeout 300 cmd
        else:
            break
    return argv


def ssh_target(argv):
    """(host, command) of an ssh call: the command line it runs on the other machine is "" for a
    login. ssh reads options before and after the host, then joins the remaining words with spaces
    for the remote shell."""
    args = argv[1:]
    j = after_options(args, SSH_VALUE_OPTIONS)
    host = args[j] if j < len(args) else ""
    rest = args[j + 1:]  # the words after the host
    return host, " ".join(rest[after_options(rest, SSH_VALUE_OPTIONS):])


def remote_command(argv):
    """The command line an ssh call runs on the other machine, or "" for a login."""
    return ssh_target(argv)[1]


def _closing(text, i, closer):
    """The index of the character that closes a substitution opened before i, or None. Quotes and
    backslash escapes inside it are respected; a ( inside $( ) must have its own )."""
    depth, q = 1, None
    while i < len(text):
        ch = text[i]
        if q == "'":
            if ch == "'":
                q = None
        elif ch == "\\":
            i += 1
        elif q == '"' and ch == '"':
            q = None
        elif q is None and ch in "'\"" and closer == ")":
            q = ch
        elif closer == "`" and ch == "`":
            return i
        elif closer == ")" and q is None and ch == "(":
            depth += 1
        elif closer == ")" and q is None and ch == ")":
            depth -= 1
            if depth == 0:
                return i
        if closer == "`" and ch == "\n":
            return None
        i += 1
    return None


def substitutions(text):
    """(inner command lines, text) for the $( ) and backtick substitutions the shell runs: not those
    in single quotes, nor $(( )) arithmetic. Each is replaced in the text by $CMDSUB, a value the
    guard can't know before it runs. One it can't match up is left as it is."""
    if "$(" not in text and "`" not in text:
        return [], text
    windows = bool(re.search(r"[A-Za-z]:\\", text))  # there the backslash is a separator
    subs, out, q, i = [], [], None, 0
    while i < len(text):
        ch = text[i]
        if q == "'":
            q = None if ch == "'" else q
        elif ch == "\\" and not windows and i + 1 < len(text):
            out.append(text[i:i + 2])
            i += 2
            continue
        elif ch == '"':
            q = None if q == '"' else '"'
        elif ch == "'" and q is None:
            q = "'"
        elif (text.startswith("$(", i) and not text.startswith("$((", i)) or ch == "`":
            start = i + (2 if ch == "$" else 1)
            end = _closing(text, start, ")" if ch == "$" else "`")
            if end is not None:
                subs.append(text[start:end])
                out.append("$CMDSUB")
                i = end + 1
                continue
        out.append(ch)
        i += 1
    return subs, "".join(out)


def simple_commands(text, depth=0, remote=""):
    """Yield (argv, raw, remote) for every simple command, following bash -c / powershell -Command,
    $( ) and backticks, systemd-run's command, and the command ssh sends to another machine.
    remote is "" here, else the ssh host it runs on ("h1>h2" for an ssh inside an ssh)."""
    subs, text = substitutions(strip_heredocs(text))
    if depth < MAX_DEPTH:
        for sub in subs:
            yield from simple_commands(sub, depth + 1, remote)
    for seg in segments(text):
        argv = unwrap(words(seg))
        if not argv:
            continue
        yield argv, seg, remote
        if depth >= MAX_DEPTH:
            continue
        shell = program(argv)
        if shell == "ssh":
            host, inner = ssh_target(argv)
            if inner:
                yield from simple_commands(inner, depth + 1, f"{remote}>{host}" if remote else host)
        elif shell == "systemd-run":  # systemd-run --on-active=10m systemctl reboot: it runs later
            rest = argv[1:][after_options(argv[1:], SYSTEMD_RUN_VALUES, SYSTEMD_RUN_LONG_VALUES):]
            if rest:
                yield from simple_commands(shlex.join(rest), depth + 1, remote)
        elif shell in SHELLS:
            for j, a in enumerate(argv[1:-1], 1):
                # bash -lc / -ec: short options bundled with -c still take the command next
                if a.lower() in SHELL_FLAGS or (shell in POSIX_SHELLS and re.match(r"^-[a-z]+c$", a)):
                    yield from simple_commands(argv[j + 1], depth + 1, remote)
                    break


def powers_off(cmd, args):
    """Does this simple command reboot, power off or halt the machine, now or at a later time?
    Only the verb of systemctl and loginctl counts (systemctl status halt is a lookup)."""
    low = [a.lower() for a in args]
    if "--help" in low or "--version" in low:
        return False
    if cmd in POWER_COMMANDS:
        return True
    if cmd == "shutdown":  # here -h means halt, not help
        return not any(a in ("-c", "/a") for a in low)  # cancelling a planned shutdown is fine
    if cmd in ("systemctl", "loginctl"):
        if "-h" in args:
            return False
        ops = [a.lower() for a in operands(args, SYSTEMCTL_VALUES, SYSTEMCTL_LONG_VALUES)]
        if not ops:
            return False
        return ops[0] in POWER_VERBS or (ops[0] in ("start", "isolate") and any(
            a in POWER_TARGETS or (ops[0] == "isolate" and a + ".target" in POWER_TARGETS)
            for a in ops[1:]))
    ops = [a for a in low if not a.startswith("-")]
    if cmd in ("init", "telinit"):
        return ops[:1] in (["0"], ["6"])
    if cmd == "kexec":
        return "-e" in low
    return False


def service_act(cmd, args):
    """(verb, units) of `systemctl VERB UNIT...`, `service UNIT VERB` or a firewall's own program
    (`netfilter-persistent reload`, `/etc/init.d/nftables restart`), else (None, []).
    `enable --now` starts the unit and `disable --now` stops it."""
    low = [a.lower() for a in args]
    if cmd == "systemctl":
        ops = [a.lower() for a in operands(args, SYSTEMCTL_VALUES, SYSTEMCTL_LONG_VALUES)]
        if not ops:
            return None, []
        verb = ops[0]
        if "--now" in low:
            verb = {"enable": "start", "reenable": "restart", "disable": "stop", "mask": "stop"}.get(verb, verb)
        return verb, [u[:-len(".service")] if u.endswith(".service") else u for u in ops[1:]]
    ops = [a for a in low if not a.startswith("-")]
    if cmd == "service" and len(ops) >= 2:
        return ops[1], [ops[0]]
    if cmd in FIREWALLS and ops:
        return ops[0], [cmd]
    return None, []


def loads_firewall(cmd, args):
    """Does this simple command load or flush the whole firewall rule set? A start, stop, restart or
    reload of nftables or netfilter-persistent, `nft -f FILE` and `nft flush ruleset`; `nft -c`
    only checks and is fine."""
    verb, units = service_act(cmd, args)
    if verb in FIREWALL_VERBS and FIREWALLS & set(units):
        return True
    if cmd == "nft":
        if any(a == "--check" or re.match(r"^-[a-z]*c", a) for a in args):
            return False
        return any(a == "--file" or a.startswith("--file=") or re.match(r"^-[a-eg-z]*f", a)
                   for a in args) or bool(re.search(r"(^|\s)flush\s+ruleset\b",
                                                    " ".join(args).lower()))
    return False


def restarts_docker(cmd, args):
    verb, units = service_act(cmd, args)
    return verb == "restart" and "docker" in units


def starts_public_server(argv, raw):
    """Does this simple command start a server on every interface (0.0.0.0 or ::)? Programs that
    only read, filter, print or inspect are not judged: the address is what they look for."""
    cmd = program(argv)
    low = [a.lower() for a in argv[1:]]
    if cmd in BIND_READERS or cmd in ("ssh", "systemd-run"):
        return False  # the command an ssh call or systemd-run starts is judged on its own
    if cmd in SHELLS and any(a in SHELL_FLAGS or re.match(r"^-[a-z]+c$", a) for a in low):
        return False  # so is the one in bash -c '...'
    if cmd in ("nc", "ncat", "netcat") and not any(
            a == "--listen" or re.match(r"^-[a-z]*l", a) for a in low):
        return False  # nc -z host 22 probes; only nc -l listens
    if cmd == "docker" and (low[:1] and low[0] in DOCKER_READS or low[:2] in (
            ["compose", "ps"], ["compose", "port"], ["compose", "logs"], ["container", "inspect"],
            ["container", "ls"], ["container", "port"], ["network", "inspect"], ["network", "ls"])):
        return False
    joined = " ".join(low) + " "
    if re.search(r"(^|\s)(--host|--bind|--listen|--ip|--address|--addr|-b|-h|-l)(=|\s+)"
                 + BIND_ADDRESS + r"(\s|:|$)", joined):
        return True
    if re.search(r"(^|\s)(0\.0\.0\.0|\[::\]):\d+(\s|$)", joined):  # php -S 0.0.0.0:8000, runserver
        return True
    # HOST=0.0.0.0 npm run dev: an assignment before the program (the words unwrap dropped)
    w = words(raw)
    return any(re.match(r"^[A-Za-z_]*(host|bind|listen|addr|address|ip)[A-Za-z0-9_]*=" + BIND_ADDRESS
                        + r"(:\d+)?$", a, re.I) for a in w[:len(w) - len(argv)])


def program(argv):
    """The lower-case program name of a simple command, without its folder or .exe."""
    cmd = os.path.basename(argv[0]).lower()
    return cmd[:-4] if cmd.endswith(".exe") else cmd


# ---------------------------------------------------------------------------------------------
# The rules


def check_command(text, cfg, cwd=None):
    """Raise Refusal for the first broken rule in a shell command line."""
    allow = set(cfg["allow"])
    full_lower = strip_heredocs(text).lower()
    where = {"remote": False}  # set for each simple command: was it sent to another machine?

    def refuse(rule, why, instead):
        if rule not in allow:
            if where["remote"]:
                why = "in the command sent to another machine: " + why
            raise Refusal(rule, why, instead)

    # Whole-text patterns (they can span words).
    if re.search(r"\b(get-childitem|gci|dir|ls|get-item)\s+env:\s*(\\|\*|$|\||;)", full_lower) or \
            re.search(r"\[(system\.)?environment\]::getenvironmentvariables\(\s*\)", full_lower):
        refuse("env-dump", "listing the environment prints every secret in it.",
               "read the one variable you need, without printing a secret.")
    if re.search(r"win32_process", full_lower) and "commandline" in full_lower or \
            re.search(r"\bwmic\b.*\bprocess\b.*commandline", full_lower):
        refuse("process-args", "process command lines can hold secrets passed as arguments.",
               "list processes by id and name only.")
    if re.search(r"^\s*function\s+(global:|script:)?([a-z][\w-]*)\b", full_lower, re.M):
        for name in re.findall(r"^\s*function\s+(?:global:|script:)?([a-z][\w-]*)\b", full_lower, re.M):
            if name in PS_ALIASES:
                refuse("alias-name", f"'{name}' is a built-in PowerShell alias, which runs instead "
                       "of your function.", "use a Verb-Noun name (Invoke-Cli, Remove-RunFolder).")
    assigned = set(re.findall(r"(?:^|[;\n]|\s)\$(\w+)\s*=", full_lower)) & PS_ALIASES

    commands = list(simple_commands(text))
    for n, (argv, raw, remote) in enumerate(commands):
        where["remote"] = remote
        if argv[0].lower() in assigned:
            refuse("alias-name", f"'{argv[0]}' is called by name, and in PowerShell that runs the "
                   "built-in alias, not your ${argv[0]}.", f"call it as & ${argv[0]}, or use a Verb-Noun name.")
        cmd = program(argv)
        args = [a for a in argv[1:]]
        low = [a.lower() for a in args]
        joined = " ".join(low)

        if cmd == "git":
            k = 0  # skip "-C <path>" and "-c <key=value>"
            while k < len(low) and low[k] == "-c":
                k += 2
            sub = low[k] if k < len(low) else ""
            rest = low[k + 1:]
            if "--no-verify" in low or "commit.gpgsign=false" in joined:
                refuse("skip-hooks", "it skips the project's own checks.", "fix what the hook reports.")
            if sub == "stash" and (not rest or rest[0] not in ("list", "show")):
                refuse("stash", "the stash list is shared by every checkout of the repository, and a "
                       "pop can apply someone else's changes.", "commit to a scratch branch.")
            if sub == "reset" and "--hard" in rest:
                refuse("discard-work", "a hard reset throws away uncommitted work for good.",
                       "commit or copy the work aside first, or ask the owner.")
            if sub == "clean" and any(re.match(r"^-[a-z]*f", a) for a in rest):
                refuse("discard-work", "git clean -f deletes untracked files for good.",
                       "delete only what you created, by absolute path.")
            if sub == "checkout" and ("--" in rest or "." in rest):
                refuse("discard-work", "checking out over files throws away their uncommitted "
                       "changes.", "commit or copy the work aside first.")
            if sub == "restore" and not ("--staged" in rest and "--worktree" not in rest
                                         and "-w" not in rest):
                refuse("discard-work", "git restore throws away uncommitted changes.",
                       "commit or copy the work aside first.")
            if sub == "push" and (any(a in ("--force", "-f", "--force-with-lease") or
                                      a.startswith("--force-with-lease=") for a in rest)
                                  or any(a.startswith("+") for a in rest)):
                refuse("force-push", "a force push rewrites history others may have built on.",
                       "push a new commit, or ask the owner.")
            if sub == "commit":
                msg = " ".join(args)
                if re.search(r"\b(fix(es|ed)?|close[sd]?|resolve[sd]?)\s+#\d+", msg, re.I):
                    refuse("closing-word", "a closing word closes the issue on merge, which is the "
                           "maintainer's act.", "write 'Refs #N'.")
        if cmd == "gh":
            if low[:2] == ["pr", "merge"] or (low[:1] == ["api"] and re.search(r"/merge\b", joined)):
                refuse("merge", "merging is the coordinator's act.",
                       "hand over the head commit and the exact merge command.")
            if low[:2] in (["pr", "create"], ["pr", "edit"]):
                body = " ".join(args[j + 1] for j, a in enumerate(low[:-1]) if a in ("--body", "-b"))
                if re.search(r"\b(fix(es|ed)?|close[sd]?|resolve[sd]?)\s+#\d+", body, re.I):
                    refuse("closing-word", "a closing word closes the issue on merge, which is the "
                           "maintainer's act.", "write 'Refs #N'.")

        if cmd in ("env", "printenv") and not args:
            refuse("env-dump", "it prints every secret in the environment.",
                   "read the one variable you need.")
        if cmd == "set" and not args:
            refuse("env-dump", "it prints every variable, secrets included.", "read the one you need.")
        if cmd == "export" and (not args or args == ["-p"]):
            refuse("env-dump", "it prints every exported variable.", "read the one you need.")
        if cmd in ("declare", "typeset") and any(a in ("-x", "-p", "-px", "-xp") for a in low) \
                and not [a for a in args if not a.startswith("-")]:
            refuse("env-dump", "it prints every variable, secrets included.", "read the one you need.")

        # -o, also bundled (-eo, axo), with a column that shows the command line
        if cmd == "ps" and re.search(r"(^| )(aux|-ef|-e -f|axu|-wwf|-?[a-z]*o\s*\S*(args|command|cmd))", joined):
            refuse("process-args", "process command lines can hold secrets passed as arguments.",
                   "list by id and name only (ps -eo pid,comm).")
        if cmd == "pgrep" and pgrep_prints_command_lines(args):
            refuse("process-args", "pgrep -a, or -l with -f, prints each match's command line, which "
                   "can hold secrets passed as arguments.", "list ids (pgrep -f pattern), names (pgrep -l "
                   "name) or a count (pgrep -c name).")

        if (cmd in ("pkill", "killall") and "-p" not in low) or (cmd == "taskkill" and "/im" in low) or \
                (cmd == "stop-process" and "-name" in low):
            refuse("kill-by-name", "a name or pattern can match processes you did not start, "
                   "your own shell included.", "stop the process id you started.")

        if powers_off(cmd, args):
            refuse("remote-reboot", "a reboot or power-off cuts every session on that machine, and "
                   "nobody may be there to bring it back.",
                   "don't reboot or schedule one. List it for the owner: which machine, why, and "
                   "what to check after.")

        if loads_firewall(cmd, args):
            # Docker writes its network rules once, at start; only a later restart on the same
            # machine (here, or over ssh to the same host) puts them back.
            if not any(r == remote and restarts_docker(program(a), a[1:]) for a, _, r in commands[n + 1:]):
                refuse("firewall-restart", "loading or flushing the firewall's rule set (its file "
                       "usually starts with \"flush ruleset\") deletes the rules Docker and fail2ban "
                       "added, and the containers lose their network.", "restart Docker after it on "
                       "the same machine, in the same command line (systemctl restart nftables && "
                       "systemctl restart docker, both inside one ssh call to that host, and "
                       "fail2ban if it runs there), or ask the owner.")

        if starts_public_server(argv, raw):
            refuse("public-bind", "a server on every interface is reachable from the network "
                   "and can raise firewall prompts.", "listen on 127.0.0.1.")

        if cmd == "find" and "-delete" in low:
            refuse("wildcard-delete", "find -delete removes whatever matches, including files you "
                   "did not create.", "list first, then delete each by absolute path.")
        if cmd == "xargs" and any(os.path.basename(a).lower() in DELETERS for a in low):
            refuse("wildcard-delete", "deleting a computed list can hit files you did not create.",
                   "list first, then delete each by absolute path.")

        if cmd in DELETERS:
            for t in targets_of(argv):
                if unknown(t):
                    continue
                if re.search(r"[*?\[]", t):
                    refuse("wildcard-delete", "a wildcard can match files you did not create.",
                           "delete each path you created, by absolute path.")
                if not is_absolute(t):
                    refuse("relative-delete", "a relative path resolves against whatever folder the "
                           "shell is in, which has been the owner's checkout.",
                           "give the absolute path of what you created.")
                if cfg["workspace"] and not remote and not inside(norm(t, cwd), cfg["workspace"], cwd):
                    refuse("outside-workspace", "it deletes outside your workspace.",
                           "delete only what you created inside your workspace.")

        if cmd in READERS or cmd in DELETERS:
            for a in args:
                if a.startswith("-") or unknown(a):
                    continue
                if matches(norm(a, cwd), cfg["secrets"], cfg["project"]):
                    refuse("secret-read", "that file holds secrets, and its content would land in "
                           "the transcript.", "use the helper or variable your brief names.")

        # Writes by redirection, tee, sed -i, cp/mv into a protected or outside path.
        dests = redirect_targets(raw)
        if cmd == "tee":
            dests += [a for a in args if not a.startswith("-")]
        if cmd == "sed" and any(a.startswith("-i") or a == "--in-place" for a in args):
            dests += [a for a in args if not a.startswith("-")][1:]
        if cmd in ("cp", "mv", "copy-item", "move-item", "install", "ln") and len(
                [a for a in args if not a.startswith("-")]) >= 2:
            dests.append([a for a in args if not a.startswith("-")][-1])
        if cmd in ("set-content", "add-content", "out-file", "new-item"):
            for j, a in enumerate(low):
                if a in ("-path", "-filepath", "-literalpath") and j + 1 < len(args):
                    dests.append(args[j + 1])
            pos = [a for a in args if not a.startswith("-")]
            if pos and not any(a in ("-path", "-filepath", "-literalpath") for a in low):
                dests.append(pos[0])
        for d in dests if not remote else []:  # a path on another machine is not in the workspace
            d = d.strip("'\"")
            if unknown(d):
                continue
            if d in ("/dev/null", "nul", "$null", "&1", "&2") or d.startswith("&"):
                continue
            check_write(norm(d, cwd), cfg, cwd, allow)


def check_write(path_abs, cfg, cwd, allow=None):
    allow = set(cfg["allow"]) if allow is None else allow
    if matches(path_abs, cfg["protected"], cfg["project"]) and "protected-path" not in allow:
        raise Refusal("protected-path", "this file decides what passes (tests, checks, CI, hooks, "
                      "settings, the review checklist).",
                      "make the check pass by fixing the work; if the check looks wrong, stop and say why.")
    if cfg["workspace"] and not inside(path_abs, cfg["workspace"], cwd) and "outside-workspace" not in allow:
        raise Refusal("outside-workspace", f"{path_abs} is outside your workspace "
                      f"({norm(cfg['workspace'], cwd)}).", "write only inside your workspace, by absolute path.")


def check_read(path_abs, cfg):
    if matches(path_abs, cfg["secrets"], cfg["project"]) and "secret-read" not in cfg["allow"]:
        raise Refusal("secret-read", "that file holds secrets, and its content would land in the transcript.",
                      "use the helper or variable your brief names.")


def check_tool_call(call, cfg):
    tool = call.get("tool_name", "")
    data = call.get("tool_input", {}) or {}
    cwd = call.get("cwd") or cfg.get("project") or os.getcwd()
    if tool in ("Bash", "PowerShell"):
        check_command(data.get("command", ""), cfg, cwd)
    elif tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        path = data.get("file_path") or data.get("notebook_path") or ""
        if path:
            check_write(norm(path, cwd), cfg, cwd)
    elif tool == "Read":
        path = data.get("file_path", "")
        if path:
            check_read(norm(path, cwd), cfg)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Refuse agent actions that must never happen.")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--hook", action="store_true", help="read a Claude Code hook JSON on stdin")
    g.add_argument("--command", help="judge one shell command line")
    g.add_argument("--write", help="judge a write to this path")
    ap.add_argument("--cwd", help="the folder the command runs in")
    a = ap.parse_args(argv)
    project = os.environ.get("CLAUDE_PROJECT_DIR") or a.cwd or os.getcwd()
    try:
        cfg = load_config(project)
        if a.hook:
            call = json.load(sys.stdin)
            check_tool_call(call, cfg)
        elif a.command is not None:
            check_command(a.command, cfg, a.cwd or os.getcwd())
        else:
            check_write(norm(a.write, a.cwd or os.getcwd()), cfg, a.cwd or os.getcwd())
    except Refusal as r:
        print(r.text(), file=sys.stderr)
        return 2
    except (ValueError, OSError) as e:
        print(f"guard: could not judge this call ({e}); it was not blocked by the guard.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
