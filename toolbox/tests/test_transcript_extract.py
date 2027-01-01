"""Tests for transcript-extract. Every fake secret is built at run time from pieces, so this file holds
nothing a secret scanner would flag; the transcripts are written to temporary files. No network."""
import importlib.util
import json
import os
import sys
import tempfile
import unittest

from helpers import TOOLBOX, load_piece, records, run_main

piece = load_piece("transcript-extract")
scanner = load_piece("scan-for-secrets")

FAKE_PASSWORD = "fake" + "-pw-" + "4u"
FAKE_GITHUB_TOKEN = "gh" + "p_" + "A1b2C3d4" * 5
FAKE_KEY_BLOCK = ("-----BEGIN " + "OPENSSH PRIVATE" + " KEY-----\n" + "b3Blbn" + "NzaC1rZXk" * 4 + "\n"
                  + "-----END " + "OPENSSH PRIVATE" + " KEY-----")
FAKE_BEARER = "abc" + "DEF123" * 4


def load_agent_redact():
    """The mini-agent's redact.py (std-lib only, it imports nothing of the agent's)."""
    spec = importlib.util.spec_from_file_location("agent_redact", os.path.join(TOOLBOX, "agent", "redact.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_agent_transcript():
    """The mini-agent's own transcript writer, so the test reads what the agent really writes."""
    folder = os.path.join(TOOLBOX, "agent")
    if folder not in sys.path:
        sys.path.insert(0, folder)   # its parts import each other by name, as agent.py does
    path = os.path.join(folder, "transcript.py")
    spec = importlib.util.spec_from_file_location("agent_transcript", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def user(text, ts="2026-12-01T09:00:00.000Z", **extra):
    return dict({"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}}, **extra)


def assistant(blocks, ts="2026-12-01T09:00:05.000Z", **extra):
    return dict({"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": blocks}}, **extra)


def tool_use(tool_id, name, **inputs):
    return {"type": "tool_use", "id": tool_id, "name": name, "input": inputs}


def tool_result(tool_id, content, is_error=False, ts="2026-12-01T09:00:06.000Z"):
    return user([{"type": "tool_result", "tool_use_id": tool_id, "is_error": is_error, "content": content}], ts=ts)


class Transcripts(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()

    def tearDown(self):
        for name in os.listdir(self.folder):
            os.remove(os.path.join(self.folder, name))
        os.rmdir(self.folder)

    def write(self, name, lines):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            for line in lines:
                handle.write((line if isinstance(line, str) else json.dumps(line)) + "\n")
        return path

    def run_piece(self, argv):
        code, out, err = run_main(piece, argv)
        for secret in (FAKE_PASSWORD, FAKE_GITHUB_TOKEN, FAKE_BEARER, "b3Blbn"):
            self.assertNotIn(secret, out + err)
        return code, out, err


class CopyOfTheScanner(unittest.TestCase):
    def test_the_secret_shapes_equal_the_scanners(self):
        ours = [(kind, shape.pattern, shape.flags) for kind, shape in piece.SECRET_SHAPES]
        theirs = [(kind, shape.pattern, shape.flags) for kind, shape in scanner.SECRET_SHAPES]
        self.assertEqual(ours, theirs, "copy scan-for-secrets' SECRET_SHAPES into transcript-extract again")


class CopyOfTheAgentsRedactor(unittest.TestCase):
    def test_the_ops_shapes_equal_the_agents(self):
        # The two redactors once drifted: each had its own list, and each missed what the other caught.
        agent = load_agent_redact()
        ours = [(kind, shape.pattern, shape.flags) for kind, shape in piece.OPS_SHAPES]
        theirs = [(kind, shape.pattern, shape.flags) for kind, shape in agent.OPS_SHAPES]
        self.assertEqual(ours, theirs, "copy toolbox/agent/redact.py's shapes (start to end of the copy) again")
        for name in ("PEM_BLOCK", "PEM_TAIL"):
            self.assertEqual((getattr(piece, name).pattern, getattr(piece, name).flags),
                             (getattr(agent, name).pattern, getattr(agent, name).flags), name)


class Redaction(unittest.TestCase):
    def redacted(self, text, words=()):
        return piece.Redactor(words)(text)

    def test_each_ops_shape(self):
        cases = {
            "password: " + FAKE_PASSWORD: "password: [redacted: password assignment]",
            "DB_PASSWORD=" + FAKE_PASSWORD + " ./run": "DB_PASSWORD=[redacted: password assignment] ./run",
            "pass=" + FAKE_PASSWORD: "pass=[redacted: password assignment]",
            "mysql -u root -p" + FAKE_PASSWORD + " db": "mysql -u root -p[redacted: mysql password] db",
            "mysqldump --password=" + FAKE_PASSWORD: "mysqldump --password=[redacted: password option]",
            "sshpass -p " + FAKE_PASSWORD + " ssh host-a": "sshpass -p [redacted: sshpass password] ssh host-a",
            "Authorization: Bearer " + FAKE_BEARER: "Authorization: Bearer [redacted: authorization header]",
            "token is Bearer " + FAKE_BEARER: "token is Bearer [redacted: bearer token]",
            "https://deploy:" + FAKE_PASSWORD + "@example.org/x": "https://deploy:[redacted: URL credentials]@example.org/x",
            "key:\n" + FAKE_KEY_BLOCK + "\ndone": "key:\n[redacted: private key block]\ndone",
            "token " + FAKE_GITHUB_TOKEN: "token [redacted: GitHub token]",
            "see /home/" + "alice/notes": "see /home/" + "[redacted: user folder]/notes",
        }
        for text, expected in cases.items():
            with self.subTest(expected=expected):
                self.assertEqual(self.redacted(text), expected)

    def test_the_shapes_it_shares_with_the_agent(self):
        short = "hu" + "nter2"
        cases = {
            "define( 'DB_" + "PASSWORD', '" + FAKE_PASSWORD + "' );": "define( 'DB_" + "PASSWORD', [redacted: defined secret] );",
            "    'db" + "password' => '" + FAKE_PASSWORD + "',": "    'db" + "password' => [redacted: password assignment],",
            '{"pass' + 'word":"' + short + '"}': '{"pass' + 'word":[redacted: password assignment]}',
            "redis-cli -a " + FAKE_PASSWORD + " ping": "redis-cli -a [redacted: redis password] ping",
            "htpasswd -b .htpasswd admin " + FAKE_PASSWORD: "htpasswd -b .htpasswd admin [redacted: htpasswd password]",
            "openssl rsa -passin pass:" + FAKE_PASSWORD: "openssl rsa -passin pass:[redacted: openssl password]",
            "The pass" + "word is " + short + ".": "The pass" + "word is [redacted: password in prose].",
        }
        for text, expected in cases.items():
            with self.subTest(expected=expected):
                self.assertEqual(self.redacted(text), expected)
        for text in ("pass" + "word: string;", "the password is stored in the vault"):
            self.assertEqual(self.redacted(text), text)

    def test_a_pem_block_cut_short_is_redacted_to_the_end(self):
        self.assertEqual(self.redacted("x " + FAKE_KEY_BLOCK.split("\n-----END")[0]), "x [redacted: private key block]")

    def test_ordinary_text_stays(self):
        for text in ("password: $DB_PASS", "the tests pass", "max_tokens=4096", "cd /home/" + "runner/work",
                     "mysql -u app db", "ssh -p 2222 host-a", "https://example.org/a:b"):
            self.assertEqual(self.redacted(text), text, text)

    def test_private_words_and_counts(self):
        redactor = piece.Redactor(["Host-A", "client name"])
        self.assertEqual(redactor("on HOST-A for the Client Name"),
                         "on [redacted: private word] for the [redacted: private word]")
        self.assertEqual(redactor.counts, {"private word": 2})


class Condense(Transcripts):
    def session(self):
        return self.write("session.jsonl", [
            user("Move the site. DB password: " + FAKE_PASSWORD),
            user("<local-command-caveat>x</local-command-caveat>", isMeta=True),
            user("Summary of the earlier part", isCompactSummary=True),
            assistant([{"type": "thinking", "thinking": "private reasoning"},
                       {"type": "text", "text": "Checking the server."},
                       tool_use("t1", "Bash", command="mysql -u root -p" + FAKE_PASSWORD + " -e 'SELECT 1'",
                                description="Check the database"),
                       tool_use("t2", "Read", file_path="/srv/app/config.php")]),
            tool_result("t1", "ERROR 1045 (28000): Access denied", is_error=True),
            tool_result("t2", [{"type": "text", "text": "<?php $x = 1;"}]),
            {"type": "system", "content": "compacted", "timestamp": "2026-12-01T09:00:07.000Z"},
            "{not json",
            "[1, 2]",
        ])

    def test_records(self):
        code, out, err = self.run_piece([self.session(), "--condense"])
        self.assertEqual(code, 0)
        self.assertEqual(records(out), [
            {"ts": "2026-12-01T09:00:00.000Z", "who": "user", "kind": "user",
             "text": "Move the site. DB password: [redacted: password assignment]"},
            {"ts": "2026-12-01T09:00:05.000Z", "who": "claude", "kind": "assistant", "text": "Checking the server."},
            {"ts": "2026-12-01T09:00:05.000Z", "who": "claude", "kind": "tool", "text": "Bash: Check the database"},
            {"ts": "2026-12-01T09:00:05.000Z", "who": "claude", "kind": "tool", "text": "Read"},
            {"ts": "2026-12-01T09:00:06.000Z", "who": "claude", "kind": "error", "text": "ERROR 1045 (28000): Access denied"},
        ])
        self.assertNotIn("mysql", out)          # the command is dropped
        self.assertNotIn("config.php", out)     # so are other tools' inputs
        self.assertNotIn("private reasoning", out)
        self.assertIn("2 malformed skipped", err)
        self.assertIn("1 redaction(s): password assignment 1", err)

    def test_commands_are_kept_redacted_only_when_asked(self):
        _, out, _ = self.run_piece([self.session(), "--condense", "--commands"])
        self.assertIn("Bash: Check the database $ mysql -u root -p[redacted: mysql password] -e 'SELECT 1'",
                      [r["text"] for r in records(out)])
        bang = self.write("bang.jsonl", [user("<bash-input>sshpass -p " + FAKE_PASSWORD + " ssh host-a</bash-input>")])
        _, out, _ = self.run_piece([bang, "--condense"])
        self.assertEqual(records(out)[0]["text"], "<bash-input>[command dropped]</bash-input>")
        _, out, _ = self.run_piece([bang, "--condense", "--commands"])
        self.assertIn("sshpass -p [redacted: sshpass password]", records(out)[0]["text"])

    def test_text_layout(self):
        sub = assistant([{"type": "text", "text": "line one\nline two \x1b[2J"}], isSidechain=True, agentId="a1")
        path = self.write("s.jsonl", [user("hello"), assistant([{"type": "text", "text": "hi"},
                                                                tool_use("t1", "Bash", command="ls", description="List")]),
                                      tool_result("t1", "boom", is_error=True), sub])
        _, out, _ = self.run_piece([path, "--condense", "--format", "text"])
        self.assertEqual(out, "[2026-12-01 09:00:00] USER: hello\nCLAUDE: hi\n  > Bash: List\nTOOL-ERROR: boom\n"
                              "SUBAGENT: line one\n  line two \\x1b[2J\n")

    def test_redaction_comes_before_the_cut(self):
        # Cut first, and a secret split at the limit would no longer match its shape: half of it would leak.
        text = "x" * 30 + " token " + FAKE_GITHUB_TOKEN
        path = self.write("s.jsonl", [user(text)])
        _, out, _ = self.run_piece([path, "--condense", "--max-chars", "50"])
        self.assertNotIn(FAKE_GITHUB_TOKEN[:8], out)
        self.assertTrue(records(out)[0]["text"].startswith("x" * 30 + " token [redacted"))
        _, out, _ = self.run_piece([path, "--condense", "--max-chars", "0"])
        self.assertTrue(records(out)[0]["text"].endswith("[redacted: GitHub token]"))

    def test_words_file(self):
        words = self.write("words.txt", ["# private", "", "host-a"])
        path = self.write("s.jsonl", [user("deploy to host-a now")])
        _, out, _ = self.run_piece([path, "--condense", "--words", words])
        self.assertEqual(records(out)[0]["text"], "deploy to [redacted: private word] now")


class Handbacks(Transcripts):
    def test_handback_tool_and_last_sidechain_text(self):
        path = self.write("s.jsonl", [
            user("Do two things"),
            assistant([{"type": "text", "text": "working"}], isSidechain=True, agentId="a1"),
            assistant([tool_use("h1", "SubagentHandback", message="Report A. password: " + FAKE_PASSWORD)],
                      isSidechain=True, agentId="a1", ts="2026-12-01T10:00:00.000Z"),
            assistant([{"type": "text", "text": "partial"}], isSidechain=True, agentId="b2"),
            assistant([{"type": "text", "text": "Report B: all done."}], isSidechain=True, agentId="b2",
                      ts="2026-12-01T11:00:00.000Z"),
            assistant([{"type": "text", "text": "main agent text is not a handback"}]),
        ])
        code, out, _ = self.run_piece([path, "--handbacks"])
        self.assertEqual(code, 0)
        self.assertEqual(records(out), [
            {"ts": "2026-12-01T10:00:00.000Z", "agent": "a1", "source": "handback-tool",
             "text": "Report A. password: [redacted: password assignment]"},
            {"ts": "2026-12-01T11:00:00.000Z", "agent": "b2", "source": "last-sidechain-text",
             "text": "Report B: all done."}])
        _, out, _ = self.run_piece([path, "--handbacks", "--format", "text"])
        self.assertTrue(out.startswith("== a1 (handback-tool) [2026-12-01 10:00:00]\nReport A."))

    def test_several_files_and_no_cut_by_default(self):
        long_report = "word " * 1000
        main = self.write("main.jsonl", [user("go")])
        sub = self.write("agent-x.jsonl", [assistant([{"type": "text", "text": long_report}], isSidechain=True,
                                                     agentId="x")])
        _, out, err = self.run_piece([main, sub, "--handbacks"])
        self.assertEqual(records(out)[0]["text"], long_report)
        self.assertIn("2 file(s)", err)


class Errors(Transcripts):
    def test_errors_name_their_tool(self):
        path = self.write("s.jsonl", [
            assistant([tool_use("t1", "Bash", command="false", description="Fail"), tool_use("t2", "Read", file_path="x")]),
            tool_result("t1", [{"type": "text", "text": "Exit code 1 with " + FAKE_GITHUB_TOKEN}], is_error=True),
            tool_result("t2", "fine"),
        ])
        _, out, _ = self.run_piece([path, "--errors"])
        self.assertEqual(records(out), [{"ts": "2026-12-01T09:00:06.000Z", "who": "claude", "tool": "Bash",
                                         "text": "Exit code 1 with [redacted: GitHub token]"}])
        _, out, _ = self.run_piece([path, "--errors", "--format", "text"])
        self.assertEqual(out, "[2026-12-01 09:00:06] TOOL-ERROR (Bash): Exit code 1 with [redacted: GitHub token]\n")


class MiniAgent(Transcripts):
    def test_a_mini_agent_transcript(self):
        transcript = load_agent_transcript()
        path = os.path.join(self.folder, "run.jsonl")
        log = transcript.Transcript(path)
        log.write(0, {"role": "system", "content": "You are a helper."})
        log.write(0, {"role": "user", "content": "Find the config"})
        log.write(1, {"role": "assistant", "content": "Looking.", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "run", "arguments": json.dumps(
                {"command": ["mysql", "-p" + FAKE_PASSWORD]})}}]})
        log.write(1, {"role": "tool", "tool_call_id": "c1", "content": "error: run is off"}, tool="run",
                  arguments={"command": ["mysql"]}, result_bytes=17)
        log.write(2, {"role": "assistant", "content": "It is in /etc/app.conf."})
        code, out, _ = self.run_piece([path, "--condense"])
        self.assertEqual(code, 0)
        self.assertEqual([(r["ts"], r["who"], r["kind"], r["text"]) for r in records(out)], [
            ("step 0", "user", "user", "Find the config"), ("step 1", "agent", "assistant", "Looking."),
            ("step 1", "agent", "tool", "run"), ("step 1", "agent", "error", "error: run is off"),
            ("step 2", "agent", "assistant", "It is in /etc/app.conf.")])
        _, out, _ = self.run_piece([path, "--condense", "--commands"])
        self.assertEqual(records(out)[2]["text"], "run $ mysql -p[redacted: mysql password]")
        _, out, _ = self.run_piece([path, "--handbacks"])
        self.assertEqual(records(out), [{"ts": "step 2", "agent": "mini-agent", "source": "last-agent-text",
                                         "text": "It is in /etc/app.conf."}])
        _, out, _ = self.run_piece([path, "--errors"])
        self.assertEqual(records(out)[0]["tool"], "run")


class BadInput(Transcripts):
    def test_bad_input_exits_four(self):
        junk = self.write("junk.txt", ["not json", "still not"])
        self.assertEqual(run_main(piece, [junk, "--condense"])[0], 4)
        self.assertEqual(run_main(piece, [os.path.join(self.folder, "missing.jsonl"), "--condense"])[0], 4)
        ok = self.write("ok.jsonl", [user("hi")])
        code, _, err = run_main(piece, [ok, "--condense", "--words", os.path.join(self.folder, "no-words.txt")])
        self.assertEqual(code, 4)
        self.assertIn("private words file", err)

    def test_one_mode_is_required(self):
        ok = self.write("ok.jsonl", [user("hi")])
        self.assertEqual(run_main(piece, [ok])[0], 2)
        self.assertEqual(run_main(piece, [ok, "--condense", "--errors"])[0], 2)

    def test_an_empty_file_is_fine(self):
        empty = self.write("empty.jsonl", [])
        self.assertEqual(run_main(piece, [empty, "--condense"])[:2], (0, ""))

    def test_help_works(self):
        code, out, _ = run_main(piece, ["--help"])
        self.assertEqual(code, 0)
        self.assertIn("can't be turned off", out)


if __name__ == "__main__":
    unittest.main()
