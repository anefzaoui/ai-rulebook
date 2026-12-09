<sub>[Toolbox](../README.md) › Safety</sub>

# comment-lure-scan

**Flag issue and pull request comments that ask readers to paste and run a command that downloads
and runs code: the "paste this to fix it" lure. Only reports; never deletes, hides or answers.**

## Why it exists

An automatic crash report was answered 96 seconds after it was filed, by a two-week-old account:
"paste this PowerShell to fix the freeze", a command that downloads a script and runs it. People who
file crash reports are exactly the ones who will try a fix. A maintainer should see such a comment
before a user runs it. This piece finds them; a person decides what to do (hide, report, warn),
because a false alarm must never silence a real helper.

## Usage

```text
python toolbox/components/comment-lure-scan.py --issue NUMBER  [--trust LOGIN ...] [--no-account-age] [--repo OWNER/NAME] [--format jsonl|text]
python toolbox/components/comment-lure-scan.py --since TIME    [options]
python toolbox/components/comment-lure-scan.py --file FILE     [options]
```

| Option | What it does |
|---|---|
| `--issue NUMBER` | The comments of one issue or pull request (its conversation, not review comments on lines). |
| `--since TIME` | Every issue and pull request comment of the repository created or edited since then, ISO 8601 (`2026-01-01T00:00:00Z`). |
| `--file FILE` | Comments saved as JSON: a list, or JSON Lines; `-` reads standard input. Same shape as GitHub's API. |
| `--trust LOGIN` | Skip this account's comments (repeat), for example your own. |
| `--no-account-age` | Do not look up the authors' accounts. |

The rules (a comment is flagged when every pattern of a rule is found in it):

| Rule | Looks for |
|---|---|
| `powershell-download-run` | `iex` / `Invoke-Expression` together with `irm`, `iwr`, `Invoke-RestMethod`, `Invoke-WebRequest`, `DownloadString`, `DownloadFile`, `Net.WebClient`, `Start-BitsTransfer`. |
| `pipe-to-shell` | `curl` or `wget` piped into a shell or interpreter (`| sh`, `| sudo bash`, `| python` ...). |
| `shell-runs-download` | A shell given a download to run: `bash <(curl ...)`, `sh -c "$(wget ...)"`. |
| `encoded-command` | `powershell -enc <base64>`, `FromBase64String`, `base64 -d ... | sh`. |
| `paste-site-run` | A link to a paste site together with "run", "execute", "terminal", "PowerShell" or "cmd". |
| `obfuscated-string` | PowerShell's `-f` on a `"{0}{1}"` string, three or more short quoted pieces joined with `+`, `[char]` codes in a row, backticks inside a word (``i`e`x``). |
| `system-tool-download` | `mshta`, `certutil`, `bitsadmin`, `regsvr32`, `rundll32` or `msiexec` with a URL. |
| `run-dialog-paste` | "Win+R" or "the Run dialog" together with "paste" or Ctrl+V. |

Invisible characters (zero-width spaces and joiners, soft hyphens, byte order marks) are removed
before matching, so they cannot split a word to slip past a rule.

Each flagged comment: `id`, `issue`, `author`, `author_association`, `created_at`,
`account_created`, `account_age_days` (the account's age when the comment was posted), `url`,
`rules`. The comment's text is never printed: open the URL to read it, and run nothing from it.

## Examples

On this repository (real, nothing found):

```text
$ python toolbox/components/comment-lure-scan.py --since 2026-01-01T00:00:00Z --repo owner/repo --format text
no comment matched a lure rule
```

On a file of three demo comments (one harmless, two lures written for this example; the account is
GitHub's public demo account, looked up for real):

```text
$ python toolbox/components/comment-lure-scan.py --file lure-demo.json --format text
#7 comment 2 by octocat (account 5788 day(s) old, NONE): powershell-download-run  https://example.invalid/issues/7#c2
#7 comment 3 by octocat (account 5788 day(s) old, NONE): paste-site-run, run-dialog-paste  https://example.invalid/issues/7#c3
$ python toolbox/components/comment-lure-scan.py --file lure-demo.json | head -1
{"id": 2, "issue": 7, "author": "octocat", "author_association": "NONE", "created_at": "2026-12-01T10:01:36Z", "account_created": "2011-01-25T18:44:36Z", "account_age_days": 5788, "url": "https://example.invalid/issues/7#c2", "rules": ["powershell-download-run"]}
```

The [nightly-sweep](../flows/nightly-sweep.md) flow runs it over every new comment.

## What it touches

- Reads: the comments (`gh api repos/OWNER/NAME/issues/N/comments` or `.../issues/comments?since=`),
  and each flagged author's public profile (`gh api users/LOGIN`, once per author).
- Changes: nothing. Calls: `gh` (none with `--file --no-account-age`).

## Exit codes

`0` nothing flagged, `1` at least one comment flagged, `2` bad command line, `4` gh failed or the
file could not be read.

## Limits

- Patterns, not understanding: a maintainer's own `curl ... | sh` install line is flagged too (use
  `--trust`), and a lure in a screenshot or in words no rule knows is not. It narrows what a person
  reads; it does not replace reading.
- Review comments on lines of a pull request, and issue bodies, are not scanned.
