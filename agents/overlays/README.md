<sub>[AI Rulebook](../../README.md) › [Agents](../README.md) › Overlays</sub>

# Overlays: one project's own rules

**The last part of every brief: what is true for one project and nowhere else. The files here are worked examples to copy and change, not rules for everyone.**

A brief has four parts: the row's prompt, the [common block](../common.md), the [voice](../voice.md)
block, and the project's overlay ([How to use it](../README.md#how-to-use-it)). The rows are written for
any project, so they leave the facts of yours to the overlay: how to build and verify, the review
checklist, the machines and their locks, what must never be touched, the standard your servers follow,
and which [trap sheets](../../stacks/README.md) your stack needs.

## How it is used

Keep the overlay as a file in your own repository, next to the code or the scripts it describes. Each
overlay ends with a block made to be pasted. The coordinator pastes that block into the row's
`{PROJECT_RULES}` slot, or links the file when the agent can read it. Where the overlay is stricter than
the row or the common block, the overlay holds.

Keep it short. Every line competes with the row for the agent's attention, so an overlay holds facts and
house choices, not general advice. A rule every agent needs belongs in the common block. A trap that
anyone on a product would hit belongs in that product's trap sheet, which the overlay links.

## The examples here

- [Server standard](server-standard.md): one owner's standard for the servers they run (users, SSH,
  firewall, panel, Docker, Node, records, backups, deploys), each choice with its reason, and the block
  to paste for the server rows.

These are one owner's choices, written down with the reason or the trap behind each, so you can see how
an overlay reads. They are not the rulebook's advice for every server. Copy one, change every value to
yours, and delete what doesn't apply.

## What stays out of a public overlay

An overlay that lives in a public repository holds nothing private: no host names, addresses, domains,
account or machine names, paths from your machines, or people's names. Your real overlay, with those
facts in it, stays in a private or git-ignored file, and the public example says only what the fact is
for. Run the [pre-push](../../toolbox/recipes/pre-push.md) recipe before an overlay goes out.
