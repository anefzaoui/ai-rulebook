<sub>[Toolbox](../README.md) › Servers</sub>

# dns-expect

**Do the DNS answers you collected say what they should, name by name: the right addresses, no
old server left beside the new one, and mail pointed where this box thinks it is?**

## Why it exists

Three things went wrong in real moves:

- Conclusions were drawn twice from a registrar's zone page that the domain no longer used. The
  nameservers the domain was really delegated to said something else.
- Seven sites still pointed at a dead server after a move. Nobody had read back each name.
- Five domains were set up to receive mail on the box while their MX pointed to an outside mail
  provider. Mail that the box itself sent to them (contact forms, cron reports, other users of the
  box) was delivered locally and never reached the mailbox people read.

Each of these is one line here, from answers you took yourself at the nameservers that are really
delegated, against a list you wrote down.

## Usage

```text
python toolbox/components/dns-expect.py --expect FILE [FILE ...] [--local-mail FILE --local-mx-names NAMES] [--format jsonl|text]
dig +noall +question +answer @ns1.example.net example.org MX | python toolbox/components/dns-expect.py --expect FILE
```

| Option | What it does |
|---|---|
| `FILE ...` | `dig` output, one or many queries one after the other, in one file or several (default: standard input). |
| `--expect FILE` | The expectations (required): one line each, `NAME TYPE VALUE`. |
| `--local-mail FILE` | The domains this box delivers mail for, one per line (`postconf -h virtual_mailbox_domains mydestination`, split). |
| `--local-mx-names NAMES` | The host names that mean "this box" in an MX, comma or space separated. Needed with `--local-mail`. |
| `--format` | `jsonl` (default): one record per expectation. `text`: `verdict name TYPE  expected X  seen Y  why`. |

The expectations file (blank lines and lines starting with `#` are skipped; a note at the end of a
line starts with ` #`, a `#` after a space and outside double quotes):

```text
# NAME              TYPE   VALUE
example.org         NS     *                       # must have NS records
example.org         A      192.0.2.10
www.example.org     CNAME  example.org.
shop.example.org    A      192.0.2.10
old.example.org     A      !                       # must have no A record
example.org         MX     mail.example.org        # host name only
example.org         MX     10 mail.example.org     # host name and priority
example.org         TXT    "v=spf1 mx -all"
_dmarc.example.org  TXT    v=DMARC1; p=reject;*    # a TXT value with * is a pattern
```

A TXT value that holds ` #` itself goes in double quotes (`"note #1"`), so it is not cut there; a
`#` right after other text (`a#b`) is part of the value either way.

`TYPE` is `A`, `AAAA`, `CNAME`, `MX`, `TXT`, `NS` or `PTR`. Several lines of one name and type list
every value it may have; any other value of `A`, `AAAA`, `CNAME`, `MX`, `NS` or `PTR` there is
`unexpected` (an old address left beside the new one). Other `TXT` records are normal (site
verifications) and are not reported.

### Collecting the answers

Ask the nameservers the domain is delegated to, not a resolver's cache and not the registrar's
zone page (which may be a zone nobody serves any more):

```text
dig +short NS example.org                       which nameservers are delegated (the parent says so)
dig +noall +question +answer @ns1.example.net example.org A    > dns.txt
dig +noall +question +answer @ns1.example.net www.example.org A >> dns.txt
dig +noall +question +answer @ns1.example.net example.org MX   >> dns.txt
```

For the delegation itself, `dig +trace example.org NS` shows what the parent zone hands out. With
`+question`, each query writes its question line (`;example.org. IN MX`), so dns-expect can tell
"asked, and no answer" (`missing`) from "never asked" (`not-asked`). Without it, both are `missing`.

## What it reports

Each record: `name`, `type`, `expected` (the value, `*`, `!`, `-` for an extra value, or the local MX
names), `seen` (the values in the answers, a list), `verdict` and `why`.

| Verdict | When |
|---|---|
| `ok` | The expected value is there (`*`: some record is there; `!`: none is). |
| `missing` | Nothing of that type at that name. |
| `differs` | Other values than the expected one: a site still pointing at the old server. |
| `unexpected` | A value no expectation lists, beside the expected ones (one record per value), or any record at a `!` name. |
| `not-asked` | The input has question lines and none asks for this name and type: not collected, so not checked. |
| `mail-mismatch` | With `--local-mail`: a domain this box delivers mail for whose MX points elsewhere (or which has no MX), or a domain whose MX points here that the box does not deliver for. |

Names compare without case and trailing dots, addresses in their canonical form (`2001:DB8::0:1` is
`2001:db8::1`), TXT strings joined as DNS joins them (`"v=DMARC1; " "p=reject"` is one value). An MX
expectation without a priority compares host names only. A name with a CNAME and no records of the
asked type is followed to its target, as a resolver does, and the `why` says so.

## Examples

Real output, on the fixtures in `toolbox/tests/fixtures/dns-expect/` (a zone after a move to
192.0.2.10, with 198.51.100.7 the old server):

```text
$ python toolbox/components/dns-expect.py --expect dns.expect --local-mail local-mail.txt --local-mx-names mail.example.org dns.txt --format text
ok            example.org NS  expected *  seen ns1.example.net, ns2.example.net  2 record(s).
ok            example.org A  expected 192.0.2.10  seen 192.0.2.10  as expected.
ok            www.example.org CNAME  expected example.org  seen example.org  as expected.
ok            www.example.org A  expected 192.0.2.10  seen 192.0.2.10  as expected (through CNAME example.org).
differs       shop.example.org A  expected 192.0.2.10  seen 198.51.100.7  A is 198.51.100.7, not 192.0.2.10.
ok            blog.example.org A  expected 192.0.2.10  seen 192.0.2.10  as expected.
unexpected    blog.example.org A  expected -  seen 198.51.100.7  198.51.100.7 is not in the expectations for blog.example.org A.
ok            old.example.org A  expected !  seen -  no A record, as expected.
missing       api.example.org AAAA  expected 2001:db8::10  seen -  no AAAA record at api.example.org.
not-asked     ftp.example.org A  expected 192.0.2.10  seen -  no question for ftp.example.org A in the input: not collected, so not checked.
ok            example.org MX  expected mail.example.org  seen 10 mail.example.org  as expected.
ok            example.org TXT  expected v=spf1 mx -all  seen v=spf1 mx -all  as expected.
ok            _dmarc.example.org TXT  expected v=DMARC1; p=reject;*  seen v=DMARC1; p=reject; rua=mailto:dmarc@example.org  as expected.
mail-mismatch example.com MX  expected mail.example.org  seen 10 mx1.mail-provider.example.net, 20 mx2.mail-provider.example.net  this box delivers mail for it, but its MX points elsewhere: mail sent from this box to it stays here, unread. Remove the domain here, or point its MX here.
mail-mismatch example.net MX  expected mail.example.org  seen 10 mail.example.org  its MX points here, but this box does not deliver mail for it: its mail is refused or relayed.
6 problem(s) (12 expectation(s), 14 answer record(s) read)
$ echo $?
1
```

The last line is on standard error, always: a clean run says `nothing found (...)`.

## What it touches

- Reads: the files you name, or standard input. Changes nothing.
- Calls: nothing (you run `dig` yourself). No network.
- Never reads environment variables.

## Exit codes

`0` every expectation holds, `1` one does not, `2` bad command line (`--local-mail` without
`--local-mx-names`), `4` bad input: a file that can't be read, a line that is neither a `dig` answer
nor a comment, an expectation that is not `NAME TYPE VALUE` (then nothing was checked).

## Limits

- It reads answers, it does not resolve. A name you did not ask about is `missing` (or `not-asked`
  with `+question`), never looked up.
- One nameserver's answers at a time: run it once per delegated nameserver to see if they agree.
- `dig +noall +answer` hides NXDOMAIN and SERVFAIL; both show as `missing`. Run the query without
  `+noall` to see the status.
- A domain hosted for mail with no MX at all is reported, though mail then goes to its A record: if
  that is this box on purpose, add an MX that says so.
