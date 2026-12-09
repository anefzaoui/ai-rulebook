<sub>[Toolbox](../README.md) › Git</sub>

# regenerate-after-merge

**After a merge, run the project's own generators for its generated files (translation catalogues,
indexes, lock files), stage what they changed and report it. A generator runs only when its files
are the main branch's own copy. A dry run unless you add `--apply`.**

## Why it exists

Generated files conflict or go stale on almost every merge, and regenerating them by hand after each
merge of a long night was easy to forget. The project's own generator knows how to make them. But a
generator is code, and after a merge the worktree holds the pull request's version of it: running
that runs code nobody reviewed as part of the base. So the config must say the generator comes from
the base branch, and the piece checks that the files really are the base branch's copy before it
runs anything.

## Usage

```text
python toolbox/components/regenerate-after-merge.py --worktree DIR (--config FILE | --config-from-base PATH) [--base REF] [--only NAME ...] [--apply] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `--worktree DIR` | The checkout after the merge, with no uncommitted changes to tracked files. |
| `--config FILE` | The config, from a file you trust: keep it outside the branch being merged. |
| `--config-from-base PATH` | Or: the config as the base branch has it (`git show BASE:PATH`), so a pull request cannot change which commands run. |
| `--base REF` | The branch whose copy the generators must be. Default `origin/main`. |
| `--only NAME` | Run only this generator (repeat). |
| `--apply` | Run the generators and stage what they write. Without it, nothing runs. |

The config:

```json
{"generators": [
  {"name": "translations",
   "command": ["{python}", "tools/i18n/extract.py"],
   "generator_files": ["tools/i18n/"],
   "generator_from": "base",
   "generated": ["locales/*.json", "locales/template.pot"]}
]}
```

| Key | Meaning |
|---|---|
| `command` | Program and arguments, run in the worktree, never through a shell. `{python}` is the Python running this piece. |
| `generator_files` | Every file the command runs (scripts and the modules they import), as git paths; `dir/` means the whole folder. |
| `generator_from` | Must be `"base"`. Without it, the generator is refused: the piece never runs a script from the branch being merged unless the config says it must be the base's copy. |
| `generated` | The files the command is expected to write (`*`, `?`, or `dir/`). |

For each generator: `generator_check` is `same-as-base` when `git diff BASE HEAD -- generator_files`
is empty and those files have no local edits, `changed-by-branch` otherwise, `not-from-base` when the
config does not say `"generator_from": "base"`. Only `same-as-base` runs. After the run, every file
the command changed under `generated` is staged (`git add`); any other file it touched is reported as
`unexpected` and left as it is, not staged. It never commits.

One record per generator: `name`, `command`, `generator_check`, `action` (`would-run`, `ran`,
`refused`), `changed`, `unexpected`, `dry_run`.

## Examples

Real runs in a throwaway local repository: `tools/gen.py` writes `out/index.txt`, the list of the
files in `docs/`; branch `topic` adds `docs/b.md`. The config is the one above with
`"name": "docs-index"`, `"command": ["{python}", "tools/gen.py"]`, `"generator_files": ["tools/"]`
and `"generated": ["out/index.txt"]`.

```text
$ python toolbox/components/regenerate-after-merge.py --worktree . --config ../regen.json --base main
{"name": "docs-index", "command": ["{python}", "tools/gen.py"], "generator_check": "same-as-base", "action": "would-run", "changed": [], "unexpected": [], "dry_run": true}
$ python toolbox/components/regenerate-after-merge.py --worktree . --config ../regen.json --base main --apply --format text
docs-index: ran; staged 1 file(s): out/index.txt
$ git diff --cached --stat
 out/index.txt | 1 +
 1 file changed, 1 insertion(+)
```

Then the branch edits the generator itself. Nothing runs:

```text
$ python toolbox/components/regenerate-after-merge.py --worktree . --config ../regen.json --base main --apply --format text
docs-index: refused, its files differ from the base branch's copy; nothing was run
$ echo $?
1
```

## What it touches

- Reads: the config and the worktree's history.
- Changes, only with `--apply`: whatever the generators write in the worktree, and git's index (the
  generated files are staged).
- Calls: `git`, and the generators' commands (only with `--apply`). No network of its own; a
  generator may have its own.

## Exit codes

`0` every generator ran (or would run) and touched only its generated files; `1` a generator was
refused or touched other files; `2` bad command line; `4` git or a generator failed, the config is
unreadable, or the worktree has uncommitted changes.

## Limits

- `generator_files` must list everything the command runs. A script that imports a module from
  outside those paths runs that module as the branch has it; list it too.
- It runs every configured generator, whether or not the merge touched its inputs. Use `--only` for
  one.
