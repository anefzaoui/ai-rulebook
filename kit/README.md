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
| [hooks/guard.py](hooks/guard.py) | Refuses, on every tool call: stash, discarding uncommitted work, force push, skipping hooks, merging, closing words, environment dumps, command-line process listings (`ps aux`, `pgrep -a`, `pgrep -fl`), secret reads, wildcard and relative deletes, writes outside the workspace, edits to the files that decide what passes, killing by name, helpers named after aliases, servers on every interface, reboots, firewall restarts that drop Docker's rules. The same rules apply to the command sent to another machine over ssh. Each refusal says why and what to do instead. | `.claude/hooks/` |
| [hooks/on_stop.py](hooks/on_stop.py) | When the agent tries to finish, runs the check script; on failure it sends the agent back with the output, three times at most, then lets it stop and says the checks still fail. Runs the check only on a disposable machine. On every machine it also reads the final reply: a secret in it, or (if you turn it on) a question typed where the question tool should ask it, sends the agent back. | `.claude/hooks/` |
| [project/.claude/settings.json](project/.claude/settings.json) | Deny rules for what can't be undone (they run before any classifier), and both hooks wired in. | `.claude/` |
| [project/.claude/guard.json](project/.claude/guard.json) | The guard's settings: protected files, secret paths, the rule ids a role may break (`allow`), and the question tool's name for the stop hook (`question_tool`, empty for off). | `.claude/` |
| [project/scripts/check.sh](project/scripts/check.sh) | One command for every check, run the same way by the stop hook, by CI and by you. | `scripts/` |
| [project/.github/workflows/check.yml](project/.github/workflows/check.yml) | The check script on every pull request: no path filter, no condition (a skipped job counts as passed), no secrets. | `.github/workflows/` |
| [project/.github/CODEOWNERS](project/.github/CODEOWNERS) | Changes to the files that decide what passes need the owner's review. | `.github/` |
| [project/REVIEW.md](project/REVIEW.md) | The reviewer's instructions: what failure means here, a file and a line for every claim, strict on edits to checks, nits capped. | the root |
| [project/.claude/skills/verify/SKILL.md](project/.claude/skills/verify/SKILL.md) | How to run the project for real to check a change, from a fresh clone. | `.claude/skills/verify/` |

## Rules added from later incidents

Each id goes in `allow` (in `guard.json`, or `GUARD_ALLOW`) for a role whose brief grants the act. A
line in [Common rules](../agents/common.md) that a rule enforces carries its tag, `[guard: id]`.

| Id | Refuses | Lets through | Why (what happened) |
|---|---|---|---|
| `remote-command` | Not a refusal of its own: the one-line command in `ssh [options] host 'cmd'`, `ssh host cmd args`, and the `sudo bash -c` / `sudo -u x bash -lc`, `$( )` and backticks inside it are judged by every rule above. The refusal names the inner rule (`kill-by-name`, `process-args`...) and says the command was for another machine; that rule's id in `allow` lets it through. | Logins without a command, ordinary commands, absolute paths there (the local workspace and protected files are not that machine's rules). | A `pkill -f` sent over ssh matched the shell that ran it and cut the session, twice in two days; a process listing over ssh printed command lines. |
| `process-args` (pgrep) | `pgrep -a`, `pgrep --list-full`, and `-l` / `--list-name` with `-f` / `--full` (`pgrep -fl`, `pgrep -lf`), bundled too (`pgrep -af`, `pgrep -u app -a`), wherever the options stand, here or over ssh. They print each match's command line, like `ps aux`. On BSD and macOS `pgrep -a` means "include ancestors" and prints no command lines, so it is refused there needlessly; harmless. | `pgrep -x nginx`, `pgrep -c node`, `pgrep -f pattern` (ids only), `pgrep -l name` (names only), `pgrep -da name` (`a` is the delimiter). | The rule caught `ps` but not pgrep's listing forms, which print the same command lines and the secrets passed in them. |
| `remote-reboot` | `reboot`, `poweroff`, `halt`, `shutdown` (but `shutdown -c`), `systemctl reboot/poweroff/halt/kexec`, `init 0/6`, `loginctl reboot`, `Restart-Computer`, scheduled forms (`shutdown -r +5`, `systemd-run ... systemctl reboot`), through `timeout`, `nice` and `sudo`, here or over ssh. The refusal says to list the reboot for the owner. The [VM and lab operator](../agents/roles/vm-lab-operator.md) gets `allow: ["remote-reboot"]` for its own guests: it must reboot a Windows guest after installing the guest additions. | `last reboot`, `systemctl status halt` (only the verb counts), `--help`, `command -v reboot`, restarting a service, cancelling a planned shutdown. | A reboot was scheduled on another machine without approval, and a prompt told another agent to reboot a machine nobody was at. |
| `firewall-restart` | Starting (`enable --now` too), stopping, restarting or reloading `nftables` or `netfilter-persistent` (by `systemctl`, `service` or `netfilter-persistent reload`), `nft -f FILE` and `nft flush ruleset`, unless a later command on the same line restarts Docker on the same machine: both here, or both over ssh to the same host. A host whose nftables unit has a drop-in that restarts Docker after it ([Firewall and Docker](../stacks/firewall-and-docker.md)) may allow `firewall-restart`. | The same followed by `systemctl restart docker` (add fail2ban where it runs), `nft list ruleset`, `nft -c -f` (a dry check), `netfilter-persistent save`. `ufw reload` passes because it rebuilds only ufw's own chains and leaves the ones Docker added. | The firewall file began with `flush ruleset`; restarting the firewall deleted Docker's network rules. |
| `secret-in-reply` (stop hook) | A final reply with a value shaped like a secret (the toolbox scanner's shapes, plus a long token after "password", "token" or "secret" that is not a variable's name like `DEPLOY_KEY_2` or a `sha384-` integrity hash). The agent is told the kind and the line, never the value, and writes a reply that says it must be rotated. | Replies that only talk about secrets ("the token expired"). | The reply is already shown when the hook runs, so this can't hide it: it makes sure the owner hears it leaked. |
| `question-tool` (stop hook) | A final reply whose last paragraph asks the owner something, when `guard.json` names the project's question tool in `question_tool`. Off when that is empty. | Replies that end in a statement; a `?` in code or a link. | Where a question tool exists, it is where the owner sees and answers questions; one typed at the end of a reply can wait unseen while the session sits idle. |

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
   coordinator that merges gets `merge`; a CI engineer gets `protected-path`; the VM and lab operator
   gets `remote-reboot` for its own guests. Nobody gets everything.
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
- The guard judges a one-line remote command. A script sent on standard input (`ssh host 'bash -s'
  < script`, or a quoted heredoc), which is how the server rows send multi-line work because quoting
  through two shells broke repeatedly, is data to the guard and is not judged. Lint it first with
  the toolbox's [ops-script-lint](../toolbox/docs/ops-script-lint.md).
- Shells, ssh calls and `$( )` inside each other are followed eight levels deep. A substitution it
  can't match up (a `)` from a `case` pattern inside `$( )`), `eval` and computed text are not
  followed.
- The firewall rule compares the ssh host as written: `ssh root@a` and `ssh a` count as two
  machines, so name the host the same way in both calls, or restart both in one call.
- `public-bind` judges programs that start servers. A program that reads, filters or inspects
  (grep, ss, journalctl, curl, docker ps...) passes with 0.0.0.0 in its words, so an audit of what
  listens is not refused; a server started through one of them is not seen.
- The reply checks need the final reply's text, which the harness passes to the stop hook as
  `last_assistant_message`; an older harness without it gets the check script only. A question in
  the last paragraph that answers itself ("Why? Because...") is sent back too.

## Tests

```text
python3 kit/tests/test_guard.py      every real incident refused, and ordinary work allowed
python3 kit/tests/test_on_stop.py    sent back three times on failure, then let go; passes stop at once;
                                     a secret or a typed question in the final reply sends it back
```

A guard that blocks real work gets turned off, so the allowed cases matter as much as the refused
ones. A new rule comes with both: the incident it stops, and the ordinary commands that look like it.
