<sub>[AI Rulebook](README.md) › Principles</sub>

# Principles

Both halves of the rulebook rest on these, and so does the [kit](kit/README.md). This page is their one
home: everything else links here instead of repeating them. They hold for any work, not only code
([Beyond code](beyond-code.md)).

## The shift

The rulebook began as prompts: every lesson became a sentence an agent was asked to follow. Agents
followed them most of the time, and the rest of the time the sentence was right there in the brief.
Replayed against six weeks of one coordinator's real commands, rules already written in the briefs were
broken 656 times: stashes, wildcard and relative deletes, reads of a secrets folder, process listings
with their command lines.

So the order is now:

1. **Enforce what can't be undone.** A rule whose mistake can't be taken back (lost work, a secret in
   a transcript, a merge, a publish) lives where the model can't talk past it: a hook, a permission
   rule, a separate machine, a required CI job ([Enforcement](enforcement.md), [Kit](kit/README.md)).
2. **Check what can.** Everything else is allowed to go wrong once, because checks catch it: tests
   written before the code, run red then green, that an agent can't edit to pass ([Checks](checks.md)).
3. **Write down only the judgment.** What's left for prose is what needs judgment, said once, with its
   reason, in a plain sentence. A step list the model could plan itself, a capitalised NEVER and a
   description of what the code already shows make it worse, not better.

## For any work, with one assistant or many

1. **Restate, then inspect, before acting.** Say back the task, then read what's there before asking or
   changing anything. Most questions answer themselves on a look.
2. **Done is a check, with its output.** A command and its real result, a screenshot looked at, the real
   thing run the way its user meets it. Tests alone don't prove a feature; a local copy doesn't prove the
   live one. The checks must be hard to fool: written first, from the outside, proven to fail once, frozen
   while the agent works. How much you can hand off is set by how good they are. "Not verified" is an
   allowed answer; a hidden one isn't.
3. **The builder isn't the judge.** A fresh agent finds the problems, the author fixes them, and rules
   written before the change decide whether it merges: read from the base, never from the change, for
   one exact commit.
4. **Judge siblings against each other.** Outputs made side by side (sites, themes, variants,
   translations) must agree where they share a system and differ where their briefs differ. Each passing
   its own checks can still mean the same design in different colours.
5. **Fix the root cause,** and check the whole system, not only the part you touched.
6. **Keep a way back, and touch only what's yours.** Back up before anything destructive. Each worker
   has its own space and names absolute paths inside it. Where there is no way back, enforce instead of
   asking. What can be undone can be left to judgment and checks.
7. **Use the cheapest thing that works.** Mechanical work goes to a script (the [toolbox](toolbox/README.md)),
   bulk reading to a cheap model ([mini-agent](toolbox/agent/README.md)) checked by a strong one, and a
   job is split before it's moved to a bigger tier.
8. **Three strikes, then a human.** The same check failing three rounds in a row means stop and report.
   Never rerun until green.
9. **Secrets never travel in text,** nor anything derived from them (length, prefix, mask). They go
   through the environment of the one command that needs them.
10. **The owner's machine is not a test bench.** Their files, settings, screen and programs stay
    untouched unless they agreed to one check. Untrusted code runs only in CI or a VM.
11. **A refusal is an answer.** When a tool, a hook or a permission system blocks an action, doing it
    another way is the same action. The block goes to a person.
12. **Every miss changes the system,** the same day, in general words, and in this order: a design that
    removes the risk; something enforced (a guard rule, a test, a lint, a permission rule, a required
    job); a review-checklist line once the same miss shows up in two changes; prose last. Learn from what
    happened after merges (reverts, follow-ups, bug reports), not from review comments. Once a month and
    at every model change, delete what the outcomes no longer justify: rules only grow if left alone.

## When you hand work to agents

13. **The brief carries the goal and the checks, not the steps.** A subagent inherits none of your
    conversation: give it the goal, the context, what's ruled out, what "done" is as checks it must show,
    and what's off limits. Let it plan the steps. Safety rules travel in every brief, word for word, and
    the ones that matter most are also enforced, because a brief is still a prompt.
14. **Agents draft, the coordinator acts.** Publishing, merging, approving CI, closing issues and
    contacting people are the coordinator's or the owner's acts unless the brief grants them, and the
    guard's `allow` list says which.
15. **One final report, in the row's format,** after everything is stopped and cleaned up, with the
    checks' real output. A report without it goes back.
