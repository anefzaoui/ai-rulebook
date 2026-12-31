"""Tests for kit/hooks/guard.py: every real incident is refused, and ordinary work is not.

A guard that blocks real work gets turned off, so the allowed cases matter as much as the refused ones.
Run: python3 kit/tests/test_guard.py
"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("guard", os.path.join(HERE, "..", "hooks", "guard.py"))
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

ROOT = tempfile.mkdtemp(prefix="guard-test-")
WS = os.path.join(ROOT, "work").replace("\\", "/")
PROJECT = os.path.join(ROOT, "project").replace("\\", "/")
RUN = WS + "/run-notes"  # a notes folder inside the checkout, not its checklist
for folder in (WS + "/.git", PROJECT + "/.git", RUN):
    os.makedirs(folder, exist_ok=True)


def cfg(**over):
    c = {"workspace": WS, "protected": list(guard.DEFAULT_PROTECTED),
         "secrets": list(guard.DEFAULT_SECRETS), "allow": [], "project": PROJECT}
    c.update(over)
    return c


def rule(command, **over):
    """The id of the rule a command breaks, or None."""
    try:
        guard.check_command(command, cfg(**over), WS)
    except guard.Refusal as r:
        return r.rule
    return None


class Refused(unittest.TestCase):
    cases = [
        ("git stash", "stash"), ("git stash pop", "stash"), ("git -C /x/y stash apply", "stash"),
        ("git reset --hard origin/main", "discard-work"), ("git clean -fdx", "discard-work"),
        ("git checkout -- .", "discard-work"), ("git checkout .", "discard-work"),
        ("git restore src/a.rs", "discard-work"),
        ("git push --force origin main", "force-push"), ("git push -f", "force-push"),
        ("git push origin +main", "force-push"), ("git push --force-with-lease", "force-push"),
        ("git commit --no-verify -m x", "skip-hooks"),
        ('git commit -m "Fix the crash (Fixes #12)"', "closing-word"),
        ('gh pr create --title t --body "Closes #4"', "closing-word"),
        ("gh pr merge 12 --squash", "merge"),
        ("gh api -X PUT repos/o/r/pulls/3/merge -f merge_method=squash", "merge"),
        ("env", "env-dump"), ("printenv", "env-dump"), ("export -p", "env-dump"),
        ("declare -x", "env-dump"), ("set", "env-dump"), ("Get-ChildItem env:", "env-dump"),
        ("gci env: | sort Name", "env-dump"),
        ("ps aux | grep node", "process-args"), ("ps -ef", "process-args"),
        ("ps -eo pid,args", "process-args"), ("ps axo pid,command", "process-args"),
        ("Get-CimInstance Win32_Process | select ProcessId, CommandLine", "process-args"),
        ("pkill -f server.py", "kill-by-name"), ("taskkill /IM node.exe /F", "kill-by-name"),
        ("Stop-Process -Name brave", "kill-by-name"),
        ("rm o*.bin h*.txt", "wildcard-delete"),  # a real cleanup that ran in the owner's checkout
        ("rm -rf build", "relative-delete"), ("Remove-Item -Recurse tmp", "relative-delete"),
        ("find /tmp/x -name '*.log' -delete", "wildcard-delete"),
        ("ls | xargs rm", "wildcard-delete"),
        ("rm -rf /etc/other", "outside-workspace"),
        ("function cli { & mdm.exe @args }", "alias-name"),  # ran Clear-Item instead
        ("python3 -m http.server --bind 0.0.0.0 8000", "public-bind"),
        ("node server.js --host 0.0.0.0", "public-bind"),
        ("cat .env", "secret-read"), ("cat ~/.ssh/id_ed25519", "secret-read"),
        ("echo x > tests/acceptance/login.spec.ts", "protected-path"),
        ("sed -i s/a/b/ scripts/check.sh", "protected-path"),
        ("bash -c 'git stash pop'", "stash"),
        ("powershell -Command \"git reset --hard\"", "discard-work"),
        ("cd /x && git stash", "stash"),
        ("FOO=1 git push -f", "force-push"),
        ("$cli = Join-Path $root 'mdm.exe'; cli --version", "alias-name"),  # the 11-28 incident
        ("cat k/.env.local", "secret-read"),
        ("Remove-Item -Recurse -Force target\\debug\\incremental", "relative-delete"),
        ("Remove-Item -Path C:\\Windows\\Temp\\x -ErrorAction SilentlyContinue", "outside-workspace"),
        ("Get-ChildItem C:\\out\\; git stash", "stash"),  # the backslash once hid the next command
        ("cd D:\\work\\ && git reset --hard", "discard-work"),
        ("echo 'a > b' > scripts/check.sh", "protected-path"),
        ('echo x >> "scripts/check.sh"', "protected-path"),
    ]

    def test_each_case_is_refused_by_its_rule(self):
        for command, expected in self.cases:
            with self.subTest(command=command):
                self.assertEqual(rule(command), expected)


class Allowed(unittest.TestCase):
    cases = [
        "git status", "git stash list", "git commit -m 'Refs #12: fix the crash'",
        "git restore --staged src/a.rs", "git checkout -b feature", "git checkout main",
        "git push origin feature", "git log --oneline -5", "git reset --soft HEAD~1",
        "gh pr view 12", "gh pr create --title t --body-file " + WS + "/body.md",
        "grep -rn 'git stash' docs/",  # text about a rule is not the act
        "echo 'never run: rm -rf *'",
        "rm -rf " + WS + "/run-1", "rm " + WS + "/out.txt",
        "ps -eo pid,comm", "printenv HOME", "export PATH=$PATH:/x", "set -euo pipefail",
        "python3 -m http.server --bind 127.0.0.1 8000",
        "cat README.md", "cat " + WS + "/notes.md",
        "echo hi > " + WS + "/out.txt", "echo hi > /dev/null", "cmd 2>&1",
        "function Invoke-Cli { & mdm.exe @args }",
        "cat <<'EOF' > " + WS + "/x.md\nrm -rf *\ngit stash\nEOF",
        "Get-Content " + WS + "/log.txt -Tail 20",
        "env FOO=1 python3 x.py",
        "Remove-Item -Recurse $out", "rm -rf \"$RUN_DIR/x\"",  # unknown until expanded
        "$h = 'C:/tools/send.ps1'; & $h -Tab 1",  # a variable called with & runs its value
        "pkill -P 16139", "Remove-Item Env:MDM_TOKEN -ErrorAction SilentlyContinue",
        "Remove-Item -LiteralPath '" + WS + "/a.lock' -Recurse -Force -ErrorAction SilentlyContinue",
        "if (x) { Remove-Item " + WS.replace("/", "\\") + "\\b.log }", "gh pr comment 5 --body 'this closes #4 once merged'",
        "awk 'NR>75' " + WS + "/a.log", "grep -o '<dt>[^<]*</dt>' " + WS + "/a.html",  # a > in quotes
        "Select-String -Path a.md -Pattern '^(<<<<<<<|=======|>>>>>>>)'",
        "cat >> " + RUN + "/REVIEW.md <<'EOF'\nnotes\nEOF",  # a notes file, not the checklist
    ]

    def test_ordinary_work_passes(self):
        for command in self.cases:
            with self.subTest(command=command):
                self.assertIsNone(rule(command))

    def test_allow_list_lets_a_role_do_its_act(self):
        self.assertIsNone(rule("gh pr merge 12 --squash", allow=["merge"]))

    def test_no_workspace_means_no_workspace_rule(self):
        self.assertIsNone(rule("rm -rf /var/tmp/run-7", workspace=None))


class RemoteCommand(unittest.TestCase):
    """The command sent over ssh is judged like a local one: a pkill -f in it matched its own shell."""
    refused = [
        ("ssh host 'pkill -f server.py'", "kill-by-name"),  # cut the session it ran in, twice
        ('ssh -i /keys/id -p 2222 user@host "ps -eo pid,args"', "process-args"),
        ("ssh -o ConnectTimeout=5 -J jump host sudo pkill -f worker", "kill-by-name"),
        ("ssh -p 22 host pkill -f x", "kill-by-name"),  # 22 is -p's value, not the host
        ("ssh -p2222 -l user host ps aux", "process-args"),
        ("ssh host -t killall node", "kill-by-name"),  # ssh reads options after the host too
        ("ssh -tt host -- killall node", "kill-by-name"),
        ("ssh host \"sudo bash -c 'rm -rf build'\"", "relative-delete"),
        ("ssh -l user host \"sudo -u app bash -lc 'rm /srv/app/*.log'\"", "wildcard-delete"),
        ("timeout 30 ssh host 'cd /srv/app && git stash'", "stash"),
        ("ssh -F /cfg/ssh host env", "env-dump"),
        ("ssh host cat .env", "secret-read"),
        ("bash -c \"ssh host 'sudo bash -c \\\"pkill -f app\\\"'\"", "kill-by-name"),
    ]
    allowed = [
        "ssh host", "ssh -i /keys/id host", "ssh host uptime", "ssh host kill 4242",
        "ssh -p 2222 user@host 'systemctl status nginx'", "ssh host 'ps -eo pid,comm'",
        "ssh host 'rm -rf /srv/app/run-1'",  # an absolute path there; the local workspace is not its rule
        "ssh host 'echo ok > /srv/app/flag'",
        "ssh -o 'ProxyCommand=ssh -W %h:%p jump' host ls",
        "ssh host 'tail -5 /var/log/app.log | grep -c error'",
        "echo 'ssh host pkill -f x'",  # text about a command is not the command
    ]

    def test_inner_commands_are_refused_by_their_rule(self):
        for command, expected in self.refused:
            with self.subTest(command=command):
                self.assertEqual(rule(command), expected)

    def test_ordinary_remote_work_passes(self):
        for command in self.allowed:
            with self.subTest(command=command):
                self.assertIsNone(rule(command))

    def test_the_refusal_says_it_was_the_remote_command(self):
        with self.assertRaises(guard.Refusal) as caught:
            guard.check_command("ssh host 'pkill -f app'", cfg(), WS)
        self.assertIn("another machine", caught.exception.text())

    def test_the_inner_rule_is_allowed_by_its_own_id(self):
        self.assertIsNone(rule("ssh host 'pkill -f app'", allow=["kill-by-name"]))


class PgrepListing(unittest.TestCase):
    """pgrep -a / --list-full, and -l with -f, print each match's command line; ids, names and counts do not."""
    refused = [
        "pgrep -a node", "pgrep -af server.py", "pgrep -fa server.py", "pgrep -fl worker", "pgrep -lf worker",
        "pgrep -f -l worker", "pgrep -l -f worker", "pgrep --list-full node", "pgrep --list-f node",
        "pgrep --full --list-name worker", "pgrep -fla app", "pgrep -u app -a node", "pgrep -uapp -af node",
        "pgrep node -a",  # options may follow the pattern
        "sudo pgrep -af gunicorn", "/usr/bin/pgrep -a node", "pgrep -af node | head -3",
        "ssh host pgrep -af node", "ssh -p 2222 user@host 'pgrep --list-full python'",
        "ssh host \"sudo bash -c 'pgrep -fl worker'\"", "ssh jump ssh inner 'pgrep -a nginx'",
    ]
    allowed = [
        "pgrep -x nginx", "pgrep -c node", "pgrep -f server.py", "pgrep -l nginx", "pgrep -u app node",
        "pgrep -d, node",  # -d takes a value: the "," is the delimiter
        "pgrep -da node",  # "a" is the delimiter here, not --list-full
        "pgrep -F /run/app.pid", "pgrep -- -a",  # after --, "-a" is the pattern
        "ssh host pgrep -x nginx", "ssh host 'pgrep -c node'", "echo 'pgrep -af node'",
    ]

    def test_command_line_listings_are_refused(self):
        for command in self.refused:
            with self.subTest(command=command):
                self.assertEqual(rule(command), "process-args")

    def test_ids_names_and_counts_pass(self):
        for command in self.allowed:
            with self.subTest(command=command):
                self.assertIsNone(rule(command))

    def test_the_remote_refusal_says_so(self):
        with self.assertRaises(guard.Refusal) as caught:
            guard.check_command("ssh host 'pgrep -af node'", cfg(), WS)
        self.assertIn("another machine", caught.exception.text())


class RemoteReboot(unittest.TestCase):
    """A reboot was scheduled on a remote machine without the owner's approval."""
    refused = [
        "reboot", "sudo reboot", "poweroff", "halt", "shutdown -r now", "shutdown -h +5",
        "sudo shutdown -r 02:00", "shutdown /r /t 0", "systemctl reboot", "systemctl kexec",
        "sudo systemctl --no-wall poweroff", "systemctl -i halt", "init 6", "sudo init 0", "telinit 6",
        "loginctl reboot", "Restart-Computer -Force", "Stop-Computer",
        "systemd-run --on-active=10m systemctl reboot",
        "sudo systemd-run --on-active 5m /sbin/shutdown -r now",
        "ssh host 'sudo reboot'", "ssh -p 2222 host sudo systemctl reboot",
        "ssh host \"nohup sh -c 'sleep 5; reboot' >/dev/null 2>&1 &\"",
        "timeout -s KILL 10 reboot", "timeout --signal KILL 10 sudo reboot",  # timeout's options
        "systemctl -H host reboot",
        "ssh host 'echo $(reboot)'", "ssh host 'echo `reboot`'", "echo \"$(sudo reboot)\"",
        "ssh a ssh b ssh c ssh d sudo reboot",  # deeper than the old three levels
    ]
    allowed = [
        "shutdown -c", "shutdown /a", "systemctl status", "systemctl restart nginx", "last reboot",
        "echo reboot", "grep -c reboot /var/log/syslog", "uptime", "who -b", "docker compose down",
        "ssh host 'last -x reboot | head -3'", "systemctl list-units --type=service",
        "ssh host 'systemctl status halt'",  # only the verb's place counts
        "shutdown --help", "reboot --help", "systemctl -h",
        "systemd-run -u reboot echo hi",  # -u takes the unit's name, not a command
        "systemd-run -u reboot-later --on-active=1h touch /tmp/flag",
        "systemd-run --on-calendar=daily /usr/local/bin/backup halt",  # an argument of backup
        "command -v reboot",  # a lookup, nothing runs
        "echo '$(reboot)'", "echo $((6 + 1))",  # quoted text; arithmetic
        "git commit -m 'Refs #3: run `reboot` only by hand'",
    ]

    def test_reboots_and_power_offs_are_refused(self):
        for command in self.refused:
            with self.subTest(command=command):
                self.assertEqual(rule(command), "remote-reboot")

    def test_lookalikes_pass(self):
        for command in self.allowed:
            with self.subTest(command=command):
                self.assertIsNone(rule(command))

    def test_the_refusal_says_to_list_it_for_the_owner(self):
        with self.assertRaises(guard.Refusal) as caught:
            guard.check_command("sudo reboot", cfg(), WS)
        self.assertIn("owner", caught.exception.instead)

    def test_allow_list(self):
        self.assertIsNone(rule("ssh host sudo reboot", allow=["remote-reboot"]))


class FirewallRestart(unittest.TestCase):
    """The firewall file began with "flush ruleset": restarting it wiped Docker's network rules."""
    refused = [
        "sudo systemctl restart nftables", "systemctl reload nftables.service", "service nftables restart",
        "systemctl stop nftables", "sudo systemctl restart netfilter-persistent",
        "service netfilter-persistent reload",
        "ssh host 'sudo systemctl restart nftables'",
        "systemctl restart docker && systemctl restart nftables",  # docker first: its rules go after
        "systemctl restart nftables docker",  # one call starts them in any order
        "ssh host sudo systemctl enable --now nftables", "systemctl --now enable nftables",
        "systemctl -H host restart nftables",
        "netfilter-persistent reload", "sudo netfilter-persistent start",
        "/usr/sbin/netfilter-persistent restart", "sudo netfilter-persistent flush",
        # Docker's restart must be on the machine whose firewall was loaded
        "ssh host 'systemctl restart nftables' ; systemctl restart docker",
        "systemctl restart nftables; ssh host 'systemctl restart docker'",
        "ssh host2 'sudo systemctl restart nftables' && ssh host1 'sudo systemctl restart docker'",
        "sudo nft -f /etc/nftables.conf", "ssh host 'nft --file /etc/nftables.conf'",
        "nft flush ruleset",
    ]
    allowed = [
        "sudo systemctl restart nftables && sudo systemctl restart docker",
        "ssh host 'sudo systemctl restart nftables; sudo systemctl restart docker fail2ban'",
        "sudo service nftables restart && sudo service docker restart",
        "systemctl status nftables", "sudo nft list ruleset", "sudo nft -c -f /etc/nftables.conf",
        "systemctl enable nftables", "systemctl restart nginx", "ufw reload",
        "ssh host 'sudo systemctl enable --now nftables && sudo systemctl restart docker'",
        "ssh host 'sudo systemctl restart nftables' && ssh host 'sudo systemctl restart docker'",
        "sudo netfilter-persistent reload && sudo systemctl restart docker",
        "sudo nft -f /etc/nftables.conf && sudo systemctl restart docker",
        "netfilter-persistent save", "nft --check --file /etc/nftables.conf", "nft -cf /etc/nftables.conf",
    ]

    def test_firewall_restarts_without_docker_after_are_refused(self):
        for command in self.refused:
            with self.subTest(command=command):
                self.assertEqual(rule(command), "firewall-restart")

    def test_restart_followed_by_docker_and_lookalikes_pass(self):
        for command in self.allowed:
            with self.subTest(command=command):
                self.assertIsNone(rule(command))

    def test_allow_list(self):
        self.assertIsNone(rule("systemctl restart nftables", allow=["firewall-restart"]))


class PublicBind(unittest.TestCase):
    """Only a server started on every interface is refused; reading, filtering and auditing for
    0.0.0.0 is how a host's exposure gets checked, here or over ssh."""
    refused = [
        "python3 -m http.server --bind 0.0.0.0 8000", "node server.js --host 0.0.0.0",
        "HOST=0.0.0.0 npm run dev", "sudo env HOST=0.0.0.0 PORT=3000 node app.js",
        "php -S 0.0.0.0:8000", "jupyter lab --ip=0.0.0.0", "nc -l 0.0.0.0 9000",
        "ssh host 'python3 -m http.server --bind 0.0.0.0 8000'",
        "bash -c 'node server.js --host 0.0.0.0'",
    ]
    allowed = [
        "ssh host 'ss -tln | grep 0.0.0.0:22'",
        "grep -c '0.0.0.0:8080' /etc/app.conf",
        "ssh host 'journalctl -u app | grep \"listening on 0.0.0.0:3000\"'",
        "docker inspect web | grep -o 0.0.0.0:8080",
        "echo 'servers may not use --host 0.0.0.0'",
        "curl -s 0.0.0.0:8000/health",
        "python3 -m http.server --bind 127.0.0.1 8000", "HOST=127.0.0.1 npm run dev",
    ]

    def test_servers_on_every_interface_are_refused(self):
        for command in self.refused:
            with self.subTest(command=command):
                self.assertEqual(rule(command), "public-bind")

    def test_audits_and_text_pass(self):
        for command in self.allowed:
            with self.subTest(command=command):
                self.assertIsNone(rule(command))


class HookMode(unittest.TestCase):
    def run_hook(self, call):
        stdin = io.StringIO(json.dumps(call))
        err = io.StringIO()
        with mock.patch.object(sys, "stdin", stdin), redirect_stderr(err), \
                mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": PROJECT, "GUARD_WORKSPACE": WS}):
            code = guard.main(["--hook"])
        return code, err.getvalue()

    def test_refusal_exits_2_with_reason_and_alternative(self):
        code, err = self.run_hook({"tool_name": "Bash", "tool_input": {"command": "git stash"}})
        self.assertEqual(code, 2)
        self.assertIn("[stash]", err)
        self.assertIn("Instead:", err)

    def test_edit_of_a_frozen_test_is_refused(self):
        code, err = self.run_hook({"tool_name": "Edit", "tool_input": {
            "file_path": PROJECT + "/tests/acceptance/a.test.js"}})
        self.assertEqual(code, 2)
        self.assertIn("[protected-path]", err)

    def test_write_outside_workspace_is_refused(self):
        code, _ = self.run_hook({"tool_name": "Write", "tool_input": {"file_path": ROOT + "/elsewhere.txt"}})
        self.assertEqual(code, 2)

    def test_write_inside_workspace_passes(self):
        code, _ = self.run_hook({"tool_name": "Write", "tool_input": {"file_path": WS + "/a.txt"}})
        self.assertEqual(code, 0)

    def test_read_of_a_secret_is_refused(self):
        code, _ = self.run_hook({"tool_name": "Read", "tool_input": {"file_path": PROJECT + "/.env"}})
        self.assertEqual(code, 2)

    def test_a_config_that_is_not_an_object_keeps_the_defaults(self):
        fd, path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w") as fh:
            json.dump(["merge"], fh)
        with mock.patch.dict(os.environ, {"GUARD_CONFIG": path}):
            c = guard.load_config(PROJECT)
        self.assertEqual(c["allow"], [])
        self.assertEqual(c["protected"], guard.DEFAULT_PROTECTED)

    def test_bad_input_is_exit_1_not_a_silent_pass(self):
        err = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO("not json")), redirect_stderr(err):
            self.assertEqual(guard.main(["--hook"]), 1)


if __name__ == "__main__":
    unittest.main()
