# E01 — Baseline state and configuration synchronisation

Status: **protocolised, not yet run** (Phase 10 harness).

## Question
Does the cluster reach and hold a verifiable steady state, and how fast does
a configuration change made on FW1 appear on FW2?

## Hypothesis
H0-baseline: FW1 MASTER / FW2 BACKUP on both VIPs; both Filter Host IDs
visible on both nodes; an alias created on FW1 appears on FW2 within 10 s.

## Variables
- Independent: create + remove a test alias (`LAB_E01`) on FW1 only.
- Controlled: snapshot `services-ready`, no faults, steady state verified.
- Dependent: sync latency (s), CARP states, pfsync Host-ID sets, Kea HA status.

## Procedure (summary)
1. Restore `services-ready`; verify steady state (`harness/check_steady_state.sh`).
2. Create alias `LAB_E01` on FW1; poll FW2 every 0.5 s until it appears.
3. Remove it on FW1; poll until disappearance on FW2.
4. Capture `Status > CARP` evidence on both nodes.

## Repetitions / pass criteria
n=5. Pass: alias appears/disappears on FW2 in ≤10 s every time; no INIT or
double-MASTER observed. Failures are logged as findings, not hidden.

## Artifacts
`results/raw/<run-id>/`: metadata.json, alias poll log, CARP screenshots/text.
