<sub>[Toolbox](../README.md) › Pull requests</sub>

# claims-check

**Check a filled claims checklist (from [claims-list](claims-list.md)) before a stamp is written:
every claim answered PASS, FAIL or NOT CHECKED, each FAIL and NOT CHECKED with a reason, none
deleted. When it passes, it can print the stamp.**

## Why it exists

A verifier's list came back with three of nine claims blank, and the stamp said "Verified: all
claims". Another had "FAIL" with no word on what failed, and the author could not act on it. A
checklist is only evidence when it is complete, so the stamp is written from the list, and only after
this check passes.

## Usage

```text
python toolbox/components/claims-check.py CHECKLIST [--head SHA] [--allow-fail] [--format jsonl|text|stamp]
```

| Option | What it does |
|---|---|
| `CHECKLIST` | The list claims-list wrote, filled in: `PASS`, `FAIL` or `NOT CHECKED` after each `Result:` (case and bold marks are ignored), and a `Reason:` for each FAIL and NOT CHECKED. |
| `--head SHA` | The commit that was verified. The list's `Head:` line must name it (a short SHA on either side is fine). |
| `--allow-fail` | A FAIL with its reason does not refuse the list; the stamp gets a `Failed:` line. Without it, a false claim is fixed or taken out of the description before the merge. |
| `--format` | `jsonl` (default): one record (`ok`, `claims`, `head`, `results`, `problems`); `text`: a tally and the problems; `stamp`: the stamp draft, printed only when the list passes. |

It refuses the list when a claim has no answer or another word, when a FAIL or NOT CHECKED has no
reason, when the number of claims is not the one the header states (a claim was deleted, added or
renumbered), when `--head` does not match, and when a claim FAILED without `--allow-fail`.

## Examples

Real runs on the list claims-list wrote for a merged pull request of this repository (47 claims),
filled in by a script for the demonstration: 45 PASS, one NOT CHECKED with its reason, one left blank.

```text
$ python toolbox/components/claims-check.py claims-2-filled.md --format text
claims-2-filled.md: 47 claims; 45 PASS, 0 FAIL, 1 NOT CHECKED
- claim 47: Result is empty; write PASS, FAIL or NOT CHECKED
$ echo $?
1
```

Claim 47 marked FAIL, without a reason:

```text
$ python toolbox/components/claims-check.py claims-2-filled.md --format text
claims-2-filled.md: 47 claims; 45 PASS, 1 FAIL, 1 NOT CHECKED
- claim 47: FAIL needs a Reason
```

Claim 47 checked and PASS. The list passes, and the stamp is written from it:

```text
$ python toolbox/components/claims-check.py claims-2-filled.md --head 72b4933173d8b034cac3bb2018b96b4ff75092c5 --format stamp > stamp-2.md
$ cat stamp-2.md
Verified: claims 1-45 and 47 of the description, at 72b4933173d8b034cac3bb2018b96b4ff75092c5.
Not verified: claim 46 (NOT CHECKED: needs a macOS machine).
```

Add what else you checked, then post it with [comment-stamp](comment-stamp.md) or merge with
[merge-pinned](../recipes/merge-pinned.md).

## What it touches

- Reads: the checklist file.
- Changes nothing; the stamp goes to standard output.
- Calls: nothing. No network.

## Exit codes

`0` complete (and, without `--allow-fail`, nothing failed); `1` refused, with the reasons; `2` bad
command line; `4` the file is unreadable or is not a claims checklist.

## Limits

- It checks that every claim was answered, not that the answers are right.
- A claim's text may be edited freely (to fix a typo); only the numbering and the count are held.
