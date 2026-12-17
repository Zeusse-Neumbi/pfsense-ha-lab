# E03 — Unplanned failover (power loss)

Status: **protocolised, not yet run**.

## Question
How long is the outage when FW1 loses power without warning, and does
failback on power restoration behave identically to planned failover (E02)?

## Hypothesis
H1: Median ping outage on power-off ≤5 s (slightly worse than planned,
E02); on restart, FW1 preempts to MASTER with outage ≤3 s once heartbeats
resume.

## Variables
- Independent: `virsh destroy fw1` then `virsh start fw1`.
- Controlled: snapshot `services-ready`, advbase 1 / skew 1, ping as in E02.
- Dependent: lost-ping count/duration both directions; FW2 time-to-MASTER;
  FW1 boot-to-MASTER time; demotion value after return (must be 0).

## Procedure (summary)
1. Steady state; start timestamped ping to LAN VIP and to cloud tester.
2. `./harness/inject_fault.sh --apply poweroff-fw1`; keep ping running.
3. Verify FW2 MASTER and continued connectivity; `virsh start fw1`.
4. Verify FW1 MASTER again; record demotion sysctl; stop ping after 20 s clean.

## Repetitions / pass criteria
n=10. Pass: H1 holds; no run ends split-brain (both MASTER) after FW1 return;
no stuck demotion. Compare distributions E02 vs E03 (planned vs unplanned).

## Artifacts
metadata.json, ping logs (LAN + WAN), virsh timestamps, CARP/demotion evidence.
