# E08 — CARP timing sensitivity (advbase / advskew)

Status: **in progress** (runs started 2026-12-17; derived snapshots `services-ready-timingA/B/C` boot-verified). Optional extension after E02/E03.

## Question
How do CARP advertising parameters trade off detection speed against
stability? What does advbase=2 cost in outage time vs the default advbase=1?

## Hypothesis
H8: Failover outage scales with advbase (median outage ≈ advbase + skew
window). advbase=2 roughly doubles the detection gap vs advbase=1, while
chatter (heartbeats/s observed on the bridge) halves. Skew 1 vs 100 on the
primary does not change FW2's takeover time materially (it governs
preemption preference, not backup detection).

## Variables
- Independent: profile A (base 1, skew 1/101) vs profile B (base 2, skew 1/101);
  one-off profile C (base 1, skew 100 on FW1) to test the skew claim.
- Controlled: snapshot lineage per profile (`services-ready-timingA/B/C`),
  fault = power-off FW1 as in E03, ping @0.2 s.
- Dependent: outage distribution (failover), heartbeat rate measured by
  `tcpdump proto 112` on `br-lan`, any flapping events in 5 min idle.

## Procedure (summary)
1. Restore profile snapshot; steady state; 60 s idle capture (flap check +
   baseline heartbeat rate).
2. Ping loop; `virsh destroy fw1`; measure outage; `virsh start fw1`.
3. Repeat; restore next profile; identical procedure.

## Repetitions / pass criteria
n=10 per profile A/B, n=5 for C. Pass: ordering A < B in median outage and
rate_B ≈ rate_A / 2. Report full distributions; this experiment quantifies
the knob, it does not "tune to pass".

## Artifacts
metadata.json (profile in `carp_profile` field), ping logs, heartbeat-rate
pcap summaries, idle flap logs.
