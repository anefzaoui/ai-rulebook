"""transcript: what a run keeps about itself. The JSON Lines log, the token and cost totals (with
the redaction counts and the report check), the --ledger row, and the clearing of old tool output
once the history grows large.

Nothing here ever sees the API key: the log holds the messages, and for each tool call the tool,
its arguments (a program's argument list included) and the size of its result.
"""
import json
import os

import redact

HISTORY_CHARS, KEEP_RESULTS = 200_000, 6  # past this size, all but the last 6 tool outputs are cleared


class Transcript:
    """One JSON line per message, in a file inside the workspace (or nowhere)."""

    def __init__(self, path):
        self.path = path
        if path:
            open(path, "w", encoding="utf-8").close()

    def write(self, step, message, **extra):
        if self.path:
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"step": step, **message, **extra}, ensure_ascii=False) + "\n")


class Totals:
    """Steps, tool calls, and tokens and cost when the API reports them; what was redacted, by
    kind (the counts only); the report check's result and its nudges."""

    def __init__(self):
        self.steps, self.tool_calls, self.usage = 0, 0, {}
        self.redactions, self.checks, self.report_nudges = {}, [], 0

    def add(self, other):
        """Add another run's totals (a map chunk's) to these."""
        self.steps += other.steps
        self.tool_calls += other.tool_calls
        for name, value in other.usage.items():
            self.usage[name] = self.usage.get(name, 0) + value
        for kind, number in other.redactions.items():
            self.redactions[kind] = self.redactions.get(kind, 0) + number
        self.report_nudges += other.report_nudges

    def add_usage(self, usage):
        if not isinstance(usage, dict):
            return
        for ours, theirs in (("tokens_in", "prompt_tokens"), ("tokens_out", "completion_tokens"), ("cost", "cost")):
            if isinstance(usage.get(theirs), (int, float)):
                self.usage[ours] = self.usage.get(ours, 0) + usage[theirs]

    def summary(self, verdict):
        """The one line printed on standard error at the end."""
        parts = [f"{self.steps} step(s)", f"{self.tool_calls} tool call(s)"]
        if "tokens_in" in self.usage or "tokens_out" in self.usage:
            parts.append(f"{self.usage.get('tokens_in', 0)} tokens in, {self.usage.get('tokens_out', 0)} out")
        if "cost" in self.usage:
            parts.append(f"cost {self.usage['cost']:g}")
        parts += self.checks  # "report: 3/4 fields", "JSON lines: 9/10"
        if self.report_nudges:
            parts.append(f"{self.report_nudges} report nudge(s)")
        if self.redactions:  # counts by kind, never a value
            parts.append("redacted " + redact.summary(self.redactions))
        return f"mini-agent: {verdict}; " + ", ".join(parts)

    def row(self):
        """These totals as ledger fields."""
        return {"steps": self.steps, "tool_calls": self.tool_calls, "tokens_in": self.usage.get("tokens_in"),
                "tokens_out": self.usage.get("tokens_out"), "cost": self.usage.get("cost"),
                "redacted": dict(self.redactions), "checks": list(self.checks), "report_nudges": self.report_nudges}


def append_ledger(path, row):
    """--ledger: one JSON line per run, appended; the folder is made if needed. The row holds no
    task text beyond its redacted first line, and never a key."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def clear_old_results(messages):
    """Once the history is large, every tool output but the last few becomes a short note.

    The model keeps seeing that each call happened; only old outputs go. The transcript keeps them.
    """
    if sum(len(str(message.get("content") or "")) for message in messages) > HISTORY_CHARS:
        for message in [m for m in messages if m["role"] == "tool"][:-KEEP_RESULTS]:
            message["content"] = "[old tool output cleared]"
