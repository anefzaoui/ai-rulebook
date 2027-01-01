<sub>[Toolbox](../README.md) › Flows</sub>

# cutover

**A server cutover, one domain at a time: each domain moves to its next step only on evidence
(inventories, forced-resolution answers, DNS answers, outside probes), the owner gets his exact DNS
records per DNS host once a domain is ready to switch, and the flow never changes DNS, never starts
or stops anything and never connects anywhere. A dry run unless you add `--apply`.**

## Why it exists

Cutovers went wrong in the same few ways. The owner flipped DNS while the new side's apps were
still stopped, and visitors got errors for minutes. An app left stopped "until DNS moves" served
errors for weeks after DNS moved, because nobody started it once it had. Old containers kept an
always-restart policy: stopped, they looked moved, and the next reboot of the old server would have
revived the old versions. Seven sites still pointed at a server that later died. And the owner
changes DNS himself, at several providers, from exact lists: a record written from memory or a
half-done list is the next incident.

So each domain carries its own step and the evidence that moved it there. Its DNS records are shown
only once the new side has answered for every name with forced resolution. An early switch is an
alert. And "stopped" on the old side is not enough: it must be disabled at boot too.

## The steps

| Step | Moves on |
|---|---|
| `inventoried` | the domain is in the plan (every domain starts here) |
| `synced` | [parity-diff](../docs/parity-diff.md) of the old and new [host-inventory](../docs/host-inventory.md) files is clean for the domain's parity keys (each key must match items in the old inventory), or the owner accepted each listed difference (`accept`) |
| `new-side-started` | on the new inventory each service runs and starts at boot (unit active, pm2 app online **and saved**, container running with `always` or `unless-stopped`); the boot units of pm2 (`pm2-USER.service`) and docker (`docker.service`) are in the inventory; [boot-drift](../docs/boot-drift.md) checked all of them and found nothing (a "not checked" note is not clean) |
| `tested-forced` | from `--forced` files only: an **http** answer for each web name and a **STARTTLS** answer for each mail host, every answer ok and from a new address. Answers are [probe-outside](../docs/probe-outside.md) `tls`/`http` records taken with a hosts entry, `curl -sv --resolve` output (a connection counts only when curl's own `* Added NAME:PORT:ADDRESS to DNS cache` line forced that address), and [tls-chain-check](../docs/tls-chain-check.md) records with `--forced-to ADDRESS` (never alone: they carry no address and no HTTP answer) |
| `dns-switched` | every record to set is live, with no old value beside it, and every record to keep is seen unchanged. The evidence is [dns-expect](../docs/dns-expect.md) records, or dig answers that the flow reads with dns-expect against the plan's records. For A, AAAA and CNAME records to set, probe-outside `--check dns` showing only new addresses also counts. MX, TXT and NS records, and every record to keep, need dig: one that was not asked for waits as "not collected" |
| `checked-outside` | probe-outside (`--evidence`) `http` and `tls` for each web name and STARTTLS for each mail host, every answer ok and from a new address. The files must not be ones an earlier run used, nor this run's `--forced` files (each file is known by its sha256) |
| `old-side-stopped` | on the old inventory each service is stopped **and** disabled at boot: no unit running or enabled (nor a `.socket` or `.timer` that starts it), no pm2 app in the saved list, no container with a restart policy other than `no`; boot-drift clean for them |
| `done` | the same outside checks, in a run **after** the one that recorded `old-side-stopped`, from files no earlier step used; a record that carries a `time` must be later than `old-side-stopped` |

A run moves a domain as far as its evidence goes, step by step, never into `done` in the run that
reached `old-side-stopped`. **Any** answer that failed, or that came from an address that is not
new, refuses the step. One good answer never hides a bad one.

## Alerts

An alert is printed in the run that sees it and kept in the state's `flags`, once per standing
alert. `status` lists the alerting domains first, in the order below, and exits `1` while an alert
stands. `next` lists them first too.

| Alert | When |
|---|---|
| `plan-changed` | the domain's plan entry changed since its evidence was taken (addresses, labels, names, services, parity keys, records to set or keep: a fingerprint is stored with every move). The domain starts again at `inventoried` (`--apply` writes it, keeping its history), and none of its records is printed until it is tested with forced resolution again. |
| `no-history` | the state says a step, but holds no evidence for it (a hand-edited state). Treated like `plan-changed`. |
| `never-started` | DNS already points at the new server while the domain is below `new-side-started`: the app copied but never started, with visitors already sent to it. |
| `switched-early` | DNS points at the new server in a run that **started** below `tested-forced`, even if the same run brings the forced proof: the owner switched before the test. "Points at" means a probe-outside dns answer with a new address, or dns-expect `ok` on an A, AAAA, CNAME or MX record to set. |
| `keep-record-changed` | a record to keep is different, gone or has another value beside it (an MX that must stay at an outside mail provider); it also refuses `dns-switched`. |

An alert never stops a move the evidence proves. It is there so the owner knows what happened.

Records to set are the ones that change. A record that stays the same, like an unchanged MX or a
`www` CNAME to the domain, goes under keep. Otherwise, seeing it live would read as a switch.

## Usage

```text
python toolbox/flows/cutover.py --plan FILE [--state FILE] COMMAND [DOMAIN]
    [--evidence FILE ...] [--forced FILE ...] [--forced-to ADDRESS]
    [--item KIND:KEY ...] [--reason TEXT] [--hold FILE] [--log FILE] [--format jsonl|text] [--apply]
```

| Command | What it does |
|---|---|
| `plan` | Checks the plan and prints each domain's eight steps (what each needs, by name) and the owner's records grouped by DNS host: the values of the records to set read "not yet" until the domain is at `tested-forced` (give `--state` so it knows); the records to keep are shown. Changes nothing. |
| `status` | One line per domain: its step, the evidence that moved it there (and when), what blocks it (the last refusal, or what the next step needs). Alerts first. Exit `1` while an alert stands. |
| `advance` | Reads `--evidence` and `--forced` files and says what would move and why the rest would not. With `--apply`, moves them and writes the state, refusals and alerts included (so `status` and `accept` can use them). |
| `next` | The owner's next actions: per DNS host, the domains ready to switch and those whose DNS must not change yet; then, in order, each domain's action: the records to set and to leave alone, the start, stop and collect commands (a forced test for every new address). |
| `accept DOMAIN --reason TEXT [--item KIND:KEY ...]` | Records owner-accepted parity differences (default: the ones the last `advance --apply` refused `synced` on), with the reason and time. Writes only with `--apply`, and not while held. |
| `hold`, `resume` | Write or remove the hold file. While it exists, `advance` and `accept` write nothing; `advance` still shows what the evidence says. |

| Option | What it does |
|---|---|
| `--plan FILE` | The plan (below). |
| `--state FILE` | The run's state: JSON, one entry per domain (`step`, `plan` (fingerprint), `history` with each move's evidence, its files' sha256 and the plan fingerprint, `accepted`, `blocked`, `dns_seen_new`, `flags`). Readable and editable; a file of the wrong shape is refused (exit `4`). Written only with `--apply`, atomically (fsync, then rename), while holding `STATE.lock` (made with `O_EXCL`; a second `--apply` run exits `3` and writes nothing). |
| `--evidence FILE ...` | host-inventory, probe-outside and dns-expect records (JSON Lines), or dig answer lines; recognised by content. |
| `--forced FILE ...` | Files collected with forced resolution: probe-outside `tls`/`http` records, `curl -sv --resolve` output, tls-chain-check records. The only evidence `tested-forced` reads. Their DNS answers (the hosts entry) are never read as DNS. |
| `--forced-to ADDRESS` | The `--forced` tls-chain-check records were collected with `openssl s_client -connect ADDRESS:PORT -servername NAME`; without it they are not read. |
| `--hold FILE` | The hold file (default: the state file's name + `.hold`). |
| `--log FILE` | Append every event to this file too (also with `--format text`). |
| `--format` | `jsonl` (default): one event per line. `text`: lines for people. |

A file from which nothing usable is read is bad input (exit `4`, nothing moves): an empty file,
JSON no piece wrote, only probe-outside `--dry-run` records, parity-diff or boot-drift output (pass
the inventories; the flow runs those pieces), curl or tls-chain-check records given with
`--evidence`, curl connections without their `--resolve` line, or text that is neither dig answers
nor curl output. The `evidence` event names each file, its sha256, what was read and what was
ignored and why.

Events: `evidence`, `moved` / `would-move` (with the evidence and its files), `waiting` (what the
next step needs), `refused` (why, line by line), `alert`, `held`, `locked`, `state-saved`,
`dry-run`; `plan`, `domain-plan`, `records`, `plan-problem`; `status`; `dns-host`, `next`;
`accepted` / `would-accept`; `hold`, `resume`.

## The plan

```json
{
  "dns_hosts": {"registrar-a": "the registrar's DNS page", "dns-provider-b": "the DNS provider's zone editor"},
  "defaults": {"old": {"label": "host-a", "address": "198.51.100.7"},
               "new": {"label": "host-b", "address": "192.0.2.10"}},
  "parity": {"rules": ["bytes=within:2%"], "ignore": [], "map": []},
  "domains": [
    {"domain": "example.org", "dns_host": "registrar-a",
     "services": {"pm2": ["app-user/shop"], "units": ["shop-worker.service"]},
     "parity_keys": ["files:/var/www/example.org*", "rows:mysql:shop.*", "maildir:/var/vmail/example.org*"],
     "web": ["example.org", "www.example.org"], "mail": true, "mail_hosts": ["mail.example.org"],
     "records": {
       "set": [{"name": "example.org", "type": "A", "value": "192.0.2.10", "ttl": 300},
               {"name": "mail.example.org", "type": "A", "value": "192.0.2.10", "ttl": 300}],
       "keep": [{"name": "example.org", "type": "MX", "value": "10 mail.example.org"},
                {"name": "example.org", "type": "TXT", "value": "\"v=spf1 mx -all\""}]}}
  ]
}
```

| Field | What it is |
|---|---|
| `old`, `new` | Each side's `label` (the host-inventory `--label`) and `address` or `addresses` (a domain's own win over `defaults`). |
| `dns_host` | Where the domain's DNS is managed; `next` and `plan` group records by it. Listed in `dns_hosts` when that is given. |
| `services` | `pm2` (`USER/NAME`), `units` and `containers` that belong to the domain. An empty list is a plan problem; a domain with none says `"services": "none"` with a `"reason"`. |
| `parity_keys` | `KIND:GLOB` patterns over the inventory items that hold its data, as the new server names them (after `parity.map`). Empty is a plan problem; `"parity_keys": "none"` with a `"reason"` says outright there is no data. |
| `web` | Names checked over https (default: the names of its A, AAAA and CNAME records to set, without the mail hosts). |
| `mail`, `mail_hosts` | Whether it carries mail; the SMTP host names for STARTTLS (default `mail.DOMAIN`). A mail domain must list an MX to set or keep. |
| `records.set`, `records.keep` | `name`, `type` (A, AAAA, CNAME, MX, TXT, NS), `value`, `ttl` (required to set). Set: the records that change; an A or AAAA to set must be a new address. Keep: the ones that must stay. A record cannot be both. |
| `parity` | `rules`, `ignore`, `map`: passed to parity-diff as `--rule`, `--ignore`, `--map`. |

`plan` refuses (exit `4`) a plan with any problem and lists them all.

## Walkthrough

Real output, in a copy of `toolbox/tests/fixtures/cutover/` (three made-up domains moving from
host-a, 198.51.100.7, to host-b, 192.0.2.10). Every file named is in that folder; long events lines
are shortened with `...`.

`plan` shows what to set only by name until a domain is tested:

```text
$ cutover.py --plan plan.json plan --format text
...
== registrar-a (the registrar's DNS page)
  example.org: set (not yet: not tested with forced resolution)
    example.org              A      not yet (next prints it once tested-forced) 300
    mail.example.org         A      not yet (next prints it once tested-forced) 300
  keep as they are (do not touch):
    www.example.org          CNAME  example.org                        -
    example.org              MX     10 mail.example.org                -
    example.org              TXT    "v=spf1 mx -all"                   -
...
```

The inventories prove the data copied and the services started on host-b (exit `0`):

```text
$ cutover.py --plan plan.json --state state.json advance --evidence old.jsonl new.jsonl --apply
{"time": "2026-12-31T04:15:54Z", "flow": "cutover", "event": "evidence", "file": "old.jsonl", "forced": false, "sha256": "ff125a6e946c780c46fa5dfb5d15162f360efdd1753e8430e74d84d02c343a08", "read": {"inventory": 20}, "ignored": []}
...
{"time": "2026-12-31T04:15:54Z", "flow": "cutover", "event": "moved", "domain": "example.org", "step_from": "synced", "step_to": "new-side-started", "evidence": {"source": "host-inventory + boot-drift", "files": [{"path": "new.jsonl", "sha256": "52444e662af15445311cd12c537ab2891101b5e51393ca397b7fded57d5eb6dc"}], "text": "host-b: 2 service(s) running and starting at boot, boot-drift clean"}}
{"time": "2026-12-31T04:15:54Z", "flow": "cutover", "event": "waiting", "domain": "example.org", "step": "tested-forced", "needs": ["--forced files: an http answer for example.org, www.example.org; a STARTTLS answer for mail.example.org, every answer ok and from 192.0.2.10 (probe-outside with a hosts entry, curl -sv --resolve)"]}
...
{"time": "2026-12-31T04:15:54Z", "flow": "cutover", "event": "state-saved", "path": "state.json", "steps": {"example.org": "new-side-started", "example.com": "new-side-started", "example.net": "new-side-started"}}
```

Forced resolution: probe-outside with a hosts entry for example.org's names, and
`curl -sv --resolve` for example.net:

```text
$ cutover.py --plan plan.json --state state.json advance --forced forced-example.org.jsonl curl-example.net.txt --apply --format text
moved example.org: new-side-started -> tested-forced  (example.org, www.example.org, mail.example.org answered from 192.0.2.10)
waiting example.org: dns-switched needs the owner's records live at registrar-a: dig +noall +question +answer answers at the delegated nameservers for every record to set and to keep (read with dns-expect); probe-outside --check dns covers only A, AAAA and CNAME
waiting example.com: tested-forced needs --forced files: an http answer for example.com, www.example.com, every answer ok and from 192.0.2.10 (probe-outside with a hosts entry, curl -sv --resolve)
moved example.net: new-side-started -> tested-forced  (example.net answered from 192.0.2.10)
waiting example.net: dns-switched needs the owner's records live at registrar-a: dig +noall +question +answer answers at the delegated nameservers for every record to set and to keep (read with dns-expect), or probe-outside --check dns --expect-ip 192.0.2.10
```

The owner set example.org's records; dig answers from the delegated nameservers prove them and the
records to keep. But example.com's name already resolves to the new server, and its new side was
never tested (exit `1`):

```text
$ cutover.py --plan plan.json --state state.json advance --evidence dns-example.org.txt dns-probe-example.com.jsonl --apply --format text
moved example.org: tested-forced -> dns-switched  (2 record(s) live as planned at registrar-a, 3 kept)
waiting example.org: checked-outside needs probe-outside (new files) http and tls for example.org, www.example.org; a STARTTLS answer for mail.example.org, every answer ok and from 192.0.2.10
ALERT example.com: switched-early: DNS already points at the new server, and the run started before the forced test (step new-side-started): test it now; switch back if it fails.
waiting example.com: tested-forced needs --forced files: an http answer for example.com, www.example.com, every answer ok and from 192.0.2.10 (probe-outside with a hosts entry, curl -sv --resolve)
waiting example.net: dns-switched needs the owner's records live at registrar-a: dig +noall +question +answer answers at the delegated nameservers for every record to set and to keep (read with dns-expect), or probe-outside --check dns --expect-ip 192.0.2.10
```

`status` puts the alert first (exit `1`):

```text
$ cutover.py --plan plan.json --state state.json status --format text
ALERT switched-early: example.com      new-side-started  evidence: host-b: 1 service(s) running and starting at boot, boot-drift clean (2026-12-31T04:15:54Z)
    blocks: tested-forced needs --forced files: an http answer for example.com, www.example.com, every answer ok and from 192.0.2.10 (probe-outside with a hosts entry, curl -sv --resolve)
example.org      dns-switched      evidence: 2 record(s) live as planned at registrar-a, 3 kept (2026-12-31T04:15:55Z)
    blocks: checked-outside needs probe-outside (new files) http and tls for example.org, www.example.org; a STARTTLS answer for mail.example.org, every answer ok and from 192.0.2.10
example.net      tested-forced     evidence: example.net answered from 192.0.2.10 (2026-12-31T04:15:55Z)
    blocks: dns-switched needs the owner's records live at registrar-a: dig +noall +question +answer answers at the delegated nameservers for every record to set and to keep (read with dns-expect), or probe-outside --check dns --expect-ip 192.0.2.10
```

`next` gives the owner his list. Only example.net is ready to switch, so only its records appear
(exit `0`):

```text
$ cutover.py --plan plan.json --state state.json next --format text
This flow changes nothing: the owner changes DNS; people start and stop services.

DNS, by host:
== dns-provider-b (the DNS provider's zone editor): ready to switch: none; do not change yet: example.com
== registrar-a (the registrar's DNS page): ready to switch: example.net; do not change yet: none

In this order:

1. example.com (new-side-started): ALERT switched-early. Test the new side with forced resolution to 192.0.2.10; pass the files with --forced
   DNS: do not change example.com at dns-provider-b yet (not tested with forced resolution).
     curl -sv --resolve example.com:443:192.0.2.10 https://example.com/ -o /dev/null > curl-example.com-192.0.2.10.txt 2>&1
     curl -sv --resolve www.example.com:443:192.0.2.10 https://www.example.com/ -o /dev/null > curl-www.example.com-192.0.2.10.txt 2>&1

2. example.org (dns-switched): check it from outside
     probe-outside.py --target https://example.org/ --target https://www.example.org/ --target smtp://mail.example.org:25 > outside-$(date +%Y%m%d-%H%M).jsonl

3. example.net (tested-forced): READY TO SWITCH: set its records at registrar-a
   At registrar-a, set exactly:
     example.net              A      192.0.2.10                         300
   Then collect the answers at the delegated nameservers and run advance with them:
     dig +noall +question +answer @<its delegated nameserver> example.net A >> dns.txt
```

The outside probe moves example.org on; with the old side's inventory showing its services stopped
and disabled, it reaches `old-side-stopped`, and `done` waits for a later run:

```text
$ cutover.py --plan plan.json --state state.json advance --evidence outside-example.org.jsonl --apply --format text
moved example.org: dns-switched -> checked-outside  (http and tls, STARTTLS ok from 192.0.2.10)
...
$ cutover.py --plan plan.json --state state.json advance --evidence old-stopped.jsonl outside-again-example.org.jsonl --apply --format text
moved example.org: checked-outside -> old-side-stopped  (host-a: its services stopped and disabled at boot)
waiting example.org: done needs probe-outside again in a later run, once old-side-stopped is recorded: the sites must still answer with the old side stopped
...
```

The probe file that proved `checked-outside` cannot prove `done` (exit `1`), and a new one can
(exit `0`):

```text
$ cutover.py --plan plan.json --state state.json advance --evidence outside-example.org.jsonl --format text
refused example.org: done
    outside-example.org.jsonl: the same file was already evidence for checked-outside (sha256 e0a9c40eae21): probe again
...
$ cutover.py --plan plan.json --state state.json advance --evidence outside-again-example.org.jsonl --apply --format text
moved example.org: old-side-stopped -> done  (http and tls, STARTTLS ok from 192.0.2.10)
...
```

On the old side, `old-enabled.jsonl` has the blog's container stopped but kept on `always`. For a
domain at `checked-outside`, that is refused with
`container blog-web: exited, but restart policy always: a reboot revives it (docker update --restart=no blog-web, or docker rm blog-web)`
(the tests run it).

## What it touches

- Reads: the plan, the state and the evidence files.
- Changes, only with `--apply`: the state file (`advance`, `accept`), and `STATE.lock` while
  writing it. `hold` and `resume` write or remove the hold file; `--log` appends to the log file.
  Never DNS, never a server.
- Calls: parity-diff, boot-drift and dns-expect, and nothing else (one function starts programs,
  and it refuses any other name). They are read-only and use no network. The flow gives them
  temporary copies of the inventories, and the plan's records as an expectations file, and removes
  both afterwards. It never runs probe-outside: you run that by name and pass its records. No
  network, no ssh.

## Exit codes

| Code | `advance` | other commands |
|---|---|---|
| `0` | every domain with evidence for its next step moved (or would) | done; `status`: no alert stands |
| `1` | an alert, or evidence that refused a step (also while held) | `status`: an alert stands; `accept`: the domain is past `synced` |
| `2` | bad command line (no `--state`, no evidence files, a domain not in the plan) | the same; `accept` without `--reason` |
| `3` | nothing moved yet; held with no alert and no refusal; another `--apply` run holds `STATE.lock` | `accept --apply` while held or locked |
| `4` | bad input: a plan with problems, a state of the wrong shape, an unreadable or unusable evidence file, two inventories of one server in one run, a piece that failed | the same |

## Limits

- It knows what the files say, when they were collected. probe-outside records carry no time, so
  "later" is proven by a different file (its sha256), not by a clock; a record with a `time` field
  is checked against `old-side-stopped`.
- probe-outside's dns check goes through the resolver of the machine it runs on, with its cache and
  hosts file. A hosts entry left behind after a forced test makes a name look switched. Pass forced
  runs with `--forced`, and prefer dig answers at the delegated nameservers for `dns-switched`.
- dig answers collected without `+question` make a record not asked for look missing (refused);
  with it, the record waits as not collected. Collect with `+noall +question +answer`.
- A CNAME to set is also satisfied by a probe-outside dns answer that resolves only to new
  addresses, whatever the CNAME's target.
- `curl -k` that passed verification is not detected as `-k` (only a failed verification is);
  that is harmless, since the certificate was valid.
- Accepting a difference is by item (`KIND:KEY`): a later, larger difference on the same item stays
  accepted. Look at `status` before accepting.
- After a plan change the domain starts again from `inventoried`, whatever changed. The simplest
  sound choice: re-collecting is cheap, and trusting old evidence is not.
- Starting and stopping are checked from the inventories' states (running, enabled, saved, restart
  policy), not by a reboot; see [boot-drift](../docs/boot-drift.md#limits).
