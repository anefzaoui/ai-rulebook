<sub>[Toolbox](../README.md) › Pull requests</sub>

# files-by-kind

**Sort changed files by kind (code, tests, CI, translations, generated, lockfiles, docs, ...) and say
what check each kind needs.**

## Why it exists

A pull request of two hundred files arrived for review. The reviewer read it as "huge" and spent
its effort on the file list. In fact it was one code file, a regenerated catalog and translations:
fifteen lines needed a line-by-line read, and the rest needed their own cheap checks (regenerate and
diff, run the translation checks). Another time, a "small" change of three files held a CI workflow
edit that nobody gave the strict review it needed. Sorting files by kind is mechanical. The review
effort follows the logic lines, and no kind gets skipped.

## Usage

```text
<file records> | python toolbox/components/files-by-kind.py [--config FILE] [--repo-root DIR] [--format jsonl|text]
```

It reads the records [pr-files](pr-files.md) prints (`{"path", "added", "deleted"}`) on standard input.

| Option | What it does |
|---|---|
| `--config FILE` | Your own patterns per kind, as JSON, tried before the built-in rules: `{"catalog": ["i18n/*.tsv"], "generated": ["src/gen/**"]}`. A kind name of your own is fine too. |
| `--repo-root DIR` | Read `DIR/.gitattributes`: files marked `linguist-generated` or `linguist-vendored` get those kinds. |
| `--format` | `jsonl` (default): each record again, with `"kind"` and `"check"` added. `text`: a summary for people. |

Patterns: `**` matches any number of folders, `*` anything inside one name, `?` one character.

## The kinds

| Kind | Instead of a line-by-line read |
|---|---|
| code | Read line by line: this is the review. Configuration files (YAML, TOML, JSON...) count as code: they are behaviour. |
| tests | Read: would they fail if the feature broke? |
| ci | Strict review against the base branch's rules. Everything under `.github/` lands here, agent instructions included. |
| build/deps | Which dependencies moved, and why. |
| lockfile | Which packages moved; regenerate if in doubt. |
| generated | Regenerate with its generator and diff; never read by hand. |
| catalog | The project's translation checks, plus a spot-read of a few rows. |
| docs | Read for accuracy and public-safe wording. |
| changelog | Read the entry. |
| assets | Look at them (images, fonts, media). |
| vendored | Confirm the source and version; don't review the copy. |
| other | Look at what it is. |

The lines "to read line by line" are those of code, tests, ci and build/deps.

## Examples

Real output, from runs against a public repository:

```text
$ python toolbox/components/pr-files.py 15294 --repo owner/repo | python toolbox/components/files-by-kind.py --format text
2 files, 12 lines changed; 4 of them to read line by line
  build/deps      1 files       4 lines   -> which dependencies moved, and why
  lockfile        1 files       8 lines   -> which packages moved; regenerate if in doubt
      build/deps: go.mod (+2/-2)
```

```text
$ python toolbox/components/pr-files.py 15288 --repo owner/repo | python toolbox/components/files-by-kind.py
{"path": "pkg/cmd/pr/diff/diff.go", "added": 5, "deleted": 1, "kind": "code", "check": "read line by line: this is the review"}
{"path": "pkg/cmd/pr/diff/diff_test.go", "added": 87, "deleted": 1, "kind": "tests", "check": "read: would they fail if the feature broke?"}
```

```text
$ python toolbox/components/pr-files.py 15296 --repo owner/repo | python toolbox/components/files-by-kind.py --format text
2 files, 369 lines changed; 368 of them to read line by line
  ci              1 files     368 lines   -> strict review against the base branch's rules
  docs            1 files       1 lines   -> read for accuracy and public-safe wording
      ci: .github/skills/repo-hillclimb/SKILL.md (+368/-0)
```

The last one is a Markdown file, but it lives under `.github/` and instructs an agent, so it gets the
strict review.

## What it touches

- Reads: standard input, and the `--config` and `.gitattributes` files you point to.
- Changes: nothing. Calls: nothing. No network.

## Exit codes

`0` done, `2` bad command line, `4` the input was not JSON Lines (did you pipe `--format text`?).

## Limits

- The kind comes from the path only; the content is never opened. A code file named like a test is
  counted as a test. Use `--config` to correct your project's special cases.
- A translation catalog in a folder with an unusual name needs a `--config` pattern.
