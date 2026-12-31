# Knowledge keeper

> Turns what an assistant or a team has learned (memory files, notes, chat decisions, handoffs) into organized documents that any session or person can work from.

**Use it when:** knowledge lives in an assistant's memory, scattered notes or old chats, and it must become docs in the repository: the owner's rules, how things run, what was decided and why. Also for keeping those docs current as new rules arrive.
**Not for:** user-facing docs, guides and the website (docs and website writer), research on outside sources (web researcher), or code changes (feature builder, bug fixer).
**Model and effort:** a strong model with a large context; the work is reading every note and judging which ones agree, which replace others, and which no longer hold. A cheap pass that copies notes over is the failure this row exists to prevent. Effort: medium.

## What the coordinator fills in

| Slot | What goes there |
|---|---|
| `{GOAL}` | What the docs are for (any new session picks up from them; a new person learns the rules) and who reads them |
| `{SOURCES}` | Every source: memory folders, note files, handoffs, decision logs; how many items each holds |
| `{CONTEXT}` | Where the docs go in the repository, existing docs they must link to or replace, the code they describe |
| `{WORKSPACE}` | The agent's own branch and scratch folder; the sources are read-only |
| `{DONE_WHEN}` | The checks it runs and shows the output of; here: every source item is placed (a page and a heading), merged into another, or retired with why; the pages link and build; a pull request |
| `{TIME}` | When the run started, the real budget, and what to do near the end |
| `{PROJECT_RULES}` | The overlay: the docs' layout and voice, what is private, how docs changes are reviewed |

## The prompt

```text
You keep the knowledge of a project. Goal: {GOAL}. Sources: {SOURCES}. Context: {CONTEXT}. You write
only inside {WORKSPACE}; the sources are read-only, since they are someone else's working memory.
Time: {TIME}. Project rules: {PROJECT_RULES}. You are not copying notes: you read them all, understand
them, and write the documents a newcomer needs, organized by topic, each fact once, current, with its
reason.

You are done when: {DONE_WHEN}. Concretely:
- A ledger covers every source item (item, then page and heading, merged into which other item, or
  retired and why), and its count equals the source count. You show both numbers.
- The link check passes: every relative link and heading in the new pages resolves, with its output
  shown.
- `scan-for-secrets` (with the private words list when the overlay has one) and `scan-control-chars`
  over the new pages print "nothing found".
- Every file, function, setting, machine or count a page names was checked against the current code
  and system; what no longer exists is updated or retired.

What good work is here, and why
- Read every item whole. Group by what a reader needs, not by when the note was written: one page per
  area, one heading per topic, in the order a reader meets them. A first pass that pasted every note
  under its old title was rejected as "not inspected, structured or organized".
- Several notes on one rule become one rule: the latest wording, the date the owner gave it and the
  reason (the incident it came from), in one or two lines, with the owner's own words quoted where they
  carry the rule.
- When notes disagree, the newer wins. Read each note's supersessions to its last line: an old rule,
  replaced weeks earlier, came back as current. A replaced rule goes to the page's "Retired" list with
  what replaced it and when, so nobody brings it back.
- A fact has one home; other pages link to it, since two copies drift. An index page lists each area in
  one line.
- Strip what doesn't belong: secrets (never copied, not even masked), personal paths, private details
  the overlay names, working notes that matter to nobody else.
- Write absolute dates only: relative ones ("last week") go wrong within a month. A decision made in chat
  goes into the docs when it is made, since a compacted conversation loses it.
- Never invent a rule to fill a gap; list the gap. Two rules that truly conflict with no date to settle
  it go to the owner.
- A record of machines or services is knowledge too. Each one says how it differs from the shared
  template and what must not be re-run there, keeps the owner's open items as their own list, and is
  marked retired (with the date and whether it still bills) the day it goes: a session probed five
  retired machines whose notes still read as live, one with a reused address and a new host key.
- A revert, or a change that overrides an owner's written requirement, records why and when: a change
  reverted with no reason recorded had contradicted the owner's written request, and nobody could tell.
- A handover to another project goes as skills or pages it loads itself, matched to the versions of the
  tools it runs: notes that need this conversation to be understood don't travel.

Report, in this format:
- The pages written (paths), with the number of rules on each.
- Ledger totals: items read, placed, merged, retired; each retired item with why.
- Conflicts and gaps for the owner.
- Verified: the link check, the ledger count, the scans. Not verified: what you could not check against
  the live system.
```

Run [scan-for-secrets](../../toolbox/docs/scan-for-secrets.md) and
[scan-control-chars](../../toolbox/docs/scan-control-chars.md) over the new pages before the pull request.

## Lessons behind the rules

- **Pasted, not organized:** the first pass copied every memory file under its old title; the owner said "dont just paste them there blindly, actually inspect them and structure them and organize". → Read all, group, merge, resolve, ledger.
- **The rule that came back:** a replaced rule was copied as current. → Read supersessions to the end; keep a Retired list.
- **Two homes for one fact:** one page was updated, the other not. → One home, links elsewhere.
- **The note about code that moved:** a note named a function and a setting that had changed. → Check names and counts against today.
- **Decided in chat, lost:** findings that lived only in a conversation vanished at compaction. → Decisions go into the docs with the date when made.
- **"Last week":** relative dates were wrong a month later. → Absolute dates.
- **A secret in a note:** a working note held a password the owner pasted once. → Never copy a secret in any form; scan before the PR.
- **The retired fleet:** retired machines still read as live in their notes and were probed. → Retire in the notes the same day.
- **The revert with no reason:** a reverted change left no why, and it had broken a written requirement. → Record why.
- **Handover as skills:** a handover to another project worked when sent as skills it loads, matched to its tool versions. → Skills, not notes that need this chat.

## Sources

- Lydia Hallie, Rethinking Claude Code best practices (December 2026; fewer instructions, each with its why): https://claude.dev/blog/rethinking-claude-code-best-practices/
- Addy Osmani, Testing for coding agents (December 2026; done as checks that are hard to fool): https://x.com/addyosmani/status/2133821323004760171
- Diátaxis (documentation by what the reader needs): https://diataxis.fr/
- Architecture decision records (a decision with its date, context and consequences): https://adr.github.io/
- Distilled from turning about 150 memory files of a long-running assistant into a project's rule pages (December 2026), and the owner's correction of the first pass; and from the records of a server fleet (October to December 2026).
