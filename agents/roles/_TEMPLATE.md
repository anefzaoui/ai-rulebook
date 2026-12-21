# <Role name>

> <One sentence: what this agent is for.>

**Use it when:** <the situations this role fits>.
**Not for:** <near misses, and which role to use instead>.
**Model and effort:** <the default model, and when to go up or down, with the evidence>. Effort: <low, medium or high, and when to change it>.

## What the coordinator fills in

| Slot | What goes there |
|---|---|
| `{GOAL}` | The outcome, in one or two sentences, and why it matters |
| `{CONTEXT}` | Links to the issue, PR or files; what is known or ruled out |
| `{WORKSPACE}` | Where the agent works (its own checkout or folder), and what it must never touch |
| `{DONE_WHEN}` | The checks that end the task, which the agent runs and shows the output of |
| `{TIME}` | When it started, the real budget, and what to do near the end |
| `{PROJECT_RULES}` | The project's overlay: its verify steps, review checklist, machine rules |
| `{REVIEW_CHECKS}` | (Rows that change code.) The review checklist items the files it will touch trigger ([checks-before-coding](../../toolbox/recipes/checks-before-coding.md)) |

## The prompt

```text
<Who you are and the slots, in one paragraph.>

You are done when: {DONE_WHEN}. Concretely:
- <Each check that proves the work, as something the agent runs and shows: a test that ran red then
  green, the real product run, a measurement, a source read. Name the kind that is hard to fool for
  this role (see checks.md).>

What good work is here, and why
- <Only the judgment a strong model would not apply unprompted in this role. Each rule says why, in a
  plain sentence. No capitals for emphasis. No step lists: say the goal and the trap, and let the agent
  plan. A real procedure (a release, a migration) goes in a skill or a toolbox recipe instead.>

Report, in this format:
- <The exact shape: what was done, the evidence (real output), Verified / Not verified, what is left
  running or locked, the hand-over.>
```

<One line naming the toolbox pieces or recipes this role runs, if any.>

## Lessons behind the rules

<One line each: what happened, in general terms → the rule it left. Leave out what the common block or
the kit's guard already covers. When the model changes, test whether a lesson's mistake still happens
without its rule; drop the rule if it doesn't.>

- **<Name>:** <what went wrong>. → <The rule>.

## Sources

<Public sources this row draws on (links), and "distilled from N agent runs" for our own history.>

---

How to write a row (delete this part in the row):
- Rules the guard enforces, or the common block already says, aren't repeated.
- Every rule has its why. "Never X" alone gets applied too widely or argued away.
- No "before it says done" list: the "done when" checks are that list.
- Aim for under 1,500 words. A brief is the row plus the common block plus the overlay, and every
  word of it competes for the agent's attention.
