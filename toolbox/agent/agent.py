#!/usr/bin/env python3
"""mini-agent: a small agent that runs any model behind an OpenAI-compatible chat API, with tools
that cannot leave one folder. It can take on any role of the rulebook.

It sends your task to the model with its tools, runs the tool calls inside --workspace, sends the
results back, and repeats until the model answers without a tool call or a cap is hit. The answer
goes to standard output; one summary line (steps, tool calls, tokens and cost) to standard error.
It is NOT a sandbox: for untrusted work, run it in a container or a VM. The whole story, with when
to use it and when not: toolbox/agent/README.md.

Usage
  agent.py --model meta/muse-ember-1.1:free --key-file ~/.config/openrouter.key
           --workspace ./public-docs --task "List the files and sum up the README"
  agent.py --model MODEL --key-env API_KEY --workspace ./src --role code-reviewer --slots slots.json
  agent.py --model MODEL --key-file FILE --workspace ./src --task-file task.txt
           --allow-write --allow-cmd git --allow-cmd pytest --transcript run.jsonl --verbose
  agent.py --list-roles
  agent.py --map sessions.jsonl --split-at '^{"type"' --task-file mine.txt --no-tools
           --out ./answers --reduce-task merge.txt --model MODEL --key-file FILE --workspace ./empty
  agent.py --map sessions.jsonl --plan

Tools: list_dir, read_file, search always; write_file and edit_file with --allow-write; run with
--allow-cmd NAME (no shell); fetch_url with --allow-fetch; none at all with --no-tools. A role
never turns a tool on.

Map mode (--map FILE, mapreduce.py): the same task on each chunk of a file too big for one run,
each chunk's answer and record kept in --out, resumable; then optionally --reduce-task over all
the answers. --plan prints the chunks and makes no request.

Redaction (redact.py), always on: what looks like a secret in the task, the brief, every tool
result and every chunk becomes "[redacted: KIND]" before the model sees it; the summary counts
the kinds. The secret paths (.env, *.pem, *.key, id_rsa*, .ssh/, ... and --secret-path) are never
shown. Report check (report.py): a role's report parts, or --report-fields, get one nudge when
missing; the summary says "report: 3/4 fields".

Reads: the workspace (through the tools), --task-file, --system-file, --slots, the role's files,
--map, --reduce-task, --redact-words, the key.
Changes: files in the workspace only with --allow-write, and only files the model read first; the
--transcript file (inside the workspace, hidden from the model's file tools); --out (map mode)
and --ledger, written by the runner and hidden from the tools.
Calls: POST <base-url>/chat/completions; with --allow-fetch, the pages the model asks for; the
programs named with --allow-cmd. The key goes only into the API request's Authorization header.
Exit codes: 0 answered (or --list-roles, --plan), 1 a cap was hit (in map mode: a chunk did not
answer), 2 bad command line, no key or an unfilled slot, 3 the API failed.
"""
import argparse
import datetime
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # its parts, from any folder, under -I

import chunks  # noqa: E402
import loop  # noqa: E402
import mapreduce  # noqa: E402
import prompt  # noqa: E402
import redact  # noqa: E402
import report  # noqa: E402
import roles  # noqa: E402
from provider import ApiFailed  # noqa: E402
from safety import Refused, Usage  # noqa: E402
from tools import Toolset  # noqa: E402
from transcript import Totals, Transcript, append_ledger  # noqa: E402

USAGE, API_FAILED = 2, 3
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
RULEBOOK = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add = parser.add_argument
    add("--model", help="the model's id at the API, e.g. meta/muse-ember-1.1:free")
    add("--base-url", default=DEFAULT_BASE_URL, help=f"the API's base URL (default {DEFAULT_BASE_URL})")
    key = parser.add_mutually_exclusive_group()
    key.add_argument("--key-file", metavar="PATH", help="a file holding the API key (outside --workspace)")
    key.add_argument("--key-env", metavar="NAME", help="an environment variable holding the API key")
    task = parser.add_mutually_exclusive_group()
    task.add_argument("--task", metavar="TEXT", help="the task, as text (optional with --role)")
    task.add_argument("--task-file", metavar="PATH", help="a file holding the task")
    add("--workspace", metavar="DIR", help="the only folder the tools may touch")
    add("--role", metavar="NAME", help="take on the rulebook's role NAME (agents/roles/NAME.md)")
    add("--rulebook", metavar="DIR", default=RULEBOOK, help="the rulebook's folder (default: this repository)")
    add("--slot", metavar="NAME=VALUE", action="append", default=[], help="fill the role's {NAME} slot")
    add("--slots", metavar="FILE", help="a JSON object of slot names and values")
    add("--list-roles", action="store_true", help="print every role and its purpose, then stop")
    add("--system-file", metavar="PATH", help="your own brief, added below the built-in one")
    add("--allow-write", action="store_true", help="offer write_file and edit_file")
    add("--allow-cmd", metavar="NAME", action="append", default=[], help="a program `run` may start (repeat for more)")
    add("--allow-fetch", action="store_true", help="offer fetch_url: GET public web pages")
    add("--allow-host", metavar="HOST", action="append", default=[], help="a private host fetch_url may still reach")
    add("--no-tools", action="store_true", help="offer no tool at all: the model answers from the text it is given")
    add("--cmd-seconds", type=int, default=60, help="the longest a program may run (default 60)")
    add("--max-steps", type=int, default=30, help="the most answers to ask for (default 30; per chunk with --map)")
    add("--max-seconds", type=float, default=1800,
        help="the longest the whole run may take (default 1800; per chunk with --map)")
    add("--transcript", metavar="FILE", help="write every message as JSON Lines to FILE, in --workspace")
    add("--ledger", metavar="FILE", help="append one JSON row for this run to FILE (hidden from the tools)")
    add("--verbose", action="store_true", help="one line per tool call on standard error")
    add("--reasoning", action="store_true",
        help="ask the model to send its thinking (OpenRouter's `reasoning`); kept in --transcript only")
    secrets = parser.add_argument_group("redaction (always on; see redact.py)")
    secrets.add_argument("--redact-words", metavar="FILE",
                         help="also redact these words and phrases (one a line; # lines and blank lines skipped)")
    secrets.add_argument("--secret-path", metavar="GLOB", action="append", default=[],
                         help="a file the tools never show, besides the defaults (.env, .env.*, .ssh/, .aws/, "
                              ".netrc, .git-credentials, .config/gh/hosts.yml, *.pem, *.key, id_rsa*, id_ed25519*, "
                              "id_ecdsa*, id_dsa*; not .env.example or .env.sample); repeat for more")
    checks = parser.add_argument_group("report check (see report.py)")
    checks.add_argument("--report-fields", metavar="A,B",
                        help="the labelled parts the final answer must hold (a role's come from its row)")
    checks.add_argument("--answer-jsonl", metavar="KEYS",
                        help="every line of the answer must be a JSON object with these keys (comma separated)")
    mapping = parser.add_argument_group("map mode (see mapreduce.py)")
    mapping.add_argument("--map", metavar="FILE", help="run the task on each chunk of FILE, inline")
    mapping.add_argument("--out", metavar="DIR", help="where each chunk's answer and record are kept (needed with --map)")
    mapping.add_argument("--chunk-bytes", type=int, default=60_000, help="the most bytes in one chunk (default 60000)")
    mapping.add_argument("--split-at", metavar="REGEX", help="cut only before a line that matches REGEX at its start")
    mapping.add_argument("--overlap-lines", type=int, default=0, metavar="N",
                         help="start each chunk with the last N lines before it (default 0)")
    mapping.add_argument("--jobs", type=int, default=1, metavar="N", help="run N chunks at once (default 1)")
    mapping.add_argument("--max-cost", type=float, metavar="AMOUNT",
                         help="start no new chunk once the cost so far passes AMOUNT (as the API reports cost)")
    mapping.add_argument("--redo", action="store_true", help="run every chunk again, even one answered before")
    mapping.add_argument("--plan", action="store_true", help="print the chunks with bytes and estimated tokens; no request")
    mapping.add_argument("--reduce-task", metavar="FILE", help="then one answer over all the chunk answers, by this task")
    args = parser.parse_args(argv)
    if args.list_roles:
        return args
    check_options(args)
    if args.plan:
        return args
    needed = {"--model": args.model, "--workspace": args.workspace, "--key-file or --key-env": args.key_file or args.key_env,
              "--task, --task-file or --role": args.task or args.task_file or args.role}
    if args.map:
        needed["--out (with --map)"] = args.out
    missing = [option for option, value in needed.items() if not value]
    if missing:
        raise Usage("missing: " + "; ".join(missing) + " (see --help)")
    if args.max_steps < 1 or args.cmd_seconds < 1 or args.max_seconds <= 0:
        raise Usage("--max-steps, --cmd-seconds and --max-seconds must be positive")
    return args


def check_options(args):
    """The checks of the map, redaction and report options, which need no file but --map."""
    map_only = [name for name, value in (("--out", args.out), ("--split-at", args.split_at),
                                         ("--reduce-task", args.reduce_task), ("--plan", args.plan),
                                         ("--redo", args.redo), ("--max-cost", args.max_cost is not None))
                if value]
    if map_only and not args.map:
        raise Usage(", ".join(map_only) + ": only with --map FILE")
    if args.chunk_bytes < 1_000 or args.overlap_lines < 0 or args.jobs < 1:
        raise Usage("--chunk-bytes must be 1000 or more, --overlap-lines 0 or more, --jobs 1 or more")
    if args.max_cost is not None and args.max_cost <= 0:
        raise Usage("--max-cost must be positive")
    if args.map and args.transcript:
        raise Usage("--transcript: with --map, each chunk's transcript is kept in --out")
    if args.jobs > 1 and args.allow_write:
        raise Usage("--allow-write with --jobs above 1 would let chunks change the same files at once")
    if any(not glob.strip() or ".." in glob.replace("\\", "/").split("/") for glob in args.secret_path):
        raise Usage("--secret-path: a glob, relative to the workspace, without '..'")
    args.split_at = chunks.compile_split_at(args.split_at) if args.split_at else None
    args.report_fields = report.parse_list(args.report_fields) if args.report_fields is not None else None
    args.answer_jsonl = report.parse_list(args.answer_jsonl) if args.answer_jsonl else []
    if args.report_fields == []:
        raise Usage("--report-fields: give the labels, separated by commas")


def check_api(args, folder):
    """The base URL and the key's place, checked without reading the key (swarm.py uses it too)."""
    url = urllib.parse.urlsplit(args.base_url)
    if url.scheme not in ("https", "http") or not url.hostname:
        raise Usage("--base-url must be an http or https URL")
    if url.scheme == "http" and url.hostname not in LOOPBACK:
        raise Usage("--base-url over plain http is allowed only to this computer (127.0.0.1): the key would travel unencrypted")
    if args.key_file:
        if not os.path.isfile(args.key_file):
            raise Usage("--key-file is not a file")
        if folder.inside(os.path.realpath(args.key_file)):
            raise Usage("--key-file is inside --workspace, where the model could read it")
    elif args.key_env not in os.environ:
        raise Usage(f"the environment variable {args.key_env} is not set")


def check_setup(args):
    """Every check that needs no network and no key value; returns the run's tools."""
    if not os.path.isdir(args.workspace):
        raise Usage(f"--workspace {args.workspace} is not a folder")
    args.hidden = []  # the runner's own files inside the workspace, hidden from every toolset of the run
    try:
        words = redact.load_words(args.redact_words) if args.redact_words else []
    except OSError as error:  # a list that can't be read must stop the run: "covered" would be a lie
        raise Usage(f"--redact-words {args.redact_words} could not be read ({error.strerror})")
    toolset = make_toolset(args, redact.Redactor(words))
    check_api(args, toolset.folder)
    if args.transcript:
        try:
            args.transcript = toolset.folder.resolve(args.transcript)
        except Refused as refusal:
            raise Usage(f"--transcript: {refusal}")
    for option in ("out", "ledger"):  # written by the runner, anywhere; hidden when inside the workspace
        if getattr(args, option):
            setattr(args, option, os.path.realpath(getattr(args, option)))
            if toolset.folder.inside(getattr(args, option)):
                args.hidden.append(getattr(args, option))
    if args.out and (args.out == toolset.folder.root or (args.map and os.path.realpath(args.map) == args.out)):
        raise Usage("--out must be a folder of its own: not the workspace itself, not the --map file")
    args.hidden += [args.transcript] if args.transcript else []
    for path in args.hidden:
        toolset.folder.hide(path)  # the model's tools act as if the records did not exist
    return toolset


def make_toolset(args, redactor):
    """The run's tools as the flags allow them, with its records hidden (one per map chunk)."""
    toolset = Toolset(args.workspace, args.allow_write, args.allow_cmd, args.cmd_seconds, args.key_env,
                      args.allow_fetch, args.allow_host, secret_paths=args.secret_path, redactor=redactor,
                      no_tools=args.no_tools)
    for path in args.hidden:
        toolset.folder.hide(path)
    return toolset


def briefs(args, redactor):
    """(system prompt, task, report fields): the role's brief, your own and the task, each redacted.
    The fields are read before redaction, from the role's brief, or from --report-fields."""
    brief = roles.role_brief(args.rulebook, args.role, args.slots, args.slot) if args.role else None
    own = roles.read_text(args.system_file, "--system-file") if args.system_file else None
    task = args.task if args.task is not None else (
        roles.read_text(args.task_file, "--task-file") if args.task_file else prompt.DEFAULT_TASK)
    fields = args.report_fields if args.report_fields is not None else report.fields_of(brief)
    system = prompt.build(redactor.clean(brief), redactor.clean(own), args.allow_write)
    return system, redactor.clean(task), fields


def ledger_row(args, task, code, reason, totals, started, **extra):
    """--ledger: the run in one JSON row. The ask is the task's redacted first line, cut short."""
    return {"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "mode": "map" if args.map else "task", "model": args.model, "role": args.role,
            "ask": (task.strip().splitlines() or [""])[0][:120], "exit": code, "reason": reason,
            "seconds": round(datetime.datetime.now().timestamp() - started, 1), **totals.row(), **extra}


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):  # a model's answer may hold any character
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    totals, started = Totals(), datetime.datetime.now().timestamp()
    try:
        args = parse_args(argv)
        if args.list_roles:
            roles.list_roles(args.rulebook)
            return loop.ANSWERED
        if args.plan:
            try:
                words = redact.load_words(args.redact_words) if args.redact_words else []
            except OSError as error:
                raise Usage(f"--redact-words {args.redact_words} could not be read ({error.strerror})")
            return mapreduce.plan(args, redact.Redactor(words))
        toolset = check_setup(args)
        totals.redactions = toolset.redactor.counts  # the task's and brief's, and every tool result's
        system, task, fields = briefs(args, toolset.redactor)
        check = report.AnswerCheck(fields, args.answer_jsonl)
        args.answer_check = check
        if args.map:
            args.reduce_task_text = roles.read_text(args.reduce_task, "--reduce-task") if args.reduce_task else None
            code, reason, extra = mapreduce.run(args, system, task, lambda redactor: make_toolset(args, redactor),
                                                toolset.redactor, totals, fields, check)
            if args.ledger:
                append_ledger(args.ledger, ledger_row(args, task, code, reason, totals, started, **extra))
            return code
        messages = [{"role": "system", "content": system}, {"role": "user", "content": task}]
        transcript = Transcript(args.transcript)
        for message in messages:
            transcript.write(0, message)
        code, reason, text = loop.run_loop(args, toolset, messages, transcript, totals)
    except Usage as problem:
        print(f"mini-agent: {problem}", file=sys.stderr)
        return USAGE
    except ApiFailed as problem:
        print(totals.summary(f"the API failed: {problem}"), file=sys.stderr)
        if getattr(args, "ledger", None):
            append_ledger(args.ledger, ledger_row(args, task, API_FAILED, "the API failed", totals, started))
        return API_FAILED
    if text is not None:
        print(text)
    print(totals.summary(reason), file=sys.stderr)
    if args.ledger:
        append_ledger(args.ledger, ledger_row(args, task, code, reason, totals, started))
    return code


if __name__ == "__main__":
    sys.exit(main())
