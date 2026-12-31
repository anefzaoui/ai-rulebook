#!/usr/bin/env python3
"""boot-drift: what runs on a server now against what will start when it boots, from its saved
state, without rebooting it.

What it does
  Reads host-inventory records (kinds units, pm2 and containers) on standard input, or the raw
  outputs of the programs (--units, --unit-files, --pm2-jlist, --pm2-dump, --docker-inspect), and
  prints one record per mismatch:
    {"what": "pm2", "name": "app-user/app-2", "running": "online", "at_boot": "not restored",
     "why": "online, but not in pm2's saved list: after a reboot it is gone (pm2 save)"}
  "what" is unit, pm2, container or boot unit. It reports:
    - a service, socket or timer that runs but is disabled (or enabled only until the next
      reboot); a disabled service that an enabled socket or timer starts is fine (ssh.service
      and ssh.socket on Ubuntu 22.10 and later): the socket or timer of the same name, or one
      whose host-inventory "unit-triggers" record names the service;
    - a service, socket or timer that is stopped or failed but enabled: a reboot starts it (on an
      old server, a service that moved away and still starts there);
    - a pm2 app that is online but not saved, or saved but not online (a reboot restores it);
    - a container that runs with restart policy "no", or is stopped with "always" (a reboot
      revives it) or "unless-stopped" (a reboot revives it unless it was stopped by hand);
    - the boot unit of pm2 (pm2-USER.service) or of docker (docker.service) that is not enabled,
      or enabled but inactive while pm2 or docker runs: started by hand, outside its unit;
    - pm2's boot unit enabled for a user whose pm2 has no app running or saved: enabled at boot
      with nothing to start (a user whose apps moved away). A pm2-USER.service for a user with no
      pm2 records at all is judged like any other service.
  A kind with no records is not checked; standard error says so.

Why
  The owner's rule: never reboot a production server to prove it starts. So the proof has to come
  from state. Real cases: an app copied to a new server was never started or saved in its process
  manager and served errors for weeks after its DNS moved; old containers kept an always-restart
  policy and would have revived old versions at the next reboot; a process manager started by hand
  left its boot unit inactive. Each of these is a line here.

Usage
  ssh host-a sudo python3 -I - --only units,pm2,containers --pm2-user <apps-user> < host-inventory.py |
      boot-drift.py --format text
  boot-drift.py --format text < old.jsonl                    a saved inventory
  boot-drift.py --units units.txt --unit-files unit-files.txt --docker-inspect inspect.json
  boot-drift.py --pm2-jlist jlist.txt --pm2-dump dump.pm2 --pm2-user app-user
  boot-drift.py --ignore 'e2scrub*' --ignore 'apt-*' < old.jsonl     known one-shot jobs

Options
  --units FILE --unit-files FILE   the outputs of `systemctl list-units --type=service,socket,timer
                                   --all --no-legend --plain` and `systemctl list-unit-files
                                   --type=service,socket,timer --no-legend` (both together). A
                                   socket or timer then counts for the service of its own name.
  --pm2-jlist FILE --pm2-dump FILE  the output of `pm2 jlist` and pm2's saved list (both together;
                                   only names and statuses are read). --pm2-user USER names whose
                                   they are (default: root), for the boot unit pm2-USER.service.
  --docker-inspect FILE            the output of `docker inspect $(docker ps -aq)`.
  --ignore GLOB                    leave out the names that match (can repeat).
  With any of these files, standard input is not read. The files are read with host-inventory's
  own readers (loaded from the file next to this one), so both read them the same way.

Reads: standard input or the files named. Changes nothing.
Calls: nothing. No network.
Exit codes: 0 what runs is what starts at boot; 1 a mismatch; 2 bad command line; 4 bad input (not
JSON, an unreadable file, or nothing to check).
"""
import fnmatch
import importlib.util
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # find lib/ even under `python -I`
from lib import common  # noqa: E402

RUNNING = ("active", "activating", "reloading", "refreshing")
NOT_AT_BOOT = ("disabled", "enabled-runtime", "linked-runtime", "masked", "masked-runtime")
AT_BOOT = ("enabled", "linked")
PM2_ONLINE = ("online", "launching")
CONTAINER_UP = ("running", "restarting")
PM2_UNIT = re.compile(r"^pm2-(.+)\.service$")


def host_inventory():
    """host-inventory.py, loaded as a module for its readers of the raw outputs."""
    spec = importlib.util.spec_from_file_location("host_inventory", os.path.join(HERE, "host-inventory.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_file(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError as error:
        raise common.ToolError(f"cannot read {path}: {error.strerror}")


def records_from_files(args):
    """The same records host-inventory would print, from saved outputs of the programs."""
    inventory = host_inventory()
    found = []
    try:
        if args.units:
            found += inventory.unit_records(read_file(args.unit_files), read_file(args.units))
        if args.pm2_jlist:
            statuses = inventory.parse_pm2_jlist(read_file(args.pm2_jlist))
            saved = inventory.parse_pm2_dump(read_file(args.pm2_dump))
            found.append(inventory.record("pm2", f"daemon:{args.pm2_user}", "running"))
            found += inventory.pm2_records(args.pm2_user, statuses, saved)
        if args.docker_inspect:
            found += inventory.container_records(inventory.parse_json_list(read_file(args.docker_inspect),
                                                                           args.docker_inspect))
    except inventory.ToolError as error:
        raise common.ToolError(str(error))
    return found


def split_state(value):
    """ "active enabled" -> ("active", "enabled"); a missing second word is "-"."""
    words = str(value).split()
    return (words[0] if words else "-"), (words[1] if len(words) > 1 else "-")


def mismatch(what, name, running, at_boot, why):
    return {"what": what, "name": name, "running": running, "at_boot": at_boot, "why": why}


def started_by(name, units, triggers):
    """The enabled socket or timer that starts service `name` at boot, or None: the one of the same
    name (ssh.socket for ssh.service), or one whose recorded triggers name it."""
    if not name.endswith(".service"):
        return None
    base = name[:-len(".service")]
    candidates = [base + ".socket", base + ".timer"] + sorted(unit for unit, started in triggers.items()
                                                              if name in started)
    for unit in candidates:
        if unit in units and split_state(units[unit])[1] in AT_BOOT:
            return unit
    return None


def check_units(units, boot_units, triggers):
    out = []
    for name, value in sorted(units.items()):
        if name in boot_units:
            continue  # pm2's and docker's own units: judged with what they start
        active, enablement = split_state(value)
        if active in RUNNING and enablement in NOT_AT_BOOT and not enablement.startswith("masked") \
                and started_by(name, units, triggers):
            continue  # disabled itself, but its enabled socket or timer starts it (ssh.socket on Ubuntu)
        if active in RUNNING and enablement in NOT_AT_BOOT:
            why = ("runs now, but is enabled only until the next reboot" if enablement.endswith("-runtime")
                   else f"runs now, but is {enablement}: it does not start at boot")
            out.append(mismatch("unit", name, active, "does not start", why))
        elif enablement in AT_BOOT and active in ("inactive", "failed"):
            why = ("failed now, but enabled: a reboot tries it again" if active == "failed" else
                   "stopped now, but enabled: a reboot starts it again (one that moved to another server, "
                   "or a one-shot job that ran and exited)")
            out.append(mismatch("unit", name, active, "starts", why))
    return out


def check_pm2(apps):
    out = []
    for name, value in sorted(apps.items()):
        status, saved = split_state(value)
        if status in PM2_ONLINE and saved != "saved":
            out.append(mismatch("pm2", name, status, "not restored",
                                "online, but not in pm2's saved list: after a reboot it is gone (pm2 save)"))
        elif saved == "saved" and status == "absent":
            out.append(mismatch("pm2", name, status, "restored",
                                "in pm2's saved list but not running now: a reboot starts it again"))
        elif saved == "saved" and status not in PM2_ONLINE:
            out.append(mismatch("pm2", name, status, "restored",
                                f"saved while {status}: at boot pm2 restores its saved list, which can start it again"))
    return out


def check_boot_unit(unit, value, owner, runs_now):
    """The boot unit of pm2 or docker, when that manager has something to start at boot."""
    active, enablement = split_state(value)
    if enablement == "not-found":
        return mismatch("boot unit", unit, active, "does not start",
                        f"does not exist: nothing {owner} runs comes back after a reboot")
    if enablement not in AT_BOOT:
        return mismatch("boot unit", unit, active, "does not start",
                        f"is {enablement}: nothing {owner} runs comes back after a reboot")
    if runs_now and active not in RUNNING:
        return mismatch("boot unit", unit, active, "starts",
                        f"enabled, but {active} while {owner} runs: it was started by hand, outside its "
                        "boot unit; check that the unit itself starts (systemctl status), without a reboot")
    return None


def check_idle_pm2_unit(unit, value, user):
    """pm2's boot unit for a user whose pm2 has nothing running and nothing saved."""
    active, enablement = split_state(value)
    if enablement in AT_BOOT:
        return mismatch("boot unit", unit, active, "starts",
                        f"enabled at boot with nothing to start: the pm2 of {user} has no app running or saved "
                        f"(its apps moved away?); disable it (systemctl disable {unit}) if nothing belongs here")
    return None


def check_containers(containers):
    out = []
    for name, value in sorted(containers.items()):
        state, policy = split_state(value)
        if state in CONTAINER_UP and policy == "no":
            out.append(mismatch("container", name, state, "does not start",
                                "runs now with restart policy \"no\": it stays down after a reboot"))
        elif state not in CONTAINER_UP and state != "paused" and policy == "always":
            out.append(mismatch("container", name, state, "starts",
                                "stopped now, restart policy \"always\": a reboot starts it again"))
        elif state not in CONTAINER_UP and state != "paused" and policy == "unless-stopped":
            out.append(mismatch("container", name, state, "may start",
                                "stopped now, restart policy \"unless-stopped\": it stays down after a reboot only "
                                "if it was stopped by hand (docker stop); if it exited by itself it starts again"))
    return out


def analyse(found, ignores):
    """(mismatches, what was checked, notes) from host-inventory records."""
    units, apps, daemons, containers, boot, triggers = {}, {}, {}, {}, {}, {}
    for item in found:
        kind, key, value = item.get("kind"), str(item.get("key")), item.get("value")
        if kind == "units":
            units[key] = value
        elif kind == "unit-triggers":
            triggers[key] = str(value).split(",")
        elif kind == "pm2" and key.startswith("boot:"):
            boot[key[len("boot:"):]] = value
        elif kind == "pm2" and key.startswith("daemon:"):
            daemons[key[len("daemon:"):]] = value
        elif kind == "pm2":
            apps[key] = value
        elif kind == "containers" and key.startswith("boot:"):
            boot[key[len("boot:"):]] = value
        elif kind == "containers":
            containers[key] = value
    checked = {"units": len(units), "pm2": len(apps), "containers": len(containers)}
    if not any(checked.values()) and not daemons:
        raise common.ToolError("nothing to check: no units, pm2 or containers records (host-inventory --only "
                               "units,pm2,containers)")
    # pm2's boot units (pm2-USER.service), from the pm2 records or the units records.
    pm2_units = {name: value for name, value in units.items() if PM2_UNIT.match(name)}
    pm2_units.update({name: value for name, value in boot.items() if PM2_UNIT.match(name)})
    pm2_users = {name.split("/", 1)[0] for name in apps} | set(daemons)
    # A pm2 unit is judged with its user's apps; without pm2 records for that user, like any service.
    judged = {name for name in pm2_units if PM2_UNIT.match(name).group(1) in pm2_users} | {"docker.service"}
    out = check_units(units, judged, triggers) + check_pm2(apps) + check_containers(containers)
    notes = [f"not checked: {kind} (no records)" for kind, count in checked.items() if not count]
    for user in sorted(pm2_users | {PM2_UNIT.match(name).group(1) for name in pm2_units}):
        unit = f"pm2-{user}.service"
        value = pm2_units.get(unit)
        if user not in pm2_users:
            if checked["pm2"] or daemons:
                notes.append(f"not checked: the pm2 apps of {user} (no pm2 records; host-inventory --pm2-user "
                             f"{user}); {unit} judged as a service")
            continue
        mine = [split_state(value) for name, value in apps.items() if name.split("/", 1)[0] == user]
        has_work = any(status in PM2_ONLINE or saved == "saved" for status, saved in mine)
        if value is None:
            if has_work:
                notes.append(f"not checked: {unit} (no units record)")
            continue
        if has_work:
            found_one = check_boot_unit(unit, value, f"pm2 of {user}", daemons.get(user) == "running")
        else:
            found_one = check_idle_pm2_unit(unit, value, user)
        out += [found_one] if found_one else []
    # docker's boot unit, when some container has a policy that should bring it back.
    policies = [split_state(value) for value in containers.values()]
    if any(policy in ("always", "unless-stopped") for _, policy in policies):
        value = boot.get("docker.service", units.get("docker.service"))
        if value is None:
            notes.append("not checked: docker.service (no units record)")
        else:
            runs = any(state in CONTAINER_UP for state, _ in policies)
            found_one = check_boot_unit("docker.service", value, "docker", runs)
            out += [found_one] if found_one else []
    out = [item for item in out if not any(fnmatch.fnmatchcase(item["name"], glob) for glob in ignores)]
    return out, checked, notes


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--units", metavar="FILE")
    parser.add_argument("--unit-files", metavar="FILE")
    parser.add_argument("--pm2-jlist", metavar="FILE")
    parser.add_argument("--pm2-dump", metavar="FILE")
    parser.add_argument("--pm2-user", default="root", metavar="USER")
    parser.add_argument("--docker-inspect", metavar="FILE")
    parser.add_argument("--ignore", action="append", default=[], metavar="GLOB")
    common.add_format_option(parser)
    args = parser.parse_args()
    if bool(args.units) != bool(args.unit_files):
        parser.error("--units and --unit-files go together")
    if bool(args.pm2_jlist) != bool(args.pm2_dump):
        parser.error("--pm2-jlist and --pm2-dump go together")
    if args.units or args.pm2_jlist or args.docker_inspect:
        found = records_from_files(args)
    else:
        found = common.read_records(sys.stdin)
    labels = sorted({str(item["label"]) for item in found if item.get("label")})
    mismatches, checked, notes = analyse(found, args.ignore)
    if args.format == "text":
        if labels:
            print(f"boot drift on {common.shown(', '.join(labels))}")
        for item in mismatches:
            print(f"{item['what']} {common.shown(item['name'])}: now {item['running']}, at boot {item['at_boot']}: "
                  f"{item['why']}")
        seen = ", ".join(f"{kind} {count}" for kind, count in checked.items() if count)
        if mismatches:
            print(f"{len(mismatches)} mismatch(es) between what runs now and what starts at boot (checked: {seen})")
        else:
            print(f"clean: what runs now is what starts at boot (checked: {seen or 'boot units'})")
    else:
        for item in mismatches:
            common.write_record(item)
    sys.stdout.flush()  # the notes come after the lines, also when both go to one terminal or log
    for note in notes:
        print(note, file=sys.stderr)
    return common.NO if mismatches else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
