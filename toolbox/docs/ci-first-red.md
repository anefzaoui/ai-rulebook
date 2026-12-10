<sub>[Toolbox](../README.md) › CI</sub>

# ci-first-red

**Is a branch's CI red, since which run, and which pull request merged just before it turned red?**

## Why it exists

When the main branch turns red, every merge waits on it, and the first questions are always the
same: since when, and after which merge? Scrolling the Actions page for the answer took long enough
that more merges landed on the red base in the meantime, which made the answer harder still. The
newest run is not the answer: it shows that the branch is red, not where it broke. And a cancelled
run (a newer push cancels the older one) is neither green nor red.

## Usage

```text
python toolbox/components/ci-first-red.py [--branch NAME] [--workflow NAME ...] [--limit N]
    [--repo OWNER/NAME] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `--branch NAME` | The branch (default `main`). |
| `--workflow NAME` | Only this workflow; repeat for several. |
| `--exclude-workflow NAME` | Leave this workflow out; repeat. For scheduled or probe workflows that do not gate merges. |
| `--limit N` | How many finished runs to read, newest first (default 50, at most 100: one page). |
| `--format` | `jsonl` (default) or `text`. |

It reads the branch's own finished runs (pushes, schedules, manual starts; never pull request
runs, whose branch name only looks the same), and judges each workflow from its newest run back,
passing over cancelled and skipped runs. One record per workflow:

| Field | Meaning |
|---|---|
| `state` | `green` or `red`. |
| `latest` | The newest decisive run: `id`, `sha`, `conclusion`, `event`, `created`, `url`. |
| `first_red` | The first run of the current red streak (the one right after the last green). Its commit is where it broke. |
| `last_green` | The last green run before the streak, or `null` if every run read was red (raise `--limit`). |
| `red_runs` | How many red runs the streak has. |
| `pull_request` | The merged pull request the first red commit belongs to (`number`, `title`, `url`), or `null` for a direct push. |

## Examples

A real run on this repository, which has no CI workflow:

```text
$ python toolbox/components/ci-first-red.py --repo owner/repo
no finished run on main
```

(exit code 3). On a red branch, `--format text` gives one line per workflow, in this shape:

```text
CI on main: RED for 2 run(s) since run <id> at <commit> (<time>), first red after #<number> <title>
Docs on main: green (run <id>)
```

## What it touches

- Reads: the branch's runs (`gh api repos/OWNER/NAME/actions/runs?branch=...&status=completed`) and,
  for a red workflow, the pull requests of one commit (`repos/OWNER/NAME/commits/SHA/pulls`).
- Changes: nothing. Calls: `gh`.

## Exit codes

`0` every workflow is green, `1` at least one is red, `2` bad command line, `3` no finished run was
found, `4` `gh` failed.

## Limits

- One page of runs (at most 100). A workflow red for longer than that shows `last_green: null`.
- The pull request is the one GitHub links to the first red commit. With several commits pushed at
  once, the break may be in an earlier one of them.
- A workflow that fails on a schedule (a nightly job) counts like any other. Pass `--workflow` to
  judge only the ones that gate merges, or `--exclude-workflow` to leave the others out (the
  merge line's `main_red.exclude_workflows` does that).
