#!/usr/bin/env python3
"""cutover: a domain-by-domain server cutover that advances each domain only on evidence, prints
the owner's next exact DNS records, and never changes DNS or any server itself.

What it does
  A plan file (--plan, JSON) lists the domains that move from an old server to a new one: for each,
  both addresses, the services that belong to it (pm2 apps, systemd units, containers), its parity
  keys (the inventory items that hold its data), whether it carries mail, and the exact DNS records
  the owner must set (the ones that change) and must keep. A state file (--state, JSON) holds each
  domain's step, the evidence that moved it there (with each file's sha256) and a fingerprint of
  the domain's plan entry. The steps, in order:
    inventoried       the domain is in the plan (where every domain starts)
    synced            parity-diff of the OLD and NEW host-inventory files is clean for the domain's
                      parity keys (each key matches items in the OLD inventory), or the owner
                      accepted each listed difference (accept)
    new-side-started  on the NEW inventory each of its services runs and starts at boot (unit
                      active, pm2 app online and saved, container running with a restart policy, the
                      pm2 and docker boot units recorded), and boot-drift checked them all, clean
    tested-forced     from --forced files only: an http answer for each web name and a STARTTLS
                      answer for each mail host, every answer ok and from a NEW address. Answers are
                      probe-outside tls/http records (run with a hosts entry), `curl -sv --resolve`
                      output (only a connection curl's "Added NAME:PORT:ADDRESS" line forced), and
                      tls-chain-check records with --forced-to (never alone: beside an http answer)
    dns-switched      the owner switched DNS: every record to set is live (dns-expect records or dig
                      answers, read with dns-expect against the plan; for A, AAAA and CNAME also
                      probe-outside --check dns on NEW addresses only), no old value beside it, and
                      every record to keep seen unchanged; MX, TXT, NS and records to keep need dig
    checked-outside   probe-outside (--evidence) http and tls for each web name and STARTTLS for each
                      mail host, every answer ok and from a NEW address, from files no earlier run
                      used and that are not this run's --forced files
    old-side-stopped  on the OLD inventory each of its services is stopped AND disabled at boot (no
                      unit running or enabled, no socket or timer left to start it, no pm2 app
                      saved, no container with a restart policy other than "no"), and boot-drift
                      checked them, clean
    done              the checked-outside probes again, in a run after old-side-stopped, from files
                      no earlier step used (and, for records that carry a time, taken after it)
  A domain moves only to its next step, only on that step's evidence; several steps in one run when
  the evidence for each is there (never into done in the run that reached old-side-stopped).

  Rules
    - DNS is shown "ready to switch" (next) only once a domain is at tested-forced; plan prints the
      values of the records to set only then, "not yet" before.
    - DNS on the new address in a run that started below tested-forced is an ALERT (switched-early);
      below new-side-started at the end of the run it is the worse ALERT never-started (the app
      copied but never started, now serving errors). A record to keep that changed is the ALERT
      keep-record-changed. An edited plan entry is the ALERT plan-changed: the domain starts again at
      inventoried (its history kept) and no record of it is printed until it is tested again. A step
      with no recorded evidence (a state edited by hand) is the ALERT no-history, and is treated the
      same. Alerts come first in status and next, and make status exit 1.
    - old-side-stopped needs disabled at boot, not only stopped: a stopped container with an
      "always" policy, or a stopped unit that is still enabled, comes back at the next reboot.
    - Any answer that failed, or came from an address that is not new, refuses the step.
    - The flow only reads files and runs read-only pieces. It never starts, stops, enables or
      disables anything, never changes DNS, never connects anywhere: it prints what people do.

Why
  The owner flipped DNS while the new side's apps were still stopped: visitors got errors for
  minutes. An app left stopped "until DNS moves" served errors for weeks after DNS moved. Old
  containers kept an always-restart policy and would have revived the old versions at a reboot.
  Seven sites still pointed at a server that later died. The owner changes DNS himself, from exact
  per-provider lists. Each of these is a rule or an output here.

Usage
  cutover.py --plan cutover.json plan --format text
  cutover.py --plan cutover.json --state cutover.state.json advance --evidence old.jsonl new.jsonl
  cutover.py --plan cutover.json --state cutover.state.json advance --evidence old.jsonl new.jsonl --apply
  cutover.py --plan cutover.json --state cutover.state.json advance --forced forced.jsonl curl-example.net.txt --apply
  cutover.py --plan cutover.json --state cutover.state.json advance --evidence dns.txt outside.jsonl --apply
  cutover.py --plan cutover.json --state cutover.state.json status --format text
  cutover.py --plan cutover.json --state cutover.state.json next --format text
  cutover.py --plan cutover.json --state cutover.state.json accept example.org --item rows:mysql:shop.sessions --reason "sessions are rebuilt" --apply
  cutover.py --state cutover.state.json hold          (resume removes the hold file)

Commands
  plan      check the plan; print each domain's steps (what evidence each needs) and the owner's
            records grouped by DNS host (values "not yet" until tested-forced; --state to know).
  status    one line per domain: its step, the evidence that moved it, what blocks it; alerts first.
  advance   read --evidence and --forced files; dry run: what would move and why the rest would
            not; with --apply, move the domains and write the state (also each refusal, for status).
  next      the owner's next actions in order: the records to set per DNS host (ready domains
            only), the records to leave alone, the domains whose DNS must not change yet, and what
            to start, stop or collect.
  accept    DOMAIN --reason TEXT [--item KIND:KEY ...]: record owner-accepted parity differences
            (default: the ones the last advance --apply listed). Only with --apply; not while held.
  hold      write the hold file: advance and accept write nothing while it exists. resume removes it.

Evidence files, recognised by their content
  --evidence: host-inventory records (by "label"), probe-outside records, dns-expect records (JSON
  Lines), dig answer lines (read with dns-expect against the plan's records).
  --forced (collected with forced resolution): probe-outside tls and http records,
  `curl -sv --resolve NAME:443:ADDRESS https://NAME/ 2>&1` output, tls-chain-check records (with
  --forced-to). Their DNS answers are the hosts entry, not DNS, and are never read.
  parity-diff and boot-drift outputs are not read (pass the inventories: the flow runs them).
  A file from which nothing usable is read (empty, unrecognised, only dry-run or ignored records)
  is bad input: exit 4, nothing moves.

Options
  --plan FILE       the plan (JSON; see the page for its fields).
  --state FILE      the run's state (JSON); written only with --apply, under STATE.lock.
  --evidence FILE...  advance: the files to read.
  --forced FILE...  advance: files collected with forced resolution (only for tested-forced).
  --forced-to ADDR  advance: the --forced tls-chain-check records were collected with
                    `openssl s_client -connect ADDR:PORT -servername NAME`.
  --item KIND:KEY   accept: a difference to accept (repeat).   --reason TEXT  accept: why (required).
  --hold FILE       the hold file (default: the state file's name + ".hold").
  --log FILE        append each event to this file too.
  --format          jsonl (default): one event per line; text: for people.
  --apply           advance and accept: write the state. Without it nothing is written.

Reads: the plan, the state and the evidence files. Changes (only with --apply): the state file and,
while writing it, STATE.lock; hold and resume: the hold file; --log: the log file. Never DNS, never
a server.
Calls: parity-diff, boot-drift and dns-expect (read-only, no network), and nothing else. Never
probe-outside: you run that by name, and pass its records. No network, no ssh.
Exit codes: 0 done (advance: every domain with evidence for its next step moved); 1 an alert, or
evidence that refused a step (also while held); 2 bad command line; 3 nothing to move yet, held
with nothing refused, or another --apply run holds the lock; 4 bad input (a plan with problems, a
state of the wrong shape, an unreadable or unusable evidence file, a piece that failed).
"""
import fnmatch
import hashlib
import ipaddress
import json
import os
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "components"))
from lib import common, flow  # noqa: E402

FLOW = "cutover"
COMPONENTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "components")
PIECES = ("parity-diff", "boot-drift", "dns-expect")      # the only programs this flow runs
STEPS = ("inventoried", "synced", "new-side-started", "tested-forced", "dns-switched", "checked-outside",
         "old-side-stopped", "done")
COMMANDS = ("plan", "status", "advance", "next", "accept", "hold", "resume")
DNS_TYPES = ("A", "AAAA", "CNAME", "MX", "TXT", "NS")
ADDRESS_TYPES = ("A", "AAAA", "CNAME")
SWITCH_TYPES = ("A", "AAAA", "CNAME", "MX")     # a record to set of these types, live: DNS was switched
SERVICE_KINDS = ("pm2", "units", "containers")
HOSTNAME = re.compile(r"^(?=.{1,253}$)([a-z0-9_]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}$")
CURL_ADDED = re.compile(r"^\*\s+Added (\S+):(\d+):(\S+) to DNS cache")
CURL_CONNECTED = re.compile(r"^\*\s+Connected to (\S+) \(([^)]+)\) port (\d+)")
CURL_STATUS = re.compile(r"^< HTTP/[0-9.]+ (\d{3})")
ANSWER_WORDS = {"http": "http answer", "tls": "tls answer", "starttls": "STARTTLS answer (smtp://NAME:25)"}


def step_index(step):
    return STEPS.index(step)


def next_step(step):
    index = step_index(step)
    return STEPS[index + 1] if index + 1 < len(STEPS) else None


def run_piece(name, args, stdin_text=None):
    """Run one of PIECES with this Python; (exit code, stdout, stderr). Refuses any other program.
    A piece's "no" is an exit code, not an error; its failure (2 or 4) is."""
    if name not in PIECES:
        raise common.ToolError(f"cutover runs only {', '.join(PIECES)}, not {name}")
    argv = [sys.executable, "-I", os.path.join(COMPONENTS, name + ".py")] + list(args)
    done = subprocess.run(argv, input=stdin_text, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=False)
    if done.returncode in (common.USAGE, common.FAILED):
        raise common.ToolError(f"{name} failed: {done.stderr.strip() or 'exit code ' + str(done.returncode)}")
    return done.returncode, done.stdout, done.stderr


# ---------------------------------------------------------------- the plan


def norm_name(text):
    return str(text or "").strip().lower().rstrip(".")


def norm_value(kind, value):
    """A record's value as dns-expect compares it: canonical addresses, names without case or dot."""
    text = " ".join(str(value).split())
    if kind in ("A", "AAAA"):
        try:
            return str(ipaddress.ip_address(text))
        except ValueError:
            return text
    if kind in ("CNAME", "NS"):
        return norm_name(text)
    if kind == "MX":
        parts = text.split()
        if len(parts) == 2 and parts[0].isdigit():
            return f"{int(parts[0])} {norm_name(parts[1])}"
        return norm_name(text)
    return re.sub(r'"\s*"', "", text).strip('"')       # TXT: strings joined, as DNS joins them


def check_records(items, domain, where, need_ttl):
    """([record], [problem]) for a list of {name, type, value, ttl}."""
    records, problems = [], []
    if not isinstance(items, list):
        return [], [f"records.{where} must be a list"]
    for number, item in enumerate(items, 1):
        if not isinstance(item, dict):
            problems.append(f"records.{where} #{number} is not an object")
            continue
        name, kind = norm_name(item.get("name")), str(item.get("type", "")).upper()
        value, ttl = item.get("value"), item.get("ttl")
        label = f"records.{where} {name or '#' + str(number)} {kind}"
        if name != domain and not name.endswith("." + domain):
            problems.append(f"{label}: the name is not in {domain}")
        if kind not in DNS_TYPES:
            problems.append(f"{label}: type must be one of {', '.join(DNS_TYPES)}")
        if not isinstance(value, str) or not value.strip():
            problems.append(f"{label}: needs a value")
            continue
        if (need_ttl or ttl is not None) and (not isinstance(ttl, int) or isinstance(ttl, bool) or ttl <= 0):
            problems.append(f"{label}: needs a TTL in seconds")
        records.append({"name": name, "type": kind, "value": value.strip(), "ttl": ttl,
                        "match": norm_value(kind, value)})
    return records, problems


def check_side(which, entry, defaults):
    """The old or new side: {"label", "addresses"} and the problems."""
    own, merged = entry.get(which) or {}, dict(defaults.get(which) or {})
    merged.update(own)
    # The domain's own address or addresses win over the defaults' (either spelling).
    source = own if ("address" in own or "addresses" in own) else merged
    addresses = source.get("address", source.get("addresses"))
    addresses = [addresses] if isinstance(addresses, str) else list(addresses or [])
    side, problems = {"label": merged.get("label"), "addresses": []}, []
    for address in addresses:
        try:
            side["addresses"].append(str(ipaddress.ip_address(address)))
        except ValueError:
            problems.append(f"{which} address {address!r} is not an IP address")
    if not addresses:
        problems.append(f'"{which}" needs an address')
    if not isinstance(side["label"], str) or not side["label"]:
        problems.append(f'"{which}" needs the "label" its host-inventory records carry')
    return side, problems


def stated_none(entry, field):
    """Whether the entry says outright that it has no `field` ("none" with a "reason")."""
    return entry.get(field) == "none" and isinstance(entry.get("reason"), str) and bool(entry["reason"].strip())


def check_services(entry):
    services = entry.get("services")
    if stated_none(entry, "services"):
        return {kind: [] for kind in SERVICE_KINDS}, []
    if not isinstance(services, dict) or set(services) - set(SERVICE_KINDS):
        return {kind: [] for kind in SERVICE_KINDS}, [f'"services" holds only {", ".join(SERVICE_KINDS)} lists '
                                                     '(or "none" with a "reason")']
    found = {kind: [str(name) for name in services.get(kind) or []] for kind in SERVICE_KINDS}
    problems = [f"pm2 app {app!r} must be USER/NAME" for app in found["pm2"] if "/" not in app]
    if not any(found.values()):
        problems.append('"services" lists nothing: list them, or write "services": "none" with a "reason"')
    return found, problems


def check_keys(entry, name):
    keys = entry.get("parity_keys")
    if stated_none(entry, "parity_keys"):
        return [], []
    if not isinstance(keys, list) or not keys:
        return [], ['"parity_keys" lists nothing: list the items that hold its data, or write '
                    '"parity_keys": "none" with a "reason"']
    return list(keys), [f"parity key {key!r} must be KIND:GLOB (files:/var/www/{name}*)" for key in keys
                        if not isinstance(key, str) or ":" not in key]


def check_domain(entry, defaults):
    """One plan entry -> (domain, problems)."""
    name = norm_name(entry.get("domain"))
    problems = [] if HOSTNAME.match(name) else ['"domain" must be a host name']
    old, more = check_side("old", entry, defaults)
    problems += more
    new, more = check_side("new", entry, defaults)
    problems += more
    if set(old["addresses"]) & set(new["addresses"]):
        problems.append("old and new share an address")
    services, more = check_services(entry)
    problems += more
    keys, more = check_keys(entry, name)
    problems += more
    mail = bool(entry.get("mail"))
    mail_hosts = [norm_name(host) for host in entry.get("mail_hosts") or ([f"mail.{name}"] if mail else [])]
    records = entry.get("records") or {}
    to_set, more = check_records(records.get("set", []), name, "set", need_ttl=True)
    problems += more
    to_keep, more = check_records(records.get("keep", []), name, "keep", need_ttl=False)
    problems += more
    if not to_set:
        problems.append("records.set lists nothing for the owner to set")
    for record in to_set:
        if record["type"] in ("A", "AAAA") and record["match"] not in new["addresses"]:
            problems.append(f"records.set {record['name']} {record['type']} {record['value']} is not a new address")
    for record in to_keep:
        if any((r["name"], r["type"]) == (record["name"], record["type"]) for r in to_set):
            problems.append(f"{record['name']} {record['type']} is both to set and to keep")
    if mail and not any(r["type"] == "MX" for r in to_set + to_keep):
        problems.append("carries mail, but lists no MX record to set or to keep")
    default_web = [r["name"] for r in to_set if r["type"] in ADDRESS_TYPES and r["name"] not in mail_hosts]
    web = [norm_name(host) for host in entry.get("web") or dict.fromkeys(default_web)]
    dns_host = entry.get("dns_host", defaults.get("dns_host"))
    if not isinstance(dns_host, str) or not dns_host:
        problems.append('"dns_host" must name where its DNS is managed')
    domain = {"domain": name, "dns_host": dns_host, "old": old, "new": new, "services": services,
              "services_none": stated_none(entry, "services"), "parity_keys": keys,
              "parity_none": stated_none(entry, "parity_keys"), "reason": entry.get("reason"),
              "mail": mail, "mail_hosts": mail_hosts if mail else [], "web": web, "set": to_set, "keep": to_keep}
    domain["fingerprint"] = fingerprint(domain)
    return domain, problems


def fingerprint(domain):
    """What the domain's evidence was about: if any of it changes, the evidence no longer applies."""
    fields = ("domain", "old", "new", "services", "services_none", "parity_keys", "parity_none", "mail",
              "mail_hosts", "web")
    data = {field: domain[field] for field in fields}
    data["set"] = [[r["name"], r["type"], r["match"], r["ttl"]] for r in domain["set"]]
    data["keep"] = [[r["name"], r["type"], r["match"]] for r in domain["keep"]]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def check_plan(raw):
    """(plan, domains, problems): the plan's settings, its domains, everything wrong with it."""
    if not isinstance(raw, dict) or not isinstance(raw.get("domains"), list) or not raw["domains"]:
        return {}, [], ['the plan needs a non-empty "domains" list']
    defaults, problems, domains, seen = raw.get("defaults") or {}, [], [], set()
    for number, entry in enumerate(raw["domains"], 1):
        if not isinstance(entry, dict):
            problems.append(f"domain #{number} is not an object")
            continue
        domain, mine = check_domain(entry, defaults)
        label = domain["domain"] or f"#{number}"
        problems += [f"{label}: {problem}" for problem in mine]
        if domain["domain"] in seen:
            problems.append(f"{label}: listed twice")
        seen.add(domain["domain"])
        domains.append(domain)
    hosts = raw.get("dns_hosts") or {}
    if not isinstance(hosts, dict):
        problems.append('"dns_hosts" must map each DNS host to what it is')
        hosts = {}
    for domain in domains:
        if hosts and domain["dns_host"] not in hosts:
            problems.append(f"{domain['domain']}: dns_host {domain['dns_host']!r} is not in dns_hosts")
    parity = raw.get("parity") or {}
    for field in ("rules", "ignore", "map"):
        if not all(isinstance(item, str) for item in parity.get(field) or []):
            problems.append(f"parity.{field} must be a list of strings")
    return {"dns_hosts": hosts, "parity": parity}, domains, problems


def load_plan(path):
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except OSError as error:
        raise common.ToolError(f"{path}: {error.strerror}")
    except ValueError as error:
        raise common.ToolError(f"{path} is not JSON: {error}")
    return check_plan(raw)


# ---------------------------------------------------------------- the state


def new_domain_state():
    return {"step": "inventoried", "plan": None, "history": [], "accepted": [], "blocked": None,
            "dns_seen_new": None, "flags": []}


def check_state(path, state):
    """The state's shape, or ToolError (exit 4): a hand-edited file never ends in a traceback."""
    def bad(why):
        raise common.ToolError(f"{path}: {why} (fix it by hand, or move the file away to start over)")
    if not isinstance(state, dict):
        bad("the state must be a JSON object")
    domains = state.setdefault("domains", {})
    if not isinstance(domains, dict):
        bad('"domains" must be an object of domain: entry')
    for name, entry in domains.items():
        if not isinstance(entry, dict):
            bad(f"{name} must be an object")
        for field, value in new_domain_state().items():
            entry.setdefault(field, value)
        if entry["step"] not in STEPS:
            bad(f"{name} is at an unknown step {entry['step']!r}")
        for field in ("history", "accepted", "flags"):
            if not isinstance(entry[field], list) or not all(isinstance(item, dict) for item in entry[field]):
                bad(f"{name}: {field} must be a list of objects")
        if not all(isinstance(item.get("item"), str) for item in entry["accepted"]):
            bad(f"{name}: every accepted entry needs its \"item\" (KIND:KEY)")
        if not all(item.get("step") in STEPS for item in entry["history"]):
            bad(f"{name}: every history entry needs a known \"step\"")
        for field in ("blocked", "dns_seen_new"):
            if entry[field] is not None and not isinstance(entry[field], dict):
                bad(f"{name}: {field} must be null or an object")
        if entry["plan"] is not None and not isinstance(entry["plan"], str):
            bad(f"{name}: plan must be null or a fingerprint")
    return state


def load_state(path):
    if not path or not os.path.exists(path):
        return {"version": 1, "domains": {}}
    try:
        with open(path, encoding="utf-8") as handle:
            state = json.load(handle)
    except OSError as error:
        raise common.ToolError(f"{path}: {error.strerror}")
    except ValueError as error:
        raise common.ToolError(f"{path} is not JSON: {error}")
    return check_state(path, state)


def domain_state(state, name):
    return state["domains"].setdefault(name, new_domain_state())


def peek_state(state, name):
    """The domain's state without adding it (status, next and dry runs write nothing)."""
    return state["domains"].get(name) or new_domain_state()


def save_state(path, state):
    state["updated"] = flow.iso(flow.utc_now())
    folder = os.path.dirname(os.path.abspath(path))
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=folder, delete=False, suffix=".tmp")
    with handle:
        json.dump(state, handle, indent=1)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())        # on disk before it replaces the old one
    os.replace(handle.name, path)       # a run stopped half-way never leaves half a state file


class Busy(Exception):
    """Another --apply run holds the state's lock."""


class StateLock:
    """STATE.lock, made with O_EXCL: one writer at a time, so no run loses another's update."""

    def __init__(self, state_path):
        self.path = state_path + ".lock"

    def __enter__(self):
        try:
            descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            raise Busy(self.path)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(f"{flow.iso(flow.utc_now())} pid {os.getpid()}\n")
        return self

    def __exit__(self, *_exc):
        try:
            os.remove(self.path)
        except FileNotFoundError:
            pass


def plan_alert(domain, entry):
    """"plan-changed" or "no-history" when the state's step can't be trusted for this plan entry."""
    if entry["step"] == "inventoried":
        return None
    if not entry["history"]:
        return "no-history"
    if entry["plan"] != domain["fingerprint"]:
        return "plan-changed"
    return None


def effective_step(domain, entry):
    """The step the evidence still supports: inventoried after a plan change or a hand-set step."""
    return "inventoried" if plan_alert(domain, entry) else entry["step"]


# ---------------------------------------------------------------- reading the evidence


class Evidence:
    """Everything the evidence files hold, sorted by the piece that wrote it; each record knows
    its file ("_file")."""

    def __init__(self):
        self.inventories, self.sources = {}, {}      # label -> records, label -> file
        self.dns, self.probes = [], []               # from --evidence
        self.forced = []                             # answers from --forced files
        self.shas = {}                               # file -> sha256
        self.forced_files = []

    def refs(self, paths):
        return [{"path": path, "sha256": self.shas[path]} for path in sorted(set(paths))]


def json_lines(text):
    """The file's JSON objects, or None when it is not JSON Lines (a curl or dig text)."""
    found = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            return None
        if not isinstance(record, dict):
            return None
        found.append(record)
    return found


def classify(record):
    """(kind, why ignored) of one JSON record."""
    if all(field in record for field in ("label", "kind", "key", "value")):
        return "inventory", None
    if "target" in record and "check" in record:
        if record.get("dry_run"):
            return None, "probe-outside --dry-run records: nothing was sent, so they prove nothing"
        return "probe", None
    if all(field in record for field in ("name", "type", "expected", "verdict")):
        return "dns", None
    if "verify" in record and "chain_certs" in record:
        return "tls", None
    if "summary" in record or all(field in record for field in ("kind", "key", "verdict")):
        return None, "parity-diff output: pass both host-inventory files; the flow runs parity-diff on them"
    if "what" in record and "at_boot" in record:
        return None, "boot-drift output names no server: pass the host-inventory file; the flow runs boot-drift"
    return None, "not a record of a piece this flow reads"


def canonical(address):
    try:
        return str(ipaddress.ip_address(str(address).strip("[]").split("%")[0]))
    except ValueError:
        return str(address)


def parse_curl(text):
    """`curl -sv` output -> one answer per connection: name, address, port, final status, ok, and
    whether a --resolve line ("Added NAME:PORT:ADDRESS to DNS cache") forced that very address."""
    resolved, sections, current = {}, [], None
    for line in text.splitlines():
        added = CURL_ADDED.match(line)
        connected = CURL_CONNECTED.match(line)
        if added:
            addresses = {canonical(a) for a in added.group(3).split(",")}
            resolved.setdefault((norm_name(added.group(1)), int(added.group(2))), set()).update(addresses)
        elif connected:
            current = {"name": norm_name(connected.group(1)), "address": canonical(connected.group(2)),
                       "port": int(connected.group(3)), "status": None, "insecure": False}
            current["resolved"] = current["address"] in resolved.get((current["name"], current["port"]), set())
            sections.append(current)
        elif current is not None:
            status = CURL_STATUS.match(line)
            if status:
                current["status"] = int(status.group(1))
            if "continuing anyway" in line:       # -k: a certificate that failed verification
                current["insecure"] = True
    for section in sections:
        section["ok"] = section["status"] is not None and section["status"] < 400 and not section["insecure"]
    return sections


def expectations(domains):
    """The plan's records as a dns-expect expectations file."""
    lines = ["# written by cutover from the plan: the records to set and to keep"]
    for domain in domains:
        lines += [f"{r['name']} {r['type']} {r['value']}" for r in domain["set"] + domain["keep"]]
    return "\n".join(lines) + "\n"


def dig_answers(path, text, domains):
    """dig answer lines -> dns-expect records against the plan's records (dns-expect runs here)."""
    with tempfile.TemporaryDirectory(prefix="cutover-") as folder:
        expect = os.path.join(folder, "plan.expect")
        with open(expect, "w", encoding="utf-8") as handle:
            handle.write(expectations(domains))
        try:
            _, out, _ = run_piece("dns-expect", ["--expect", expect], stdin_text=text)
        except common.ToolError as error:
            raise common.ToolError(f"{path}: not JSON Lines from a piece, `curl -v` output or dig answers ({error})")
    return common.read_records(out.splitlines())


FORCED_DNS = "forced resolution: its DNS answers are the hosts entry, not DNS"
NOT_FORCED = {
    "curl": "curl output counts only from --forced files (it is the forced test)",
    "tls": "tls-chain-check records count only from --forced files, with --forced-to",
}


def probe_answer(record, path):
    """A probe-outside record as an answer {"name", "kind", "addresses", "ok", ...}, or None (dns, tcp)."""
    detail = record.get("detail") or {}
    check = record.get("check")
    if check not in ("http", "tls"):
        return None
    kind = "starttls" if check == "tls" and detail.get("starttls") == "smtp" else check
    why = detail.get("error") or (f"status {detail.get('status')}" if check == "http" else "")
    return {"name": probe_host(record), "kind": kind, "addresses": probe_addresses(record),
            "ok": record.get("ok") is True, "why": why, "file": path, "time": record.get("time"),
            "source": f"probe-outside {check} {record.get('target')} ({os.path.basename(path)})"}


def read_forced(path, text, records, forced_to, evidence, counts, ignored):
    if records is None:
        sections = parse_curl(text)
        if not sections:
            ignored["neither JSON Lines nor `curl -v` output (dig answers go with --evidence)"] = 1
        for c in sections:
            if not c["resolved"]:
                ignored["curl connections that no --resolve line forced"] = ignored.get(
                    "curl connections that no --resolve line forced", 0) + 1
                continue
            why = "" if c["ok"] else ("certificate not verified (-k)" if c["insecure"] else f"status {c['status']}")
            evidence.forced.append({"name": c["name"], "kind": "http", "addresses": [c["address"]], "ok": c["ok"],
                                    "why": why, "file": path, "time": None,
                                    "source": f"curl --resolve {c['name']} ({os.path.basename(path)})"})
            counts["curl"] = counts.get("curl", 0) + 1
        return
    for record in records:
        kind, why = classify(record)
        if kind == "probe" and record.get("check") in ("http", "tls"):
            evidence.forced.append(probe_answer(record, path))
        elif kind == "tls" and forced_to:
            evidence.forced.append({"name": norm_name(record.get("name")), "kind": "tls-chain",
                                    "addresses": [canonical(forced_to)], "ok": record.get("verdict") == "ok",
                                    "why": record.get("why") or "", "file": path, "time": None,
                                    "source": f"tls-chain-check {record.get('file')} (--forced-to {forced_to})"})
        elif kind == "tls":
            kind, why = None, "tls-chain-check records are read only with --forced-to ADDRESS"
        elif kind in ("probe", "dns"):
            kind, why = None, FORCED_DNS if record.get("check") in (None, "dns") else "tcp checks prove no answer"
        elif kind == "inventory":
            kind, why = None, "inventories go with --evidence"
        if kind is None:
            ignored[why] = ignored.get(why, 0) + 1
        else:
            counts[kind] = counts.get(kind, 0) + 1


def read_plain(path, text, records, domains, evidence, counts, ignored):
    if records is None and any(CURL_CONNECTED.match(line) for line in text.splitlines()):
        ignored[NOT_FORCED["curl"]] = 1
        return
    if records is None:
        found = dig_answers(path, text, domains)
        evidence.dns += [dict(r, _file=path) for r in found]
        counts["dig (read with dns-expect)"] = len(found)
        return
    for record in records:
        kind, why = classify(record)
        if kind == "tls":
            kind, why = None, NOT_FORCED["tls"]
        if kind is None:
            ignored[why] = ignored.get(why, 0) + 1
            continue
        counts[kind] = counts.get(kind, 0) + 1
        if kind == "inventory":
            add_inventory(evidence, record, path)
        elif kind == "probe":
            evidence.probes.append(dict(record, _file=path))
        else:
            evidence.dns.append(dict(record, _file=path))


def read_evidence(paths, forced, forced_to, domains, log):
    """Read the --evidence and --forced files. A file nothing usable came from is bad input."""
    evidence = Evidence()
    for path in list(paths) + list(forced):
        is_forced = path in forced
        try:
            with open(path, "rb") as handle:
                raw = handle.read()
        except OSError as error:
            raise common.ToolError(f"{path}: {error.strerror}")
        evidence.shas[path] = hashlib.sha256(raw).hexdigest()
        text = raw.decode("utf-8", errors="replace")
        counts, ignored, records = {}, {}, json_lines(text)
        if is_forced:
            evidence.forced_files.append(path)
            read_forced(path, text, records, forced_to, evidence, counts, ignored)
        else:
            read_plain(path, text, records, domains, evidence, counts, ignored)
        notes = [f"{count} {why}" for why, count in ignored.items()]
        log.event("evidence", file=path, forced=is_forced, sha256=evidence.shas[path], read=counts, ignored=notes)
        if not counts:
            raise common.ToolError(f"{path}: nothing in it is evidence this flow reads"
                                   f" ({'; '.join(notes) or 'an empty file'})")
    return evidence


def add_inventory(evidence, record, path):
    label = record["label"]
    if evidence.sources.setdefault(label, path) != path:
        raise common.ToolError(f"two inventories of {label} ({evidence.sources[label]}, {path}): pass one per server")
    evidence.inventories.setdefault(label, []).append(record)


# ---------------------------------------------------------------- the pieces it runs


class Pieces:
    """parity-diff and boot-drift on the inventories, each run once per call and remembered."""

    def __init__(self, evidence, settings):
        self.evidence, self.settings, self.cache = evidence, settings, {}

    def parity_args(self):
        parity, argv = self.settings.get("parity") or {}, []
        for option, field in (("--rule", "rules"), ("--ignore", "ignore"), ("--map", "map")):
            for value in parity.get(field) or []:
                argv += [option, value]
        return argv

    def parity(self, old, new):
        """parity-diff OLD NEW -> its difference records."""
        if ("parity", old, new) not in self.cache:
            with tempfile.TemporaryDirectory(prefix="cutover-") as folder:
                paths = [write_lines(folder, f"{side}.jsonl", self.evidence.inventories[label])
                         for side, label in (("old", old), ("new", new))]
                _, out, _ = run_piece("parity-diff", paths + self.parity_args())
            self.cache[("parity", old, new)] = [r for r in common.read_records(out.splitlines()) if "summary" not in r]
        return self.cache[("parity", old, new)]

    def boot_drift(self, label):
        """boot-drift on one inventory -> (mismatches, "not checked" notes, None), or (None, [], why)."""
        if ("boot", label) not in self.cache:
            text = "".join(json.dumps(r) + "\n" for r in self.evidence.inventories[label])
            try:
                _, out, err = run_piece("boot-drift", [], stdin_text=text)
                notes = [line.strip() for line in err.splitlines() if line.strip().startswith("not checked")]
                self.cache[("boot", label)] = (common.read_records(out.splitlines()), notes, None)
            except common.ToolError as error:
                self.cache[("boot", label)] = (None, [], str(error))
        return self.cache[("boot", label)]

    def mapped(self, key):
        """An OLD key as parity-diff reads it: the first --map pair that matches, as parity-diff does."""
        for pair in (self.settings.get("parity") or {}).get("map") or []:
            old, _, new = pair.partition("=")
            if key.startswith(old):
                return new + key[len(old):]
        return key


def write_lines(folder, name, records):
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.writelines(json.dumps(record) + "\n" for record in records)
    return path


# ---------------------------------------------------------------- one check per step
# Each returns {"status": "clean" | "refused" | "waiting", "why": [...], "evidence": {...}}.


def waiting(*why):
    return {"status": "waiting", "why": list(why), "evidence": None}


def verdict(problems, evidence, **extra):
    result = {"status": "refused" if problems else "clean", "why": problems, "evidence": evidence}
    result.update(extra)
    return result


def key_matches(pattern, kind, key):
    want, _, glob = pattern.partition(":")
    return kind == want and fnmatch.fnmatchcase(key, glob)


def check_synced(domain, ctx):
    old, new = domain["old"]["label"], domain["new"]["label"]
    inventories = ctx.evidence.inventories
    if old not in inventories or new not in inventories:
        return waiting(needs(domain, "synced"))
    files = ctx.evidence.refs([ctx.evidence.sources[old], ctx.evidence.sources[new]])
    if domain["parity_none"]:
        return verdict([], {"source": "plan", "files": files, "text": f"no data to copy (plan: {domain['reason']})"})
    problems, pending, items = [], [], 0
    for pattern in domain["parity_keys"]:
        count = sum(1 for r in inventories[old] if key_matches(pattern, r["kind"], ctx.pieces.mapped(r["key"])))
        items += count
        if not count:
            problems.append(f"parity key {pattern} matches nothing in the {old} inventory: a wrong key, or not collected")
    accepted = {entry["item"] for entry in ctx.entry["accepted"]}
    differences = [r for r in ctx.pieces.parity(old, new)
                   if any(key_matches(p, r["kind"], r["key"]) for p in domain["parity_keys"])]
    for record in differences:
        item = f"{record['kind']}:{record['key']}"
        if item not in accepted:
            pending.append({"item": item, "verdict": record["verdict"], "old": record["old"], "new": record["new"]})
            problems.append(f"{record['verdict']} {item}: old {record['old']}, new {record['new']}")
    text = (f"parity-diff {old} -> {new}: {items} item(s) of its keys, {len(differences)} differ"
            f" ({len(differences) - len(pending)} accepted by the owner)")
    return verdict(problems, {"source": "parity-diff", "files": files, "text": text}, pending=pending)


def inventory_facts(records):
    return {(r["kind"], r["key"]): str(r["value"]) for r in records}, {r["kind"] for r in records}


def split_last(value):
    head, _, tail = value.rpartition(" ")
    return (head, tail) if head else (value, "")


def pm2_users(domain):
    return sorted({app.split("/", 1)[0] for app in domain["services"]["pm2"]})


def new_unit_problems(unit, facts, label):
    value = facts.get(("units", unit))
    if value is None:
        return [f"{unit}: neither running nor enabled on {label}: copied but never started "
                f"(systemctl enable --now {unit})"]
    if not value.startswith("active"):
        return [f"{unit}: {value} on {label}: not running (systemctl start {unit})"]
    return []


def new_pm2_problems(app, facts, label):
    user = app.split("/", 1)[0]
    value = facts.get(("pm2", app))
    if value is None:
        return [f"{app}: not in pm2 on {label}: copied but never started (start it as {user}, then pm2 save)"]
    status, saved = split_last(value)
    if status != "online":
        return [f"{app}: {status} in pm2 on {label}: not running (start it as {user}, then pm2 save)"]
    if saved != "saved":
        return [f"{app}: online on {label} but not saved: a reboot loses it (pm2 save, as {user})"]
    return []


def new_container_problems(name, facts, label):
    value = facts.get(("containers", name))
    if value is None:
        return [f"container {name}: not on {label}: copied but never started"]
    state, policy = split_last(value)
    if state != "running":
        return [f"container {name}: {state} on {label}: not running (docker start {name})"]
    if policy not in ("always", "unless-stopped"):
        return [f"container {name}: restart policy {policy}: a reboot leaves it stopped "
                f"(docker update --restart=unless-stopped {name})"]
    return []


def collected(kinds, facts, domain, label, new_side):
    """What the inventory lacks to judge the domain's services at all. On the new side the boot
    units of pm2 and docker must be in it too: without them nothing says the apps come back."""
    services, missing = domain["services"], []
    if services["units"] and "units" not in kinds:
        missing.append(f"the {label} inventory has no units records (host-inventory --only units)")
    for user in pm2_users(domain):
        if ("pm2", f"daemon:{user}") not in facts:
            missing.append(f"the {label} inventory has no pm2 records of {user} (--only pm2 --pm2-user {user})")
        elif new_side and ("pm2", f"boot:pm2-{user}.service") not in facts and ("units", f"pm2-{user}.service") not in facts:
            missing.append(f"the {label} inventory has no record of pm2-{user}.service, pm2's boot unit "
                           "(--only units,pm2): nothing says the apps come back at boot")
    if services["containers"] and "containers" not in kinds:
        missing.append(f"the {label} inventory has no containers records (--only containers)")
    elif services["containers"] and new_side and ("containers", "boot:docker.service") not in facts \
            and ("units", "docker.service") not in facts:
        missing.append(f"the {label} inventory has no record of docker.service (--only units,containers): "
                       "nothing says the containers come back at boot")
    return missing


def note_matters(note, domain):
    """Whether one of boot-drift's "not checked" notes is about the domain's services."""
    services, users = domain["services"], pm2_users(domain)
    words = [kind for kind in SERVICE_KINDS if services[kind]]
    names = [f"pm2-{user}.service" for user in users] + [f"apps of {user}" for user in users]
    names += ["docker.service"] if services["containers"] else []
    subject = note.split(":", 1)[-1].strip()
    return any(subject.startswith(word + " ") for word in words) or any(name in note for name in names)


def drift_problems(ctx, domain, label, with_boot_units, skip):
    """boot-drift's mismatches and "not checked" notes for the domain's services on one server."""
    mismatches, notes, error = ctx.pieces.boot_drift(label)
    if mismatches is None:
        return [f"boot-drift could not check the {label} inventory: {error}"]
    names = set(domain["services"]["units"]) | set(domain["services"]["pm2"]) | set(domain["services"]["containers"])
    if with_boot_units:
        names |= {f"pm2-{user}.service" for user in pm2_users(domain)}
        names |= {"docker.service"} if domain["services"]["containers"] else set()
    problems = [f"boot-drift: {r['what']} {r['name']}: {r['why']}" for r in mismatches
                if r.get("name") in names and r.get("name") not in skip]
    return problems + [f"boot-drift on {label}: {note}: not proven" for note in notes if note_matters(note, domain)]


def services_none(domain, ctx, label):
    """The plan says outright the domain has no services: the inventory must still be there."""
    files = ctx.evidence.refs([ctx.evidence.sources[label]])
    return verdict([], {"source": "plan", "files": files, "text": f"{label}: no services (plan: {domain['reason']})"})


def check_new_started(domain, ctx):
    label = domain["new"]["label"]
    if label not in ctx.evidence.inventories:
        return waiting(needs(domain, "new-side-started"))
    if domain["services_none"]:
        return services_none(domain, ctx, label)
    facts, kinds = inventory_facts(ctx.evidence.inventories[label])
    problems = collected(kinds, facts, domain, label, new_side=True)
    if not problems:
        services = domain["services"]
        for unit in services["units"]:
            problems += new_unit_problems(unit, facts, label)
        for app in services["pm2"]:
            problems += new_pm2_problems(app, facts, label)
        for name in services["containers"]:
            problems += new_container_problems(name, facts, label)
        said = {line.split(":", 1)[0].replace("container ", "") for line in problems}
        problems += drift_problems(ctx, domain, label, True, said)
    count = sum(len(v) for v in domain["services"].values())
    return verdict(problems, {"source": "host-inventory + boot-drift", "files": ctx.evidence.refs([ctx.evidence.sources[label]]),
                              "text": f"{label}: {count} service(s) running and starting at boot, boot-drift clean"})


def probe_host(record):
    detail = record.get("detail") or {}
    if detail.get("name"):
        return norm_name(detail["name"])
    target = str(record.get("target", ""))
    parts = urlsplit(target if "://" in target else "//" + target)
    return norm_name(parts.hostname)


def probe_addresses(record):
    detail = record.get("detail") or {}
    found = [detail["address"]] if detail.get("address") else []
    found += [hop["address"] for hop in detail.get("hops") or [] if hop.get("address")]
    return sorted({canonical(address) for address in found})


def judge_answers(domain, answers, required):
    """(seen, problems, files) for the answers about the domain's names. Every answer must be ok and
    from a new address; each (name, kind) in `required` needs one answer of its own."""
    names, new = set(domain["web"] + domain["mail_hosts"]), set(domain["new"]["addresses"])
    mine = [a for a in answers if a and a["name"] in names]
    if not mine:
        return False, [], []
    problems = []
    for answer in mine:
        if not answer["ok"]:
            problems.append(f"{answer['name']}: {answer['source']}: {answer['why'] or 'failed'}")
        elif not answer["addresses"]:
            problems.append(f"{answer['name']}: {answer['source']}: no address in the answer")
        elif not set(answer["addresses"]) <= new:
            problems.append(f"{answer['name']}: {answer['source']} answered from "
                            f"{', '.join(sorted(set(answer['addresses']) - new))}, not the new server ({', '.join(sorted(new))})")
    for name, kind in required:
        if not any(a["name"] == name and a["kind"] == kind for a in mine):
            problems.append(f"{name}: no {ANSWER_WORDS[kind]}")
    return True, problems, sorted({a["file"] for a in mine})


def check_forced(domain, ctx):
    required = [(n, "http") for n in domain["web"]] + [(h, "starttls") for h in domain["mail_hosts"]]
    seen, problems, files = judge_answers(domain, ctx.evidence.forced, required)
    if not seen:
        return waiting(needs(domain, "tested-forced"))
    names = ", ".join(domain["web"] + domain["mail_hosts"])
    return verdict(problems, {"source": "forced resolution", "files": ctx.evidence.refs(files),
                              "text": f"{names} answered from {', '.join(domain['new']['addresses'])}"})


def dns_matches(ctx, record):
    """The dns-expect records for one plan record: (same value, unexpected values at its name)."""
    same = [r for r in ctx.evidence.dns if norm_name(r.get("name")) == record["name"]
            and str(r.get("type")).upper() == record["type"]]
    return ([r for r in same if norm_value(record["type"], r.get("expected", "")) == record["match"]],
            [r for r in same if r.get("verdict") == "unexpected"])


def dns_probes(ctx, name):
    return [r for r in ctx.evidence.probes if r.get("check") == "dns" and probe_host(r) == name]


def probe_dns_addresses(record):
    detail = record.get("detail") or {}
    return [canonical(a) for a in (detail.get("a") or []) + (detail.get("aaaa") or [])]


def not_collected(record):
    return (f"{record['name']} {record['type']}: not collected "
            f"(dig +noall +question +answer @<delegated nameserver> {record['name']} {record['type']})")


def set_record_status(ctx, record, new):
    """("ok" | "refused" | "missing", why, files) of one record to set."""
    matches, unexpected = dns_matches(ctx, record)
    files = [r["_file"] for r in matches + unexpected]
    if unexpected:
        seen = ", ".join(v for r in unexpected for v in r.get("seen") or [])
        return "refused", f"{record['name']} {record['type']}: also answers {seen} beside {record['value']}", files
    if any(r.get("verdict") == "ok" for r in matches):
        return "ok", None, files
    bad = [r for r in matches if r.get("verdict") in ("differs", "missing")]
    if bad:
        return "refused", f"{record['name']} {record['type']}: {bad[0].get('why') or bad[0].get('verdict')}", files
    probes = dns_probes(ctx, record["name"]) if record["type"] in ADDRESS_TYPES else []
    for probe in probes:
        addresses = probe_dns_addresses(probe)
        if addresses and set(addresses) <= new and (record["type"] == "CNAME" or record["match"] in addresses):
            return "ok", None, [probe["_file"]]
    if probes:
        seen = ", ".join(a for p in probes for a in probe_dns_addresses(p)) or "nothing"
        return "refused", f"{record['name']} {record['type']}: resolves to {seen}, not {record['value']}", \
            [p["_file"] for p in probes]
    return "missing", not_collected(record), []


def keep_record_status(ctx, record):
    """("ok" | "refused" | "missing", why, files) of one record to keep: dns-expect must see it."""
    matches, unexpected = dns_matches(ctx, record)
    files = [r["_file"] for r in matches + unexpected]
    bad = [r for r in matches if r.get("verdict") in ("differs", "missing")]
    bad += unexpected if record["type"] != "TXT" else []
    if bad:
        why = bad[0].get("why") or bad[0].get("verdict")
        return "refused", f"{record['name']} {record['type']} must stay {record['value']}: {why}", files
    if any(r.get("verdict") == "ok" for r in matches):
        return "ok", None, files
    return "missing", not_collected(record) + " (a record to keep)", []


def domain_names(domain):
    return {r["name"] for r in domain["set"] + domain["keep"]} | set(domain["web"]) | set(domain["mail_hosts"])


def dns_seen(domain, ctx):
    """(covered, points_new): whether the evidence speaks of the domain's DNS, and whether any of
    its names already answers with a new address (a record to set of A, AAAA, CNAME or MX live)."""
    names, new = domain_names(domain), set(domain["new"]["addresses"])
    records = [r for r in ctx.evidence.dns if norm_name(r.get("name")) in names]
    probes = [p for name in names for p in dns_probes(ctx, name)]
    covered = bool(probes) or any(r.get("verdict") in ("ok", "differs", "unexpected") for r in records)
    points_new = any(set(probe_dns_addresses(p)) & new for p in probes)
    for record in domain["set"]:
        if record["type"] in SWITCH_TYPES:
            matches, _ = dns_matches(ctx, record)
            points_new = points_new or any(r.get("verdict") == "ok" for r in matches)
    return covered, points_new


def check_dns(domain, ctx):
    covered, _ = dns_seen(domain, ctx)
    if not covered:
        return waiting(needs(domain, "dns-switched"))
    new, refused, missing, files, kept = set(domain["new"]["addresses"]), [], [], [], []
    for record in domain["set"]:
        status, why, used = set_record_status(ctx, record, new)
        files += used
        if status == "refused":
            refused.append(why)
        elif status == "missing":
            missing.append(why)
    for record in domain["keep"]:
        status, why, used = keep_record_status(ctx, record)
        files += used
        if status == "refused":
            kept.append(why)        # a record to keep that changed: also an alert
        elif status == "missing":
            missing.append(why)     # not collected: wait for dig answers that ask for it
    if refused or kept:
        return verdict(refused + kept, None, keep_changed=kept)
    if missing:
        return waiting(*missing)
    return verdict([], {"source": "dns-expect / probe-outside dns", "files": ctx.evidence.refs(files),
                        "text": f"{len(domain['set'])} record(s) live as planned at {domain['dns_host']}, "
                                f"{len(domain['keep'])} kept"})


def used_files(entry):
    """sha256 -> the step whose evidence used that file, from the history."""
    used = {}
    for item in entry["history"]:
        for ref in (item.get("evidence") or {}).get("files") or []:
            if isinstance(ref, dict) and ref.get("sha256"):
                used.setdefault(ref["sha256"], item["step"])
    return used


def outside_check(domain, ctx, step):
    required = [(n, "http") for n in domain["web"]] + [(n, "tls") for n in domain["web"]]
    required += [(h, "starttls") for h in domain["mail_hosts"]]
    answers = [probe_answer(r, r["_file"]) for r in ctx.evidence.probes]
    seen, problems, files = judge_answers(domain, answers, required)
    if not seen:
        return waiting(needs(domain, step))
    used = used_files(ctx.entry)
    forced = {ctx.evidence.shas[path]: "--forced in this run" for path in ctx.evidence.forced_files}
    for path in files:
        sha = ctx.evidence.shas[path]
        earlier = used.get(sha) or (forced.get(sha) if step == "checked-outside" else None)
        if earlier:
            problems.append(f"{path}: the same file was already evidence for {earlier} (sha256 {sha[:12]}): probe again")
    if step == "done":
        stopped = next((h["time"] for h in reversed(ctx.entry["history"]) if h["step"] == "old-side-stopped"), None)
        stale = [a for a in answers if a and a["name"] in domain_names(domain) and a["time"] and stopped
                 and str(a["time"]) <= stopped]
        problems += [f"{a['name']}: {a['source']} taken {a['time']}, before old-side-stopped ({stopped})" for a in stale]
    checks = "http and tls" + (", STARTTLS" if domain["mail_hosts"] else "")
    return verdict(problems, {"source": "probe-outside", "files": ctx.evidence.refs(files),
                              "text": f"{checks} ok from {', '.join(domain['new']['addresses'])}"})


def check_outside(domain, ctx):
    return outside_check(domain, ctx, "checked-outside")


def old_unit_problems(unit, facts, label):
    problems = []
    value = facts.get(("units", unit))
    if value is not None:
        state, enablement = split_last(value)
        if state.startswith("active") or state in ("activating", "reloading"):
            problems.append(f"{unit}: still {state} on {label} (systemctl disable --now {unit})")
        elif enablement == "enabled-runtime":
            problems.append(f"{unit}: {state} on {label} but enabled until the next reboot (enabled-runtime): "
                            f"systemctl disable --runtime {unit}")
        elif enablement.startswith("enabled") or enablement in ("linked", "alias"):
            problems.append(f"{unit}: {state} on {label} but {enablement}: a reboot starts it again (systemctl disable {unit})")
    base = unit.rsplit(".", 1)[0]
    triggers = {f"{base}.socket", f"{base}.timer"} | {key for (kind, key), v in facts.items()
                                                      if kind == "unit-triggers" and v == unit}
    for trigger in sorted(triggers):
        if ("units", trigger) in facts:
            problems.append(f"{trigger} ({facts[('units', trigger)]}) on {label} starts {unit} "
                            f"(systemctl disable --now {trigger})")
    return problems


def old_pm2_problems(app, facts, label):
    user, name = app.split("/", 1)
    value = facts.get(("pm2", app))
    if value is None:
        return []
    status, saved = split_last(value)
    if saved == "saved":
        return [f"{app}: in pm2's saved list on {label} ({status}): a reboot restores it "
                f"(pm2 delete {name}, then pm2 save, as {user})"]
    if status in ("online", "launching"):
        return [f"{app}: still {status} on {label} (pm2 delete {name}, then pm2 save, as {user})"]
    return []


def old_container_problems(name, facts, label):
    value = facts.get(("containers", name))
    if value is None:
        return []
    state, policy = split_last(value)
    if state in ("running", "restarting", "paused"):
        return [f"container {name}: still {state} on {label} (docker update --restart=no {name}; docker stop {name})"]
    if policy != "no":
        return [f"container {name}: {state}, but restart policy {policy}: a reboot revives it "
                f"(docker update --restart=no {name}, or docker rm {name})"]
    return []


def check_old_stopped(domain, ctx):
    label = domain["old"]["label"]
    if label not in ctx.evidence.inventories:
        return waiting(needs(domain, "old-side-stopped"))
    if domain["services_none"]:
        return services_none(domain, ctx, label)
    facts, kinds = inventory_facts(ctx.evidence.inventories[label])
    problems = collected(kinds, facts, domain, label, new_side=False)
    if not problems:
        services = domain["services"]
        for unit in services["units"]:
            problems += old_unit_problems(unit, facts, label)
        for app in services["pm2"]:
            problems += old_pm2_problems(app, facts, label)
        for name in services["containers"]:
            problems += old_container_problems(name, facts, label)
        said = {line.split(":", 1)[0].replace("container ", "") for line in problems}
        problems += drift_problems(ctx, domain, label, False, said)
    return verdict(problems, {"source": "host-inventory + boot-drift", "files": ctx.evidence.refs([ctx.evidence.sources[label]]),
                              "text": f"{label}: its services stopped and disabled at boot"})


def check_done(domain, ctx):
    if ctx.start_step != "old-side-stopped":
        return waiting("probe-outside again in a later run, once old-side-stopped is recorded: the sites "
                       "must still answer with the old side stopped")
    return outside_check(domain, ctx, "done")


CHECKS = {"synced": check_synced, "new-side-started": check_new_started, "tested-forced": check_forced,
          "dns-switched": check_dns, "checked-outside": check_outside, "old-side-stopped": check_old_stopped,
          "done": check_done}


# ---------------------------------------------------------------- words for people


def service_list(domain):
    if domain["services_none"]:
        return "no services"
    services = domain["services"]
    words = [f"pm2 {app}" for app in services["pm2"]] + list(services["units"])
    words += [f"container {name}" for name in services["containers"]]
    return ", ".join(words)


def dns_needs(domain):
    first = ", ".join(domain["new"]["addresses"])
    text = (f"the owner's records live at {domain['dns_host']}: dig +noall +question +answer answers at the "
            "delegated nameservers for every record to set and to keep (read with dns-expect)")
    if all(r["type"] in ADDRESS_TYPES for r in domain["set"]) and not domain["keep"]:
        return text + f", or probe-outside --check dns --expect-ip {first}"
    return text + "; probe-outside --check dns covers only A, AAAA and CNAME"


def needs(domain, step):
    """What a step needs, in one sentence."""
    old, new = domain["old"], domain["new"]
    web = ", ".join(domain["web"])
    mail = f"; a STARTTLS answer for {', '.join(domain['mail_hosts'])}" if domain["mail_hosts"] else ""
    keys = "nothing (the plan says no data: " + str(domain["reason"]) + ")" if domain["parity_none"] \
        else ", ".join(domain["parity_keys"])
    return {
        "inventoried": "nothing: the domain is in the plan",
        "synced": f"the {old['label']} and {new['label']} inventories; parity-diff clean for {keys} "
                  "(or each difference accepted)",
        "new-side-started": f"the {new['label']} inventory with {service_list(domain)} running and starting at boot",
        "tested-forced": f"--forced files: an http answer for {web}{mail}, every answer ok and from "
                         f"{', '.join(new['addresses'])} (probe-outside with a hosts entry, curl -sv --resolve)",
        "dns-switched": dns_needs(domain),
        "checked-outside": f"probe-outside (new files) http and tls for {web}{mail}, every answer ok and from "
                           f"{', '.join(new['addresses'])}",
        "old-side-stopped": f"the {old['label']} inventory with {service_list(domain)} stopped and disabled at boot",
        "done": "probe-outside again (new files), all ok, in a run after old-side-stopped",
    }[step]


def record_line(record, show_value=True):
    ttl = record["ttl"] if record["ttl"] is not None else "-"
    value = record["value"] if show_value else "not yet (next prints it once tested-forced)"
    return f"{record['name']:<24} {record['type']:<6} {value:<34} {ttl}"


def resolve_address(address):
    return f"[{address}]" if ":" in address else address


def start_commands(domain):
    label, services = domain["new"]["label"], domain["services"]
    lines = [f"on {label}: systemctl enable --now {unit}" for unit in services["units"]]
    lines += [f"on {label}, as {app.split('/', 1)[0]}: start {app.split('/', 1)[1]} in pm2, then pm2 save"
              for app in services["pm2"]]
    lines += [f"on {label}: docker update --restart=unless-stopped {name}; docker start {name}"
              for name in services["containers"]]
    return lines


def stop_commands(domain):
    label, services = domain["old"]["label"], domain["services"]
    lines = [f"on {label}: systemctl disable --now {unit} (and its .socket or .timer, if any)" for unit in services["units"]]
    lines += [f"on {label}, as {app.split('/', 1)[0]}: pm2 delete {app.split('/', 1)[1]}; pm2 save"
              for app in services["pm2"]]
    lines += [f"on {label}: docker update --restart=no {name}; docker stop {name}" for name in services["containers"]]
    return lines


def inventory_command(label, domain):
    pm2 = "".join(f" --pm2-user {user}" for user in pm2_users(domain))
    return (f"ssh {label} sudo python3 -I - --label {label} --only units,pm2,containers{pm2} "
            f"(plus --files/--maildir/--mysql-db for its data) < toolbox/components/host-inventory.py > {label}.jsonl")


def forced_commands(domain):
    commands = []
    for address in domain["new"]["addresses"]:
        commands += [f"curl -sv --resolve {n}:443:{resolve_address(address)} https://{n}/ -o /dev/null "
                     f"> curl-{n}-{address.replace(':', '_')}.txt 2>&1" for n in domain["web"]]
        commands += [f"probe-outside.py --target smtp://{h}:25 (with a hosts entry {h} -> {address}) "
                     f"> forced-{h}-{address.replace(':', '_')}.jsonl" for h in domain["mail_hosts"]]
    return commands


def action_for(domain, step):
    """(kind, sentence, commands) of what people do next for a domain at `step`."""
    new = ", ".join(domain["new"]["addresses"])
    if step == "inventoried":
        return "copy", f"copy its data to {domain['new']['label']}, then collect both inventories", \
            [inventory_command(domain["old"]["label"], domain), inventory_command(domain["new"]["label"], domain)]
    if step == "synced":
        return "start-new", f"start and save its services on {domain['new']['label']}, then collect its inventory", \
            start_commands(domain) + [inventory_command(domain["new"]["label"], domain)]
    if step == "new-side-started":
        return "test-forced", f"test the new side with forced resolution to {new}; pass the files with --forced", \
            forced_commands(domain)
    if step == "tested-forced":
        return "set-dns", f"READY TO SWITCH: set its records at {domain['dns_host']}", \
            [f"dig +noall +question +answer @<its delegated nameserver> {r['name']} {r['type']} >> dns.txt"
             for r in domain["set"] + domain["keep"]]
    if step in ("dns-switched", "old-side-stopped"):
        targets = [f"--target https://{n}/" for n in domain["web"]] + [f"--target smtp://{h}:25" for h in domain["mail_hosts"]]
        sentence = "check it from outside" if step == "dns-switched" else \
            "check it from outside once more, with the old side stopped (a new probe run)"
        return "check-outside" if step == "dns-switched" else "check-again", sentence, \
            [f"probe-outside.py {' '.join(targets)} > outside-$(date +%Y%m%d-%H%M).jsonl"]
    if step == "checked-outside":
        return "stop-old", f"stop its services on {domain['old']['label']} AND disable them at boot, then collect its inventory", \
            stop_commands(domain) + [inventory_command(domain["old"]["label"], domain)]
    return "none", "nothing: done", []


# ---------------------------------------------------------------- output


class Log(flow.EventLog):
    """The shared event log; with --format text the events go only to the --log file."""

    def __init__(self, path, quiet):
        super().__init__(FLOW, path)
        self.quiet = quiet

    def event(self, name, **fields):
        if not self.quiet:
            return super().event(name, **fields)
        record = {"time": flow.iso(flow.utc_now()), "flow": FLOW, "event": name}
        record.update(fields)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record) + "\n")
        return record


class Output:
    def __init__(self, args):
        self.text = args.format == "text"
        self.log = Log(args.log, self.text)

    def say(self, line=""):
        if self.text:
            print(line)


# ---------------------------------------------------------------- alerts and order


ALERT_ORDER = ("plan-changed", "no-history", "never-started", "switched-early", "keep-record-changed")


def active_alert(domain, entry):
    """The alert that stands for a domain now (None when none does); status and next sort by it."""
    found = plan_alert(domain, entry)
    if found:
        return found
    step = step_index(entry["step"])
    if entry["dns_seen_new"] and step < step_index("new-side-started"):
        return "never-started"
    if entry["dns_seen_new"] and step < step_index("tested-forced"):
        return "switched-early"
    blocked = entry["blocked"] or {}
    if blocked.get("keep_changed") and entry["step"] == "tested-forced":
        return "keep-record-changed"
    return None


def ordered(domains, state):
    def rank(item):
        number, domain = item
        alert = active_alert(domain, peek_state(state, domain["domain"]))
        return (ALERT_ORDER.index(alert) if alert else len(ALERT_ORDER), number)
    return [domain for _, domain in sorted(enumerate(domains), key=rank)]


PLAN_ALERT_WHY = {
    "plan-changed": "the plan entry changed since its evidence was taken (addresses, labels, names, services, "
                    "keys or records): it starts again at inventoried; none of its records is shown until it is "
                    "tested again",
    "no-history": "the state says {step}, but no evidence for it is recorded (a hand-edited state?): it starts "
                  "again at inventoried",
}


# ---------------------------------------------------------------- commands


def command_plan(args, settings, domains, out):
    state = load_state(args.state) if args.state else {"domains": {}}
    hosts = {}
    for domain in domains:
        hosts.setdefault(domain["dns_host"], []).append(domain)
    out.log.event("plan", domains=[d["domain"] for d in domains], dns_hosts=sorted(hosts), changed="nothing")
    out.say(f"plan: {len(domains)} domain(s), DNS at {len(hosts)} host(s); nothing is changed by this flow")
    for domain in domains:
        steps = {step: needs(domain, step) for step in STEPS}
        out.log.event("domain-plan", domain=domain["domain"], dns_host=domain["dns_host"], mail=domain["mail"],
                      old=domain["old"], new=domain["new"], services=domain["services"], steps=steps)
        out.say(f"\n{domain['domain']}  (DNS at {domain['dns_host']}; {domain['old']['label']} "
                f"{', '.join(domain['old']['addresses'])} -> {domain['new']['label']} "
                f"{', '.join(domain['new']['addresses'])}{'; mail' if domain['mail'] else ''})")
        for number, step in enumerate(STEPS, 1):
            out.say(f"  {number} {step:<17} {steps[step]}")
    out.say("\nRecords the owner sets, by DNS host (values only once a domain is tested with forced resolution):")
    for host in sorted(hosts):
        about = settings["dns_hosts"].get(host)
        out.say(f"== {host}" + (f" ({about})" if about else ""))
        for domain in hosts[host]:
            ready = ready_to_show(domain, peek_state(state, domain["domain"]))
            out.log.event("records", dns_host=host, domain=domain["domain"], ready=ready,
                          set=strip(domain["set"], ready), keep=strip(domain["keep"]))
            out.say(f"  {domain['domain']}: set" + ("" if ready else " (not yet: not tested with forced resolution)"))
            out.say("\n".join(f"    {record_line(r, ready)}" for r in domain["set"]))
            if domain["keep"]:
                out.say("  keep as they are (do not touch):")
                out.say("\n".join(f"    {record_line(r)}" for r in domain["keep"]))
    return common.OK


def ready_to_show(domain, entry):
    return step_index(effective_step(domain, entry)) >= step_index("tested-forced")


def strip(records, with_values=True):
    return [{"name": r["name"], "type": r["type"], "value": r["value"] if with_values else None, "ttl": r["ttl"]}
            for r in records]


class Context:
    def __init__(self, evidence, pieces, entry, start_step, forced_to):
        self.evidence, self.pieces, self.entry = evidence, pieces, entry
        self.start_step, self.forced_to = start_step, forced_to


def walk(domain, ctx):
    """Try each next step in turn; ([(from, to, evidence)], the step that stopped it or None)."""
    moves, step = [], ctx.start_step
    while next_step(step):
        target = next_step(step)
        result = CHECKS[target](domain, ctx)
        if result["status"] != "clean":
            return moves, dict(result, step=target)
        moves.append((step, target, result["evidence"]))
        step = target
    return moves, None


def alerts_for(domain, entry, start, final, points_new, stopped):
    alerts = []
    found = plan_alert(domain, entry)
    if found:
        alerts.append({"alert": found, "why": PLAN_ALERT_WHY[found].format(step=entry["step"])})
    if points_new and step_index(final) < step_index("new-side-started"):
        alerts.append({"alert": "never-started", "why": f"DNS already points at the new server, but {service_list(domain)} "
                       f"were never proven started there (step {final}): visitors get errors. Start and save them now."})
    elif points_new and step_index(start) < step_index("tested-forced"):
        alerts.append({"alert": "switched-early", "why": f"DNS already points at the new server, and the run started "
                       f"before the forced test (step {start}): test it now; switch back if it fails."})
    if stopped and stopped.get("keep_changed"):
        alerts.append({"alert": "keep-record-changed", "why": "; ".join(stopped["keep_changed"])})
    return alerts


def command_advance(args, settings, domains, out):
    held = flow.is_held(hold_path(args))
    writing = args.apply and not held
    if writing:
        with StateLock(args.state):
            return advance(args, settings, domains, out, held, writing)
    return advance(args, settings, domains, out, held, writing)


def advance(args, settings, domains, out, held, writing):
    state = load_state(args.state)
    evidence = read_evidence(args.evidence, args.forced, args.forced_to, domains, out.log)
    pieces = Pieces(evidence, settings)
    if held:
        out.log.event("held", hold=hold_path(args), note="the hold file exists: nothing moves, nothing is written")
        out.say(f"HELD ({hold_path(args)}): nothing moves; what the evidence says:")
    moved = refused = alerted = False
    for domain in domains:
        name, current = domain["domain"], peek_state(state, domain["domain"])
        start = effective_step(domain, current)
        ctx = Context(evidence, pieces, current, start, args.forced_to)
        moves, stopped = walk(domain, ctx)
        final = moves[-1][1] if moves else start
        _, points_new = dns_seen(domain, ctx)
        alerts = alerts_for(domain, current, start, final, points_new, stopped)
        report(out, name, moves, stopped, alerts, final, writing)
        moved, alerted = moved or bool(moves), alerted or bool(alerts)
        refused = refused or bool(stopped and stopped["status"] == "refused")
        if writing:
            record(domain, domain_state(state, name), moves, stopped, alerts, final, points_new, evidence)
    if writing:
        save_state(args.state, state)
        out.log.event("state-saved", path=args.state, steps={d["domain"]: state["domains"][d["domain"]]["step"] for d in domains})
    elif not held:
        out.log.event("dry-run", note="nothing written: add --apply to move the domains and save the state")
        out.say("dry run: nothing written (--apply moves them and saves the state)")
    if alerted or refused:
        return common.NO
    return common.NOT_YET if held or not moved else common.OK


def report(out, name, moves, stopped, alerts, final, writing):
    for alert in alerts:
        out.log.event("alert", domain=name, step=final, **alert)
        out.say(f"ALERT {name}: {alert['alert']}: {alert['why']}")
    for before, after, proof in moves:
        out.log.event("moved" if writing else "would-move", domain=name, step_from=before, step_to=after, evidence=proof)
        out.say(f"{'moved' if writing else 'would move'} {name}: {before} -> {after}  ({proof['text']})")
    if stopped and stopped["status"] == "refused":
        out.log.event("refused", domain=name, step=stopped["step"], why=stopped["why"])
        out.say(f"refused {name}: {stopped['step']}\n" + "\n".join(f"    {line}" for line in stopped["why"]))
    elif stopped:
        out.log.event("waiting", domain=name, step=stopped["step"], needs=stopped["why"])
        out.say(f"waiting {name}: {stopped['step']} needs {'; '.join(stopped['why'])}")


def record(domain, entry, moves, stopped, alerts, final, points_new, evidence):
    """Write one domain's outcome into its state: a reset after a plan change, the moves with their
    evidence and the plan fingerprint, the last refusal, the alerts, when DNS was seen new."""
    now, fp = flow.iso(flow.utc_now()), domain["fingerprint"]
    found = plan_alert(domain, entry)
    if found:
        entry["history"].append({"step": "inventoried", "from": entry["step"], "time": now, "plan": fp,
                                 "evidence": {"source": found, "text": PLAN_ALERT_WHY[found].format(step=entry["step"]),
                                              "files": []}})
        entry.update(step="inventoried", plan=fp, blocked=None, dns_seen_new=None)
    for before, after, proof in moves:
        entry["history"].append({"step": after, "from": before, "time": now, "plan": fp, "evidence": proof})
        entry.update(step=after, plan=fp)
    if stopped and stopped["status"] == "refused":
        entry["blocked"] = {"step": stopped["step"], "why": stopped["why"], "time": now,
                            "pending": stopped.get("pending", []), "keep_changed": stopped.get("keep_changed", [])}
    elif moves or (entry["blocked"] and step_index(entry["blocked"]["step"]) <= step_index(final)):
        entry["blocked"] = None
    if points_new and not entry["dns_seen_new"]:
        entry["dns_seen_new"] = {"time": now, "files": evidence.refs(evidence.shas)}
    for alert in alerts:
        last = entry["flags"][-1] if entry["flags"] else {}
        if (last.get("flag"), last.get("step")) != (alert["alert"], final):      # once per standing alert
            entry["flags"].append({"flag": alert["alert"], "step": final, "time": now, "why": alert["why"]})


def blocks(domain, entry):
    step = next_step(effective_step(domain, entry))
    if step is None:
        return "nothing: done"
    blocked = entry["blocked"]
    if blocked and blocked["step"] == step and not plan_alert(domain, entry):
        return f"{step} refused: " + "; ".join(blocked["why"])
    return f"{step} needs {needs(domain, step)}"


def command_status(args, domains, out):
    state = load_state(args.state)
    held, alerts = flow.is_held(hold_path(args)), False
    if held:
        out.log.event("held", hold=hold_path(args))
        out.say(f"HELD: {hold_path(args)} exists; advance and accept write nothing")
    for domain in ordered(domains, state):
        entry = peek_state(state, domain["domain"])
        alert, step = active_alert(domain, entry), effective_step(domain, entry)
        last = entry["history"][-1] if entry["history"] and not plan_alert(domain, entry) else None
        proof = f"{last['evidence'].get('text')} ({last.get('time')})" if last else "none yet"
        out.log.event("status", domain=domain["domain"], step=step, state_step=entry["step"], alert=alert,
                      evidence=last["evidence"] if last else None, blocks=blocks(domain, entry),
                      accepted=entry["accepted"], dns_seen_new=entry["dns_seen_new"])
        prefix = f"ALERT {alert}: " if alert else ""
        out.say(f"{prefix}{domain['domain']:<16} {step:<17} evidence: {proof}")
        if alert in PLAN_ALERT_WHY:
            out.say(f"    {PLAN_ALERT_WHY[alert].format(step=entry['step'])}")
        out.say(f"    blocks: {blocks(domain, entry)}")
        alerts = alerts or bool(alert)
    for name in sorted(set(state["domains"]) - {d["domain"] for d in domains}):
        out.log.event("status", domain=name, step=state["domains"][name]["step"], note="not in the plan")
        out.say(f"{name:<16} {state['domains'][name]['step']:<17} not in the plan any more")
    return common.NO if alerts else common.OK


def command_next(args, settings, domains, out):
    state, order = load_state(args.state), 0
    out.say("This flow changes nothing: the owner changes DNS; people start and stop services.")
    by_host = {}
    for domain in domains:
        by_host.setdefault(domain["dns_host"], []).append(domain)
    out.say("\nDNS, by host:")
    for host in sorted(by_host):
        steps = {d["domain"]: effective_step(d, peek_state(state, d["domain"])) for d in by_host[host]}
        ready = [name for name, step in steps.items() if step == "tested-forced"]
        not_yet = [name for name, step in steps.items() if step_index(step) < step_index("tested-forced")]
        about = settings["dns_hosts"].get(host)
        out.log.event("dns-host", dns_host=host, ready_to_switch=ready, do_not_change_yet=not_yet)
        out.say(f"== {host}" + (f" ({about})" if about else "") + f": ready to switch: {', '.join(ready) or 'none'}; "
                f"do not change yet: {', '.join(not_yet) or 'none'}")
    out.say("\nIn this order:")
    for domain in ordered(domains, state):
        entry = peek_state(state, domain["domain"])
        alert, step = active_alert(domain, entry), effective_step(domain, entry)
        kind, sentence, commands = action_for(domain, step)
        if kind == "none":
            continue
        order += 1
        fields = {"order": order, "domain": domain["domain"], "step": step, "action": kind,
                  "dns_host": domain["dns_host"], "commands": commands}
        if alert:
            fields["alert"] = alert
            sentence = f"ALERT {alert}. " + sentence[0].upper() + sentence[1:]
        if kind == "set-dns":
            fields.update(set=strip(domain["set"]), keep=strip(domain["keep"]))
        out.log.event("next", **fields)
        out.say(f"\n{order}. {domain['domain']} ({step}): {sentence}")
        if kind == "set-dns":
            out.say(f"   At {domain['dns_host']}, set exactly:")
            out.say("\n".join(f"     {record_line(r)}" for r in domain["set"]))
            if domain["keep"]:
                out.say("   Leave these as they are (do not touch):")
                out.say("\n".join(f"     {record_line(r)}" for r in domain["keep"]))
            out.say("   Then collect the answers at the delegated nameservers and run advance with them:")
        elif step_index(step) < step_index("tested-forced"):
            out.say(f"   DNS: do not change {domain['domain']} at {domain['dns_host']} yet (not tested with forced resolution).")
        out.say("\n".join(f"     {line}" for line in commands))
    if not order:
        out.say("\nNothing left: every domain is done.")
    return common.OK


def command_accept(args, domains, out, parser):
    domain = next((d for d in domains if d["domain"] == norm_name(args.domain)), None)
    if domain is None:
        parser.error(f"{args.domain} is not in the plan")
    if not (args.reason or "").strip():
        parser.error("accept needs --reason TEXT: the owner's reason is what makes a difference acceptable")
    bad = [item for item in args.item if ":" not in item]
    if bad:
        parser.error(f"--item {bad[0]}: expected KIND:KEY, as status shows it")
    if args.apply and flow.is_held(hold_path(args)):
        out.log.event("held", hold=hold_path(args), note="the hold file exists: accept writes nothing")
        out.say(f"HELD ({hold_path(args)}): nothing accepted; resume first")
        return common.NOT_YET
    if args.apply:
        with StateLock(args.state):
            return accept(args, domain, out, parser)
    return accept(args, domain, out, parser)


def accept(args, domain, out, parser):
    state = load_state(args.state)
    entry = peek_state(state, domain["domain"])
    step = effective_step(domain, entry)
    if step_index(step) >= step_index("synced"):
        out.log.event("refused", domain=domain["domain"], step="synced", why=[f"already {step}: nothing to accept"])
        out.say(f"refused: {domain['domain']} is already {step}")
        return common.NO
    pending = {p["item"]: p for p in (entry["blocked"] or {}).get("pending", []) if isinstance(p, dict) and "item" in p}
    items = args.item or list(pending)
    if not items:
        parser.error("name the differences with --item KIND:KEY (advance --apply lists them for status)")
    known = {a["item"] for a in entry["accepted"]}
    new = [{"item": item, "reason": args.reason.strip(), "time": flow.iso(flow.utc_now()), "seen": pending.get(item)}
           for item in dict.fromkeys(items) if item not in known]
    if args.apply:
        domain_state(state, domain["domain"])["accepted"].extend(new)
        save_state(args.state, state)
    out.log.event("accepted" if args.apply else "would-accept", domain=domain["domain"], items=[a["item"] for a in new],
                  reason=args.reason.strip())
    out.say(f"{'accepted' if args.apply else 'would accept (add --apply)'} for {domain['domain']}: "
            f"{', '.join(a['item'] for a in new) or 'nothing new'}; reason: {args.reason.strip()}")
    return common.OK


def hold_path(args):
    return args.hold or (args.state + ".hold" if args.state else None)


def command_hold(args, out, parser):
    path = hold_path(args)
    if not path:
        parser.error("hold and resume need --hold FILE or --state FILE")
    if args.command == "hold":
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(flow.iso(flow.utc_now()) + "\n")
        out.log.event("hold", hold=path, note="advance and accept write nothing while this file exists")
        out.say(f"held: {path}; advance moves nothing until resume")
    else:
        existed = os.path.exists(path)
        if existed:
            os.remove(path)
        out.log.event("resume", hold=path, was_held=existed)
        out.say(f"resumed: {path} {'removed' if existed else 'was not there'}")
    return common.OK


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument("domain", nargs="?", help="accept: the domain")
    parser.add_argument("--plan", metavar="FILE")
    parser.add_argument("--state", metavar="FILE")
    parser.add_argument("--evidence", nargs="+", default=[], metavar="FILE")
    parser.add_argument("--forced", nargs="+", default=[], metavar="FILE")
    parser.add_argument("--forced-to", metavar="ADDRESS")
    parser.add_argument("--item", action="append", default=[], metavar="KIND:KEY")
    parser.add_argument("--reason", metavar="TEXT")
    parser.add_argument("--hold", metavar="FILE")
    parser.add_argument("--log", metavar="FILE")
    common.add_format_option(parser)
    common.add_apply_option(parser, "write the state (advance, accept)")
    args = parser.parse_args()
    out = Output(args)
    if args.command in ("hold", "resume"):
        return command_hold(args, out, parser)
    if not args.plan:
        parser.error(f"{args.command} needs --plan FILE")
    if args.command != "plan" and not args.state:
        parser.error(f"{args.command} needs --state FILE")
    if args.command == "advance" and not (args.evidence or args.forced):
        parser.error("advance needs --evidence FILE ... (or --forced FILE ...)")
    if (args.domain is not None) != (args.command == "accept"):
        parser.error("only accept takes a DOMAIN")
    if args.forced_to:
        try:
            args.forced_to = str(ipaddress.ip_address(args.forced_to))
        except ValueError:
            parser.error(f"--forced-to {args.forced_to}: not an IP address")
    settings, domains, problems = load_plan(args.plan)
    if problems:
        for problem in problems:
            out.log.event("plan-problem", problem=problem)
            out.say(f"plan problem: {problem}")
        raise common.ToolError(f"{args.plan}: {len(problems)} problem(s); nothing done")
    try:
        if args.command == "plan":
            return command_plan(args, settings, domains, out)
        if args.command == "status":
            return command_status(args, domains, out)
        if args.command == "next":
            return command_next(args, settings, domains, out)
        if args.command == "accept":
            return command_accept(args, domains, out, parser)
        return command_advance(args, settings, domains, out)
    except Busy as busy:
        out.log.event("locked", lock=str(busy), note="another --apply run is writing the state; try again after it")
        print(f"cutover: {busy} exists: another --apply run is writing the state (remove it only if none is)",
              file=sys.stderr)
        return common.NOT_YET


if __name__ == "__main__":
    common.main_wrapper(main)
