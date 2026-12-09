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

## Usage

```text
python toolbox/components/ci-wait.py SHA [--interval SECONDS] [--settle SECONDS] [--timeout SECONDS]
                              [--expect WORKFLOW ...] [--allow-red "NAME=REASON" ...]
                              [--allow-red-file FILE] [--repo OWNER/NAME] [--format jsonl|text]
<a record with a "head" field> | python toolbox/components/ci-wait.py [options]
```

| Option | What it does |
|---|---|
| `SHA` | The commit. Without it, the `"head"` of the first record on standard input. |
| `--interval SECONDS` | Time between looks while pending (default 120). Each look costs two or more API calls. |
| `--settle SECONDS` | After a first green, look again this much later; only a second green counts (default 60). |
| `--timeout SECONDS` | Give up after this long (default 5400, an hour and a half). |
| `--expect`, `--allow-red`, `--allow-red-file FILE` | Passed to [ci-verdict](ci-verdict.md) unchanged. |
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
