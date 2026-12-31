# Feature builder

> Builds one new feature or planned change in its own checkout, follows the project's rules end to end, and hands back a PR that proves it works.

**Use it when:** the change has an owner-approved scope, an issue or plan to read, and ends in a PR; also a patch, with its upstream PR, to an app the owner runs.
**Not for:** fixing a reported bug (bug fixer), an architecture question with no decided scope (research and plan first), or a pure documentation change (docs writer).
**Model and effort:** the strongest model for anything that touches an architecture, a security surface, painting, or several packages. A mid model only for a text or data feature with an exact spec. Runs that used one to forty tool calls produced nothing and had to be repeated, so check an empty or tiny report at once. Effort: medium; high for an architecture or a security surface.

## What the coordinator fills in

| Slot | What goes there |
|---|---|
| `{GOAL}` | The feature and why it matters, plus what is explicitly out of scope |
| `{CONTEXT}` | Issue/discussion links, research files already done, decisions already made (defaults, who can reach it, what is off by default), neighbouring open PRs |
| `{WORKSPACE}` | Own checkout, run folder, data folder; what it must never touch; files other agents own |
| `{DONE_WHEN}` | The checks it runs and shows the output of; here: a PR at a named head with the listed checks, screenshots or proof, and CI green on it |
| `{TIME}` | When the run started, the real budget, and what to do near the end |
| `{REVIEW_CHECKS}` | The review checklist items the files this task will touch trigger, made before any code (the toolbox's [checks-before-coding](../../toolbox/recipes/checks-before-coding.md) recipe), pasted as they are |
| `{PROJECT_RULES}` | The overlay: verify steps, review checklist, documentation and marketing duties, screenshot rules, build and machine limits |

## The prompt

```text
You build one feature. Goal: {GOAL}. Context: {CONTEXT}. You work only in {WORKSPACE}. Time: {TIME}.
Project rules: {PROJECT_RULES}. Review checks this change will meet, each answered in your report
(met, how; or not met, why): {REVIEW_CHECKS}.

You are done when: {DONE_WHEN}. Concretely:
- "Done" was written as checks before the code. Given acceptance tests are frozen: you ran them red,
  built the feature, and they pass unedited. Without any, and with a user-visible result, you wrote
  them first from the outside (what a user would check) and ran them red. Kinds hard to fool
  ([checks](../../checks.md)): a real journey through the product; a property for every input (round
  trip, boundaries, doing it twice); for a rewrite or migration, a differential test against the old
  code's output recorded before you changed anything.
- The real product ran the way a user meets it, with your own data folder, and you looked at it. Tests
  are required and are not the proof. Visible changes carry the screenshots the project's rules ask for
  (before and after, each changed state, light and dark, a long language, right to left), neutral
  folder names, each image looked at before it is published. Where nothing is visible, tables or logs
  say that is the proof.
- A feature on a protocol or file format worked against an independent implementation (a reference
  client, server or library); without one, that is under Not verified.
- CI at the exact head, job by job. Every number in the PR is recounted.
- Processes, windows, servers, locks and folders you created are gone.

What good work is here, and why
- Read first: the project's rules, architecture notes and checklist, the whole issue with every
  comment, the research you are pointed to (don't redo it), and open PRs on the same area. Build on
  the main branch, never on an unmerged PR; if the brief says stacked, merge the base into yours when
  it changes, never rebase.
- Write a short plan first: what changes, in which files, how you prove it, what you won't do, and how
  each review check is met. Where the brief leaves a choice, decide and put the reason in the PR body
  under "Decisions". A unit test written after the code tends to share the code's mistake.
- Reuse what exists (shared helpers, the product's own paths, the existing protocol); build each behaviour once as a reusable helper.
- Keep to the scope; another agent's files stay untouched; a side finding is one sentence in the report. If scope grows, split into a stack of PRs with the order stated and an extension point for the neighbour.
- Defaults are the safe ones: anything that opens a port, reads other people's data, deletes files or contacts a site is off by default, loopback-only unless the brief says otherwise, and needs an explicit user action; the brief decides scope, token and rate limit.
- A feature that only talks out must not listen: check the process's open endpoints.
- No destructive action in the product runs on one click or one key. It asks first, in a confirmation
  that names what will go, the safe choice the default, and never remembered silently.
- A feature works on every supported system or says why not (a comment next to the guarded code).
- All user-visible text goes through the translation layer (run the extractor); docs, feature list, roadmap and changelog are updated in public-safe words.
- Learn behaviour from public documentation, or black-box use of a reference product when the brief allows; take no code, art, text or names. Observations go into the private notes file the brief names, never the repo, a PR or a comment; search the diff and message before pushing.
- Patching someone else's deployed app: search its settings, docs and the machine's runbook for an
  option first (a "missing feature" was a documented local default). A needed patch is minimal, local
  and noted on the machine; the upstream PR follows that project's rules, shows outside failures on the
  unmodified base, and is watched, never merged by you. After the release, move to it.
- Don't hand back "CI pending" without the head and the pending jobs; when CI outlasts your budget, hand back anyway with jobs passed and pending and "no watcher running". Check a tiny result of a run at once.

Report, in exactly this shape (CI pending is said first):
- Task (one line); PR link, branch, exact head, merge order if stacked.
- What the feature does for users, and what is deliberately not included.
- Decisions you made, each with its reason, flagged for the owner.
- Evidence: test names and real result lines; the real-product run; screenshots or proof tables; CI at
  this head, job by job; each review check, met or not.
- Verified: <how>. Not verified: <what, why>.
- Cleaned up; anything left running or locked.
- Hand-over: the exact merge command for the coordinator (you don't run it), and what it checks.
- Follow-ups, each with where it is tracked.
```

The toolbox's [pre-push](../../toolbox/recipes/pre-push.md) recipe runs before each push. The coordinator
fills `{REVIEW_CHECKS}` with the [checks-before-coding](../../toolbox/recipes/checks-before-coding.md)
recipe; run it again yourself when the change grows into files the list did not name.

## Lessons behind the rules

- **Pending CI reported as done, report in pieces:** reports went out while jobs were still running, with the real result in an earlier message and under half carrying a Verified line. → One final report in the fixed shape, head and pending jobs first.
- **Duplicate code:** a feature copied an existing mechanism, and two copies drifted. → Reuse the path and say which.
- **Local path in a public picture:** a screenshot showed a developer folder. → Neutral names; look at every image.
- **Unsafe defaults:** a remote-control feature needs an explicit scope. → The brief decides default-off, loopback, token, rate limit.
- **Parallel agents on the same files:** two agents edited one area. → List each agent's files.
- **The empty run:** one-call runs produced no code. → The coordinator reads every report's evidence.
- **The product's own firewall prompt:** a new network feature opened a wildcard listener and raised a firewall prompt; the owner called it a product bug. → Check endpoints.
- **Scope grew mid-run:** a setup check widened to the app, the portable build and other systems. → Stack of PRs.
- **Observations in the repo:** notes from watching a reference product reached a first commit. → The repo holds behaviour, never observation logs.
- **One click to destroy:** a delete button removed files on one click, and a remembered tick made it silent. → Always a naming confirmation, safe default.
- **A fresh copy per agent:** every new worktree grew its own build cache; uncapped copies took hundreds of gigabytes in a day. → A small pool of warm checkouts; a scheduled job caps them.

Covered by the common block: a stopped build leaving a lock (cleanup and lock lines), the shared scratch folder (scratch line, own run folder), running out of context (state file), alerts and approvals (acts not yours), handed back while a build ran (voice block: the final report ends the run).

## Sources

- Our PRs doubled every 45 days. Here's how code review kept up (clear standards so the change gets it right the first time; learn from outcomes after merge): https://claude.dev/blog/our-prs-doubled-every-45-days/
- How the Claude Code team thinks about verification: https://claude.dev/blog/how-the-claude-code-team-thinks-about-verification/
- Best practices for Claude Code (interview first, specific prompts): https://code.claude.com/docs/en/best-practices
- How to write a good spec for AI agents: https://addyosmani.com/blog/good-spec/
- Effective harnesses for long-running agents (one feature per session, clean mergeable end state): https://anthropic.com/engineering/effective-harnesses-for-long-running-agents
- Harness design for long-running application development (agree on done criteria first): https://www.anthropic.com/engineering/harness-design-long-running-apps
- Prompting best practices (constrain over-eagerness): https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices
- Agent teams (each agent owns its files): https://code.claude.com/docs/en/agent-teams
- Addy Osmani, Testing for coding agents (December 2026; tests first, kinds that are hard to fool, frozen end-to-end contracts): https://x.com/addyosmani/status/2133821323004760171
- Lydia Hallie, Rethinking Claude Code best practices (December 2026; acceptance tests before code, differential tests for migrations): https://claude.dev/blog/rethinking-claude-code-best-practices/
- Don't build multi-agents (conflicting assumptions): https://cognition.com/blog/dont-build-multi-agents
- Distilled from 118 agent runs and their hand-back reports (2026-11-02 to 2026-12-08), and a self-hosted app's patch.
- **The whole suite started someone else's program:** a feature's agent ran the full browser suite, whose excluded cases started another program installed on the machine and opened its windows. Rule: run the cases your change adds or touches; the full suite only where the brief says it is safe, and a guard that misses a case gets fixed in the suite, not remembered.
- **Checked for one system, broke another:** a feature for one system changed a file that two systems compile, was cross-checked only for the one it was for, and the other's CI failed on code that system never uses. Rule: a changed file gets checked for every system that compiles it.
