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
  `experiment`, `perf`, `style`, `revert`.
- The pull request title must follow the same conventional format, link the
  issue (`Closes #N` to close it on merge, or `Refs #N`), and contain
  `## Summary` and `## Verification` sections (see
  `.github/PULL_REQUEST_TEMPLATE.md`). The `pr-policy` CI job checks this.
- Every linked issue (`Closes #N`/`Refs #N`) must carry the exact
  `status:ready` label. Add that label only after the issue's completeness
  checklist is satisfied (explicit one-concern scope, testable acceptance
  criteria, planned diff ≤500 lines, dependencies/order recorded,
  verification commands listed). The `pr-policy` CI job enforces this
  (`tools/check_issue_ready.py`, job-scoped `issues: read`) and fails
  closed if an issue cannot be fetched.
- Reference the issue in the commit body too, e.g. `Refs #3 #4 #5`, so the
  history stays intelligible without opening the PR.
- Keep each pull request to **one concern / one leaf issue**. Hard cap:
  **500 changed lines** (additions + deletions, all files including
  binary), target **≤300** lines. If larger, split or stack the pull
  request. The `pr-policy` CI job enforces this cap
  (`tools/check_pr_size.py`); CodeRabbit may auto-approve low-risk pull
  requests that pass review.

## Review policy (CodeRabbit)

- Keep PRs small, single-concern, low-risk: aim ≤200–300 changed lines,
  hard cap 500 (CI enforced), no mixed refactors; batch one push per
  review cycle.
- At most **3 CodeRabbit rounds** per PR. If round 3 does not approve
  (or still requests changes/cannot complete), stop, push nothing more,
  and escalate to the maintainer.
- **Critical/Major** findings block merge: fix them, or simplify/split
  the PR. **Minor/architecture** findings are non-blocking: open a
  `review-debt` issue (`.github/ISSUE_TEMPLATE/review_debt.yml`), link
  it in thread replies, resolve the threads, and do not chase them in-PR.
- Normal merge: CodeRabbit `APPROVED` on the exact current head,
  required CI green, all threads resolved. CI is only the three
  deterministic required checks `hygiene`, `python`, `pr-policy`
  (always green, never bypassed); CodeRabbit is a review gate, not
  required CI/branch protection.
- Authorized human override only for: (a) CodeRabbit unavailable or its
  check absent/queued/pending/failed (review cannot complete), (b) risk
  above `low` irreducible without unreasonable scope change, (c)
  emergency repair/rollback, or (d) the 3-round limit reached with only
  minor/architecture findings left. Procedure: maintainer PR comment
  naming the exact head SHA + reason + a `review-debt` issue for
  unresolved findings, required CI (`hygiene`/`python`/`pr-policy`)
  green (never bypass CI), threads resolved, sign-off recorded in the
  PR (branch protection requires only the three CI checks and 0
  approvals; a solo maintainer cannot self-approve, so the comment/merge
  is the sign-off); record the override in PR/issue. This applies
  without touching branch protection. Sign-off covers only that exact
  SHA — if head changes (amend/push) it is invalid and must be renewed
  for the new head. See `docs/en/07-coderabbit.md`.
- After requesting a review, verify the gate on the exact head SHA
  before merging: paginated REST reviews
  (`gh api --paginate repos/<owner>/<repo>/pulls/<N>/reviews`) show a
  fresh `coderabbitai[bot]` `APPROVED` review whose `commit_id` is the
  current head (match REST `user.login`, not GraphQL `author.login`),
  the `CodeRabbit` check run on that head is complete, required CI is
  green, and threads are resolved. A green check alone is not approval:
  skipped/rate-limited reviews withhold it and errors fail only the
  advisory check. The dashboard configuration source must stay pinned
  to the trusted `main` branch (verify the resolved config with
  `@coderabbitai configuration`), so a PR cannot loosen its own gate.
  Full commands: `docs/en/07-coderabbit.md` ("Verifying the gate").

## Protected `main`

`main` is protected and PR-only:

- linear history (rebase or squash-merge; no merge commits),
- required status checks must pass (`hygiene`, `python`, `pr-policy`),
- all review conversations must be resolved before merging,
- force-pushes and branch deletion are forbidden for `main`.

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

- `config.xml`/`*-config.xml`/`*-base.xml` backups (except KVM domain templates), `vault.yml`/`vault.yaml`, `.env`/`.env.*`/`*.env.local`, private keys,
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
(`sudo apt install shellcheck` on Debian/Ubuntu) and, for parity with CI,
`ruff` 0.12.0 in an isolated environment — `make check-python` skips ruff
with a warning when it is absent locally, while CI always runs it:

```bash
pipx install 'ruff==0.12.0'   # isolated venv binary; ensure ~/.local/bin is on PATH (pipx ensurepath)
```

Alternatively use a dedicated venv kept on `PATH`
(`python3 -m venv ~/.venvs/ruff-0.12.0`, install `ruff==0.12.0` into it,
then export its `bin/` directory) — a bare system `pip install ruff` fails
on externally-managed environments (e.g. Ubuntu 24.04) and may drift from
the pinned version. CI currently installs ruff unpinned; pinning CI to
0.12.0 is tracked separately (#43), so local and CI ruff versions may
differ until that lands. Run the individual targets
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
