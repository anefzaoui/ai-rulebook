<sub>[Toolbox](../README.md) › CI</sub>

# ci-approve-for-commit

**Approve the CI runs that wait for a maintainer's approval, on exactly the commit you reviewed. A dry
run unless you add `--apply`.**

## Why it exists

GitHub holds the workflow runs of some outside contributors until a maintainer approves them. A
contributor's pull request had several runs waiting, one per push. The oldest was approved. Through
the workflow's concurrency setting, that run cancelled the run of the current head, so the check that
mattered never ran, and the pull request looked tested when it was not. Approving runs code from
outside on your CI with your CI's rights: it should be done for the reviewed commit, and only that
one, on purpose. This piece lists the waiting runs of that commit, shows the others it leaves alone,
and approves only with `--apply`.

## Usage

```text
python toolbox/components/ci-approve-for-commit.py SHA [--apply] [--repo OWNER/NAME]
```

| Option | What it does |
|---|---|
| `SHA` | The full 40-character commit SHA you reviewed (a short one could match another commit). [pr-head](pr-head.md) prints it. |
| `--apply` | Really approve. Without it, the piece prints what it would approve and changes nothing. |
| `--repo OWNER/NAME` | The GitHub repository. |

Read the pull request's code before approving: an approved run executes it.

## Examples

Real dry run against a public repository (nothing was approved):

```text
$ python toolbox/components/ci-approve-for-commit.py 170ccbfe762dc9398f59211bdf427e0b9dab7518 --repo owner/repo
would approve run 47486018913 Code Scanning on 170ccbfe762d. Add --apply to do it.
would approve run 47486019045 Unit and Integration Tests on 170ccbfe762d. Add --apply to do it.
```

```text
$ python toolbox/components/ci-approve-for-commit.py 2501ebef7da982c91056544cc5264193fc7913e0 --repo owner/repo
nothing waits for approval on 2501ebef7da9
```

When older commits of the same branch also wait, each is listed as `left alone: run ... (another
commit)`.

## What it touches

- Reads: the commit's runs, and the repository's runs that wait for approval.
- Changes, only with `--apply`: `POST repos/OWNER/NAME/actions/runs/ID/approve` for each waiting run
  of that commit. Needs write access to the repository.
- Calls: `gh`.

## Exit codes

`0` done (also when nothing waits), `2` bad command line (for example a short SHA), `4` `gh` failed.

## Limits

- GitHub marks waiting runs with the status or the conclusion `action_required`; the piece accepts
  either. If GitHub changes that, the piece finds nothing to approve rather than the wrong thing.
