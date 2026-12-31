"""Tests for the cutover flow. No network and no ssh: the evidence is files (fixtures under
fixtures/cutover/ and variants written here), and the pieces the flow runs (parity-diff, boot-drift,
dns-expect) are read-only and run for real on them."""
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import TOOLBOX, load_flow, records, run_main
from lib import flow

cutover = load_flow("cutover")
FIXTURES = os.path.join(TOOLBOX, "tests", "fixtures", "cutover")
PLAN = os.path.join(FIXTURES, "plan.json")
NOW = datetime.datetime(2026, 12, 31, 9, 0, tzinfo=datetime.timezone.utc)
NEW, OLD = "192.0.2.10", "198.51.100.7"


def fixture(name):
    return os.path.join(FIXTURES, name)


def read_jsonl(path):
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def read_text(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def probe(target, check, address, ok=True, starttls=None, status=None, error=None, dry_run=False):
    """A probe-outside record, as the piece prints it (only the fields the flow reads)."""
    host = target.split("://")[-1].split("/")[0].split(":")[0]
    if dry_run:
        return {"target": target, "check": check, "dry_run": True, "sends": ["..."]}
    detail = {"name": host, "port": 443, "address": address}
    if check == "tls":
        detail["starttls"] = starttls
    if check == "http":
        status = status or (200 if ok else 502)
        detail = {"url": target, "hops": [{"url": target, "address": address, "status": status}], "status": status}
    if check == "dns":
        detail = {"name": host, "a": [address], "aaaa": []}
    if error:
        detail["error"] = error
    return {"target": target, "check": check, "ok": ok, "detail": detail, "ms": 1}


def web_probes(name, address, ok=True):
    return [probe(f"https://{name}/", "tls", address, ok), probe(f"https://{name}/", "http", address, ok)]


def smtp_probe(name, address, ok=True):
    return probe(f"smtp://{name}:25", "tls", address, ok, starttls="smtp")


class Cutover(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="toolbox-test-")
        self.state = os.path.join(self.folder, "state.json")
        self.pieces_run, self.programs = [], []
        real_piece, real_subprocess = cutover.run_piece, cutover.subprocess.run

        def counting_piece(name, args, stdin_text=None):
            self.pieces_run.append(name)
            return real_piece(name, args, stdin_text)

        def watching_subprocess(argv, *rest, **options):
            self.programs.append(list(argv))
            return real_subprocess(argv, *rest, **options)
        patches = [mock.patch.object(flow, "utc_now", lambda: NOW),
                   mock.patch.object(cutover, "run_piece", counting_piece),
                   mock.patch.object(cutover.subprocess, "run", watching_subprocess)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        shutil.rmtree(self.folder)

    # -- helpers

    def run_flow(self, *argv, plan=PLAN):
        return run_main(cutover, ["--plan", plan, "--state", self.state] + list(argv))

    def events(self, out, name=None):
        return [r for r in records(out) if name is None or r["event"] == name]

    def of(self, out, name, domain):
        return [e for e in self.events(out, name) if e.get("domain") == domain]

    def write(self, name, lines):
        """A file in the test folder: records as JSON Lines, or text."""
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            if isinstance(lines, str):
                handle.write(lines)
            else:
                handle.writelines(json.dumps(line) + "\n" for line in lines)
        return path

    def inventory(self, base, name, changes):
        """A fixture inventory with some items changed ({(kind, key): value}) or removed (None)."""
        found = {(r["kind"], r["key"]): r for r in read_jsonl(fixture(base))}
        label = next(iter(found.values()))["label"]
        for (kind, key), value in changes.items():
            if value is None:
                found.pop((kind, key), None)
            else:
                found[(kind, key)] = {"label": label, "kind": kind, "key": key, "value": value, "unit": None}
        return self.write(name, list(found.values()))

    def plan_variant(self, name, change):
        with open(PLAN, encoding="utf-8") as handle:
            plan = json.load(handle)
        change(plan)
        return self.write(name, json.dumps(plan))

    def at(self, plan=PLAN, **steps):
        """A state with domains at these steps (example_org="tested-forced"), each with a recorded
        move and the plan's fingerprint, as advance --apply leaves it."""
        _, domains, problems = cutover.load_plan(plan)
        self.assertEqual(problems, [])
        prints = {d["domain"]: d["fingerprint"] for d in domains}
        state = {}
        for key, step in steps.items():
            name, entry = key.replace("_", "."), cutover.new_domain_state()
            entry.update(step=step, plan=prints[name], history=[
                {"step": step, "from": "inventoried", "time": "2026-12-30T09:00:00Z", "plan": prints[name],
                 "evidence": {"source": "test", "text": "set by the test", "files": []}}])
            state[name] = entry
        with open(self.state, "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "domains": state}, handle)

    def saved(self):
        with open(self.state, encoding="utf-8") as handle:
            return json.load(handle)["domains"]

    def step_of(self, domain):
        return self.saved()[domain]["step"]

    def moves(self, out):
        return [(e["domain"], e["step_to"]) for e in self.events(out) if e["event"] in ("moved", "would-move")]


class Plan(Cutover):
    def test_plan_prints_steps_and_records_by_dns_host_values_not_yet(self):
        code, out, _ = run_main(cutover, ["--plan", PLAN, "plan", "--format", "text"])
        self.assertEqual(code, 0)
        registrar = out.split("== registrar-a", 1)[1]
        provider = out.split("== dns-provider-b", 1)[1].split("== registrar-a", 1)[0]
        self.assertIn("example.org: set (not yet: not tested with forced resolution)", registrar)
        self.assertIn("example.org              A      not yet (next prints it once tested-forced)", registrar)
        self.assertNotIn("A      192.0.2.10", out)                 # no value to set before tested-forced
        self.assertIn("MX     10 mx1.mail-provider.example.net", provider)   # what to keep is shown
        self.assertIn("7 old-side-stopped  the host-a inventory with container blog-web stopped and disabled", out)
        self.assertFalse(os.path.exists(self.state))
        self.assertEqual(self.pieces_run, [])

    def test_plan_shows_values_once_tested_forced(self):
        self.at(example_net="tested-forced")
        code, out, _ = self.run_flow("plan", "--format", "text")
        self.assertIn("example.net              A      192.0.2.10", out)
        self.assertIn("example.org              A      not yet", out)

    def test_plan_with_problems_is_refused_with_each_problem(self):
        def change(plan):
            shop, blog, docs = plan["domains"]
            shop["records"]["set"][0]["value"] = OLD            # points visitors at the old server
            shop["records"]["keep"] = [r for r in shop["records"]["keep"] if r["type"] != "MX"]
            blog["records"]["keep"].append({"name": "example.com", "type": "A", "value": NEW})
            del docs["dns_host"]
        code, out, err = run_main(cutover, ["--plan", self.plan_variant("bad.json", change), "plan", "--format", "text"])
        self.assertEqual(code, 4)
        self.assertIn("example.org: records.set example.org A 198.51.100.7 is not a new address", out)
        self.assertIn("example.org: carries mail, but lists no MX record to set or to keep", out)
        self.assertIn("example.com: example.com A is both to set and to keep", out)
        self.assertIn('example.net: "dns_host" must name where its DNS is managed', out)
        self.assertIn("nothing done", err)

    def test_no_services_or_no_parity_keys_is_a_problem_unless_stated(self):
        def empty(plan):
            plan["domains"][2]["services"] = {}
            plan["domains"][2]["parity_keys"] = []
        code, out, _ = run_main(cutover, ["--plan", self.plan_variant("empty.json", empty), "plan", "--format", "text"])
        self.assertEqual(code, 4)
        self.assertIn('example.net: "services" lists nothing', out)
        self.assertIn('example.net: "parity_keys" lists nothing', out)

        def stated(plan):
            plan["domains"][2].update(services="none", parity_keys="none", reason="a static page served by nginx")
        plan = self.plan_variant("none.json", stated)
        code, out, _ = self.run_flow("advance", "--evidence", fixture("old.jsonl"), fixture("new.jsonl"), plan=plan)
        moved = [e["evidence"]["text"] for e in self.of(out, "would-move", "example.net")]
        self.assertEqual(moved, ["no data to copy (plan: a static page served by nginx)",
                                 "host-b: no services (plan: a static page served by nginx)"])


class Advance(Cutover):
    def test_dry_run_says_what_would_move_and_writes_nothing(self):
        code, out, _ = self.run_flow("advance", "--evidence", fixture("old.jsonl"), fixture("new.jsonl"))
        self.assertEqual(code, 0)
        self.assertIn(("example.org", "synced"), self.moves(out))
        self.assertIn(("example.org", "new-side-started"), self.moves(out))
        self.assertEqual(self.events(out, "moved"), [])
        self.assertEqual(len(self.events(out, "dry-run")), 1)
        self.assertFalse(os.path.exists(self.state))

    def test_apply_moves_each_step_and_keeps_its_evidence_files_and_plan(self):
        code, out, _ = self.run_flow("advance", "--evidence", fixture("old.jsonl"), fixture("new.jsonl"), "--apply")
        self.assertEqual(code, 0)
        saved = self.saved()["example.org"]
        self.assertEqual(saved["step"], "new-side-started")
        self.assertEqual([h["step"] for h in saved["history"]], ["synced", "new-side-started"])
        self.assertIn("6 item(s) of its keys, 0 differ", saved["history"][0]["evidence"]["text"])
        self.assertEqual(len(saved["history"][0]["evidence"]["files"][0]["sha256"]), 64)
        self.assertEqual(saved["plan"], saved["history"][-1]["plan"])
        self.assertFalse(os.path.exists(self.state + ".lock"))
        self.assertEqual(sorted(set(self.pieces_run)), ["boot-drift", "parity-diff"])

    def test_synced_is_refused_on_a_difference_until_the_owner_accepts_it(self):
        new = self.inventory("new.jsonl", "new-short.jsonl", {("rows", "mysql:shop.orders"): 1498})
        code, out, _ = self.run_flow("advance", "--evidence", fixture("old.jsonl"), new, "--apply")
        self.assertEqual(code, 1)
        refused = self.of(out, "refused", "example.org")[0]
        self.assertEqual(refused["step"], "synced")
        self.assertIn("short rows:mysql:shop.orders: old 1520, new 1498", refused["why"])
        self.assertEqual(self.step_of("example.net"), "new-side-started")     # the others go on
        code, _, err = self.run_flow("accept", "example.org", "--apply")
        self.assertEqual(code, 2)
        self.assertIn("--reason", err)
        code, out, _ = self.run_flow("accept", "example.org", "--reason", "orders closed after the copy")
        self.assertEqual(self.events(out)[0]["event"], "would-accept")
        self.assertEqual(self.saved()["example.org"]["accepted"], [])
        code, out, _ = self.run_flow("accept", "example.org", "--reason", "orders closed after the copy", "--apply")
        self.assertEqual(code, 0)
        accepted = self.saved()["example.org"]["accepted"]
        self.assertEqual([a["item"] for a in accepted], ["rows:mysql:shop.orders"])
        self.assertEqual(accepted[0]["seen"]["new"], 1498)
        code, out, _ = self.run_flow("advance", "--evidence", fixture("old.jsonl"), new, "--apply")
        self.assertEqual(code, 0)
        self.assertEqual(self.step_of("example.org"), "new-side-started")

    def test_a_parity_key_that_matches_nothing_refuses_synced(self):
        changes = {("maildir", "/var/vmail/example.org/user-1"): None, ("maildir", "/var/vmail/example.org/user-1/.Sent"): None}
        old = self.inventory("old.jsonl", "old-no-mail.jsonl", changes)
        new = self.inventory("new.jsonl", "new-no-mail.jsonl", changes)
        code, out, _ = self.run_flow("advance", "--evidence", old, new)
        self.assertEqual(code, 1)
        self.assertIn("parity key maildir:/var/vmail/example.org* matches nothing in the host-a inventory",
                      self.of(out, "refused", "example.org")[0]["why"][0])

    def test_an_app_copied_but_never_started_is_refused_although_boot_drift_is_silent(self):
        self.at(example_org="synced")
        new = self.inventory("new.jsonl", "new-stopped.jsonl", {("pm2", "app-user/shop"): "stopped not-saved",
                                                                ("units", "shop-worker.service"): None})
        with open(new, encoding="utf-8") as handle:
            drift = subprocess.run([sys.executable, "-I", os.path.join(TOOLBOX, "components", "boot-drift.py")],
                                   stdin=handle, capture_output=True, text=True)
        self.assertFalse({r["name"] for r in records(drift.stdout)} & {"app-user/shop", "shop-worker.service"})
        code, out, _ = self.run_flow("advance", "--evidence", new)
        self.assertEqual(code, 1)
        why = self.of(out, "refused", "example.org")[0]["why"]
        self.assertIn("shop-worker.service: neither running nor enabled on host-b: copied but never started "
                      "(systemctl enable --now shop-worker.service)", why)
        self.assertIn("app-user/shop: stopped in pm2 on host-b: not running (start it as app-user, then pm2 save)", why)

    def test_an_app_online_but_not_saved_is_refused(self):
        self.at(example_org="synced")
        new = self.inventory("new.jsonl", "new-unsaved.jsonl", {("pm2", "app-user/shop"): "online not-saved"})
        code, out, _ = self.run_flow("advance", "--evidence", new)
        self.assertEqual(self.of(out, "refused", "example.org")[0]["why"],
                         ["app-user/shop: online on host-b but not saved: a reboot loses it (pm2 save, as app-user)"])

    def test_containers_need_the_docker_boot_unit_in_the_inventory(self):
        self.at(example_com="synced")
        new = self.inventory("new.jsonl", "new-nodocker.jsonl", {("units", "docker.service"): None,
                                                                 ("containers", "boot:docker.service"): None})
        code, out, _ = self.run_flow("advance", "--evidence", new)
        self.assertEqual(code, 1)
        self.assertIn("the host-b inventory has no record of docker.service", self.of(out, "refused", "example.com")[0]["why"][0])
        disabled = self.inventory("new.jsonl", "new-dockdis.jsonl", {("units", "docker.service"): None,
                                                                     ("containers", "boot:docker.service"): "active disabled"})
        code, out, _ = self.run_flow("advance", "--evidence", disabled)
        self.assertEqual(code, 1)
        self.assertIn("boot-drift: boot unit docker.service", self.of(out, "refused", "example.com")[0]["why"][0])

    def test_pm2_needs_its_boot_unit_in_the_inventory(self):
        self.at(example_org="synced")
        new = self.inventory("new.jsonl", "new-nopm2boot.jsonl", {("units", "pm2-app-user.service"): None,
                                                                  ("pm2", "boot:pm2-app-user.service"): None})
        code, out, _ = self.run_flow("advance", "--evidence", new)
        self.assertIn("no record of pm2-app-user.service", self.of(out, "refused", "example.org")[0]["why"][0])

    def test_boot_drift_not_checked_notes_are_not_clean(self):
        _, domains, _ = cutover.load_plan(PLAN)
        shop, blog = domains[0], domains[1]
        self.assertTrue(cutover.note_matters("not checked: docker.service (no units record)", blog))
        self.assertTrue(cutover.note_matters("not checked: pm2-app-user.service (no units record)", shop))
        self.assertFalse(cutover.note_matters("not checked: containers (no records)", shop))

        class Pieces:
            def boot_drift(self, label):
                return [], ["not checked: containers (no records)"], None
        ctx = cutover.Context(None, Pieces(), cutover.new_domain_state(), "synced", None)
        self.assertEqual(cutover.drift_problems(ctx, blog, "host-b", True, set()),
                         ["boot-drift on host-b: not checked: containers (no records): not proven"])


class Forced(Cutover):
    def test_unforced_probes_never_prove_tested_forced_and_dns_alerts(self):
        self.at(example_net="new-side-started")
        plain = self.write("outside-net.jsonl", [probe("https://example.net/", "dns", NEW)] + web_probes("example.net", NEW))
        code, out, _ = self.run_flow("advance", "--evidence", plain)
        self.assertEqual(code, 1)
        self.assertNotIn(("example.net", "tested-forced"), self.moves(out))
        self.assertEqual([a["alert"] for a in self.of(out, "alert", "example.net")], ["switched-early"])

    def test_curl_counts_only_from_forced_files_and_only_with_its_resolve_line(self):
        self.at(example_net="new-side-started")
        text = read_text(fixture("curl-example.net.txt"))
        code, _, err = self.run_flow("advance", "--evidence", fixture("curl-example.net.txt"))
        self.assertEqual(code, 4)
        self.assertIn("curl output counts only from --forced files", err)
        plain = text.replace("* Added example.net:443:192.0.2.10 to DNS cache\n", "")
        code, _, err = self.run_flow("advance", "--forced", self.write("curl-plain.txt", plain))
        self.assertEqual(code, 4)
        self.assertIn("curl connections that no --resolve line forced", err)
        elsewhere = text.replace("Added example.net:443:192.0.2.10", "Added example.net:443:203.0.113.9")
        code, _, err = self.run_flow("advance", "--forced", self.write("curl-other.txt", elsewhere))
        self.assertEqual(code, 4)
        code, out, _ = self.run_flow("advance", "--forced", fixture("curl-example.net.txt"))
        self.assertEqual(code, 0)
        self.assertEqual(self.moves(out), [("example.net", "tested-forced")])

    def test_an_insecure_curl_refuses(self):
        self.at(example_net="new-side-started")
        insecure = read_text(fixture("curl-example.net.txt")).replace(
            "*  SSL certificate verify ok.", "*  SSL certificate verify result: self-signed certificate (18), continuing anyway.")
        code, out, _ = self.run_flow("advance", "--forced", self.write("curl-k.txt", insecure))
        self.assertEqual(code, 1)
        self.assertIn("certificate not verified (-k)", self.events(out, "refused")[0]["why"][0])

    def test_an_answer_from_the_old_server_refuses(self):
        self.at(example_org="new-side-started")
        answers = web_probes("example.org", OLD) + web_probes("www.example.org", OLD) + [smtp_probe("mail.example.org", OLD)]
        code, out, _ = self.run_flow("advance", "--forced", self.write("forced-old.jsonl", answers))
        self.assertEqual(code, 1)
        self.assertTrue(any("answered from 198.51.100.7, not the new server (192.0.2.10)" in line
                            for line in self.events(out, "refused")[0]["why"]))
        code, out, _ = self.run_flow("advance", "--forced", fixture("forced-example.org.jsonl"), "--apply")
        self.assertEqual(code, 0)
        self.assertEqual(self.step_of("example.org"), "tested-forced")

    def test_tls_ok_with_http_502_refuses(self):
        self.at(example_net="new-side-started")
        answers = [probe("https://example.net/", "tls", NEW), probe("https://example.net/", "http", NEW, ok=False, status=502)]
        code, out, _ = self.run_flow("advance", "--forced", self.write("forced-502.jsonl", answers))
        self.assertEqual(code, 1)
        self.assertIn("status 502", self.of(out, "refused", "example.net")[0]["why"][0])

    def test_a_tls_answer_alone_is_not_enough(self):
        self.at(example_net="new-side-started")
        code, out, _ = self.run_flow("advance", "--forced", self.write("forced-tls.jsonl", [probe("https://example.net/", "tls", NEW)]))
        self.assertEqual(self.of(out, "refused", "example.net")[0]["why"], ["example.net: no http answer"])

    def test_a_mail_host_needs_starttls_not_an_https_handshake(self):
        self.at(example_org="new-side-started")
        answers = web_probes("example.org", NEW) + web_probes("www.example.org", NEW)
        answers.append(probe("https://mail.example.org/", "tls", NEW))
        code, out, _ = self.run_flow("advance", "--forced", self.write("forced-nosmtp.jsonl", answers))
        self.assertEqual(code, 1)
        self.assertEqual(self.of(out, "refused", "example.org")[0]["why"],
                         ["mail.example.org: no STARTTLS answer (smtp://NAME:25)"])

    def test_tls_chain_check_counts_only_from_forced_with_forced_to_and_never_alone(self):
        self.at(example_net="new-side-started")
        chain = {"name": "example.net", "file": "tls-example.net.txt", "verify": 0, "chain_certs": 2,
                 "name_match": True, "days_left": 60, "verdict": "ok", "why": "verified"}
        code, _, err = self.run_flow("advance", "--evidence", self.write("tls.jsonl", [chain]), "--forced-to", NEW)
        self.assertEqual(code, 4)
        code, _, err = self.run_flow("advance", "--forced", self.write("tls-f.jsonl", [chain]))
        self.assertEqual(code, 4)
        self.assertIn("read only with --forced-to", err)
        code, out, _ = self.run_flow("advance", "--forced", self.write("tls-f2.jsonl", [chain]), "--forced-to", NEW)
        self.assertEqual(self.of(out, "refused", "example.net")[0]["why"], ["example.net: no http answer"])
        failing = self.write("tls-bad.jsonl", [dict(chain, verdict="fail", why="verify return code 21")])
        code, out, _ = self.run_flow("advance", "--forced", failing, fixture("curl-example.net.txt"), "--forced-to", NEW)
        self.assertIn("verify return code 21", self.of(out, "refused", "example.net")[0]["why"][0])
        code, out, _ = self.run_flow("advance", "--forced", self.write("tls-f3.jsonl", [chain]),
                                     fixture("curl-example.net.txt"), "--forced-to", NEW)
        self.assertEqual(self.moves(out), [("example.net", "tested-forced")])

    def test_dry_run_probe_records_prove_nothing(self):
        self.at(example_net="new-side-started")
        dry = self.write("dry.jsonl", [probe("https://example.net/", "http", NEW, dry_run=True),
                                       probe("https://example.net/", "tls", NEW, dry_run=True)])
        code, _, err = self.run_flow("advance", "--forced", dry)
        self.assertEqual(code, 4)
        self.assertIn("2 probe-outside --dry-run records: nothing was sent", err)

    def test_dns_answers_of_a_forced_probe_are_never_read_as_dns(self):
        # example.net has one A record to set and nothing to keep: read as DNS, this file would
        # move it to dns-switched, and at new-side-started it would raise switched-early.
        forced = self.write("forced-net.jsonl", [probe("https://example.net/", "dns", NEW)] + web_probes("example.net", NEW))
        self.at(example_net="tested-forced")
        code, out, _ = self.run_flow("advance", "--forced", forced)
        self.assertNotIn(("example.net", "dns-switched"), self.moves(out))
        self.at(example_net="new-side-started")
        code, out, _ = self.run_flow("advance", "--forced", forced)
        self.assertEqual(self.events(out, "alert"), [])
        self.assertEqual(self.moves(out), [("example.net", "tested-forced")])
        self.assertIn("1 forced resolution: its DNS answers are the hosts entry", self.events(out, "evidence")[0]["ignored"][0])


class Dns(Cutover):
    def test_dns_switched_from_dig_answers_read_with_dns_expect(self):
        self.at(example_org="tested-forced")
        code, out, _ = self.run_flow("advance", "--evidence", fixture("dns-example.org.txt"), "--apply")
        self.assertEqual(code, 0)
        self.assertEqual(self.step_of("example.org"), "dns-switched")
        self.assertIn("dns-expect", self.pieces_run)

    def test_dns_switched_refused_while_the_old_address_still_answers(self):
        self.at(example_org="tested-forced")
        both = read_text(fixture("dns-example.org.txt")).replace(
            "example.org.            300     IN      A       192.0.2.10\n",
            "example.org.            300     IN      A       192.0.2.10\nexample.org.            300     IN      A       198.51.100.7\n")
        code, out, _ = self.run_flow("advance", "--evidence", self.write("dns-both.txt", both))
        self.assertEqual(code, 1)
        self.assertIn("example.org A: also answers 198.51.100.7 beside 192.0.2.10", self.events(out, "refused")[0]["why"])

    def test_records_to_keep_need_dig_answers_that_saw_them(self):
        self.at(example_com="tested-forced")
        probes = self.write("dnsprobe-com.jsonl", [probe("https://example.com/", "dns", NEW), probe("https://www.example.com/", "dns", NEW)])
        code, out, _ = self.run_flow("advance", "--evidence", probes)
        self.assertEqual(code, 3)
        needs = self.of(out, "waiting", "example.com")[0]["needs"]
        self.assertIn("example.com MX: not collected", needs[0])
        no_mx = ";example.com. IN A\nexample.com. 300 IN A 192.0.2.10\n;www.example.com. IN A\nwww.example.com. 300 IN A 192.0.2.10\n"
        code, out, _ = self.run_flow("advance", "--evidence", self.write("dig-nomx.txt", no_mx))
        self.assertEqual(code, 3)
        self.assertEqual(self.of(out, "waiting", "example.com")[0]["step"], "dns-switched")
        with_mx = no_mx + (";example.com. IN MX\nexample.com. 3600 IN MX 10 mx1.mail-provider.example.net.\n"
                           "example.com. 3600 IN MX 20 mx2.mail-provider.example.net.\n")
        code, out, _ = self.run_flow("advance", "--evidence", self.write("dig-mx.txt", with_mx))
        self.assertIn(("example.com", "dns-switched"), self.moves(out))

    def test_a_changed_record_to_keep_is_an_alert_shown_first(self):
        self.at(example_org="new-side-started", example_com="tested-forced")
        dig = (";example.com. IN A\nexample.com. 300 IN A 192.0.2.10\n;www.example.com. IN A\nwww.example.com. 300 IN A 192.0.2.10\n"
               ";example.com. IN MX\nexample.com. 3600 IN MX 10 mail.example.com.\n")
        code, out, _ = self.run_flow("advance", "--evidence", self.write("dns-com.txt", dig), "--apply")
        self.assertEqual(code, 1)
        alert = self.events(out, "alert")[0]
        self.assertEqual(alert["alert"], "keep-record-changed")
        self.assertIn("example.com MX must stay 10 mx1.mail-provider.example.net", alert["why"])
        code, out, _ = self.run_flow("status", "--format", "text")
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("ALERT keep-record-changed: example.com"), out)

    def test_dns_needs_offers_dig_for_mx_and_records_to_keep(self):
        _, domains, _ = cutover.load_plan(PLAN)
        self.assertIn("probe-outside --check dns covers only A, AAAA and CNAME", cutover.needs(domains[0], "dns-switched"))
        self.assertIn("or probe-outside --check dns --expect-ip 192.0.2.10", cutover.needs(domains[2], "dns-switched"))

    def test_dns_switched_before_the_forced_test_is_flagged_loudly(self):
        self.at(example_com="new-side-started")
        code, out, _ = self.run_flow("advance", "--evidence", fixture("dns-probe-example.com.jsonl"), "--format", "text")
        self.assertEqual(code, 1)
        self.assertIn("ALERT example.com: switched-early: DNS already points at the new server", out)
        self.assertEqual(self.saved()["example.com"]["flags"], [])      # a dry run writes nothing
        for _ in range(2):
            self.run_flow("advance", "--evidence", fixture("dns-probe-example.com.jsonl"), "--apply")
        saved = self.saved()["example.com"]
        self.assertEqual(saved["step"], "new-side-started")
        self.assertEqual([f["flag"] for f in saved["flags"]], ["switched-early"])     # once, not per run
        self.assertEqual(saved["dns_seen_new"]["time"], "2026-12-31T09:00:00Z")

    def test_switched_early_even_when_the_forced_proof_arrives_in_the_same_run(self):
        self.at(example_org="new-side-started")
        code, out, _ = self.run_flow("advance", "--forced", fixture("forced-example.org.jsonl"),
                                     "--evidence", fixture("dns-example.org.txt"))
        self.assertEqual(code, 1)
        self.assertEqual([a["alert"] for a in self.events(out, "alert")], ["switched-early"])
        self.assertIn(("example.org", "dns-switched"), self.moves(out))

    def test_a_cname_to_set_that_is_live_counts_as_switched(self):
        def cname(plan):
            plan["domains"][1]["records"]["set"][1] = {"name": "www.example.com", "type": "CNAME",
                                                       "value": "web.example.net", "ttl": 300}
        plan = self.plan_variant("cname.json", cname)
        self.at(plan=plan, example_com="new-side-started")
        dig = ";www.example.com. IN CNAME\nwww.example.com. 300 IN CNAME web.example.net.\n"
        code, out, _ = self.run_flow("advance", "--evidence", self.write("dig-cname.txt", dig), plan=plan)
        self.assertEqual(code, 1)
        self.assertEqual([a["alert"] for a in self.of(out, "alert", "example.com")], ["switched-early"])


class Outside(Cutover):
    def test_checked_outside_needs_starttls_for_a_mail_domain(self):
        self.at(example_org="dns-switched")
        outside = web_probes("example.org", NEW) + web_probes("www.example.org", NEW)
        code, out, _ = self.run_flow("advance", "--evidence", self.write("outside.jsonl", outside))
        self.assertEqual(code, 1)
        self.assertEqual(self.events(out, "refused")[0]["why"], ["mail.example.org: no STARTTLS answer (smtp://NAME:25)"])
        code, out, _ = self.run_flow("advance", "--evidence", fixture("outside-example.org.jsonl"))
        self.assertEqual(self.moves(out), [("example.org", "checked-outside")])

    def test_any_failed_answer_or_one_from_the_old_server_refuses(self):
        self.at(example_net="dns-switched")
        mixed = [probe("https://example.net/", "tls", NEW), probe("https://example.net/", "tls", OLD),
                 probe("https://example.net/", "http", NEW), probe("https://example.net/", "http", NEW, ok=False, status=502)]
        code, out, _ = self.run_flow("advance", "--evidence", self.write("mixed.jsonl", mixed))
        self.assertEqual(code, 1)
        why = self.of(out, "refused", "example.net")[0]["why"]
        self.assertEqual(len(why), 2)
        self.assertIn("answered from 198.51.100.7", why[0])
        self.assertIn("status 502", why[1])

    def test_checked_outside_refuses_the_forced_file_again(self):
        self.at(example_org="new-side-started")
        self.run_flow("advance", "--forced", fixture("forced-example.org.jsonl"), "--apply")
        self.run_flow("advance", "--evidence", fixture("dns-example.org.txt"), "--apply")
        same = self.write("copy.jsonl", read_text(fixture("forced-example.org.jsonl")))
        code, out, _ = self.run_flow("advance", "--evidence", same)
        self.assertEqual(code, 1)
        self.assertIn("the same file was already evidence for tested-forced", self.events(out, "refused")[0]["why"][0])

    def test_done_needs_a_new_probe_in_a_later_run(self):
        self.at(example_org="dns-switched")
        self.run_flow("advance", "--evidence", fixture("outside-example.org.jsonl"), "--apply")
        code, out, _ = self.run_flow("advance", "--evidence", fixture("old-stopped.jsonl"), fixture("outside-again-example.org.jsonl"), "--apply")
        self.assertEqual(self.step_of("example.org"), "old-side-stopped")
        self.assertEqual(self.of(out, "waiting", "example.org")[0]["step"], "done")
        code, out, _ = self.run_flow("advance", "--evidence", fixture("outside-example.org.jsonl"))
        self.assertIn("the same file was already evidence for checked-outside", self.events(out, "refused")[0]["why"][0])
        stale = [dict(r, time="2026-12-30T08:00:00Z") for r in read_jsonl(fixture("outside-again-example.org.jsonl"))]
        stale_path = self.write("stale.jsonl", stale)
        code, out, _ = self.run_flow("advance", "--evidence", stale_path)
        self.assertIn("before old-side-stopped (2026-12-31T09:00:00Z)", self.events(out, "refused")[0]["why"][0])
        fresh = self.write("fresh.jsonl", [dict(r, time="2026-12-31T10:00:00Z") for r in stale])
        code, out, _ = self.run_flow("advance", "--evidence", fresh, "--apply")
        self.assertEqual(code, 0)
        self.assertEqual(self.step_of("example.org"), "done")

    def test_old_side_stopped_needs_disabled_at_boot_not_only_stopped(self):
        self.at(example_org="checked-outside", example_com="checked-outside", example_net="checked-outside")
        old = self.inventory("old-stopped.jsonl", "old-enabled.jsonl", {
            ("containers", "blog-web"): "exited always", ("units", "shop-worker.service"): "inactive enabled",
            ("pm2", "app-user/shop"): "stopped saved", ("units", "docs-api.socket"): "active enabled"})
        code, out, _ = self.run_flow("advance", "--evidence", old)
        self.assertEqual(code, 1)
        why = {e["domain"]: e["why"] for e in self.events(out, "refused")}
        self.assertIn("container blog-web: exited, but restart policy always: a reboot revives it "
                      "(docker update --restart=no blog-web, or docker rm blog-web)", why["example.com"])
        self.assertIn("shop-worker.service: inactive on host-a but enabled: a reboot starts it again "
                      "(systemctl disable shop-worker.service)", why["example.org"])
        self.assertIn("app-user/shop: in pm2's saved list on host-a (stopped): a reboot restores it "
                      "(pm2 delete shop, then pm2 save, as app-user)", why["example.org"])
        self.assertIn("docs-api.socket (active enabled) on host-a starts docs-api.service "
                      "(systemctl disable --now docs-api.socket)", why["example.net"])
        self.assertEqual(self.moves(out), [])
        code, out, _ = self.run_flow("advance", "--evidence", fixture("old-enabled.jsonl"))
        self.assertEqual(self.of(out, "refused", "example.com")[0]["why"][0],
                         "container blog-web: exited, but restart policy always: a reboot revives it "
                         "(docker update --restart=no blog-web, or docker rm blog-web)")
        self.assertIn(("example.org", "old-side-stopped"), self.moves(out))

    def test_old_units_wording_for_runtime_enablement_and_failed_disabled(self):
        self.at(example_net="checked-outside")
        runtime = self.inventory("old-stopped.jsonl", "old-rt.jsonl", {("units", "docs-api.service"): "inactive enabled-runtime"})
        code, out, _ = self.run_flow("advance", "--evidence", runtime)
        self.assertIn("enabled until the next reboot (enabled-runtime)", self.of(out, "refused", "example.net")[0]["why"][0])
        failed = self.inventory("old-stopped.jsonl", "old-failed.jsonl", {("units", "docs-api.service"): "failed disabled"})
        code, out, _ = self.run_flow("advance", "--evidence", failed)
        self.assertIn(("example.net", "old-side-stopped"), self.moves(out))


class StateAndPlanChanges(Cutover):
    def test_a_plan_change_resets_the_domain_and_hides_its_records(self):
        self.at(example_net="tested-forced")

        def moved(plan):
            docs = plan["domains"][2]
            docs["new"] = {"label": "host-c", "address": "203.0.113.5"}
            docs["records"]["set"][0]["value"] = "203.0.113.5"
            docs["web"] = ["example.net", "docs.example.net"]
        plan = self.plan_variant("changed.json", moved)
        code, out, _ = self.run_flow("next", "--format", "text", plan=plan)
        self.assertNotIn("203.0.113.5                        300", out)
        self.assertNotIn("READY TO SWITCH", out)
        self.assertIn("1. example.net (inventoried): ALERT plan-changed.", out)
        code, out, _ = self.run_flow("status", "--format", "text", plan=plan)
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("ALERT plan-changed: example.net      inventoried"), out)
        code, out, _ = self.run_flow("advance", "--evidence", fixture("old.jsonl"), "--apply", plan=plan)
        saved = self.saved()["example.net"]
        self.assertEqual(saved["step"], "inventoried")
        self.assertEqual([h["step"] for h in saved["history"]], ["tested-forced", "inventoried"])     # history kept
        self.assertEqual(saved["flags"][-1]["flag"], "plan-changed")
        code, out, _ = self.run_flow("status", plan=plan)
        self.assertIsNone(self.of(out, "status", "example.net")[0]["alert"])

    def test_a_step_set_by_hand_without_evidence_is_flagged(self):
        entry = cutover.new_domain_state()
        entry["step"] = "tested-forced"
        with open(self.state, "w", encoding="utf-8") as handle:
            json.dump({"domains": {"example.net": entry}}, handle)
        code, out, _ = self.run_flow("status", "--format", "text")
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("ALERT no-history: example.net      inventoried"), out)
        code, out, _ = self.run_flow("next")
        self.assertFalse(any(e.get("set") for e in self.events(out, "next")))

    def test_a_state_of_the_wrong_shape_is_bad_input_not_a_traceback(self):
        for bad in ({"domains": []}, {"domains": {"example.org": "synced"}},
                    {"domains": {"example.org": {"step": "inventoried", "accepted": [{}]}}},
                    {"domains": {"example.org": {"step": "launched"}}}):
            with self.subTest(state=bad):
                self.write("state.json", json.dumps(bad))
                code, _, err = self.run_flow("status")
                self.assertEqual(code, 4)
                self.assertIn("state.json", err)

    def test_a_second_writer_waits_for_the_lock(self):
        open(self.state + ".lock", "w").close()
        code, out, err = self.run_flow("advance", "--evidence", fixture("old.jsonl"), fixture("new.jsonl"), "--apply")
        self.assertEqual(code, 3)
        self.assertEqual(len(self.events(out, "locked")), 1)
        self.assertFalse(os.path.exists(self.state))
        code, _, _ = self.run_flow("accept", "example.org", "--item", "rows:mysql:shop.orders", "--reason", "x", "--apply")
        self.assertEqual(code, 3)
        os.remove(self.state + ".lock")
        code, _, _ = self.run_flow("advance", "--evidence", fixture("old.jsonl"), fixture("new.jsonl"), "--apply")
        self.assertEqual(code, 0)


class HoldLogAndInputs(Cutover):
    def test_hold_moves_nothing_and_resume_lets_it_go_on(self):
        self.assertEqual(self.run_flow("hold")[0], 0)
        self.assertTrue(os.path.exists(self.state + ".hold"))
        code, out, _ = self.run_flow("advance", "--evidence", fixture("old.jsonl"), fixture("new.jsonl"), "--apply")
        self.assertEqual(code, 3)
        self.assertEqual(len(self.events(out, "held")), 1)
        self.assertEqual(self.events(out, "moved"), [])
        self.assertTrue(self.events(out, "would-move"))
        self.assertFalse(os.path.exists(self.state))
        code, out, _ = self.run_flow("accept", "example.org", "--item", "rows:mysql:shop.orders", "--reason", "x", "--apply")
        self.assertEqual(code, 3)
        self.assertFalse(os.path.exists(self.state))
        code, out, _ = self.run_flow("status", "--format", "text")
        self.assertTrue(out.startswith("HELD"))
        self.run_flow("resume")
        self.assertFalse(os.path.exists(self.state + ".hold"))
        code, out, _ = self.run_flow("advance", "--evidence", fixture("old.jsonl"), fixture("new.jsonl"), "--apply")
        self.assertEqual(code, 0)

    def test_held_with_a_refusal_exits_1(self):
        self.run_flow("hold")
        new = self.inventory("new.jsonl", "new-short.jsonl", {("rows", "mysql:shop.orders"): 1498})
        code, _, _ = self.run_flow("advance", "--evidence", fixture("old.jsonl"), new, "--apply")
        self.assertEqual(code, 1)

    def test_every_event_goes_to_the_log_file_too(self):
        log = os.path.join(self.folder, "cutover.log")
        code, out, _ = self.run_flow("advance", "--evidence", fixture("old.jsonl"), fixture("new.jsonl"), "--log", log)
        self.assertEqual(read_text(log), out)
        code, out, _ = self.run_flow("status", "--format", "text", "--log", log)
        self.assertEqual(read_jsonl(log)[-1]["event"], "status")
        self.assertNotIn('"event"', out)

    def test_unusable_files_are_bad_input(self):
        parity = self.write("parity.jsonl", [{"kind": "rows", "key": "mysql:shop.orders", "old": 1, "new": 1, "verdict": "differs"},
                                             {"summary": {}, "equal": 0, "differ": 1}])
        for path, words in ((parity, "parity-diff output: pass both host-inventory files"),
                            (self.write("empty.jsonl", ""), "an empty file"),
                            (self.write("junk.jsonl", [{"a": 1}]), "not a record of a piece this flow reads"),
                            (self.write("notes.txt", "the site looks fine to me\n"), "not JSON Lines from a piece")):
            with self.subTest(file=os.path.basename(path)):
                code, _, err = self.run_flow("advance", "--evidence", path)
                self.assertEqual(code, 4)
                self.assertIn(words, err)

    def test_it_runs_only_parity_diff_boot_drift_and_dns_expect(self):
        self.at(example_org="new-side-started")
        self.run_flow("advance", "--evidence", fixture("old.jsonl"), fixture("new.jsonl"), fixture("dns-example.org.txt"),
                      "--forced", fixture("forced-example.org.jsonl"))
        self.run_flow("next")
        self.assertTrue(self.pieces_run)
        self.assertTrue(set(self.pieces_run) <= {"parity-diff", "boot-drift", "dns-expect"}, self.pieces_run)
        allowed = {os.path.join(TOOLBOX, "components", f"{name}.py") for name in ("parity-diff", "boot-drift", "dns-expect")}
        self.assertTrue(self.programs)
        for argv in self.programs:          # every program the flow started, subprocesses included
            self.assertEqual(argv[:2], [sys.executable, "-I"])
            self.assertIn(argv[2], allowed)
        with self.assertRaises(cutover.common.ToolError):
            cutover.run_piece("probe-outside", ["--target", "https://example.org/"])
        with open(os.path.join(TOOLBOX, "flows", "cutover.py"), encoding="utf-8") as handle:
            source = handle.read()
        for word in ("import socket", "http.client", "urllib.request", "shell=True", '["ssh"', "'ssh',", '"sudo"'):
            self.assertNotIn(word, source)


class StatusAndNext(Cutover):
    def test_status_shows_step_evidence_and_what_blocks(self):
        self.run_flow("advance", "--evidence", fixture("old.jsonl"), fixture("new.jsonl"), "--apply")
        code, out, _ = self.run_flow("status", "--format", "text")
        self.assertEqual(code, 0)
        self.assertIn("example.org      new-side-started  evidence: host-b: 2 service(s) running and starting at boot", out)
        self.assertIn("blocks: tested-forced needs --forced files: an http answer for example.org, www.example.org", out)

    def test_never_started_with_dns_on_the_new_server_is_shown_first(self):
        self.at(example_org="new-side-started", example_com="synced")
        new = self.inventory("new.jsonl", "new-blog-stopped.jsonl", {("containers", "blog-web"): "exited unless-stopped"})
        code, out, _ = self.run_flow("advance", "--evidence", new, fixture("dns-probe-example.com.jsonl"), "--apply")
        self.assertEqual(code, 1)
        self.assertEqual(self.events(out, "alert")[0]["alert"], "never-started")
        code, out, _ = self.run_flow("status", "--format", "text")
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("ALERT never-started: example.com      synced"), out)
        self.assertIn("blocks: new-side-started refused: container blog-web: exited on host-b: not running", out)
        first = self.events(self.run_flow("next")[1], "next")[0]
        self.assertEqual((first["domain"], first["alert"], first["action"]), ("example.com", "never-started", "start-new"))

    def test_next_shows_records_only_for_domains_ready_to_switch(self):
        self.at(example_org="tested-forced", example_net="synced", example_com="checked-outside")
        code, out, _ = self.run_flow("next", "--format", "text")
        self.assertEqual(code, 0)
        self.assertIn("== registrar-a (the registrar's DNS page): ready to switch: example.org; do not change yet: example.net", out)
        shop = out.split("example.org (tested-forced)", 1)[1].split("\n\n", 1)[0]
        self.assertIn("READY TO SWITCH", shop)
        self.assertIn("mail.example.org         A      192.0.2.10                         300", shop)
        self.assertIn("Leave these as they are (do not touch):", shop)
        docs = out.split("example.net (synced)", 1)[1].split("\n\n", 1)[0]
        self.assertIn("DNS: do not change example.net at registrar-a yet", docs)
        self.assertNotIn("set exactly", docs)
        self.assertIn("on host-a: docker update --restart=no blog-web; docker stop blog-web",
                      out.split("example.com (checked-outside)", 1)[1])

    def test_forced_commands_cover_every_new_address(self):
        def dual(plan):
            plan["domains"][2]["new"] = {"label": "host-b", "addresses": [NEW, "2001:db8::10"]}
        plan = self.plan_variant("dual.json", dual)
        self.at(plan=plan, example_net="new-side-started")
        code, out, _ = self.run_flow("next", "--format", "text", plan=plan)
        self.assertIn("--resolve example.net:443:192.0.2.10 ", out)
        self.assertIn("--resolve example.net:443:[2001:db8::10] ", out)


class Help(unittest.TestCase):
    def test_help_and_the_index_of_tb(self):
        script = os.path.join(TOOLBOX, "flows", "cutover.py")
        done = subprocess.run([sys.executable, "-I", script, "--help"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0)
        self.assertIn("old-side-stopped  on the OLD inventory", done.stdout)
        listed = subprocess.run([sys.executable, "-I", os.path.join(TOOLBOX, "tb.py"), "list", "cutover"],
                                capture_output=True, text=True)
        self.assertIn("flow      cutover", listed.stdout)


if __name__ == "__main__":
    unittest.main()
