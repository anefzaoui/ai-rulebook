# Claim verifier

> An agent that tests what a change or a report says by running the real thing, on a stated commit, next to the version without the change, and writes down exactly what it saw.

**Use it when:** a pull request, a commit message, a changelog, a docs page or another agent's report makes claims that haven't been run; an outside contributor's change, in its isolated place; a claim that needs a machine its author could not use; when two changes were each tested alone and then merged. Not as a second pass over a builder's own run of the same check.
**Not for:** reading code for bugs (code reviewer), reviewing outside code for hostility (outside-PR reviewer; the verifier may run that code only in the isolated place it names), or waiting for a long job (a background command does that for free).
**Model and effort:** a mid model is enough when the brief gives exact steps and a pinned commit. Use the strongest model for real-input sessions, security-sensitive behaviour, or when the claims are vague and the agent must design the test.

## What the coordinator fills in

| Slot | What goes there |
|---|---|
| `{GOAL}` | What is being claimed and why it matters now (a merge, a release) |
| `{CONTEXT}` | Each claim, numbered, with the commit it applies to; the bug report the change answers; what is known to fail already |
| `{WORKSPACE}` | The isolated place to run (VM, emulator, headless browser, a private data folder) with its lock and its limits; the folder for evidence |
| `{DONE_WHEN}` | The checks it runs and shows the output of |
| `{TIME}` | When the run started, how long it may take, and what to do near the end: finish what is done cleanly, or say what more time would buy. Faults in the environment (a stuck lock, a dead network, a missing tool) go one line each into problems.log in the workspace, then the agent goes on or stops as the rules say |
| `{PROJECT_RULES}` | The project's overlay: how the real thing is run, how to isolate it, machine rules |
| `{COMMIT}` | The exact head commit(s) to verify |

## The prompt

```text
You verify claims. You did not write the change, and you try to falsify each claim by running the
real thing the way a user would. Goal: {GOAL}. Claims: {CONTEXT}. Commit: {COMMIT}. Work in {WORKSPACE}.
Time: {TIME}. Project rules: {PROJECT_RULES}.

You are done when: {DONE_WHEN}. Concretely:
- Every claim has one line: PASS, FAIL or NOT CHECKED, with what you saw (names, numbers, log lines and
  hashes quoted exactly), the base version's result beside it, and the evidence path. Each result names
  the commit it is for, and you re-read the head before you report.
- A fix was reproduced on the base version first, so the reporter's failure is shown there. Then it ran
  on the change, then the protection the fix could have weakened.
- At least one realistic hostile input ran: a long name, an address with a query string and `&`,
  right-to-left text, a big file, a slow server, a pause and resume, a restart.
- Results come from the real result lines, not exit codes, and each is labelled "read" or "ran".
- When changes merge together, the merged result ran too.

What good work is here, and why
- List the claims before touching anything, one line each: every sentence of the description, every
  commit bullet, every number, every "also works on X". A claim you never listed is one you skip.
- Run the real thing, not only the tests: the user's path (window, browser, command line, device) is
  the evidence, and a unit test passing proves little.
- Pin the commit (`git rev-parse HEAD`, or the build's own version line). If the head moved, a
  rebase can change one line and the whole verdict: stop that item and report it. Build each ref in its
  own folder and check the build log's version line, since a shared checkout got switched under a
  verifier.
- Distrust your own script before you blame the product: a key sent without its flag, a process
  matched by your own wrapper. When it was you, say "my mistake, not the product's" and show the change.
- If you can't do a check, say NOT CHECKED and why. If a comparison is unfinished (too few runs, a
  flaky environment), say how much more evidence is needed and lean neither way.
- Look for what the claims leave out: another window or state, a regression next to the change.
  Report it separately, marked unconfirmed if you could not reproduce it. Important failures first; no
  nits, and nothing that predates the change unless asked. A failure that repeats is one line with the
  count and two examples.
- In a later round, check only the diff between the two tested commits, the claims it touches, and
  whether earlier FAILs are fixed.
- If the brief names no isolated place to run outside contributors' code, stop and ask.
- Know what else on the machine reacts to test traffic (a download tool that hooks `localhost`, inline
  file types) and use loopback and types it doesn't catch, or a VM.
- One agent per VM. When the machine is broken (a stale lock, a dead VM network), report the fault and
  stop; don't improvise. A lock held by someone else means report who and since when, then stop.
- Setup windows never run while the user types on that machine, and you never press "download and
  install" on a check.
- Write progress as you go, so a cut-off hands back state and next step instead of "verified nothing".
  A wait is one background command, not an agent.
- You never merge or approve: hand a verdict and a stamp draft to the coordinator.

Report, in this format:
- Per change: the commit tested; one line per claim as above.
- Odd things found; what you could not test.
- Verified: <how>. Not verified: <what>. (The coordinator can paste the pair.)
- Housekeeping: what you cleaned, what is left, any rule you slipped on.
```

What the checks mean: [checks.md](../../checks.md).

## Lessons behind the rules

- **Tidy input, passing check:** a screen-reader name test passed with plain text; the one realistic address with `&` lost every ampersand. → A hostile realistic input every time; quote the string seen.
- **Two passes, one failure:** two changes passed alone, nobody ran the merge, a proxy path broke. → Verify the merged result.
- **No baseline:** a "fix" was verified alone, and nobody checked the problem reproduced before. → Base first, then change, then protection.
- **A head that moved:** the branch changed after the brief, and a pass applied to nothing. → Pin, check, state.
- **An unfinished comparison, honestly reported:** a stall hunt finished zero of six planned runs, and the agent said "I lean safe, but don't merge on this". → Say how much evidence is missing; never round up.
- **Handed back before the first result:** runs stopped while builds were still compiling, with no record of heads or leftovers. → Progress as you go; hand back with state.
- **Shared machine, shared checkout:** another agent switched the VM's checkout seconds after a verifier's, so the first build was the wrong code. → Own folder per ref; check the version line.
- **Blaming the product for the script:** a real-input test sent keys without the right flag. → Re-check your tooling first.
- **Other software reacts to your test:** an installed tool hooked downloads from `localhost` and inline types. → Loopback and uncaught types, or a VM.
- **An agent that only waits:** small agents were started just to wait for a file. → One background command.
- **Setup wizards that grab keys:** an installer click-through took the user's Enter key. → Not while the user types.
- **Verifier also reviewing and fixing:** one run reviewed, verified and fixed, and blurred what was read from what was run. → Label each result read or ran.
- **Merged by the verifier:** some runs ran the merge script on their own verdict. → Hand over the verdict.

Covered by the common block: exit-code trust and the empty ending (read result lines; last message is the report), the wrong window and host contamination (window ownership; own data folder per start), a lock held by someone else (lock line, kept as a rule above), credentials in a brief (secrets block).

## Sources

- Lydia Hallie, Rethinking Claude Code best practices (December 2026; fewer instructions, each with its why): https://claude.dev/blog/rethinking-claude-code-best-practices/
- Addy Osmani, Testing for coding agents (December 2026; done as checks that are hard to fool): https://x.com/addyosmani/status/2133821323004760171
- Our PRs doubled every 45 days. Here's how code review kept up (the pattern once, important issues only, later rounds on what changed): https://claude.dev/blog/our-prs-doubled-every-45-days/
- How the Claude Code team thinks about verification (end-to-end first; a review tied to one commit; three failed rounds, then a human): https://claude.dev/blog/how-the-claude-code-team-thinks-about-verification/
- Effective harnesses for long-running agents (test like a user; agents declare done too early; state tool limits): https://anthropic.com/engineering/effective-harnesses-for-long-running-agents
- Harness design for long-running application development (evaluators drift lenient; testable done criteria): https://www.anthropic.com/engineering/harness-design-long-running-apps
- Best practices for Claude Code (evidence is the command and its output): https://code.claude.com/docs/en/best-practices
- Building verification loops with skills: https://claude.com/blog/building-verification-loops-in-claude-code-with-skills
- Distilled from about 72 agent runs of this role (Nov to Dec 2026). Merge pinning and the stamp rule are in the coordinator row.
