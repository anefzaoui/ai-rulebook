<sub>[Toolbox](../README.md) › Servers</sub>

# config-expect

**Does the configuration a program really uses say what it should, key by key: `sshd -T` for each
class of user, `postconf -n`, `php -i`, `sysctl -a`, `nginx -T`?**

## Why it exists

A cloud image ships an SSH drop-in that turns password logins on, and it sorts before the one the
owner added to turn them off. For most keywords sshd keeps the first value it reads, so the later
file changed nothing. Reading the files said "off"; the server said "on". The rule that came out of
it: verify the effective configuration (what the program prints that it uses), not the file, and
verify it for each class of user a `Match` block treats differently (`sshd -T -C user=...`). This
piece compares that output with a list someone wrote down, and says which key does not hold.

## Usage

```text
python toolbox/components/config-expect.py --expect FILE [--label NAME] [--format-in auto|space|equals] [FILE] [--format jsonl|text]
sshd -T -C user=deploy,host=client.example.org,addr=192.0.2.50 | python3 -I config-expect.py --expect sshd.expect --label deploy
```

| Option | What it does |
|---|---|
| `FILE` | The configuration output (default: standard input). |
| `--expect FILE` | The expectations (required), one per line. |
| `--label NAME` | Use the `[NAME]` section of the expectations file as well as its first lines. Needed when the file has sections; a label the file has no section for is exit `2`. |
| `--format-in` | How the input writes a setting: `auto` (default, line by line), `space` (`key value`), `equals` (`key = value`, and php's `key => value => master`). |
| `--format` | `jsonl` (default): one record per expectation. `text`: `verdict key expectation  seen VALUES  why`. |

The expectations file (blank lines and lines starting with `#` are skipped):

```text
# Every user class:
PasswordAuthentication = no
KbdInteractiveAuthentication = no
# sshd -T prints prohibit-password under its old name, without-password.
PermitRootLogin ~ ^(no|prohibit-password|without-password)$
X11Forwarding != yes
HostKey has /etc/ssh/ssh_host_ed25519_key

[deploy]
AllowTcpForwarding = no
PermitTTY = no

[admin, backup]
AuthenticationMethods = publickey
```

| Expectation | Holds when |
|---|---|
| `key = value` | The key is there and every occurrence has this value. |
| `key != value` | No occurrence has this value (a missing key passes). |
| `key ~ regex` | The key is there and every occurrence matches the regex (Python `re.search`, as written). |
| `key has value` | At least one occurrence has this value: keys that repeat (`hostkey`, `listenaddress`, nginx's `server_name`). |
| `key exists` | The key is there, whatever its value. |
| `key absent` | The key is not there. |

Keys compare without case (sshd prints them in lower case). Values compare without case and with
runs of blanks as one space (`sysctl` prints tabs); add `(?i)` to a regex yourself. Lines before
the first `[section]` apply to every label; `[admin, backup]` applies to both.

Input lines: `key value` (`sshd -T`; `nginx -T`, whose trailing `;` is dropped and whose block lines
with `{` or `}` are skipped), `key = value` (`postconf`, `sysctl`), `key => local => master`
(`php -i`: the local value counts). Blank lines and `#` comments are skipped.

## What it reports

Each record: `key`, `expected` (the expectation as written after the key: `= no`, `exists`),
`seen` (every value of the key in the order printed, a list), `verdict` and `why`.

| Verdict | When |
|---|---|
| `ok` | The expectation holds. |
| `differs` | The key has a value that does not fit. |
| `missing` | The key is not in the output (a program prints only the keys it knows: check the name). |
| `unexpected` | A key that should be `absent` is set. |

## Examples

Real output, on the fixtures in `toolbox/tests/fixtures/config-expect/`: the cloud-image case, for
the admin class:

```text
$ python toolbox/components/config-expect.py --expect sshd.expect --label admin sshd-admin.txt --format text
differs    passwordauthentication = no  seen yes  the program uses yes, not no.
ok         kbdinteractiveauthentication = no  seen no  as expected.
ok         pubkeyauthentication = yes  seen yes  as expected.
ok         permitrootlogin ~ ^(no|prohibit-password|without-password)$  seen without-password  as expected.
ok         x11forwarding != yes  seen no  as expected.
ok         hostkey has /etc/ssh/ssh_host_ed25519_key  seen /etc/ssh/ssh_host_rsa_key | /etc/ssh/ssh_host_ecdsa_key | /etc/ssh/ssh_host_ed25519_key  as expected.
ok         allowtcpforwarding = yes  seen yes  as expected.
differs    authenticationmethods = publickey  seen any  the program uses any, not publickey.
2 problem(s) (8 expectation(s), label admin, 25 key(s) read)
$ echo $?
1
```

Postfix, where the certificate file without the intermediate shows as one line:

```text
$ python toolbox/components/config-expect.py --expect postconf.expect postconf.txt
{"key": "myhostname", "expected": "= mail.example.org", "seen": ["mail.example.org"], "verdict": "ok", "why": "as expected."}
{"key": "mynetworks", "expected": "~ ^127\\.0\\.0\\.0/8 \\[::ffff:127\\.0\\.0\\.0\\]/104 \\[::1\\]/128$", "seen": ["127.0.0.0/8 [::ffff:127.0.0.0]/104 [::1]/128"], "verdict": "ok", "why": "as expected."}
{"key": "smtpd_tls_cert_file", "expected": "~ /fullchain\\.pem$", "seen": ["/etc/letsencrypt/live/mail.example.org/cert.pem"], "verdict": "differs", "why": "the value the program uses does not match."}
...
```

On the server, read-only, one file per user class (give `-C` the user, host and addr a real login
of that class comes with: `Match` blocks may test any of them):

```text
sudo sshd -T -C user=admin,host=client.example.org,addr=192.0.2.50 > sshd-admin.txt
sudo sshd -T -C user=deploy,host=client.example.org,addr=192.0.2.50 > sshd-deploy.txt
postconf -n > postconf.txt
```

The [server-readiness](../recipes/server-readiness.md) recipe runs it on each `NAME-LABEL.txt` with
`NAME.expect`.

## What it touches

- Reads: the file you name, or standard input, and the expectations file. Changes nothing.
- Calls: nothing (you run `sshd -T`, `postconf` and the others yourself). No network.
- Prints only the values of keys the expectations name. Write no expectation on a key that holds a
  secret (`php -i` can show passwords set in the environment). Never reads environment variables.

## Exit codes

`0` every expectation holds, `1` one does not, `2` bad command line (a file with sections and no
`--label`, or a `--label` with no section), `4` bad input: a file that can't be read, an
expectation line that is none of the six shapes, a regex that does not compile (then nothing was
checked).

## Limits

- It is as good as the output it reads. `sshd -T` without `-C` shows the defaults outside every
  `Match` block; `nginx -T` prints every file, so a directive that repeats per server block is
  several occurrences (use `has`, or one expectation file per site).
- It reads key and value, not structure: an nginx directive inside one `location` and the same one
  in another are the same key.
- `php -i` from the command line reads the CLI's `php.ini`, not the web server's: collect from the
  FPM pool or a page when the web settings matter.
