<sub>[Toolbox](../README.md) › Pull requests</sub>

# pr-description-gate

**Does a pull request's description hold the parts the project requires: its "Verified:" lines, a
screenshot when the interface changed, issue references with allowed keywords only?**

## Why it exists

Pull requests kept arriving without the "Not verified:" line, or with screenshots promised but not
shown, and the reviewer found out at the end of a long review. One said "Closes #12" about a partial
fix, and the issue closed at merge with half of it left. A mechanical check, run first, sends the
description back before anyone reads the code. Its rules come from the default branch (or a file you
trust), so a pull request cannot loosen them.

## Usage

```text
python toolbox/components/pr-description-gate.py NUMBER (--config FILE | --config-from-base PATH) [--base REF] [--repo OWNER/NAME] [--format jsonl|text]
python toolbox/components/pr-description-gate.py --body-file FILE [--files FILE] --config FILE
```

| Option | What it does |
|---|---|
| `NUMBER` | The pull request: its description and changed files come through `gh`. |
| `--body-file FILE` | Check this description instead (a draft, before opening the pull request). |
| `--files FILE` | With `--body-file`: the changed files, as [pr-files](pr-files.md) records. |
| `--config FILE` / `--config-from-base PATH` | The rules (see below), from a trusted file or the default branch. |
| `--base REF` | Read `--config-from-base` with `git show REF:PATH` instead of through GitHub. |

The config:

```json
{"required_lines": ["Verified:", "Not verified:"],
 "images_when_changed": ["ui/**", "website/**"],
 "issue_keywords": ["Fixes", "Refs"],
 "require_issue_reference": false}
```

| Key | Rule |
|---|---|
| `required_lines` | Each must start a line; a list dash and Markdown bold around it are fine (`- **Verified:** ...`). Text inside HTML comments (a template's hints) or code (inline or fenced) does not count, for any rule. |
| `images_when_changed` | When a changed file matches one of these patterns, the description must show an image: Markdown `![...](...)` or an HTML `<img>`. |
| `issue_keywords` | The words allowed before an issue reference. Any of GitHub's closing keywords (close, closes, closed, fix, fixes, fixed, resolve, resolves, resolved) that is not listed is refused, because GitHub would close the issue at merge. Case is ignored; other words ("see #12") are fine. |
| `require_issue_reference` | `true`: the description must reference an issue with an allowed keyword. |

One record: `number`, `ok`, `problems` (sentences that say what to add or change).

## Examples

A real run on a merged pull request of this repository, with the config above (`images_when_changed`
set to `assets/**`):

```text
$ python toolbox/components/pr-description-gate.py 2 --repo owner/repo --config gate.json --format text
#2: the description has every required part
```

A draft that forgot its "Not verified:" line, changed the interface without a screenshot, and closes
an issue with a word the project does not allow (a real run, with `gate.json` as shown above):

```text
$ cat body.md
Adds an export button.

This closes #13.

Verified: on Linux.
$ python toolbox/components/pr-description-gate.py --body-file body.md --files changed.jsonl --config gate.json --format text
body.md: the description needs work:
- add a line starting "Not verified:"
- add at least one image (screenshot) of the change: it changes ui/main.rs
- "This closes #13": "closes" is not an allowed keyword here (allowed: Fixes, Refs)
```

## What it touches

- Reads: the description and changed files (through `gh`, or files), the config.
- Changes nothing.
- Calls: `gh` and [pr-files](pr-files.md) for a pull request number; `git` or `gh` to read the config
  from the base.

## Exit codes

`0` every required part is there; `1` something is missing or not allowed; `2` bad command line; `4`
`gh` or `git` failed, or the config is unreadable.

## Limits

- It checks that the parts are there, not that they are true: [claims-list](claims-list.md) and
  [claims-check](claims-check.md) are for that.
- An image counts wherever it points; it does not open it.
