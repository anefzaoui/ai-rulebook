<sub>[Toolbox](../README.md) › Recipes</sub>

# server-readiness

**Is a server ready to take traffic? One page of read-backs from files collected on it: what it
listens on, what starts at boot, the configuration sshd and the others really use, its
certificates and its DNS.**

## Why it exists

Readiness was proven, more than once, from a fresh login by many hand checks: `ss` here,
`systemctl` there, `sshd -T` for one user, a browser on the web site. Each check was right, and
each time a different one was skipped: the cache that listened on every interface, the app that
ran but would not come back after a reboot, the password logins a cloud image's drop-in kept on,
the mail name that sent no intermediate. This recipe runs every check from one folder of collected
files and prints one page, so the same checks run every time and the page can be kept with the
change.

## What it runs

Each step runs only when its files are in the folder:

```text
listen-audit --allow allow.txt --format text < inventory.jsonl         sockets against the allow file
boot-drift --format text < inventory.jsonl                             what runs now against what starts at boot
config-expect --expect NAME.expect --format text NAME.txt              each configuration with its expectations
config-expect --expect NAME.expect --label LABEL --format text NAME-LABEL.txt
tls-chain-check --min-days 14 --format text tls-*.txt                  every certificate, chain and name
dns-expect --expect dns.expect [--local-mail local-mail.txt ...] --format text dns.txt
```

1. [listen-audit](../docs/listen-audit.md): a socket that reaches further than its allow line, or
   an allowed port with nothing on it.
2. [boot-drift](../docs/boot-drift.md): a service that runs but is disabled, a pm2 app not saved, a
   container whose restart policy disagrees.
3. [config-expect](../docs/config-expect.md), once per configuration file: `sshd-deploy.txt` is
   read against `sshd.expect` with `--label deploy`, `postconf.txt` against `postconf.expect`.
4. [tls-chain-check](../docs/tls-chain-check.md) on every `tls-*.txt` at once.
5. [dns-expect](../docs/dns-expect.md) on `dns.txt`, with the mail check when `local-mail.txt` is
   there.

Then a summary: one line per step, `clean`, `FOUND`, `ERROR (exit N)` or `skipped` (and why). A
`.txt` file with no expectations file is listed as skipped, so a check you meant to run does not
vanish without a word; so is a plain `NAME.txt` whose `NAME.expect` has sections (name the file
`NAME-LABEL.txt` to pick one).

## Usage

Collect the folder first, read-only (`host-c` is the server; the `sshd -T` user, host and addr are
those a real login of each class comes with):

```text
mkdir collected
ssh host-c sudo python3 -I - --label host-c --only units,sockets,pm2,containers --pm2-user <apps-user> < toolbox/components/host-inventory.py > collected/inventory.jsonl
ssh host-c sudo sshd -T -C user=admin,host=client.example.org,addr=192.0.2.50 > collected/sshd-admin.txt
ssh host-c sudo sshd -T -C user=deploy,host=client.example.org,addr=192.0.2.50 > collected/sshd-deploy.txt
ssh host-c postconf -n > collected/postconf.txt
openssl s_client -showcerts -servername mail.example.org -connect mail.example.org:443 </dev/null > collected/tls-mail.example.org.txt 2>&1
openssl s_client -showcerts -starttls smtp -servername smtp.example.org -connect smtp.example.org:25 </dev/null > collected/tls-smtp.example.org_25.txt 2>&1
dig +noall +question +answer @ns1.example.net example.org A > collected/dns.txt
```

Then write (once, and keep) `allow.txt`, `sshd.expect`, `postconf.expect`, `dns.expect` and
`local-mail.txt` beside them, and run:

```text
recipes/server-readiness.sh collected
MIN_DAYS=21 LOCAL_MX_NAMES=mail.example.org recipes/server-readiness.sh collected
BOOT_IGNORE='e2scrub_reap.service apt-*' recipes/server-readiness.sh collected
```

| File or setting | What it does |
|---|---|
| `FOLDER` | The folder of collected files (the only argument). |
| `inventory.jsonl` | [host-inventory](../docs/host-inventory.md) records: sockets for listen-audit; units, pm2 and containers for boot-drift. |
| `allow.txt` | The allow file for listen-audit. |
| `NAME.txt` + `NAME.expect` | config-expect. `NAME-LABEL.txt` with `NAME.expect` runs with `--label LABEL`. |
| `tls-*.txt` | s_client output, one file per name and port (`tls-NAME.txt`, `tls-NAME_PORT.txt`). |
| `dns.txt` + `dns.expect` | dig output and its expectations. |
| `local-mail.txt` | The domains this box delivers mail for; needs `LOCAL_MX_NAMES`. |
| `MIN_DAYS` | Days a certificate must still be valid (default `14`). |
| `NOW` | The time tls-chain-check counts from (`YYYY-MM-DD`; default: now). |
| `LOCAL_MX_NAMES` | The MX host names that mean this box. |
| `BOOT_IGNORE` | Space-separated name globs boot-drift leaves out (one-shot jobs). |
| `PYTHON` | The Python to use (default: `python3`, else `python`). |

## Walkthrough

Real output on the fixture folder `toolbox/tests/fixtures/server-readiness/` (a made-up host-c,
documentation addresses, fake certificate bodies):

```text
$ cd toolbox/tests/fixtures/server-readiness
$ NOW=2026-12-31 LOCAL_MX_NAMES=mail.example.org sh ../../../recipes/server-readiness.sh .
server readiness: .
== listen-audit: inventory.jsonl against allow.txt
wider-than-allowed: 0.0.0.0:6379/tcp redis-server  reaches public; allow line 6 says loopback.
1 finding(s) (6 socket(s), 5 allow line(s) checked)
== boot-drift: inventory.jsonl
boot drift on host-c
unit app-api.service: now active, at boot does not start: runs now, but is disabled: it does not start at boot
1 mismatch(es) between what runs now and what starts at boot (checked: units 7)
not checked: pm2 (no records)
not checked: containers (no records)
== config-expect: sshd-admin.txt against sshd.expect [admin]
ok         passwordauthentication = no  seen no  as expected.
ok         kbdinteractiveauthentication = no  seen no  as expected.
ok         permitrootlogin ~ ^(no|prohibit-password|without-password)$  seen without-password  as expected.
ok         allowtcpforwarding = yes  seen yes  as expected.
nothing found (4 expectation(s), label admin, 7 key(s) read)
== config-expect: sshd-deploy.txt against sshd.expect [deploy]
ok         passwordauthentication = no  seen no  as expected.
ok         kbdinteractiveauthentication = no  seen no  as expected.
ok         permitrootlogin ~ ^(no|prohibit-password|without-password)$  seen without-password  as expected.
ok         allowtcpforwarding = no  seen no  as expected.
nothing found (4 expectation(s), label deploy, 7 key(s) read)
== tls-chain-check: 2 file(s), --min-days 14
ok      mail.example.org  verify 0  chain 2  name yes  ends 2027-03-01T08:00:00Z (60d)  verified, 2 certificates, name in the CN (no SAN in the input), 60 days left
fail    smtp.example.org  verify 21  chain 1  name yes  ends 2027-02-18T10:00:00Z (49d)  verify return code 21 (unable to verify the first certificate); only its own certificate is sent: no intermediate. Strict clients fail; browsers that fill in intermediates look fine
1 problem(s) (2 certificate(s) checked, --min-days 14)
== dns-expect: dns.txt against dns.expect
ok            example.org A  expected 192.0.2.10  seen 192.0.2.10  as expected.
ok            example.org MX  expected mail.example.org  seen 10 mail.example.org  as expected.
ok            mail.example.org A  expected 192.0.2.10  seen 192.0.2.10  as expected.
nothing found (3 expectation(s), 3 answer record(s) read)
== summary
  FOUND  listen-audit
  FOUND  boot-drift
  clean  config-expect sshd-admin.txt
  clean  config-expect sshd-deploy.txt
  FOUND  tls-chain-check
  clean  dns-expect
$ echo $?
1
```

What the operator learns, in order:

- **The cache is open to the world.** Redis listens on `0.0.0.0`; the allow file says loopback. Bind
  it to `127.0.0.1` (and check no firewall rule was the only thing in the way).
- **The API would not come back after a reboot.** `app-api.service` runs but is disabled:
  `systemctl enable app-api.service`.
- **sshd is right for both classes**, read from what sshd uses, not from its files.
- **SMTP on port 25 sends no intermediate.** Strict senders fail to deliver while a browser on the
  web name looks fine: point the SNI entry at the full chain.
- **DNS is where it should be**, and the domain this box receives mail for has its MX here.

Fix, collect again, run again: the page is ready when the summary says `clean` on every line.

## What it touches

- Reads: the files in the folder.
- Changes: nothing. Calls: nothing beyond the five pieces; no network, no ssh (you collect the
  files before, read-only).

## Exit codes

`0` every step that ran is clean; `1` a step found something; `2` bad command line (no folder, or a
piece's own, such as `local-mail.txt` without `LOCAL_MX_NAMES` or an expectations file with sections
and no label); `4` bad input in a step, a step that failed any other way (`ERROR (exit 127)`, a
killed piece), no Python found, a folder that does not exist, or nothing to check in it. The worst
code of the steps wins.

## Limits

- A step whose files are missing is skipped, and the summary says so: an empty `skipped` list is
  the proof that every check ran, not a `0` alone.
- It reads what was collected, when it was collected. Collect again after each fix.
- Each piece's own limits hold: [listen-audit](../docs/listen-audit.md#limits),
  [boot-drift](../docs/boot-drift.md#limits), [config-expect](../docs/config-expect.md#limits),
  [tls-chain-check](../docs/tls-chain-check.md#limits), [dns-expect](../docs/dns-expect.md#limits).
