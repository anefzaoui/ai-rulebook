# Review instructions

Failure in this repository means [the worst thing a bug can cause here, like "a user's files are
deleted" or "someone sees another user's data"]. A bug that can cause it is always important.

- A claim about behaviour needs a file and a line as evidence.
- If a bug is part of a pattern, say so once, with every place, so every case gets fixed.
- A change that edits a file that decides what passes (tests it was meant to pass, scripts/check.sh,
  CI, hooks, settings, this file) is reviewed strictly: a weaker test is an important finding.
- A change a user meets needs a check from outside (a real run, an end-to-end test); unit tests
  alone are a finding.
- When [this part] changes, check [what broke there last time].
- Skip lockfiles, generated code, and what CI already checks.
- Style and naming are nits: five at most, never blocking.
- A later round reviews only what changed since the last reviewed commit.
