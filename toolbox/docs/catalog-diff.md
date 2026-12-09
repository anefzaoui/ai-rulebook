<sub>[Toolbox](../README.md) › Git</sub>

# catalog-diff

**What changed in translation catalogs between a commit and the worktree: the texts that became
untranslated, per language, and any change to a row a reviewer protected.**

## Why it exists

After every merge of a long night, a generator rewrote twenty catalogs. Twice it emptied texts a
reviewer had just corrected by hand (the generator's source still had the old wording), and nobody
knew which new texts each language still lacked until a translator asked. Comparing each catalog with
the last commit answers both, and a protected row that changed is a refusal, not a line in a log.
The [translation-catalog-sync](../flows/translation-catalog-sync.md) flow runs it after the
generators.

## Usage

```text
python toolbox/components/catalog-diff.py --worktree DIR (--config FILE | --config-from-base PATH) [--base REF] [--before REF] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `--worktree DIR` | The checkout. |
| `--config FILE` / `--config-from-base PATH` | The catalogs config (below), from a trusted file or the base branch. |
| `--base REF` | The branch the protected list (and `--config-from-base`) is read from. Default `origin/main`. |
| `--before REF` | The commit to compare with. Default `HEAD`: the worktree's uncommitted (or staged) changes. |

The config (the same file can hold [regenerate-after-merge](regenerate-after-merge.md)'s
`generators`):

```json
{"catalogs": [{"paths": ["locales/*.json"], "format": "json", "language": "stem"},
              {"paths": ["po/*/messages.po"], "format": "po", "language": "^po/([^/]+)/"}],
 "source_language": "en",
 "protected": {"path": "i18n/reviewed.tsv", "format": "language-key"}}
```

| Key | Meaning |
|---|---|
| `paths` | The catalog files, as patterns. |
| `format` | `json`: an object of key to text (nested objects become `a.b` keys; `""` or `null` is untranslated). `po`: gettext (an empty `msgstr`, or a `fuzzy` flag, is untranslated; `msgctxt` makes the key `context\|id`). `tsv`: `KEY<TAB>TEXT` lines, `#` comments (an empty `TEXT` is untranslated). |
| `language` | `stem` (default: the file name without its extension) or a regular expression whose first group is the language. |
| `source_language` | Its catalog is the source, not a translation: skipped. |
| `protected` | The reviewers' list, always read from `--base`, never from the worktree: `language-key` (`LANGUAGE<TAB>KEY` lines; `*` for every language), `key` (one key per line, every language) or `json` (`{"de": ["key"], "*": [...]}`). |

One record per catalog: `catalog`, `language`, `keys`, `untranslated`, `new_untranslated` (keys
untranslated now that were translated, or did not exist, at `--before`), `protected_changed` (keys
on the protected list whose text changed or is gone).

## Examples

Real runs in a throwaway repository after its generator added two keys (`export`, `import`) to the
German and French catalogs; `i18n/reviewed.tsv` protects `de<TAB>save`:

```text
$ python toolbox/components/catalog-diff.py --worktree . --config i18n.json --base main --format text
de (locales/de.json): 2 of 4 untranslated, 2 new: export, import
fr (locales/fr.json): 2 of 4 untranslated, 2 new: export, import
```

When a later run rewrote the protected German `save` row, the flow reported it through this piece and
put the catalog back; see [translation-catalog-sync](../flows/translation-catalog-sync.md).

## What it touches

- Reads: the catalogs (in the worktree and through `git show`), the config and the protected list.
- Changes nothing.
- Calls: `git`. No network.

## Exit codes

`0` no protected row changed; `1` a protected row changed (the records say which); `2` bad command
line; `4` `git` failed, or the config or a catalog is unreadable.

## Limits

- Three formats. Another format (Android XML, XLIFF, Fluent) needs a parser of a few lines in the
  piece.
- A text that is translated but wrong (still the source wording) counts as translated.
