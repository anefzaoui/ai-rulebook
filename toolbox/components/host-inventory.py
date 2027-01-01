#!/usr/bin/env python3
"""host-inventory: read-only facts about one server (files, mail, table rows, listening sockets,
services, pm2 apps, containers), one record per fact, to compare two servers with parity-diff.

What it does
  Runs ON the server and prints one record per fact:
    {"label": "host-a", "kind": "maildir", "key": "/var/vmail/example.org/user-1/.Sent",
     "value": 1204, "unit": "messages"}
  "label" names the server (--label, default its host name), "kind" says what was counted, "key"
  is the thing, "value" a number (with its "unit") or a state (unit null). Kinds, chosen with --only:
    files DIR      kinds "files" and "bytes": the files below each top-level folder of DIR (key
                   DIR/NAME), the files directly in DIR (key DIR/.) and the whole tree (key DIR).
                   Two kinds, so parity-diff can hold file counts exact and sizes within a margin.
    maildir ROOT   kind "maildir": the messages (files in cur/ and new/) of every mail folder below
                   ROOT, one key per folder, so a folder that is missing on one side shows, plus the
                   total (key ROOT).
    rows           kinds "tables" (tables per database, key mysql:DB or pg:DB) and "rows" (an exact
                   COUNT(*) per table, key mysql:DB.TABLE or pg:DB.SCHEMA.TABLE), through the local
                   `mysql` (--mysql-db) and `psql` (--pg-db) clients. Never the estimates of
                   information_schema, which can be off by half.
    sockets        kind "sockets": every listening TCP and UDP socket (`ss -ltnupH`), key
                   "PROTO ADDRESS:PORT", value the names of the programs holding it. No process ids,
                   no command lines.
    units          kind "units": each systemd service, socket and timer that is running or will
                   start at boot, value "ACTIVE ENABLEMENT" ("active enabled", "active disabled",
                   "inactive enabled"). A unit that is neither (inactive and disabled or static) is
                   left out. Kind "unit-triggers": a socket or timer that starts a unit with another
                   name than its own (key backup.timer, value nightly-backup.service); ssh.socket
                   starting ssh.service needs no record.
    pm2            kind "pm2": each pm2 app of --pm2-user (required when this runs as root; else
                   the user running this), key USER/NAME, value "STATUS saved" or "STATUS not-saved" (in pm2's saved list,
                   ~/.pm2/dump.pm2, or not; STATUS "absent" when saved but not running); key
                   daemon:USER, "running" or "not-running"; key boot:pm2-USER.service, the boot
                   unit's "ACTIVE ENABLEMENT".
    containers     kinds "containers" (key NAME, value "STATE RESTART-POLICY", for example
                   "running always" or "exited no"; key boot:docker.service, the daemon's boot
                   unit) and "container-ports" (key NAME, the published ports "HOSTIP:PORT->PORT/PROTO",
                   "*" for every address, "-" for none), from `docker inspect` of every container.
    compose DIR    kind "compose": each service of the Compose project in DIR (`docker compose
                   config`), key PROJECT/SERVICE, value its published ports ("-" for none).

Why
  A migration is done when the new server holds and runs what the old one did. Totals hide the
  gaps: a mail copy whose total looked right had dropped whole subfolders, and a bulk restore that
  said OK had skipped data. Counting the same facts the same way on both servers, item by item,
  turns "it looks fine" into a list of differences. Run it on each server, then compare:
    parity-diff.py old.jsonl new.jsonl --format text

Usage
  ssh host-a sudo python3 -I - --only units,sockets,pm2,containers --pm2-user <apps-user> < host-inventory.py > old.jsonl
  ssh host-a sudo python3 -I - --only rows --mysql-db all < host-inventory.py >> old.jsonl
  ssh host-a sudo python3 -I - --maildir /var/vmail --files /var/www < host-inventory.py >> old.jsonl
  host-inventory.py --only units --format text                    on the server itself
  The piece reads itself from standard input over ssh: it imports nothing from the toolbox, so the
  server needs only Python 3.9 or newer. It never connects anywhere itself.

Options
  --only KIND[,KIND]  the kinds to collect (files, maildir, rows, sockets, units, pm2, containers,
                      compose). --files, --maildir and --compose add their kind by themselves.
  --files DIR, --maildir ROOT, --compose DIR   the folders for those kinds (each can repeat).
  --mysql-db NAME|all, --pg-db NAME|all        the databases for "rows" (each can repeat; "all":
                      every database but the server's own system ones). One is needed for "rows".
  --mysql-defaults-file FILE  passed to mysql as --defaults-extra-file (this piece never reads it).
  --pg-user USER      the user psql runs as (default: postgres).
  --pm2-user USER     whose pm2 to read (can repeat). Needed for pm2 when this runs as root (under
                      sudo); otherwise the default is the user running this.
  --pm2-bin PATH      the pm2 program, when it is not on root's PATH (an nvm install); a `node`
                      next to it is used to run it.
  --label NAME        the server's name in the records (default: its host name).

Reads: file and folder sizes (never their contents), the outputs of the programs below, and pm2's
saved list (only the app names are kept). Never environment variables, file contents, command
lines or process ids: pm2, docker and compose print environments; only names, states and ports
are kept. Changes nothing. When pm2's daemon is not running, pm2 is not called (that would start
one): the saved list alone is reported.
Calls: ss, systemctl, mysql, psql, pm2, docker, sudo (only to run psql or pm2 as another user).
No network.
Exit codes: 0 every requested kind collected; 2 bad command line; 4 a kind failed (its program is
missing or failed, or a folder could not be read): the other kinds are still printed, and each
failure is one line on standard error.
"""
import argparse
import json
import os
import pwd
import re
import socket
import stat
import subprocess
import sys

# The same exit codes as the rest of the toolbox (lib/common.py); copied, because this file runs
# on a server through `python3 -` and cannot import anything from the toolbox.
OK, USAGE, FAILED = 0, 2, 4

KINDS = ("files", "maildir", "rows", "sockets", "units", "pm2", "containers", "compose")

# Databases that belong to the database server itself, skipped by "all".
MYSQL_SYSTEM = ("information_schema", "performance_schema", "mysql", "sys")

# systemd states: "running now" and "starts at boot".
ACTIVE_STATES = ("active", "activating", "deactivating", "reloading", "refreshing", "failed")
BOOT_ENABLED = ("enabled", "enabled-runtime", "linked", "linked-runtime")


class ToolError(Exception):
    """A failure we can explain in one line."""


class PartialError(ToolError):
    """A kind that collected something, but not everything: print what it has, then fail."""

    def __init__(self, records, message):
        super().__init__(message)
        self.records = records


def run(argv, stdin_text=None, cwd=None):
    """Run a command given as a list (no shell); return its standard output, or raise ToolError
    with the first line of its error. Tests replace this function with a fake."""
    try:
        done = subprocess.run(argv, input=stdin_text, capture_output=True, text=True, cwd=cwd,
                              encoding="utf-8", errors="replace", check=False)
    except FileNotFoundError:
        raise ToolError(f"'{argv[0]}' was not found: is it installed and on PATH?")
    if done.returncode != 0:
        message = (done.stderr or done.stdout).strip().splitlines()
        first = message[0] if message else f"exit code {done.returncode}"
        raise ToolError(f"{argv[0]} {argv[1] if len(argv) > 1 else ''} failed: {first}")
    return done.stdout


def current_user():
    return pwd.getpwuid(os.geteuid()).pw_name


def running_as_root():
    return os.geteuid() == 0


def home_of(user):
    """A user's home folder from the password database (never from $HOME)."""
    try:
        return pwd.getpwnam(user).pw_dir
    except KeyError:
        raise ToolError(f"no user named '{user}'")


def as_user(user, argv):
    """argv run as `user`: directly when that is us, else through `sudo -n -u USER -H` (never a
    password prompt; -H gives the program that user's home)."""
    if user == current_user():
        return argv
    return ["sudo", "-n", "-u", user, "-H", "--"] + argv


def record(kind, key, value, unit=None):
    return {"kind": kind, "key": key, "value": value, "unit": unit}


# --- files and maildir --------------------------------------------------------------------------

def count_tree(top, problems):
    """(files, bytes) of the regular files below `top`; symbolic links are not followed."""
    files = size = 0
    for folder, _, names in os.walk(top, onerror=lambda error: problems.append(error.filename)):
        for name in names:
            try:
                info = os.lstat(os.path.join(folder, name))
            except OSError as error:
                problems.append(error.filename)
                continue
            if stat.S_ISREG(info.st_mode):  # not a link, a socket or a device
                files += 1
                size += info.st_size
    return files, size


def collect_files(roots):
    out, problems = [], []
    for root in roots:
        root = root.rstrip("/") or "/"
        if not os.path.isdir(root):
            raise ToolError(f"{root} is not a folder")
        here_files = here_bytes = total_files = total_bytes = 0
        for entry in sorted(os.listdir(root)):
            path = os.path.join(root, entry)
            if os.path.isdir(path) and not os.path.islink(path):
                files, size = count_tree(path, problems)
                out += [record("files", path, files, "files"), record("bytes", path, size, "bytes")]
                total_files, total_bytes = total_files + files, total_bytes + size
            elif os.path.isfile(path) and not os.path.islink(path):
                here_files, here_bytes = here_files + 1, here_bytes + os.lstat(path).st_size
        out += [record("files", root + "/.", here_files, "files"), record("bytes", root + "/.", here_bytes, "bytes"),
                record("files", root, total_files + here_files, "files"),
                record("bytes", root, total_bytes + here_bytes, "bytes")]
    if problems:
        raise PartialError(out, f"{len(problems)} path(s) could not be read (first: {problems[0]}; run with "
                                f"sudo): the counts are too low")
    return out


def messages_in(folder):
    """Messages of one mail folder: the regular files in its cur/ and new/."""
    count = 0
    for sub in ("cur", "new"):
        path = os.path.join(folder, sub)
        if os.path.isdir(path):
            count += sum(1 for name in os.listdir(path) if os.path.isfile(os.path.join(path, name)))
    return count


def collect_maildir(roots):
    out, problems = [], []
    for root in roots:
        root = root.rstrip("/") or "/"
        if not os.path.isdir(root):
            raise ToolError(f"{root} is not a folder")
        total = 0
        for folder, subfolders, _ in os.walk(root, onerror=lambda error: problems.append(error.filename)):
            is_mail_folder = "cur" in subfolders or "new" in subfolders
            # Never walk into a folder's own cur/, new/ and tmp/: they hold messages, not folders.
            subfolders[:] = sorted(name for name in subfolders if name not in ("cur", "new", "tmp"))
            if is_mail_folder:
                try:
                    count = messages_in(folder)
                except OSError as error:
                    problems.append(error.filename)
                    continue
                out.append(record("maildir", root + "/." if folder == root else folder, count, "messages"))
                total += count
        out.append(record("maildir", root, total, "messages"))
    if problems:
        raise PartialError(out, f"{len(problems)} folder(s) could not be read (first: {problems[0]}; run with "
                                f"sudo): the counts are too low")
    return out


# --- rows -------------------------------------------------------------------------------------

def unescape_batch(text):
    """mysql -B writes a tab, a line feed and a backslash inside a value as \\t, \\n and \\\\."""
    return re.sub(r"\\(.)", lambda m: {"t": "\t", "n": "\n", "0": "\0"}.get(m.group(1), m.group(1)), text)


def mysql_argv(args):
    argv = ["mysql"]
    if args.mysql_defaults_file:
        argv.append("--defaults-extra-file=" + args.mysql_defaults_file)  # must come first
    return argv + ["-N", "-B"]


def counts_query(quoted_tables):
    """One query that counts every table, each row tagged with its table's position in the list
    (so odd table names never need to be read back from the output)."""
    return " UNION ALL ".join(f"SELECT {i}, COUNT(*) FROM {name}" for i, name in enumerate(quoted_tables)) + ";\n"


def quoted(name, mark):
    """An SQL identifier in quotes (` for MySQL, " for PostgreSQL), its own quote marks doubled."""
    return mark + name.replace(mark, mark + mark) + mark


def read_counts(output, tables, kind_prefix, db):
    out = []
    for line in output.splitlines():
        if line.strip():
            index, count = line.split("\t")[:2]
            out.append(record("rows", f"{kind_prefix}:{db}.{tables[int(index)]}", int(count), "rows"))
    return out


def collect_mysql(args):
    base = mysql_argv(args)
    names = []
    for name in args.mysql_db:
        if name == "all":
            listed = [unescape_batch(line) for line in run(base + ["-e", "SHOW DATABASES"]).splitlines() if line]
            names += [db for db in listed if db not in MYSQL_SYSTEM]
        else:
            names.append(name)
    out = []
    for db in sorted(set(names)):
        tables = []
        for line in run(base + ["--database=" + db, "-e", "SHOW FULL TABLES"]).splitlines():
            if line.strip():
                name, table_type = line.rsplit("\t", 1)
                if table_type == "BASE TABLE":  # views are skipped: they hold no rows of their own
                    tables.append(unescape_batch(name))
        out.append(record("tables", f"mysql:{db}", len(tables), "tables"))
        if tables:
            query = counts_query([quoted(table, "`") for table in tables])
            output = run(base + ["--database=" + db], stdin_text=query)
            out += read_counts(output, tables, "mysql", db)
    return out


def psql(args, db, query=None, stdin_text=None):
    argv = ["psql", "-X", "-q", "-A", "-t", "-F", "\t", "-v", "ON_ERROR_STOP=1", "-d", db]
    if query:
        argv += ["-c", query]
    return run(as_user(args.pg_user, argv), stdin_text=stdin_text)


def collect_pg(args):
    names = []
    for name in args.pg_db:
        if name == "all":
            query = "SELECT datname FROM pg_database WHERE datallowconn AND NOT datistemplate ORDER BY 1"
            names += [line for line in psql(args, "postgres", query).splitlines() if line]
        else:
            names.append(name)
    out = []
    for db in sorted(set(names)):
        query = ("SELECT schemaname, tablename FROM pg_tables "
                 "WHERE schemaname NOT IN ('pg_catalog', 'information_schema') ORDER BY 1, 2")
        tables = [tuple(line.split("\t", 1)) for line in psql(args, db, query).splitlines() if line]
        names_shown = [f"{schema}.{table}" for schema, table in tables]
        out.append(record("tables", f"pg:{db}", len(tables), "tables"))
        if tables:
            query = counts_query([quoted(schema, '"') + "." + quoted(table, '"') for schema, table in tables])
            output = psql(args, db, stdin_text=query)
            out += read_counts(output, names_shown, "pg", db)
    return out


def collect_rows(args):
    out = []
    if args.mysql_db:
        out += collect_mysql(args)
    if args.pg_db:
        out += collect_pg(args)
    return out


# --- sockets ------------------------------------------------------------------------------------

PROGRAM = re.compile(r'\("((?:[^"\\]|\\.)*)",pid=')


def parse_ss(text):
    """`ss -ltnupH` lines -> socket records. Only the protocol, the local address and port, and the
    names of the programs; ss's process ids, file descriptors and counters are dropped."""
    found = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 5:
            continue
        key = f"{fields[0]} {fields[4]}"
        programs = set(PROGRAM.findall(" ".join(fields[6:])))
        found.setdefault(key, set()).update(programs)
    return [record("sockets", key, ",".join(sorted(names)) or "-") for key, names in sorted(found.items())]


def collect_sockets(_args):
    return parse_ss(run(["ss", "-ltnupH"]))


# --- units ------------------------------------------------------------------------------------

UNIT_TYPES = (".service", ".socket", ".timer")
UNIT_TYPE_LIST = "service,socket,timer"


def parse_unit_files(text):
    """`systemctl list-unit-files --type=service,socket,timer --no-legend` -> {unit: enablement}."""
    states = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0].endswith(UNIT_TYPES):
            states[fields[0]] = fields[1]
    return states


def parse_units(text):
    """`systemctl list-units --type=service,socket,timer --all --no-legend --plain` -> {unit: active state}."""
    states = {}
    for line in text.splitlines():
        fields = line.replace("●", " ").split()  # an older systemd marks failed units with a dot
        if len(fields) >= 3 and fields[0].endswith(UNIT_TYPES) and fields[1] != "not-found":
            states[fields[0]] = fields[2]
    return states


def enablement_of(unit, files):
    """A unit's enablement; an instance (getty@tty1.service) takes its template's (getty@.service)."""
    if unit in files:
        return files[unit]
    if "@" in unit:
        return files.get(unit.split("@", 1)[0] + "@." + unit.rsplit(".", 1)[-1], "-")
    return "-"


def unit_records(files_text, units_text):
    files, active = parse_unit_files(files_text), parse_units(units_text)
    out = []
    for unit in sorted(set(files) | set(active)):
        enablement = enablement_of(unit, files)
        state = active.get(unit, "inactive")
        if enablement == "alias" or re.search(r"@\.\w+$", unit):
            continue  # another name of a unit listed under its own name; a template (its instances count)
        if state in ACTIVE_STATES or enablement in BOOT_ENABLED:
            out.append(record("units", unit, f"{state} {enablement}"))
    return out


def parse_triggers(text):
    """`systemctl show --property=Id,Triggers -- UNIT...` -> {unit: [the units it starts]}."""
    found, unit = {}, None
    for line in text.splitlines():
        if line.startswith("Id="):
            unit = line[len("Id="):].strip()
        elif line.startswith("Triggers=") and unit:
            found[unit] = sorted(line[len("Triggers="):].split())
        elif not line.strip():
            unit = None
    return found


def trigger_records(triggers):
    """kind "unit-triggers" for a socket or timer that starts a unit with another name than its own
    (ssh.socket starting ssh.service needs no record: boot-drift matches the names)."""
    out = []
    for unit, started in sorted(triggers.items()):
        own = unit.rsplit(".", 1)[0] + ".service"
        if started and started != [own]:
            out.append(record("unit-triggers", unit, ",".join(started)))
    return out


def collect_units(_args, notes):
    files = run(["systemctl", "list-unit-files", "--type=" + UNIT_TYPE_LIST, "--no-legend", "--no-pager"])
    units = run(["systemctl", "list-units", "--type=" + UNIT_TYPE_LIST, "--all", "--no-legend", "--no-pager",
                 "--plain"])
    out = unit_records(files, units)
    starters = [item["key"] for item in out if item["key"].endswith((".socket", ".timer"))]
    if starters:
        try:
            out += trigger_records(parse_triggers(run(["systemctl", "show", "--property=Id,Triggers", "--"]
                                                      + starters)))
        except ToolError as error:
            notes.append(f"units: what the sockets and timers start was not read: {error}")
    return out


def boot_unit(kind, unit, notes):
    """One unit's "ACTIVE ENABLEMENT", for the boot unit of pm2 or docker; None without systemctl."""
    try:
        text = run(["systemctl", "show", "--property=LoadState,ActiveState,UnitFileState", "--", unit])
    except ToolError as error:
        notes.append(f"{kind}: boot unit {unit} not checked: {error}")
        return None
    values = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    if values.get("LoadState") == "not-found":
        return record(kind, "boot:" + unit, "inactive not-found")
    return record(kind, "boot:" + unit, f"{values.get('ActiveState', '-')} {values.get('UnitFileState') or '-'}")


# --- pm2 --------------------------------------------------------------------------------------

def parse_pm2_jlist(text):
    """`pm2 jlist` -> {name: status}. pm2 may print banner lines (an update notice, "[PM2] ...")
    before its one line of JSON, so the first line that parses as a JSON list is the answer.
    Only each app's name and status are kept: the rest holds its environment."""
    for line in text.splitlines():
        if line.lstrip().startswith("["):
            try:
                apps = json.loads(line)
            except ValueError:
                continue
            if isinstance(apps, list):
                statuses = {}
                for app in apps:
                    name = str(app.get("name"))
                    status = str((app.get("pm2_env") or {}).get("status", "unknown"))
                    statuses.setdefault(name, set()).add(status)  # cluster instances share a name
                return {name: ",".join(sorted(states)) for name, states in statuses.items()}
    raise ToolError("pm2 jlist printed no JSON list")


def parse_pm2_dump(text):
    """pm2's saved list (dump.pm2) -> the set of app names. The file also holds each app's
    environment; only "name" is read, and nothing of it is ever printed."""
    try:
        apps = json.loads(text) if text.strip() else []
    except ValueError:
        raise ToolError("pm2's saved list (dump.pm2) is not JSON")
    if not isinstance(apps, list):
        raise ToolError("pm2's saved list (dump.pm2) is not a JSON list")
    return {str(app.get("name")) for app in apps if isinstance(app, dict)}


def pm2_records(user, statuses, saved):
    out = []
    for name in sorted(set(statuses) | saved):
        status = statuses.get(name, "absent")
        out.append(record("pm2", f"{user}/{name}", f"{status} {'saved' if name in saved else 'not-saved'}"))
    return out


def daemon_running(pm2_home):
    """Whether pm2's daemon runs, from its pid file and a signal-0 probe (which only asks whether
    the process exists). No process list is read."""
    try:
        with open(os.path.join(pm2_home, "pm2.pid"), encoding="utf-8") as handle:
            pid = int(handle.read().strip())
        os.kill(pid, 0)
    except PermissionError:
        return True   # it exists, under another user
    except (OSError, ValueError):
        return False
    return True


def pm2_command(args):
    if not args.pm2_bin:
        return ["pm2"]
    node = os.path.join(os.path.dirname(args.pm2_bin), "node")
    return [node, args.pm2_bin] if os.path.isfile(node) else [args.pm2_bin]


def collect_pm2(args, notes):
    out = []
    for user in args.pm2_user or [current_user()]:
        pm2_home = os.path.join(home_of(user), ".pm2")
        dump = os.path.join(pm2_home, "dump.pm2")
        saved = set()
        if os.path.isfile(dump):
            try:
                with open(dump, encoding="utf-8", errors="replace") as handle:
                    saved = parse_pm2_dump(handle.read())
            except OSError as error:
                raise ToolError(f"cannot read {dump}: {error.strerror} (run with sudo)")
        running = daemon_running(pm2_home)
        statuses = parse_pm2_jlist(run(as_user(user, pm2_command(args) + ["jlist"]))) if running else {}
        out.append(record("pm2", f"daemon:{user}", "running" if running else "not-running"))
        out += pm2_records(user, statuses, saved)
        unit = boot_unit("pm2", f"pm2-{user}.service", notes)
        if unit:
            out.append(unit)
    return out


# --- containers and compose ------------------------------------------------------------------

def published(bindings):
    """Docker's port bindings {"80/tcp": [{"HostIp": "", "HostPort": "8080"}]} -> sorted
    "*:8080->80/tcp" strings ("*" when bound to every address)."""
    ports = []
    for target, hosts in (bindings or {}).items():
        for host in hosts or []:
            ports.append(f"{host.get('HostIp') or '*'}:{host.get('HostPort') or '?'}->{target}")
    return ",".join(sorted(ports)) or "-"


def container_records(inspected):
    """`docker inspect` output (a JSON list) -> records. Only name, state, restart policy and the
    configured port bindings (kept also while a container is stopped) are read: never its
    environment, command, labels or mounts."""
    out = []
    for item in sorted(inspected, key=lambda c: c.get("Name", "")):
        name = item.get("Name", "?").lstrip("/")
        host = item.get("HostConfig") or {}
        state = (item.get("State") or {}).get("Status", "unknown")
        policy = (host.get("RestartPolicy") or {}).get("Name") or "no"
        out.append(record("containers", name, f"{state} {policy}"))
        out.append(record("container-ports", name, published(host.get("PortBindings"))))
    return out


def parse_json_list(text, what):
    try:
        value = json.loads(text) if text.strip() else []
    except ValueError:
        raise ToolError(f"{what} is not JSON")
    if not isinstance(value, list):
        raise ToolError(f"{what} is not a JSON list")
    return value


def collect_containers(_args, notes):
    ids = run(["docker", "ps", "-aq", "--no-trunc"]).split()
    inspected = parse_json_list(run(["docker", "inspect", "--"] + ids), "docker inspect") if ids else []
    out = container_records(inspected)
    unit = boot_unit("containers", "docker.service", notes)
    return out + ([unit] if unit else [])


def compose_records(config):
    """`docker compose config --format json` -> one record per service with its published ports.
    The config holds interpolated environment values; only names and ports are read."""
    project = config.get("name") or "-"
    out = []
    for service, spec in sorted((config.get("services") or {}).items()):
        ports = []
        for port in spec.get("ports") or []:
            if isinstance(port, dict) and port.get("published"):
                ports.append(f"{port.get('host_ip') or '*'}:{port['published']}->"
                             f"{port.get('target')}/{port.get('protocol') or 'tcp'}")
        out.append(record("compose", f"{project}/{service}", ",".join(sorted(ports)) or "-"))
    return out


def collect_compose(args):
    out = []
    for folder in args.compose:
        text = run(["docker", "compose", "config", "--format", "json"], cwd=folder)
        try:
            out += compose_records(json.loads(text))
        except (ValueError, AttributeError):
            raise ToolError(f"docker compose config in {folder} did not print a JSON object")
    return out


# --- main -------------------------------------------------------------------------------------

def parse_args(argv):
    parser = argparse.ArgumentParser(prog="host-inventory.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", default="", metavar="KIND[,KIND]", help="the kinds to collect")
    parser.add_argument("--files", action="append", default=[], metavar="DIR")
    parser.add_argument("--maildir", action="append", default=[], metavar="ROOT")
    parser.add_argument("--compose", action="append", default=[], metavar="DIR")
    parser.add_argument("--mysql-db", action="append", default=[], metavar="NAME|all")
    parser.add_argument("--mysql-defaults-file", metavar="FILE")
    parser.add_argument("--pg-db", action="append", default=[], metavar="NAME|all")
    parser.add_argument("--pg-user", default="postgres", metavar="USER")
    parser.add_argument("--pm2-user", action="append", default=[], metavar="USER")
    parser.add_argument("--pm2-bin", metavar="PATH")
    parser.add_argument("--label", metavar="NAME", help="the server's name (default: its host name)")
    parser.add_argument("--format", choices=("jsonl", "text"), default="jsonl",
                        help="jsonl (default): one JSON object per line, for pipes; text: for people")
    args = parser.parse_args(argv)
    kinds = [kind.strip() for kind in args.only.split(",") if kind.strip()]
    unknown = [kind for kind in kinds if kind not in KINDS]
    if unknown:
        parser.error(f"unknown kind(s): {', '.join(unknown)} (kinds: {', '.join(KINDS)})")
    for kind, folders in (("files", args.files), ("maildir", args.maildir), ("compose", args.compose)):
        if folders and kind not in kinds:
            kinds.append(kind)
        if kind in kinds and not folders:
            parser.error(f"--only {kind} needs --{kind} {'ROOT' if kind == 'maildir' else 'DIR'}")
    if "rows" in kinds and not (args.mysql_db or args.pg_db):
        parser.error("--only rows needs --mysql-db NAME|all or --pg-db NAME|all")
    if not kinds:
        parser.error("say what to collect: --only KIND[,KIND] (or --files, --maildir, --compose)")
    if "pm2" in kinds and not args.pm2_user and running_as_root():
        # Under sudo the user running this is root, whose pm2 is almost never the apps' one: both
        # servers would look clean while the apps' own pm2 was never read.
        parser.error("say whose pm2 (--pm2-user USER): under root the default would read root's pm2, "
                     "not the apps' (--pm2-user root if it really is root's)")
    args.kinds = [kind for kind in KINDS if kind in kinds]
    return args


def collect(kind, args, notes):
    if kind == "files":
        return collect_files(args.files)
    if kind == "maildir":
        return collect_maildir(args.maildir)
    if kind == "rows":
        return collect_rows(args)
    if kind == "sockets":
        return collect_sockets(args)
    if kind == "units":
        return collect_units(args, notes)
    if kind == "pm2":
        return collect_pm2(args, notes)
    if kind == "containers":
        return collect_containers(args, notes)
    return collect_compose(args)


def show(item, output_format):
    if output_format == "text":
        unit = f" {item['unit']}" if item["unit"] else ""
        print(f"{item['kind']:<15} {item['key']}  {item['value']}{unit}")
    else:
        print(json.dumps(item))


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    label = args.label or socket.gethostname()
    code = OK
    for kind in args.kinds:
        notes = []
        try:
            found = collect(kind, args, notes)
        except PartialError as error:
            found = error.records
            notes.append(f"error: {kind}: {error}")
            code = FAILED
        except ToolError as error:
            found = []
            notes.append(f"error: {kind}: {error}")
            code = FAILED
        except OSError as error:  # a folder or file that could not be read
            found = []
            notes.append(f"error: {kind}: cannot read {error.filename}: {error.strerror} (run with sudo)")
            code = FAILED
        except (ValueError, IndexError):  # a program printed something other than what it should
            found = []
            notes.append(f"error: {kind}: a program's output was not in the expected form")
            code = FAILED
        for item in found:
            show(dict({"label": label}, **item), args.format)
        for note in notes:
            print(note, file=sys.stderr)
    return code


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(FAILED)
