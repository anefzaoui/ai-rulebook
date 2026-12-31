<sub>[Toolbox](../README.md) › Review</sub>

# field-parity

**Checks that translations keep the base file's fields: the same links, dates, images and
shortcodes, the same number of times and in the same order, and no banned character, with the line
and column of each difference.**

## Why it exists

Translation briefs for a multilingual site repeated the same checks by hand in their "done when":
identical slugs, dates, images and URL sets in the same order, the same shortcodes, no banned
characters. Dash scans of themes and articles (an em dash the style forbids) were run again and
again. Translations into Arabic and French had to keep markup and links identical while every word
around them changed, and a reviewer reading two languages side by side misses a link that moved or a
date that changed by one digit. A regex per field, compared in order, does not.

## Usage

```text
python toolbox/components/field-parity.py BASE TRANSLATION [TRANSLATION ...] [--config FILE]
    [--banned CHARS] [--same-count-of REGEX ...] [--format jsonl|text]
```

| Option | What it does |
|---|---|
| `BASE` | The file the others are translations of. Any UTF-8 text: HTML, PHP arrays, Markdown, JSON. |
| `TRANSLATION ...` | One or more translations, each compared with the base. |
| `--config FILE` | The fields: a JSON object of names and regexes (below). |
| `--banned CHARS` | Each character of CHARS is reported wherever it appears, in the base too. The record names it (`U+2014 EM DASH`), never prints it. |
| `--same-count-of REGEX` | Each translation must match REGEX as often as the base: paragraphs, headings, list items, `=>` in a PHP array (can repeat). Fewer is `missing`, more is `extra`. |
| `--format` | `jsonl` (default): every record. `text`: a line per difference, then a summary. |

At least one of `--config`, `--banned` and `--same-count-of` is needed.

The config, for example (the test fixture,
[fields.json](../tests/fixtures/field-parity/fields.json)):

```json
{
  "slugs": "href=\"(/[^\"]*)\"",
  "urls": "href=\"(https?://[^\"]+)\"",
  "dates": "\\d{4}-\\d{2}-\\d{2}",
  "images": "src=\"([^\"]+\\.(?:webp|jpg|png))\"",
  "shortcodes": "\\[[a-z_]+[^\\]]*\\]"
}
```

A field's value is its regex's first group when it has one (the path inside `href="..."`), else the
whole match (a date, a shortcode). For each translation and field, the values are compared with the
base's, in order:

| Verdict | Meaning |
|---|---|
| `missing` | A value of the base is not in the translation, or not as often. One record per missing occurrence, at its place in the base. |
| `extra` | The translation holds a value the base does not (or more often). One record per occurrence, at its place in the translation. |
| `order` | The values both hold are in another order. One record, at the first place they part. |
| `ok` | The same values, the same number of times, in the same order. |

A changed value (a date off by a month) shows as one `missing` and one `extra` at the same place.

Each record: `file`, `field` (a config name, `banned`, or `count of REGEX`), `verdict`, `base` and
`seen` (the values, `null` on the side that has none; for `ok` and the counts, the number of matches
on each side), `base_at` and `seen_at` (`LINE:COLUMN`, 1-based, counted in characters).

## Examples

Real output on the test fixtures (`toolbox/tests/fixtures/field-parity/`, a made-up workshop's
"about" page in English, French and Arabic):

```text
$ cd toolbox/tests/fixtures/field-parity
$ python3 -I ../../../components/field-parity.py about.en.html about.fr.html about.ar.html --config fields.json --banned $'—' --same-count-of '<p>' --format text
order    about.fr.html  images  base /media/workshop-front.webp (4:13)  seen /media/bench.jpg (4:13)
extra    about.fr.html  banned  base -  seen U+2014 EM DASH (5:30)
missing  about.ar.html  slugs  base /team/ (6:66)  seen -
missing  about.ar.html  dates  base 2026-11-02 (3:36)  seen -
extra    about.ar.html  dates  base -  seen 2026-12-02 (3:36)
5 difference(s) in 2 of 3 file(s); 11 of 15 check(s) ok
$ echo $?
1
```

Read it from the top: the French page shows the two images the other way round and has an em dash
on line 5; the Arabic page dropped the link to `/team/` and changed the "updated" date. The links to
`/services/`, `/contact/` and `https://example.org/map`, the gallery and newsletter shortcodes and
the three paragraphs are the same everywhere.

The records, without the `ok` ones:

```text
$ python3 -I ../../../components/field-parity.py about.en.html about.ar.html --config fields.json | grep -v '"ok"'
{"file": "about.ar.html", "field": "slugs", "verdict": "missing", "base": "/team/", "seen": null, "base_at": "6:66", "seen_at": null}
{"file": "about.ar.html", "field": "dates", "verdict": "missing", "base": "2026-11-02", "seen": null, "base_at": "3:36", "seen_at": null}
{"file": "about.ar.html", "field": "dates", "verdict": "extra", "base": null, "seen": "2026-12-02", "base_at": null, "seen_at": "3:36"}
```

A dash scan alone, em and en dash, no config:

```text
$ python3 -I ../../../components/field-parity.py about.en.html about.fr.html --banned $'—–' --format text
extra    about.fr.html  banned  base -  seen U+2014 EM DASH (5:30)
1 difference(s) in 1 of 2 file(s); 1 of 2 check(s) ok
```

`$'—'` is the shell's way (bash, zsh) of writing the character; pasting it works as well.

## What it touches

- Reads: the files and the config.
- Changes: nothing. Calls: nothing. No network.

## Exit codes

`0` every field equal and no banned character, `1` any difference, `2` bad command line (nothing to
compare, no translation, a bad `--same-count-of` regex), `4` a file or the config could not be read:
not UTF-8, missing, a config that is not a JSON object of regexes, or a bad regex in it.

## Limits

- It compares what the regexes catch, nothing more. A link written another way (single quotes,
  `href=/x/` without quotes) is not a match: write the regex for the markup you have, and test it on
  the base first (every field should have a non-zero count in its `ok` record).
- A text that is meant to differ (a localized slug like `/fr/equipe/`) is a difference here: give
  such pages their own field, or compare the parts that must stay the same.
- Columns count characters, not bytes or screen cells; a right-to-left line still counts from its
  first character in the file.
