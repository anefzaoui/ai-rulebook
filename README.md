<p align="center"><img src="assets/cover.jpg" width="100%" alt="A clay workshop: two people plan at a desk while small robots build, one reads an open rulebook through a magnifying glass, and another places the last letter of the clay title AI Rulebook"></p>

# AI Rulebook

**Rules and prompts for working with AI coding assistants, written after things went wrong.**

Most of what I know about prompting AI assistants I learned from their mistakes: a patch script that corrupted a file, a "fix" that wiped an hour of uncommitted work, a "Verified" line for a test that never ran, a keystroke sent to the wrong window. Every time, I wrote a rule. This repo is where those rules live.

It has two halves, one for each way I work:

| | For | What's in it |
|---|---|---|
| **[Rules](rules/README.md)** | You and one assistant, in one session | Standing [Work Rules](rules/work-rules.md) that make it inspect, ask, plan and get approval before it writes code, plus short [session controls](rules/session-controls.md): run on its own, report progress, audit its own claims. |
| **[Agents](agents/README.md)** | A coordinating session that hands work to many subagents | One tested prompt per kind of subagent (24 so far: builder, bug fixer, reviewer, verifier, researcher, designer, VM tester and more), learned from about 1,070 real runs and their mistakes. |

Nothing here depends on a language, a framework or one tool. I use them with Claude Code, Cursor and Copilot, and they should work with any assistant that reads a rules file or takes a system prompt.

## Start here

- **Working with one assistant?** Paste the [Work Rules](rules/work-rules.md) into your rules file (`CLAUDE.md`, `.cursorrules`, `.github/copilot-instructions.md`, or the system prompt), then keep the [session controls](rules/session-controls.md) at hand. Details in [Rules](rules/README.md).
- **Running subagents?** Pick a row from the [agents table](agents/README.md#the-rows), fill its slots, add your project's own rules below it, and start the agent. Details in [Agents](agents/README.md).

## What the two halves agree on

- **Inspect before acting, and restate the task first.** It's the cheapest way to catch a misunderstanding.
- **Done means evidence.** Run the real thing; don't trust the summary. "Not verified" is an allowed answer, a hidden one isn't.
- **Fix the root cause**, and check the whole system, not only the part you touched.
- **Keep a way back** before anything destructive, and touch only what's yours.
- **Use the cheapest thing that works.** A regex beats a large model for mechanical work.
- **Every miss becomes a rule**, written in general words, the same day.

## Contributing

If a rule saved you from something, or caused something, open an issue. I care more about cases where a rule breaks than about new rules. A new rule belongs here when it's general and it came from a real run: say what happened, what rule fixed it, and where it applies.

## Licence

[CC BY 4.0](LICENSE): use it, adapt it, ship it in your own tools; credit "AI Rulebook by Ahmed Nefzaoui" with a link to this repo.

Until December 2026 the prompts in [rules/](rules/README.md) were offered under MIT; copies taken before then keep that licence.
