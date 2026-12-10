<sub>[Toolbox](../README.md) › Merging</sub>

# carry-over

**Is a pull request's own change the same after a sync with the main branch? If it is, the
verification of the old head carries over to the new one; if not, it needs a new check.**

## Why it exists

A reviewed pull request was synced with main twice while it waited in the merge queue, and each sync
asked for a new review of a change that had not changed. Another time a sync resolved a conflict in
the pull request's own lines, and that new code went in on the old review. Asking again after every
push wastes the reviewer; never asking lets new code through. The question that matters is whether
the pull request's own change is still what was checked.

## Usage

```text
python toolbox/components/carry-over.py OLD NEW [--base REF] [--ignore PATTERN ...] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `OLD`, `NEW` | The head that was verified and the head the pull request has now (commits in this checkout). |
| `--base REF` | The main branch as this checkout has it (default `origin/main`; fetch it first). |
| `--ignore PATTERN` | Files left out of the comparison (repeat): generated files a sync regenerates, append-only files whose lines a sync rearranges. |

For each head it takes the pull request's own change: the diff from where the head meets the main
branch (`git merge-base`) to the head. It compares the two as changed lines per file (removed and
added lines in order, without line numbers or unchanged context, which main may have moved). When
they differ it tries one more thing: is the new head exactly git's own clean merge of the old head
with the main commit it was synced with? Then the sync added nothing of its own ("pure merge").
`git patch-id --stable` of each is in the record for a person comparing by hand.

| Field | Meaning |
|---|---|
| `same` | `true`: carried over; `false`: re-check needed. |
| `verdict`, `reason` | `carried over` / `re-check needed`, and why in one line. |
| `differs` | The files whose own change differs. |
| `ignored` | The files left out by `--ignore`. |
| `old_patch_id`, `new_patch_id` | For a look by hand. |

## Examples

A real pull request of another project, its last four syncs (commits shortened):

```text
$ carry-over.py <c1> <c2> --base origin/main --ignore CHANGELOG.md --ignore 'changes/**' --ignore 'i18n/po/**' --ignore 'extension/_locales/**' --format text
<c1> -> <c2>: CARRIED OVER: its own change is the same (88 ignored file(s) left out)
$ carry-over.py <c2> <c3> ...
<c2> -> <c3>: CARRIED OVER: its own change is the same (90 ignored file(s) left out)
$ carry-over.py <c3> <c4> ...
<c3> -> <c4>: RE-CHECK NEEDED: its own change differs in Cargo.lock, src/app/videodlg.rs
```

The first two syncs only brought main in (and regenerated catalogs, ignored): the review stood. The
third merged another branch's new commits into it: the change under review had grown, so it goes
back for a check.

## In the merge line

With `"carry_over": {"on": true, "ignore": [...]}` in the [merge line's config](../flows/merge-line.md),
the line runs this whenever the pull request's head is not the one the stamp was verified at (the
queue line's pin, or a `Head: <sha>` line in the stamp), and after its own sync before pushing.
The same: `CARRIED OVER`, a line is added to the stamp, and the merge is pinned to the new head.
Different: `RE-CHECK NEEDED`, nothing is merged until the stamp is renewed (`pin N SHA`).

## What it touches

- Reads: the two commits and the base, with `git merge-base`, `git diff`, `git patch-id`,
  `git merge-tree` in the current folder.
- Changes: nothing. Calls: `git`.

## Exit codes

`0` the same change (carried over), `1` it differs (re-check needed), `2` bad command line, `4` git
failed (a commit is missing: fetch it).

## Limits

- A pull request stacked on another one that main has since squash-merged differs by the lower one's
  change and asks for a re-check, unless the new head is a pure merge. The merge line's stacked
  sync does not run this check: its stacked merge brings only the pull request's own change.
- Renames are compared as a delete and an add.
