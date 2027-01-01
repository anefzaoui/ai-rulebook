<sub>[Toolbox](../README.md) › Servers</sub>

# listen-audit

**What a host exposes that nobody allowed, and what is allowed but not listening: its listening
sockets against an allow file, port by port, with Docker's published ports checked too.**

## Why it exists

Three things went wrong on real servers. A vendor's compose file published a database on every
interface. A "safe" localhost default for Docker hid a port an app needed public, and the app looked
down. And a host firewall that allowed only SSH and the web did not stop either of them: ports
Docker publishes go through Docker's own rules before the firewall's input chain sees them. The
firewall's rules say what should be reachable; only the sockets say what is. This piece compares the
sockets with a list someone wrote down, and Docker's compose and daemon settings with the same list.

## Usage

```text
python toolbox/components/host-inventory.py --label host-a --only sockets | python toolbox/components/listen-audit.py --allow FILE
python toolbox/components/listen-audit.py --ss FILE --allow FILE [--daemon-json FILE] [--compose-json FILE] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `--allow FILE` | The allow file (required): one line per port or range, `PORT/PROTO SCOPE PURPOSE`. Blank lines and `#` comments are skipped. |
| `--ss FILE` | Read sockets from the text `ss -ltnupH` prints (`-` for standard input). Without it, sockets are read from records on standard input. |
| `--label NAME` | With records of several hosts on standard input, the [host-inventory](host-inventory.md) label to audit. Several hosts without it: exit `4`. |
| `--daemon-json FILE` | Docker's `/etc/docker/daemon.json`. Its `"ip"` is where a published port with no host ip binds; missing means every interface. |
| `--compose-json FILE` | `docker compose config --format json`: every port each service publishes. |
| `--format` | `jsonl` (default): one record per finding. `text`: `finding: address:port/proto process  why`. |

The allow file:

```text
# PORT/PROTO  SCOPE     PURPOSE
22/tcp        public    ssh
80/tcp        public    web
3306/tcp      loopback  database, local apps only
51820/udp     private   VPN between our servers
60000-61000/udp public  mosh
```

A scope is the furthest a port may reach: `loopback` (this host only) < `private` (10/8, 172.16/12,
192.168/16, 100.64/10, link-local, IPv6 `fc00::/7` and `fe80::/10`) < `public` (any other address,
and the wildcards `0.0.0.0`, `::` and `*`, which mean every interface).

Sockets on standard input are records of kind `sockets` in any of three shapes:
[host-inventory](host-inventory.md)'s `{"label", "kind", "key": "tcp 0.0.0.0:443", "value": "nginx"}`,
one socket per record `{"proto", "addr", "port", "process"}`, or a record with a `"sockets"` list of
those. Records of other kinds are skipped, so a whole inventory can be piped in.

## What it reports

Each record: `proto`, `addr`, `port`, `process`, `scope`, `allowed` (the allow line's scope, `null`
when none lists the port), `purpose` (from the allow line), `finding` and `why`.

| Finding | When |
|---|---|
| `unexpected-listener` | A socket beyond loopback on a port no allow line lists. |
| `wider-than-allowed` | A socket that reaches further than its allow line says: a loopback-only database on `0.0.0.0` or `::`. |
| `allowed-not-listening` | An allow line with no socket at all on its port (or range). |
| `narrower-than-allowed` | An allow line whose port listens, but not as far as it should: a public app on `127.0.0.1` only. |
| `compose-all-interfaces` | A port a compose service publishes on every interface (no host ip while Docker's default is every interface, or an explicit `0.0.0.0`) or on a public address, while no allow line allows it public. |
| `compose-narrower-than-allowed` | A published port with no host ip that Docker's default bind address keeps narrower than its allow line wants. |

Sockets on loopback that no allow line lists are not findings: nothing outside the host reaches
them. A `docker-proxy` socket says so in its `why`: the port is Docker's, not filtered by the host
firewall. The same socket seen twice (two `ss` lines, one per worker) is one finding.

## Examples

Real output, on the fixture host in `toolbox/tests/fixtures/listen-audit/` (documentation
addresses):

```text
$ python toolbox/components/listen-audit.py --ss ss.txt --allow allow.txt --daemon-json daemon.json --compose-json compose.json --format text
unexpected-listener: 0.0.0.0:5432/tcp docker-proxy  listens beyond this host (public) and no allow line lists it. docker-proxy: a port Docker publishes, which the host firewall does not filter.
allowed-not-listening: -:443/tcp  allow line 4 lists 443/tcp; nothing listens on it.
narrower-than-allowed: 127.0.0.1:8080/tcp docker-proxy  allow line 7 wants it public; it listens only on loopback addresses.
compose-all-interfaces: 0.0.0.0:5432/tcp compose:db  has no host ip, and Docker's default bind address is 0.0.0.0; no allow line lists it. Published ports bypass the host firewall: give it a host ip (127.0.0.1:PORT:PORT).
4 finding(s) (9 socket(s), 7 allow line(s), 3 compose port(s) checked)
$ echo $?
1
```

```text
$ python toolbox/components/listen-audit.py --ss ss.txt --allow allow.txt
{"proto": "tcp", "addr": "0.0.0.0", "port": 5432, "process": "docker-proxy", "scope": "public", "allowed": null, "purpose": null, "finding": "unexpected-listener", "why": "listens beyond this host (public) and no allow line lists it. docker-proxy: a port Docker publishes, which the host firewall does not filter."}
...
```

On the server itself, read-only:

```text
ss -ltnupH > ss.txt
docker compose -f /srv/app/compose.yaml config --format json > compose.json
python3 -I listen-audit.py --ss ss.txt --allow allow.txt --daemon-json /etc/docker/daemon.json --compose-json compose.json --format text
```

## What it touches

- Reads: standard input, or the files you name. Changes nothing.
- Calls: nothing (you run `ss` and `docker compose config` yourself). No network.
- Never reads environment variables. Process ids and command lines in `ss` output are dropped; only
  program names are kept.

## Exit codes

`0` nothing found, `1` a finding, `2` bad command line, `4` bad input: a line of the allow file,
the `ss` text, a record or a JSON file can't be read (then nothing was checked).

## Limits

- It sees what listens now. A service that is down, or a port Docker publishes with
  `"userland-proxy": false` (no `docker-proxy` socket), is not a socket: give `--compose-json` for
  those.
- `ss` without root shows no program names; the scopes and findings are the same.
- A wildcard on IPv6 (`::`) is treated as every interface, IPv4 included, as Linux does by default.
- It does not read the firewall. A public socket behind a firewall rule that drops it is still a
  finding: say so in the allow file, or close the socket.
- Documentation ranges (`192.0.2.0/24`, `2001:db8::/32`) count as public, as on a real host they
  would be someone else's.
