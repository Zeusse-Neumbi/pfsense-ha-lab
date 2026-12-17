# E07 — WAN VIP service continuity (port forward)

Status: **protocolised, not yet run**.

## Question
Does an inbound service published on the WAN CARP VIP (port-forward to the
web container) stay reachable from the cloud side across failover?

## Hypothesis
H7: With the port-forward destination bound to the WAN VIP (not a physical
WAN IP), `http://10.10.10.254:8080/` from `cloud-tester` survives FW1
power-off after the CARP transition, because both the VIP and the
outbound-NAT state follow the new MASTER.

## Variables
- Independent: FW1 up vs power-off (fault as in E03), duration 60 s.
- Controlled: snapshot `services-ready` + the E07 port-forward rule added and
   snapshotted as `services-ready-e07` before runs.
- Dependent: HTTP success rate @1 req/s from cloud-tester, outage window,
  response identity (web-root marker page) proving the same backend.

## Procedure (summary)
1. Steady state; loop `curl` every second from `cloud-tester` to the VIP
   URL into a timestamped log; verify marker page before fault.
2. `virsh destroy fw1` mid-loop; keep curling through failover + 20 s.
3. `virsh start fw1`; continue until 20 s clean after failback.
4. Negative control (1 run, clearly labelled): same test with the forward
   bound to FW1's physical WAN IP — expected to break (contrast for H3/H7).

## Repetitions / pass criteria
n=5 (+1 negative control). Pass: main cell recovers with only the CARP
transition gap; negative control breaks as predicted.

## Artifacts
metadata.json, curl timestamp log, NAT rule export, CARP state timeline.
