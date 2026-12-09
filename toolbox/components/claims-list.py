#!/usr/bin/env python3
"""claims-list: turn a pull request's description into a numbered list of the things it claims, as a
checklist with a PASS / FAIL / NOT CHECKED slot for whoever verifies them.

What it does
  Reads the description, drops what is not the author's prose (code blocks, HTML comments, images,
  headings), splits the rest into sentences, and keeps every sentence that claims something: one
  with a number in it ("2x faster", "on 3 systems"), or with a word that states a result or a
  behaviour ("fixes", "works", "now", "no longer", "tested", "also works on", ...). A table row
  with a number counts as one sentence. Questions and greetings are left out. With --all every
  sentence is listed. --format text prints the checklist to fill in:

    # Claims to verify: pull request #123
    Head: <the commit the claims are about>
    This list has 2 claims. Write PASS, FAIL or NOT CHECKED after each "Result:"; a FAIL or
    NOT CHECKED needs a "Reason:".

    1. Downloads resume after a restart.
       - Result:
       - Reason:

  claims-check reads the filled list back and refuses an incomplete one.

Why
  A pull request said "also works on Linux and macOS" and "about 30 % less memory". The verifier
  checked the feature itself on one system, wrote "Verified: works", and both claims were merged
  unchecked, until a user found the first one false. Each sentence that claims something gets its
  own line and its own answer, so "not checked" is written down instead of passed over.

Usage
  claims-list.py 123 --format text > claims-123.md        then fill in each Result
  claims-list.py --body-file body.md --head <SHA> --format text
  claims-list.py 123                                      one record per claim: {"n", "claim"}

Reads: the description and head commit (through gh), or a file. Changes nothing.
Calls: gh, for a pull request number.
Exit codes: 0 done (also when nothing claims anything: the list then says so), 2 bad command line,
4 gh failed or the file is unreadable.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import basefile, common  # noqa: E402

FENCED_CODE = re.compile(r"^\s*(```|~~~).*?^\s*\1\s*$", re.DOTALL | re.MULTILINE)
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)|<img\b[^>]*>", re.IGNORECASE)
LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")  # keep a link's words, drop its address
LIST_MARK = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?")
TABLE_RULE = re.compile(r"^\s*\|?[\s:|-]+\|[\s:|-]*$")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")

# Words that state a result or a behaviour. Broad on purpose: listing one sentence too many costs
# the verifier a "NOT CHECKED: not a claim"; missing one lets it go unchecked.
CLAIM_WORDS = re.compile(
    r"\b(works?|worked|working|fix(es|ed)?|add(s|ed)?|remov(e|es|ed)|support(s|ed)?|now|no longer|never|"
    r"always|pass(es|ed)?|tested|verified|checked|runs?|ran|shows?|shown|keeps?|kept|makes?|"
    r"faster|slower|smaller|larger|less|more|fewer|reduc(e|es|ed)|increas(e|es|ed)|handles?|handled|"
    r"prevents?|prevented|saves?|saved|uses?|used|renders?|opens?|closes?|starts?|stops?|resumes?|"
    r"compatible|unchanged|same|breaks?|broken|improv(e|es|ed)|updat(e|es|ed)|chang(e|es|ed)|"
    r"mov(e|es|ed)|renamed?|replac(e|es|ed)|behaves?|matches|avoids?|ensures?|should|will|can|"
    r"also|only|all|every|both|on (windows|linux|macos|android|ios))\b", re.IGNORECASE)
NOT_A_CLAIM = re.compile(r"^(thanks|thank you|hi|hello|cc\b|see\b)", re.IGNORECASE)
MIN_WORDS = 3


def prose_blocks(body):
    """The description's text as paragraphs, list items and table rows, without markup."""
    body = FENCED_CODE.sub("", HTML_COMMENT.sub("", body or ""))
    body = LINK.sub(r"\1", IMAGE.sub("", body))
    blocks, paragraph = [], []
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or TABLE_RULE.match(stripped):
            blocks.append(" ".join(paragraph))
            paragraph = []
        elif stripped.startswith("|"):
            blocks.append(" ".join(paragraph))
            blocks.append("; ".join(cell.strip() for cell in stripped.strip("|").split("|") if cell.strip()))
            paragraph = []
        elif LIST_MARK.match(line):
            blocks.append(" ".join(paragraph))
            paragraph = [LIST_MARK.sub("", line).strip()]
        else:
            paragraph.append(stripped)
    blocks.append(" ".join(paragraph))
    return [block.replace("**", "").replace("`", "").strip() for block in blocks if block.strip()]


def is_claim(sentence):
    if sentence.endswith("?") or NOT_A_CLAIM.match(sentence) or len(sentence.split()) < MIN_WORDS:
        return False
    return bool(re.search(r"\d", sentence) or CLAIM_WORDS.search(sentence))


def claims_of(body, every_sentence=False):
    """The claims, in the order the description makes them."""
    claims = []
    for block in prose_blocks(body):
        for sentence in SENTENCE_END.split(block):
            sentence = sentence.strip()
            if sentence and (every_sentence or is_claim(sentence)):
                claims.append(sentence)
    return claims


def checklist(claims, title, head):
    lines = [f"# Claims to verify: {title}"]
    if head:
        lines.append(f"Head: {head}")
    noun = "claim" if len(claims) == 1 else "claims"
    lines += [f"This list has {len(claims)} {noun}. Write PASS, FAIL or NOT CHECKED after each \"Result:\"; "
              "a FAIL or NOT CHECKED needs a \"Reason:\".", ""]
    if not claims:
        lines.append("(The description claims nothing this piece can find: read it yourself.)")
    for number, claim in enumerate(claims, start=1):
        lines += [f"{number}. {claim}", "   - Result:", "   - Reason:", ""]
    return "\n".join(lines).rstrip() + "\n"


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("number", nargs="?", type=int, help="the pull request number")
    parser.add_argument("--body-file", metavar="FILE", help="read the description from this file instead")
    parser.add_argument("--head", metavar="SHA", help="the commit the claims are about (default: the pull request's head)")
    parser.add_argument("--all", action="store_true", help="list every sentence, not only the ones that claim something")
    common.add_repo_option(parser)
    common.add_format_option(parser)
    args = parser.parse_args()
    if (args.number is None) == (args.body_file is None):
        parser.error("give a pull request NUMBER or --body-file FILE")
    if args.number is not None:
        pull = common.gh_api(f"repos/{args.repo}/pulls/{args.number}") or {}
        body, head, title = pull.get("body") or "", args.head or pull["head"]["sha"], f"pull request #{args.number}"
    else:
        body, head, title = basefile.read_trusted_file(args.body_file), args.head, os.path.basename(args.body_file)
    claims = claims_of(body, args.all)
    if args.format == "text":
        sys.stdout.write(checklist(claims, title, head))
    else:
        for number, claim in enumerate(claims, start=1):
            common.write_record({"n": number, "claim": claim})
    return common.OK


if __name__ == "__main__":
    common.main_wrapper(main)
