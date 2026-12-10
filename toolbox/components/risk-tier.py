#!/usr/bin/env python3
"""risk-tier: how much checking a change needs: high or low risk, with the reasons and the rule that
decided it. Rules decide the clear cases; what they cannot decide goes to an optional model call, or
is left "undecided" for a person.

What it does
  Reads a project's risk config (JSON, kept outside any branch a pull request can change):
    {"description": "In words: what is high risk here and why (the model reads this).",
     "high": [{"name": "updater", "why": "replaces the program on users' machines",
               "paths": ["src/update/**", "installer/**"],
               "content": ["(?i)\\bremove_dir_all\\b"],
               "except_paths": ["tests/**"]}],
     "low_paths": ["docs/**", "*.md"],
     "inside": ["OWNER", "MEMBER", "COLLABORATOR"], "trusted_authors": ["dependabot[bot]"],
     "model_command": null,
     "otherwise": "undecided"}
  For each change, in this order:
  1. an author outside the project (GitHub's author association not in "inside", and not a
     "trusted_authors" login) -> high, "outside author";
  2. a changed path matching a "high" area's "paths", or an added or removed line matching one of
     its "content" patterns (context lines do not count) -> high, naming the area, its "why", and
     the path or pattern that hit; files matching the area's "except_paths" (tests, say, whose
     test server binds a port and whose temporary files are removed) are not judged by that area;
  3. every changed path inside "low_paths" -> low, "only low-risk paths";
  4. otherwise: with "model_command" (a command list, e.g. ["claude", "-p", "--model", "haiku"]),
     the command gets on standard input the description, the file list and the start of the diff,
     and is asked for one word, HIGH or LOW; its answer decides ("model"). Without it, or when it
     fails or answers anything else: "otherwise" (default "undecided": a person decides).
  One record per change:
    {"number": 123, "sha": null, "tier": "high" | "low" | "undecided", "decided_by": "author" |
     "rule" | "low_paths" | "model" | "otherwise", "reasons": ["..."], "rules_hit": [{"area",
     "path", "pattern"}], "files": 4}
  --format summary (for a replay over many changes): the split, each high one with its reasons,
  and, when the input records carry an outcome-log "outcome", the bad outcomes in each tier.

Why
  A rule by file type or size ("docs are safe", "small is safe") let a one-line change to an update
  path through with the lightest check, and sent big documentation changes through the heaviest.
  What makes a change risky is what it can break: the projects' own list of dangerous areas, in
  words and in path and content rules, says it. The rules catch the clear cases cheaply; a model
  call, if wanted, only sees what they could not decide; and a person decides the rest.

Usage
  risk-tier.py 123 --config risk.json                      a pull request (gh: its files and diff)
  risk-tier.py --git origin/main...HEAD --config risk.json --author-association OWNER
  outcome-log.py --since 2026-11-01 | risk-tier.py --records --config risk.json --format summary
                                                           replay: each record's merge commit, by git

Options
  NUMBER ...                 pull requests (their diff through gh; the author from pr-head).
  --git RANGE                a git range in this checkout instead (with --author-association/--author).
  --records                  JSON Lines on standard input, each with "number", "merge_sha" (or "sha")
                             and "author_association"/"author": each judged by its commit's diff.
  --config FILE              the risk config (required).
  --diff-lines N             how many diff lines the model sees (default 300).

Reads: the config; the diffs (gh pr diff, or git in this checkout). Changes nothing.
Calls: gh, git, and the config's model_command when set (never by default).
Exit codes: 0 every change is low, 1 at least one is high, 3 at least one is undecided (none high),
2 bad command line, 4 gh, git or the config failed.
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402
from lib.difflines import changed_lines  # noqa: E402
from lib.pathmatch import matches_any  # noqa: E402

DEFAULTS = {"description": "", "high": [], "low_paths": [], "inside": ["OWNER", "MEMBER", "COLLABORATOR"],
            "trusted_authors": [], "model_command": None, "otherwise": "undecided", "model_timeout": 120}
PROMPT = """You sort code changes by risk for a project. The project describes its high-risk areas:

{description}

Here is a change. Files ({count}):
{files}

The start of its diff:
{diff}

Answer with one word: HIGH if the change touches one of the high-risk areas above in a way that
could break them, else LOW."""


def load_config(path):
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as error:
        raise common.ToolError(f"the risk config {path} could not be read: {error}")
    config = dict(DEFAULTS, **{key: value for key, value in raw.items() if not key.startswith("_")})
    if config["otherwise"] not in ("undecided", "low", "high"):
        raise common.ToolError("\"otherwise\" is undecided, low or high")
    for area in config["high"]:
        area["compiled"] = [re.compile(pattern) for pattern in area.get("content", [])]
    return config


def ask_model(config, files, diff_text, max_lines):
    """HIGH/LOW from the configured command, or None (no command, a failure, another answer)."""
    if not config["model_command"]:
        return None
    prompt = PROMPT.format(description=config["description"] or "(none given)", count=len(files),
                           files="\n".join(files[:200]), diff="\n".join(diff_text.splitlines()[:max_lines]))
    try:
        done = subprocess.run(list(config["model_command"]), input=prompt, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=config["model_timeout"], check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    words = re.findall(r"\b(HIGH|LOW)\b", done.stdout.upper()) if done.returncode == 0 else []
    return words[0].lower() if len(set(words)) == 1 else None


def judge(config, diff_text, association=None, author=None, max_lines=300):
    """The tier record (without number/sha) for one diff."""
    changed = changed_lines(diff_text)
    files = sorted(changed)
    record = {"tier": None, "decided_by": None, "reasons": [], "rules_hit": [], "files": len(files)}
    if author not in config["trusted_authors"] and association is not None and association not in config["inside"]:
        record["reasons"].append(f"outside author ({author or '?'}, {association})")
        record["rules_hit"].append({"area": "outside author", "path": None, "pattern": None})
    for area in config["high"]:
        for path in files:
            hit = None
            if matches_any(path, area.get("except_paths", [])):
                continue   # e.g. tests: a test server's bind or a temporary file's removal
            if matches_any(path, area.get("paths", [])):
                hit = {"area": area["name"], "path": path, "pattern": None}
            else:
                for pattern in area["compiled"]:
                    if any(sign in "+-" and pattern.search(text) for sign, text in changed[path]):
                        hit = {"area": area["name"], "path": path, "pattern": pattern.pattern}
                        break
            if hit:
                record["rules_hit"].append(hit)
                where = hit["path"] + (f" (content {hit['pattern']})" if hit["pattern"] else "")
                record["reasons"].append(f"{area['name']}: {where}" + (f": {area['why']}" if area.get("why") else ""))
                break   # one hit per area is enough to say why
    if record["rules_hit"]:
        outside = record["rules_hit"][0]["area"] == "outside author"
        return dict(record, tier="high", decided_by="author" if outside and len(record["rules_hit"]) == 1 else "rule")
    if files and config["low_paths"] and all(matches_any(path, config["low_paths"]) for path in files):
        return dict(record, tier="low", decided_by="low_paths", reasons=["only low-risk paths"])
    answer = ask_model(config, files, diff_text, max_lines)
    if answer:
        return dict(record, tier=answer, decided_by="model", reasons=[f"model: {answer}"])
    return dict(record, tier=config["otherwise"], decided_by="otherwise",
                reasons=[f"no rule decided it: {config['otherwise']}"])


def pull_inputs(number, repo):
    _, out = common.run_piece("pr-head", [str(number), "--repo", repo])
    head = common.read_records(out.splitlines())[0]
    diff_text = common.run(["gh", "pr", "diff", str(number), "--repo", repo]
                           if repo != common.CURRENT_REPO else ["gh", "pr", "diff", str(number)])
    return head, diff_text


def commit_diff(sha):
    return common.run(["git", "diff", "--no-color", "--no-renames", f"{sha}^", sha])


def summary(records):
    tiers = {}
    for record in records:
        tiers.setdefault(record["tier"], []).append(record)
    total = len(records) or 1
    lines = ["tier       changes  share" + ("   bad outcomes" if any("outcome" in r for r in records) else "")]
    for tier in ("high", "low", "undecided"):
        group = tiers.get(tier, [])
        line = f"{tier:<10} {len(group):>7}  {100 * len(group) / total:4.0f}%"
        if any("outcome" in r for r in records):
            bad = [r for r in group if r.get("bad")]
            line += f"   {len(bad)}" + (f" ({', '.join('#' + str(r['number']) + ' ' + r['outcome'] for r in bad)})"
                                        if bad else "")
        lines.append(line)
    for record in tiers.get("high", []):
        lines.append(f"  high #{record.get('number')}: {'; '.join(record['reasons'])}")
    return "\n".join(lines)


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("numbers", nargs="*", type=int, metavar="NUMBER")
    parser.add_argument("--git", metavar="RANGE")
    parser.add_argument("--records", action="store_true")
    parser.add_argument("--config", required=True, metavar="FILE")
    parser.add_argument("--author-association", metavar="NAME")
    parser.add_argument("--author", metavar="LOGIN")
    parser.add_argument("--diff-lines", type=int, default=300, metavar="N")
    common.add_repo_option(parser)
    parser.add_argument("--format", choices=("jsonl", "text", "summary"), default="jsonl")
    args = parser.parse_args()
    if sum(bool(x) for x in (args.numbers, args.git, args.records)) != 1:
        parser.error("give pull request numbers, --git RANGE or --records (one of them)")
    config = load_config(args.config)
    results = []
    if args.git:
        diff_text = common.run(["git", "diff", "--no-color", "--no-renames", args.git])
        results.append(dict({"number": None, "sha": None},
                            **judge(config, diff_text, args.author_association, args.author, args.diff_lines)))
    for number in args.numbers:
        head, diff_text = pull_inputs(number, args.repo)
        results.append(dict({"number": number, "sha": head["head"]},
                            **judge(config, diff_text, head.get("author_association"), head.get("author"),
                                    args.diff_lines)))
    if args.records:
        for item in common.read_records(sys.stdin):
            sha = item.get("merge_sha") or item.get("sha")
            record = dict({"number": item.get("number"), "sha": sha},
                          **judge(config, commit_diff(sha), item.get("author_association"), item.get("author"),
                                  args.diff_lines))
            for key in ("outcome", "bad", "title"):
                if key in item:
                    record[key] = item[key]
            results.append(record)
    if args.format == "summary":
        print(summary(results))
    for record in results:
        if args.format == "text":
            print(f"#{record['number']} {record['tier'].upper()} ({record['decided_by']}): {'; '.join(record['reasons'])}")
        elif args.format == "jsonl":
            common.write_record(record)
    tiers = {record["tier"] for record in results}
    return common.NO if "high" in tiers else common.NOT_YET if "undecided" in tiers else common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
