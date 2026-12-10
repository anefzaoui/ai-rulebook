<sub>[Toolbox](../README.md) › CI</sub>

# ci-log-errors

**The error lines of a CI job's log, without the rest of the log.**

## Why it exists

A job log is often tens of thousands of lines. Handing the whole log to a model to "find why it
failed" costs a lot, and the answer tends to follow the first scary line, which is often a harmless
warning. Error lines have known shapes (compiler errors, panics, failed assertions, a test runner's
FAIL lines, GitHub's own `##[error]`). A pattern finds them the same way every time, and the reader
starts from twenty lines instead of twenty thousand.

## Usage

```text
<job records> | python toolbox/components/ci-log-errors.py [--pattern REGEX ...] [--max N] [--repo OWNER/NAME] [--format jsonl|text]
python toolbox/components/ci-log-errors.py --job ID [--job ID ...] [options]
```

| Option | What it does |
|---|---|
| (standard input) | Job records from [ci-failed-jobs](ci-failed-jobs.md). Whole-run records (`"job_id": null`) have no log to read: they are passed on with `"lines": []`, so the next piece still sees them. |
| `--job ID` | A job id instead (repeat for several). |
| `--pattern REGEX` | One more pattern of your own, added to the built-in ones (repeat for several). |
| `--max N` | Keep at most N lines per job (default 20); the first ones are kept. |
| `--repo OWNER/NAME` | The GitHub repository. |
| `--format` | `jsonl` (default): each job record with `"lines": [{"line", "text"}]` added. `text`: a short report. |

Colour codes and GitHub's timestamp prefix are removed from each line; a line is cut at 400
characters.

When every line found is only a generic `Process completed with exit code 1` (or `exited with code
N`), no known error shape matched: the cause is what the step printed just above it. Each such entry
then also gets `"before"`: the step's last meaningful lines (at most 6), from below the step's
`##[group]Run ...` header (its folded command and `env:`) down to the error. Group markers,
`[command]` echoes, git configuration noise, timestamps-only lines, post-job cleanup and stack
frames (`at ...(File.java:12)`, `... 8 more`) are skipped: a dozen frames once filled the window and
hid the message above them (an Android SDK download's `Premature EOF`).
The text format prints them as `(above)` lines over the error line, and
[ci-is-infra](ci-is-infra.md) reads them too.

Built-in patterns: `##[error]`; `error:` and `error[E0308]:` (compilers); `panicked at`, `left:` and
`right:` (Rust); `FAIL`, `FAILED` (test runners); Python tracebacks and `SomethingError:`; Go test
lines (`x_test.go:12:`, `Error Trace:`, `Error:`); `AssertionError`, `assertion failed`; `npm ERR!`;
`fatal:` (git); `exited with code N` and `Process completed with exit code N` (N not 0).

## Examples

Real output from a public repository's failed test job:

```text
$ python toolbox/components/ci-failed-jobs.py --run 47585754134 --repo owner/repo | python toolbox/components/ci-log-errors.py --repo owner/repo --format text --max 10
== Unit and Integration Tests / build (windows-latest) (job 145880247916)
  332: --- FAIL: TestGitSSHRun (2.07s)
  333:     --- FAIL: TestGitSSHRun/sanitizes_unrecognized_executable_name_in_start_error (0.00s)
  334:         gitssh_test.go:221:
  335:             	Error Trace:	D:/a/cli/cli/pkg/cmd/auth/gitssh/gitssh_test.go:221
  336:             	Error:      	"gh auth git-ssh: SSH command executable path cannot be a relative path\n" does not contain "could not start <configured command>: executable not found"
  338:         gitssh_test.go:228:
  339:             	Error Trace:	D:/a/cli/cli/pkg/cmd/auth/gitssh/gitssh_test.go:228
  340:             	Error:      	Not equal:
  351:         gitssh_test.go:232:
  352:             	Error Trace:	D:/a/cli/cli/pkg/cmd/auth/gitssh/gitssh_test.go:232
```

Ten lines out of a log of several thousand, and the failing assertion is in them.

Each error line now carries `location` (from a compiler's `--> path:line:col` arrow, or from the
line itself) and `context`, the lines under it that belong to it (at most 6, trimmed):

```text
{"line": 2675, "text": "error[E0308]: mismatched types", "location": "src/dialog.rs:4902:24",
 "context": ["  --> src/dialog.rs:4902:24", "   |", "4902 |  d.tools = Some((None, None, None));", ...]}
```

A check that prints its own plain message and exits 1 (a real translations job; before, the report
was the `##[error]` line alone):

```text
$ python toolbox/components/ci-log-errors.py --job 148857329202 --repo owner/repo --format text
==  /  (job 148857329202)
  (above) i18n/po/it.po: 1 entr(y/ies) differ from i18n/it.tsv
  (above) i18n/po/ru.po: 9 entr(y/ies) differ from i18n/ru.tsv
  (above) i18n/po/sv.po: 1 entr(y/ies) differ from i18n/sv.tsv
  (above) i18n/po/vi.po: 9 entr(y/ies) differ from i18n/vi.tsv
  (above) the PO files are made from the catalogs: run python tools/i18n/po.py export (or, for Weblate's edits, python tools/i18n/po.py import)
  204: ##[error]Process completed with exit code 1.
```

## What it touches

- Reads: each job's log (`GET repos/OWNER/NAME/actions/jobs/ID/logs`).
- Changes: nothing. Calls: `gh` (with `--allow-escape-sequences`, because logs hold colour codes;
  the piece removes them).

A log holds whatever the job printed. GitHub masks the secrets it was told about, but not values it
never knew were secret. Treat the output as you would treat the log.

## Exit codes

`0` done, `2` bad command line, `4` `gh` failed (an expired log, a job that does not exist, or a `gh`
too old to know `--allow-escape-sequences`).

## Limits

- Patterns, not understanding: an error printed in an unusual shape is missed. Add it with
  `--pattern`, or read the job's log when nothing matched (the text report says so).
- Logs expire with the run's retention period.
