<sub>[Toolbox](../README.md) › Flows</sub>

# flaky-test-hunt

**Run one test command many times and measure how often it fails. Every run is kept (passed or
not, how long, the end of its output when it failed) in a JSON Lines file, and the failure rate is
reported. It never stops at a green run, never retries a failure to get one, and never edits
anything. A dry run unless you add `--apply`.**

## Why it exists

A test that fails one time in ten tempts everyone to rerun it until it passes, and then a merge
rests on a green tick that means nothing. The rule is the opposite: a flaky test is a finding, to
be fixed at its root (or deleted, with the reason written down). Finding the root starts with
measuring: how often, how long, and what the failing runs printed, side by side. This runs the test
on purpose, many times, and keeps every result.

## What it runs

1. The command (`--command`, split like a shell would, run without one; `{python}` is the Python
   running the flow) in `--cwd`, `--runs` times, or until `--time-limit` seconds have passed (no
   new run starts after that). A run longer than `--timeout` is stopped and counts as failed.
2. After each run: one line appended to `--out`, one `run` event on standard output (without the
   output, which is in the file).
3. At the end: a `summary` event with the runs, the failures, the failure rate, the median and the
   slowest duration, and which runs failed.

Without `--apply` it prints the plan (`dry-run`) and runs nothing.

## Usage

```text
python toolbox/flows/flaky-test-hunt.py --command TEXT --out FILE [--runs N] [--time-limit SECONDS]
    [--timeout SECONDS] [--cwd DIR] [--tail N] [--apply]
```

| Option | What it does |
|---|---|
| `--command TEXT` | The test command. Run one test, not the whole suite: the point is to see one test's spread. |
| `--runs N` | How many runs (default 20). |
| `--time-limit SECONDS` | Start no new run after this long (default: no limit). |
| `--timeout SECONDS` | Stop a run after this long; it counts as failed, `"timed_out": true` (default 900). |
| `--cwd DIR` | Where the command runs (default: the current folder). |
| `--out FILE` | The JSON Lines file. Lines are appended; each carries the hunt's start time in `hunt`, so two hunts in one file stay apart. |
| `--tail N` | Last lines of a failed run's output kept (default 40). |

Each line of `--out`: `hunt`, `run`, `passed`, `exit_code` (`null` when it timed out), `seconds`,
`timed_out`, and `output_tail` for a failed run.

## Walkthrough

A real hunt on a throwaway test that races (it fails about one time in four):

```text
$ python toolbox/flows/flaky-test-hunt.py --command "{python} flaky_test.py" --runs 12 --out hunt.jsonl
{"time": "2026-12-09T02:33:56Z", "flow": "flaky-test-hunt", "event": "dry-run", "command": ["{python}", "flaky_test.py"], "cwd": ".", "runs": 12, "time_limit": null, "timeout": 900, "out": "hunt.jsonl", "note": "nothing was run; add --apply to start the hunt"}
$ python toolbox/flows/flaky-test-hunt.py --command "{python} flaky_test.py" --runs 12 --out hunt.jsonl --apply
{"time": "2026-12-09T02:33:56Z", "flow": "flaky-test-hunt", "event": "started", "hunt": "2026-12-09T02:33:56Z", "command": ["{python}", "flaky_test.py"], "runs": 12, "time_limit": null}
{"time": "2026-12-09T02:33:57Z", "flow": "flaky-test-hunt", "event": "run", "hunt": "2026-12-09T02:33:56Z", "run": 1, "passed": true, "exit_code": 0, "seconds": 0.255, "timed_out": false}
...
{"time": "2026-12-09T02:33:59Z", "flow": "flaky-test-hunt", "event": "summary", "runs": 12, "passed": 10, "failed": 2, "failure_rate": 0.1667, "median_seconds": 0.254, "slowest_seconds": 0.334, "failed_runs": [6, 10], "out": "hunt.jsonl"}
$ grep -m1 output_tail hunt.jsonl
{"hunt": "2026-12-09T02:33:56Z", "run": 6, "passed": false, "exit_code": 1, "seconds": 0.334, "timed_out": false, "output_tail": ["FAILED test_retry_after: expected 3 attempts, saw 2"]}
```

Two failures in twelve runs, exit code 1. The next step is reading the failing runs' output side by
side, not a rerun.

## What it touches

- Changes, only with `--apply`: the `--out` file (appended).
- Calls: the command. No network of its own.

The command does whatever it does: point it at a checkout you can spare. A failing run's output
can hold anything the test printed; treat the file like a log.

## Exit codes

`0` every run passed, `1` at least one failed, `2` bad command line, `3` no run was made (a time
limit of 0), `4` the command could not be started.

## Limits

- Runs are one after the other, never in parallel: a race that shows only under load needs the load
  in the command itself.
- A failure rate from twenty runs is rough: 1 failure in 20 and 0 in 20 are close. Run longer before
  you call a test fixed.
