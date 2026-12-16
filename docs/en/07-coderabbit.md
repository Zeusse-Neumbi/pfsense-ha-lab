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
  reviews. The dashboard configuration source must be pinned to the
  trusted `main` branch (see Activation), not to the PR branch.
- There is deliberately **no** `coderabbit` job in
  `.github/workflows/ci.yml`. Duplicating the app with a CLI workflow would
  need an API-key secret this repository does not have, would burn the same
  per-developer review allowance, and would risk the required checks. CI
  means the three deterministic required checks — `hygiene`, `python`,
  `pr-policy` — which must always be green and are never bypassed.
  CodeRabbit is a **review gate**, not required CI: its check is an
  advisory/completion signal and is not a branch-protection required
  context (live branch protection requires only the three CI checks and
  0 approvals; the orchestrator will remove `CodeRabbit` from required
  contexts before merge if still present). `make check` stays offline
  and stdlib-only.
- CodeRabbit is an **approval gate**:
  `reviews.auto_approvals.enabled` is `true` with
  `approve_on_skipped_review: false`, `allow_author_approval: false`, and
  `max_merge_risk: low` — it approves only low-risk PRs whose review
  passed. `reviews.fail_commit_status` is `true`, so a review error fails
  the advisory `CodeRabbit` check (not a required CI check). GitHub
  enforces only `hygiene`/`python`/`pr-policy`, requires 0 approvals,
  and cannot pin reviewer identity. **Project policy:** merge only with
  `APPROVED` `coderabbitai[bot]` on the exact current head, required CI
  green, threads resolved — or a documented human override (step 3).

## Observed status (2026-12-15, read-only inspection)

PRs #28–#31 carried `queued` `CodeRabbit` runs (review capacity, not CI
failures) — see Troubleshooting.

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
| `reviews.fail_commit_status` | `true` | A review that errors fails the advisory `CodeRabbit` check (review gate, not required CI) instead of ending neutral |
| `reviews.auto_approvals.enabled` | `true` | Bot `APPROVED` review is the normal merge signal for low-risk PRs that passed review (see below) |
| `reviews.auto_approvals.approve_on_skipped_review` | `false` | Skipped reviews (draft, no files to review, rate-limited, paused) grant no approval; never set to `true` |
| `reviews.auto_approvals.allow_author_approval` | `false` | The PR author cannot `@coderabbitai approve` their own PR |
| `reviews.auto_approvals.max_merge_risk` | `low` | Auto-approval threshold: only PRs assessed `low` merge risk auto-approve; higher risk is never auto-approved (fix/simplify, or the documented human override) |
| `reviews.auto_review.enabled` | `true` | Review PRs automatically on open |
| `reviews.auto_review.drafts` | `false` | Drafts are skipped by default; marking ready triggers the first review |
| `reviews.auto_review.base_branches` | `["^main$"]` | Explicit target (`main` is also the default branch, so this is belt-and-braces) |
| `reviews.auto_review.auto_pause_after_reviewed_commits` | `0` (currently configured) | `0` disables auto-pause, so pushes do not pause reviews and every push is re-reviewed; a manual `@coderabbitai pause` is still possible and is not an approval |
| `reviews.path_filters` | exclusions only | Images/ISOs/captures/`config.xml`/secrets/`__pycache__` excluded; including a pattern would turn the list into an allowlist and skip code/docs/config outside it |
| `reviews.path_instructions` | 12 entries | Bilingual twins, append-only evidence, shell dry-run guards, stdlib-only tools, infra templates, GitHub conventions, experiment protocols |
| `reviews.tools` | shellcheck, ruff, yamllint, actionlint, gitleaks | Mirror the linters/gates this repo actually uses |
| `reviews.pre_merge_checks` | not set | Deterministic title/body/issue rules (incl. linked-issue `status:ready`, via job-scoped `issues: read`) already live in the `pr-policy` CI job; CodeRabbit custom checks are a paid-plan feature and are not enabled |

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
3. **GitHub-enforced vs project policy:** CI is only `hygiene`,
   `python`, `pr-policy` (always green, never bypassed); branch
   protection requires only those three checks and 0 approvals, and
   cannot pin reviewer identity (a solo maintainer cannot self-approve).
   The `CodeRabbit` check is an advisory/completion signal for the
   review gate, not a required CI/branch-protection context (the
   orchestrator will remove it from required contexts before merge if
   still present). **Project policy:** merge only with `APPROVED`
   `coderabbitai[bot]` on the exact current head, required CI green, all
   threads resolved — or a documented override below.
   **Rounds/findings:** max 3 CodeRabbit rounds; if round 3 does not
   approve, stop, push nothing, escalate to the maintainer.
   Critical/Major findings block (fix, or simplify/split);
   minor/architecture findings do not — file a `review-debt` issue,
   link it in thread replies, resolve threads.
   **Authorized human override** (only): (a) CodeRabbit unavailable or
   its check absent/queued/pending/failed, so review cannot complete,
   (b) risk above `low` that cannot be reduced without unreasonable
   scope change, (c) emergency repair/rollback, or (d) 3-round limit
   reached with only minor/architecture findings left. Procedure
   (condition a included — no branch-protection change is ever made):
   maintainer posts an override comment naming the exact head SHA + the
   reason + a `review-debt` issue for unresolved findings, confirms
   required CI (`hygiene`/`python`/`pr-policy`) green and all threads
   resolved, records maintainer sign-off/approval in the PR, and merges;
   record the override in PR/issue. Sign-off covers only that exact head
   SHA: if head changes (amend/push) it is invalid — re-check
   eligibility and renew it for the new head before merging. (Skipped
   reviews grant no approval; review errors fail only the advisory
   check.)
4. Spend allowance deliberately: batch commits into one push, keep WIP
   PRs as drafts, and use `@coderabbitai pause` / `resume` on long-lived
   branches (see [rate limits](https://docs.coderabbit.ai/management/rate-limits)
   and [when reviews run](https://docs.coderabbit.ai/pr-reviews/when-reviews-run)).

**Trusted configuration source (required):** in the CodeRabbit dashboard,
set the configuration source to the trusted `main` (default) branch — not
the PR branch — mirror this repository's policy in the global overrides,
and disable configuration changes from trusted PRs, so a PR cannot loosen
its own review gate. Bootstrap order: the dashboard pin and global
overrides come first (they are what govern the configuration PR itself,
while `main` may still carry an older file); the merged `.coderabbit.yaml`
on `main` now carries `auto_approvals.enabled: true`,
`approve_on_skipped_review: false`, `allow_author_approval: false`,
`max_merge_risk: low`, and `auto_pause_after_reviewed_commits: 0` — but
the dashboard source setting itself lives outside git and cannot be
verified from the repository alone, so confirm it in the dashboard (and
with `@coderabbitai configuration`, which prints the resolved values
CodeRabbit actually used) before relying on the gate. After requesting a
review, verify a fresh `APPROVED` review from `coderabbitai[bot]` on the
current head — or a documented override (step 3); until one holds, do
not treat the gate as satisfied.

## Verifying the gate after a review request

A green `CodeRabbit` check alone is not approval: skipped or
rate-limited reviews may pass the advisory check while approval is
withheld (`approve_on_skipped_review: false`), and review errors fail
only the advisory check (`fail_commit_status: true`). Verify on the
**exact current head SHA**, as follows.

1. **Before requesting** (`@coderabbitai configuration` /
   `@coderabbitai full review`), record the head SHA and the latest
   existing bot review, so freshness can be proven afterwards:

   ```bash
   gh pr view <N> --json headRefOid --jq .headRefOid
   gh api --paginate repos/Zeusse-Neumbi/pfsense-ha-lab/pulls/<N>/reviews \
     --jq '.[] | select(.user.login == "coderabbitai[bot]") | {id, state, commit_id, submitted_at}'
   ```

   Use `--paginate` on every list endpoint (reviews, comments,
   check-runs) so a long PR's later pages are not missed, and match the
   REST `user.login` value `coderabbitai[bot]` exactly — not the
   GraphQL `author.login` (`coderabbitai`, without `[bot]`) printed by
   `gh pr view --json reviews`, which never equals the REST identity.
2. **After the review finishes**, repeat the paginated reviews query
   and require a *new* review (an `id`/`submitted_at` after the
   pre-request snapshot) with `user.login` exactly
   `coderabbitai[bot]`, `state` exactly `APPROVED`, and `commit_id`
   exactly the current head SHA. An approval that predates the request
   does not count, even for the same SHA: a dashboard or config change
   does not change the SHA, so only a post-request approval proves the
   trusted policy produced it. Cross-check the check run on that head
   (`gh pr checks <N>`, or paginated
   `repos/Zeusse-Neumbi/pfsense-ha-lab/commits/<SHA>/check-runs`
   filtered to the `CodeRabbit` run), inspect paginated review
   comments (`pulls/<N>/reviews/<review-id>/comments`), confirm all
   conversation threads are resolved, and confirm required CI
   (`hygiene`/`python`/`pr-policy`) is green on the same head.
3. **Override sign-off is head-pinned:** the maintainer comment in
   step 3 of Activation covers only the SHA it names. If head changes
   (amend/push), that sign-off is invalid — re-run the checks above on
   the new head, confirm the override condition still holds, and post
   a renewed comment naming the new SHA before merging.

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
| Reviews stop after a few pushes | Auto-pause is disabled (`auto_pause_after_reviewed_commits: 0`); a manual `@coderabbitai pause` is the likely cause | `@coderabbitai resume` or `@coderabbitai review` |
| No `CodeRabbit` check at all | App not installed/enabled, lost webhook, or missing Checks/commit-status permission | Maintainer re-checks the dashboard installation and permissions, then `@coderabbitai full review`; if review cannot complete, documented override (a) applies (no branch-protection change) |
| "No files to review" / skipped | Every changed file matched `path_filters` (e.g. only images, captures, or `config.xml`) | Expected for artefact-only PRs; CI hygiene still forbids committing them |
| "Review rate limited" / review skipped, check passes | Allowance hit; the advisory check may pass, but no approval is granted (`approve_on_skipped_review: false`), so normal merge still needs CodeRabbit `APPROVED` or a documented override (required CI unaffected) | Wait for the window, then request a review manually |
| Check failed after a review error | Review errored (published summary, timeouts); `fail_commit_status: true` fails the advisory `CodeRabbit` check (not required CI) | `@coderabbitai full review` retries the same commit; if review cannot complete, documented override (a) applies |
| Config change seems ignored | Dashboard source is pinned to trusted `main` (by design), or a parse error fell back to defaults | `@coderabbitai configuration` prints the effective config; merge config changes via `main` |

Further reading: [status check semantics](https://docs.coderabbit.ai/pr-reviews/status-check),
[file/path filters](https://docs.coderabbit.ai/pr-reviews/which-files).
Evidence, bilingual, and secret rules that the path instructions enforce
are defined in `CONTRIBUTING.en.md`, `docs/en/06-evidence-policy.md`, and
`tools/check_i18n.py` / `tools/check_hygiene.py` / `tools/check_evidence.py`.
