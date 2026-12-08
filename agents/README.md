<sub>[AI Rulebook](../README.md) › Agents</sub>

# Agents: one prompt per subagent

**One tested prompt per kind of AI subagent, learned from about 1,070 real runs and their mistakes.**

When a coordinating AI session (or a person) hands work to a subagent, the result depends on the brief.
Briefs written fresh each time drift: one reviewer is told to check the base branch's rules and another
isn't, and one coder is told to verify in the real app while the next one stops at unit tests. Every miss
gets fixed in a single brief and forgotten in the next one.

This half of the rulebook fixes that. It has one file per role (coder, bug fixer, reviewer, security reviewer, verifier,
researcher, designer, VM tester, and so on). Each file is a generic prompt that already carries every lesson
that role has paid for. A coordinator picks the row, fills in a few slots, adds the project's own rules
below it, and starts the agent.

## Where it comes from

These prompts were distilled from about 1,070 subagent runs over six weeks (October to December 2026),
made while building [Mister Download Manager](https://github.com/anefzaoui/misterdownloadmanager), an
open-source download manager for Windows, Linux, macOS and Android written in Rust. They draw on:
- every brief those agents were given and every report they returned;
- the incidents that turned into rules: a wildcard delete in the wrong folder, a keystroke sent to the
  wrong window, a "Verified" line for a test that never ran, a password's length printed "just to check";
- the review catches, the reverts, and the times three attempts in a row failed;
- published guidance on agents and prompting, cited in each row.

Nothing in here is specific to that project. Its own facts (machines, paths, checklists) stay in its
overlay, the way yours will.

## How to use it

1. **Pick the row** for the job from the table below. If two fit, the job is probably two agents.
2. **Fill the slots** at the top of the prompt: `{GOAL}`, `{CONTEXT}`, `{WORKSPACE}`, `{DONE_WHEN}`.
3. **Add your project's overlay** as `{PROJECT_RULES}`: how to build and verify, the review checklist,
   machine rules (locks, data folders, what never to touch). Keep it as a file, and link it or paste it.
4. **Start the agent** with the model the row recommends.
5. **Check its report against the row's report format.** When something slips through, fix the row (or
   your overlay), not only that one brief.

## The rows

<!-- rows:start -->
| Group | Row | For |
|---|---|---|
| Coordinating | [Coordinator](roles/coordinator.md) | The session that plans the work, writes the briefs, starts the agents, checks what comes back and decides what merges. This row is also the front page of the agents half: every other row assumes a coordinator who follows it. |
| Building and fixing | [Feature builder](roles/feature-builder.md) | Builds one new feature or planned change in its own checkout, follows the project's rules end to end, and hands back a PR that proves it works. |
| Building and fixing | [Bug fixer](roles/bug-fixer.md) | Reproduces a reported bug, finds its root cause, fixes the cause (and its whole family), proves it in the real product and opens one PR. |
| Building and fixing | [Flaky-test hunter](roles/flake-hunter.md) | Finds out why a test fails only sometimes (timing, load, order, shared state, the machine) and fixes the cause, so the test means something again. |
| Building and fixing | [Merge integrator](roles/merge-integrator.md) | Brings a branch up to date with its base, resolves conflicts so both sides' intent survives, and proves the result builds and behaves, not only that git is happy. |
| Building and fixing | [CI and release engineer](roles/ci-release-engineer.md) | An agent that changes build workflows, packaging, signing and release steps so they are faster, safer and reproducible, and proves each change on a real run without ever releasing, merging or approving anything itself. |
| Building and fixing | [Performance measurer](roles/perf-measurer.md) | An agent that measures speed, memory or size on a real machine with a real build, repeats the runs, and reports the spread and the conditions, not one flattering number. |
| Judging | [Code reviewer](roles/code-reviewer.md) | A fresh, read-only agent that judges a change someone else wrote, for correctness and against the project's review checklist, and says what it could not confirm. |
| Judging | [Outside-PR security reviewer](roles/security-reviewer.md) | A read-only reviewer for pull requests from people you don't know: it treats the code, the description and the comments as hostile until each line has been read, and it never runs the code on the host. |
| Judging | [Claim verifier](roles/claim-verifier.md) | An agent that tests what a change or a report says by running the real thing, on a stated commit, next to the version without the change, and writes down exactly what it saw. |
| Judging | [Code auditor](roles/auditor.md) | A read-only agent that examines one area (a subsystem, a risk, a body of history) from a stated angle and returns ranked, evidenced findings. No pull request. |
| Testing for real | [VM and lab operator](roles/vm-lab-operator.md) | An agent that builds, restores and uses virtual machines, emulators and lab servers so a change can be tested on another system, and leaves every one of them exactly as it found it. |
| Testing for real | [Real-screen tester](roles/real-screen-tester.md) | An agent that checks behaviour that only real mouse, keyboard and clipboard input can show, on the person's own computer, without ever acting on a window that isn't its own. |
| Testing for real | [Screenshot taker](roles/shot-taker.md) | An agent that captures honest, neutral, consistent pictures and clips of the real product for pull requests, docs and public pages, and shows each change before and after. |
| Words and visuals | [UI designer](roles/ui-designer.md) | Designs and refines how the product looks and feels: themes, icons, layouts, mockups, a whole platform's screens. It shows its work before it changes anything that cannot be undone. |
| Words and visuals | [Docs and website writer](roles/docs-writer.md) | Writes and fixes README, guides, help pages, website text, changelog and roadmap so that every sentence is true today, in plain words, with nothing private in it. |
| Words and visuals | [Translator](roles/translator.md) | Keeps the product's translations complete, correct and safe: machine rows marked, people's rows untouched, placeholders intact, generated files regenerated. |
| Words and visuals | [Public-reply drafter](roles/reply-drafter.md) | Reads every thread, checks the facts against the code and the releases, and drafts the replies the owner would write. It drafts. The owner posts. |
| Words and visuals | [Video producer](roles/media-producer.md) | Builds films, ads and their music so that each new version keeps everything good in the last one, is measured instead of guessed, and is checked by someone who did not build it. |
| Finding out | [Web researcher](roles/web-researcher.md) | An agent that reads public pages and documents, answers a stated question with sources it really read, and says plainly what it could not read. |
| Finding out | [Black-box spec observer](roles/spec-observer.md) | An agent that learns how a reference product behaves by using it from the outside, and writes down exactly what it saw, so a new product can match the behaviour without copying anything. |
| Finding out | [Issue triager](roles/triager.md) | An agent that reads every open report completely, groups them by root cause, checks each against the current main branch, and either plans or carries out exactly the clean-up the brief allows. |
| Finding out | [Clone and licence watcher](roles/clone-watcher.md) | An agent that finds copies and rebrands of a project, judges from evidence whether each one respects the licence, and, only when the owner has authorised it, prepares or files the notice. |
| Acting outside | [Signed-in outreach operator](roles/outreach-operator.md) | An agent that acts for the owner in their signed-in browser (posts, replies, listings, forms, filings, uploads) and does exactly what the brief says, leaving a clear record and a clean machine. |

<!-- rows:end -->

## Principles every row shares

These are in every prompt. Nothing below is optional.
<!-- principles:start -->
1. **The brief carries everything.** A subagent inherits none of your conversation. Restate the goal, the
   context, what's already ruled out, the limits and the safety rules, every time, word for word. A rule
   that lives only in your notes doesn't reach the agent.
2. **Done means evidence.** A command and its real output, a screenshot looked at, a run in the real
   product the way a user runs it. Unit tests alone aren't proof that a feature works. "Not verified" is
   an allowed answer. A hidden one isn't.
3. **The builder isn't the judge.** Reviews and verifications come from a fresh agent. The rules that
   judge a change are read from the base branch, never from the change, and a review applies to one
   commit.
4. **Three strikes, then a human.** The same check failing three rounds in a row means stop and report
   what was tried. Never rerun until green.
5. **Your own space, absolute paths.** Each agent gets its own checkout, run folder, data folder and test
   folder. Every write and every delete names an absolute path inside it. Delete only what you created,
   and release only a lock whose owner record names you.
6. **Secrets never travel in text.** Not in briefs, logs, reports, or anything derived from them
   (length, prefix, mask). They go through the environment of the one command that needs them.
7. **The owner's machine is not a test bench.** Their files, settings, screen, clipboard and installed
   apps stay untouched unless they agreed for one check. Untrusted code runs only in CI or a VM.
8. **Agents draft, the coordinator acts.** Posting publicly, merging, approving CI runs, closing issues
   and contacting people are the coordinator's or the owner's acts, unless the brief grants them.
9. **One final report, in the row's format.** It's written after everything is stopped and cleaned up.
   "No checks reported" or an expired watcher is not green.
10. **Every miss improves a row.** When something slips through, ask which check would have caught it,
    and add it to the row or your overlay the same day, in general words.
<!-- principles:end -->

## Contributing

A lesson belongs here when it's general and it came from a real run: say what happened (in general terms),
what rule fixed it, and which rows it applies to. Open an issue or a pull request.

For working with a single assistant in one session, see [Rules](../rules/README.md).

## Licence

[CC BY 4.0](../LICENSE), like the rest of the [AI Rulebook](../README.md).
