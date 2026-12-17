# E07 — WAN VIP service continuity (port forward)

Status: **verified 2026-12-17** (5 main runs + negative control r07, all pass; r07 supersedes r06). Main runs (rule bound to the WAN CARP VIP 10.10.10.254:8080): marker page verified, FW2 MASTER ~3 s, outage 3.078–3.227 s (median 3.155 s), 21 successful requests while FW1 was off, clean tail 20 s after failback. Negative control r07 (bound live to physical FW1 WAN 10.10.10.11 from `services-ready-e07`): physical URL baseline 4 successes at 1.0 s interval, 21 off-window samples all failures, clean tail, VIP URL baseline 0, final roles valid; supersedes r06 `20261217T173216Z-e07-r06` (0 successes, 5 failures). Evidence: main `results/raw/20261217T171511Z-e07-r01` … `20261217T172330Z-e07-r05`, negative r07 `results/raw/20261217T182812Z-e07-r07` (r06 retained unchanged).

## Question
Does an inbound service published on the WAN CARP VIP (port-forward to the
web container) stay reachable from the cloud side across failover?

## Hypothesis
H7: With the port-forward destination bound to the WAN VIP (not a physical
WAN IP), `http://10.10.10.254:8080/` from `cloud-tester` survives FW1
power-off after the CARP transition, because both the VIP and the
outbound-NAT state follow the new MASTER.

## Variables
- Independent: FW1 up vs power-off (fault as in E03), FW1 held off for the
  failover + 20 s specified in the Procedure (plus 20 s clean after failback).
- Controlled: snapshot `services-ready` + the E07 port-forward rule added and
   snapshotted as `services-ready-e07` before runs; the negative control starts
   from `services-ready-e07` and rebinds the rule to FW1's physical WAN IP
   before the fault.
- Dependent: HTTP success rate @1 req/s from cloud-tester, outage window,
  response identity (web-root marker page) proving the same backend.

## Procedure (summary)
1. Steady state; loop `curl` every second from `cloud-tester` to the VIP
   URL into a timestamped log; verify marker page before fault.
2. `virsh destroy fw1` mid-loop; keep curling through failover + 20 s.
3. `virsh start fw1`; continue until 20 s clean after failback.
4. Negative control (clearly labelled; r07 supersedes r06): same test with
   the forward bound to FW1's physical WAN IP — expected to break (contrast
   for H3/H7).

## Repetitions / pass criteria
n=5 (+ negative control; r07 supersedes r06). Pass: main cell recovers with
only the CARP transition gap; negative control breaks as predicted.

## Artifacts
metadata.json, curl timestamp log, NAT rule export, CARP state timeline.
