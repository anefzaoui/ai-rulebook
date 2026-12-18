<sub>[AI Rulebook](../README.md) › Kit</sub>

# Kit: the rules that are enforced, not asked

**A rule in a prompt is a request. The kit turns the rules that must hold every time into files your
tools enforce: a guard that refuses the actions agents kept taking anyway, a hook that won't let an
agent stop while the checks fail, and the CI, review and ownership files that gate the merge.**

Start here, before the prompts. The [agent rows](../agents/README.md) and the [Work Rules](../rules/work-rules.md)
still matter, for judgment. The kit covers what judgment kept getting wrong.

## Why

Replayed against 32,345 shell commands from about six weeks of a coordinator's real work, the guard
refused 1,166. 510 were acts a coordinator is allowed (393 merges, 107 discards of work it had checked,
10 force pushes of its own branches), which its `allow` list lets through. The other 656 broke rules
already written in the briefs: 428 process listings with command lines, 141 deletes by a relative path,
37 wildcard deletes, 32 reads of a secrets folder, 12 stashes, and a handful more. The rules were in
the text. The text didn't hold them.

## What's in it

| File | What it enforces | Goes to |
|---|---|---|
| [hooks/guard.py](hooks/guard.py) | Refuses, on every tool call: stash, discarding uncommitted work, force push, skipping hooks, merging, closing words, environment dumps, command-line process listings, secret reads, wildcard and relative deletes, writes outside the workspace, edits to the files that decide what passes, killing by name, helpers named after aliases, servers on every interface. Each refusal says why and what to do instead. | `.claude/hooks/` |
| [hooks/on_stop.py](hooks/on_stop.py) | When the agent tries to finish, runs the check script; on failure it sends the agent back with the output, three times at most, then lets it stop and says the checks still fail. Runs only on a disposable machine. | `.claude/hooks/` |
| [project/.claude/settings.json](project/.claude/settings.json) | Deny rules for what can't be undone (they run before any classifier), and both hooks wired in. | `.claude/` |
| [project/.claude/guard.json](project/.claude/guard.json) | The guard's settings: protected files, secret paths, and the rule ids a role may break (`allow`). | `.claude/` |
| [project/scripts/check.sh](project/scripts/check.sh) | One command for every check, run the same way by the stop hook, by CI and by you. | `scripts/` |
| [project/.github/workflows/check.yml](project/.github/workflows/check.yml) | The check script on every pull request: no path filter, no condition (a skipped job counts as passed), no secrets. | `.github/workflows/` |
| [project/.github/CODEOWNERS](project/.github/CODEOWNERS) | Changes to the files that decide what passes need the owner's review. | `.github/` |
| [project/REVIEW.md](project/REVIEW.md) | The reviewer's instructions: what failure means here, a file and a line for every claim, strict on edits to checks, nits capped. | the root |
| [project/.claude/skills/verify/SKILL.md](project/.claude/skills/verify/SKILL.md) | How to run the project for real to check a change, from a fresh clone. | `.claude/skills/verify/` |

## Install

```text
python3 kit/install.py /path/to/repo            dry run: what would be copied
python3 kit/install.py /path/to/repo --apply    copy; an existing file is never overwritten
```

Then, in this order:

1. Fill in `scripts/check.sh` (your build, lint and tests), the first line of `REVIEW.md` (what
   failure means here), the owner in `CODEOWNERS`, and the steps in the verify skill.
2. Run the checks once by hand and break one on purpose: `scripts/check.sh` must fail.
3. Set each agent role's `allow` in `.claude/guard.json`, or with `GUARD_ALLOW` in its environment: a
   coordinator that merges gets `merge`; a CI engineer gets `protected-path`. Nobody gets everything.
4. Protect the default branch: require a pull request, the `check` job by name (source: GitHub
   Actions), a code owner's review, resolved conversations and an up-to-date branch, for admins too.
5. Start a new session and check that the deny rules show in `/permissions` and the hooks in `/hooks`.

On Windows the hooks run with `python3` (from python.org, not the Store's stub); change the command in
`settings.json` to `py -3` if that's what you have.

## What it doesn't do

- It reads what a command says, not what a program does once it runs. A script that writes a protected
  file or reads a secret gets past it. The sandbox, a separate machine and CI catch those
  ([Enforcement](../enforcement.md)).
- Some environments start an agent without the repository's hooks or settings. There, only CI, the
  code owners and the review gate the result.
- A path held in a variable (`rm -rf "$DIR"`) can't be judged before the shell expands it, so it's
  allowed. Use absolute paths in literal form where you can.

## Tests

```text
python3 kit/tests/test_guard.py      every real incident refused, and ordinary work allowed
python3 kit/tests/test_on_stop.py    sent back three times on failure, then let go; passes stop at once
```

A guard that blocks real work gets turned off, so the allowed cases matter as much as the refused
ones. A new rule comes with both: the incident it stops, and the ordinary commands that look like it.
