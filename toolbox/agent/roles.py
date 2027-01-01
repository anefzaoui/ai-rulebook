"""roles: take on a role of the rulebook (agents/roles/NAME.md) and fill its slots.

The brief is the first text block under "## The prompt" in the role's file, then the first text
block of agents/common.md (skipped when that file is absent) and of agents/voice.md. Its {NAME}
slots are filled from --slots FILE.json and --slot NAME=VALUE (the later wins), once: a value is
never read as a slot. It refuses to start while any slot is unfilled. A role never grants a
permission: the tools come only from the --allow-* flags.

Which {NAME}s are slots: when the row has a slot table ("## What the coordinator fills in", or the
coordinator row's own "## What the coordinator works from"), only the names that table lists. Any
other {CAPS} text in the brief stays as it is: a row may name another row's slots in its prose (a
coordinator writing briefs for others, say), and common.md or voice.md may quote one; filling those,
or refusing to start until they are filled, would rewrite the rules the row gives. A row without
such a table keeps the older rule: every {NAME} in the brief is a slot.
"""
import json
import os
import re

from safety import Usage, hidden_character

SLOT = re.compile(r"\{([A-Z][A-Z0-9_]*)\}")  # a row's slot: {GOAL}, {DONE_WHEN}
SLOT_TABLES = ("## What the coordinator fills in", "## What the coordinator works from")


def read_text(path, option):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError as error:
        raise Usage(f"{option} {path} could not be read ({error.strerror})")


def first_text_block(path, under=None):
    """The first ```text block of a Markdown file (after the line `under`, when given), or None."""
    text = read_text(path, "the rulebook file")
    if under is not None:
        text = text.split("\n" + under + "\n", 1)[1] if "\n" + under + "\n" in text else ""
    match = re.search(r"^```text\n(.*?)^```", text, re.S | re.M)
    return match.group(1).rstrip() if match else None


def list_roles(rulebook):
    """Print each role's name and its one-line purpose (the "> " line under its title)."""
    folder = os.path.join(rulebook, "agents", "roles")
    if not os.path.isdir(folder):
        raise Usage(f"no agents/roles folder in {rulebook}")
    for name in sorted(os.listdir(folder)):
        if name.endswith(".md") and not name.startswith("_"):
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                purpose = next((line[2:].strip() for line in handle if line.startswith("> ")), "")
            print(f"{name[:-3]:<22} {purpose}")


def load_slots(slots_file, pairs):
    """The slot values from the JSON file and then the NAME=VALUE pairs, each checked."""
    slots = {}
    if slots_file:
        try:
            slots = json.loads(read_text(slots_file, "--slots"))
        except ValueError:
            raise Usage("--slots is not valid JSON")
        if not isinstance(slots, dict):
            raise Usage("--slots must hold one JSON object of names and values")
    for pair in pairs:
        name, equals, value = pair.partition("=")
        if not equals:
            raise Usage(f"--slot {name}: write it as NAME=VALUE")
        slots[name] = value
    for name, value in slots.items():
        if not SLOT.fullmatch("{" + str(name) + "}") or not isinstance(value, str):
            raise Usage(f"slot {name}: names are capitals, digits and _, values are text")
        bad = hidden_character(value, allowed="\n\t")  # any other one could hide text from a reader
        if bad:
            raise Usage(f"slot {name}: the value holds a control or invisible character (U+{ord(bad):04X})")
    return slots


def listed_slots(row):
    """The slot names in the row's slot table (its "| `{NAME}` | ..." lines), or None when the row
    has no such table: then every {NAME} of the brief is a slot."""
    text = read_text(row, "the rulebook file")
    for heading in SLOT_TABLES:
        if "\n" + heading + "\n" in text:
            section = text.split("\n" + heading + "\n", 1)[1].split("\n## ", 1)[0]
            names = {name for line in section.splitlines() if line.lstrip().startswith("|")
                     for name in SLOT.findall(line)}
            if names:  # a heading over a text block and no table lists nothing
                return names
    return None


def role_brief(rulebook, role, slots_file=None, pairs=()):
    """The role's prompt, then common.md's and voice.md's when present, with every slot filled."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", role):
        raise Usage(f"--role {role}: a role's name is lower case letters, digits and -")
    agents = os.path.join(rulebook, "agents")
    row = os.path.join(agents, "roles", role + ".md")
    if not os.path.isfile(row):
        raise Usage(f"there is no role named {role} in {rulebook} (see --list-roles)")
    blocks = [first_text_block(row, "## The prompt")]
    if blocks[0] is None:
        raise Usage(f"{role}.md has no text block under '## The prompt'")
    for extra in ("common.md", "voice.md"):
        if os.path.isfile(os.path.join(agents, extra)):
            blocks.append(first_text_block(os.path.join(agents, extra)))
    text = "\n\n".join(block for block in blocks if block)
    slots = load_slots(slots_file, pairs)
    listed = listed_slots(row)
    wanted = set(SLOT.findall(text)) if listed is None else set(SLOT.findall(text)) & listed
    unfilled = sorted(wanted - set(slots))
    if unfilled:
        raise Usage("unfilled slots: " + ", ".join("{" + name + "}" for name in unfilled)
                    + " (fill them with --slot NAME=VALUE or --slots FILE)")
    # One pass: a value is never read as a slot, and a {NAME} that is not a slot stays as written.
    return SLOT.sub(lambda match: slots[match.group(1)] if match.group(1) in wanted else match.group(0), text)
