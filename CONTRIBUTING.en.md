# Contributing

[Français](CONTRIBUTING.fr.md)

This repository is a bilingual (EN/FR) research lab. The rules below keep
changes reviewable, evidence reproducible, and secrets out of git. They are
enforced by `make check` and by CI on every pull request.

## Issue-first development

- Every change starts from a GitHub issue: pick the matching issue form
  (bug report, chore, or experiment) and fill it in completely before writing
  code. Experiments are protocolised in the issue — hypothesis first, results
  second.
- Work on a branch created off `main`, named after the work:
  `feat/<short-name>`, `fix/<short-name>`, `docs/<short-name>`,
  `chore/<short-name>`, or `experiment/E0X-<short-name>` for experiments.
- Open a pull request against `main` when the work is ready. Direct pushes
  to `main` are not allowed (see "Protected `main`" below).

## Commits and pull requests

- Use [Conventional Commits](https://www.conventionalcommits.org/):
  `<type>(<scope>): <summary>`, e.g. `fix(harness): quote tap path in
  inject_fault.sh` or `chore(ci): enforce PR workflow`. Accepted types:
  `feat`, `fix`, `docs`, `chore`, `test`, `refactor`, `ci`, `build`,
  `experiment`.
- The pull request title must follow the same conventional format, link the
  issue (`Closes #N` to close it on merge, or `Refs #N`), and contain
  `## Summary` and `## Verification` sections (see
  `.github/PULL_REQUEST_TEMPLATE.md`). The `pr-policy` CI job checks this.
- Reference the issue in the commit body too, e.g. `Refs #3 #4 #5`, so the
  history stays intelligible without opening the PR.
- Conserve the CodeRabbit review allowance: batch commits into a single
  push, keep work-in-progress PRs as drafts until they are ready, and do
  not push speculative fixes one commit at a time. Every push dismisses a
  CodeRabbit approval and spends a review.

## Protected `main`

`main` is protected and PR-only. **Never merge without CodeRabbit
approval** (see `docs/en/07-coderabbit.md`):

- linear history (rebase or squash-merge; no merge commits),
- required status checks must pass (`hygiene`, `python`, `pr-policy`,
  `CodeRabbit`), with the branch strict/up-to-date,
- a `coderabbitai[bot]` `APPROVED` review must be present on the head
  commit (1 approving review required; stale approvals are dismissed on
  new pushes), together with a `Finished`/successful `CodeRabbit` check,
- all review conversations must be resolved before merging,
- force-pushes and branch deletion are forbidden for `main`, and there is
  no admin bypass.

If CodeRabbit cannot review (queued, rate-limited, errored, cancelled,
paused, or skipped), the PR stays open: wait for the allowance window,
request `@coderabbitai full review`, resolve any findings in one batched
push, and re-read the approval on the new head commit before merging.
Never set `approve_on_skipped_review: true` or use the author
`@coderabbitai approve` shortcut to work around a missing approval.

## Evidence rules (append-only)

Raw evidence lives in `results/raw/<run-id>/` and is **append-only**:

- Never edit, rename, or delete an existing run. A correction is a new
  run-id whose `notes` reference the superseded run.
- Every run directory contains a `metadata.json` that validates against
  `results/metadata.schema.json` (see `docs/en/06-evidence-policy.md`):
  run-id, experiment, hypothesis, UTC start time, operator, git commit,
  snapshot, pfSense version, config SHA-256 hashes (never the config
  itself), and an `artifacts` list with the SHA-256 of every artefact.
- Large captures (`*.pcap`/`*.pcapng`) are gitignored; they stay on the
  host and only their hashes are committed, inside `metadata.json`.
- **Never fabricate results.** If a run did not happen, there is no run
  directory. Record what actually happened, including failures.
- CI enforces append-only with `tools/check_evidence_policy.py`; the
  offline `make check` validates every committed run with
  `tools/check_evidence.py`.

## Secret rules

Never commit secrets or sensitive lab state:

- `config.xml` backups, `vault.yml`, `.env` / `*.env.local`, private keys,
  tokens, and logs containing credentials are forbidden in git
  (`tools/check_hygiene.py` fails CI if a tracked file matches).
- Record only SHA-256 hashes of configs, never the configs themselves.
- If a secret is committed by accident, rotate it and rewrite history with
  the maintainer instead of silently committing a "fix".

## Bilingual rule

Every human-facing `.en.md` file has a `.fr.md` twin (and vice versa), same
path or the documented pair (`README.md`/`README.fr.md`,
`CONTRIBUTING.en.md`/`CONTRIBUTING.fr.md`). `make check-i18n` enforces this
in CI. Code, commit messages, JSON keys, and GitHub templates stay English
only (canonical).

## Running the checks

```bash
make check   # i18n pairing, XML sanity, hygiene, evidence, scripts, python
```

`make check` is fully offline (no downloads, no VMs). It needs `shellcheck`
(`sudo apt install shellcheck` on Debian/Ubuntu) and `ruff` 0.12.0 (the
version CI pins; `make check-python` fails without it). Install Ruff in an
isolated environment so it is on `PATH` for `make check` — a system
`pip install ruff==0.12.0` fails on externally-managed environments such
as Ubuntu 24.04:

```bash
pipx install --spec 'ruff==0.12.0' ruff
# or, with a virtualenv that stays on PATH for the checks:
python3 -m venv ~/.venvs/ruff-0.12.0
~/.venvs/ruff-0.12.0/bin/pip install ruff==0.12.0
export PATH="$HOME/.venvs/ruff-0.12.0/bin:$PATH"
```

CI installs both tools itself. Run the individual targets
(`make check-i18n`, `make check-xml`, `make check-hygiene`,
`make check-evidence`, `make check-scripts`, `make check-python`) to
isolate a failure, and `python3 -m unittest discover -s tools/tests -v`
for the Python check test-suite.

## Adding an experiment

1. Open an issue with the experiment form: hypothesis (and H0 baseline),
   independent/dependent variables, protocol path, repetitions and
   pass/fail criteria, evidence path, and build gate if any.
2. Write or update the protocol in `experiments/E0X/README.en.md` **and**
   `README.fr.md` on branch `experiment/E0X-<short-name>`; get it reviewed
   and merged before running anything.
3. At run time, restore the documented snapshot, confirm steady state, then
   collect evidence into a new `results/raw/<run-id>/` (see
   `harness/collect_evidence.sh` and `docs/en/06-evidence-policy.md`).
4. Commit only the new run directory (metadata + text logs), reference the
   issue from the PR, and report median/IQR over all repetitions — never a
   single anecdotal run.
