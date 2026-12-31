<sub>[Toolbox](../README.md) › Servers</sub>

# tls-chain-check

**Does a server send a certificate that a strict client accepts, for the name it is asked for:
verified, with its whole chain, the name covered, and time left before it ends?**

## Why it exists

A mail server's SNI entry for one name served its certificate without the intermediate. Webmail,
whose mail library checks strictly, could not connect for three weeks. Every quick look said the
certificate was fine: a browser fills in a missing intermediate from its cache or fetches it, and
the probe everyone ran was just as forgiving. What the server really sends, read back line by line
for each name and port, is the only check that shows it. A mail server serves several names on
several ports (25 with STARTTLS, 465, 587, 993), each with its own SNI entry: each one is a file
here.

## Usage

```text
python toolbox/components/tls-chain-check.py FILE ... [--min-days N] [--now TIME] [--format jsonl|text]
python toolbox/components/tls-chain-check.py --name NAME [--x509 FILE] < s_client.txt
```

| Option | What it does |
|---|---|
| `FILE ...` | `openssl s_client -showcerts` output, one file per name and port. The file's name is the name to check: `tls-NAME.txt`, or `tls-NAME_PORT.txt` (the `_PORT` part is dropped; no host name holds `_`). |
| `--name NAME` | The name to check, for every input; needed for standard input. |
| `--x509 FILE` | The text of `openssl x509 -noout -subject -enddate -ext subjectAltName` for the leaf, with one input only. The same text can also be appended to the s_client file itself. |
| `--min-days N` | Fail when the leaf ends in `N` days or fewer (default `14`). |
| `--now TIME` | Count days from this time, `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SSZ` (default: now, UTC). |
| `--format` | `jsonl` (default): one record per file. `text`: one line each. |

### Collecting the output

From any machine, for each name and port a client uses (`</dev/null` ends the session at once):

```text
openssl s_client -showcerts -servername mail.example.org -connect mail.example.org:443 </dev/null > tls-mail.example.org.txt 2>&1
openssl s_client -showcerts -starttls smtp -servername smtp.example.org -connect smtp.example.org:25 </dev/null > tls-smtp.example.org_25.txt 2>&1
openssl s_client -showcerts -servername mail.example.org -connect mail.example.org:993 </dev/null > tls-mail.example.org_993.txt 2>&1
```

`-servername` matters: without it the server answers with its default certificate, not the one its
SNI entry for that name sends. OpenSSL 3.0 and later print each certificate's dates (`v:NotBefore:
...; NotAfter: ...`); s_client never prints the subject alternative names. For both, append the
leaf's own text:

```text
openssl s_client -servername mail.example.org -connect mail.example.org:443 </dev/null 2>/dev/null | openssl x509 -noout -subject -enddate -ext subjectAltName >> tls-mail.example.org.txt
```

## What it reports

Each record: `name`, `file`, `verify` (the "Verify return code", `null` when there is none),
`chain_certs` (certificates the server sent), `name_match` (`true`, `false`, or `null` when there was
nothing to match), `not_after` (the leaf's end, UTC), `days_left`, `verdict` and `why`.

| Check | Fails when |
|---|---|
| Verified | The verify return code is not `0`: `21` (unable to verify the first certificate) is the missing intermediate, `18` a self-signed certificate, `10` an expired one. |
| A chain | The server sends only its own certificate; or one certificate's issuer is not the next one's subject (a wrong or misordered intermediate). |
| The name | It is not in the leaf's subject alternative names, or in its subject CN when no SAN is known. A wildcard covers one label: `*.example.org` covers `mail.example.org`, not `example.org` or `a.b.example.org`. With a SAN, the CN is not looked at, as strict clients do. |
| Time left | The leaf ends in `--min-days` days or fewer, or has ended. |

`verdict` is `ok`, `fail` (one check failed; `why` lists each), or `unknown`: nothing failed but
something could not be checked (no date with older openssl, no subject). `unknown` counts as a
problem: readiness is not proven. A file with no handshake at all (`connect: Connection refused`)
is `fail`.

## Examples

Real output, on the fixtures in `toolbox/tests/fixtures/tls-chain-check/` (fake certificate
bodies; dates as of 2026-12-31):

```text
$ python toolbox/components/tls-chain-check.py --now 2026-12-31 tls-*.txt --format text
fail    legacy.example.org  verify 0  chain 2  name yes  ends 2027-01-08T12:00:00Z (8d)  ends in 8 day(s), within --min-days 14
ok      mail.example.org  verify 0  chain 2  name yes  ends 2027-03-01T08:00:00Z (60d)  verified, 2 certificates, name in the CN (no SAN in the input), 60 days left
fail    smtp.example.org  verify 21  chain 1  name yes  ends 2027-02-18T10:00:00Z (49d)  verify return code 21 (unable to verify the first certificate); only its own certificate is sent: no intermediate. Strict clients fail; browsers that fill in intermediates look fine
2 problem(s) (3 certificate(s) checked, --min-days 14)
$ echo $?
1
```

`legacy.example.org` is OpenSSL 1.1.1 output with no dates; its date and SAN (`*.example.org`) come
from the x509 text appended to its file.

```text
$ python toolbox/components/tls-chain-check.py --now 2026-12-31 tls-smtp.example.org_25.txt
{"name": "smtp.example.org", "file": "tls-smtp.example.org_25.txt", "verify": 21, "chain_certs": 1, "name_match": true, "not_after": "2027-02-18T10:00:00Z", "days_left": 49, "verdict": "fail", "why": "verify return code 21 (unable to verify the first certificate); only its own certificate is sent: no intermediate. Strict clients fail; browsers that fill in intermediates look fine"}
```

The fix is on the server: point the SNI entry at the file with the chain (`fullchain.pem`, not
`cert.pem`), then collect again. [config-expect](config-expect.md) can hold that line too
(`smtpd_tls_cert_file ~ /fullchain\.pem$` against `postconf -n`).

## What it touches

- Reads: the files you name, or standard input. Changes nothing.
- Calls: nothing (you run `openssl` yourself). No network.
- Prints names, codes and dates only, never a certificate body. Never reads environment variables.

## Exit codes

`0` every certificate passes, `1` one fails or could not be fully checked, `2` bad command line
(standard input without `--name`, `--x509` with several files, a bad `--now`), `4` a file that
can't be read (then nothing was checked).

## Limits

- It cannot read X.509 (the standard library has no parser), only the lines openssl prints. It does
  not check signatures, key usage or revocation: the verify return code is openssl's own check
  against the trust store of the machine you ran it on.
- The name and dates are the leaf's. An intermediate that ends sooner shows in openssl's own verify
  code only once it has ended.
- s_client's verify code depends on the trust store where you ran it: collect from a machine with
  an ordinary, current store, not the server itself (it may trust its own intermediate).
