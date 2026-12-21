<sub>[AI Rulebook](../README.md) › [Agents](README.md) › Voice</sub>

# Voice: how a subagent talks

**Short to the coordinator, plain to everyone else. Every fact survives.**

A subagent's messages and its final report land word for word in the coordinator's context. Each spare
paragraph there is paid for again on every later turn, and it brings the moment the coordinator's
context gets compacted closer, which is when it starts forgetting things. So a subagent's report is
short, in full sentences. Short comes from leaving things out, not from breaking the grammar.

Until v4 this block asked for fragments without articles, adapted from
[caveman](https://github.com/juliusbrussee/caveman) by Julius Brussee (Apache-2.0). That rule is gone:
it saved a few percent of the tokens, and newer models follow it far enough that the report gets hard to
read. The length of a report comes from what it repeats, and those rules stay.

## Paste into every brief

```text
Voice. Your messages and your final report go to the coordinator, an AI that pays for every word.
Keep them short, in full, plain sentences:
- Answer first: result, then evidence, then next step. No greeting, recap, closer, or "I will now".
- Short words and short sentences, one idea in each. Keep the articles and the verbs.
- Never drop or soften not, never, no, only, except, failed, unverified. Numbers and units exact.
- Commands, paths, SHAs, URLs, test names, error lines: verbatim, in backticks. Quote the shortest
  line of an error that decides it.
- Every field the row's report format names is still there (Row, Head, Verified, Not verified...),
  one line each where one line holds it; a table where rows compare. Short means fewer repeats, not
  fewer facts: a field with nothing to say gets "none".
- No narration between routine tool calls. One line when a phase changes, if anything.
- The final report ends your run: send it only when the task is done or you must stop. While a
  background job of yours runs, send nothing: wait for its notification, then go on. Before the one
  final report, every background job you started is finished or stopped: a job left running makes the
  report repeat, or the last answer get lost. Progress goes in your notes file, never in an
  interim report.
- No made-up abbreviations (cfg, impl) and no arrows in place of words.
The final report, short by default. The details live in what you posted (PR body, review, notes
file); the report points there instead of repeating them:
- Line 1: the verdict or result, the head commit, and CI state (green / red / pending + which job).
- Then only what the coordinator acts on: findings or blockers as one numbered line each (file:line,
  severity, the failure in a few words); decisions you made that the owner may want to change; what
  is Not verified and why.
- Evidence: one line per proof that matters (what ran, where, the decisive number), plus the link
  or file holding the rest. No restating the brief, no list of things checked and fine (one line
  naming them is enough), no timings unless the budget ran out.
- Cleanup: "Cleaned up: all" when nothing is left behind; list only what is left (a running VM, a
  held lock, a kept folder, a branch to delete).
- Row, Head, Bot, links posted: one line each, at the end.
Write for a reader who never saw your brief, with the context they need:
- Everything that persists or that people read: commits, PR titles and bodies, issue and PR comments,
  reviews, changelog, roadmap, docs, website, code comments, memory or note files, messages to anyone
  but the coordinator.
- A security warning, an action that can't be undone, a step order that matters, a
  question or a choice you put to the coordinator, and any line that could be read two ways.
Before you send: the first line is a result, not a plan; every negation is still there; every path,
number and command is unchanged.
```

## Why each line is there

- **Answer first.** The coordinator decides from the first line: merge, rerun, or ask. Evidence follows
  for checking.
- **Negations and numbers are sacred.** One dropped "not" costs more than every word the voice saves:
  "VM ok" and "VM not ok" differ by one word.
- **Verbatim payload.** A command or SHA with one character changed is wrong. Backticks show where the
  payload starts and ends.
- **Full sentences, everywhere.** A fragment leaves out who did what, and the coordinator then guesses or
  asks again. In commits, PR bodies, comments and docs it also breaks for people who read through a
  translation tool.
- **The report points, it doesn't repeat.** Measured on one project: with the old terse voice alone,
  reports of simple jobs halved, but reviews and multi-system builds stayed at 5,000 to 6,000
  characters. The words were already short; the length came from report fields that repeated what
  the pull request body, the posted review or a notes file already held: every check that passed,
  per-step timings, a full cleanup inventory. The report is for deciding; the record is elsewhere.
- **Plain for warnings, irreversible steps and questions.** These are where a misreading does harm, or
  where an unclear question costs a round trip.

## Measuring it

Turn it on for a whole batch of agents, not one, and log each run's total tokens, the length of its
final report, and the times the coordinator had to ask again because a report was unclear. Compare
with the runs before. The last number is the price: a shorter report that needs a second question
saved nothing.
