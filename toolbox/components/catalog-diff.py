#!/usr/bin/env python3
"""catalog-diff: what changed in translation catalogs between a commit and the worktree: the texts
that became untranslated, per language, and any change to a row a reviewer protected.

What it does
  Reads the catalogs the config lists, as they are in --worktree and as they were at --before
  (default HEAD, the last commit), and compares them key by key. For each catalog:
    {"catalog": "locales/de.json", "language": "de", "keys": 120, "untranslated": 7,
     "new_untranslated": ["menu.export", ...], "protected_changed": []}
  - new_untranslated: keys untranslated now that were translated, or did not exist, before.
  - protected_changed: keys on the reviewers' protected list whose text is different now (or gone).
  The config (JSON; the same file can hold regenerate-after-merge's "generators"):
    {"catalogs": [{"paths": ["locales/*.json"], "format": "json", "language": "stem"},
                  {"paths": ["po/*.po"], "format": "po"}],
     "source_language": "en",
     "protected": {"path": "i18n/reviewed.tsv", "format": "language-key"}}
  Formats: "json" (an object of key to text; nested objects become "a.b" keys; "" or null is
  untranslated), "po" (gettext: an empty msgstr, or a "fuzzy" flag, is untranslated; msgctxt
  becomes "context|key"), "tsv" (KEY<TAB>TEXT lines; an empty TEXT is untranslated; # comments).
  "language" is "stem" (the file name without its extension; the default) or a regular expression
  whose first group is the language, matched against the path ("po/([^/]+)/"). The catalog of
  "source_language" is skipped: it is the source, not a translation.
  The protected list is read from the base branch (--base), never from the worktree, in one of
  three formats: "language-key" (LANGUAGE<TAB>KEY per line, "*" for every language), "key" (one
  KEY per line, every language) or "json" ({"de": ["key", ...], "*": [...]}).

Why
  After every merge of a long night, a generator rewrote twenty catalogs. Twice it emptied texts a
  reviewer had just corrected by hand (the generator's source still had the old wording), and
  nobody knew which new texts each language still lacked until a translator asked. Comparing each
  catalog with the last commit answers both, and a protected row that changed is a refusal, not a
  line in a log.

Usage
  catalog-diff.py --worktree . --config ~/i18n.json                     against HEAD
  catalog-diff.py --worktree . --config-from-base tools/i18n.json --base origin/main --format text
  catalog-diff.py --worktree . --config ~/i18n.json --before HEAD~3

Options
  --worktree DIR    the checkout (required).
  --config FILE | --config-from-base PATH   the config (one is required).
  --base REF        the branch the protected list (and --config-from-base) is read from
                    (default: origin/main).
  --before REF      the commit to compare with (default: HEAD).

Reads: the catalogs (worktree and git), the config and the protected list. Changes nothing.
Calls: git. No network.
Exit codes: 0 no protected row changed; 1 a protected row changed (the records say which); 2 bad
command line; 4 git failed, or the config or a catalog is unreadable.
"""
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import basefile, common  # noqa: E402
from lib.pathmatch import matches_any  # noqa: E402

UNTRANSLATED = None  # how every format marks a key with no translation, once parsed


def git(worktree, *args, allowed_codes=(0,)):
    return common.run(["git", "-C", worktree] + list(args), allowed_codes=allowed_codes)


# --- the three formats: text in, {key: text or UNTRANSLATED} out -------------------------------

def parse_json(text):
    flat = {}

    def walk(prefix, value):
        if isinstance(value, dict):
            for key, inner in value.items():
                walk(f"{prefix}.{key}" if prefix else key, inner)
        else:
            flat[prefix] = value if value not in ("", None) else UNTRANSLATED
    walk("", json.loads(text) if text.strip() else {})
    return flat


PO_STRING = re.compile(r'^(msgctxt|msgid|msgid_plural|msgstr(?:\[\d+\])?)\s+"(.*)"\s*$')
PO_CONTINUATION = re.compile(r'^"(.*)"\s*$')


def po_unescape(text):
    return text.replace('\\"', '"').replace("\\n", "\n").replace("\\t", "\t").replace("\\\\", "\\")


def parse_po(text):
    """gettext catalog: one entry per blank-line-separated block; the header (msgid "") is skipped."""
    result = {}
    for block in re.split(r"\n\s*\n", text):
        fields, fuzzy, last = {}, False, None
        for line in block.splitlines():
            if line.startswith("#,") and "fuzzy" in line:
                fuzzy = True
            elif PO_STRING.match(line):
                last, value = PO_STRING.match(line).groups()
                fields[last] = po_unescape(value)
            elif PO_CONTINUATION.match(line) and last:
                fields[last] += po_unescape(PO_CONTINUATION.match(line).group(1))
        if not fields.get("msgid"):
            continue
        key = f"{fields['msgctxt']}|{fields['msgid']}" if "msgctxt" in fields else fields["msgid"]
        texts = [value for name, value in sorted(fields.items()) if name.startswith("msgstr")]
        result[key] = UNTRANSLATED if fuzzy or not any(texts) else "\0".join(texts)
    return result


def parse_tsv(text):
    result = {}
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        key, _, value = line.partition("\t")
        result[key] = value if value.strip() else UNTRANSLATED
    return result


PARSERS = {"json": parse_json, "po": parse_po, "tsv": parse_tsv}


# --- the config, the catalogs, the protected list ---------------------------------------------

def load_config(args, worktree):
    text, where = basefile.read(args, "config", folder=worktree)
    try:
        config = json.loads(text)
        for entry in config["catalogs"]:
            if entry["format"] not in PARSERS or not entry["paths"]:
                raise ValueError(f"catalog entry {entry}: format must be one of {sorted(PARSERS)}, with paths")
    except (ValueError, KeyError, TypeError) as error:
        raise common.ToolError(f"the config ({where}) could not be read: {error}")
    return config


def language_of(path, entry):
    rule = entry.get("language", "stem")
    if rule == "stem":
        return os.path.splitext(os.path.basename(path))[0]
    match = re.search(rule, path)
    return match.group(1) if match else None


def catalog_paths(worktree, before, entry):
    """Every path of this entry's catalogs, in the worktree now or in the commit before."""
    now = set()
    for pattern in entry["paths"]:
        for full in glob.glob(os.path.join(worktree, pattern), recursive=True):
            now.add(os.path.relpath(full, worktree).replace("\\", "/"))
    then = {path for path in git(worktree, "ls-tree", "-r", "--name-only", before).splitlines()
            if matches_any(path, entry["paths"])}
    return sorted(now | then)


def read_catalog(worktree, before, path, parse):
    """(the catalog at `before`, the catalog now); a missing file is an empty catalog."""
    try:
        old_text = git(worktree, "show", f"{before}:{path}", allowed_codes=(0, 128))
        old = parse(old_text)
        full = os.path.join(worktree, path)
        new = {}
        if os.path.exists(full):
            with open(full, encoding="utf-8") as handle:
                new = parse(handle.read())
    except ValueError as error:
        raise common.ToolError(f"{path} could not be read: {error}")
    return old, new


def load_protected(args, worktree, config):
    """{language or "*": set of keys} from the base branch's copy of the protected list."""
    spec = config.get("protected")
    if not spec:
        return {}
    text = basefile.read_from_git(args.base, spec["path"], worktree)
    kind, protected = spec.get("format", "language-key"), {}
    if kind == "json":
        return {language: set(keys) for language, keys in json.loads(text).items()}
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        language, key = line.split("\t", 1) if kind == "language-key" else ("*", line)
        protected.setdefault(language.strip(), set()).add(key.strip())
    return protected


def compare(path, language, old, new, protected):
    guarded = protected.get(language, set()) | protected.get("*", set())
    # New untranslated: untranslated now, and either new or translated before.
    newly = [key for key, value in new.items()
             if value is UNTRANSLATED and (key not in old or old[key] is not UNTRANSLATED)]
    changed = [key for key in sorted(guarded) if key in old and old.get(key) != new.get(key)]
    return {"catalog": path, "language": language, "keys": len(new),
            "untranslated": sum(value is UNTRANSLATED for value in new.values()),
            "new_untranslated": sorted(newly), "protected_changed": changed}


def catalog_records(args):
    worktree = os.path.abspath(args.worktree)
    config = load_config(args, worktree)
    protected = load_protected(args, worktree, config)
    for entry in config["catalogs"]:
        for path in catalog_paths(worktree, args.before, entry):
            language = language_of(path, entry)
            if language is None or language == config.get("source_language"):
                continue
            old, new = read_catalog(worktree, args.before, path, PARSERS[entry["format"]])
            yield compare(path, language, old, new, protected)


def as_text(record):
    line = (f"{record['language']} ({record['catalog']}): {record['untranslated']} of {record['keys']} "
            f"untranslated, {len(record['new_untranslated'])} new")
    if record["new_untranslated"]:
        line += ": " + ", ".join(record["new_untranslated"][:10]) + (" ..." if len(record["new_untranslated"]) > 10 else "")
    if record["protected_changed"]:
        line += f"\n  PROTECTED rows changed: {', '.join(record['protected_changed'])}"
    return line


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("--worktree", required=True, metavar="DIR")
    basefile.add_options(parser, "config", "the catalogs config (JSON)")
    parser.add_argument("--base", default="origin/main", metavar="REF")
    parser.add_argument("--before", default="HEAD", metavar="REF")
    common.add_format_option(parser)
    args = parser.parse_args()
    if not (args.config or args.config_from_base):
        parser.error("give --config FILE or --config-from-base PATH")
    status = common.OK
    for record in catalog_records(args):
        if record["protected_changed"]:
            status = common.NO
        if args.format == "text":
            print(as_text(record))
        else:
            common.write_record(record)
    return status


if __name__ == "__main__":
    common.main_wrapper(main)
