# E04 — Stateful failover: pfsync ablation

Status: **de-scoped / skipped** (2026-12-17, maintainer decision; user-directed). No runs were executed and no E04 evidence is claimed; the report records the de-scope.

## Question
Does pfsync actually preserve established sessions across failover — and
does CARP alone (pfsync off) fail to?

## Hypothesis
H2: With pfsync ON, an SSH session and a 60 s iperf3 TCP stream through FW1
survive `virsh destroy fw1` (FW2 takes over, flows continue). With pfsync
OFF (snapshot `services-ready-pfsync-off`), both sessions break and must be
re-established, even though the VIP itself still fails over.

## Variables
- Independent (factorial): pfsync ON vs OFF × fault = power-off FW1.
- Controlled: same snapshot lineage, same traffic scripts, same timings.
- Dependent: SSH session survival (commands answered every 1 s?), iperf3
  completion + retransmit count, state-table presence on FW2
  (`pfctl -ss` count / specific flow).

## Procedure (summary, per cell)
1. Restore the cell's snapshot; steady state.
2. From `client`: open SSH to `web` host OS / linuxsrv and loop a command
   each second into a timestamped log; start `iperf3 -c <server> -t 60`.
3. Mid-session: `./harness/inject_fault.sh --apply poweroff-fw1`.
4. Record whether SSH/iperf survive; capture FW2 state table during takeover.

## Repetitions / pass criteria
n=5 per cell (10 runs). Pass: ON cell ≥4/5 full survival; OFF cell ≥4/5
breaks (contrast is the result). Any ambiguous cell is investigated, not
averaged away.

## Artifacts
metadata.json (incl. snapshot name = the factor), SSH logs, iperf3 JSON,
state-table dumps, ping log.
