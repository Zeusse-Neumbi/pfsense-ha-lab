# E04 — Stateful failover: pfsync ablation

Status: **verified 2026-12-18**. E04 was de-scoped on 2026-12-17 and
reinstated per user request on 2026-12-18; n=5 per cell (10 runs), all runs
`outcome_matches=true`. **H2 supported:** with pfsync ON the sessions
survived 5/5; with pfsync OFF they broke 5/5.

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
1. Restore the cell's snapshot; steady state. The OFF cell restores
   `services-ready-pfsync-off` and runs the gate with
   `STEADY_STATE_PFSYNC=off` (asserts pfsync configuration off and
   `pfsync0` without `syncdev`; CARP, Kea and VIP checks unchanged).
2. From `lab-client` (10.10.20.100, sessions routed through the firewall
   VIPs/NAT): open SSH to the E04 server (`lab-e04-server`, 10.10.10.102)
   and loop a command every 1 s for 60 ticks into a timestamped log; start
   `iperf3 -c 10.10.10.102 -t 60 -b 20M -J` (20 Mbit/s cap to avoid
   saturating the virtual NIC; the server is restarted per run).
3. Mid-session: `./harness/inject_fault.sh --apply poweroff-fw1`; FW1 stays
   off for the rest of the session.
4. Record whether SSH/iperf survive; capture FW2 state table during takeover.

The optional E04 server is managed with
`harness/e04-server.sh start|stop|status`: `lab-e04-server` on lab-cloud at
10.10.10.102, key-only sshd + iperf3, host public key mounted read-only (no
secret in the image or repository). Every run restores its snapshot and
passes its gate before traffic.

## Repetitions / pass criteria
n=5 per cell (10 runs). Pass: ON cell ≥4/5 full survival; OFF cell ≥4/5
breaks (contrast is the result). Any ambiguous cell is investigated, not
averaged away.

## Results (2026-12-18)
ON cell (snapshot `services-ready`, snapshot = the factor; 5 runs
`20261218T002418Z-e04-r01` … `20261218T003439Z-e04-r05`): SSH survived 5/5
(60/60 ticks; max tick gap 4.327–4.390 s, median 4.385, IQR 0.035), iperf3
completed 5/5 (150,077,440 bytes each; retransmits 97–141, median 116), FW2
matching states 10 before / 10 after failover, LAN VIP outage median 2.712 s
(IQR 0.001, 2.712–3.336), FW2 takeover median 2.984 s (2.715–3.384).

OFF cell (snapshot `services-ready-pfsync-off`; 5 runs, chronological
`20261218T004335Z-e04-r03`, `20261218T004648Z-e04-r04`,
`20261218T005002Z-e04-r05`, `20261218T005659Z-e04-r01`,
`20261218T010013Z-e04-r02`): SSH broke 5/5 (exit 255 after 5–6 ticks),
iperf3 broke 5/5 (timeout killed at 95 s, exit -9, no completion or bytes),
FW2 matching states 0 before / 0 after failover (FW1 baseline 10), LAN VIP
outage median 2.921 s (IQR 0.414, 2.526–3.336), FW2 takeover median 3.066 s
(2.826–3.595). The VIP still failed over in both cells, so the contrast
isolates state synchronization.

Snapshots: ON `services-ready` (pfsync-on baseline). OFF
`services-ready-pfsync-off`, derived from `services-ready` on 2026-12-18 via
`e04-pfsync-off.yml` (boot-verified gate 17/17 PASS; playbook rerun
idempotent `changed=0`), config SHA-256 fw1
`7654247673c74e722df96f7c99b02349d067a370cba9feef46acba65a5c27784`, fw2
`72796ff1af61f2bdf21cbbbf1a87e8ffa992eedf8322a3e64e54acb922221f34`, config
backup `20261218T002230Z` (hashes only, never contents). Prep/evidence PRs
#164 (gate variant, `e04-pfsync-off.yml`, E04 server), #165 (playbook assert
fix), #166 (analyzer), #167 (ON evidence), #168 (OFF evidence).

## Artifacts
metadata.json (incl. snapshot name = the factor and cell=pfsync-on/off),
SSH logs, iperf3 JSON, state-table dumps, ping log, run summary.
