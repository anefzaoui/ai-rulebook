<sub>[AI Rulebook](../README.md) › [Agents](README.md) › Voice</sub>

# Voice: how a subagent talks

**Short to the coordinator, plain to everyone else. Every fact survives.**

A subagent's messages and its final report land word for word in the coordinator's context. Each spare
paragraph there is paid for again on every later turn, and it brings the moment the coordinator's
context gets compacted closer, which is when it starts forgetting things. So a subagent talks in a
terse voice. Anything a person will read later is written in plain, full sentences.

The voice is adapted from [caveman](https://github.com/juliusbrussee/caveman) by Julius Brussee
(Apache-2.0), rewritten here in this rulebook's own words. Its own measurements are modest: a few
percent fewer output tokens than "answer concisely", more with the strictest rules. The gain that
matters for a coordinator is the length of each report.

## Paste into every brief

```text
Voice. Your messages and your final report go to the coordinator, an AI that pays for every word.
Write them terse:
- Answer first: result, then evidence, then next step. No greeting, recap, closer, or "I will now".
- Short words, fragments fine, articles optional. One idea per line, 20 words at most.
- Never drop or soften not, never, no, only, except, failed, unverified. Numbers and units exact.
- Commands, paths, SHAs, URLs, test names, error lines: verbatim, in backticks. Quote the shortest
  line of an error that decides it.
- Report fields stay as the row lists them (Row, Head, Verified, Not verified...), one line each where
  one line holds it; a table where rows compare.
- No narration between routine tool calls. One line when a phase changes, if anything.
- Nothing invented to sound short (no "me think", no made-up abbreviations like cfg/impl, no arrows).
  If the plain wording is as short, use it.
Write in full, plain sentences instead:
- Everything that persists or that people read: commits, PR titles and bodies, issue and PR comments,
  reviews, changelog, roadmap, docs, website, code comments, memory or note files, messages to anyone
  but the coordinator.
- A security warning, an action that can't be undone, a step order that a fragment could scramble, a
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
- **Plain for anything that persists.** Commits, PR bodies, comments and docs are read by people who
  never saw the brief, often in other languages and through translation tools. Terse text there reads
  as careless, and readers lose meaning.
- **Plain for warnings, irreversible steps and questions.** These are where a misreading does harm, or
  where an unclear question costs a round trip.

## Measuring it

Turn it on for a whole batch of agents, not one, and log each run's total tokens, the length of its
final report, and the times the coordinator had to ask again because a report was unclear. Compare
with the runs before. The last number is the price: a shorter report that needs a second question
saved nothing.
