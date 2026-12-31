#!/usr/bin/env python3
"""ops-script-lint: a narrow lint for shell scripts that change servers. Never prints the matched text.

What it does
  Reads whole shell scripts and reports the patterns that have broken real servers, one record per
  finding: {"path": "deploy.sh", "line": 12, "rule": "kill-by-name", "severity": "error", "why": "..."}
  The rules, each with its id:
    strict-mode                no `set -e` (or -euo pipefail, -o errexit) in the first lines of a script
                               with a #! line: a failed step goes on to the next one
    default-target             a variable with TARGET, HOST or SERVER as a whole word of its name
                               given a default (${SERVER:-host-a}, TARGET=${1:-host-a},
                               DEPLOY_HOST): a forgotten argument sends the script to the default
                               machine. Loopback defaults are fine; so are names ending in _DIR,
                               _PATH, _FILE, _NAME, _KEY, _TYPE, _PORT, _URL or _USER, and the hosts
                               of services the app talks to (DB_HOST, REDIS_HOST, SMTP_SERVER, ...)
    secret-in-remote-command   a password-like variable or literal inside an ssh command string, a
                               password stuck to -p (mysql -p"$X"), --password=..., sshpass -p:
                               visible in `ps` on both machines and in shell history and logs
    kill-by-name               pkill or killall; with -f it matches whole command lines, the SSH
                               session running the script included (error), else a warning
    firewall-restart           a restart or reload of nftables, firewalld (or nft -f) with no
                               docker and fail2ban restart after it: "flush ruleset" wipes their rules.
                               An error when one missing is named anywhere in the script's code
                               (it knows the host runs it); a note when the missing ones are never
                               named. ufw is left out: its reload rebuilds only its own chains
    restart-without-configtest a restart or reload of sshd, apache, nginx or postfix with no config
                               test before it (sshd -t, apache2ctl configtest, nginx -t, postfix
                               check); for mariadb/mysql, which has none, a note
    reboot                     reboot, shutdown, poweroff, halt, systemctl reboot, init 0/6
    rm-unset-var               rm -r on "$V/..." without ${V:?}: an empty V makes it "/..."
    unbounded-wait             a while/until loop that sleeps with no counter or time limit
    curl-pipe-sh               a download piped into a shell (curl ... | sh, sh -c "$(curl ...)")
    hardcoded-version          a fixed version (php8.2, /etc/php/8.2, postgresql-15): a note
  Severity is error, warning or note. Notes are printed but do not change the exit code.

  It complements a command guard that sees one command at a time: these rules need the whole file
  (a firewall restart is fine when docker and fail2ban are restarted after it).

  Silencing: a comment `# lint: allow RULE reason` on a line silences RULE on that line (several
  rules: `allow kill-by-name,reboot reason`). The reason is required: without one the finding stays.
  strict-mode is about the whole file: its allow comment may be anywhere in the first 20 lines.

Why
  In one project's own scripts: a target helper defaulted to the first server, and a forgotten
  variable sent a site script to production; four scripts put passwords inside remote command
  strings; two restarted nftables, whose "flush ruleset" wiped Docker's and fail2ban's rules;
  pkill -f inside SSH cut its own session twice. Each is a pattern a few lines of reading can find.

What it prints
  Where, which rule and why, never the matched text (it may hold a password). Then always one
  summary line on standard error: "nothing found (3 file(s), 420 line(s) scanned)" or
  "4 finding(s), 1 note(s) (...)".

Usage
  ops-script-lint.py scripts/*.sh scripts/lib/*.sh
  ops-script-lint.py --git-files --format text            every tracked shell script
  ops-script-lint.py scripts/                             the shell scripts inside a folder

  A file named on the command line is read whatever its name; inside a folder and with --git-files,
  only shell scripts (.sh, .bash, or a #! line naming sh, bash, dash, ksh or zsh).

Reads: the files you name, or `git ls-files` and the files it lists. Changes nothing.
Calls: git (only with --git-files). No network.
Exit codes: 0 nothing found (notes allowed), 1 a finding, 2 bad command line, 4 git failed or a file
is unreadable: then nothing was scanned.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common, textlines  # noqa: E402

STRICT_WITHIN = 10          # strict mode must come within the first 10 lines of code
ALLOW_HEADER_LINES = 20     # where a file-level allow comment (strict-mode) may sit
ALLOW = re.compile(r"#\s*lint:\s*allow\s+([\w-]+(?:\s*,\s*[\w-]+)*)(?:\s+(\S.*))?")
SHELL_SHEBANG = re.compile(r"^#!.*\b(sh|bash|dash|ksh|zsh)\b")
SHELL_EXTENSIONS = (".sh", ".bash")

# Where a command word can stand: the start of a command, after a separator, or after a word that
# runs the next one (sudo, exec, then, ssh HOST, ...). A command string's quotes become ";" first.
SSH_PREFIX = r"ssh(?:\s+(?:-[46AaCfGgKkMNnqsTtVvXxYy]+|-[BbcDEeFIiJLlmOoPpQRSWw]\s*\S+))*\s+\S+"
CMD = (r"(?:^|[;&|({]|\$\(|`)\s*(?:(?:sudo|exec|nohup|command|env|time|then|do|else|elif|if|while|until|!"
       r"|xargs|timeout\s+\S+|" + SSH_PREFIX + r")(?:\s+-{1,2}[\w-]+(?:=\S+)?)*\s+)*")
END = r"(?![\w.-])"

# Words that only print, test or search text: a string after them is never a command.
MESSAGE_WORDS = {"echo", "printf", "grep", "egrep", "fgrep", "rg", "sed", "awk", "test", "[", "[[", "read",
                 "case", "return"}
MESSAGE_PREFIXES = re.compile(r"^(log|warn|die|info|err|error|note|say|msg|fail|step|ok|abort|print|title|"
                              r"heading|banner|header|section|debug|notice|success|done|usage)\w*$")
# A quoted string whose first word is one of these is a command for later (a helper's argument, a
# remote command), so it is read as code.
COMMAND_WORDS = {"sudo", "systemctl", "service", "pkill", "killall", "kill", "reboot", "shutdown", "poweroff",
                 "halt", "init", "nft", "ufw", "firewall-cmd", "rm", "curl", "wget", "sshd", "nginx", "apache2ctl",
                 "apachectl", "httpd", "postfix", "mysql", "mariadb", "mysqldump", "mariadb-dump", "mysqladmin",
                 "mariadb-admin", "docker", "bash", "sh", "set", "cd", "apt", "apt-get", "dnf", "yum", "cp", "mv",
                 "chmod", "chown", "tee", "cat", "fail2ban-client", "netfilter-persistent", "sshpass", "ssh"}

PASSWORD_NAME = re.compile(r"(?i)(?:^|_)(?:pass|password|passwd|pw|secret|token|api_?key|credentials?)(?:_|$)")
VAR_REF = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)")
MYSQL_LIKE = re.compile(r"(?<![\w-])(mysql|mariadb|mysqldump|mariadb-dump|mysqladmin|mariadb-admin|mysqlcheck|"
                        r"mysqlimport|mysqlshow)(?![\w-])")


def is_shell_script(path):
    if path.endswith(SHELL_EXTENSIONS):
        return True
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return bool(SHELL_SHEBANG.match(handle.readline()))
    except OSError:
        return False


# ---------------------------------------------------------------------------------------------
# Reading a script: logical lines with three views of the same length, so offsets line up.
#   raw   the text itself
#   code  comments blanked
#   text  code with message commands (echo, log, grep ...) blanked: what assignments and secrets are read in
#   cmd   text with every quoted string blanked, except command strings (after ssh, -c, eval, or
#         starting with a command word), whose quotes become ";" so a command can start inside
# ---------------------------------------------------------------------------------------------

# A here-document whose line also names one of these feeds a shell: its body is code.
SHELL_FED = re.compile(r"(?<![\w.-])(ssh|bash|sh|sudo|su|dash|zsh)(?![\w.-])")
HEREDOC = re.compile(r"(?<![<])<<(-?)\s*(?:'([A-Za-z_]\w*)'|\"([A-Za-z_]\w*)\"|\\?([A-Za-z_]\w*))")


class Logical:
    def __init__(self, raw, first_line, line_starts, strings):
        self.raw, self.first_line, self.line_starts, self.strings = raw, first_line, line_starts, strings

    def line_at(self, offset):
        """The physical line number of an offset into this logical line."""
        number = self.first_line
        for index, start in enumerate(self.line_starts):
            if offset >= start:
                number = self.first_line + index
        return number


def split_logical(text):
    """The script as Logical lines: a command continued with a backslash or an open quote is one line.

    A here-document fed to a shell (ssh ... <<EOF, bash <<EOF) is read as code; one fed to anything
    else (cat > file <<EOF) is data and skipped. Quotes, comments and here-documents are tracked the
    way a shell does, closely enough for a lint; ${#x} and $# are not comments."""
    physical = text.split("\n")
    logical, buffer, starts, strings, first = [], "", [], [], 1
    quote, quote_start, pending, body = None, 0, [], []   # body: here-documents being read, innermost last
    index = 0
    while index < len(physical):
        line = physical[index]
        number = index + 1
        index += 1
        if body and not buffer:
            delimiter, strip_tabs, is_shell = body[-1]
            if (line.lstrip("\t") if strip_tabs else line).strip() == delimiter:
                body.pop()
                continue
            if not is_shell:
                continue
        if not buffer:
            first = number
        starts.append(len(buffer))
        position = len(buffer)
        buffer += line
        column, escaped, commented = position, False, False
        while column < len(buffer):
            char = buffer[column]
            if escaped:
                escaped = False
            elif quote == "'":
                if char == "'":
                    strings.append((quote_start, column, "'"))
                    quote = None
            elif quote == '"':
                if char == "\\":
                    escaped = True
                elif char == '"':
                    strings.append((quote_start, column, '"'))
                    quote = None
            elif char == "\\":
                escaped = True
            elif char in "'\"":
                quote, quote_start = char, column
            elif char == "#" and (column == 0 or buffer[column - 1] in " \t\n;|&(") and buffer[column - 1:column] != "$":
                commented = True   # the rest of the line is a comment (code_view blanks it)
                break
            elif char == "<" and HEREDOC.match(buffer, column) and buffer[column - 1:column] != "<":
                match = HEREDOC.match(buffer, column)
                delimiter = match.group(2) or match.group(3) or match.group(4)
                pending.append((delimiter, bool(match.group(1)), bool(SHELL_FED.search(buffer))))
                column = match.end() - 1
            column += 1
        continued = quote is not None or (not commented and buffer.endswith("\\") and not escaped_end(buffer))
        if continued and index < len(physical):
            buffer += "\n"
            continue
        logical.append(Logical(buffer, first, starts, strings))
        buffer, starts, strings, quote = "", [], [], None
        if pending:
            body.extend(reversed(pending))   # the first here-document on a line is read first
            pending = []
    return logical


def escaped_end(buffer):
    """True when the final backslash is itself escaped (an even run of backslashes)."""
    run = len(buffer) - len(buffer.rstrip("\\"))
    return run % 2 == 0


def code_view(logical):
    """raw with comments blanked (outside quotes, a # that starts a word)."""
    raw, inside = logical.raw, [False] * len(logical.raw)
    for start, end, _ in logical.strings:
        for position in range(start, end + 1):
            inside[position] = True
    chars = list(raw)
    position = 0
    while position < len(chars):
        if chars[position] == "#" and not inside[position] and (position == 0 or raw[position - 1] in " \t\n;|&(") \
                and not raw[:position].endswith("$"):
            while position < len(chars) and chars[position] != "\n":
                chars[position] = " "
                position += 1
            continue
        position += 1
    return "".join(chars)


SEPARATORS = re.compile(r"[;&|(){}\n`]|\$\(")


def segments(code, strings):
    """(start, end) of each simple command, split at separators outside quotes."""
    inside = set()
    for start, end, _ in strings:
        inside.update(range(start, end + 1))
    bounds, start = [], 0
    for match in SEPARATORS.finditer(code):
        if match.start() in inside:
            continue
        bounds.append((start, match.start()))
        start = match.end()
    bounds.append((start, len(code)))
    return bounds


def first_word(piece):
    """The command word of a simple command, past assignments and sudo-like words."""
    for word in piece.split():
        if re.match(r"^[A-Za-z_]\w*=", word) or word in ("sudo", "!", "then", "do", "else", "elif", "if",
                                                          "while", "until", "exec", "command", "time"):
            continue
        return word.strip("\"'")
    return ""


def views(logical):
    """(code, text, cmd) for one logical line; all three as long as its raw text."""
    code = code_view(logical)
    strings = [s for s in logical.strings if code[s[0]] in "'\""]   # strings inside comments are gone
    text = list(code)
    message_spans = []
    for start, end in segments(code, strings):
        word = first_word(code[start:end])
        if word in MESSAGE_WORDS or MESSAGE_PREFIXES.match(word):
            message_spans.append((start, end))
            for position in range(start, end):
                if text[position] != "\n":
                    text[position] = " "
    text = "".join(text)
    cmd = list(text)
    for start, end, quote in strings:
        if any(s <= start < e for s, e in message_spans):
            continue
        before = text[:start]
        content = text[start + 1:end]
        segment_text = before[max(before.rfind(c) for c in ";&|\n") + 1:]
        words = content.split()
        command_string = (re.search(r"(?<![\w-])ssh(?![\w-])", segment_text) or re.search(r"(?:^|\s)-c\s*$", before)
                          or re.search(r"\beval\s*$", before) or (words and words[0] in COMMAND_WORDS))
        if command_string:
            cmd[start] = ";"
            if end < len(cmd):
                cmd[end] = ";"
        elif quote == '"' and ("$(" in content or "`" in content):
            continue   # a command substitution inside a string still runs
        else:
            for position in range(start + 1, min(end, len(cmd))):
                if cmd[position] != "\n":
                    cmd[position] = " "
    return code, text, "".join(cmd)


# ---------------------------------------------------------------------------------------------
# The rules. Each yields (offset, rule, severity, why) for one logical line, or for the file.
# ---------------------------------------------------------------------------------------------

KILL = re.compile(CMD + r"(pkill|killall)" + END)
REBOOT = re.compile(CMD + r"(?P<what>(?:reboot|poweroff|halt)" + END + r"(?!\s*\))|shutdown" + END + r"(?!\s+-c)(?!\s*\))"
                    r"|systemctl\s+(?:-\S+\s+)*(?:reboot|poweroff|halt|kexec|soft-reboot)" + END
                    + r"|init\s+[06]\b)")
CURL_PIPE = re.compile(r"(?<![\w-])(curl|wget)(?![\w-])[^|;&\n]*\|\s*(?:sudo\s+(?:-\S+\s+)*)?(?:env\s+\S+\s+)?"
                       r"(?:ba|z|da|k)?sh" + END
                       + r"|(?<![\w-])(?:ba|z|da|k)?sh\s+(?:-\S+\s+)*(?:-c\s*;?\$\(|<\(\s*)\s*(curl|wget)(?![\w-])")
RM = re.compile(CMD + r"rm\s+")
RM_RECURSIVE = re.compile(r"(?:^|\s)(?:-[a-zA-Z]*[rR][a-zA-Z]*|--recursive)(?=\s)")
RM_TARGET = re.compile(r"(?:^|\s)\"?\$(?:\{([A-Za-z_]\w*)(?:(:?\?)[^}]*)?\}|([A-Za-z_]\w*|[1-9]))\"?/")
LOOP = re.compile(CMD + r"(while|until)" + END)
LOOP_OPEN = re.compile(CMD + r"(while|until|for|select)" + END)
LOOP_CLOSE = re.compile(r"(?:^|[;&|\s])done" + END)
SLEEP = re.compile(CMD + r"sleep" + END)
BOUNDED = re.compile(r"\(\(|\$\(\(|\blet\b|\bexpr\b|\s-(?:lt|le|gt|ge|eq)\b|\bSECONDS\b|\btimeout\b"
                     r"|(?i:\b\w*(?:tries|attempt|retr|count|deadline|elapsed|limit|max_wait)\w*\b)|\bdate\s+\+%s")
READ_LOOP = re.compile(r"(?:while|until)\s+(?:IFS=\S*\s+)?read\b")
# ufw is not here: `ufw reload` and `ufw enable` rebuild only ufw's own chains, so Docker's and
# fail2ban's rules stay (the kit's guard lets ufw reload through for the same reason).
FIREWALL_UNITS = r"(nftables|firewalld|netfilter-persistent)"
FIREWALL = re.compile(CMD + r"(?P<what>systemctl\s+(?:-\S+\s+)*(?:restart|reload|start|reload-or-restart|try-restart|"
                      r"enable\s+--now)\s+[^;&|\n]*?(?<![\w-])" + FIREWALL_UNITS + END
                      + r"|service\s+" + FIREWALL_UNITS + r"\s+(?:restart|reload|start)" + END
                      + r"|nft\s+(?:-[a-zA-Z]+\s+)*-[a-zA-Z]*f" + END + r"|nft\s+flush\s+ruleset"
                      + r"|firewall-cmd\s+(?:\S+\s+)*--reload" + END
                      + r"|netfilter-persistent\s+(?:reload|start|restart)" + END + r")")
NFT_CHECK = re.compile(r"\bnft\s+(?:-[a-zA-Z]+\s+)*-[a-zA-Z]*c|--check")
RESTARTS_DOCKER = re.compile(r"systemctl\s+(?:-\S+\s+)*(?:restart|start|reload-or-restart)\s+[^;&|\n]*?(?<![\w-])docker"
                             + END + r"|service\s+docker\s+restart")
RESTARTS_FAIL2BAN = re.compile(r"systemctl\s+(?:-\S+\s+)*(?:restart|reload|start|reload-or-restart)\s+[^;&|\n]*?"
                               r"(?<![\w-])fail2ban" + END + r"|service\s+fail2ban\s+(?:restart|reload)"
                               r"|fail2ban-client\s+(?:reload|restart)")
SERVICE_RESTART = re.compile(CMD + r"(?:systemctl\s+(?:-\S+\s+)*(?:restart|reload|reload-or-restart|try-restart)\s+"
                             r"([^;&|\n]+)|service\s+([\w@.-]+)\s+(?:restart|reload)" + END
                             + r"|(apache2ctl|apachectl)\s+(?:restart|graceful)" + END
                             + r"|(nginx)\s+-s\s+reload|(postfix)\s+reload" + END + r")")
SERVICES = {"sshd": "ssh", "ssh": "ssh", "apache2": "apache", "httpd": "apache", "apache2ctl": "apache",
            "apachectl": "apache", "nginx": "nginx", "postfix": "postfix", "mariadb": "mariadb",
            "mysql": "mariadb", "mysqld": "mariadb"}
CONFIG_TESTS = {
    "ssh": re.compile(r"(?<![\w-])sshd\s+(?:-\S+\s+)*-[tT]" + END),
    "apache": re.compile(r"(?<![\w-])(?:apache2ctl|apachectl)\s+(?:configtest|-t)" + END + r"|(?<![\w-])(?:httpd|apache2)\s+-t"
                         + END),
    "nginx": re.compile(r"(?<![\w-])nginx\s+(?:-\S+\s+)*-[tT]" + END),
    "postfix": re.compile(r"(?<![\w-])postfix\s+check" + END),
}
TEST_NAMES = {"ssh": "sshd -t", "apache": "apache2ctl configtest", "nginx": "nginx -t", "postfix": "postfix check"}
DEFAULT_SHAPE = re.compile(r"\$\{([A-Za-z_]\w*):?[-=]([^}]*)\}")
ASSIGN_DEFAULT = re.compile(r"(?:^|[\s;])([A-Za-z_]\w*)=[\"']?\$\{(?:[1-9]|[A-Za-z_]\w*):?[-=]([^}]*)\}")
# A name made of words split by "_" (or "-" in a function name) with TARGET, HOST or SERVER as one
# whole word: SERVER, DEPLOY_HOST, PROD_SERVERS, run_on_host. Not VHOST, HOSTNAME or ghost.
TARGET_NAME = re.compile(r"(?i)(?:^|[_-])(?:target|host|server)s?(?:[_-]|$)")
# ...but not one that ends in a word naming a property of the machine rather than the machine:
# TARGET_DIR, SERVER_NAME, HOST_KEY_TYPE, HOST_PORT, SERVER_URL, HOST_USER.
NOT_A_MACHINE = re.compile(r"(?i)_(?:dir|path|file|name|key|type|port|url|user)$")
# ...and not the host of a service the script's app talks to (DB_HOST=${DB_HOST:-db},
# SMTP_SERVER=${SMTP_SERVER:-mail}): its default is a local name or a Compose service, and a wrong
# one fails to connect; it does not send the script's own commands to another machine.
SERVICE_HOST = re.compile(r"(?i)^(?:db|database|mysql|mariadb|pg|postgres|postgresql|redis|memcached?|cache|smtp|"
                          r"mail|imap|ldap|mongo|mongodb|amqp|rabbitmq|elastic|elasticsearch)_")


def names_a_target(name):
    """True for a variable or function named like the machine a script acts on."""
    return bool(TARGET_NAME.search(name)) and not NOT_A_MACHINE.search(name) and not SERVICE_HOST.match(name)
LOOPBACK_DEFAULTS = {"localhost", "127.0.0.1", "::1", "", '""', "''"}
STRICT = re.compile(r"^\s*set\s+(?:-[a-zA-Z]*e[a-zA-Z]*|-o\s+errexit|(?:-[a-zA-Z]+\s+)*-o\s+errexit)\b|^#!.*\s-[a-zA-Z]*e\b")
VERSIONS = re.compile(r"(?<![\w.-])(?:php|python|ruby|perl)\d+\.\d+(?![\d])|/etc/php/\d+\.\d+|(?<![\w.-])postgresql[-@/]\d+"
                      r"|/etc/postgresql/\d+|(?<![\w.-])openjdk-\d+|(?<![\w.-])setup_\d+\.x|(?<![\w.-])mariadb-(?:server-)?\d+\.\d+")
INSIDE_SECRET = re.compile(r"(?i)\b(?:password|passwd|pass)\s*=\s*[^\s\"';]|identified\s+by\s+['\"]")


def rule_kill(cmd, code):
    for match in KILL.finditer(cmd):
        rest = code[match.end(1):next_separator(code, match.end(1))]
        if re.search(r"(?:^|\s)-[a-zA-Z]*f", rest) and match.group(1) == "pkill":
            yield match.start(1), "kill-by-name", "error", ("pkill -f matches whole command lines: the SSH session "
                                                           "and shell running this script can match too and be killed")
        else:
            yield match.start(1), "kill-by-name", "warning", ("killing by name can stop other people's processes of "
                                                             "the same name; use the service manager or a PID file")


def next_separator(code, start):
    match = re.compile(r"[;&|\n]").search(code, start)
    return match.start() if match else len(code)


def rule_reboot(cmd, code):
    for match in REBOOT.finditer(cmd):
        yield match.start("what"), "reboot", "warning", ("reboots or powers off the machine: on a remote one it may not come back "
                                           "without a person at the console; leave it to a person")


def rule_curl(cmd, code):
    for match in CURL_PIPE.finditer(cmd):
        yield match.start(), "curl-pipe-sh", "error", ("runs whatever the download returns, unseen and unpinned; "
                                                       "download to a file, check it, then run it")


def rule_rm(cmd, code):
    for match in RM.finditer(cmd):
        rest = code[match.end():next_separator(code, match.end())]
        if not RM_RECURSIVE.search(" " + rest + " "):
            continue
        for target in RM_TARGET.finditer(rest):
            guarded = target.group(2) == ":?" or target.group(2) == "?"
            if not guarded:
                yield match.start(), "rm-unset-var", "error", ("rm -r on \"$VAR/...\": if VAR is empty or unset this "
                                                              "is a path from /; write ${VAR:?} to stop instead")
                break


def rule_default_target(text):
    seen = set()
    for pattern in (DEFAULT_SHAPE, ASSIGN_DEFAULT):
        for match in pattern.finditer(text):
            name, default = match.group(1), match.group(2).strip()
            if name.isdigit() or not names_a_target(name):
                continue
            if default.strip("\"'") in LOOPBACK_DEFAULTS or match.start() in seen:
                continue
            seen.add(match.start())
            yield match.start(), "default-target", "error", ("a target machine with a default: a forgotten argument "
                                                             "or variable sends this to the default one; require it "
                                                             "with ${NAME:?which machine?}")


def rule_secrets(logical, text, cmd):
    """secret-in-remote-command: passwords on a command line, above all inside an ssh command string."""
    if re.search(r"(?<![\w-])sshpass\s+(?:-\S+\s+)*-p", text):
        yield text.find("sshpass"), "sshpass -p puts the password on the command line, in `ps` for every user; " \
                                    "use keys, or sshpass -f FILE"
    for match in re.finditer(r"--(?:password|passwd|pass)=(?=\S)", text):
        yield match.start(), "--password=... is visible in `ps` and shell history; use an option file " \
                             "(--defaults-extra-file) or a prompt"
    mysql = MYSQL_LIKE.search(text)
    for match in re.finditer(r"(?:^|\s|;)-p(?=[\"'$\w])", text):
        value = text[match.end():match.end() + 40]
        names = VAR_REF.findall(value[:value.find(" ") if " " in value else len(value)])
        if (mysql and mysql.start() < match.start()) or any(PASSWORD_NAME.search(n) and n not in ("PWD", "OLDPWD")
                                                            for n in names):
            yield match.start(), "a password stuck to -p is visible in `ps` and shell history; use an option file " \
                                 "(--defaults-extra-file) or the client's own config"
    for start, end, _ in logical.strings:
        if cmd[start] != ";":   # only command strings
            continue
        before = text[:start]
        segment_text = before[max(before.rfind(c) for c in ";&|\n") + 1:]
        if not re.search(r"(?<![\w-])ssh(?![\w-])", segment_text):
            continue
        content = text[start + 1:end]
        names = [n for n in VAR_REF.findall(content) if PASSWORD_NAME.search(n) and n not in ("PWD", "OLDPWD")]
        if names or INSIDE_SECRET.search(content):
            yield start, "a password inside an ssh command string travels on the remote command line: in `ps` " \
                         "and logs there; send it on standard input or keep it in a file on the server"


def file_rules(logicals, prepared):
    """The rules that need the whole file: strict-mode, firewall-restart, restart-without-configtest,
    unbounded-wait."""
    findings = []
    lines = [(logical, code, text, cmd) for logical, (code, text, cmd) in zip(logicals, prepared)]
    # strict-mode: only for scripts that are run (a #! line); a library is sourced by one that is.
    first = lines[0][0].raw if lines else ""
    if first.startswith("#!"):
        code_lines = 0
        strict = bool(STRICT.search(first))
        for logical, code, _, _ in lines[1:]:
            if strict or code_lines >= STRICT_WITHIN:
                break
            if code.strip():
                code_lines += 1
                strict = bool(STRICT.search(code))
        if not strict:
            findings.append((1, "strict-mode", "warning", "no `set -euo pipefail` (or set -e) near the top: a step "
                                                          "that fails does not stop the ones after it"))
    # The whole file's command view in one string, so "before" and "after" a match are slices of it.
    joined, starts = "", []
    for _, _, _, cmd in lines:
        starts.append(len(joined))
        joined += cmd + "\n"
    # Which of the two the script knows the host runs: it names them somewhere in its code.
    all_code = "\n".join(code for _, code, _, _ in lines)
    mentioned = {name for name in ("docker", "fail2ban") if re.search(r"(?<![\w-])" + name, all_code)}
    for index, (logical, code, text, cmd) in enumerate(lines):
        for match in FIREWALL.finditer(cmd):
            segment = cmd[match.start("what"):next_separator(cmd, match.end())]
            if match.group("what").startswith("nft") and NFT_CHECK.search(segment):
                continue   # nft -c only checks a ruleset
            after = joined[starts[index] + match.start("what"):]
            missing = [name for name, shape in (("docker", RESTARTS_DOCKER), ("fail2ban", RESTARTS_FAIL2BAN))
                       if not shape.search(after)]
            known = [name for name in missing if name in mentioned]
            unknown = [name for name in missing if name not in mentioned]
            line = logical.line_at(match.start())
            if known:
                why = ("a firewall restart or reload ('flush ruleset') wipes the rules Docker and fail2ban added, "
                       f"and this script uses {' and '.join(known)}; no restart of {' and '.join(known)} after it")
                if unknown:
                    why += f" (nor of {unknown[0]}, if this host runs it)"
                findings.append((line, "firewall-restart", "error", why))
            elif unknown:
                findings.append((line, "firewall-restart", "note",
                                 "a firewall restart or reload ('flush ruleset') wipes the rules Docker and fail2ban "
                                 f"added; this script never names {' or '.join(unknown)}: if the host runs "
                                 f"{'them' if len(unknown) > 1 else 'it'}, restart {'them' if len(unknown) > 1 else 'it'} "
                                 "after this"))
        for match in SERVICE_RESTART.finditer(cmd):
            units = (match.group(1) or match.group(2) or match.group(3) or match.group(4) or match.group(5) or "")
            kinds = []
            for unit in units.split():
                name = unit.split(".service")[0]
                if name.startswith("-"):
                    continue
                kind = SERVICES.get(name)
                if kind and kind not in kinds:
                    kinds.append(kind)
            before = joined[:starts[index] + match.start()]
            for kind in kinds:
                line = logical.line_at(match.start())
                if kind == "mariadb":
                    findings.append((line, "restart-without-configtest", "note",
                                     "mariadb has no config test: a bad option keeps it down; check `journalctl -u "
                                     "mariadb` (or its error log) right after"))
                elif not CONFIG_TESTS[kind].search(before):
                    severity = "error" if kind == "ssh" else "warning"
                    findings.append((line, "restart-without-configtest", severity,
                                     f"no `{TEST_NAMES[kind]}` before this restart or reload: a broken config takes "
                                     "the service down" + (" and locks out SSH" if kind == "ssh" else "")))
    findings += unbounded_waits(lines) + target_helpers(lines)
    return findings


FUNCTION_START = re.compile(r"^\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\s*\)|^\s*function\s+([A-Za-z_][\w-]*)")
POSITIONAL_DEFAULT = re.compile(r"\$\{[1-9]:?[-=]([^}]*)\}")


def target_helpers(lines):
    """default-target in a helper named like target/host/server: its ${1:-host-a} is the default machine."""
    findings, current = [], None
    for logical, code, text, cmd in lines:
        start = FUNCTION_START.match(code)
        if start:
            current = start.group(1) or start.group(2)
        if current and names_a_target(current):
            for match in POSITIONAL_DEFAULT.finditer(text):
                if match.group(1).strip().strip("\"'") not in LOOPBACK_DEFAULTS:
                    findings.append((logical.line_at(match.start()), "default-target", "error",
                                     "a helper named like a target gives its first argument a default: a call "
                                     "without one goes to the default machine; require it with ${1:?which machine?}"))
        if re.match(r"^\}", code):   # a function's closing brace at the start of a line
            current = None
    return findings


def unbounded_waits(lines):
    """unbounded-wait: a while/until loop whose body sleeps and nothing counts or times it."""
    findings = []
    for index, (logical, code, text, cmd) in enumerate(lines):
        for match in LOOP.finditer(cmd):
            if READ_LOOP.search(cmd[match.start(1):]):
                continue
            depth, body, position, offset = 0, [], index, match.start(1)
            while position < len(lines):
                piece = lines[position][3][offset:]
                events = sorted([(m.start(), 1) for m in LOOP_OPEN.finditer(piece)]
                                + [(m.start(), -1) for m in LOOP_CLOSE.finditer(piece)])
                cut = None
                for at, step in events:
                    depth += step
                    if depth == 0:
                        cut = at
                        break
                body.append(piece if cut is None else piece[:cut])
                if cut is not None:
                    break
                position, offset = position + 1, 0
            whole = "\n".join(body)
            if SLEEP.search(whole) and not BOUNDED.search(whole):
                findings.append((logical.line_at(match.start(1)), "unbounded-wait", "warning",
                                 "a loop that sleeps with no counter or time limit waits forever when the thing it "
                                 "waits for never comes; count the tries or use timeout"))
    return findings


def line_findings(logical, code, text, cmd):
    found = []
    for offset, rule, severity, why in (list(rule_kill(cmd, code)) + list(rule_reboot(cmd, code))
                                        + list(rule_curl(cmd, code)) + list(rule_rm(cmd, code))
                                        + list(rule_default_target(text))):
        found.append((logical.line_at(offset), rule, severity, why))
    for offset, why in rule_secrets(logical, text, cmd):
        found.append((logical.line_at(offset), "secret-in-remote-command", "error", why))
    for match in VERSIONS.finditer(text):
        found.append((logical.line_at(match.start()), "hardcoded-version", "note",
                      "a fixed version breaks on the next release of the system; read it from the system "
                      "(the installed package or binary) instead"))
    return found


def allowances(raw_lines):
    """{line number: {rule: has a reason}} from `# lint: allow RULE reason` comments."""
    allowed = {}
    for number, line in enumerate(raw_lines, start=1):
        match = ALLOW.search(line)
        if match:
            for rule in re.split(r"\s*,\s*", match.group(1)):
                allowed.setdefault(number, {})[rule] = bool(match.group(2))
    return allowed


def lint_text(text):
    """Every finding in one script's text, as (line, rule, severity, why), sorted and without repeats."""
    logicals = split_logical(text)
    prepared = [views(logical) for logical in logicals]
    found = []
    for logical, (code, view_text, cmd) in zip(logicals, prepared):
        found += line_findings(logical, code, view_text, cmd)
    found += file_rules(logicals, prepared)
    allowed = allowances(text.split("\n"))
    kept, seen = [], set()
    for line, rule, severity, why in sorted(found, key=lambda f: (f[0], f[1])):
        if (line, rule) in seen:
            continue
        seen.add((line, rule))
        lines_to_check = range(1, ALLOW_HEADER_LINES + 1) if rule == "strict-mode" else [line]
        reasons = [allowed[n][rule] for n in lines_to_check if rule in allowed.get(n, {})]
        if any(reasons):
            continue
        if reasons:
            why += " (the allow comment here gives no reason, so it does not count)"
        kept.append((line, rule, severity, why))
    return kept


def chosen_files(args):
    if bool(args.paths) == bool(args.git_files):
        raise common.ToolError("give files or folders, or --git-files (one of the two)")
    if args.git_files:
        return [name for name in common.run(["git", "ls-files", "-z"]).split("\0") if name and is_shell_script(name)]
    files = []
    for path in args.paths:
        if os.path.isdir(path):
            files += [name for name in textlines.files_under(path) if is_shell_script(name)]
        else:
            files.append(path)
    return files


def read_script(path):
    try:
        if textlines.is_binary(path):
            return None
        with open(path, encoding="utf-8", errors="replace", newline="\n") as handle:
            return handle.read()
    except OSError as error:   # a file that can't be read must stop the lint: "nothing found" would be a lie
        raise common.ToolError(f"{path} could not be read ({error.strerror})")


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("paths", nargs="*", help="shell scripts, or folders holding them")
    parser.add_argument("--git-files", action="store_true", help="every shell script git tracks in the current folder")
    common.add_format_option(parser)
    args = parser.parse_args()
    texts = [(path, read_script(path)) for path in chosen_files(args)]   # read all first: a bad file stops it all
    findings = notes = lines = 0
    scanned = 0
    for path, text in texts:
        if text is None:
            continue
        scanned += 1
        lines += text.count("\n") + (0 if text.endswith("\n") or not text else 1)
        for line, rule, severity, why in lint_text(text):
            if severity == "note":
                notes += 1
            else:
                findings += 1
            record = {"path": path.replace(os.sep, "/"), "line": line, "rule": rule, "severity": severity, "why": why}
            if args.format == "text":
                print(f"{common.shown(record['path'])}:{line}: {severity} {rule}: {why}")
            else:
                common.write_record(record)
    # Always one summary line on standard error, as the scanners do; standard output stays the findings.
    head = f"{findings} finding(s)" if findings else "nothing found"
    if notes:
        head += f", {notes} note(s)"
    print(f"{head} ({scanned} file(s), {lines} line(s) scanned)", file=sys.stderr)
    return common.NO if findings else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
