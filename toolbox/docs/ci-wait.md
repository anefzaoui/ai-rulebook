<sub>[Toolbox](../README.md) › CI</sub>

# ci-wait

**Wait until a commit's CI is decided, then print the verdict. Green only counts when it is seen
twice; giving up says "pending", never "green".**

## Why it exists

Waiting is where agents and scripts lie by accident. A background watcher expired after its time
limit, printed nothing, and the silence was read as success. Another script saw "green" seconds after
approving a contributor's workflows: only the first workflow existed yet. This piece looks again and
again, says green only when nothing is missing or running and that stayed true for a while, and says
"pending" out loud with exit code 3 when it runs out of time.

Two more lessons from a merge line's first day:

- It gave up after ninety minutes while one slow job (an Android build) was still running, and the
  log said only "exit code 3". A minute later CI was green. Now the time limit is followed by one last
  look (and, if that look is a first green, by its confirming look), and giving up says so in plain
  words, naming the jobs: `CI wait timed out after 90 min; still running: CI / android`.
- It synced an outside contributor's pull request (main merged in, pushed) and then waited forty
  minutes: the new head's runs only existed after the push, every one waited for a maintainer's
  approval, and the approval had been given once, before the push. With `--approve`, every look
  approves the waiting runs of exactly this commit ([ci-approve-for-commit](ci-approve-for-commit.md)),
  never those of an older head.

## Usage

```text
python toolbox/components/ci-wait.py SHA [--interval SECONDS] [--settle SECONDS] [--timeout SECONDS]
                              [--expect WORKFLOW ...] [--allow-red "NAME=REASON" ...]
                              [--allow-red-file FILE] [--approve] [--repo OWNER/NAME] [--format jsonl|text]
<a record with a "head" field> | python toolbox/components/ci-wait.py [options]
```

| Option | What it does |
|---|---|
| `SHA` | The commit. Without it, the `"head"` of the first record on standard input. |
| `--interval SECONDS` | Time between looks while pending (default 120). Each look costs two or more API calls. |
| `--settle SECONDS` | After a first green, look again this much later; only a second green counts (default 60). |
| `--timeout SECONDS` | Give up after this long and one last look (default 5400, an hour and a half). The looks after the limit also ask [ci-verdict](ci-verdict.md) `--running-jobs`, for the message. |
| `--expect`, `--allow-red`, `--allow-red-file FILE` | Passed to [ci-verdict](ci-verdict.md) unchanged. |
| `--approve` | At every look, approve the runs of this exact commit that wait for approval ([ci-approve-for-commit](ci-approve-for-commit.md) `--apply`). Needs the full 40-character SHA. Read the pull request's code first: an approved run executes it with your CI's rights. |
| `--repo OWNER/NAME` | The GitHub repository. |
| `--format` | `jsonl` (default): the last verdict record. `text`: the verdict in one line, then each failed and each allowed job. |

Each look runs [ci-runs-for-commit](ci-runs-for-commit.md) and [ci-verdict](ci-verdict.md), and
prints one progress line to standard error.

## Examples

Real runs against a public repository. A commit whose bot workflow fails to start, with that
workflow allowed and its reason recorded:

```text
$ python toolbox/components/ci-wait.py d43363f1b4a2b52cfd3e808bf922d883910c8eda --repo owner/repo --settle 5 --interval 5 --timeout 60 --allow-red "PR Triaging=fails to start on every pull request of this repository; not about this change"
ci-wait d43363f1b4a2: green
ci-wait d43363f1b4a2: green
{"verdict": "green", "sha": "d43363f1b4a2b52cfd3e808bf922d883910c8eda", "runs": 5, "waiting": [], "failing": [], "allowed": [{"workflow": "PR Triaging", "run": 48076696768, "job": "(the whole run: startup_failure)", "reason": "fails to start on every pull request of this repository; not about this change"}]}
$ echo $?
0
```

The same commit without `--allow-red` stops at once:

```text
$ python toolbox/components/ci-wait.py d43363f1b4a2b52cfd3e808bf922d883910c8eda --repo owner/repo --settle 5 --interval 5 --timeout 60 --format text
ci-wait d43363f1b4a2: red
RED on d43363f1b4a2
  failed:  PR Triaging / (the whole run: startup_failure) (run 48076696768)
```

Runs that wait for a maintainer's approval, with a short timeout:

```text
$ python toolbox/components/ci-wait.py 170ccbfe762dc9398f59211bdf427e0b9dab7518 --repo owner/repo --interval 5 --timeout 8
ci-wait 170ccbfe762d: pending (Code Scanning: waiting for approval; Unit and Integration Tests: waiting for approval)
ci-wait 170ccbfe762d: pending (Code Scanning: waiting for approval; Unit and Integration Tests: waiting for approval)
{"verdict": "pending", "sha": "170ccbfe762dc9398f59211bdf427e0b9dab7518", "runs": 3, "waiting": ["Code Scanning: waiting for approval", "Unit and Integration Tests: waiting for approval"], "failing": [{"workflow": "PR Triaging", "run": 47486710942, "job": "(the whole run: startup_failure)"}], "allowed": []}
$ echo $?
3
```

A commit whose CI is still running when a short limit runs out (real output; the record gets
`"timed_out": true`, `"minutes"`, `"still_running"` and `"reason"`):

```text
$ python toolbox/components/ci-wait.py 0e8901d3193216430580d873c3d1282ecb70d99d --repo owner/repo --interval 20 --settle 10 --timeout 30 --format text
ci-wait 0e8901d31932: pending (Android: in_progress; CI: in_progress; CodeQL: in_progress)
ci-wait 0e8901d31932: pending (Android: in_progress; CI: in_progress; CodeQL: in_progress)
ci-wait 0e8901d31932: the time limit is reached; one last look in 20 s
ci-wait 0e8901d31932: pending (Android: in_progress; CI: in_progress; CodeQL: in_progress)
PENDING on 0e8901d31932
  CI wait timed out after 1 min; still running: Android / Debug APKs, CI / windows-7-x64, CI / ubuntu-latest, CI / windows-latest, CodeQL / rust, Fuzzing (pull request) / fuzz
$ echo $?
3
```

Run it in the background for long waits, and read its exit code when it ends: a watcher whose result
nobody reads is no better than none.

## What it touches

- Reads: the commit's runs, and the jobs of runs that did not pass, at every look.
- Changes: nothing. Calls: `gh`, through the two pieces it runs.

## Exit codes

`0` green (seen twice), `1` red, `2` bad command line, `3` still pending or no runs when the time ran
out, `4` `gh` failed.

## Limits

- It waits for GitHub Actions only.
- A red verdict stops the wait at once, even if other runs are still going: one red job already
  decides that the commit cannot merge as it is.
