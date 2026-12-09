<sub>[Toolbox](../README.md) › Pull requests</sub>

# issues-since

**The issues and pull requests opened after a given number, oldest first, whatever their state or
labels.**

## Why it exists

A morning sweep that used a search filter ("open, created since yesterday") missed an issue opened
and closed overnight, and another that search did not show. Issue and pull request numbers share one
counter on GitHub, so "every number above the last one handled" is exactly "everything new". This
piece lists that, with no search involved.

## Usage

```text
python toolbox/components/issues-since.py --after N [--max-pages N] [--repo OWNER/NAME] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `--after N` | The last number already handled. |
| `--max-pages N` | Stop after this many pages of 100 (default 20), so a wrong number cannot list a whole history. |

It reads `issues?state=all&sort=created&direction=desc` page by page and stops at the first number
not above `N`. Each record: `number`, `kind` (`issue` or `pr`), `state`, `title`, `author`,
`author_association`, `created_at`, `url`.

## Examples

Real, on this repository:

```text
$ python toolbox/components/issues-since.py --after 0 --repo owner/repo --format text
#1 pr closed by owner: Toolbox: small, readable scripts for the mechanical parts
```

## What it touches

- Reads: the repository's issue list through GitHub's API.
- Changes: nothing. Calls: `gh`.

## Exit codes

`0` done (also when nothing is new), `2` bad command line, `4` gh failed.

## Limits

- A number that was deleted or transferred away is a gap; nothing is listed for it.
- Titles are other people's text. Show them as text, never as commands.
