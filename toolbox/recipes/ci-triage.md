<sub>[Toolbox](../README.md) › Recipes</sub>

# ci-triage

**Why is CI red on this commit? The verdict, then each failed job with its error lines, sorted into
"looks like infrastructure" and "looks real". Read-only.**

## Why it exists

An agent asked to "fix CI" opened the run page, downloaded three full job logs (tens of thousands of
lines), read them into its context, and spent most of its budget finding the four lines that
mattered. Another agent saw a download cut off halfway, called it a flaky test, and asked for a
rerun; the next time it was a real failure with the same first line, and it was rerun too. Finding
the error lines is mechanical, and so is a first sort by known infrastructure shapes. This recipe
does both, so the reader starts from a short list and decides.

## What it runs

```text
ci-runs-for-commit SHA
   ├─ ci-verdict --format text
   └─ ci-failed-jobs | ci-log-errors | ci-is-infra --format text
```

1. [ci-runs-for-commit](../docs/ci-runs-for-commit.md): the latest run of each workflow on the
   commit.
2. [ci-verdict](../docs/ci-verdict.md): green, red, pending or none, and what failed.
3. [ci-failed-jobs](../docs/ci-failed-jobs.md): each failed job (or the whole run, when a run
   failed before any job started).
4. [ci-log-errors](../docs/ci-log-errors.md): the error lines of each job's log, not the whole log.
5. [ci-is-infra](../docs/ci-is-infra.md): `INFRA` when the lines match a known infrastructure shape
   (a download cut off, a server error, a full disk, a lost runner, a package mirror out of step,
   a crashed Dependabot updater), else `REAL?`.

## Usage

```text
recipes/ci-triage.sh FULL_SHA
REPO=owner/repo recipes/ci-triage.sh FULL_SHA
```

| Setting | What it does |
|---|---|
| `FULL_SHA` | The commit, all 40 characters. |
| `REPO` | `owner/name` (default: the current folder's repository). |

## Walkthrough

A real run on a red commit of a public repository (its name and paths replaced by `owner/repo`, and
tabs in the log shown as spaces):

```text
$ REPO=owner/repo recipes/ci-triage.sh c95a6c6c7182623d859f90903e4a40bd21b964de
== verdict
RED: 4 run(s) on c95a6c6c7182
  failed:  PR Triaging / (the whole run: startup_failure) (run 47585792711)
  failed:  Unit and Integration Tests / build (windows-latest) (run 47585754134)
== each failed job: infrastructure or real?, with its error lines
REAL? PR Triaging / (the whole run: startup_failure): the whole run failed with no job log; read the run page
REAL? Unit and Integration Tests / build (windows-latest): no known infrastructure shape in its error lines
    332: --- FAIL: TestGitSSHRun (2.07s)
    333:     --- FAIL: TestGitSSHRun/sanitizes_unrecognized_executable_name_in_start_error (0.00s)
    334:         gitssh_test.go:221:
    335:                 Error Trace:    D:/a/repo/repo/pkg/cmd/auth/gitssh/gitssh_test.go:221
    336:                 Error:          "gh auth git-ssh: SSH command executable path cannot be a relative path\n" does not contain "could not start <configured command>: executable not found"
    338:         gitssh_test.go:228:
    339:                 Error Trace:    D:/a/repo/repo/pkg/cmd/auth/gitssh/gitssh_test.go:228
    340:                 Error:          Not equal:
    351:         gitssh_test.go:232:
    352:                 Error Trace:    D:/a/repo/repo/pkg/cmd/auth/gitssh/gitssh_test.go:232
    353:                 Error:          []string(nil) does not contain "GH_AUTH_GIT_SSH_ACTIVE=1"
    355: FAIL
    356: FAIL    example.com/owner/repo/pkg/cmd/auth/gitssh    2.162s
    606: FAIL
    607: ##[error]Process completed with exit code 1.
```

What the reader learns, without opening a log: one test fails, on Windows only, and its message says
the command refused a relative path the test expected to be accepted. That is a real failure about
the change, not the runner; a rerun would fail the same way. The other red run is a bot workflow
that never started; whether it matters is a question for its run page, not for the log.

A real run on a pull request's head that two merges broke together (the job and file names are
the project's own; trimmed). Each error keeps the lines under it, so the file and line are there
without pulling the whole log:

```text
$ REPO=owner/repo recipes/ci-triage.sh 05de3c1f90f6...
== verdict
RED: 7 run(s) on 05de3c1f90f6
  failed:  CI / ubuntu-latest (run 48227729394)
  ...
== each failed job: infrastructure or real?, with its error lines
REAL? CI / ubuntu-latest: no known infrastructure shape in its error lines
    2675: error[E0308]: mismatched types
            --> src/dialog.rs:4902:24
             |
        4902 |         d.tools = Some((None, None, None));
             |                   ---- ^^^^^^^^^^^^^^^^^^ expected a tuple with 4 elements, found one with 3 elements
```

A check that prints its own plain message and exits 1 has no known error shape: only
`Process completed with exit code 1` matches. The step's last lines above it are kept, marked
`(above)` (real run; before, each job showed the `##[error]` line alone):

```text
$ REPO=owner/repo recipes/ci-triage.sh f71852e1e0288e883199cb3debf55891441751c3
== verdict
RED: 6 run(s) on f71852e1e028
  failed:  CI / translations (run 48459859827)
  failed:  CI / CI passed (run 48459859827)
== each failed job: infrastructure or real?, with its error lines
REAL? CI / translations: no known infrastructure shape in its error lines
    (above) i18n/po/it.po: 1 entr(y/ies) differ from i18n/it.tsv
    (above) i18n/po/ru.po: 9 entr(y/ies) differ from i18n/ru.tsv
    (above) i18n/po/sv.po: 1 entr(y/ies) differ from i18n/sv.tsv
    (above) i18n/po/vi.po: 9 entr(y/ies) differ from i18n/vi.tsv
    (above) the PO files are made from the catalogs: run python tools/i18n/po.py export (or, for Weblate's edits, python tools/i18n/po.py import)
    204: ##[error]Process completed with exit code 1.
REAL? CI / CI passed: no known infrastructure shape in its error lines
    (above) flaky: skipped
    (above) plan: success
    (above) rust: skipped
    (above) translations: failure
    (above) windows-7: skipped
    (above) windows-link: skipped
    92: ##[error]Process completed with exit code 1.
```

## What it touches

- Reads: the commit's runs, the failed runs' jobs, and each failed job's log (only its error lines
  are kept and printed).
- Changes: nothing. Calls: `gh`, through the pieces.

## Exit codes

`0` done (whatever the verdict: read the output), `2` bad command line, `4` `gh` failed while
listing the runs.

## Limits

- The infrastructure shapes are a first sort, not a ruling. Read the lines before rerunning
  anything; and rerun once at most ([ci-rerun-once](../docs/ci-rerun-once.md) refuses a second
  time).
- The error patterns know common tools (compilers, test runners, the CI's own error lines). A tool
  with its own way of failing may show "(no line matched the error patterns)"; add its shape with
  `ci-log-errors --pattern`.
- GitHub keeps logs for a limited time (90 days by default). An older run shows no lines.
