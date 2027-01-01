"""Tests for ops-script-lint. Scripts are made up; a fake password is built at run time, so this file
holds nothing a secret scanner would flag. Nothing is ever run: the lint only reads."""
import os
import tempfile
import unittest

from helpers import TOOLBOX, GitRepos, load_piece, records, run_main

piece = load_piece("ops-script-lint")
FIXTURES = os.path.join(TOOLBOX, "tests", "fixtures", "ops-script-lint")
FAKE_PASSWORD = "not" + "-a-real-" + "one"


def rules(text):
    """(line, rule) of every finding in a script's text."""
    return [(line, rule) for line, rule, _, _ in piece.lint_text(text)]


def rule_ids(text):
    return [rule for _, rule in rules(text)]


STRICT = "#!/bin/sh\nset -eu\n"


class Fixtures(unittest.TestCase):
    def test_the_risky_script_has_one_of_each(self):
        code, out, err = run_main(piece, [os.path.join(FIXTURES, "risky.sh")])
        self.assertEqual(code, 1)
        found = [(r["line"], r["rule"], r["severity"]) for r in records(out)]
        self.assertEqual(found, [
            (1, "strict-mode", "warning"), (3, "default-target", "error"),
            (8, "secret-in-remote-command", "error"), (9, "secret-in-remote-command", "error"),
            (10, "kill-by-name", "error"), (11, "firewall-restart", "error"),
            (12, "restart-without-configtest", "warning"), (14, "restart-without-configtest", "note"),
            (15, "rm-unset-var", "error"), (17, "unbounded-wait", "warning"), (20, "curl-pipe-sh", "error"),
            (21, "hardcoded-version", "note"), (23, "reboot", "warning")])
        self.assertIn("11 finding(s), 2 note(s) (1 file(s), 23 line(s) scanned)", err)
        self.assertEqual(set(records(out)[0]), {"path", "line", "rule", "severity", "why"})

    def test_the_careful_script_is_clean(self):
        code, out, err = run_main(piece, [os.path.join(FIXTURES, "careful.sh")])
        self.assertEqual((code, out), (0, ""))
        self.assertIn("nothing found (1 file(s), 22 line(s) scanned)", err)

    def test_text_format(self):
        _, out, _ = run_main(piece, [os.path.join(FIXTURES, "risky.sh"), "--format", "text"])
        self.assertIn("risky.sh:10: error kill-by-name: pkill -f matches", out)


class NeverPrintsTheMatch(unittest.TestCase):
    def test_a_password_in_a_script_stays_out_of_the_report(self):
        script = STRICT + f"ssh host-a \"mysql -u root -p{FAKE_PASSWORD} -e 'SELECT 1'\"\n" \
                          f"mariadb --password={FAKE_PASSWORD}\nsshpass -p {FAKE_PASSWORD} ssh host-a true\n"
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "s.sh")
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(script)
            for fmt in ("jsonl", "text"):
                code, out, err = run_main(piece, [path, "--format", fmt])
                self.assertEqual(code, 1)
                self.assertNotIn(FAKE_PASSWORD, out + err)
                self.assertNotIn("root", out + err)
        finally:
            os.remove(path)
            os.rmdir(folder)


class Rules(unittest.TestCase):
    def test_strict_mode(self):
        self.assertEqual(rule_ids("#!/bin/bash\n# notes\n\nset -euo pipefail\n"), [])
        self.assertEqual(rule_ids("#!/bin/bash\nset -o errexit\n"), [])
        self.assertEqual(rule_ids("#!/bin/bash -e\necho hi\n"), [])
        self.assertEqual(rule_ids("#!/bin/bash\n" + "true\n" * 12 + "set -e\n"), ["strict-mode"])
        self.assertEqual(rule_ids("# a library, sourced\nhelper() { true; }\n"), [])   # no #! line
        self.assertEqual(rule_ids("#!/bin/sh\n# lint: allow strict-mode it must go on after errors\necho\n"), [])

    def test_default_target(self):
        self.assertEqual(rules(STRICT + 'SERVER="${SERVER:-host-a}"\n'), [(3, "default-target")])
        self.assertEqual(rules(STRICT + 'target() { local t="${1:-host-a}"; }\n'), [(3, "default-target")])
        self.assertEqual(rules(STRICT + 'TARGET=${1:-host-b}\n'), [(3, "default-target")])
        self.assertEqual(rules(STRICT + ': "${DEPLOY_HOST:=host-a}"\n'), [(3, "default-target")])
        for fine in ('SERVER="${SERVER:?which server?}"', 'DB_HOST="${DB_HOST:-localhost}"',
                     'H="${HOST:-}"', 'echo "${SERVER:-none}"', 'NAME="${HOSTNAME:-x}"', 'PORT="${PORT:-22}"'):
            self.assertEqual(rules(STRICT + fine + "\n"), [], fine)

    def test_default_target_needs_a_whole_word_and_a_machine(self):
        # Whole words of the name: these name the machine the script acts on.
        for bad in ('HOSTS="${HOSTS:-host-a host-b}"', 'PROD_SERVER=${PROD_SERVER:-host-a}',
                    'SSH_TARGET="${SSH_TARGET:-host-a}"', 'TARGET_HOST=${2:-host-b}',
                    'run_on_host() { ssh "${1:-host-a}" "$2"; }', 'deploy-target() { t=${1:-host-a}; }'):
            self.assertEqual(rule_ids(STRICT + bad + "\n"), ["default-target"], bad)
        # A substring (VHOST, ghost), a property of the machine (_DIR, _NAME, _KEY, _TYPE, ...), or the
        # host of a service the app talks to (usually local or a Compose service): not a target.
        for fine in ('HOST_KEY_TYPE=${HOST_KEY_TYPE:-ed25519}', 'SERVER_NAME=${SERVER_NAME:-example.org}',
                     'DB_HOST=${DB_HOST:-db}', 'VHOST=${VHOST:-default}', 'TARGET_DIR=${TARGET_DIR:-/srv/app}',
                     'HOST_PATH=${HOST_PATH:-/srv}', 'SERVER_FILE=${SERVER_FILE:-hosts.txt}',
                     'SERVER_PORT=${SERVER_PORT:-8080}', 'TARGET_URL=${TARGET_URL:-https://example.org}',
                     'HOST_USER=${HOST_USER:-deploy}', 'REDIS_HOST=${REDIS_HOST:-redis}',
                     'SMTP_SERVER="${SMTP_SERVER:-mail}"', 'GHOST=${GHOST:-x}',
                     'ghost_mode() { m="${1:-dark}"; }', 'get_hostname() { h=${1:-x}; }'):
            self.assertEqual(rules(STRICT + fine + "\n"), [], fine)

    def test_secret_in_remote_command(self):
        for bad in ('ssh host-a "MYSQL_PWD=$DB_PASS mysql -e \'SELECT 1\'"',
                    "ssh host-a 'echo $ADMIN_TOKEN | tee /root/t'",
                    'ssh "$H" "mysql -e \\"CREATE USER x IDENTIFIED BY \'$P\'\\""',
                    'ssh host-a "password=x ./setup"',
                    'mysqldump -u root -p"$X" db', "mysql -proot", 'curl --password=x https://example.org',
                    'sshpass -p "$PW" ssh host-a true', 'tool -p"$DB_PASSWORD"'):
            self.assertEqual(rule_ids(STRICT + bad + "\n"), ["secret-in-remote-command"], bad)
        for fine in ('ssh -p 2222 host-a true', 'ssh -p "$PORT" host-a "systemctl status x"', 'mkdir -p /srv/x',
                     'mysql --defaults-extra-file=/root/.my.cnf', 'echo "use mysql -p to be asked"',
                     'ssh host-a "cd $PWD && ls"', 'read -r -p "Password: " PW'):
            self.assertEqual(rule_ids(STRICT + fine + "\n"), [], fine)

    def test_a_remote_command_string_across_lines(self):
        script = STRICT + 'ssh host-a "\n  cd /srv\n  mysql -u root -p$ROOT_PASS\n"\n'
        self.assertEqual(rules(script), [(3, "secret-in-remote-command"), (5, "secret-in-remote-command")])

    def test_kill_by_name(self):
        found = piece.lint_text(STRICT + "pkill -f worker\nsudo killall nginx\n")
        self.assertEqual([(l, r, s) for l, r, s, _ in found], [(3, "kill-by-name", "error"), (4, "kill-by-name", "warning")])
        for fine in ('echo "then pkill -f it"', "grep 'pkill' notes.txt", "log_step 'killall done'", "kill \"$PID\""):
            self.assertEqual(rule_ids(STRICT + fine + "\n"), [], fine)
        self.assertEqual(rule_ids(STRICT + 'ssh host-a "pkill -f queue"\n'), ["kill-by-name"])
        self.assertEqual(rule_ids(STRICT + "remote 'pkill -f queue'\n"), ["kill-by-name"])   # a helper's argument

    def test_firewall_restart(self):
        def severities(script):
            return [(r, s) for _, r, s, _ in piece.lint_text(STRICT + script)]
        uses_both = "docker compose up -d\nfail2ban-client status\n"
        self.assertEqual(severities(uses_both + "systemctl restart nftables\n"), [("firewall-restart", "error")])
        found = piece.lint_text(STRICT + "fail2ban-client status\nsystemctl reload nftables\nsystemctl restart docker\n")
        self.assertEqual([s for _, _, s, _ in found], ["error"])
        self.assertIn("fail2ban", found[0][3])
        self.assertNotIn("docker and", found[0][3])
        for fine in ("systemctl restart nftables\nsystemctl restart docker\nsystemctl restart fail2ban\n",
                     "systemctl restart nftables docker fail2ban\n", "nft -c -f /etc/nftables.conf\n",
                     "systemctl status nftables\n"):
            self.assertEqual(rule_ids(STRICT + fine), [], fine)
        for bad in ("nft -f /etc/nftables.conf\n", "nft flush ruleset\n", "firewall-cmd --reload\n",
                    "service nftables restart\n", "systemctl enable --now nftables\n"):
            self.assertEqual(severities(uses_both + bad), [("firewall-restart", "error")], bad)
        # A restart of docker before the firewall's does not count.
        self.assertEqual(severities("systemctl restart docker fail2ban\nsystemctl restart nftables\n"),
                         [("firewall-restart", "error")])

    def test_firewall_restart_on_a_host_the_script_says_nothing_about(self):
        # Names neither Docker nor fail2ban: maybe the host runs neither, so a note (exit 0), not an error.
        found = piece.lint_text(STRICT + "systemctl restart nftables\n")
        self.assertEqual([(r, s) for _, r, s, _ in found], [("firewall-restart", "note")])
        self.assertIn("docker or fail2ban", found[0][3])
        # Uses Docker, restarts it; fail2ban never named: a note for fail2ban only.
        found = piece.lint_text(STRICT + "systemctl restart nftables\nsystemctl restart docker\n")
        self.assertEqual([(r, s) for _, r, s, _ in found], [("firewall-restart", "note")])
        self.assertIn("never names fail2ban", found[0][3])
        # Uses Docker and does not restart it: an error, whatever fail2ban.
        found = piece.lint_text(STRICT + "docker ps\nnft -f /etc/nftables.conf\n")
        self.assertEqual([(r, s) for _, r, s, _ in found], [("firewall-restart", "error")])
        self.assertIn("uses docker; no restart of docker", found[0][3])
        # A comment does not count as naming it.
        self.assertEqual([s for _, _, s, _ in piece.lint_text(STRICT + "# docker host\nnft flush ruleset\n")],
                         ["note"])

    def test_ufw_is_not_a_firewall_restart(self):
        # ufw reload/enable rebuild only ufw's own chains; Docker's and fail2ban's rules stay.
        for fine in ("ufw reload\n", "ufw --force enable\n", "sudo ufw enable\n", "systemctl restart ufw\n",
                     "service ufw restart\n", "docker ps\nufw reload\n"):
            self.assertEqual(rule_ids(STRICT + fine), [], fine)

    def test_restart_without_configtest(self):
        found = piece.lint_text(STRICT + "systemctl restart ssh\n")
        self.assertEqual([(r, s) for _, r, s, _ in found], [("restart-without-configtest", "error")])
        self.assertIn("sshd -t", found[0][3])
        for fine in ("sshd -t\nsystemctl restart ssh\n", "/usr/sbin/sshd -t && systemctl reload sshd\n",
                     "nginx -t && nginx -s reload\n", "apache2ctl configtest\nsystemctl reload apache2\n",
                     "postfix check && postfix reload\n", "systemctl restart php8.2-fpm-x\n"):
            self.assertEqual([r for r in rule_ids(STRICT + fine) if r != "hardcoded-version"], [], fine)
        self.assertEqual(rule_ids(STRICT + "systemctl reload nginx\nnginx -t\n"), ["restart-without-configtest"])
        self.assertEqual(rule_ids(STRICT + "service apache2 restart\n"), ["restart-without-configtest"])
        severities = [s for _, _, s, _ in piece.lint_text(STRICT + "systemctl restart mariadb.service\n")]
        self.assertEqual(severities, ["note"])

    def test_reboot(self):
        for bad in ("reboot", "sudo shutdown -r now", "systemctl reboot", "ssh host-a sudo reboot",
                    "ssh host-a 'reboot'", "init 6", "[ -f /var/run/reboot-required ] && reboot"):
            self.assertEqual(rule_ids(STRICT + bad + "\n"), ["reboot"], bad)
        for fine in ('echo "a reboot is needed"', "shutdown -c", 'case "$1" in\n  reboot) echo hi ;;\nesac',
                     "reboot_later() { true; }", "cat /var/run/reboot-required", "warn 'please reboot'"):
            self.assertEqual(rule_ids(STRICT + fine + "\n"), [], fine)

    def test_rm_unset_var(self):
        for bad in ('rm -rf "$DIR/"*', "rm -rf $DIR/cache", 'rm -r "${DIR}/x"', 'sudo rm -fr "$1/"',
                    'rm --recursive --force "$D"/old'):
            self.assertEqual(rule_ids(STRICT + bad + "\n"), ["rm-unset-var"], bad)
        for fine in ('rm -rf "${DIR:?}/"*', 'rm -rf "${DIR?}/x"', 'rm -f "$DIR/file"', "rm -rf /tmp/x",
                     'echo "rm -rf $DIR/"'):
            self.assertEqual(rule_ids(STRICT + fine + "\n"), [], fine)

    def test_unbounded_wait(self):
        self.assertEqual(rules(STRICT + "until curl -fs https://example.org; do sleep 2; done\n"),
                         [(3, "unbounded-wait")])
        self.assertEqual(rules(STRICT + "while true; do\n  check || { sleep 5; continue; }\n  break\ndone\n"),
                         [(3, "unbounded-wait")])
        for fine in ("for i in 1 2 3; do sleep 1; done",
                     "n=0\nwhile [ $n -lt 10 ]; do n=$((n+1)); sleep 1; done",
                     "tries=0\nuntil ok; do tries=$((tries+1)); sleep 1; done",
                     "while read -r line; do echo \"$line\"; sleep 1; done < list.txt",
                     "until timeout 5 true; do sleep 1; done",
                     "while true; do\n  work\ndone"):
            self.assertEqual(rule_ids(STRICT + fine + "\n"), [], fine)
        # A nested loop with a counter does not bound the outer one.
        script = STRICT + "while ! up; do\n  for i in 1 2; do sleep 1; done\ndone\n"
        self.assertEqual(rules(script), [(3, "unbounded-wait")])

    def test_curl_pipe_sh(self):
        for bad in ("curl -fsSL https://example.org/i.sh | sh", "wget -qO- https://example.org/i | sudo bash",
                    'bash -c "$(curl -fsSL https://example.org/i.sh)"', "bash <(curl -s https://example.org/i)",
                    "curl -s https://example.org/i | sudo -E bash -s -- --flag"):
            self.assertEqual(rule_ids(STRICT + bad + "\n"), ["curl-pipe-sh"], bad)
        for fine in ("curl -fsSLo /tmp/i.sh https://example.org/i.sh", "curl -s https://example.org | grep ok",
                     "echo 'never curl | sh'"):
            self.assertEqual(rule_ids(STRICT + fine + "\n"), [], fine)

    def test_hardcoded_version_is_a_note(self):
        found = piece.lint_text(STRICT + "systemctl restart php8.2-fpm\ncp x /etc/php/8.3/fpm/conf.d/\n")
        self.assertEqual([(l, r, s) for l, r, s, _ in found],
                         [(3, "hardcoded-version", "note"), (4, "hardcoded-version", "note")])
        self.assertEqual(rule_ids(STRICT + "python3 -m venv /srv/x\n"), [])

    def test_notes_alone_exit_zero(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "s.sh")
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(STRICT + "apt-get install -y php8.2-cli\n")
            code, out, err = run_main(piece, [path])
            self.assertEqual(code, 0)
            self.assertEqual([r["rule"] for r in records(out)], ["hardcoded-version"])
            self.assertIn("nothing found, 1 note(s)", err)
        finally:
            os.remove(path)
            os.rmdir(folder)


class Reading(unittest.TestCase):
    def test_comments_are_not_code(self):
        self.assertEqual(rule_ids(STRICT + "# then reboot and pkill -f it\ntrue  # reboot\n"), [])
        self.assertEqual(rule_ids(STRICT + 'echo "${#ARR[@]} items, $# args"; reboot\n'), ["reboot"])

    def test_a_heredoc_fed_to_a_shell_is_code_and_one_for_a_file_is_data(self):
        script = STRICT + "ssh host-a bash -s <<'EOF'\npkill -f worker\nEOF\n" \
                          "cat > /etc/motd <<EOF\nDon't reboot; pkill -f nothing.\nEOF\nreboot\n"
        self.assertEqual(rules(script), [(4, "kill-by-name"), (9, "reboot")])

    def test_an_indented_heredoc_end(self):
        script = STRICT + "cat > /tmp/x <<-EOF\n\treboot\n\tEOF\nreboot\n"
        self.assertEqual(rules(script), [(6, "reboot")])

    def test_continued_lines_report_the_right_line(self):
        script = STRICT + "do_thing \\\n  --flag \\\n  && pkill -f worker\n"
        self.assertEqual(rules(script), [(5, "kill-by-name")])


class Allow(unittest.TestCase):
    def test_an_allow_comment_with_a_reason_silences_that_line(self):
        script = STRICT + "pkill -f worker  # lint: allow kill-by-name runs on the console, not over SSH\npkill -f other\n"
        self.assertEqual(rules(script), [(4, "kill-by-name")])

    def test_several_rules_on_one_comment(self):
        script = STRICT + "pkill -f w; reboot  # lint: allow kill-by-name,reboot a lab machine\n"
        self.assertEqual(rules(script), [])

    def test_an_allow_without_a_reason_does_not_count(self):
        found = piece.lint_text(STRICT + "reboot  # lint: allow reboot\n")
        self.assertEqual([r for _, r, _, _ in found], ["reboot"])
        self.assertIn("gives no reason", found[0][3])

    def test_allowing_another_rule_does_not_silence_this_one(self):
        self.assertEqual(rule_ids(STRICT + "reboot  # lint: allow kill-by-name not this one\n"), ["reboot"])


class Inputs(unittest.TestCase):
    def test_a_folder_gives_its_shell_scripts_only(self):
        code, out, err = run_main(piece, [FIXTURES])
        self.assertEqual(code, 1)
        self.assertEqual({os.path.basename(r["path"]) for r in records(out)}, {"risky.sh"})
        self.assertIn("(2 file(s), 45 line(s) scanned)", err)

    def test_git_files_lints_tracked_shell_scripts(self):
        repos, here = GitRepos(), os.getcwd()
        try:
            repos.commit({"deploy.sh": STRICT + "reboot\n", "tool": "#!/usr/bin/env bash\nset -e\npkill -f x\n",
                          "notes.txt": "pkill -f x\n", "lib.bash": "reboot\n"}, "scripts")
            os.chdir(repos.checkout)
            code, out, err = run_main(piece, ["--git-files"])
            self.assertEqual(code, 1)
            self.assertEqual(sorted((r["path"], r["rule"]) for r in records(out)),
                             [("deploy.sh", "reboot"), ("lib.bash", "reboot"), ("tool", "kill-by-name")])
            self.assertIn("(3 file(s)", err)
        finally:
            os.chdir(here)
            repos.cleanup()

    def test_needs_one_input_and_a_missing_file_stops_it(self):
        self.assertEqual(run_main(piece, [])[0], 4)
        code, out, err = run_main(piece, [os.path.join(FIXTURES, "risky.sh"), os.path.join(FIXTURES, "missing.sh")])
        self.assertEqual((code, out), (4, ""))
        self.assertIn("could not be read", err)

    def test_help_works(self):
        code, out, _ = run_main(piece, ["--help"])
        self.assertEqual(code, 0)
        self.assertIn("lint: allow RULE reason", out)


if __name__ == "__main__":
    unittest.main()
