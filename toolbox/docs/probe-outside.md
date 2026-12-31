<sub>[Toolbox](../README.md) › Servers</sub>

# probe-outside

**A site and its mail, seen from outside the way a visitor's machine sees them: the name's
addresses, the port, the certificate (strictly verified, for the right name, after STARTTLS on mail
ports) and the web answer with its redirects. Only to the hosts you name.**

## Why it exists

After every cutover a site and its mail had to be checked from outside: the status and the redirect
chain, the certificate with its chain for the right name, STARTTLS on the mail ports. Done by hand
it was done differently each time, and one way was wrong: a lax probe, with certificate
verification off, said "fine" for a server that sent no intermediate certificate, which strict
clients refused. And seven sites still pointed at a dead server after a move, which nobody saw
until someone looked at each name. This piece makes those checks the same strict way every time.

It is the toolbox's first piece that makes network probes itself. It does so under the exception
in [the promise](../README.md#the-promise), item 3: it probes only the hosts named on its command
line or in its targets file, never a name that leads to this machine or the local network, sends
no credentials, cookies or request bodies, follows no redirect off a named host, and prints what it
saw, never a secret. Exactly what goes out is listed
[below](#what-goes-out-exactly). The other server pieces ([dns-expect](dns-expect.md),
[tls-chain-check](tls-chain-check.md), [listen-audit](listen-audit.md)) still read only what you collected.

## Usage

```text
python toolbox/components/probe-outside.py --target T [--target T ...] [--check dns,tcp,tls,http] [--format jsonl|text|dig]
python toolbox/components/probe-outside.py --targets FILE [--expect-ip ADDR ...] [--expect-status 200,301]
python toolbox/components/probe-outside.py --targets FILE --dry-run --format text
```

| Option | What it does |
|---|---|
| `--target T` | One target (repeatable). See the forms below. |
| `--targets FILE` | Targets one a line; blank lines, lines starting with `#`, and anything after a space and `#` are skipped. `-` reads standard input. |
| `--check LIST` | The checks for every target, from `dns,tcp,tls,http`. Default: by the kind of target. `mx`, `txt`, `ns` and other record types are refused with a pointer to `dig` and [dns-expect](dns-expect.md). |
| `--starttls smtp` | For `host[:port]` targets: the SMTP banner, `EHLO` and `STARTTLS` before the TLS handshake; the port defaults to 25. |
| `--timeout SECONDS` | For each connection and each read. Default 5, at most 120. Each check also has an overall deadline of 6 times this (30 seconds by default): a server that drips its answer a byte at a time can't hold a check longer. |
| `--method HEAD\|GET` | The http request. Default `HEAD`. |
| `--body-sample` | With `GET` only: keep the first 512 bytes of the body (`body_sample`). Off by default; nothing more of a body is ever read. |
| `--expect-status N,M` | http is ok only when the final status is one of these. Default: any status below 400. |
| `--expect-ip ADDR` | dns is ok only when every address found is one of these (repeatable). A name with an address you did not list fails: a site still on the old server. |
| `--max-targets N` | Refuse more targets than this. Default 50, at most 200 (a higher value is refused). |
| `--dry-run` | Print what each check would send, then stop. Nothing is sent and nothing is looked up. |
| `--format` | `jsonl` (default): one record per check. `text`: one line per check. `dig`: the dns answers as `dig` answer lines, for [dns-expect](dns-expect.md) (needs `--check dns`). |

The forms of a target, and the checks each gets by default:

| Target | Checks | Port |
|---|---|---|
| `example.org`, `192.0.2.10`, `2001:db8::1` | dns, tcp, tls | 443 (25 with `--starttls smtp`) |
| `example.org:993`, `[2001:db8::1]:993` | dns, tcp, tls | the one written |
| `https://example.org/path` | dns, tcp, tls, http | 443 or the one written |
| `http://example.org/path` | dns, tcp, http (no tls) | 80 or the one written |
| `smtp://mail.example.org[:587]` | dns, tcp, tls after STARTTLS (no http) | 25 or the one written |

Refused before anything is sent (exit `2`): wildcards (`*.example.org`), networks and ranges
(`192.0.2.0/24`, `192.0.2.1-9`), partial addresses (`192.0.2`), addresses in a short or hex form
(`0x7f000001`, `0x7f.0x1`: the C library would read them as `127.0.0.1`; write the dotted address),
lists in one target, a user name or password in a URL, a query string (it can carry a token: probe
the path without it), schemes other than `http`, `https` and `smtp`, a target that `--check` leaves
with no check at all (`http://example.org/` with `--check tls`, an `smtp://` target with
`--check http`), more targets than `--max-targets`, and a `--max-targets` above 200. A target
written twice is probed once.

### Names that lead inside

A target written as a name is looked up once, and those addresses serve all its checks and its
redirects (nothing is looked up again between checks). When any of them is not public, the target
is not probed: every one of its checks, `dns` included, fails with `resolves to a non-public address
X: name the address itself to probe it`, and nothing connects. Not public means loopback
(`127.0.0.0/8`, `::1`), private (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), link-local
(`169.254.0.0/16`, with the cloud metadata address `169.254.169.254`; `fe80::/10`), CGNAT
(`100.64.0.0/10`), unspecified (`0.0.0.0/8`, `::`), multicast (`224.0.0.0/4`, `ff00::/8`), reserved
and broadcast (`240.0.0.0/4`), IPv6 unique local (`fc00::/7`) and site-local (`fec0::/10`), and any
of those written as an IPv4-mapped IPv6 address (`::ffff:10.0.0.1`). So a name in a targets file
can't turn the probe on this machine, the local network or a cloud's metadata service.

An address written as the target (`127.0.0.1:8080`, `10.0.0.5`, `169.254.169.254`) is probed: you
named it. It is not looked up; its `dns` record lists the address itself.

Documentation ranges (`192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`, `2001:db8::/32`) are
allowed for names. Python's `ipaddress` does not call them global, but they reach nothing on a local
network, and refusing them would gain nothing while making the piece's tests (and examples) unable
to use the addresses written for examples. This was a choice between that and a test-only switch to
allow them; the one test-only switch kept is narrower: the tests let exactly `127.0.0.1` through by
name to reach their own local servers, and set nothing on the command line or in the environment.

## What it reports

One record per check: `{"target", "check", "ok", "detail", "ms"}`. `ok` is `true` (passed), `false`
(failed: a wrong answer or none) or `null` (the probe could not run here: this machine has no route
to the address, is not allowed to connect, or has no CA certificates). `ms` is how long the check
took. Whatever goes wrong in one check (an answer the piece can't read included) becomes that
check's record; the other checks and targets still run. `detail`, by check:

| Check | `detail` | Fails when |
|---|---|---|
| `dns` | `name`, `a`, `aaaa` (addresses, in their canonical form); with `--expect-ip`, `unexpected` | the name does not resolve, has no address, has a non-public one ([above](#names-that-lead-inside)), or has one not in `--expect-ip` |
| `tcp` | `name`, `port`, `address` (the one that answered); on failure `tried`: each address with its reason | no address answers (refused, timed out, reset) |
| `tls` | `name` (the SNI), `port`, `address`, `starttls`, `verified`, `verify_code` (OpenSSL's code, as in `Verify return code`; 0 when verified), `version`, `subject`, `issuer`, `san`, `not_before`, `not_after`, `days_left`, `sha256` (of the leaf), `chain_certs` (certificates the server sent) and `verified_chain` (Python 3.13 or newer, else `null`); with STARTTLS `smtp_banner` | the handshake fails, the certificate is not verified or not for the name, or the SMTP server does not offer STARTTLS (`smtp_extensions` then lists what it offers), or an SMTP reply runs past 100 lines or 64 KiB |
| `http` | `url`, `method`, `hops` (each request: `url`, `address`, `status`, `reason`, `headers`), the final `status`, `location` and `headers`; `stopped` when a redirect leaves the host; `body_sample` with `--body-sample` | the final status is 400 or more (or not in `--expect-status`), more than 3 redirects on the host, a redirect with a bad port (`a redirect with a bad port`) or that is not a URL, TLS fails, no HTTP answer |

Any check fails with `took longer than the check's deadline (N s)` when it runs past its overall
deadline (6 times `--timeout`).

`headers` holds only `server`, `strict-transport-security`, `location`, `cache-control`, `expires`,
`age`, `last-modified`, `etag` and `content-type`. Never `set-cookie`. Every URL printed (a
location, each hop) loses its fragment (`#access_token=...` never shows), has a user name or
password replaced by `[credentials]` (`http://[credentials]@host/`), and shows its query values as
`...` (a redirect to a login page can carry a token). Every failure adds `error`: one line on what
went wrong.

A redirect to the same host is followed, at most 3 times, with the same request, also when it
changes the scheme or goes to another port of the host (it uses the addresses already looked up).
Its path and query go out percent-encoded: spaces, control characters and non-ASCII bytes as
`%XX` (a `Location` with raw UTF-8 is sent as those bytes, `%C3%A9`). A redirect to another host is
reported (`location`, `stopped`) and not followed, even to `www.` of the same name: name that host
as a target of its own. Whether a redirect is the right answer is for `--expect-status` to say;
without it, any status below 400 passes.

A summary line always goes to standard error: `N check(s) of M target(s): X ok, Y failed, Z could
not run`.

### With the other server pieces

- `--check dns --format dig` prints `dig +noall +question +answer +nottlid`-style lines that
  [dns-expect](dns-expect.md) reads, so the same expectations file checks both: answers collected
  with `dig` at the delegated nameservers, and what this machine's resolver says.
- The `tls` record uses [tls-chain-check](tls-chain-check.md)'s names where they mean the same: `name`, `verify_code`,
  `chain_certs`, `not_after` (ISO 8601 UTC), `days_left`. [tls-chain-check](tls-chain-check.md) reads the whole chain
  that `openssl s_client -showcerts` printed (each issuer against the next subject); this piece has
  only the verify result and, on Python 3.13 or newer, the counts. When `verified` is false with
  `unable to get local issuer certificate`, collect the `s_client` text and read it there.

## What goes out, exactly

| Check | Sent |
|---|---|
| `dns` | One `getaddrinfo()` call per named host, to this machine's resolver (A and AAAA), shared by all the target's checks and redirects. None for a target written as an address. |
| `tcp` | A TCP connection to each address of the name in turn, until one answers; then close. Nothing is written. |
| `tls` | The same connection, then a TLS ClientHello with SNI = the name, verified against the CA certificates below, the name checked; then close. On mail targets (`smtp://`, or `--starttls smtp`) SMTP first: read the banner, send `EHLO ai-rulebook-probe.invalid`, read its reply, send `STARTTLS`; after a successful handshake `QUIT`. |
| `http` | The connection (and TLS for `https`), then `HEAD /path HTTP/1.1` (or `GET`) with only `Host`, `User-Agent: ai-rulebook-probe`, `Accept: */*`, `Accept-Encoding: identity`, `Connection: close`. No cookie, no `Authorization`, no body. Each redirect followed on the host (to another port or scheme too) sends the same request for the new path, percent-encoded. |

No proxy is used and no environment variable is read (`HTTP_PROXY` and the like included). The
User-Agent and the EHLO name say what the tool is, not who runs it.

The CA certificates are OpenSSL's built-in CA file and CA folder, as this Python was built
(`ssl.get_default_verify_paths()`: `openssl_cafile`, `openssl_capath`), loaded explicitly; on
Windows also the system's CA and ROOT stores. `SSL_CERT_FILE` and `SSL_CERT_DIR` are not used:
OpenSSL reads them only when asked for its default paths (`ssl.create_default_context()` does that),
and this piece does not ask. When there is neither a CA file nor a non-empty CA folder, for example
a python.org macOS Python whose `Install Certificates` command was never run, the `tls` and `https`
checks could not run (`ok: null`, `no CA certificates found: install them, e.g. the Install
Certificates command ...`), and nothing is sent for them. Without that, every certificate would
fail as `unable to get local issuer certificate`, which everywhere else in this doc means the
server left out an intermediate.

## Examples

Real output, against local test servers on this machine, named by address (`127.0.0.1`: a web
server that redirects, an SMTP server with STARTTLS and a self-signed certificate, and a port
nobody listens on). The same server named `localhost` is refused, as any name that leads inside:

```text
$ python toolbox/components/probe-outside.py --target http://127.0.0.1:8080/ --target http://127.0.0.1:8080/old --target smtp://127.0.0.1:2525 --target 127.0.0.1:9 --target localhost:8080 --format text
ok    dns   http://127.0.0.1:8080/  127.0.0.1  (0 ms)
ok    tcp   http://127.0.0.1:8080/  127.0.0.1 port 8080  (0 ms)
ok    http  http://127.0.0.1:8080/  301 http://127.0.0.1:8080/ -> 200 http://127.0.0.1:8080/home  (1 ms)
ok    dns   http://127.0.0.1:8080/old  127.0.0.1  (0 ms)
ok    tcp   http://127.0.0.1:8080/old  127.0.0.1 port 8080  (0 ms)
ok    http  http://127.0.0.1:8080/old  302 http://127.0.0.1:8080/old; redirects to https://www.example.org/welcome?ref=... (not followed)  (0 ms)
ok    dns   smtp://127.0.0.1:2525  127.0.0.1  (0 ms)
ok    tcp   smtp://127.0.0.1:2525  127.0.0.1 port 2525  (0 ms)
FAIL  tls   smtp://127.0.0.1:2525  certificate not verified: self-signed certificate  (10 ms)
ok    dns   127.0.0.1:9  127.0.0.1  (0 ms)
FAIL  tcp   127.0.0.1:9  could not connect to port 9: 127.0.0.1: connection refused  (0 ms)
FAIL  tls   127.0.0.1:9  could not connect to port 9: 127.0.0.1: connection refused  (4 ms)
FAIL  dns   localhost:8080  127.0.0.1 ::1; resolves to a non-public address ::1: name the address itself to probe it  (1 ms)
FAIL  tcp   localhost:8080  resolves to a non-public address ::1: name the address itself to probe it  (0 ms)
FAIL  tls   localhost:8080  resolves to a non-public address ::1: name the address itself to probe it  (4 ms)
15 check(s) of 5 target(s): 9 ok, 6 failed, 0 could not run
$ echo $?
1
```

```text
$ python toolbox/components/probe-outside.py --target smtp://127.0.0.1:2525 --check tls
{"target": "smtp://127.0.0.1:2525", "check": "tls", "ok": false, "detail": {"name": "127.0.0.1", "port": 2525, "address": "127.0.0.1", "starttls": "smtp", "smtp_banner": "localhost ESMTP Postfix", "verified": false, "verify_code": 18, "error": "certificate not verified: self-signed certificate"}, "ms": 8}
1 check(s) of 1 target(s): 0 ok, 1 failed, 0 could not run
$ python toolbox/components/probe-outside.py --target http://127.0.0.1:8080/old --check http
{"target": "http://127.0.0.1:8080/old", "check": "http", "ok": true, "detail": {"url": "http://127.0.0.1:8080/old", "method": "HEAD", "hops": [{"url": "http://127.0.0.1:8080/old", "address": "127.0.0.1", "status": 302, "reason": "Found", "headers": {"server": "nginx", "location": "https://www.example.org/welcome?ref=..."}}], "status": 302, "location": "https://www.example.org/welcome?ref=...", "headers": {"server": "nginx", "location": "https://www.example.org/welcome?ref=..."}, "stopped": "a redirect off the named host, not followed (name it as a target to probe it)"}, "ms": 1}
1 check(s) of 1 target(s): 1 ok, 0 failed, 0 could not run
```

What a cutover check would send, without sending it:

```text
$ python toolbox/components/probe-outside.py --target https://example.org/ --target smtp://mail.example.org:587 --dry-run --format text
would  dns   https://example.org/  getaddrinfo(example.org) to this machine's resolver: A and AAAA, once for all the target's checks; a non-public address refuses the target
would  tcp   https://example.org/  TCP connect to each address of example.org in turn, port 443, then close
would  tls   https://example.org/  TCP connect to each address of example.org in turn, port 443; TLS ClientHello, SNI example.org, certificate verified against OpenSSL's built-in CA certificates
would  http  https://example.org/  TCP connect to each address of example.org in turn, port 443; TLS ClientHello, SNI example.org, certificate verified; HEAD / HTTP/1.1 with Host: example.org, User-Agent: ai-rulebook-probe, Accept: */*, Accept-Encoding: identity, Connection: close; each redirect to example.org (any port, at most 3): the same request for the new path; a redirect to another host is not followed
would  dns   smtp://mail.example.org:587  getaddrinfo(mail.example.org) to this machine's resolver: A and AAAA, once for all the target's checks; a non-public address refuses the target
would  tcp   smtp://mail.example.org:587  TCP connect to each address of mail.example.org in turn, port 587, then close
would  tls   smtp://mail.example.org:587  TCP connect to each address of mail.example.org in turn, port 587; SMTP: read the banner, send 'EHLO ai-rulebook-probe.invalid', send 'STARTTLS'; TLS ClientHello, SNI mail.example.org, certificate verified against OpenSSL's built-in CA certificates; after the handshake: 'QUIT'
dry run: 2 target(s), nothing sent
```

After a cutover, every site and the mail ports, with the new server's addresses
(`toolbox/tests/fixtures/probe-outside/targets.txt` is such a file):

```text
python toolbox/components/probe-outside.py --targets targets.txt --format text
python toolbox/components/probe-outside.py --targets targets.txt --check dns --expect-ip 192.0.2.10 --expect-ip 2001:db8::10 --format text
python toolbox/components/probe-outside.py --targets targets.txt --check dns --format dig | python toolbox/components/dns-expect.py --expect dns.expect --format text
```

## What it touches

- Reads: the `--targets` file, if named, and OpenSSL's built-in CA file and folder
  ([above](#what-goes-out-exactly)). Never environment variables (not `SSL_CERT_FILE` or
  `SSL_CERT_DIR` either), never a key or a cookie jar.
- Changes: nothing.
- Calls: the network, only as listed in [What goes out](#what-goes-out-exactly), only to the named
  targets (and, for a redirect, the same host, on any port), never to a name that leads to a
  non-public address. Nothing with `--dry-run`. No other program.

## Exit codes

`0` every check passed (or `--dry-run`); `1` a check failed (this wins: also when another could
not run); `2` bad command line or a refused target, including a target left with no check and a
`--max-targets` above 200 (then nothing was sent); `4` a probe could not run here (`ok: null`) and
none failed, or the targets file can't be read.

## Limits

- DNS goes through this machine's resolver, with its cache and its `/etc/hosts`: it shows what
  this machine sees, not what the delegated nameservers say. For those, and for MX, TXT and NS
  (not in Python's standard library), collect `dig` answers at the delegated nameservers and check
  them with [dns-expect](dns-expect.md).
- Python's `ssl` module reads a certificate only once it is verified: a failed verification gives
  its reason (`self-signed certificate`, `unable to get local issuer certificate`, a hostname
  mismatch) but not the subject or dates. For those, and for the chain link by link, use
  `openssl s_client -showcerts` and tls-chain-check.
- `chain_certs` and `verified_chain` need Python 3.13 or newer; before that they are `null`.
- STARTTLS is SMTP only. IMAPS (993), POP3S (995) and SMTPS (465) are TLS from the start: probe
  them as `host:port` targets.
- Checks run one after the other, each up to `--timeout` per step and 6 times `--timeout` in all:
  50 targets that all time out take minutes.
- A name is looked up once per target: a record that changes while that target's checks run is
  not seen. A name that
  answers with a non-public address is refused even when it also has public ones; probe the public
  address by itself if that is what you mean.
- `ok` for http is about the status only. A 200 from the old server is still a 200: pin the
  addresses with `--expect-ip`, and compare `sha256` or `issuer` with what the new server serves.
