<sub>[Toolbox](../README.md) › Agents and briefs</sub>

# transcript-extract

**A session transcript as short, redacted records: the conversation, each subagent's final report,
or the tool errors. Redaction is always on and can't be turned off.**

## Why it exists

Transcripts of long sessions were mined for lessons with ad hoc scripts, a new one each time. The
raw files hold whatever passed through the session: a password typed into a command, a key a tool
printed, a token in an error message. And the reports subagents handed back had to be pulled out of
the raw file by hand. This reads both kinds of transcript the same way every time, drops command
text unless asked, and never lets a secret shape the toolbox knows through, also when the text is
cut short.

## Usage

```text
python toolbox/components/transcript-extract.py FILE [FILE ...] --condense|--handbacks|--errors
       [--max-chars N] [--commands] [--words FILE] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `FILE ...` | Claude Code session files (`~/.claude/projects/<project>/<session>.jsonl`, and the subagents' files beside it), mini-agent `--transcript` files, or `-` for standard input. Both kinds can be mixed. |
| `--condense` | The conversation: `{"ts", "who", "kind", "text"}`, `kind` one of `user`, `assistant`, `tool`, `error`. A tool call is its name and description only (`Bash: Run the tests`); tool output is left out, except errors. |
| `--handbacks` | Each subagent's final report: `{"ts", "agent", "source", "text"}`. `source` is `handback-tool` (the input of a call to a tool whose name holds "andback", such as SubagentHandback), `last-sidechain-text` (the last text of a subagent's side chain, when it called no such tool) or `last-agent-text` (a mini-agent run's last answer). |
| `--errors` | Each tool result marked as an error: `{"ts", "who", "tool", "text"}`, the tool named from its call. |
| `--max-chars N` | Cut each text to N characters, after redaction. Default 2000; with `--handbacks`, no cut. `0`: no cut. |
| `--commands` | Keep Bash command text (a Bash call's `command`, a mini-agent `run` call's command, a `!` command typed in the session), redacted like everything else. Without it, command text is dropped. |
| `--words FILE` | Your private words list (names, hosts, clients), one per line, matched without regard to case; each becomes `[redacted: private word]`. Keep it outside the repository. |
| `--format` | `jsonl` (default), or `text`: the classic layout, `[ts] USER: ...`, `CLAUDE: ...`, `  > Tool: description`, `TOOL-ERROR: ...` (and `TASK:` for a prompt sent to a subagent, `SUBAGENT:`, `AGENT:` for a mini-agent). |

`who` is `user`, `claude`, `task` (a prompt sent to a subagent), `subagent` or `agent` (a
mini-agent). A mini-agent line has no time, so its `ts` is its step (`step 3`).

Skipped: meta lines (`isMeta`), compaction summaries (`isCompactSummary`: they repeat what is
already there), thinking blocks, system lines, and every tool input other than a description (file
paths, file contents, edits, search patterns). A line that is not a JSON object is counted, not
fatal. One summary line on standard error says how much was read and what was redacted, by kind:
`5 record(s) (1 file(s), 6 line(s) read, 1 malformed skipped, 2 redaction(s): URL credentials 1,
password assignment 1)`.

## What it redacts

Every match becomes `[redacted: KIND]`; where a name helps the reader, the name stays and only the
value goes (`password: [redacted: password assignment]`). The key blocks and the ops shapes (every
kind below but the scanner's and the private words) are a copy of the
[mini-agent's redactor](../agent/README.md#redaction), so a transcript and a mini-agent run hide the
same things; a test fails when the two copies differ. A value that only says where the secret comes
from stays: `$VAR`, `${VAR}`, `os.environ[...]`, `None`, a `<placeholder>`, and a type name
(`password: string;`).

| Kind | Shape |
|---|---|
| private key block | A whole `-----BEGIN ... PRIVATE KEY-----` block to its `-----END`, or to the end of the text when it was cut; also the tail of a block whose BEGIN was cut off. |
| authorization header, bearer token | `Authorization:` followed by Bearer, Basic, Token, Bot or Digest and a value; and `Bearer <token>` anywhere (a token has a digit or 20 characters, so "bearer authentication" stays). |
| URL credentials | The password in a URL, between `user:` (the user may be empty, as in `redis://:...@`) and the `@` before the host. |
| secret in a URL query | `?token=`, `&api_key=`, `&sig=` and the like. |
| password option | `--password=VALUE`, `--db-pass VALUE`, `--token VALUE` (not `--password-file`, not `--password-stdin`). |
| sshpass password | `sshpass -p VALUE`. |
| mysql password | `-pVALUE` after mysql, mariadb, mysqldump, mysqladmin and their relatives. |
| curl user password | `curl -u user:VALUE`. |
| redis password | `redis-cli -a VALUE`; `requirepass VALUE` and `masterauth VALUE` as a redis.conf line or after `CONFIG SET`. |
| htpasswd password | `htpasswd -b FILE USER VALUE` (and `-nb USER VALUE`, with other options). |
| openssl password | `-passin pass:VALUE`, `-passout pass:VALUE`, `-pass pass:VALUE`. |
| defined secret | PHP's `define('DB_PASSWORD', VALUE)`, and WordPress's `AUTH_KEY`, `SECURE_AUTH_KEY`, `LOGGED_IN_KEY`, `NONCE_KEY` and `*_SALT`. |
| password assignment | Anywhere in a line, quoted or not: `password: value`, `pass=value`, `NAME_PASSWORD=value`, `$db_password = '...'`, `'dbpassword' => '...'`, `{"password":"..."}`, `token=`, `secret:`, `api_key=`. Never `==`, and never a longer name such as `password_hash` or `max_tokens`. |
| password in prose | `the password is VALUE` (or `was`): a quoted value, or one word of four or more characters with a digit in it, so "the password is stored in the vault" stays. |
| user folder | The user name in `/home/NAME`, `/Users/NAME`, `C:\Users\NAME` (placeholders such as `runner` or `someone` stay). |
| every kind [scan-for-secrets](scan-for-secrets.md) knows | GitHub, AWS, Slack, Google, Stripe, AI provider and npm tokens, private key lines, JSON web tokens, passwords in URLs, quoted secrets assigned in code. The shapes are a copy of the scanner's; a test fails when the two differ. |
| private word | The words of `--words FILE`. |

Redaction runs before the cut: a secret split at the limit would no longer match its shape, and
half of it would leak.

## Examples

Real output, on a demo session made for this page (its password is fake):

```text
$ python toolbox/components/transcript-extract.py demo/session.jsonl --condense --format text
[2026-12-01 09:00:00] USER: Move the site. The DB password: [redacted: password assignment]
CLAUDE: Checking the server first.
  > Bash: Check the database
TOOL-ERROR: ERROR 1045: Access denied; tried https://deploy:[redacted: URL credentials]@db.example.org/
SUBAGENT: Done: 3 sites moved.
5 record(s) (1 file(s), 6 line(s) read, 1 malformed skipped, 2 redaction(s): URL credentials 1, password assignment 1)
```

The Bash call's command held the same password after `mysql -p`; without `--commands` it is not
there at all, and with it:

```text
$ python toolbox/components/transcript-extract.py demo/session.jsonl --condense --commands
...
{"ts": "2026-12-01T09:00:05.000Z", "who": "claude", "kind": "tool", "text": "Bash: Check the database $ mysql -u root -p[redacted: mysql password] -e 'select 1'"}
...
```

```text
$ python toolbox/components/transcript-extract.py demo/session.jsonl --handbacks
{"ts": "2026-12-01T09:01:00.000Z", "agent": "a1", "source": "last-sidechain-text", "text": "Done: 3 sites moved."}
$ python toolbox/components/transcript-extract.py demo/session.jsonl --errors
{"ts": "2026-12-01T09:00:06.000Z", "who": "claude", "tool": "Bash", "text": "ERROR 1045: Access denied; tried https://deploy:[redacted: URL credentials]@db.example.org/"}
```

A session and its subagents' files together:

```text
python toolbox/components/transcript-extract.py SESSION.jsonl SESSION/subagents/*.jsonl --handbacks --format text
```

## What it touches

- Reads: the transcript files you name (or standard input), and `--words`. Changes nothing.
- Calls: nothing. No network. Never reads environment variables.

## Exit codes

`0` done, `2` bad command line (no mode, or two), `4` bad input: a file or the words file can't be
read, or a file holds no JSON object at all.

## Limits

- It knows shapes, not secrets. A password typed as a plain word in a sentence, with nothing around
  it that looks like an assignment and no digit in it ("the password is hunter"), passes: put what
  you know must never appear in `--words`.
- Only private key blocks go whole now: a certificate or another `BEGIN` block (public, not a
  secret) stays.
- The password-assignment shape errs toward redacting: `pass: 12` in a test summary becomes
  `pass: [redacted: password assignment]`.
- A user name that appears outside a home-folder path (a project folder named after its owner) is
  caught only by `--words`.
- Redacted output is safer to share, not safe by proof. Read it before it goes anywhere public.
