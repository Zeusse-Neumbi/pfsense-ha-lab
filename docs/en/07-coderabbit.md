# 07 — CodeRabbit automated review

[Français](../fr/07-coderabbit.md)

CodeRabbit is an AI reviewer bot that comments on pull requests. In this
repository it runs **as a GitHub App, not as a GitHub Actions workflow**: the
`CodeRabbit` check on a PR is a check run owned by the `coderabbitai` app
(not `github-actions`), and no workflow file, secret, or token in this repo
is involved in producing it. This document records what is configured in
[`.coderabbit.yaml`](../../.coderabbit.yaml) (repository root), how to
activate it, and the merge gate it now enforces.

**Policy: never merge without CodeRabbit approval.** A PR may only merge
when its head commit carries a completed CodeRabbit review **and** a real
GitHub `APPROVED` review from `coderabbitai[bot]` (see "Merge rule"
below). This gate applies only once the activation steps below have
pinned a trusted configuration source and verified a fresh bot approval;
until then it is not yet active. A green `CodeRabbit` check alone is not
approval: check success
only means a review attempt ended, and its findings stay advisory unless
the approval gate below turns them into a block.

## How it runs here

- The GitHub App installed on `Zeusse-Neumbi/pfsense-ha-lab` posts the
  `CodeRabbit` check run (and, when `review_progress` is on, its progress)
  directly on each PR head commit, and — with Automatic Approvals enabled
  — submits its verdict as a genuine GitHub review. The repo-side input
  is only the version-controlled `.coderabbit.yaml` file, read by
  CodeRabbit when it reviews; a same-repository PR from a member may be
  reviewed against its own branch file, but trusted activation (see
  "Activation steps") pins the configuration source to the trusted
  `main`/default branch and/or dashboard global overrides, so a PR
  branch cannot weaken the policy it is judged against.
- There is deliberately **no** `coderabbit` job in
  `.github/workflows/ci.yml`. Duplicating the app with a CLI workflow would
  need an API-key secret this repository does not have, would burn the same
  per-developer review allowance, and would risk the required checks. The
  deterministic gates stay in CI, and `make check` stays offline and
  stdlib-only.
- Gating is two-layered, because neither layer alone is sufficient:
  - `reviews.fail_commit_status: true` — a review that stops because of
    an error is reported as a **failed** check, so errors block. Without
    it, an errored review ended neutral and passed.
  - `reviews.auto_approvals.enabled: true` (Automatic Approvals, an
    Essentials plan or higher — "Essentials+") — CodeRabbit submits a real GitHub review:
    `APPROVED` only when the latest commit's review completed, required
    threads are resolved, pre-merge checks pass, and configured risk
    limits are satisfied; `REQUEST_CHANGES` when there are blocking
    findings. It never merges anything itself.
  - `approve_on_skipped_review: false` — skipped reviews (draft, file
    limit, …) withhold approval. Never set this to `true`.
  - `max_merge_risk: low` — a configured risk limit requires a merge-risk
    assessment covering the current commit. A PR whose files are all
    excluded by `path_filters` gets no assessment, so approval is withheld
    for it rather than submitted without any risk assessment.
  - `allow_author_approval: false` — the PR author cannot approve their
    own PR with `@coderabbitai approve`. Never set this to `true`.
  - Skipped, rate-limited, errored, and cancelled reviews all withhold
    approval. Note the asymmetry: rate-limited reviews never *fail* the
    `CodeRabbit` check, so the check can be green while approval is
    withheld — which is exactly why the required-approving-review rule
    below exists.

## Merge rule (branch protection on `main`)

`main` requires the status checks `hygiene`, `python`, `pr-policy`, and
`CodeRabbit` (strict: the branch must be up to date), **and** 1 approving
review with dismiss-stale-reviews on new pushes. GitHub branch protection
cannot pin the approving reviewer's identity — any identity's approval
satisfies that rule — so it does **not** by itself enforce this policy.
The merge procedure below must therefore verify that the `APPROVED`
review on the current head commit was authored by `coderabbitai[bot]`
(if a ruleset or code-owner rule can pin the required approver identity,
use it as well, but do not rely on it alone). This is a solo-author
repository, so in practice the required approval is the `coderabbitai[bot]`
`APPROVED` review — there is no human approver to fall back on.

The head commit of a PR may merge only when **all** of these hold:

1. all required checks are green, including `CodeRabbit`;
2. the `CodeRabbit` check is `Finished`/success — not neutral, skipped,
   rate-limited, paused, or cancelled;
3. `coderabbitai[bot]` has submitted an `APPROVED` review on that head
   commit — verify via the REST reviews endpoint
   (`gh api --paginate repos/Zeusse-Neumbi/pfsense-ha-lab/pulls/<N>/reviews`)
   that a review has `user.login` exactly `coderabbitai[bot]`, `state`
   exactly
   `APPROVED`, and `commit_id` exactly the current head SHA before
   merging; an approval from any other identity does not count (any new
   push dismisses it and spends review allowance). `--paginate` fetches
   every page, so the current-head approval is not omitted when a PR has
   more than 30 reviews. Do not compare
   `gh pr view --json reviews` output instead: that GraphQL query exposes
   `author.login` (`coderabbitai`, without `[bot]`), which never equals
   the REST `user.login`;
4. all review conversation threads are resolved; and
5. the branch is up to date with `main`, with no admin bypass.

If CodeRabbit cannot complete a review — queued, rate-limited, errored,
cancelled, paused, or skipped — **do not merge**. Wait for the allowance
window to refill (`@coderabbitai reviews remaining?`), then
`@coderabbitai full review`; resolve the findings, push them as one batch,
and read the new approval before merging. Never work around a missing
approval by setting `approve_on_skipped_review: true`, by using the
author `@coderabbitai approve` shortcut, or by an admin bypass. If the
plan lacks Automatic Approvals (Essentials+ and a seat are required),
merges stay blocked until the plan/seat is resolved — escalate to the
maintainer; do not bypass.

## Observed status (2026-12-15, read-only inspection)

- The app **is** installed: PRs carry a `CodeRabbit` check run from app
  `coderabbitai`, and `coderabbitai[bot]` posts comments and reviews.
- PR #33 completed its review; PRs #34–#37 sat `queued` ("Review queued")
  and #38 ended `cancelled`. Several PRs were merged without CodeRabbit
  approval before this policy took effect — at that time `CodeRabbit` was
  advisory only (`auto_approvals.enabled: false`,
  `fail_commit_status: false`) and not a required check. That is the
  lesson this configuration now encodes: a green or absent CodeRabbit
  signal must never again be read as "reviewed".
- The queued/cancelled wording points to **review capacity** (the
  per-developer rolling allowance on free/seat plans), not to this repo's
  CI: several PRs were opened and pushed within minutes on the same
  morning, and every push spends a review. From inside the repo this
  cannot be distinguished with certainty from an incomplete dashboard
  signup, a missing seat, or missing app permissions — the maintainer
  checks below settle it.

## Configuration summary

Schema V2 (validated against the official
[`schema.v2.json`](https://coderabbit.ai/integrations/schema.v2.json);
see [configuration reference](https://docs.coderabbit.ai/reference/configuration)
and [configuration file guide](https://docs.coderabbit.ai/configuration/file)):

| Setting | Value here | Why |
|---|---|---|
| `language` / `tone_instructions` | `en-US`, concise rule-citing tone | Code, templates, and commits are English-canonical in this repo |
| `reviews.profile` | `chill` | Review tone only; it does not affect gating (approval/waiting) |
| `reviews.high_level_summary` | `true` (+ instructions) | Summary must call out bilingual twins, evidence runs, secrets, linked issue |
| `reviews.abort_on_close` | `true` | Stop work on a closed/merged PR |
| `reviews.review_progress` / `commit_status` | `true` / `true` | Visible `CodeRabbit` check run, commit-status fallback kept |
| `reviews.fail_commit_status` | `true` | An errored review fails the required check and blocks merging (rate-limited reviews never fail the check; approval is withheld instead) |
| `reviews.auto_approvals.enabled` | `true` | Submit a real GitHub review: `APPROVED` only on a completed latest review with resolved threads, passing pre-merge checks, and satisfied risk limits; `REQUEST_CHANGES` for blocking findings. Never merges |
| `reviews.auto_approvals.approve_on_skipped_review` | `false` | Skipped reviews withhold approval; never set to `true` |
| `reviews.auto_approvals.max_merge_risk` | `low` | A configured limit requires a merge-risk assessment of the current commit, so an excluded-only PR (no assessment) withholds approval instead of approving unassessed |
| `reviews.auto_approvals.allow_author_approval` | `false` | The PR author cannot `@coderabbitai approve` their own PR; approval must come from a completed review |
| `reviews.auto_review.enabled` | `true` | Review PRs automatically on open |
| `reviews.auto_review.drafts` | `false` | Drafts are skipped by default; marking ready triggers the first review |
| `reviews.auto_review.base_branches` | `["^main$"]` | Explicit target (`main` is also the default branch, so this is belt-and-braces) |
| `reviews.auto_review.auto_pause_after_reviewed_commits` | `0` | Never auto-pauses (`0` disables the auto-pause): every push is reviewed, so the required `CodeRabbit` check and its approval never skip on later pushes. The plan is consumption-based and PR reviews are exempt from the included-review limit, so there is no allowance to conserve here. A manual `@coderabbitai pause` is still possible; a pause is **not** an approval — no approval is submitted for unreviewed pushes; `@coderabbitai resume` re-enables |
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
required checks — including `CodeRabbit` and the approval settings in
this file — and the Conventional-Commits/issue-linkage conventions.

## Activation steps (maintainer / orchestrator)

Merging `.coderabbit.yaml` is necessary but not sufficient — the app side
and branch protection live outside the repo. The approval merge rule is
**not active yet**: do not enforce it, or merge in reliance on it, until
trusted policy activation and a fresh bot approval have been verified
(steps 1–2). The merge that first lands this file on `main` is the
bootstrap step that makes that possible.

1. **Activate trusted policy first (maintainer-controlled).** In the
   CodeRabbit dashboard ([app.coderabbit.ai](https://app.coderabbit.ai)),
   confirm the organization exists, this repository is enabled, the PR
   author holds a seat, and the plan includes Automatic Approvals
   (**Essentials+**; without it no bot `APPROVED` review is ever submitted
   and merges stay blocked — escalate, do not bypass). Confirm the GitHub
   App installation grants the permissions it needs to post check runs or
   commit statuses, comment on PRs, and submit reviews (Checks or Commit
   statuses read/write, plus Pull requests read/write). Before relying on
   any PR-branch configuration, set the configuration source to the
   trusted `main`/default branch and/or enable dashboard global overrides
   mirroring this file (`reviews.auto_approvals.enabled: true`,
   `reviews.fail_commit_status: true`,
   `reviews.auto_approvals.max_merge_risk: low`,
   `reviews.auto_approvals.approve_on_skipped_review: false`,
   `reviews.auto_approvals.allow_author_approval: false`). When the
   Default branch is the configuration source, also leave "Allow
   configuration changes from trusted PRs" **off** in the dashboard, so a
   trusted PR cannot change `.coderabbit.yaml` (for example to remove the
   merge-risk limit) and then be approved under its own weakened policy.
   The global
   overrides are essential while `main` still carries the old file that
   disables approvals: a `main` source alone would then read a policy
   that can never approve, so the configuration PR could not obtain the
   verdict the new rule requires. Do not rely on a same-repository
   PR-branch source alone — it lets a PR test its own file, but also lets
   later PRs weaken the policy they are judged against.
2. **Verify a fresh approval before enforcing the merge rule.** Open or
   push a test PR (the configuration PR itself can serve, judged under
   the step-1 dashboard policy). Before requesting the review, record
   the current head SHA and the latest existing `coderabbitai[bot]`
   review (`submitted_at`/`id`) from the paginated REST reviews endpoint
   (`gh api --paginate repos/Zeusse-Neumbi/pfsense-ha-lab/pulls/<N>/reviews`);
   the requested review is the one submitted **after** that point.
   Comment `@coderabbitai configuration` to print the resolved
   configuration, `@coderabbitai full review` to force a fresh review,
   wait for that requested review to finish, and verify via the same
   paginated endpoint that a **new** review from `coderabbitai[bot]`
   with state `APPROVED` and `commit_id` exactly the current head SHA
   was submitted after the request (a later review `id`/`submitted_at`
   than the one recorded beforehand). An approval that predates the
   review request does not satisfy this check, even when it is for the
   same head SHA — changing dashboard settings does not change the SHA,
   so a pre-request approval proves nothing about the trusted policy.
   Until that is verified the approval gate is not active: do
   not merge in reliance on it and do not turn on the branch-protection
   approval requirement; fix the plan/seat/permissions/source instead —
   never bypass, and never weaken the settings to obtain an approval.
3. **Bootstrap-merge this configuration, then enforce.** Merge this
   configuration PR — the bootstrap step that lands the policy file on
   `main`; the step-1 dashboard policy is what lets it earn the verified
   `APPROVED` in step 2. After the merge, confirm the configuration
   source is the trusted `main`/default branch (keeping the step-1
   global overrides as a backstop), and re-verify as in step 2 on a
   fresh test PR that `coderabbitai[bot]` `APPROVED`s the current head
   under the `main`-sourced configuration. Only then, in GitHub branch
   protection for `main`, require the status checks `hygiene`, `python`,
   `pr-policy`, and `CodeRabbit` with strict up-to-date branches, require
   1 approving review with dismissal of stale approvals on new pushes,
   require conversation resolution, and apply the rules to administrators
   too (no admin bypass). Branch protection cannot pin the approver's
   identity (an approval from anyone satisfies it), so the merge
   procedure must additionally verify — via the paginated REST reviews
   endpoint above, comparing `user.login` (`coderabbitai[bot]`), `state`
   (`APPROVED`) and `commit_id` (the current head SHA) — that such an
   approval exists on the current head SHA immediately before merging
   (`gh pr view --json reviews` reports the GraphQL `author.login`,
   `coderabbitai`, and is not comparable); use a ruleset/code-owner rule
   pinning the approver identity too, if available. Because this is a
   solo-author repo, the effective approver is `coderabbitai[bot]`. From
   then on the rule is preserved: a PR-branch edit to `.coderabbit.yaml`
   alone cannot weaken the trusted policy it is judged against.
4. Spend allowance deliberately: batch commits into one push, keep WIP
   PRs as drafts, and use `@coderabbitai pause` / `resume` on long-lived
   branches (see [rate limits](https://docs.coderabbit.ai/management/rate-limits)
   and [when reviews run](https://docs.coderabbit.ai/pr-reviews/when-reviews-run)).
   Every push dismisses the previous approval and spends allowance, so
   read the approval on the head commit immediately before merging.

## Local alternative (optional, not in CI)

The [CodeRabbit CLI](https://docs.coderabbit.ai/cli/agent-mode) can review
local changes before a PR is opened (`coderabbit review --agent`) and can
validate this file (`coderabbit config validate`). It needs a browser
login or, headless, an API key — which is why it is **not** wired into
GitHub Actions here: the repository has no such secret, and the GitHub App
already reviews every PR. `make check` intentionally does not validate
`.coderabbit.yaml` either: the tools under `tools/` are stdlib-only and
PyYAML is not guaranteed on the CI runner. Validate the file locally with
whichever of these is available, and inspect the live PR/check/protection
state read-only with `gh`:

```bash
python3 -c 'import yaml; yaml.safe_load(open(".coderabbit.yaml"))'   # syntax
coderabbit config validate                                             # if the CLI is installed
mkdir -p /tmp/opencode && curl -fsSL https://coderabbit.ai/integrations/schema.v2.json -o /tmp/opencode/schema.v2.json
python3 -c 'import json,yaml,jsonschema; jsonschema.validate(yaml.safe_load(open(".coderabbit.yaml")), json.load(open("/tmp/opencode/schema.v2.json")))'
gh pr checks <N>                                                       # check states on the head commit
gh pr view <N> --json headRefOid --jq .headRefOid                      # current head SHA
gh api --paginate repos/Zeusse-Neumbi/pfsense-ha-lab/pulls/<N>/reviews --jq '.[] | select(.user.login == "coderabbitai[bot]" and .state == "APPROVED") | .commit_id'  # bot APPROVED commit_id(s): must include the head SHA (REST user.login; not gh pr view author.login)
gh api repos/Zeusse-Neumbi/pfsense-ha-lab/branches/main/protection     # required checks + approvals
```

## Troubleshooting

| Symptom | Likely cause | Action |
|---|---|---|
| Check stuck `queued` / "Review queued" | Allowance exhausted or no capacity (per-developer rolling limit); several PRs/pushes in a short window | `@coderabbitai reviews remaining?`, wait for the window to refill, batch pushes; check seats/plan in the dashboard. Do not merge: no approval exists |
| No review on a draft PR | `auto_review.drafts: false` (by design) | Mark ready for review, or comment `@coderabbitai review` |
| Review stops after a few pushes | Not the auto-pause: `auto_pause_after_reviewed_commits: 0` disables it, so reviews never auto-pause after a set number of commits. A manual `@coderabbitai pause`, an exhausted allowance, or a skipped review paused it instead. A pause is not an approval | `@coderabbitai resume`; the new push is then reviewed and approval re-read on the head commit |
| No `CodeRabbit` check at all | App not installed/enabled, lost webhook, or missing Checks/commit-status permission | Maintainer re-checks the dashboard installation and permissions, then `@coderabbitai full review` |
| "No files to review" / skipped | Every changed file matched `path_filters` (e.g. only images, captures, or `config.xml`), or the review was otherwise skipped | Expected for artefact-only PRs; CI hygiene still forbids committing them. With `approve_on_skipped_review: false` no approval is submitted for a skipped review, and with `max_merge_risk: low` approval is withheld for an excluded-only PR because it has no merge-risk assessment — do not merge such a PR into `main` without a completed, assessed review |
| "Review rate limited" but check passes | Allowance hit; rate-limited reviews never fail the check, but approval is withheld | Do not merge on the green check. Wait for the window, then `@coderabbitai full review` |
| Check failed / error | Review errored (published summary, timeouts); with `fail_commit_status: true` the required check fails | `@coderabbitai full review` retries the same commit; fix findings, push as one batch, re-read approval |
| `REQUEST_CHANGES` or no `APPROVED` review | Blocking findings, unresolved threads, or an unreviewed/stale head commit | Resolve the findings and threads, push as one batch, and read the fresh approval on the new head commit. Every push dismisses the old approval |
| Reviews complete but never approve | Plan lacks Automatic Approvals (Essentials+ required), a dashboard override disables it, or risk limits are unmet | Maintainer fixes plan/seat/dashboard config source; do not bypass and do not enable `approve_on_skipped_review` |
| Config change seems ignored | Dashboard global overrides/config source override the repo file, or a parse error silently fell back to defaults | `@coderabbitai configuration` prints the effective config; check the PR summary for a parsing warning |

Further reading: [status check semantics](https://docs.coderabbit.ai/pr-reviews/status-check),
[automatic approvals](https://docs.coderabbit.ai/pr-reviews/automatic-approvals),
[file/path filters](https://docs.coderabbit.ai/pr-reviews/which-files).
Evidence, bilingual, and secret rules that the path instructions enforce
are defined in `CONTRIBUTING.en.md`, `docs/en/06-evidence-policy.md`, and
`tools/check_i18n.py` / `tools/check_hygiene.py` / `tools/check_evidence.py`.
