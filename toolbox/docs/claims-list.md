<sub>[Toolbox](../README.md) › Pull requests</sub>

# claims-list

**Turn a pull request's description into a numbered list of what it claims, as a checklist with a
PASS / FAIL / NOT CHECKED slot for whoever verifies them.**

With [claims-check](claims-check.md) it makes "claim-verify": this piece writes the list, a person
(or an agent in an isolated machine) fills it in, and claims-check refuses an incomplete list before
any stamp is written. There is no recipe joining the two: the verification itself sits between them.

## Why it exists

A pull request said "also works on Linux and macOS" and "about 30 % less memory". The verifier
checked the feature itself on one system, wrote "Verified: works", and both claims were merged
unchecked, until a user found the first one false. Each sentence that claims something gets its own
line and its own answer, so "not checked" is written down instead of passed over.

## Usage

```text
python toolbox/components/claims-list.py NUMBER [--head SHA] [--all] [--repo OWNER/NAME] [--format jsonl|text]
python toolbox/components/claims-list.py --body-file FILE [--head SHA] [--all] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `NUMBER` | The pull request: its description and head commit come through `gh`. |
| `--body-file FILE` | Read the description from a file instead. |
| `--head SHA` | The commit the claims are about (default: the pull request's head). It goes in the list's `Head:` line, which claims-check can hold the verifier to. |
| `--all` | List every sentence, not only the ones that claim something. |
| `--format` | `jsonl` (default): one `{"n", "claim"}` per claim; `text`: the checklist to fill in. |

What counts as a claim: the description without code blocks, HTML comments, images and headings is
split into sentences (a list item or a table row is one block of its own). A sentence with a number
in it, or with a word that states a result or a behaviour ("fixes", "works", "now", "no longer",
"tested", "faster", "also", "on Linux", ...), is a claim. Questions, greetings and fragments under
three words are not. The word list is broad on purpose: a sentence too many costs the verifier a
"NOT CHECKED: not a claim"; a sentence missed goes unchecked.

## Examples

A real run on a merged pull request of this repository (47 claims; the first four shown):

```text
$ python toolbox/components/claims-list.py 2 --repo owner/repo --format text > claims-2.md
$ head -20 claims-2.md
# Claims to verify: pull request #2
Head: 72b4933173d8b034cac3bb2018b96b4ff75092c5
This list has 47 claims. Write PASS, FAIL or NOT CHECKED after each "Result:"; a FAIL or NOT CHECKED needs a "Reason:".

1. The toolbox gets three folders of equal standing, one index that lists everything in them, three new components for jobs that came up in real use, a new recipe, and three flows: long-running processes built from the recipes and components.
   - Result:
   - Reason:

2. toolbox/*.py (31 single-purpose pieces); toolbox/components/*.py (git mv, history follows)
   - Result:
   - Reason:

3. toolbox/recipes/merge-line.sh + .md; toolbox/flows/merge-line.py + .md (now a flow)
   - Result:
   - Reason:

4. toolbox/recipes/merge-train.sh + .md; toolbox/flows/merge-train.py + .md (now a flow)
   - Result:
   - Reason:
```

Rows 2 to 4 are table rows: "what moved where" is a claim too.

## What it touches

- Reads: the description and head commit (through `gh`), or a file.
- Changes nothing.
- Calls: `gh`, for a pull request number.

## Exit codes

`0` done (also when nothing claims anything: the list then says so); `2` bad command line; `4` `gh`
failed or the file is unreadable.

## Limits

- Sentences are split at ". " before a capital letter or a digit, so an abbreviation such as "e.g. X"
  splits a sentence in two. The verifier answers both.
- It reads only the description, not the comments under it. Claims made later in a comment need
  `--body-file` with that text.
