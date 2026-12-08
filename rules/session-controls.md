<sub>[AI Rulebook](../README.md) › [Rules](README.md)</sub>

# Session controls

Short prompts I send mid-session to change what the assistant is doing. They assume the [Work Rules](work-rules.md) are active.

## Autonomous Run

Removes the approval gate from the Work Rules for one task. The assistant goes through every phase without stopping to show me the plan, but still has to ask if it hits something it can't verify on its own. I use it when the task is small and clear, or when I'm leaving the desk and want it done when I'm back.

```
Run through all phases without stopping for plan approval, and report back when everything is done. If at any point you hit a question you can't answer by inspecting the code, ask me using the VS Code question tool, wait for the answer, then continue.
```

## Standing autonomy

The same as Autonomous Run, but standing: for work that repeats at volume (many sites, pages or
translations a day), where a stop for approval on every task would stall everything. Approval stays for
what deserves it. Paste it below the Work Rules, or send it once at the start of the session.

```
Standing mode for this session: run every task through all phases without stopping for plan approval, and report when each is done, with its evidence. Stop and ask me, using the question tool, only before: changing the process, rules or tooling themselves; anything irreversible or destructive; spending money; anything public or sent to a person; or when you hit a question you can't answer by inspecting. When several outputs are made side by side, compare them with each other before reporting, not only each against its task.
```

## Away mode

For when I'm asleep or travelling and the work should keep moving without me. Nothing waits on a
question; what only I can decide goes on a list for when I'm back.

```
While I'm away, don't ask me anything. Decide what is reversible and write down why; put everything irreversible, public, paid or about people on a list for my return, each with your recommendation, and keep working on what is left. Keep a background heartbeat so nothing waits for a notification.
```

## Progress Check

Status report without breaking the flow. Comes back with a current todo list: done, in progress, remaining. Useful during long autonomous runs when I want to know where it's at but don't want it to stop.

```
Without stopping your work, give me a detailed status update: a current todo list showing what's done, what's in progress, and what's left. Then keep going.
```

## Self-Audit

Makes the assistant verify its own report against the actual code instead of its memory of what it did. Catches the usual problem where it says something is done, wired up or tested when it isn't. I send this at the end of every task, and always after an autonomous run.

```
Now audit your own work. Take every claim you made about what was done, changed, fixed or tested, and verify each one against the actual code, not against your memory of doing it. Report any claim that doesn't hold up, then fix it.
```
