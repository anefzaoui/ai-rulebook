<sub>[Toolbox](../README.md) › Review</sub>

# risk-tier

**How much checking a change needs: high or low risk, with the reasons and the rule that decided it.
Rules decide the clear cases; what they cannot decide goes to an optional model call, or is left
undecided for a person.**

## Why it exists

Rules by file type or size ("docs are safe", "small is safe") let a one-line change to an update
path through with the lightest check, and sent long documentation changes through the heaviest.
What makes a change risky is what it can break. The project says that once, in words and as path
and content rules; the rules catch the clear cases at no cost, and a person (or, if the project
wants, a small model) decides the rest. The tier then sets the checking: low risk with the
builder's own evidence merges; high risk gets the full check and the owner's look.

## Usage

```text
python toolbox/components/risk-tier.py NUMBER ... --config risk.json
python toolbox/components/risk-tier.py --git origin/main...HEAD --config risk.json --author-association OWNER
outcome-log.py --since 2026-11-01 | python toolbox/components/risk-tier.py --records --config risk.json --format summary
```

The config (JSON, kept outside any branch a pull request can change):

```json
{"description": "In words: what is high risk here and why.",
 "high": [{"name": "updater", "why": "replaces the program on users' machines",
           "paths": ["src/update/**", "installer/**"],
           "content": ["\\bremove_dir_all\\b"],
           "except_paths": ["tests/**"]}],
 "low_paths": ["docs/**"],
 "inside": ["OWNER", "MEMBER", "COLLABORATOR"],
 "trusted_authors": ["dependabot[bot]"],
 "model_command": null,
 "otherwise": "undecided"}
```

In order: an author outside the project (author association not in `inside`, login not in
`trusted_authors`) is high; a changed path matching an area's `paths`, or an added or removed line
matching its `content` (context lines do not count), is high and names the area and its `why`
(files matching the area's `except_paths`, such as tests, are not judged by that area);
every path inside `low_paths` is low; otherwise `model_command` (for example
`["claude", "-p", "--model", "haiku"]`) gets the description, the file list and the start of the
diff on standard input and must answer one word, HIGH or LOW. Off by default; without it, or when
it fails, the change gets `otherwise`.

| Field | Meaning |
|---|---|
| `tier` | `high`, `low` or `undecided`. |
| `decided_by` | `author`, `rule`, `low_paths`, `model` or `otherwise`. |
| `reasons` | One line per reason: the area, the path or pattern, the area's `why`. |
| `rules_hit` | `{area, path, pattern}` for each hit. |

`--format summary` prints the split, each high change with its reasons and, when the input records
carry outcome-log's `outcome`, the bad outcomes in each tier (see [risk-replay](../recipes/risk-replay.md)).

## What it touches

- Reads: the config; each pull request's head (pr-head) and diff (`gh pr diff`), or `git diff` in
  this checkout.
- Changes: nothing. Calls: `gh`, `git`, and `model_command` only when the config sets it.

## Exit codes

`0` every change is low, `1` at least one is high, `3` at least one is undecided (none high), `2`
bad command line, `4` gh, git or the config failed.

## Limits

- Content rules see only the changed lines: a risky call moved unchanged into a new file counts
  (it is an added line); a risky call that a change now reaches through a new caller does not.
- A rule by path is only as good as the list. Replay it over past merges before switching it on,
  and look at the outcome log for bad outcomes in the low tier: each one is a missing rule.
