<sub>[Toolbox](../README.md) › Agents and briefs</sub>

# role-lint

**Mechanical checks on the rulebook's own role files (`agents/roles/*.md`): the template's parts in
order, slots that match their table, a report format, lessons in one shape, length, the rows table,
private words.**

## Why it exists

A row is a prompt that a coordinator fills in and the [mini-agent](../agent/README.md) runs. Some
mistakes in a row break it without a sound. The coordinator's own row used `{DONE_WHEN}`, `{TIME}`
and `{REVIEW_CHECKS}` in its prompt but its slot table didn't list them, so nobody was told to fill them,
and the mini-agent refused to start the role. Other mistakes like that: a second text block (the
mini-agent reads only the first), a new row the index never links, a lesson without its rule. Checking
dozens of files by eye for all of them is a job for a script.

## Usage

```text
python toolbox/components/role-lint.py [ROW ...] [--rulebook DIR] [--max-words N] [--words FILE] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `ROW ...` | Only these rows: a path (`agents/roles/bug-fixer.md`), or a row's name (`bug-fixer`). Default: every `agents/roles/*.md` except `_TEMPLATE.md`. |
| `--rulebook DIR` | The rulebook's root folder. Default: the repository this file is in. |
| `--max-words N` | Warn when a row has more than N words, counted like `wc -w`. Default 1,500, the template's aim. |
| `--words FILE` | Your private words list, one per line (`#` lines and blank lines skipped). Keep it outside the repository. |
| `--format` | `jsonl` (default): `{"path", "line", "rule", "severity", "why"}`, the summary on standard error. `text`: `path:line: severity rule: why`, then the summary, all on standard output. |

Severity is `error` (the row is broken for the coordinator or the mini-agent), `warning` (it works but
goes against the template's advice) or `info` (a number, never a problem).

## The checks

| Rule | Error when | Warning or info |
|---|---|---|
| `sections` | A part of the [template](../../agents/roles/_TEMPLATE.md) is missing or out of order: `# Title`, a `> ` purpose line, `**Use it when:**`, `**Not for:**`, `**Model and effort:**`, `## What the coordinator fills in` with a slot table, `## The prompt` with exactly one ` ```text ` block, `## Lessons behind the rules`, `## Sources`. A `##` part twice; a text block never closed. | |
| `slots` | A `{SLOT}` the prompt block uses that its slot table doesn't list, and one the table lists that the prompt never uses. | |
| `report` | The prompt block has no paragraph that starts with `Report` (`Report, in this format:`, `Report, one section per PR`) or, for a row that answers to the owner, `Your status to` / `Your report to`. | |
| `lessons` | A list item under `## Lessons behind the rules` without a bold name (`- **Name:**`), without `→`, or with nothing after `→`. | Warning: nothing between the name and `→` (what happened is missing). |
| `words` | | Warning: more words than `--max-words`. Info, one per row: the words in the file and in the prompt block. |
| `table` | A row with no row in [agents/README.md](../../agents/README.md)'s table (between `<!-- rows:start -->` and `<!-- rows:end -->`), or with two; the markers missing. On a run over all rows: a link in the table to a file that does not exist. | |
| `private` | Only with `--words`: a line holding a word from the list. The record names the list line it matched, never the word. | |

What it accepts on purpose, because the real rows do it and it is right:

- The coordinator's own row calls its slot section `## What the coordinator works from`: it is not
  briefed by a coordinator.
- Slots that the common block or the voice block (`agents/common.md`, `agents/voice.md`, their first
  text block) use count as used: the brief fills them too.
- Paragraphs and group headings among the lessons ("Covered by the common block: ...", `**Briefs**`)
  are not list items. A lesson written over two lines, the second indented, is one item.
- Other `##` sections between the template's parts (a "Toolbox pieces" line, extra notes).
- Headings inside a code block don't count.

## Examples

Real output, on a demo rulebook made for this page: `sample.md` is the good row from the tests, and
`broken.md` is the same row with `{TIME}` added to its prompt, its report line removed, one lesson
without its bold name, and no row in the table, which also links a file that was moved:

```text
$ python toolbox/components/role-lint.py --rulebook demo --format text
agents/roles/broken.md:1: error table: no row of agents/README.md's table links roles/broken.md: the row is invisible to coordinators
agents/roles/broken.md:19: error report: the prompt has no report paragraph ('Report, in this format:' and its shape): the agent decides its own report, and the coordinator can't check it against the row
agents/roles/broken.md:19: info words: 198 words in the file, 45 in the prompt block
agents/roles/broken.md:22: error slots: {TIME} is used in the prompt but not listed in the slot table: the coordinator is never told to fill it, and the mini-agent refuses to start the role without it
agents/roles/broken.md:36: error lessons: lesson does not start with a bold name ('- **Name:** what happened. → The rule.')
agents/roles/sample.md:19: info words: 198 words in the file, 45 in the prompt block
agents/README.md:7: error table: the table links roles/gone.md, which does not exist
2 row(s) checked: 5 error(s), 0 warning(s), 2 info; errors by rule: lessons 1, report 1, slots 1, table 2
```

A private word, from a demo list (the word itself is never printed):

```text
$ python toolbox/components/role-lint.py --rulebook demo sample --words demo-words.txt --format text
agents/roles/sample.md:19: info words: 198 words in the file, 45 in the prompt block
agents/roles/sample.md:42: error private: private word (list line 2): a word from your private list is in a public file
1 row(s) checked: 1 error(s), 0 warning(s), 1 info; errors by rule: private 1
```

This rulebook, two rows, as JSON Lines (the summary went to standard error):

```text
$ python toolbox/components/role-lint.py bug-fixer coordinator
{"path": "agents/roles/bug-fixer.md", "line": 1, "rule": "words", "severity": "warning", "why": "1593 words, over the limit of 1500 (--max-words): every word of a brief competes for the agent's attention"}
{"path": "agents/roles/bug-fixer.md", "line": 23, "rule": "words", "severity": "info", "why": "1593 words in the file, 693 in the prompt block"}
{"path": "agents/roles/coordinator.md", "line": 1, "rule": "words", "severity": "warning", "why": "3534 words, over the limit of 1500 (--max-words): every word of a brief competes for the agent's attention"}
{"path": "agents/roles/coordinator.md", "line": 22, "rule": "words", "severity": "info", "why": "3534 words in the file, 1763 in the prompt block"}
{"path": "agents/roles/coordinator.md", "line": 70, "rule": "slots", "severity": "error", "why": "{DONE_WHEN} is used in the prompt but not listed in the slot table: the coordinator is never told to fill it, and the mini-agent refuses to start the role without it"}
...
2 row(s) checked: 3 error(s), 7 warning(s), 2 info; errors by rule: slots 3
```

## What it touches

- Reads: the rows, `agents/README.md`, `agents/common.md` and `agents/voice.md` under `--rulebook`,
  and the `--words` file.
- Changes: nothing.
- Calls: [scan-for-secrets](scan-for-secrets.md), only with `--words`, as a subprocess
  (`lib/common.run_piece`, the way comment-post and comment-stamp call it), and keeps only its
  private-word findings: the private-word logic stays in one place. No `git`, no `gh`, no network.

## Exit codes

`0` no errors (warnings and info allowed), `1` errors found, `2` bad command line, `4` bad input: no
`agents/roles` folder, a row that is not a file, a row or the words file unreadable or not UTF-8.

## Limits

- It checks shape, not sense: a lesson in the right form can still be a bad lesson, and a report
  paragraph can still ask for the wrong things.
- Secret shapes and personal paths are scan-for-secrets' job (run it on the rows itself, or through
  the [pre-push](../recipes/pre-push.md) recipe); here only the private-word check is kept.
