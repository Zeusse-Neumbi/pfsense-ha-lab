# 01 — Research protocol

## Research question

Can a two-node pfSense cluster (CARP + pfsync + XMLRPC + VIPs + Kea DHCP HA)
on a single modest KVM host provide **stateful, measurable failover** —
quantified outage duration and survival of established sessions — under
planned maintenance, unplanned power loss, and single-link failures?

## Hypotheses (formulated before results)

- **H1 (CARP timing):** With advbase 1 / primary skew 1, both planned
  (maintenance mode) and unplanned (power-off) failover complete with a
  median ping outage ≤ 3 s at a 0.2 s ping interval.
- **H2 (statefulness):** With pfsync enabled, an established SSH session and
  an iperf3 TCP stream survive FW1 power-off; with pfsync disabled (ablation)
  they break. CARP alone does not preserve sessions.
- **H3 (NAT/VIP):** Outbound NAT to the WAN CARP VIP keeps return traffic
  flowing after failover; NAT to the physical WAN IP would strand it.
- **H4 (failure location):** Losing the LAN or WAN link demotes FW1
  (all VIPs follow); losing only SYNC does not move VIPs but freezes state
  and configuration replication (stale backup risk).

## Experimental design rules

1. **Steady state first.** A run starts only after 30 s with: FW1 MASTER,
   FW2 BACKUP, both Filter Host IDs visible, Kea HA both-online, clean pings.
2. **Snapshot reset.** Restore `services-ready` (CE 2.9.2) before every run;
   E04 uses its own derived snapshot `services-ready-pfsync-off`. `ha-working`
   is retained only as the pre-upgrade 2.7.2 rollback checkpoint.
3. **One independent variable per experiment** (see each E0X protocol).
4. **Repetitions:** n=5 screening; n=10 for timing experiments (E02, E03, E08).
   Report median / IQR / min / max — never a single anecdotal run.
5. **Append-only evidence.** Raw logs, pcaps and `metadata.json`
   (UTC time, versions, config SHA-256, snapshot name, git commit) per run in
   `results/raw/<run-id>/`. Corrections = new run-id.
6. **Terminology (ACM):** repeatability = same team/same setup; replicability
   = different team/same setup; reproducibility = different team/different
   setup. Artifacts target replicability.

## Build gates (no gate may be skipped)

| Gate | Criterion |
|---|---|
| G0 host | KVM/libvirt present; inventory recorded; disk headroom re-checked |
| G1 bridges | `br-lan/br-sync/br-cloud` + shims persist; throwaway container reachable on LAN and cloud |
| G2 golden FW1/FW2 | Fresh installs, identical interface order, SYNC pings both ways |
| G3 pfsync | Both Filter Host IDs in state-sync status on both nodes |
| G4 XMLRPC | Alias created on FW1 appears on FW2 |
| G5 CARP | FW1 MASTER / FW2 BACKUP for both VIPs; no INIT, no double-MASTER |
| G6 services | Lease via VIP; Kea HA online; NAT via WAN VIP; client reaches Internet + web |
| G7 harness | E01 executes unaided end-to-end |

## Threats to validity (to revisit in the report)

Virtualisation timing jitter; host CPU contention; double NAT on the WAN path
(pfSense VIP NAT, then host masquerade); absence of physical switch/ISP;
small samples; 0.2 s ping granularity; KVM-specific bridge behaviour vs
physical deployments (external validity).

## Sources

- Netgate pfSense Docs — High Availability, HA recipe, verifying failover,
  HA in virtual environments, troubleshooting HA.
- Docker Docs — macvlan driver (host-communication limit, shim workaround).
- libvirt — Network XML format (`type='bridge'` vs macvtap; `macTableManager`).
- Bajpai et al., *Dagstuhl Beginners Guide to Reproducibility for Experimental
  Networking Research* (arXiv:1902.02165).
- `pfsensible.core` Ansible collection (HA/VIP/DHCP-HA modules; sync handler).
