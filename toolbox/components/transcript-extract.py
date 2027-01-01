#!/usr/bin/env python3
"""transcript-extract: a session transcript as short, redacted records. Redaction can't be turned off.

What it does
  Reads Claude Code session files (JSON Lines: "type" user / assistant / system ..., "message" with
  "content" as text or a list of blocks: text, tool_use, tool_result) and mini-agent --transcript
  files ({"step", "role", "content", "tool_calls", ...}), and prints one of three things:
    --condense   the conversation: {"ts", "who", "kind", "text"}, kind user, assistant, tool or error.
                 A tool call is its name and description only ("Bash: Run the tests"); tool output
                 is left out, except errors. Each text is cut to --max-chars (default 2000).
    --handbacks  each subagent's final report: {"ts", "agent", "source", "text"}, from a call to a
                 tool whose name holds "andback" (SubagentHandback), else the last text of that
                 subagent's side chain (or of a mini-agent run). Not cut unless --max-chars is given.
    --errors     each tool result marked as an error: {"ts", "who", "tool", "text"}.
  "who" is user, claude, task (a prompt sent to a subagent), subagent, or agent (a mini-agent).
  Meta lines (isMeta) and compaction summaries (isCompactSummary) are skipped; they repeat what is
  already there. Lines that are not JSON objects are counted, not fatal.

  Redaction, always, before anything is cut: whole private key blocks (also one cut in two), the
  mini-agent's ops shapes (a copy of toolbox/agent/redact.py's, kept equal by a test): a bearer
  token, a password in a URL or a token in its query, --password=..., sshpass -p, mysql -p<value>,
  curl -u user:..., redis-cli -a and requirepass, htpasswd -b, openssl's pass:..., PHP's
  define('DB_PASSWORD', ...) and WordPress's keys and salts, password / pass / NAME_PASSWORD / token
  / secret assignments anywhere in a line (`:`, `=`, `=>`), "the password is <word with a digit>",
  the user name in a home-folder path (for all of these the name stays, the value goes); then every
  secret shape scan-for-secrets knows, and the words of --words FILE. Each becomes
  "[redacted: KIND]". Bash command text (a Bash call's "command", a "!" command's input) is dropped
  unless --commands, and then redacted like the rest.

Why
  Long sessions get mined for lessons, and subagents' reports had to be pulled out of the raw file
  by hand, with one-off scripts each time. The raw file holds whatever passed through the session:
  passwords typed into commands, keys printed by a tool. This reads it the same way every time and
  never lets a known shape through.

Usage
  transcript-extract.py SESSION.jsonl --condense --format text
  transcript-extract.py SESSION.jsonl SESSION/subagents/*.jsonl --handbacks
  transcript-extract.py run.jsonl --errors --words ~/private-words.txt
  transcript-extract.py - --condense < SESSION.jsonl

  --format text prints the classic layout: "[ts] USER: ...", "CLAUDE: ...", "  > Tool: description",
  "TOOL-ERROR: ...".

Reads: the transcript files you name (or standard input), and --words. Changes nothing.
Calls: nothing. No network. Never reads environment variables.
Exit codes: 0 done, 2 bad command line, 4 bad input (a file or the words file can't be read, or a
file holds no JSON object at all).
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402

# A copy of scan-for-secrets' SECRET_SHAPES (its file name has a hyphen, and no component imports
# another one). test_transcript_extract checks that this copy still equals the scanner's.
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
    # A scheme, "://", a user name, ":", a password, then "@" and the host. Neither part holds "/".
    ("password in a URL", re.compile(r"\b[a-z][a-z0-9+.-]{0,31}://[^/\s:@]+:[^/\s@]{3,}@")),
    # password = "longer than eight characters", in most languages and config formats.
    ("secret assigned in code", re.compile(
        r"(?i)\b(password|passwd|secret|token|api[_-]?key)\b[\"']?\s*[:=]\s*[\"'][^\"'\s]{8,}[\"']")),
]

# --- The start of the copy: a copy of toolbox/agent/redact.py's ops shapes, from its own "The start
# of the copy" to "The end of the copy" (a component can't import the agent's folder, and the agent's
# folder must stay copyable without lib/). test_transcript_extract checks that the shapes still equal
# the agent's. Change both or neither.

# Private key blocks. Read through read_file, each line carries an "N|" prefix, and a block can be
# cut by paging: so a BEGIN runs to its END or to the end of the text, and an END whose BEGIN is
# not in the text takes the key lines above it.
PEM_BLOCK = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----.*?"
                       r"(?:-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----|\Z)", re.S)
PEM_TAIL = re.compile(r"(?:^(?:\d+\|)?[A-Za-z0-9+/=]{16,}[ \t]*\r?\n)*"
                      r"^(?:\d+\|)?-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----", re.M)

# The ops shapes replace only their `value` group. A value that only says where the secret comes
# from is left alone: $VAR and ${VAR}, a call or an index (os.environ[...]), None/null/true/false,
# a <placeholder> or {{ template }}, a type name (`password: string;` is a type annotation),
# another option, or an earlier redaction.
NOT_A_VALUE = (r"(?!\[redacted|\$|%\(|<|\{\{|--|(?:None|null|nil|true|false|True|False|str|int|bool|bytes|"
               r"Optional|SecretStr|string|String|number|Number|boolean|Boolean|any|unknown|undefined)(?![\w-])"
               r"|[\w.]+[ \t]*[(\[])")
VALUE = NOT_A_VALUE + r"(?P<value>\"[^\"\n]*\"|'[^'\n]*'|[^\s\"']\S*)"
# A setting's name: one that ends in a key word. The short PASS and PWD only alone or after "_", "."
# or "-" (DB_PASS, not BYPASS); the long ones also as the end of a compound (dbpassword, PGPASSWORD).
# Never a longer name such as password_hash or max_tokens.
SETTING = (r"(?:\w[\w.-]*[_.-])?(?:pass|pwd)"
           r"|(?:\w[\w.-]*)?(?:password|passwd|passphrase|secret|token|api[_-]?key|access[_-]?key)")
# How a value is given: `:`, `=`, PHP's `=>`, `:=` and `?=`; never `==`.
ASSIGN = r"[ \t]*(?::=|\?=|=>|[:=](?![=>]))[ \t]*"
# A shell command's end: a pipe or other separator, a comment, a redirect, or the line's end.
COMMAND_END = r"(?=[ \t]*(?:$|[|;&)#])|[ \t]+\d*>)"
FLAG = r"[ \t]+-[A-Za-z]+(?:[ \t]+\d+)?"
# Names that stand for "any user" in a home-folder path (from scan-for-secrets' list), and values
# that are a variable or a pattern: a path with one of them names nobody.
ANY_USER = (r"(?!(?:name|you|user|username|me|public|default|runner|someone|somebody|example|test|tester|demo|"
            r"shared)(?![^\\/\s\"'`])|[$%<{*.\[~])")
OPS_SHAPES = [
    ("authorization header", re.compile(r"\bAuthorization[\"']?[ \t]*[:=][ \t]*[\"']?(?:Bearer|Basic|Token|Bot|Digest)"
                                        r"[ \t]+(?P<value>[^\s\"']+)", re.I)),
    # "Bearer <token>" anywhere else, in prose or a header the shape above missed: a token has a
    # digit or is 20 characters long, so "bearer authentication" stays.
    ("bearer token", re.compile(r"\bBearer[ \t]+(?P<value>(?=[A-Za-z._~+/=-]*\d|[A-Za-z0-9._~+/=-]{20})"
                                r"[A-Za-z0-9._~+/=-]{8,})", re.I)),
    # A user name (maybe empty, as in redis://:pass@host) and password before a URL's host, the
    # password of any length (the scanner's shape wants three characters or more). A scheme is
    # short: an unbounded one made a long run like "a.a.a..." take minutes.
    ("URL credentials", re.compile(r"\b[a-z][a-z0-9+.-]{0,31}://[^/\s:@]*:(?P<value>[^/\s@]+)@", re.I)),
    ("secret in a URL query", re.compile(r"[?&][\w.-]*(?:token|key|secret|password|passwd|sig|signature)="
                                         r"(?P<value>[^&\s#\"']+)", re.I)),
    # --password=value, --db-pass value, --token value (not --password-file, not --password-stdin).
    ("password option", re.compile(r"(?<![\w-])--(?:[\w-]*-)?(?:password|passwd|pass|token|secret|api-key)"
                                   r"(?:=|[ \t]+)" + VALUE, re.I)),
    # sshpass -p value, sshpass -pvalue, after any other short options.
    ("sshpass password", re.compile(r"\bsshpass\b(?:[ \t]+-[a-oq-zA-Z]\S*)*[ \t]+-p[ \t]*" + VALUE)),
    # mysql, mysqldump, mariadb and the like take the password glued to -p (`-p value` asks for it).
    ("mysql password", re.compile(r"\b(?:mysql\w*|mariadb[\w-]*)\b[^\n|;&]*?[ \t]-p(?![\"']?[$<])"
                                  r"(?P<value>\"[^\"\n]*\"|'[^'\n]*'|[^\s\"'-]\S*)")),
    ("curl user password", re.compile(r"\bcurl\b[^\n|;&]*?[ \t](?:-u|--user)[ \t]+[\"']?[^:\s\"']+:"
                                      r"(?P<value>[^\s\"']+)")),
    # redis-cli -a value; requirepass and masterauth as a redis.conf line or after CONFIG SET, the
    # value the last word (so "requirepass in redis.conf, then..." in prose stays).
    ("redis password", re.compile(r"\bredis-cli\b[^\n|;&]*?[ \t]-a[ \t]+" + VALUE)),
    ("redis password", re.compile(r"(?:^(?:\d+\||[^\s:]+:\d+: )?[ \t]*|\bconfig[ \t]+set[ \t]+)(?:requirepass|masterauth)"
                                  r"[ \t]+" + VALUE + COMMAND_END, re.I | re.M)),
    # htpasswd -b [other options] FILE USER value (with -n: USER value): the password is the last word.
    ("htpasswd password", re.compile(r"\bhtpasswd(?:" + FLAG + r")*?[ \t]+-[A-Za-z]*b[A-Za-z]*(?:[ \t]+\d+)?(?:"
                                     + FLAG + r")*[ \t]+(?:[^\s|;&<>]+[ \t]+)?[^\s|;&<>]+[ \t]+" + NOT_A_VALUE
                                     + r"(?P<value>\"[^\"\n]*\"|'[^'\n]*'|[^\s\"'|;&<>]+)" + COMMAND_END, re.M)),
    # openssl's -passin pass:value, -passout pass:value, -pass pass:value (env: and file: say where).
    ("openssl password", re.compile(r"(?:(?<![\w-])-pass(?:in|out|word)?[ \t]+|\bopenssl\b[^\n|;&]*?[ \t])"
                                    r"[\"']?pass:" + NOT_A_VALUE + r"(?P<value>[^\s\"']+)")),
    # PHP's define('DB_PASSWORD', 'value'), and WordPress's keys and salts (AUTH_KEY, NONCE_SALT...).
    ("defined secret", re.compile(r"\b(?i:define)[ \t]*\([ \t]*[\"'](?:[A-Z0-9_]*_)?"
                                  r"(?:PASSWORD|PASSWD|PASS|PWD|SECRET|TOKEN|API_?KEY|KEY|SALT)[\"'][ \t]*,[ \t]*"
                                  + VALUE)),
    # password: value, pass = value, "db_password": "value", DB_PASSWORD=value, $db_password = 'value',
    # 'dbpassword' => 'value', {"password":"value"}: anywhere in a line.
    ("password assignment", re.compile(r"(?<![\w.-])[\"']?(?:" + SETTING + r")[\"']?" + ASSIGN + VALUE, re.I)),
    # "the password is value" in prose, narrowly: the value is quoted, or one word of four or more
    # characters with a digit in it, so "the password is stored in the vault" stays.
    ("password in prose", re.compile(r"\b(?:password|passwd|passphrase)[ \t]+(?:is|was)(?:[ \t]+(?:now|still|set[ \t]+to))?"
                                     r":?[ \t]+" + NOT_A_VALUE + r"(?P<value>\"[^\"\n]+\"|'[^'\n]+'|`[^`\n]+`"
                                     r"|(?=[^\s\"'`]*\d)[^\s\"'`]{4,}?(?=[.,;:)]*(?:\s|\Z)))", re.I)),
    # The user name in a home-folder path names a person: /home/NAME or /Users/NAME or C:\Users\NAME
    ("user folder", re.compile(r"(?:(?:^|(?<=[\s\"'`(=:|,\[]))/(?:home|Users)/|\b[a-z]:[\\/]+users[\\/]+)(?![\\/])"
                               + ANY_USER + r"(?P<value>[^\\/\s\"'`]+)", re.I | re.M)),
]
# --- The end of the copy.

BASH_INPUT = re.compile(r"(<bash-input>)(.*?)(</bash-input>)", re.DOTALL)
HANDBACK = re.compile(r"andback", re.IGNORECASE)
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class Redactor:
    """Replaces every secret shape with "[redacted: KIND]" and counts what it replaced, per kind.
    The same order as the agent's redact.py: key blocks, the ops shapes (only their value goes),
    the scanner's shapes (the whole match goes), then the private words."""

    def __init__(self, private_words=()):
        self.words = [re.compile(re.escape(word), re.IGNORECASE) for word in private_words]
        self.counts = {}

    def _sub(self, kind, pattern, text, replace):
        def counted(match):
            self.counts[kind] = self.counts.get(kind, 0) + 1
            return replace(match)
        return pattern.sub(counted, text)

    def __call__(self, text):
        if not text:
            return text
        mark = "[redacted: private key block]"
        for pattern in (PEM_BLOCK, PEM_TAIL):
            text = self._sub("private key block", pattern, text, lambda match: mark)
        for kind, pattern in OPS_SHAPES:
            text = self._sub(kind, pattern, text, lambda match, kind=kind: value_replaced(match, kind))
        for kind, pattern in SECRET_SHAPES + [("private word", word) for word in self.words]:
            text = self._sub(kind, pattern, text, lambda match, kind=kind: f"[redacted: {kind}]")
        return text


def value_replaced(match, kind):
    """The match with only its `value` group replaced: the setting's name stays readable."""
    whole, start = match.group(0), match.start()
    return whole[:match.start("value") - start] + f"[redacted: {kind}]" + whole[match.end("value") - start:]


def load_private_words(path):
    """The private words file: one word or phrase per line; blank and # lines skipped."""
    try:
        with open(path, encoding="utf-8") as handle:
            return [line.strip() for line in handle if line.strip() and not line.strip().startswith("#")]
    except OSError as error:   # a missing list must stop it: a "redacted" output would be a lie
        raise common.ToolError(f"the private words file {path} could not be read ({error.strerror})")


def block_text(content):
    """The text of a tool result's content: a string, or a list of text blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(block.get("text", "")) for block in content
                         if isinstance(block, dict) and block.get("type") == "text")
    return ""


def claude_events(entry):
    """Events of one Claude Code line: (kind, fields). kind: user, assistant, tool, result, error."""
    if entry.get("type") not in ("user", "assistant") or entry.get("isMeta") or entry.get("isCompactSummary"):
        return []
    side = bool(entry.get("isSidechain"))
    base = {"ts": entry.get("timestamp"), "agent": entry.get("agentId") or ("sidechain" if side else "main"),
            "side": side}
    content = (entry.get("message") or {}).get("content")
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content if isinstance(content, list) else []
    events = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "text" and str(block.get("text", "")).strip():
            if entry["type"] == "user":
                events.append(dict(base, kind="user", who="task" if side else "user", text=str(block["text"])))
            else:
                events.append(dict(base, kind="assistant", who="subagent" if side else "claude", text=str(block["text"])))
        elif kind == "tool_use":
            events.append(dict(base, kind="tool", who="subagent" if side else "claude", tool=str(block.get("name") or "?"),
                               tool_id=block.get("id"), input=block.get("input") if isinstance(block.get("input"), dict) else {}))
        elif kind == "tool_result":
            events.append(dict(base, kind="error" if block.get("is_error") else "result",
                               who="subagent" if side else "claude", tool_id=block.get("tool_use_id"),
                               text=block_text(block.get("content"))))
    return events


def agent_events(entry):
    """Events of one mini-agent transcript line (see toolbox/agent/transcript.py)."""
    role, ts = entry.get("role"), f"step {entry.get('step')}"
    base = {"ts": ts, "agent": "mini-agent", "side": False, "mini": True}
    content = entry.get("content") if isinstance(entry.get("content"), str) else ""
    events = []
    if role == "user" and content.strip():
        events.append(dict(base, kind="user", who="user", text=content))
    elif role == "assistant":
        if content.strip():
            events.append(dict(base, kind="assistant", who="agent", text=content))
        for call in entry.get("tool_calls") or []:
            function = (call or {}).get("function") or {}
            try:
                arguments = json.loads(function.get("arguments") or "{}")
            except ValueError:
                arguments = {}
            events.append(dict(base, kind="tool", who="agent", tool=str(function.get("name") or "?"),
                               tool_id=call.get("id"), input=arguments if isinstance(arguments, dict) else {}))
    elif role == "tool":
        # The agent writes a refused or failed call's result as "error: ..." (agent/safety.py).
        events.append(dict(base, kind="error" if content.startswith("error:") else "result", who="agent",
                           tool=entry.get("tool"), tool_id=entry.get("tool_call_id"), text=content))
    return events


def read_events(paths, tally):
    """Every event of every file, in order. Counts lines and malformed lines in `tally`."""
    events = []
    for path in paths:
        try:
            if path == "-":
                lines = sys.stdin.read().split("\n")
            else:
                with open(path, encoding="utf-8", errors="replace", newline="\n") as handle:
                    lines = handle.read().split("\n")
        except OSError as error:
            raise common.ToolError(f"{path} could not be read ({error.strerror})")
        objects = read = 0
        for line in lines:
            if not line.strip():
                continue
            read += 1
            tally["lines"] += 1
            try:
                entry = json.loads(line)
            except ValueError:
                entry = None
            if not isinstance(entry, dict):
                tally["malformed"] += 1
                continue
            objects += 1
            if "role" in entry and "step" in entry:
                events += agent_events(entry)
            else:
                events += claude_events(entry)
        if read and not objects:
            raise common.ToolError(f"{path} holds no JSON object: is it a transcript?")
        tally["files"] += 1
    return events


def cut(text, limit):
    if limit and len(text) > limit:
        return text[:limit] + f" [... {len(text) - limit} more characters]"
    return text


def tool_line(event, redact, with_commands):
    """A tool call as its name and description; with --commands, a Bash call's (or a mini-agent run's)
    command too. Other inputs (paths, file contents, edits) never show."""
    description = event["input"].get("description")
    text = event["tool"] + (f": {description}" if isinstance(description, str) and description.strip() else "")
    if with_commands:
        command = event["input"].get("command")   # Bash: a string; the mini-agent's run: a list
        if isinstance(command, list):
            command = " ".join(str(part) for part in command)
        if isinstance(command, str) and command.strip():
            text += f" $ {command}"
    return redact(text)


def drop_commands(text, with_commands):
    """A "!" command typed in a session arrives as <bash-input>...</bash-input>: dropped unless --commands."""
    return text if with_commands else BASH_INPUT.sub(r"\1[command dropped]\3", text)


def condense(events, redact, limit, with_commands):
    for event in events:
        if event["kind"] in ("user", "assistant"):
            text = redact(drop_commands(event["text"], with_commands))
        elif event["kind"] == "tool":
            text = tool_line(event, redact, with_commands)
        elif event["kind"] == "error":
            text = redact(event["text"])
        else:
            continue
        yield {"ts": event["ts"], "who": event["who"], "kind": event["kind"], "text": cut(text, limit)}


def handbacks(events, redact, limit):
    """Handback tool calls; for an agent without one, the last text of its side chain or run."""
    found, last_text, order = [], {}, []
    handed_back = set()
    for event in events:
        if event["kind"] == "tool" and HANDBACK.search(event["tool"]):
            message = event["input"].get("message")
            if not isinstance(message, str):
                message = "\n".join(str(v) for v in event["input"].values() if isinstance(v, str))
            found.append({"ts": event["ts"], "agent": event["agent"], "source": "handback-tool",
                          "text": cut(redact(message), limit)})
            handed_back.add(event["agent"])
        elif event["kind"] == "assistant" and (event["side"] or event.get("mini")):
            if event["agent"] not in last_text:
                order.append(event["agent"])
            last_text[event["agent"]] = event
    for agent in order:
        if agent in handed_back:
            continue
        event = last_text[agent]
        source = "last-agent-text" if event.get("mini") else "last-sidechain-text"
        found.append({"ts": event["ts"], "agent": agent, "source": source, "text": cut(redact(event["text"]), limit)})
    return found


def errors(events, redact, limit):
    names = {event["tool_id"]: event["tool"] for event in events if event["kind"] == "tool" and event.get("tool_id")}
    for event in events:
        if event["kind"] == "error":
            tool = event.get("tool") or names.get(event.get("tool_id")) or "?"
            yield {"ts": event["ts"], "who": event["who"], "tool": tool, "text": cut(redact(event["text"]), limit)}


def printable(text, indent="  "):
    """Text for a terminal: control characters as escapes, each line through common.shown, and
    continuation lines indented so none of them can pass for a line of the layout."""
    lines = [common.shown(CONTROL.sub(lambda m: ascii(m.group(0))[1:-1], line)) for line in text.split("\n")]
    return ("\n" + indent).join(lines)


def short_ts(ts):
    return str(ts or "")[:19].replace("T", " ")


LABELS = {"user": "USER", "task": "TASK", "claude": "CLAUDE", "subagent": "SUBAGENT", "agent": "AGENT"}


def text_of(mode, record):
    if mode == "condense":
        if record["kind"] == "tool":
            return f"  > {printable(record['text'], '    ')}"
        if record["kind"] == "error":
            return f"TOOL-ERROR: {printable(record['text'])}"
        label = LABELS.get(record["who"], record["who"].upper())
        if record["kind"] == "user":
            return f"[{short_ts(record['ts'])}] {label}: {printable(record['text'])}"
        return f"{label}: {printable(record['text'])}"
    if mode == "handbacks":
        return f"== {record['agent']} ({record['source']}) [{short_ts(record['ts'])}]\n{printable(record['text'], '')}\n"
    return f"[{short_ts(record['ts'])}] TOOL-ERROR ({record['tool']}): {printable(record['text'])}"


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("paths", nargs="+", metavar="FILE", help="transcript files (JSON Lines); - for standard input")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--condense", action="store_true", help="the conversation, short")
    modes.add_argument("--handbacks", action="store_true", help="each subagent's final report")
    modes.add_argument("--errors", action="store_true", help="tool results marked as errors")
    parser.add_argument("--max-chars", type=int, metavar="N",
                        help="cut each text to N characters (default 2000; --handbacks: no cut); 0: no cut")
    parser.add_argument("--commands", action="store_true", help="keep Bash command text (redacted)")
    parser.add_argument("--words", metavar="FILE", help="your private words list: each is masked")
    common.add_format_option(parser)
    args = parser.parse_args()
    if args.max_chars is not None and args.max_chars < 0:
        parser.error("--max-chars must be 0 or more")
    redact = Redactor(load_private_words(args.words) if args.words else ())
    tally = {"files": 0, "lines": 0, "malformed": 0}
    events = read_events(args.paths, tally)
    mode = "condense" if args.condense else "handbacks" if args.handbacks else "errors"
    limit = args.max_chars if args.max_chars is not None else (0 if mode == "handbacks" else 2000)
    if mode == "condense":
        records = list(condense(events, redact, limit, args.commands))
    elif mode == "handbacks":
        records = handbacks(events, redact, limit)
    else:
        records = list(errors(events, redact, limit))
    for record in records:
        if args.format == "text":
            print(text_of(mode, record))
        else:
            common.write_record(record)
    # One summary line on standard error: how much was read, and what was redacted (kinds, never values).
    redacted = sum(redact.counts.values())
    kinds = ", ".join(f"{kind} {count}" for kind, count in sorted(redact.counts.items()))
    print(f"{len(records)} record(s) ({tally['files']} file(s), {tally['lines']} line(s) read, "
          f"{tally['malformed']} malformed skipped, {redacted} redaction(s){': ' + kinds if kinds else ''})",
          file=sys.stderr)
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
