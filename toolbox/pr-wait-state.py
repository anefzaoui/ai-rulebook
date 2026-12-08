#!/usr/bin/env python3
"""pr-wait-state: wait until a pull request is merged, or closed, or no longer open.

What it does
  Looks at the pull request every --interval seconds until it reaches the state you wait for, then
  prints its record (as pr-head does) and exits 0. If it ends in another final state (you wait for
  "merged" and it is closed without merging), it exits 1 at once. After --timeout seconds it exits 3.

Why
  "Merge B after A is in" was done with dozens of small throwaway scripts, each one looping on a
  hard-coded number, and some of them merged B although A had been closed without merging. Waiting
  for a state, and saying clearly when the state you get is not the one you wanted, is one small
  piece; the rest of the chain (merge B) is the next command, run only on exit 0.

Usage
  pr-wait-state.py 123 --until merged && <merge the next one>
  pr-wait-state.py 123 --until not-open --interval 300 --timeout 86400

Options
  --until STATE      merged (default), closed (closed without merging), or not-open (either).
  --interval SECS    time between looks (default 120).
  --timeout SECS     give up after this long (default 21600, six hours).

Reads: the pull request through GitHub's API, at every look. Changes nothing.
Calls: gh.
Exit codes: 0 reached the state, 1 reached another final state, 2 bad command line, 3 timed out,
4 gh failed.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # find lib/ even under `python -I`
from lib import common  # noqa: E402


def state_of(repo, number):
    pull = common.gh_api(f"repos/{repo}/pulls/{number}")
    return "merged" if pull.get("merged_at") else pull["state"], pull["head"]["sha"]


def answer_for(state, wanted):
    """OK when the wanted state is reached, NO for another final state, None to keep waiting."""
    if state == "open":
        return None
    if wanted == "not-open" or state == wanted:
        return common.OK
    return common.NO


def main():
    parser = common.new_parser(__doc__)
    parser.add_argument("number", type=int)
    parser.add_argument("--until", choices=("merged", "closed", "not-open"), default="merged")
    parser.add_argument("--interval", type=int, default=120)
    parser.add_argument("--timeout", type=int, default=21600)
    common.add_repo_option(parser)
    args = parser.parse_args()
    deadline = time.monotonic() + args.timeout
    while True:
        state, head = state_of(args.repo, args.number)
        answer = answer_for(state, args.until)
        if answer is not None:
            common.write_record({"number": args.number, "state": state, "head": head})
            return answer
        if time.monotonic() + args.interval > deadline:
            print(f"#{args.number} is still open after {args.timeout} s", file=sys.stderr)
            return common.NOT_YET
        time.sleep(args.interval)


if __name__ == "__main__":
    common.main_wrapper(main)
