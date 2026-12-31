# Toolbox

Small, plain scripts for the mechanical parts of agent work: sizing a change, waiting for CI,
merging at a pinned commit, scanning for secrets. A script does these the same way every time, in a
second, and costs no model reading. Each one is short enough to read before you run it. Read this
page once and you know everything the toolbox holds.

## Three kinds of pieces

They fit together like bricks: small ones make bigger ones.

- **Components** ([components/](components/)) do one job each, in one Python file: look up a pull
  request's head, wait for CI on one commit, merge at one commit. They are the bricks.
- **Recipes** ([recipes/](recipes/)) are short `sh` scripts that chain components for one job that
  takes seconds or minutes: "merge this pull request at the reviewed commit, once CI is green".
- **Flows** ([flows/](flows/)) are whole processes that wait, keep state in files and can run for
  hours: a merge queue, a merge train, a stack of pull requests, a watch on the main branch. They are
  built from recipes and components, log one JSON line per event, and can be paused or stopped
  without losing their place.

Two rules hold for all of them:

- **Dry run unless `--apply`.** Anything that changes state (merges, comments, cancels, approves,
  pushes, writes files, takes locks) prints exactly what it would do, and acts only with `--apply`.
- **JSON Lines between pieces.** One JSON object per line on standard output, read by the next piece
  on standard input. Add `--format text` to the last piece for a human summary.

```text
python toolbox/components/ci-runs-for-commit.py <sha> | python toolbox/components/ci-verdict.py --format text
python toolbox/components/pr-files.py 123 | python toolbox/components/files-by-kind.py --format text
```

Beside the three kinds sits one small **agent** ([agent/](agent/)): [mini-agent](agent/README.md)
hands a task to any model you give it (a free or cheap one through OpenRouter, or any
OpenAI-compatible endpoint), with tools that cannot leave one folder, and can take on any role of the
rulebook. **Saving tokens:** it takes the mechanical, repetitive or bulk work off an expensive main
agent. The two rules above do not fit it: running it is the action, and its output is the model's
answer in plain text. Its writes, programs and web reads are off unless you allow them, and it and the
[probe-outside](docs/probe-outside.md) piece are the only ones that talk to a network service other than `git` and `gh` (see the promise below).

## The promise

Every piece here keeps these rules. If one doesn't, that is a bug.

1. **Plain code.** One file per piece, plus a small shared [components/lib/](components/lib/) of
   helpers. Python 3.9 or newer, standard library only. No pip, no downloads, no minified or
   generated code, no `eval` or `exec`, no `shell=True`, no encoded blobs. Recipes are short POSIX
   `sh` files. The agent is the one program in several files (one job each, in
   [agent/](agent/)).
2. **Read-only by default.** See above. Each piece's `--help` and its doc say what `--apply` does.
3. **Network only through `git` and `gh`.** Never raw HTTP, never telemetry. Each doc says what the
   piece calls. Two exceptions, by design. [mini-agent](agent/README.md) sends its requests to the
   one model API you name with `--base-url` and, only with `--allow-fetch`, reads the public pages
   its model asks for. And **probes, only when you run one by name**: pieces named `probe-*` may make
   DNS lookups, TCP connections, TLS handshakes, HTTP `GET` or `HEAD` requests and, on mail ports,
   the SMTP commands `EHLO`, `STARTTLS` and `QUIT`, only to the hosts named on their command line or
   input (a redirect is followed only on the same host, to another of its ports too). They refuse
   wildcards, address ranges, hex or short addresses and long lists (never more than 200 targets),
   and never probe a name that resolves to a non-public address (this machine, the local network, a
   cloud's metadata service): to probe one of those, name the address itself. They send no
   credentials, cookies or request bodies, follow no redirect off a named host, read no environment
   variable (not even OpenSSL's `SSL_CERT_FILE`), and print what they saw, never a secret.
   `--dry-run` lists what would go out without sending it, and each doc lists exactly what goes out.
4. **No secrets out.** No piece reads, prints or logs secrets or environment variables. The secret
   scanner reports file, line and the kind of match, never the value. The agent reads one secret,
   its API key, only to put it in the request's Authorization header, and never prints it.
5. **Readable.** Each piece has a docstring (what, why, usage, examples, what it touches), comments
   on every step that isn't obvious, short functions, clear names and a working `--help`. The
   `--help` text is the canonical doc; the pages in [docs/](docs/) add real output.
6. **Tested.** Each piece has tests in [tests/](tests/): `unittest`, no network, `gh` faked, `git`
   only on temporary local repositories.

## Start here

- **`python -I toolbox/tb.py list`**: every component, recipe and flow with one line on what it
  does (`list merge --usage` adds their commands); `tb.py help NAME` shows a piece's whole help;
  `tb.py NAME ...` runs it.

- **[pr-shape](recipes/pr-shape.md)**: before reviewing, see how much of a change is code to read
  line by line. `toolbox/recipes/pr-shape.sh 123`
- **[merge-pinned](recipes/merge-pinned.md)**: merge one pull request at the reviewed commit, after
  CI is green on that commit, with its "Verified:" stamp. Dry run by default.
- **[pre-push](recipes/pre-push.md)**: before pushing, scan what the branch adds for secrets,
  private words and invisible characters, and push only when clean.
  `toolbox/recipes/pre-push.sh --then-push origin my-branch`

- **Learning from outcomes**: [outcome-log](docs/outcome-log.md) records what became of every merge
  (reverted, fixed again, reported, main red); [daily-numbers](docs/daily-numbers.md) turns it into a
  ten-line table for a daily look; the [risk-replay](recipes/risk-replay.md) recipe shows how a risk
  policy ([risk-tier](docs/risk-tier.md)) would have split the same merges before it is switched on.

`--repo OWNER/NAME` picks the GitHub repository; without it, `gh` uses the one the current folder
belongs to. Every piece has `--help`.

## Components

In [components/](components/); each links to its page in [docs/](docs/). "Changes" is what a piece
does with `--apply`; "read-only" pieces change nothing at all.

| Component | What it does | Inputs | Outputs | Changes |
|---|---|---|---|---|
| [pr-files](docs/pr-files.md) | The files a pull request (or a git range) changes, with lines added and deleted. | a PR number, or `--git RANGE` | one record per file | read-only |
| [files-by-kind](docs/files-by-kind.md) | Sorts changed files by kind (code, tests, CI, translations, generated, ...) and the check each needs. | file records (stdin) | records with a kind; text: a summary | read-only |
| [pr-head](docs/pr-head.md) | The facts a merge depends on: state, draft, head, base, mergeable. | PR numbers, or records | one record per PR | read-only |
| [pr-retarget](docs/pr-retarget.md) | Points a pull request at another base branch, optionally only if it is still on the one you expect. | a PR number, `--base` | one record | `--apply`: changes the base |
| [heads-moved](docs/heads-moved.md) | Which pull requests are no longer at the commit that was reviewed? | pins: `NUMBER SHA` lines | one record per pin, `moved` | read-only |
| [pr-wait-state](docs/pr-wait-state.md) | Waits until a pull request is merged, closed, or no longer open. | a PR number, `--until` | one record with the final state (nothing when it times out) | read-only |
| [issues-since](docs/issues-since.md) | Every issue and pull request opened after a number, oldest first, never a search. | `--after N` | one record per item | read-only |
| [ci-runs-for-commit](docs/ci-runs-for-commit.md) | The GitHub Actions runs of one commit, the latest of each workflow. | a commit SHA | run records | read-only |
| [ci-verdict](docs/ci-verdict.md) | Green, red, pending or none, with allowed failures and their reasons. | run records (stdin) | one verdict record | read-only |
| [ci-wait](docs/ci-wait.md) | Waits until a commit's CI is decided; green only when seen twice. | a commit SHA | the verdict | read-only |
| [ci-first-red](docs/ci-first-red.md) | Is a branch's CI red, since which run, and which pull request merged just before it? | `--branch` | one record per workflow | read-only |
| [workflow-health](docs/workflow-health.md) | The latest finished run of each workflow on the default branch: red, too old, or green without a job it exists for (a release run that skipped its signing). | `--events`, `--max-age`, `--expect-jobs` | one record per workflow (its problems); text: a line each | read-only |
| [ci-failed-jobs](docs/ci-failed-jobs.md) | The jobs that failed, and the steps they failed in. | run records, or `--run ID` | job records | read-only |
| [ci-log-errors](docs/ci-log-errors.md) | The error lines of a job's log, without the rest. | job records, or `--job ID` | jobs with their error lines, each with its location (`path:line:col`) and the lines under it (`-->`, `|` excerpt, trimmed) | read-only |
| [ci-is-infra](docs/ci-is-infra.md) | Does a failure look like a broken runner or network, or like a real failure? | jobs with error lines (stdin) | jobs with a verdict | read-only |
| [ci-rerun-once](docs/ci-rerun-once.md) | Reruns a run's failed jobs, only if it was never rerun before. | `--run ID`, or records | a text line per run: `refused, why` / `would rerun` / `failed jobs rerun` | `--apply`: reruns |
| [ci-job-times](docs/ci-job-times.md) | Where a run's time goes, job by job and step by step. | `--run ID` or `--workflow NAME` | job and step times | read-only |
| [ci-queue](docs/ci-queue.md) | Every run of a repository that has not finished. | the repository | run records | read-only |
| [ci-stale-runs](docs/ci-stale-runs.md) | Picks the unfinished pull request runs nobody needs any more. | run records (stdin) | the stale ones | read-only |
| [ci-cancel](docs/ci-cancel.md) | Cancels the runs it is given. | run records, or `--run ID` | a text line per run (`cancelled` / `would cancel` / `skipped`), then a count or `nothing to cancel` | `--apply`: cancels |
| [ci-approve-for-commit](docs/ci-approve-for-commit.md) | Approves the runs waiting for approval on exactly one commit. | a commit SHA | a text line per run: `approved` / `would approve` (that commit), `left alone` (another commit); or `nothing waits for approval` | `--apply`: approves |
| [merge-at-commit](docs/merge-at-commit.md) | Merges a pull request only at the exact commit that was reviewed. | a PR number, `--sha` | one record (refused / dry run / merged), and a line for people on standard error | `--apply`: merges |
| [comment-stamp](docs/comment-stamp.md) | Posts a "Verified: / Not verified:" stamp, after scanning it. | a PR number, `--stamp FILE` | the stamp text it would post (dry run), `stamp posted`, or `stamp refused: why` | `--apply`: comments |
| [stamp-from-pr-body](docs/stamp-from-pr-body.md) | Drafts a stamp from a pull request's own "Verified:" lines. | a PR number | stamp text | read-only |
| [train-build](docs/train-build.md) | Builds one branch from several pull requests' heads; leaves out conflicts. | `NUMBER[@SHA]...`, `--branch` | one record per PR, then the train | `--apply`: pushes the train branch |
| [train-holds](docs/train-holds.md) | From a train's record, the pull requests that may be merged on its strength. | the train record | one record per mergeable PR | read-only |
| [queue-next](docs/queue-next.md) | The next entry of a merge queue file not yet marked done (or all of them). | queue and done files | `{number, head}` | read-only |
| [close-superseded](docs/close-superseded.md) | Closes a pull request once the one that replaced it is merged. | `NEW:OLD` pairs | a text line per pair: closed, would close, or left open and why | `--apply`: closes, comments |
| [merge-commit-is-clean](docs/merge-commit-is-clean.md) | Is a merge commit exactly git's own merge of its parents? | a commit | one record | read-only |
| [pr-sync](docs/pr-sync.md) | Merges the main branch into a pull request's branch in a worktree; keeps both sides only in append-only files, refuses other conflicts. | `--worktree DIR`, `--base` | one record (`action`: up-to-date, would-merge, merged, refused with a reason) | `--apply`: a merge commit in the worktree |
| [regenerate-after-merge](docs/regenerate-after-merge.md) | Runs a project's own generators after a merge, only when they are the base branch's copy, and stages what they wrote. | `--worktree DIR`, a config | one record per generator | `--apply`: runs them, stages files |
| [keep-both-sides](docs/keep-both-sides.md) | Resolves conflicts in append-only files (changelogs, roadmaps) by keeping both sides. | files with conflict markers | a line per file: resolved (counts), no conflict, or refused and why (not append-only, or its format changed on one side) | `--apply`: writes the files |
| [check-in-tree](docs/check-in-tree.md) | Runs a project's own check on a commit, in a temporary worktree, with the base branch's copy of the check. | a commit, a command or config | one record | a temporary worktree (removed) |
| [lockfile-changes](docs/lockfile-changes.md) | What moved in the lock files between two commits, package by package; a changelog line. | two commits | one record per package, or a line | read-only |
| [scan-for-secrets](docs/scan-for-secrets.md) | Finds likely secrets and private words; never prints them. | files, `--git-files` or `--diff RANGE` | one record per finding; always a summary line on standard error (`nothing found (N file(s), M line(s) ... scanned)`) | read-only |
| [scan-control-chars](docs/scan-control-chars.md) | Finds invisible characters that change what text means or how it shows. | files, `--git-files` or `--diff RANGE` | one record per finding; always a summary line on standard error (`nothing found (N file(s), M line(s) ... scanned)`) | read-only |
| [comment-lure-scan](docs/comment-lure-scan.md) | Flags comments that ask readers to paste and run a download-and-run command; reports only. | `--issue N`, `--since TIME` or `--file` | one record per flagged comment | read-only |
| [lock-take](docs/lock-take.md) | Takes a named lock that agents and scripts on one machine share. | a lock name | the lock's id (`--format text`) or one record | `--apply`: the lock folder |
| [lock-release](docs/lock-take.md#lock-release) | Gives a lock back; needs the holder's id. | a lock name, `--id` | a text line: released, would release, or refused and why | `--apply`: the lock folder |
| [lock-status](docs/lock-take.md#lock-status) | Who holds which lock, since when, and why. | a lock name (optional) | one record per lock | read-only |
| [review-checks](docs/review-checks.md) | The review checks a change triggers, from a REVIEW.md-style file as the default branch has it, as a checklist. | file records (stdin), a path-to-section map | one record per section; text: a checklist | read-only |
| [pr-description-gate](docs/pr-description-gate.md) | Does a description hold the required lines, an image when listed paths change, allowed issue keywords only? | a PR number or `--body-file`, a config | one record with the problems | read-only |
| [claims-list](docs/claims-list.md) | A description's claims as a numbered checklist with PASS / FAIL / NOT CHECKED slots. | a PR number or `--body-file` | one record per claim; text: the checklist | read-only |
| [claims-check](docs/claims-check.md) | Is a filled claims checklist complete (each FAIL or NOT CHECKED with a reason)? Then the stamp. | the checklist file | one record; `--format stamp`: a stamp | read-only |
| [comment-post](docs/comment-post.md) | Posts a comment from a file, after scanning it. | a PR or issue number, `--body FILE` | the comment text it would post (dry run), `comment posted`, or `comment refused: why` | `--apply`: comments |
| [pr-push-fixes](docs/pr-push-fixes.md) | Pushes a maintainer's fix commits onto a contributor's branch, only when they allow edits, never forced. | a PR number, `--worktree DIR` | one record | `--apply`: pushes |
| [append-only-format-migration](docs/append-only-format-migration.md) | Moves a pull request's own entries of an old shared file (a changelog) into one file each; keeps the base's old file. | `--worktree DIR`, `--number`, a config | one record per entry, a summary | `--apply`: writes and stages files |
| [carry-over](docs/carry-over.md) | Is a pull request's own change the same after a sync with main? Then its verification carries over to the new head; any difference: re-check. | two heads, `--base` | one record (`same`, `verdict`, what differs) | read-only |
| [risk-tier](docs/risk-tier.md) | How much checking a change needs: high or low risk from a project's own list (in words and path/content rules); an outside author is high; an optional model call for what rules can't decide, else "undecided". | PR numbers, `--git RANGE` or records, a config | one record per change (tier, reasons, rule hit); `--format summary`: the split | read-only |
| [outcome-log](docs/outcome-log.md) | What became of each merged pull request: reverted, a follow-up fix, a bug linked, main turned red, or clean; the row or brief that made it. Backfill and keep up. | `--since`, `--until` | one record per merged PR, or `--update FILE` | `--update`: the log file |
| [daily-numbers](docs/daily-numbers.md) | From the outcome log: merges, reverts per 100, follow-up fixes, open-to-merge median and p90, main red time, per row, each urgent merge: a ten-line table. | the outcome log, optional line log | one record; text: a table | read-only |
| [catalog-diff](docs/catalog-diff.md) | New untranslated texts per language, and changed protected rows, between a commit and the worktree. | `--worktree DIR`, a config | one record per catalog | read-only |
| [role-lint](docs/role-lint.md) | Mechanical checks on the rulebook's own role files: the template's parts in order, prompt slots equal to the slot table, a report format, lessons as `**Name:** ... → ...`, length, exactly one row each in agents/README.md's table, private words (through scan-for-secrets). | role paths or names (default: every row), `--rulebook DIR`, `--max-words N`, `--words FILE` | one record per finding (`path`, `line`, `rule`, `severity`, `why`); text: a line each and a summary | read-only |
| [transcript-extract](docs/transcript-extract.md) | A Claude Code session or mini-agent transcript as short records: the conversation (tool calls as name and description), each subagent's final report, or the tool errors. Redaction of secret shapes, ops passwords, PEM blocks and private words is always on; command text only with `--commands`. | transcript files, `--condense`, `--handbacks` or `--errors`; `--words FILE` | one record per message, report or error; text: the classic layout | read-only |
| [host-inventory](docs/host-inventory.md) | Read-only facts about one server, one record each: files and bytes per folder, messages per mail folder, exact rows per table, listening sockets, services (with the sockets and timers that start them), pm2 apps, containers, Compose services; runs on the server, sent over ssh on standard input. | `--only KINDS`, `--files`/`--maildir`/`--compose DIR`, `--mysql-db`/`--pg-db`, `--pm2-user USER` (required for pm2 under sudo) | one record per fact (`label`, `kind`, `key`, `value`, `unit`) | read-only |
| [parity-diff](docs/parity-diff.md) | Compares two server inventories item by item: missing, extra, short or different, also when the totals agree; rules per kind (exact, at-least, within N%). | two inventory files (JSON Lines or TSV), `--rule`, `--ignore`, `--map` | one record per difference, then a summary; text: a line each, then `N items equal, M differ` | read-only |
| [boot-drift](docs/boot-drift.md) | What runs now against what starts at boot, without a reboot: running but disabled (unless an enabled socket or timer starts it), enabled but stopped, pm2 apps not saved, containers whose restart policy disagrees, pm2's or Docker's boot unit not enabled, or pm2's enabled with nothing to start. | inventory records (stdin), or saved `systemctl`, `pm2` and `docker inspect` outputs | one record per mismatch | read-only |
| [listen-audit](docs/listen-audit.md) | What a host exposes that nobody allowed, and what is allowed but not listening: listening sockets (IPv4 and IPv6, wildcards, docker-proxy) against an allow file by scope (loopback, private, public), and compose ports published on every interface while Docker's default bind address is every interface. | socket records (stdin, host-inventory's included) or `--ss FILE`, `--allow FILE`; `--daemon-json`, `--compose-json` | one record per finding; always a summary line on standard error | read-only |
| [ops-script-lint](docs/ops-script-lint.md) | Lints shell scripts that change servers for the patterns that broke real ones: no strict mode, default targets, passwords in remote commands, `pkill -f`, firewall restarts that wipe Docker's and fail2ban's rules, restarts without a config test, reboots, `rm -rf "$V/"`, unbounded waits, curl into sh, fixed versions. Never prints the matched text; `# lint: allow RULE reason` silences a line. | files or folders, or `--git-files` | one record per finding (path, line, rule, severity, why); always a summary line on standard error | read-only |
| [wait-until](docs/wait-until.md) | Runs one command (after `--`, never through a shell) every few seconds until its output matches, it exits 0, or a pattern is gone, up to a required `--timeout`; an error exit is retried only when exiting 0 is the goal. The network, if any, is the command's. | `--timeout`, one of `--match` / `--until-exit-0` / `--until-absent`, a command after `--` | one record (`done`, `attempts`, `seconds`, `last_exit`, `matched`, `last_line` (200 characters at most), `reason`); text: one line | read-only (the command does what it does) |
| [field-parity](docs/field-parity.md) | Do translations keep the base file's fields (slugs, dates, images, URLs, shortcodes: named regexes in a config) identical and in the same order, a pattern as often, and no banned character (an em dash)? | a base file and translations, `--config`, `--banned`, `--same-count-of` | one record per file and field (`missing`, `extra`, `order`, `ok`, with `LINE:COLUMN`); text: a line per difference, then a summary | read-only |
| [probe-outside](docs/probe-outside.md) | A site and its mail seen from outside, only the hosts named: A/AAAA addresses (pinned with `--expect-ip`), the TCP port, a strictly verified TLS handshake for the name (after SMTP EHLO and STARTTLS on mail ports), the HTTP status and same-host redirects (any port) with a few headers; a name that resolves to a non-public address is refused; never cookies, credentials or bodies; `--dry-run` lists what would go out. The one piece that probes (promise item 3). | `--target T` (host[:port], an http/https/smtp URL) or `--targets FILE` (at most 200); `--check`, `--starttls smtp`, `--expect-status` | one record per check (`target`, `check`, `ok`, `detail`, `ms`); text: a line each; `--format dig` for dns-expect | read-only (sends DNS, TCP, TLS, SMTP EHLO/STARTTLS/QUIT and HEAD/GET to the named hosts) |
| [dns-expect](docs/dns-expect.md) | Do collected DNS answers say what they should: each name's A, AAAA, CNAME, MX, TXT, NS or PTR against an expectations file (`*` must exist, `!` must not), an old address left beside the new one, CNAMEs followed; with `--local-mail`, domains hosted for mail here whose MX points elsewhere (and MX here for domains not hosted). | `dig +noall +question +answer` output (files or stdin), `--expect FILE`; `--local-mail FILE`, `--local-mx-names` | one record per expectation (`name`, `type`, `expected`, `seen`, `verdict`: ok, missing, differs, unexpected, not-asked, mail-mismatch); always a summary line on standard error | read-only |
| [tls-chain-check](docs/tls-chain-check.md) | Does a server send a certificate a strict client accepts: verify code 0, a chain (more than its own certificate, each issuer the next subject), the name in the SAN (or CN; wildcards one label), more than `--min-days` left; read from collected `openssl s_client -showcerts` text. | s_client output, one file per name (`tls-NAME[_PORT].txt`) or `--name`; `--x509 FILE`, `--min-days N`, `--now` | one record per name (`verify`, `chain_certs`, `name_match`, `not_after`, `days_left`, `verdict`, `why`); always a summary line on standard error | read-only |
| [config-expect](docs/config-expect.md) | Does the configuration a program really uses say what it should: `sshd -T -C`, `postconf -n`, `php -i`, `sysctl -a`, `nginx -T` against `key = / != / ~ / has value`, `key exists`, `key absent`, with `[label]` sections per user class. | the output (file or stdin), `--expect FILE`, `--label NAME`, `--format-in auto\|space\|equals` | one record per expectation (`key`, `expected`, `seen`, `verdict`: ok, differs, missing, unexpected); always a summary line on standard error | read-only |
| [access-log-hotspots](docs/access-log-hotspots.md) | Who keeps a web server busy, from its access logs (combined or vhost_combined, gzip too): requests per address, site and status, each with its busiest minute and 404 share; with `--path`, each matching request with its size as logged. Never a whole line, a user agent or (without `--keep-query`) a query string. | log files or standard input, `--since`, `--top`, `--vhost-from-filename`, `--path REGEX` | one record per address, site and status (`requests`, `per_minute_peak`, `status_404_share`, `bytes`) and per match; text: ranked tables; a summary line on standard error | read-only |
| [load-by-owner](docs/load-by-owner.md) | Where a server's CPU and memory go, per user (one per site's pool or app) and per program name, from a saved `ps` list without command lines (a line that looks like one is refused, not printed). | `ps -eo user:32,pid,pcpu,rss,etimes,comm --no-headers` text (standard input or `--ps FILE`), `--top`, `--sort cpu\|rss`, `--group REGEX` | one record per user and per program (`processes`, `cpu_percent`, `rss_mb`); text: two tables | read-only |
| [long-runners](docs/long-runners.md) | What someone started by hand and left running: old shells and loops, tmux sessions, transient timers, at least `--older` old (default 24h); notes tmux sessions attached at once. A check. | the same `ps` text, `--tmux FILE`, `--timers FILE`, `--older`, `--names`, `--ignore`, `--now` | one record per long runner (`kind`, `key`, `age_seconds`, `user`); exit 1 when any | read-only |

## Recipes

In [recipes/](recipes/), each with a walkthrough. Run them with `sh`; they take their options as
arguments and `REPO=owner/name`-style settings.

| Recipe | What it does | Inputs | Outputs | Changes |
|---|---|---|---|---|
| [pr-shape](recipes/pr-shape.md) | Sizes a change by kind of file, before anyone reads it. | a PR number or `--git RANGE` | a text summary | read-only |
| [pr-intake-check](recipes/pr-intake-check.md) | For one pull request: its shape, whether its head moved, CI runs waiting for approval (dry run), the CI verdict. | a PR number and the reviewed SHA | text, step by step | read-only |
| [merge-pinned](recipes/merge-pinned.md) | Merges one pull request at the reviewed commit, after CI is green on it, and posts its stamp. | a PR number, a SHA, a stamp file | text, step by step | `--apply`: merges, comments |
| [cancel-stale](recipes/cancel-stale.md) | Cancels the unfinished CI runs nobody needs any more. | the repository | the runs, then what was cancelled | `--apply`: cancels |
| [ci-triage](recipes/ci-triage.md) | Why is CI red: the verdict, each failed job's error lines with where they point (`--> path:line:col` and the code under it), infrastructure or real. | a commit SHA | text | read-only |
| [ci-clog-clear](recipes/ci-clog-clear.md) | How clogged the runners are (queued, running), the runs of merged or closed pull requests and of replaced heads, cancelled with `--apply`; never the main branch. | the repository | counts, then what it cancels | `--apply`: cancels |
| [dependency-bump-intake](recipes/dependency-bump-intake.md) | For a dependency bump: everything that moved in its lock files, your platform check on its head, a changelog line. | a PR number, a check config | text, step by step | a temporary worktree (removed) |
| [pre-push](recipes/pre-push.md) | Scans what a branch adds over its base for secrets, private words and invisible characters; with `--then-push`, pushes only when clean. | `--base REF` (default `origin/main`), `--fetch`, or a git range; `--then-push REMOTE REF` | the range it scanned, findings, one summary line per scanner; exit 0 clean, 1 found, 2 usage or tool error | read-only; `--then-push`: pushes when clean |
| [checks-before-coding](recipes/checks-before-coding.md) | The review checks a task will trigger, from the paths or globs it will touch, before any code: the brief's `{REVIEW_CHECKS}`. | paths or globs, a review-checks map | a Markdown checklist | read-only |
| [risk-replay](recipes/risk-replay.md) | Risk tiers over the pull requests merged lately: the split, each high one with its reasons, bad outcomes per tier. | an outcome log or `--since`, a risk config | a text summary | read-only |
| [fix-and-merge](recipes/fix-and-merge.md) | Pushes a maintainer's fixes onto a contributor's branch (if allowed), comments what changed and why, queues it for the merge line. | a PR number, a worktree, a comment file, the queue file | text, step by step | `--apply`: pushes, comments, the queue file |
| [migration-parity](recipes/migration-parity.md) | After a server move: parity-diff of the two inventories, then boot drift on the old server (moved services still starting there) and on the new one (apps that would not come back). | two host-inventory files, parity-diff options, `BOOT_IGNORE` | text, step by step; exit 1 on any difference or drift | read-only |
| [server-readiness](recipes/server-readiness.md) | One page of read-backs from a folder collected on a server: listen-audit, boot-drift, config-expect per configuration and user class, tls-chain-check on every certificate, dns-expect; then a line per step (clean, FOUND, ERROR, skipped and why). | a folder (`inventory.jsonl`, `allow.txt`, `NAME[-LABEL].txt` + `NAME.expect`, `tls-*.txt`, `dns.txt` + `dns.expect`, `local-mail.txt`); `MIN_DAYS`, `NOW`, `LOCAL_MX_NAMES`, `BOOT_IGNORE` | text, step by step, then a summary; exit 1 if any step found something | read-only |
| [pre-restart-snapshot](recipes/pre-restart-snapshot.md) | Before a restart or reboot, a dated snapshot of what runs on a server and what will come back: load per user and program, long runners, boot drift, from files collected there beforehand. | a folder (`ps.txt`; optional `tmux.txt`, `timers.txt`, `inventory.jsonl`), `TOP`, `OLDER`, `NAMES`, `BOOT_IGNORE`, `TAKEN` | text, step by step; exit 1 on a long runner or a drift | read-only; `--out FILE --apply`: writes the snapshot file (never over an existing one) |

## Flows

In [flows/](flows/), each a Python driver with its page beside it. They log one JSON line per event
(`--log FILE` keeps a copy) and keep their state in files you can read and edit.

| Flow | What it does | Inputs | Outputs | Changes |
|---|---|---|---|---|
| [merge-line](flows/merge-line.md) | A merge queue: one merge at a time through merge-pinned, a hold file that ends it and frees its lock, an exit when idle; with `--sync`, brings each pull request up to date with main first. With `--config`, a whole project's line from one config: stacks wait for the one below, sync hooks, a merged-tree check before any push, code conflicts left for a human, a verification carried over a sync only when the pull request's own change is unchanged, no sync or merge while main is red, an urgent lane with logged exceptions, each entry's risk tier, a head that moved while CI ran logged as `superseded` (never `FAIL`) and checked again by carry-over, and commands (`plan`, `run`, `rehearse`, `list`, `add`, `remove`, `top`, `move`, `pin`, `status`, `pause`, `resume`, `stop`). | queue, done and stamp files and a sync config, or one line config | one event per line; with `--config`, also a log of words (`MERGED`, `CONFLICT`, `RED`, ...) | `--apply` / `run --apply`: merges, comments, the lock, the queue or done file; sync commits pushed |
| [merge-train](flows/merge-train.md) | Holds the merge line, builds a train, runs an optional pre-check in the train's tree, one CI run, merges each car at its head; a car GitHub then refuses only for append-only conflicts is synced, proved unchanged and merged at its new head; keeps the hold for a person when a step fails. | PR numbers or the line's queue, stamps | one event per line, the train record | `--apply`: the hold and lock, the train branch, merges, comments |
| [nightly-sweep](flows/nightly-sweep.md) | Everything new since the last handled number, lure comments, reviewed pull requests whose heads moved, and (`--workflow-health`) the default branch's workflows that need a look, in a dated report. | a state file, pins (optional) | events; a Markdown report | `--apply`: writes the report and the state |
| [outside-pr-intake](flows/outside-pr-intake.md) | A contributor's pull request: its shape, the review checks it triggers (from the default branch), the pinned head; after the review, CI approved for that commit only, the verdict, a stamp draft. Never merges. | a PR number, a checks map; later `--approve-reviewed SHA` | events; a checklist, the pinned head, a stamp draft | `--apply`: those files; approves CI runs of the reviewed commit |
| [translation-catalog-sync](flows/translation-catalog-sync.md) | After a merge: regenerates the catalogs with the base's own generator, lists new untranslated texts per language, puts back catalogs whose protected rows changed. | a worktree, a config | one event per line | `--apply`: runs generators, stages catalogs, restores protected ones |
| [stacked-merge](flows/stacked-merge.md) | Merges a stack of pull requests bottom first at their pinned heads; each next one gets a merge commit of main plus its own change, never a force-push. | `NUMBER@SHA ...`, stamps | one event per line | `--apply`: the lock, merges, retargets, pushes, comments |
| [main-red](flows/main-red.md) | When the main branch's CI is red: the first red run, the pull request before it, the failing jobs and their errors; holds the merge line. | the merge line's hold file | events | `--apply`: the hold file only |
| [infra-rerun](flows/infra-rerun.md) | Reruns a failed run once, only when every failed job looks like infrastructure, and writes it down; a real failure is never rerun. | `--run ID` or `--sha` | events; the rerun log | `--apply`: reruns, the log |
| [flaky-test-hunt](flows/flaky-test-hunt.md) | Runs one test command many times and measures its failure rate, keeping each failing run's output. | a command, `--runs` or `--time-limit` | events; a JSON Lines file | `--apply`: runs it, the file |
| [cutover](flows/cutover.md) | A server cutover domain by domain: each domain moves only on evidence (inventoried, synced, new-side-started, tested-forced, dns-switched, checked-outside, old-side-stopped, done) through parity-diff and boot-drift on the inventories, forced-resolution answers from `--forced` files only (an http answer per web name and STARTTLS per mail host, every answer ok and from the new address), dig answers read with dns-expect, and fresh probe-outside files; prints the owner's exact records per DNS host only once a domain is tested with forced resolution; alerts `plan-changed`, `never-started`, `switched-early` and `keep-record-changed` come first; requires the old side's services disabled at boot, not only stopped; never changes DNS or starts or stops anything (commands `plan`, `status`, `advance`, `next`, `accept`, `hold`, `resume`). | a plan file, a state file, `--evidence` files (host-inventory, probe-outside, dns-expect records, dig answers) and `--forced` files (probe-outside, `curl -sv --resolve` output, tls-chain-check records) | one event per line; text: steps, status, the owner's next actions | `--apply`: the state file (under a lock); `hold`/`resume`: the hold file |

## Agent

In [agent/](agent/): the program (`agent.py` and one small file per part, no `lib/`, so the folder
can be copied as it is) and its page, [agent/README.md](agent/README.md): what it is, when to use it
and when not. It has its own exit codes, listed there.

| Agent | What it does | Inputs | Outputs | Changes |
|---|---|---|---|---|
| [mini-agent](agent/README.md) | Runs a task or a rulebook role with any model behind an OpenAI-compatible chat API (OpenRouter by default), with tools confined to one folder: list, read and search; only when allowed, write and edit files, run named programs without a shell, read public web pages. Before anything reaches the model it redacts what looks like a secret (the secret scanner's shapes, ops lines like `password:` and `sshpass -p`, key blocks, your own words) in the task, the brief, every tool result and every chunk, and hides secret files (`.env`, keys); the summary counts redactions by kind, never values. A role's report format is checked: one nudge for missing parts, then `report: 3/4 fields`. Map mode (`--map FILE`) runs the same task on each chunk of a file too big for one run, keeps each chunk's answer and record, resumes, runs chunks in parallel within a cost cap, plans without a request (`--plan`), and can reduce all answers into one that cites chunk ids; `--ledger` keeps one row per run. Its swarm mode (`swarm.py`, off by default) runs a few such agents on one task, on one shared board, with evidence-checked posts and a coordinator who can write in; a preflight checks every model first (`--preflight-only` for a batch), the first round is blind, and the runner can track which changed files, callers and review items were really looked at. | `--model`, a key file or variable, a task or `--role`, `--workspace`; with `--map`, a file and `--out` | the model's answer (map mode: the reduce's answer or the answer files); a summary line on standard error | only with `--allow-write`: files in the workspace; the `--transcript` file; `--out` and `--ledger` (written by the runner) |

## Exit codes

The same everywhere:

| Code | Meaning |
|---|---|
| `0` | Done; yes; green; nothing found. |
| `1` | No: a check failed, something was found, a refusal. |
| `2` | Bad command line. |
| `3` | Not yet: still pending, or the time ran out. |
| `4` | Failed: `gh` or `git` returned an error, or the input was bad. |

## Running the tests

From the repository's root, with any Python 3.9 or newer:

```text
python -I -m unittest discover -s toolbox/tests -v
```

The tests need no network and no GitHub account: `gh` is replaced by recorded answers, and `git`
runs only on temporary repositories the tests create and delete. `test_index.py` checks that the
three tables above list exactly what is in the three folders, and that every link here works.

## Adding a piece

Copy the shape of a small component ([pr-head](components/pr-head.py) is a good start): a docstring
with what, why, usage, reads, changes, calls and exit codes; `lib/common.py` for `gh` calls and
records; a doc in [docs/](docs/) with real output; tests in [tests/](tests/); and a row in the table
above. Keep it to one job. If two jobs share a pipe, they are two components and a recipe; if the
job waits for hours and keeps state, it is a flow (see `lib/flow.py` for the event log, the hold
file and the clock the flows share).
