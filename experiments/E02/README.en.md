# E02 — Planned failover (maintenance mode)

Status: **protocolised, not yet run**.

## Question
How long is the service interruption when FW1 voluntarily demotes itself
(maintenance mode), and when it later reclaims MASTER?

## Hypothesis
H1: Median outage ≤3 s for failover and ≤3 s for failback at a 0.2 s ping
interval (timestamped pings client → LAN VIP).

## Variables
- Independent: fault type = maintenance-mode enter/leave on FW1.
- Controlled: snapshot `services-ready`, advbase 1 / skew 1, no background traffic.
- Dependent: lost-ping count and duration (failover, failback), time for
  FW2→MASTER / FW1→MASTER transitions.

## Procedure (summary)
1. Steady state; start `ping -D -i 0.2 10.10.20.254` from `client` container.
2. `./harness/inject_fault.sh --apply planned-fw1`; timestamp the action.
3. Verify FW2 MASTER; leave maintenance mode; verify FW1 MASTER again.
4. Stop ping ≥20 s after failback; export log + CARP states.

## Repetitions / pass criteria
n=10. Report median/IQR/min/max per direction. Pass: H1 holds and TCP
connectivity to web container is continuous (new connections succeed
throughout; session survival is E04's question, not this one's).

## Artifacts
metadata.json, timestamped ping log, transition timestamps, screenshots.
