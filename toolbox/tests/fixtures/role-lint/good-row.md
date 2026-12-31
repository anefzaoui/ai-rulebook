# Sample checker

> A made-up row for role-lint's tests: every part of the template, each one right.

**Use it when:** a test needs a row that passes every check.
**Not for:** anything real (use a real row).
**Model and effort:** any model. Effort: low.

## What the coordinator fills in

| Slot | What goes there |
|---|---|
| `{GOAL}` | The outcome |
| `{WORKSPACE}` | Where it works |
| `{DONE_WHEN}` | The checks that end the task |

## The prompt

```text
You check one thing. Goal: {GOAL}. You work only in {WORKSPACE}.

You are done when: {DONE_WHEN}.

What good work is here, and why
- It checks the real thing, because a copy can differ.

Report, in this format:
- What was checked, and the evidence.
```

## Lessons behind the rules

Covered by the common block: the shared scratch file (scratch line).

**Checks**
- **The copy that differed:** a check ran on a copy, not the real thing. → Check the real thing.
- **A long lesson:** this one is written over two lines, the way a wrapped bullet
  continues. → The continuation counts.

## Sources

- Distilled from 3 made-up runs.
