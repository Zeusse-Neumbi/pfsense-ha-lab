# E06 — DHCP/Kea failover

Status: **verified 2026-12-17** (10 runs, all pass: 5 control + 5 fault). Control: offered 10.10.20.150, gateway/DNS VIP 10.10.20.254, server-id 10.10.20.252, time-to-lease median 0.575 s (0.571–1.177), lease active on both nodes with the same expiry, no duplicate active address/MAC. Fault (FW1 destroyed; single-attempt probes repeated until FW2 served a lease): time from power-off median 62.253 s (IQR 1.231, 61.058–63.092; matches Kea max-response-delay 60 s), 21–24 attempts, server-id 10.10.20.253, offer .150 with VIP gateway/DNS, lease visible on FW2 during the fault and converged to both nodes after FW1 restart, Kea HA peers online before/after. Evidence: control `20261217T141337Z-e06-r01` … `20261217T141958Z-e06-r05`, fault `20261217T142134Z-e06-r01` … `20261217T143626Z-e06-r05`.

## Question
Can LAN clients obtain/renew leases from FW2 while FW1 is down, given Kea
hot-standby HA over the SYNC link — and what does DHCP advertise?

## Hypothesis
H6: With Kea HA enabled and the LAN scope advertising gateway/DNS =
`10.10.20.254` (the VIP), a client that releases/renews while FW1 is powered
off still gets a valid lease from FW2 (after the partner-down detection
window), and `Status > DHCP Leases` on both nodes shows both peers online
before the fault.

## Variables
- Independent: FW1 up vs powered off (`virsh destroy`) at renew time.
- Controlled: snapshot `services-ready` (Kea HA configured), short test lease.
- Dependent: lease success/time-to-lease, offered gateway/DNS values,
  Kea HA partner state transitions, lease visibility on FW2.

## Procedure (summary)
1. Steady state; record Kea HA status screenshot/text on both nodes.
2. In `client` container: `dhclient` release+renew with FW1 up (control).
3. Repeat renew with FW1 destroyed; time it; capture offered options.
4. Restart FW1; verify lease databases converge (same lease on both).

## Repetitions / pass criteria
n=5 per cell. Pass: renew succeeds in both cells; offered gateway/DNS are
the VIP in both; no lease is offered twice. Failure mode to document if hit:
partner-down delay (seconds) — report its distribution, do not tune it away
mid-experiment.

## Artifacts
metadata.json, dhclient logs with timestamps, Kea HA status captures,
lease table exports from both nodes.
