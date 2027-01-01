"""mapreduce: one task over a file too big for one run, chunk by chunk (agent.py --map FILE); then,
optionally, one answer over all the chunks' answers (--reduce-task FILE).

Why: one run cannot read a big file whole. read_file gives about 50 KB a call, and past about
200,000 characters of history the older tool output is cleared. About 700 KB of session
transcripts once had to be cut by hand into slices for five separate agents. This runner makes the
cut, runs the same task on each piece, and keeps what each run answered.

How a run goes:
1. chunks.split cuts the file (--chunk-bytes, --split-at, --overlap-lines). --plan prints the
   chunks with their bytes and estimated tokens, and makes no request. An empty file, with no
   chunk at all, is refused (exit 2) before any request.
2. Each chunk is one ordinary run of the loop: the task, then the chunk inline in the user message,
   redacted and fenced as data like a tool result. With --no-tools no tool is offered, so a chunk
   takes one model step. --max-steps and --max-seconds hold for each chunk.
3. The runner, not the model, keeps each chunk's result in --out (so the model needs no write
   permission): chunk-0003.md (the answer), chunk-0003.json (the chunk's lines, sha256, model,
   steps, tokens in and out, cost if the API reports it, seconds, exit and reason, redaction counts,
   the report check) and chunk-0003.jsonl (its transcript). --out is hidden from the model's tools.
4. Resume: a chunk whose JSON has the same sha256 (chunk text), the same task and brief, and exit 0
   is skipped. --redo runs every chunk again.
5. --jobs N runs N chunks at once. No new chunk starts once the cost so far passes --max-cost, or
   after the first API failure (the same cause would fail every chunk).
6. --reduce-task FILE, once every chunk has answered: one more run over all the chunk answers, each
   labelled with its chunk id. When they don't fit in --chunk-bytes, they are reduced in groups
   (reduce-1-01.md...), then the groups' answers, until one answer is left: reduce.md. The answer
   must cite chunk ids; one nudge when it cites none or invents one.
7. --ledger FILE gets one JSON row for the run.

Exit codes as for one run: 0 every chunk (and the reduce) answered; 1 a chunk hit a cap, a chunk
was not started (--max-cost) or the reduce did not run; 2 bad command line; 3 the API failed.
"""
import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
import sys
import time

import chunks
import loop
import prompt
import report
from provider import ApiFailed
from safety import Usage, fence_data
from transcript import Totals, Transcript

API_FAILED = 3
TOKEN_BYTES = 4  # --plan's estimate: about 4 bytes a token in English text; code and JSON need more tokens
DONE_STATES = ("answered", "done before")


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def tokens(size):
    return (size + TOKEN_BYTES - 1) // TOKEN_BYTES


def pieces_of(args):
    """The --map file's chunks. Refused (Usage, before any request) when it has none: an empty file
    leaves nothing to answer, and the reduce of no answers would never end."""
    pieces = chunks.split(chunks.read_input(args.map), args.chunk_bytes, args.split_at, args.overlap_lines)
    if not pieces:
        raise Usage(f"--map {args.map} is empty: there is nothing to cut into chunks")
    return pieces


def plan(args, redactor):
    """--plan: the chunks with their lines, bytes and estimated tokens, and what would be redacted. No request."""
    pieces = pieces_of(args)
    total = 0
    for chunk in pieces:
        counter = redactor.fresh()
        counter.clean(chunk["text"])  # counted only: nothing is sent
        extra = [f"overlap {chunk['overlap']} line(s)"] if chunk["overlap"] else []
        extra += [f"cut: {chunk['cut']}"] if chunk["cut"] else []
        extra += [f"redacted {sum(counter.counts.values())}"] if counter.counts else []
        lines = f"lines {chunk['first_line']}-{chunk['last_line']}"
        print(f"{chunk['id']}  {lines:<22} {chunk['bytes']:>10,} bytes  ~{tokens(chunk['bytes']):>8,} tokens"
              + ("  " + ", ".join(extra) if extra else ""))
        total += chunk["bytes"]
    print(f"{len(pieces)} chunk(s) of {os.path.basename(args.map)}, {total:,} bytes, about {tokens(total):,} tokens "
          f"of input (about {TOKEN_BYTES} bytes a token); each request also sends the built-in rules (about "
          f"{tokens(len(prompt.SAFETY.encode('utf-8'))):,} tokens), the brief and the task. No request was made.")
    return loop.ANSWERED


class Runner:
    """Runs jobs (chunks, then reduce steps), each as one agent run, and keeps their results in --out."""

    def __init__(self, args, system, make_toolset, redactor, totals):
        self.args, self.system, self.make_toolset = args, system, make_toolset
        self.redactor, self.totals = redactor, totals
        self.spent, self.cost_unknown = 0.0, False

    def path(self, job_id, ending):
        return os.path.join(self.args.out, job_id + ending)

    def done_before(self, job):
        """The kept record of this job when it can be reused: same text, same task, exit 0, answer there."""
        if self.args.redo:
            return None
        try:
            with open(self.path(job["id"], ".json"), encoding="utf-8") as handle:
                record = json.load(handle)
        except (OSError, ValueError):
            return None
        same = (isinstance(record, dict) and record.get("sha256") == job["sha256"]
                and record.get("task_sha256") == job["task_sha256"] and record.get("exit") == 0)
        return record if same and os.path.isfile(self.path(job["id"], ".md")) else None

    def run_one(self, job):
        """One job as one run of the loop, with its own tools, redactor, totals and transcript."""
        redactor = self.redactor.fresh()  # its own counts; the same --redact-words
        toolset = self.make_toolset(redactor)
        user = job["task"] + "\n\n" + job["intro"] + "\n" + fence_data(job["label"], job["text"], redactor)
        messages = [{"role": "system", "content": self.system}, {"role": "user", "content": user}]
        transcript = Transcript(self.path(job["id"], ".jsonl"))
        for message in messages:
            transcript.write(0, message)
        totals = Totals()
        totals.redactions = redactor.counts  # the chunk's own and its tool results'
        settings = argparse.Namespace(**vars(self.args))
        settings.answer_check = job["check"]
        started = time.monotonic()
        try:
            code, reason, text = loop.run_loop(settings, toolset, messages, transcript, totals)
        except ApiFailed as problem:
            code, reason, text = API_FAILED, f"the API failed: {problem}", None
        answer = self.path(job["id"], ".md")
        if text is not None:
            with open(answer, "w", encoding="utf-8") as handle:
                handle.write(text.rstrip("\n") + "\n")
        elif os.path.exists(answer):
            os.remove(answer)  # an older answer must not pass for this run's
        record = {key: job[key] for key in job if key not in ("text", "task", "intro", "label", "check")}
        record.update(model=self.args.model, steps=totals.steps, tool_calls=totals.tool_calls,
                      tokens_in=totals.usage.get("tokens_in"), tokens_out=totals.usage.get("tokens_out"),
                      cost=totals.usage.get("cost"), seconds=round(time.monotonic() - started, 1), exit=code,
                      reason=reason, redacted=dict(redactor.counts), checks=list(totals.checks),
                      report_missing=job["check"].problems(text) if job["check"] and text else [],
                      ts=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"))
        partial = self.path(job["id"], ".json.part")
        with open(partial, "w", encoding="utf-8") as handle:
            json.dump(record, handle, indent=1, ensure_ascii=False)
        os.replace(partial, self.path(job["id"], ".json"))  # the JSON is the "done" mark: written last, whole
        return record, totals

    def run_all(self, jobs):
        """Every job, at most --jobs at once: {id: (state, record)}, and why new starts stopped (or None)."""
        results, todo, stop = {}, [], None
        for job in jobs:
            old = self.done_before(job)
            if old:
                results[job["id"]] = ("done before", old)
                print(f"mini-agent: {job['name']}: done before, kept", file=sys.stderr)
            else:
                todo.append(job)
        with concurrent.futures.ThreadPoolExecutor(max_workers=self.args.jobs) as pool:
            running = {}
            while todo or running:
                while todo and stop is None and len(running) < self.args.jobs:
                    job = todo.pop(0)
                    running[pool.submit(self.run_one, job)] = job
                if not running:
                    break
                finished, _ = concurrent.futures.wait(running, return_when=concurrent.futures.FIRST_COMPLETED)
                for future in finished:
                    job = running.pop(future)
                    record, totals = future.result()  # a Usage error (an empty key) ends the whole run
                    self.totals.add(totals)
                    state = {0: "answered", API_FAILED: "failed"}.get(record["exit"], "capped")
                    results[job["id"]] = (state, record)
                    print(totals.summary(f"{job['name']}: {record['reason']}"), file=sys.stderr)
                    stop = stop or self.stop_reason(record)
        for job in todo:
            results[job["id"]] = ("not started", None)
        return results, stop

    def stop_reason(self, record):
        """Why no new job may start after this one, or None."""
        if record["exit"] == API_FAILED:
            return "the API failed"
        if record["cost"] is None:
            if self.args.max_cost is not None and not self.cost_unknown:
                self.cost_unknown = True
                print("mini-agent: the API reports no cost; --max-cost counts only the costs it reports", file=sys.stderr)
            return None
        self.spent += record["cost"]
        if self.args.max_cost is not None and self.spent > self.args.max_cost:
            return f"the cost so far ({self.spent:g}) passed --max-cost {self.args.max_cost:g}"
        return None


def chunk_jobs(args, pieces, task, task_sha, check):
    name, jobs = os.path.basename(args.map), []
    for chunk in pieces:
        lines = f"lines {chunk['first_line']}-{chunk['last_line']}"
        intro = f"The input: {chunk['id']}, {chunk['index']} of {len(pieces)}, {lines} of {name}."
        if chunk["overlap"]:
            intro += f" Its first {chunk['overlap']} line(s) repeat the end of the chunk before, for context."
        if chunk["cut"]:
            intro += " It is cut inside a record or a line; the rest is in the next chunk."
        jobs.append({"id": chunk["id"], "name": f"{chunk['id']} ({lines})", "index": chunk["index"],
                     "first_line": chunk["first_line"], "last_line": chunk["last_line"], "overlap": chunk["overlap"],
                     "bytes": chunk["bytes"], "cut": chunk["cut"], "sha256": chunk["sha256"], "task_sha256": task_sha,
                     "text": chunk["text"], "task": task, "intro": intro, "label": "input chunk", "check": check})
    return jobs


def groups_of(items, budget):
    """Answers packed in order into groups of at most `budget` bytes; always fewer groups than items."""
    groups, current, used = [], [], 0
    for item in items:
        item_size = len(item[2].encode("utf-8")) + 100  # the label line around it
        if current and used + item_size > budget:
            groups.append(current)
            current, used = [], 0
        current.append(item)
        used += item_size
    if current:
        groups.append(current)
    if len(groups) == len(items) > 1:  # every answer alone over half the budget: pairs, so it ends
        groups = [items[n:n + 2] for n in range(0, len(items), 2)]
    return groups


def read_answer(runner, job_id):
    with open(runner.path(job_id, ".md"), encoding="utf-8") as handle:
        return handle.read()


def reduce_pass(runner, jobs, task, task_sha, fields):
    """Reduce every chunk answer to one, in groups when needed: (answer or None, state)."""
    ids = [job["id"] for job in jobs]
    items = [(job["id"], job["name"], read_answer(runner, job["id"])) for job in jobs]
    check = report.AnswerCheck(fields, (), chunk_ids=ids)
    if not items:  # run() refuses an input without chunks; without this, the loop below would never end
        return None, "not run: no chunk answers"
    level = 1
    while True:
        groups = groups_of(items, runner.args.chunk_bytes)
        final = len(groups) == 1
        steps = []
        for number, group in enumerate(groups, start=1):
            job_id = "reduce" if final else f"reduce-{level}-{number:02d}"
            text = "\n\n".join(f"=== {label} ===\n{answer.strip()}" for _, label, answer in group)
            intro = (f"Below are {len(group)} answer(s) for parts of {os.path.basename(runner.args.map)}, each under "
                     "its id. Answer the task over all of them. Cite the chunk ids (like chunk-0003) each point "
                     "comes from; an answer of a group already cites them.")
            steps.append({"id": job_id, "name": job_id, "inputs": [item[0] for item in group], "sha256": sha(text),
                          "task_sha256": task_sha, "text": text, "task": task, "intro": intro,
                          "label": "chunk answers", "check": check})
        results, stop = runner.run_all(steps)
        if any(state not in DONE_STATES for state, _ in results.values()):
            failed = any(state == "failed" for state, _ in results.values())
            return None, "failed" if failed else "capped"
        if final:
            return read_answer(runner, "reduce"), "answered"
        items = [(step["id"], f"{step['id']} (from {step['inputs'][0]} to {step['inputs'][-1]})",
                  read_answer(runner, step["id"])) for step in steps]
        level += 1


def run(args, system, task, make_toolset, redactor, totals, fields, check):
    """--map: chunks, then the reduce. Prints the reduce's answer (or the chunk answer files), returns the exit code."""
    pieces = pieces_of(args)
    os.makedirs(args.out, exist_ok=True)
    runner = Runner(args, system, make_toolset, redactor, totals)
    jobs = chunk_jobs(args, pieces, task, sha(system + "\n" + task), check)
    results, stop = runner.run_all(jobs)
    counts = {}
    for state, _ in results.values():
        counts[state] = counts.get(state, 0) + 1
    states = [f"{counts[state]} {state}" for state in ("answered", "done before", "capped", "failed", "not started")
              if counts.get(state)]
    verdict = f"map: {len(jobs)} chunk(s): " + ", ".join(states) + (f" ({stop})" if stop else "")
    all_done = all(state in DONE_STATES for state, _ in results.values())
    answer, reduce_state = None, None
    if args.reduce_task:
        if all_done:
            reduce_text = redactor.clean(args.reduce_task_text)
            answer, reduce_state = reduce_pass(runner, jobs, reduce_text, sha(system + "\n" + reduce_text), fields)
        else:
            reduce_state = "not run: not every chunk answered"
        verdict += f"; reduce: {reduce_state}"
    if answer is not None:
        print(answer.rstrip("\n"))
    elif not args.reduce_task:  # the answers' files, one per line, in chunk order
        for job in jobs:
            if results[job["id"]][0] in DONE_STATES:
                print(runner.path(job["id"], ".md"))
    failed = any(state == "failed" for state, _ in results.values()) or reduce_state == "failed"
    code = API_FAILED if failed else (loop.ANSWERED if all_done and reduce_state in (None, "answered") else loop.CAP_HIT)
    print(totals.summary(verdict), file=sys.stderr)
    return code, verdict, {"chunks": len(jobs), **{state.replace(" ", "_"): number for state, number in counts.items()},
                           "reduce": reduce_state, "stopped": stop}
