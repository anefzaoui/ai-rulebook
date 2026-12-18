#!/bin/bash
# The checks a change must pass before a pull request. One command, run the same way by the agent's
# stop hook, by CI on every pull request, and by you. Fill in the project's own commands below.
# Keep it under about two minutes: it runs every time an agent tries to finish. Slower checks go in
# CI's extra job, and the list of what was left out goes in the comment at the end.
set -u
cd "$(dirname "$0")/.." || exit 2

failed=()
step() {  # step <name> <command...>: run one check, remember it if it fails
  local name=$1; shift
  echo "== $name"
  if ! "$@"; then failed+=("$name"); fi
}

# Install and start only what's needed (a fresh clone, no screen, test data only).
# step "install" npm ci
# step "services" docker compose up -d db

# Cheapest first: types, lint and build catch whole classes of mistakes in seconds.
# step "build" cargo build --all-targets
# step "lint" cargo clippy --all-targets -- -D warnings
# step "format" cargo fmt --all -- --check
# step "unit" cargo test
# step "acceptance" npm run test:acceptance   # tests/acceptance: frozen, reviewed before the code

if [ ${#failed[@]} -eq 0 ]; then
  echo "All checks passed."
  exit 0
fi
echo "Failed: ${failed[*]}"
exit 1
# Left for CI (too slow for every stop): end-to-end in real browsers, other operating systems.
