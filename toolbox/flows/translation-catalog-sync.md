<sub>[Toolbox](../README.md) › Flows</sub>

# translation-catalog-sync

**After a merge, bring the generated translation catalogs in step: run the project's own generator
from the default branch's copy, report the new untranslated texts of each language, and refuse any
catalog where the run changed a row the reviewers protected. A dry run unless you add `--apply`.**

## Why it exists

Twenty-odd catalogs went stale after almost every merge of a busy night. Regenerating them by hand
was forgotten; when it was not, nobody could say which new texts each language still lacked, and
twice the generator emptied texts a reviewer had just corrected. One flow after each merge
regenerates them the project's own way, lists the gaps per language for the translators, and keeps
the reviewed rows.

It is a flow rather than a recipe because it decides per catalog what to keep and puts back the
ones it may not change; it does not wait or hold a lock (it never merges or pushes).

## What it runs

1. [regenerate-after-merge](../docs/regenerate-after-merge.md): runs the configured generators, only
   when their files are the base branch's own copy, and stages what they write. A dry run says what
   would run. A refused generator stops the flow.
2. [catalog-diff](../docs/catalog-diff.md) `--before HEAD`: each catalog compared with the last
   commit: the new untranslated texts per language, and any protected row whose text changed.
3. With `--apply`, a catalog with a changed protected row is put back as it was at `HEAD`
   (`git restore --source=HEAD --staged --worktree`), and the flow exits `1` so a person fixes the
   generator's source.

The staged catalogs are left for you to commit; nothing is committed or pushed.

## Usage

```text
python toolbox/flows/translation-catalog-sync.py --worktree DIR (--config FILE | --config-from-base PATH) [--base REF] [--only NAME ...] [--log FILE] [--apply]
```

| Option | What it does |
|---|---|
| `--worktree DIR` | The checkout right after the merge, with nothing uncommitted. |
| `--config FILE` / `--config-from-base PATH` | One JSON file with regenerate-after-merge's `generators` and catalog-diff's `catalogs`, `source_language` and `protected`. |
| `--base REF` | The default branch: the generators must match it, and the protected list is read from it. Default `origin/main`. |
| `--only NAME` | Run only this generator (repeat). |
| `--log FILE` | Also append every event to this file (with `--apply`). |
| `--apply` | Run the generators, stage the catalogs, put back the protected ones. |

Events: `generator`, `catalog` (one per catalog, with `new_untranslated`), `protected-changed`,
`restored`, `summary` (new untranslated texts per language).

## Walkthrough

Real runs in a throwaway repository: `tools/gen.py` writes `locales/de.json` and `locales/fr.json`
from `src/keys.txt`; a merged pull request added two keys. The config:

```json
{"generators": [{"name": "catalogs", "command": ["{python}", "tools/gen.py"], "generator_files": ["tools/"],
                 "generator_from": "base", "generated": ["locales/*.json"]}],
 "catalogs": [{"paths": ["locales/*.json"], "format": "json"}],
 "source_language": "en",
 "protected": {"path": "i18n/reviewed.tsv", "format": "language-key"}}
```

The dry run runs nothing:

```text
$ python toolbox/flows/translation-catalog-sync.py --worktree . --config i18n.json --base main
{"time": "2026-12-09T02:27:42Z", "flow": "translation-catalog-sync", "event": "generator", "generator": "catalogs", "action": "would-run", "check": "same-as-base", "changed": [], "unexpected": []}
{"time": "2026-12-09T02:27:42Z", "flow": "translation-catalog-sync", "event": "catalog", "catalog": "locales/de.json", "language": "de", "untranslated": 0, "new_untranslated": []}
{"time": "2026-12-09T02:27:42Z", "flow": "translation-catalog-sync", "event": "catalog", "catalog": "locales/fr.json", "language": "fr", "untranslated": 0, "new_untranslated": []}
{"time": "2026-12-09T02:27:42Z", "flow": "translation-catalog-sync", "event": "summary", "status": "ok", "dry_run": true, "new_untranslated": {"de": 0, "fr": 0}, "catalogs": 2}
```

With `--apply` the generator runs, and each language's new texts are listed:

```text
$ python toolbox/flows/translation-catalog-sync.py --worktree . --config i18n.json --base main --apply
{"time": "2026-12-09T02:27:43Z", "flow": "translation-catalog-sync", "event": "generator", "generator": "catalogs", "action": "ran", "check": "same-as-base", "changed": ["locales/de.json", "locales/fr.json"], "unexpected": []}
{"time": "2026-12-09T02:27:43Z", "flow": "translation-catalog-sync", "event": "catalog", "catalog": "locales/de.json", "language": "de", "untranslated": 2, "new_untranslated": ["export", "import"]}
{"time": "2026-12-09T02:27:43Z", "flow": "translation-catalog-sync", "event": "catalog", "catalog": "locales/fr.json", "language": "fr", "untranslated": 2, "new_untranslated": ["export", "import"]}
{"time": "2026-12-09T02:27:43Z", "flow": "translation-catalog-sync", "event": "summary", "status": "ok", "dry_run": false, "new_untranslated": {"de": 2, "fr": 2}, "catalogs": 2}
$ git status --short
M  locales/de.json
M  locales/fr.json
```

A later merge brings the generator stale wording for `save`. The German row is on the reviewers'
list (`de<TAB>save`), so that catalog is put back; the French one, not protected, stays staged:

```text
$ python toolbox/flows/translation-catalog-sync.py --worktree . --config i18n.json --base main --apply
{"time": "2026-12-09T02:27:44Z", "flow": "translation-catalog-sync", "event": "generator", "generator": "catalogs", "action": "ran", "check": "same-as-base", "changed": ["locales/de.json", "locales/fr.json"], "unexpected": []}
{"time": "2026-12-09T02:27:44Z", "flow": "translation-catalog-sync", "event": "catalog", "catalog": "locales/de.json", "language": "de", "untranslated": 2, "new_untranslated": []}
{"time": "2026-12-09T02:27:44Z", "flow": "translation-catalog-sync", "event": "catalog", "catalog": "locales/fr.json", "language": "fr", "untranslated": 2, "new_untranslated": []}
{"time": "2026-12-09T02:27:44Z", "flow": "translation-catalog-sync", "event": "protected-changed", "catalog": "locales/de.json", "language": "de", "keys": ["save"]}
{"time": "2026-12-09T02:27:44Z", "flow": "translation-catalog-sync", "event": "restored", "catalogs": ["locales/de.json"], "note": "a protected row changed; fix the generator's source"}
{"time": "2026-12-09T02:27:44Z", "flow": "translation-catalog-sync", "event": "summary", "status": "protected-rows", "dry_run": false, "new_untranslated": {"de": 0, "fr": 0}, "catalogs": 2}
$ echo $?
1
$ git status --short
M  locales/fr.json
```

## What it touches

- Reads: the config, the catalogs, the worktree's history.
- Changes, only with `--apply`: what the generators write, git's index, and the catalogs it puts back.
- Calls: regenerate-after-merge and catalog-diff (`git` and the generators through them).

## Exit codes

`0` regenerated (or would be), no protected row touched; `1` a generator was refused or touched other
files, or a protected row changed (that catalog was put back); `2` bad command line; `4` a piece
failed.

## Limits

- A protected row puts back the whole catalog, not only that row: the catalog's other new texts wait
  until the generator's source is fixed.
- The dry run compares the catalogs as they are, so it reports no new texts; the real numbers come
  after the generator runs.
