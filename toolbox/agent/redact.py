"""redact: hide secrets before any text reaches the model, and keep the tools away from secret files.

Everything the model reads goes to its provider, and a free model's provider may log it. So the
runner, not the model, removes what looks like a secret first: every tool result and tool error
(safety.fence, safety.error_text), the task, the role's brief with its slots, the --system-file,
every map chunk, and a swarm's task, briefs, review items and coordinator messages pass through
Redactor.clean. Each match becomes "[redacted: KIND]". The run
counts the matches by kind and prints only the counts, never a value.

What it looks for, in this order:
- private key blocks, whole: BEGIN to END, a BEGIN with no END (to the end of the text), or the
  tail of a block whose BEGIN was cut off (an END and the key lines above it);
- OPS_SHAPES: what ops notes, shell histories, config files and transcripts hold in the clear:
  `Authorization: Bearer ...` and a bearer token in prose, a password in a URL, a token in a URL's
  query, `--password=...`, `sshpass -p ...`, `mysql -p<value>`, `curl -u user:...`,
  `redis-cli -a ...` and `requirepass ...`, `htpasswd -b ...`, openssl's `pass:...`, PHP's
  `define('DB_PASSWORD', ...)` and WordPress's keys and salts, a `password: value`,
  `DB_PASSWORD=value`, `$db_password = '...'`, `'dbpassword' => '...'` or `{"password":"..."}`
  anywhere in a line, "the password is <word with a digit>", and the user name in a home-folder
  path. Only the value is replaced, so the model still sees which setting it was.
  toolbox/components/transcript-extract.py holds a copy (a component can't import this folder);
  a test keeps the two equal;
- SECRET_SHAPES: a copy of toolbox/components/scan-for-secrets.py's shapes (this folder must stay
  copyable without the toolbox's lib/; a test keeps the copy equal). The whole match is replaced;
- the words of --redact-words FILE (names, hosts, clients), matched without regard to case.

It errs on the side of hiding: a code line like `token = token` or `f(password=pw)` loses its value
too. A type annotation (`password: string;`) keeps it. There is no switch to turn it off. A secret
a run truly needs does not belong with a model that logs prompts.

SecretPaths: the files the tools act as if they did not exist (.env files but not their .example
and .sample templates, ~/.ssh and ~/.aws style folders, *.pem, *.key, SSH key files id_rsa*,
id_ed25519*, id_ecdsa*, id_dsa*; more with --secret-path GLOB). They mirror the kit guard's default
secret paths, read from the workspace's root since the tools never leave it.

Standard library only, and nothing from the rest of the agent: any part may import it.
"""
import fnmatch
import re
import threading

MARK = "[redacted"  # every replacement starts with it; edit_file and write_file refuse text that holds it

# A copy of toolbox/components/scan-for-secrets.py's SECRET_SHAPES, kept equal by a test
# (test_agent_redact.py). Change both or neither.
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

# --- The start of the copy: toolbox/components/transcript-extract.py holds a copy of everything
# from here to "The end of the copy" (a component can't import this folder), kept equal by a test
# (test_transcript_extract.py). Change both or neither.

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

# The kit guard's default secret paths (kit/hooks/guard.py), read from the workspace's root since
# the tools never leave it, plus key files: SSH's by their names (id_rsa, id_ed25519.pub...), not
# every id_* (src/id_utils.py and id_generator/ are ordinary code).
DEFAULT_SECRET_PATHS = (".env", ".env.*", "**/.env", "**/.env.*", ".ssh/**", ".aws/**", ".config/gh/hosts.yml",
                        ".netrc", ".git-credentials", "*.pem", "*.key", "id_rsa*", "id_ed25519*", "id_ecdsa*",
                        "id_dsa*")
# Names a default glob matches that are not secret: a template of the .env file holds no value, and
# an agent needs it to know which settings exist.
NOT_SECRET = {".env.*": ("*.example", "*.sample")}


def load_words(path):
    """The --redact-words file: one word or phrase per line; blank lines and # lines ignored.
    A file that cannot be read raises OSError: a run must not start believing it is covered."""
    with open(path, encoding="utf-8") as handle:
        return [line.strip() for line in handle if line.strip() and not line.strip().startswith("#")]


class Redactor:
    """Replaces secrets in text and counts them by kind. Safe to share between threads."""

    def __init__(self, words=()):
        self.words = list(words)
        # Longest first, so a phrase wins over a word inside it.
        self.word_shape = (re.compile("|".join(re.escape(word) for word in sorted(self.words, key=len, reverse=True)),
                                      re.I) if self.words else None)
        self.counts, self.lock = {}, threading.Lock()

    def fresh(self):
        """A redactor with the same words and its own counts (one per map chunk)."""
        return Redactor(self.words)

    def count(self, kind, number):
        if number:
            with self.lock:
                self.counts[kind] = self.counts.get(kind, 0) + number

    def clean(self, text):
        """`text` with every secret replaced by "[redacted: KIND]"."""
        if not text:
            return text
        mark = "[redacted: private key block]"
        text, number = PEM_BLOCK.subn(mark, text)
        self.count("private key block", number)
        text, number = PEM_TAIL.subn(mark, text)
        self.count("private key block", number)
        for kind, shape in OPS_SHAPES:
            text, number = shape.subn(lambda match, kind=kind: value_replaced(match, kind), text)
            self.count(kind, number)
        for kind, shape in SECRET_SHAPES:
            text, number = shape.subn(f"[redacted: {kind}]", text)
            self.count(kind, number)
        if self.word_shape:
            text, number = self.word_shape.subn("[redacted: private word]", text)
            self.count("private word", number)
        return text


def value_replaced(match, kind):
    """The match with only its `value` group replaced: the setting's name stays readable."""
    whole, start = match.group(0), match.start()
    return whole[:match.start("value") - start] + f"[redacted: {kind}]" + whole[match.end("value") - start:]


def summary(counts):
    """'3 (2 password line, 1 private key block)', or '' when nothing was redacted. Never a value."""
    if not counts:
        return ""
    return f"{sum(counts.values())} (" + ", ".join(f"{number} {kind}" for kind, number in sorted(counts.items())) + ")"


class SecretPaths:
    """Globs of files the tools never show. A glob without '/' matches any part of a path (a file
    or folder of that name, anywhere); one with '/' matches the path's end; '**/' at the start
    matches at any depth, and 'name/**' also hides the folder itself. A default .env.* glob leaves
    out NOT_SECRET's templates (.env.example, .env.sample)."""

    def __init__(self, extra=()):
        self.patterns = list(DEFAULT_SECRET_PATHS) + [pattern for pattern in extra if pattern not in DEFAULT_SECRET_PATHS]

    def match(self, relative):
        """The first glob that a workspace-relative path (with /) matches, or None."""
        parts = [part for part in relative.split("/") if part not in ("", ".")]
        for pattern in self.patterns:
            glob = pattern[3:] if pattern.startswith("**/") else pattern
            if "/" not in glob:
                exempt = NOT_SECRET.get(glob, ()) if pattern in DEFAULT_SECRET_PATHS else ()
                if any(fnmatch.fnmatch(part, glob) and not any(fnmatch.fnmatch(part, name) for name in exempt)
                       for part in parts):
                    return pattern
                continue
            for start in range(len(parts)):
                tail = "/".join(parts[start:])
                if fnmatch.fnmatch(tail, glob) or (glob.endswith("/**") and tail == glob[:-3]):
                    return pattern
        return None
