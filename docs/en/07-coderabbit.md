# 07 — CodeRabbit automated review

[Français](../fr/07-coderabbit.md)

CodeRabbit is an AI reviewer bot that comments on pull requests. In this
repository it runs **as a GitHub App, not as a GitHub Actions workflow**: the
`CodeRabbit` check on a PR is a check run owned by the `coderabbitai` app
(not `github-actions`), and no workflow file, secret, or token in this repo
is involved in producing it. This document records what is configured in
[`.coderabbit.yaml`](../../.coderabbit.yaml) (repository root), how to
activate it, and what its `pending` state on recent PRs actually means.

## How it runs here

- The GitHub App installed on `Zeusse-Neumbi/pfsense-ha-lab` posts the
  `CodeRabbit` check run (and, when `review_progress` is on, its progress)
  directly on each PR head commit. The repo-side input is only the
  version-controlled `.coderabbit.yaml` file, read by CodeRabbit when it
  reviews; a same-repository PR from a member uses the file from its own
  branch, so this file is tested by the PR that changes it.
- There is deliberately **no** `coderabbit` job in
  `.github/workflows/ci.yml`. Duplicating the app with a CLI workflow would
  need an API-key secret this repository does not have, would burn the same
  per-developer review allowance, and would risk the required checks. The
  deterministic gates stay in CI: `hygiene`, `python`, and `pr-policy` are
  the required status checks on `main` (branch protection, verified
  read-only), and `make check` stays offline and stdlib-only.
- CodeRabbit is **advisory**. `reviews.auto_approvals.enabled` is `false`
  (the schema's current key; `reviews.request_changes_workflow` is only its
  deprecated legacy alias), so it neither approves nor formally requests
  changes, and `reviews.fail_commit_status` is `false`, so a review that
  errors ends neutral instead of failing the check.

## Observed status (2026-12-15, read-only inspection)

- The app **is** installed: PRs #28–#31 each carry a `CodeRabbit` check run
  from app `coderabbitai`, and `coderabbitai[bot]` posted comments (e.g. the
  Verify runs on #29–#31). Merging was never blocked by it, because
  `CodeRabbit` is not among the required contexts
  (`hygiene`, `python`, `pr-policy`).
- The check sat in `queued` / "Review queued" with the summary "CodeRabbit
  has received this pull request and queued it for review. It will start
  automatically as soon as capacity opens." On #29 it eventually ended
  `cancelled`. That wording points to **review capacity** (the
  per-developer rolling allowance on free/seat plans), not to this repo's
  CI: several PRs were opened and pushed within minutes on the same
  morning, and every push spends a review. From inside the repo this
  cannot be distinguished with certainty from an incomplete dashboard
  signup, a missing seat, or missing app permissions — the maintainer
  checks below settle it.

## Configuration summary

Schema V2 (validated against the official
[`schema.v2.json`](https://www.coderabbit.ai/integrations/schema.v2.json);
see [configuration reference](https://docs.coderabbit.ai/reference/configuration)
and [configuration file guide](https://docs.coderabbit.ai/configuration/file)):

| Setting | Value here | Why |
|---|---|---|
| `language` / `tone_instructions` | `en-US`, concise rule-citing tone | Code, templates, and commits are English-canonical in this repo |
| `reviews.profile` | `chill` | Balanced feedback without assertive-level noise |
| `reviews.high_level_summary` | `true` (+ instructions) | Summary must call out bilingual twins, evidence runs, secrets, linked issue |
| `reviews.abort_on_close` | `true` | Stop work on a closed/merged PR |
| `reviews.review_progress` / `commit_status` | `true` / `true` | Visible `CodeRabbit` check run, commit-status fallback kept |
| `reviews.fail_commit_status` | `false` | A CodeRabbit error must never block merging (see required-check policy) |
| `reviews.auto_review.enabled` | `true` | Review PRs automatically on open |
| `reviews.auto_review.drafts` | `false` | Drafts are skipped by default; marking ready triggers the first review |
| `reviews.auto_review.base_branches` | `["^main$"]` | Explicit target (`main` is also the default branch, so this is belt-and-braces) |
| `reviews.auto_review.auto_pause_after_reviewed_commits` | `2` | Conserves the hourly allowance on push-heavy agent branches; `@coderabbitai resume` re-enables |
| `reviews.path_filters` | exclusions only | Images/ISOs/captures/`config.xml`/secrets/`__pycache__` excluded; including a pattern would turn the list into an allowlist and skip code/docs/config outside it |
| `reviews.path_instructions` | 12 entries | Bilingual twins, append-only evidence, shell dry-run guards, stdlib-only tools, infra templates, GitHub conventions, experiment protocols |
| `reviews.tools` | shellcheck, ruff, yamllint, actionlint, gitleaks | Mirror the linters/gates this repo actually uses |
| `reviews.pre_merge_checks` | not set | Deterministic title/body/issue rules already live in the `pr-policy` CI job; CodeRabbit custom checks are a paid-plan feature and are not enabled |

Path-instruction details, in short: `**/*.en.md`, `**/*.fr.md`,
`docs/en/**`, `docs/fr/**`, and root
`README.md` flag a missing or stale twin (the `tools/check_i18n.py` rule);
`results/raw/**` flags any edit of an existing run and checks the
`metadata.json` contract against `results/metadata.schema.json` and
`docs/en/06-evidence-policy.md`; `**/*.sh` and `harness/**` require the
safe-by-default pattern of `harness/inject_fault.sh` (print-only unless
`--apply` plus `LAB_CONFIRM=YES`, `set -euo pipefail`, quoted expansions);
`tools/**/*.py` requires offline stdlib-only checkers with tests;
`infra/**` allows templates/examples only; `.github/**` protects the
required checks and the Conventional-Commits/issue-linkage conventions.

## Activation steps (maintainer / orchestrator)

Merging `.coderabbit.yaml` is necessary but not sufficient — the app side
lives outside the repo:

1. In the CodeRabbit dashboard ([app.coderabbit.ai](https://app.coderabbit.ai)),
   confirm the organization exists, this repository is enabled, the PR
   author holds a seat (or the free allowance is intended), and the
   GitHub App installation grants the permissions it needs to post check
   runs or commit statuses and to comment on PRs (Checks or Commit
   statuses read/write, plus Pull requests read/write).
2. Merge this configuration through a normal PR, then open (or push to) a
   PR and watch the `CodeRabbit` check. Comment `@coderabbitai configuration`
   on the PR to print the resolved configuration CodeRabbit actually used,
   and `@coderabbitai full review` to force a fresh review.
3. **Required-check policy:** keep `CodeRabbit` *out* of the required
   status checks until several consecutive reviews complete successfully.
   A queued review would otherwise block merging indefinitely (exactly
   the state seen on #28–#31). Even afterwards, note the semantics:
   skipped, paused, and rate-limited reviews *pass* a required check, and
   with `fail_commit_status: false` errors pass too — a required
   `CodeRabbit` check guarantees "a review attempt ended", not "a review
   happened". If the maintainer wants the stronger guarantee, the
   follow-up is `fail_commit_status: true` plus required human approvals,
   decided and applied in GitHub branch-protection settings, not here.
4. Spend allowance deliberately: batch commits into one push, keep WIP
   PRs as drafts, and use `@coderabbitai pause` / `resume` on long-lived
   branches (see [rate limits](https://docs.coderabbit.ai/management/rate-limits)
   and [when reviews run](https://docs.coderabbit.ai/pr-reviews/when-reviews-run)).

## Local alternative (optional, not in CI)

The [CodeRabbit CLI](https://docs.coderabbit.ai/cli/agent-mode) can review
local changes before a PR is opened (`coderabbit review --agent`) and can
validate this file (`coderabbit config validate`). It needs a browser
login or, headless, an API key — which is why it is **not** wired into
GitHub Actions here: the repository has no such secret, and the GitHub App
already reviews every PR. `make check` intentionally does not validate
`.coderabbit.yaml` either: the tools under `tools/` are stdlib-only and
PyYAML is not guaranteed on the CI runner. Validate the file locally with
whichever of these is available:

```bash
python3 -c 'import yaml; yaml.safe_load(open(".coderabbit.yaml"))'   # syntax
coderabbit config validate                                             # if the CLI is installed
curl -fsSL https://www.coderabbit.ai/integrations/schema.v2.json -o /tmp/schema.v2.json
python3 -c 'import json,yaml,jsonschema; jsonschema.validate(yaml.safe_load(open(".coderabbit.yaml")), json.load(open("/tmp/schema.v2.json")))'
```

## Troubleshooting

| Symptom | Likely cause | Action |
|---|---|---|
| Check stuck `queued` / "Review queued" | Allowance exhausted or no capacity (per-developer rolling limit); several PRs/pushes in a short window | `@coderabbitai reviews remaining?`, wait for the window to refill, batch pushes; check seats/plan in the dashboard |
| No review on a draft PR | `auto_review.drafts: false` (by design) | Mark ready for review, or comment `@coderabbitai review` |
| Review stops after a few pushes | `auto_pause_after_reviewed_commits: 2` paused automatic reviews | `@coderabbitai resume` (resets the counter) or `@coderabbitai review` |
| No `CodeRabbit` check at all | App not installed/enabled, lost webhook, or missing Checks/commit-status permission | Maintainer re-checks the dashboard installation and permissions, then `@coderabbitai full review` |
| "No files to review" / skipped | Every changed file matched `path_filters` (e.g. only images, captures, or `config.xml`) | Expected for artefact-only PRs; CI hygiene still forbids committing them |
| "Review rate limited" but check passes | Allowance hit; the check passes by design so merging is never blocked | Wait, then request a review manually |
| Check failed / neutral error | Review errored (published summary, timeouts) | `@coderabbitai full review` retries the same commit; with `fail_commit_status: false` it never blocks merge |
| Config change seems ignored | PR-branch source rules, or a parse error silently fell back to defaults | `@coderabbitai configuration` prints the effective config; check the PR summary for a parsing warning |

Further reading: [status check semantics](https://docs.coderabbit.ai/pr-reviews/status-check),
[file/path filters](https://docs.coderabbit.ai/pr-reviews/which-files).
Evidence, bilingual, and secret rules that the path instructions enforce
are defined in `CONTRIBUTING.en.md`, `docs/en/06-evidence-policy.md`, and
`tools/check_i18n.py` / `tools/check_hygiene.py` / `tools/check_evidence.py`.
