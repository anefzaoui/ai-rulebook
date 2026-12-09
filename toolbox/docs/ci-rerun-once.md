<sub>[Toolbox](../README.md) › CI</sub>

# ci-rerun-once

**Rerun the failed jobs of a run, but only if it was never rerun before. A dry run unless you add
`--apply`.**

## Why it exists

An agent told "get CI green" reran a failing job three times until it passed, and reported green. The
failure was a real race that later hit users. The rule since then: no rerun until green; one rerun of
a clear infrastructure failure, said as such; a second failure is a finding. This piece carries the
"once" in its code: it refuses any run already on its second attempt, so neither a tired person nor
a looping agent can slip past it.

## Usage

```text
python toolbox/components/ci-rerun-once.py --run ID [--run ID ...] [--apply] [--repo OWNER/NAME]
<records with a "run" or "id" field> | python toolbox/components/ci-rerun-once.py [--apply] [--repo OWNER/NAME]
```

| Option | What it does |
|---|---|
| `--run ID` | A run to rerun (repeat for several). Without it, the `"run"` (or `"id"`) field of records on standard input, each run once. |
| `--apply` | Really ask GitHub to rerun the failed jobs. Without it, the piece prints what it would do and changes nothing. |
| `--repo OWNER/NAME` | The GitHub repository. |

A run is accepted when it is completed, did not pass, and is on attempt 1. Anything else is refused
with the reason. Only the failed jobs are rerun, not the whole run.

After a rerun, say so where people read it (the pull request, the merge comment): "one
infrastructure rerun of `<job>`, because `<reason>`".

## Examples

Real dry runs against a public repository (nothing was rerun):

```text
$ python toolbox/components/ci-rerun-once.py --run 47969211039 --repo owner/repo
run 47969211039 (Unit and Integration Tests): would rerun its failed jobs (attempt 2). Add --apply to do it.
$ echo $?
0
$ python toolbox/components/ci-rerun-once.py --run 47973555940 --repo owner/repo
run 47973555940 (Lint): refused, it did not fail (success)
$ echo $?
1
```

A run already on its second attempt gets: `refused, already on attempt 2: a second failure is a
finding, not bad luck`.

## What it touches

- Reads: each run (`GET repos/OWNER/NAME/actions/runs/ID`).
- Changes, only with `--apply`: `POST repos/OWNER/NAME/actions/runs/ID/rerun-failed-jobs` for each
  accepted run. Needs write access to the repository's Actions.
- Calls: `gh`.

## Exit codes

`0` every run was accepted (planned, or rerun with `--apply`), `1` at least one was refused, `2` bad
command line, `4` `gh` failed.

## Limits

- It does not judge whether the failure was infrastructure; [ci-is-infra](ci-is-infra.md) sorts that,
  and a person confirms. This piece only enforces "once".
