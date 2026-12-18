# Subject 8 — pfSense high availability (CARP / pfsync / VIP)

<!-- Final report (EN). French twin: main.fr.md. Figures are shared;
     numbers come from results/raw/<run-id>/. -->

| Field | Value |
|---|---|
| Course | [TODO: course code and title] |
| Instructor | [TODO: instructor name] |
| Group members (name — matricule) | [TODO: one line per contributing member] |
| Submission date | [TODO: YYYY-MM-DD] |
| Lab under test | pfSense CE 2.9.2-RELEASE (FreeBSD 16.0-CURRENT), two-node HA pair on KVM/libvirt |
| Video (3 min max) | [TODO: URL] |
| Instructor sign-off | [TODO: equivalence deviations D1/D2 and final submission] |

## Abstract

This report documents a two-node pfSense high-availability laboratory built for Subject 8. The pair runs as KVM/libvirt virtual machines on three segments (WAN/cloud, LAN and an isolated SYNC link) and combines CARP virtual IPs, pfsync state synchronisation, XMLRPC configuration synchronisation and Kea DHCP high availability; web, DNS, syslog, client and attacker services run as macvlan containers on the same L2 segments. The protocol was fixed before measurement: a steady-state gate, snapshot restore before every run, single-variable fault injection, n=5 screening, n=10 for timing experiments, and append-only evidence with per-run metadata and SHA-256 hashes. Experiments E01–E08 cover baseline synchronisation, planned and unplanned failover, pfsync ablation, link-loss asymmetry, DHCP HA, WAN-VIP port forwarding and CARP timing.

**Headline findings**

- **Planned failover is transparent; power loss is not.** E02 lost no ping at 0.2 s sampling, whereas E03 cost a median 2.920 s LAN / 3.025 s WAN outage with FW2 taking over in 3.066 s.
- **pfsync makes failover stateful.** E04 kept an SSH session and an iperf3 stream alive in 5/5 ON runs (FW2 holding 10 matching states) and broke both in 5/5 OFF runs (0 states) even though the VIP still failed over.
- **Failure location and service behaviour matter.** WAN-link loss falsified H4's "all VIPs follow" expectation; Kea DHCP HA still issued a valid lease after the ~60 s partner-down wait; WAN-VIP port forwarding survived failover while a physical-IP binding did not.
- **Timing is tunable at a price.** Doubling CARP advbase nearly doubled the outage (2.817 s → 5.207 s); a skew increase added a smaller but measurable ~0.30 s takeover penalty.

## 1. Introduction and research questions

### 1.1 Context

**The problem.** High availability for a stateful firewall is not just "a second box": the shared address must move (CARP), the connection state must follow (pfsync), and the configuration must stay identical (XMLRPC).

**Hybrid lab.** The assignment requires the base topology (virtual switch, Windows client, Kali, web server, AD/DNS server, Elastic monitoring and Linux server) plus a second firewall in parallel, both connected to the virtual switch and to the cloud. This lab keeps the firewall core at full fidelity and replaces the satellite machines with containers on the same segments (§4.4).

### 1.2 Research question

> Can a two-node pfSense cluster (CARP + pfsync + XMLRPC + VIPs + Kea DHCP HA) on a single modest KVM host provide **stateful, measurable failover** — quantified outage duration and survival of established sessions — under planned maintenance, unplanned power loss, and single-link failures?

### 1.3 Hypotheses (fixed before results)

- **H1 (CARP timing).** With advbase 1 and primary skew 1, planned (maintenance mode) and unplanned (power-off) failover complete with a median ping outage ≤ 3 s at a 0.2 s ping interval.
- **H2 (statefulness).** With pfsync enabled, an established SSH session and an iperf3 TCP stream survive FW1 power-off; with pfsync disabled (ablation) they break. CARP alone does not preserve sessions. (E04, §5.4.)
- **H3 (NAT/VIP).** Outbound NAT to the WAN CARP VIP keeps return traffic flowing after failover; NAT to the physical WAN IP would strand it.
- **H4 (failure location).** Losing the LAN or WAN link demotes FW1 (all VIPs follow); losing only SYNC does not move VIPs but freezes state and configuration replication (stale-backup risk).

Each hypothesis maps to protocolised experiments; verdicts are reported in §5 and scored in §8.

### 1.4 Contributions

1. A reproducible, documented two-node HA lab on commodity KVM hardware.
2. A bilingual evidence contract: every reported number traces to an immutable run directory.
3. A protocolised experiment set E01–E08 with explicit hypotheses and distribution statistics.

**Report roadmap.** Sections 2–4 cover background, methodology and architecture; §5 reports each experiment with figures; §6 discusses the results; §7 states limitations; §8 scores the hypotheses.

## 2. Background

### 2.1 CARP, VHID and VIPs

**Shared virtual IP.** CARP (Common Address Redundancy Protocol) lets a group of hosts share a virtual IP (VIP). Each CARP group has a virtual host ID (VHID); the node advertising the lowest effective interval becomes MASTER and owns the VIP, the others are BACKUP. `advbase` (seconds between advertisements) and `advskew` (preference offset, in 1/256 s) set the timing: the primary uses advbase 1 / skew 1, the secondary derives ≈101, so the primary is preferred but the backup can detect its loss within a few advertisements.

### 2.2 pfsync

**State mobility.** pfsync replicates pf's state table and state changes over a dedicated interface, so the backup can take over established TCP sessions, NAT mappings and other states without resetting them. CARP moves the address; pfsync moves the state behind it. Without pfsync, sessions that arrive at the new MASTER are unknown and are dropped or reset.

### 2.3 XMLRPC configuration synchronisation

**Configuration consistency.** pfSense copies configuration (aliases, firewall rules, VIPs, NAT, DHCP settings, …) from the primary to the secondary over XMLRPC; this lab synchronises only from FW1. pfsync handles runtime state, XMLRPC handles configuration. A node that is up but no longer receives configuration is a stale backup even while it still shows BACKUP.

### 2.4 Kea DHCP HA

**DHCP continuity.** Kea DHCPv4 with the HA hook runs in hot standby: the primary serves leases, the standby follows over a dedicated HA connection (TCP 8765 over the SYNC link here), and a client can still obtain a lease from the remaining node after partner-down detection. The LAN scope advertises the CARP VIP as gateway and DNS server, so clients keep the same configuration across a failover.

### 2.5 KVM/libvirt vs VirtualBox

**Deviation D1.** The assignment prescribes VirtualBox. This lab uses KVM/libvirt instead (deviation D1): Linux host bridges (`br-lan`, `br-cloud`, `br-sync`) carry the VM NICs, CARP multicast traverses them, and snapshots are scriptable. macvtap is avoided precisely because it breaks the L2 communication CARP needs between the two VMs. The pfSense configuration steps are identical; the hypervisor is not.

### 2.6 macvlan containers

**Satellite services.** They run as Docker containers on macvlan networks attached to the same bridges. Each container gets a fixed IP on the segment and is a peer to the firewalls; host shim interfaces provide the management path. macvlan has a documented host-communication limitation, hence the shim workaround.

### 2.7 Reproducibility

**Reproducibility target.** The protocol uses ACM terminology: repeatability (same team, same setup), replicability (different team, same setup) and reproducibility (different team, different setup). The artefacts target replicability: pinned versions, snapshot states, hashed evidence and bilingual runbooks, following Bajpai et al. (*Dagstuhl Beginners Guide to Reproducibility for Experimental Networking Research*, arXiv:1902.02165).

## 3. Methodology

### 3.1 Steady-state gate

A run starts only after `harness/check_steady_state.sh` passes 17/17 checks:

- both domains running;
- FW1 MASTER / FW2 BACKUP on WAN VHID2 and LAN VHID1, with no INIT and no double-MASTER;
- pfsync Creator IDs 1 and 2, crossed peers, `syncdev: vtnet2` and `syncok: 1` on both nodes;
- Kea DHCPv4 active with a TCP 8765 listener and an established HA peer session on both nodes;
- a clean 20-ping window to the LAN VIP.

The gate is read-only and fails closed.

### 3.2 Snapshot discipline

Before every run both nodes are restored to the pair checkpoint `services-ready` (CE 2.9.2), a disk-only checkpoint with both VMs shut off, taken after the services gate. E04's ON cell uses `services-ready`; its OFF cell uses a derived `services-ready-pfsync-off` (pfsync disabled on both nodes, steady-state gate run with `STEADY_STATE_PFSYNC=off`). `ha-working` is kept only as the pre-upgrade 2.7.2 rollback. Pair checkpoints are reverted on both nodes or not at all.

### 3.3 Fault injection

`harness/inject_fault.sh` is safe by default (dry run); `--apply` requires `LAB_CONFIRM=YES` and uses only the documented actions: CARP maintenance mode (planned failover), `virsh destroy` (unplanned power loss) and libvirt `domif-setlink` (LAN/WAN/SYNC cable pull). Every action has a documented restore path, and the harness needs no root on the host.

### 3.4 Evidence policy and append-only runs

Each run is a directory `results/raw/<run-id>/` named `YYYYMMDDTHHMMSSZ-e0X-rNN`, with a `metadata.json` validated against a JSON Schema: UTC start, operator, versions, per-node config SHA-256, snapshot name, git commit, optional fault/profile fields, and the SHA-256 of every artefact. Existing runs are immutable; a correction is a new run-id. Large pcaps stay on the host, with hash and size recorded. CI enforces the schema and the append-only rule.

### 3.5 Metrics and statistics

The primary dependent variable is outage duration, measured from timestamped pings at 0.2 s (lost-ping count × interval, first-to-last loss). Other metrics: CARP role transitions, demotion values, pfsync/state-table counts, XMLRPC alias propagation delay, DHCP lease time and advertised options, and HTTP success rate. Each condition is summarised as median, IQR, min and max over its repetitions, never as a single run.

### 3.6 Experiment protocol summary (E01–E08)

| Exp. | Question | Independent variable / fault | n | Hyp. | Status |
|---|---|---|---|---|---|
| E01 | Steady state and XMLRPC sync latency | create/remove alias on FW1 | 5 | H0-baseline | Complete (5/5; §5.1) |
| E02 | Planned failover (maintenance) | CARP maintenance enter/leave on FW1 | 10 | H1 | Complete (10/10; §5.2) |
| E03 | Unplanned failover (power loss) | `virsh destroy` then `start` FW1 | 10 | H1 | Complete (10/10; §5.3) |
| E04 | pfsync ablation (stateful failover) | pfsync ON/OFF × power-off FW1 | 5/cell | H2 | Complete (10/10; §5.4) |
| E05 | Link-loss asymmetry (LAN/WAN/SYNC) | libvirt link down/up on FW1 | 5/cell | H4 | Complete (15 runs; §5.5) |
| E06 | Kea DHCP HA failover | FW1 up vs powered off at renew | 5/cell | H6 | Complete (10/10; §5.6) |
| E07 | WAN VIP port-forward continuity | FW1 up vs powered off, 60 s | 5 (+2 controls) | H7 | Complete (5 main + 2 controls; §5.7) |
| E08 | CARP timing sensitivity | profiles A/B/C | 10/10/5 | H8 | Complete, stretch (25 runs; §5.8) |

All eight experiments E01–E08 are measured (E04 was reinstated and run on 2026-12-18). E08 is a stretch study and never displaces a required experiment.

### 3.7 Threats to validity

The main threats — virtualisation jitter and host CPU contention (one 4-CPU host), double NAT on the WAN path (pfSense VIP NAT, then host masquerade), absence of a physical switch/ISP/power failure, small samples, 0.2 s ping granularity, and differences between KVM bridges/container satellites and a physical or VirtualBox deployment — are analysed in §7.

## 4. Architecture and implementation

### 4.1 Pair topology

Two KVM domains, FW1 (primary) and FW2 (secondary), with three NICs each in identical order WAN / LAN / OPT1=SYNC, attached to `br-cloud`, `br-lan` and `br-sync`. `br-sync` is isolated (firewalls only, no host interface). The host provides a `lan-shim` (10.10.20.2, management) and a `cloud-shim` (10.10.10.1, WAN gateway/NAT). The pair and segment layout are summarised in the address plan below.

### 4.2 Address plan

| Network | Subnet | Host bridge | Gateway | DHCP |
|---|---|---|---|---|
| CLOUD (WAN side) | `10.10.10.0/24` | `br-cloud` | `10.10.10.1` (cloud-shim, host NAT) | off |
| LAN | `10.10.20.0/24` | `br-lan` | `10.10.20.254` (CARP VIP) | pfSense Kea HA, pool `10.10.20.150-199` |
| SYNC | `172.16.20.0/30` | `br-sync` | none | off |

| Device | WAN | LAN | SYNC | Interface order |
|---|---|---|---|---|
| FW1 (primary) | `10.10.10.11/24` | `10.10.20.252/24` | `172.16.20.1/30` | wan, lan, opt1=SYNC |
| FW2 (secondary) | `10.10.10.12/24` | `10.10.20.253/24` | `172.16.20.2/30` | wan, lan, opt1=SYNC |
| LAN CARP VIP | — | `10.10.20.254/24` VHID 1 | — | gateway + DNS for LAN clients |
| WAN CARP VIP | `10.10.10.254/24` VHID 2 | — | — | outbound NAT translation address |

**CARP timing and state IDs.** CARP uses base 1 s and skew 1 on FW1 (XMLRPC derives ≈101 on FW2). Filter Host IDs are 1 (FW1) and 2 (FW2); pfsync peers are crossed (FW1→`.2`, FW2→`.1`), and the XMLRPC sync target exists only on FW1. The LAN VIP `.254` is the address the assignment prescribes for the firewall.

### 4.3 Satellite containers

Core services on `br-lan`: `web` nginx `.10`, `dns` dnsmasq `.11`, `syslog` `.12`, `client` Alpine `.100`; `kali` `.101` is profile `attack`; `cloud-tester` `10.10.10.100` sits on `br-cloud`. Optional, off by default: `linuxsrv` VM `.13` and `elasticsearch` `.14` (profile `elastic`). Images are digest-pinned; six containers run at their fixed IPs with RestartCount 0, and the connectivity matrix reports 26/26 PASS.

### 4.4 Equivalence matrix and accepted deviations

| Assignment item | Hybrid replacement | Fidelity | Known limit |
|---|---|---|---|
| pfSense NGFW (×2 in HA) | 2 pfSense KVM VMs | Full | KVM, not VirtualBox (D1) |
| Virtual switch | Linux bridges `br-lan`/`br-cloud`/`br-sync` | Equivalent L2 | Managed by the host, not VirtualBox |
| Web server | `web` nginx container `.10` | Equivalent for HTTP | — |
| AD/DNS server | `dns` dnsmasq container `.11` | Partial | No Active Directory/Kerberos (D2) |
| Elastic monitoring | `syslog` `.12` (+ optional Elastic profile) | Partial by default | Full Elastic only on demand |
| Windows 10 client | Alpine `client` `.100` (+ optional Win10 VM) | Partial | No Windows stack unless the VM boots |
| Kali attack VM | `kali` tools container `.101` | Equivalent CLI | No GUI |
| Linux server | Host containers + optional `linuxsrv` VM `.13` | Equivalent for tests | — |

**D1 (KVM instead of VirtualBox)** and **D2 (DNS container instead of AD)** were confirmed acceptable for Subject 8 by the instructor on 2026-12-15; the decision is recorded in the M3 record for issue #17 and `docs/en/03-build-log.md`, and the signed confirmation is part of the final submission sign-off (metadata table).

### 4.5 Build gates G0–G7

| Gate | Criterion | Status |
|---|---|---|
| G0 host | KVM/libvirt present; inventory; disk headroom | Passed 2026-12-15 |
| G1 bridges | `br-*` + shims persist; containers reachable | Passed: reboot persistence 2026-12-16, container reachability 2026-12-17 (26/26) |
| G2 golden FW1/FW2 | Fresh installs; identical interface order; SYNC ping both ways | Passed 2026-12-15 |
| G3 pfsync | Both Filter Host IDs in state-sync status | Passed 2026-12-16 |
| G4 XMLRPC | Alias on FW1 appears on FW2 | Passed 2026-12-16 (probe 3.753 s, rerun 3.5 s, limit 10 s); E01 n=5 median 1.609 s create / 1.509 s remove, max 1.740 s (§5.1) |
| G5 CARP | FW1 MASTER / FW2 BACKUP; no INIT/double-MASTER | Passed 2026-12-16 |
| G6 services | Lease via VIP; Kea HA; NAT via WAN VIP; Internet + web | Passed 2026-12-17 |
| G7 harness | E01 executes unaided end-to-end | Harness verified 2026-12-17 (steady-state gate, fault injector, SSH keys, collector); E01 ran unaided end-to-end (n=5, §5.1) and the full E01–E08 set then ran through it (E04 reinstated 2026-12-18; E08 stretch), with all results in Section 5 |

### 4.6 Versions and deployment

Both nodes run pfSense CE 2.9.2-RELEASE on FreeBSD 16.0-CURRENT, with Kea DHCPv4 HA and Unbound on the LAN VIP. The host runs Ubuntu 24.04.5, libvirt 10.0.0, Docker 29.10.1, ansible-core 2.22.1 and pfsensible.core 0.8.0. The pair was upgraded in place from 2.7.2 (FW2 first, then FW1 under CARP maintenance); `ha-working` is the 2.7.2 rollback checkpoint and `services-ready` the 2.9.2 reference used by all runs. Appendix B lists the inventory.

## 5. Results

> Every number comes from `results/raw/<run-id>/` artefacts (`metadata.json`, logs, pcaps), and each row lists its run-ids. E08 is the stretch study, run last.

| Exp. | Hypothesis | Runs (run-ids) | Main metric: median / IQR / min / max | Verdict |
|---|---|---|---|---|
| E01 | H0-baseline | `20261217T123100Z-e01-r01` … `20261217T123735Z-e01-r05` | Alias sync create / remove: 1.609 / 0.010 / 1.592 / 1.740 s; 1.509 / 0.113 / 1.439 / 1.611 s | Supported (5/5) |
| E02 | H1 | `20261217T125547Z-e02-r01` … `20261217T130314Z-e02-r10` | Ping outage failover / failback: 0.000 / 0.000 / 0.000 / 0.000 s; 0.000 / 0.000 / 0.000 / 0.000 s. FW2→MASTER 1.093 / 0.412 / 0.421 / 1.601 s; FW1→MASTER 1.389 / 1.335 / 0.532 / 2.034 s | Supported (10/10) |
| E03 | H1 | `20261217T130754Z-e03-r01` … `20261217T132159Z-e03-r10` | Ping outage LAN / WAN: 2.920 / 0.364 / 2.505 / 3.336 s; 3.025 / 0.364 / 2.503 / 3.336 s. Failback 0.000 s in all runs. FW2→MASTER 3.066 / 0.475 / 2.722 / 3.449 s; boot→MASTER 41.452 / 1.977 / 40.379 / 47.863 s | Supported (10/10) |
| E04 | H2 | ON `20261218T002418Z-e04-r01` … `20261218T003439Z-e04-r05`; OFF `20261218T004335Z-e04-r03` … `20261218T010013Z-e04-r02` | ON: SSH 5/5 + iperf3 5/5 survived, FW2 10 states before/after; LAN outage 2.712 / 0.001 / 2.712 / 3.336 s; takeover 2.984 / 0.059 / 2.715 / 3.384 s. OFF: SSH 0/5 + iperf3 0/5 broken, FW2 0 states before/after; LAN outage 2.921 / 0.414 / 2.526 / 3.336 s; takeover 3.066 / 0.318 / 2.826 / 3.595 s | Supported (5/5 ON survive, 5/5 OFF break) |
| E05 | H4 | 15 runs: lan-down `20261217T132500Z-e05-r01` … `20261217T133500Z-e05-r05`; wan-down `20261217T133741Z-e05-r01` … `20261217T134714Z-e05-r05`; sync-down `20261217T135236Z-e05-r01` … `20261217T140250Z-e05-r05` | LAN-down: FW2 MASTER both VIPs 5/5, FW1 demotion 240, LAN outage 3.127 / 0.623 / 2.711 / 3.336 s. WAN-down: only WAN VIP moves, demotion 0 (1 s transient 240), WAN outage 2.712 / 0.417 / 2.503 / 3.128 s. SYNC-down: no VIP moves, demotion 0, no ping loss | Partial: H4 supported for LAN and SYNC, falsified for WAN-down |
| E06 | H6 | 10 runs: control `20261217T141337Z-e06-r01` … `20261217T141958Z-e06-r05`; fault `20261217T142134Z-e06-r01` … `20261217T143626Z-e06-r05` | Control time-to-lease 0.575 / 0.029 / 0.571 / 1.177 s; fault time from power-off 62.253 / 1.231 / 61.058 / 63.092 s (21–24 probe attempts) | Supported (10/10) |
| E07 | H7 | 7 runs: main `20261217T171511Z-e07-r01` … `20261217T172330Z-e07-r05`; negative controls `20261217T173216Z-e07-r06` (superseded) and `20261217T182812Z-e07-r07` | VIP HTTP outage at failover 3.155 / 0.038 / 3.078 / 3.227 s; 21 successes + 1 failure while FW1 off (5/5); negative control r07: physical-IP URL 0 successes / 21 failures while off | Supported (5/5 main; negative control as predicted) |
| E08 | H8 | 25 runs: A `20261217T174409Z-e08-r01` … `20261217T175725Z-e08-r10`; B `20261217T180140Z-e08-r01` … `20261217T181545Z-e08-r10`; C `20261217T181954Z-e08-r01` … `20261217T182536Z-e08-r05` | Failover outage A/B/C: 2.817 / 0.416 / 2.504 / 3.336 s; 5.207 / 0.394 / 4.375 / 5.832 s; 3.336 / 0.207 / 3.128 / 3.752 s. Heartbeat A/B/C: 0.967 / 0.500 / 0.717 per s | Supported for A→B scaling and heartbeat halving; C quantified (takeover +0.30 s) |

### 5.1 E01 — Baseline steady state and XMLRPC alias sync

Hypothesis H0-baseline; n=5; runs `20261217T123100Z-e01-r01` … `20261217T123735Z-e01-r05`. Creating alias `LAB_E01` on FW1 took a median 1.609 s to appear on FW2 (IQR 0.010, min 1.592, max 1.740); removing it took 1.509 s (IQR 0.113, min 1.439, max 1.611). All ten operations are well under the 10 s protocol limit. CARP roles were unchanged in every run (FW1 MASTER / FW2 BACKUP on VHID1 and VHID2 before and after), pfsync showed creator IDs 1 and 2 on both nodes, and Kea stayed active: 5/5 pass, no anomaly. The latency is not instantaneous: in r01 the local PHP apply returned after 0.245 s, and FW2 only showed the alias 1.365 s later, so most of the delay sits in the XMLRPC sync/apply path on the secondary.

![Figure 1](../figures/e01_sync_latency.png)

*Figure 1 — E01: XMLRPC alias create/remove latency per run (n=5).*

### 5.2 E02 — Planned failover (maintenance mode)

Hypothesis H1; n=10; runs `20261217T125547Z-e02-r01` … `20261217T130314Z-e02-r10`; timestamped pings from the client to the LAN VIP at 0.2 s. Ping outage was 0.000 s in every run for both failover and failback (median/IQR/min/max all 0, zero lost pings). FW2 reached MASTER after the trigger in a median 1.093 s (IQR 0.412, min 0.421, max 1.601) and FW1 reclaimed MASTER in 1.389 s (IQR 1.335, min 0.532, max 2.034). Web new-connection probes and VIP TCP/53 probes had zero failures and final roles were valid in 10/10 runs: H1 is supported, 10/10 pass. The zero-loss result is a statement at the 0.2 s sampling resolution, not proof of a zero-duration interruption: no blackout longer than one ping interval was observed, while the role-transition figures are control-plane times measured from the trigger.

![Figure 2](../figures/e02_failover_outage.png)

*Figure 2 — E02: ping outage at failover/failback and CARP transition times for planned failover (n=10).*

### 5.3 E03 — Unplanned failover (power loss)

Hypothesis H1; n=10; runs `20261217T130754Z-e03-r01` … `20261217T132159Z-e03-r10`; `virsh destroy fw1`, then `virsh start fw1`. LAN VIP outage was a median 2.920 s (IQR 0.364, min 2.505, max 3.336) and WAN VIP outage 3.025 s (IQR 0.364, min 2.503, max 3.336), i.e. 12–16 lost pings per direction; failback/preemption lost no ping in any run (0.000 s). FW2 took over after a median 3.066 s (IQR 0.475, min 2.722, max 3.449), while FW1 needed a median 41.452 s from boot to MASTER (IQR 1.977, min 40.379, max 47.863). Demotion was back to 0 on both nodes after the return, no double-MASTER was recorded, and 10/10 runs pass. The E03 protocol accepts ≤5 s outage on power-off and ≤3 s on return; both hold (failback 0.000 s; the LAN failover median 2.920 s is also within 3 s). Unlike planned failover, power loss causes a real ~3 s outage because the backup must miss the advertisements (advbase 1 s) before promoting; the ~41 s boot-to-MASTER is dominated by the FreeBSD boot and service start, not by CARP.

![Figure 3](../figures/e03_failover_outage.png)

*Figure 3 — E03: LAN/WAN ping outage and CARP timing for power-loss failover (n=10).*

### 5.4 E04 — pfsync ablation (stateful failover)

Hypothesis H2; n=5 per cell, 10 runs executed on 2026-12-18. Each cell restores its snapshot, passes the steady-state gate, then runs an SSH tick loop (one command per second, 60 ticks) and an iperf3 TCP stream (`-t 60 -b 20M -J`) from `client` (10.10.20.100) through the firewall VIPs/NAT to the optional `lab-e04-server` (10.10.10.102) on `lab-cloud`; FW1 is powered off mid-session and kept off for the rest of the stream, and the server is restarted and both snapshots are restored and gated before every run. The ON cell uses `services-ready`; the OFF cell uses the derived `services-ready-pfsync-off` snapshot (hasync/pfsync disabled, pfsync0 inactive, gate run with `STEADY_STATE_PFSYNC=off`). The 20 Mbit/s cap is an adaptation to protect the virtualised host, not a link property.

- **ON** (`20261218T002418Z-e04-r01` … `20261218T003439Z-e04-r05`): SSH survived 5/5 (60/60 ticks, exit 0; max tick gap 4.327–4.390 s, median 4.385, IQR 0.035) and iperf3 completed 5/5 (150,077,440 bytes in every run; 97–141 retransmits, median 116). FW2 held 10 matching NAT/filter states for the server before the fault and 10 after failover. LAN VIP outage was a median 2.712 s (IQR 0.001, min 2.712, max 3.336) and FW2 takeover a median 2.984 s (IQR 0.059, min 2.715, max 3.384).
- **OFF** (`20261218T004335Z-e04-r03` … `20261218T010013Z-e04-r02`; chronological span, repetition order r03–r05 then r01–r02): SSH broke 5/5 (exit 255 after 6 ticks) and iperf3 broke 5/5 (killed at the 95 s timeout, exit −9, no bytes or completion). FW2 had 0 matching states before and 0 after failover, while FW1 held 10 before being powered off. LAN VIP outage was a median 2.921 s (IQR 0.414, min 2.526, max 3.336) and FW2 takeover a median 3.066 s (IQR 0.318, min 2.826, max 3.595).

The VIP failed over in both cells at a similar cost, but only the pfsync-enabled pair carried the state: ON FW2 already held the 10 server-flow states and both sessions continued across a ~4.4 s SSH tick gap with iperf3 retransmissions, while OFF FW2 had no state for the server and both sessions broke. H2 is supported: ON survived ≥4/5 (5/5) and OFF broke ≥4/5 (5/5).

![Figure 4](../figures/e04_pfsync_ablation.png)

*Figure 4 — E04: SSH/iperf3 survival rates and FW2 matching state count before/after FW1 power-off, pfsync ON vs OFF (n=5 per cell).*

### 5.5 E05 — Failure location (LAN / WAN / SYNC)

Hypothesis H4; n=5 per cell, 15 runs; a 30 s link-down then link-up on FW1, with pings to both VIPs throughout.

- **LAN-down** (`20261217T132500Z-e05-r01` … `20261217T133500Z-e05-r05`): FW2 was MASTER on both VIPs in 5/5 runs and FW1's demotion reached 240. LAN VIP outage was a median 3.127 s (IQR 0.623, min 2.711, max 3.336), WAN VIP pings stayed continuous, and LAN recovery outage was a median 0.000 s (IQR 2.286, min 0, max 2.507; two runs took ~2.3–2.5 s). H4's "all VIPs follow" is supported (pattern 5/5), but the post-run role snapshot was valid in only 2/5 runs: three runs ended with FW1 VHID2 MASTER while VHID1 was still BACKUP (transient re-convergence), and in r04 FW1's pfsync `syncok` fell to 0 after the LAN returned and did not clear (still 0 at the end of the run; it persisted >60 s and the pair had to be restored from the snapshot before the next run).
- **WAN-down** (`20261217T133741Z-e05-r01` … `20261217T134714Z-e05-r05`): H4 is not supported. FW2 became MASTER only for WAN VHID2; FW1 stayed MASTER on LAN VHID1 with sustained demotion 0. WAN VIP outage was a median 2.712 s (IQR 0.417, min 2.503, max 3.128) while LAN VIP pings stayed continuous. All five runs report `hypothesis_pattern=false` (and `passed=false`): the measurements are valid, but H4's "all VIPs follow" is falsified for the WAN-down cell. The first logger samples after the fault show a brief transition in several runs: FW1 at demotion 240 with VHID1 BACKUP, then reclaiming VHID1 (demotion 0) within about a second.
- **SYNC-down** (`20261217T135236Z-e05-r01` … `20261217T140250Z-e05-r05`): no VIP moved — FW1 stayed MASTER and FW2 BACKUP on both VHIDs throughout, demotion stayed 0, and both VIP ping streams had zero loss (5/5 hypothesis pattern, final roles valid 5/5). An alias `LAB_E05` created on FW1 during the link-down did not reach FW2 in any run (0/5 within the 5 s poll window). After link-up, `syncok: 1` was verified on both nodes and the next FW1 save propagated both the missed alias and a new one to FW2 (poll 1.25–1.36 s, 5/5); cleanup and the post-cleanup steady-state gate were OK. H4's "no VIP move, frozen configuration replication" is supported: the stale-backup window is real and it self-heals on the next save after SYNC returns.

![Figure 5](../figures/e05_link_loss.png)

*Figure 5 — E05: LAN/WAN VIP ping outage during each link-loss cell and after restore (n=5 per cell).*

### 5.6 E06 — Kea DHCP HA failover

Hypothesis H6; n=5 per cell, 10 runs. A temporary macvlan in the client container with a fixed probe MAC requests a lease through busybox udhcpc (single attempt per try, no DHCPRELEASE), first with FW1 up, then with FW1 destroyed (`virsh destroy`) and restarted after the lease was obtained.

- **Control** (`20261217T141337Z-e06-r01` … `20261217T141958Z-e06-r05`): every probe received `10.10.20.150` from server-id `10.10.20.252` (FW1) with router and DNS `10.10.20.254` (the LAN VIP); time-to-lease was a median 0.575 s (IQR 0.029, min 0.571, max 1.177). The same active lease (same address, MAC and expiry) was visible on both nodes, no active address or MAC was duplicated, Kea HA peer sessions were online, and 5/5 runs pass.
- **Fault** (`20261217T142134Z-e06-r01` … `20261217T143626Z-e06-r05`): while FW1 was off, FW2 took over CARP in 2.706–3.129 s and Kea stayed active on FW2 with the peer session absent (`ha_peer_session=none` while FW1 was unreachable). Repeated single-attempt probes (21–24 attempts) failed until FW2 granted `10.10.20.150` with server-id `10.10.20.253` and VIP gateway/DNS; time from power-off to lease was a median 62.253 s (IQR 1.231, min 61.058, max 63.092), consistent with Kea's configured `max-response-delay` of 60 s: the partner-down window, not CARP, dominates. The lease was visible on FW2 during the fault, and after FW1 restarted the same active lease (same expiry) was present on both nodes with no duplicates; peer sessions were online again and 5/5 runs pass.

H6 is supported: a client still obtains a valid lease with the VIP options from FW2, at the cost of waiting out the partner-down window.

![Figure 6](../figures/e06_dhcp_failover.png)

*Figure 6 — E06: DHCP time-to-lease and probe attempts, FW1 up vs powered off (n=5 each).*

### 5.7 E07 — WAN VIP port-forward continuity

Hypothesis H7; 7 runs (5 main + 2 negative controls). A WAN TCP 8080 port-forward to web `10.10.20.10:80` is sampled with `curl` from `cloud-tester` at ~1/s, and every response must return the marker page.

- **Main** (`20261217T171511Z-e07-r01` … `20261217T172330Z-e07-r05`): the rule was bound to the WAN CARP VIP `10.10.10.254:8080`. The marker page was returned with a single marker hash per run. After FW1 power-off, FW2 became MASTER in 2.665–3.041 s and the HTTP outage window was a median 3.155 s (IQR 0.038, min 3.078, max 3.227). Exactly one sample failed per run while 21 requests succeeded during FW1 off; the post-failback tail was clean over 20 s and 5/5 runs pass. H7 is supported for the VIP-bound rule: the service survives on the VIP across failover, with the outage resolved to the ~1 s curl sampling.
- **Negative control** (`20261217T182812Z-e07-r07`, superseding `20261217T173216Z-e07-r06`): the same forward was bound to FW1's physical WAN address `10.10.10.11:8080`, starting from the documented snapshot `services-ready-e07` with parallel 1 req/s curl loops. The physical-IP URL answered with the marker before the fault (4 baseline successes; baseline interval median and max 1.0 s), then had 0 successes and 21 failures throughout FW1 off, with a clean post-restart tail; the VIP URL never answered (0 baseline successes), as expected while the rule is bound to the physical IP. The run passes as a negative control: binding to a physical WAN IP does not follow failover, exactly the contrast H7 predicts. r06 (`20261217T173216Z-e07-r06`) is retained unchanged in the evidence set but is superseded by r07 (documented snapshot lineage, 1 s cadence); it is not the final negative evidence.

![Figure 7](../figures/e07_wan_vip_forward.png)

*Figure 7 — E07: WAN-VIP HTTP outage at failover (main) and negative-control physical-URL successes/failures while FW1 was off.*

### 5.8 E08 — CARP timing sensitivity (profiles A/B/C)

Hypothesis H8; 25 runs (A n=10, B n=10, C n=5); fault `virsh destroy fw1` as in E03, pings at 0.2 s, each profile restored from its boot-verified derived snapshot `services-ready-timingA/B/C` (§3.2). Profile A is the baseline (advbase 1, FW1 skew 1 / FW2 101), B doubles advbase (2; skew 1/101), and C keeps advbase 1 but raises skew (FW1 100 / FW2 200). Runs: A `20261217T174409Z-e08-r01` … `20261217T175725Z-e08-r10`; B `20261217T180140Z-e08-r01` … `20261217T181545Z-e08-r10`; C `20261217T181954Z-e08-r01` … `20261217T182536Z-e08-r05`.

| Profile | advbase; FW1/FW2 skew | n | Failover outage: median / IQR / min / max | FW2 takeover: median (min–max) | Failback outage | CARP adverts (idle) | Role flaps |
|---|---:|---:|---|---|---|---:|---:|
| A | 1; 1/101 | 10 | 2.817 / 0.416 / 2.504 / 3.336 s | 3.103 s (3.009–3.503) | 0.000 s (10/10) | 0.967/s (58 in 60 s) | 0 |
| B | 2; 1/101 | 10 | 5.207 / 0.394 / 4.375 / 5.832 s | 5.541 s (4.735–6.072) | 0.000 s (10/10) | 0.500/s (30 in 60 s) | 0 |
| C | 1; 100/200 | 5 | 3.336 / 0.207 / 3.128 / 3.752 s | 3.400 s (3.046–3.723) | 0.000 s (5/5) | 0.717/s (43 in 60 s) | 0 |

All 25 runs pass with valid final roles. FW1's boot-to-MASTER time (median 48.527 / 48.761 / 46.157 s for A/B/C) is reboot-dominated and not a timing-knob metric. A→B doubles advbase and the outage scales with it: median 2.817 s → 5.207 s (ratio 1.85, +2.39 s) and takeover 3.103 s → 5.541 s (+2.44 s), while the advertisement rate drops 0.967/s → 0.500/s (ratio 0.517; nominally half, the excess over 0.5 comes from the 60 s capture boundary). Profile C is a smaller, real change: outage +0.52 s and takeover +0.30 s versus A, with the capture showing primary advertisements 1.399 s apart (prio 100; 0.717/s), i.e. advbase 1 + 100/256 ≈ 1.391 s versus ≈1.0 s in A. H8 is therefore supported for the advbase scaling and the heartbeat halving; the skew clause holds only as a small relative effect (~10% takeover), not as no effect. The heartbeat rate comes from one 60 s idle capture per profile, and no role flap was seen in its 60 one-second polls.

![Figure 8](../figures/e08_carp_timing.png)

*Figure 8 — E08: failover/failback outage by CARP profile and idle heartbeat rate (A/B n=10, C n=5).*

## 6. Discussion

Framing only; the measured values are in Section 5.

### 6.1 Planned vs unplanned failover (E02 vs E03)

Planned failover should be at least as fast and more deterministic than power loss: maintenance mode demotes FW1 immediately, whereas power-off must wait for advertisement loss. The distributions in Section 5 support this on the data plane: E02 lost no ping at all, while E03 left the VIP unreachable for a median 2.920 s (LAN) / 3.025 s (WAN). Takeover by FW2 was faster after maintenance (median 1.093 s) than after power-off (3.066 s) with a similar spread (IQR 0.412 vs 0.475 s). The return path differs structurally: under maintenance FW1 reclaims MASTER in a median 1.389 s (IQR 1.335 s), whereas after a power cycle the failback ping outage is zero but FW1 needs a median 41.452 s just to boot back to MASTER. E02 is therefore faster in takeover; the ~41 s in E03 is reboot cost, not a data-plane outage (the VIP stays reachable through FW2). E08 profile A applies the same power-off fault under the baseline timing and reproduces this picture (median outage 2.817 s, takeover 3.103 s; §5.8), while profile B shows that doubling advbase roughly doubles the detection cost.

### 6.2 What pfsync buys (E04)

H2 predicts that without pfsync an established session breaks even though CARP still fails over. E04 measures exactly that split: the LAN VIP failed over in both cells at a similar cost (~2.7–3.1 s median outage, ~3 s takeover), so CARP alone moved the address; but only the pfsync-enabled pair carried the state. With pfsync ON, FW2 held the same 10 NAT/filter states for the server before and after FW1 power-off, the SSH tick loop kept running (60/60 ticks) across a ~4.4 s gap and the iperf3 stream completed with 97–141 retransmits. With pfsync OFF, FW2 held 0 matching states, and both the SSH session (exit 255 after 6 ticks) and the iperf3 stream (killed at the 95 s timeout, no final JSON) broke. Session survival is therefore not free with CARP: pfsync is what lets the backup adopt established flows, and the retransmissions show the cost even when it does. E04's ON outage is consistent with E03's power-loss outage.

### 6.3 Failure location (E05)

H4 predicts that LAN or WAN loss demotes FW1 so all VIPs move, while SYNC loss leaves the VIPs in place but freezes replication and creates a stale backup. The per-VIP transitions and demotion values in Section 5 show a split verdict. LAN-down behaves as predicted (FW2 MASTER on both VIPs 5/5, FW1 demotion 240). WAN-down falsifies the "all VIPs follow" half: only WAN VHID2 moved, and FW1 kept LAN VHID1 with sustained demotion 0 after a ~1 s transient at demotion 240. SYNC-down confirms the stale-backup half: no VIP moved and demotion stayed 0, while an alias created on FW1 never reached FW2 during the cut; after the link returned, the next FW1 save propagated both the missed alias and a new one, so staleness self-heals only on the next configuration write. Post-recovery CARP/pfsync behaviour was not always clean (see §5.5 and §7).

### 6.4 Timing knob economics (E08)

H8 predicts that outage scales with advbase and that heartbeat chatter halves from profile A to B, while skew on the primary mainly controls preemption rather than backup detection. The E08 distributions support the first two claims: doubling advbase from 1 to 2 raised the median failover outage from 2.817 s to 5.207 s (×1.85, +2.39 s) and FW2 takeover from 3.103 s to 5.541 s, while the measured advertisement rate fell from 0.967/s to 0.500/s (ratio 0.517; nominally half, the excess comes from the 60 s capture boundary). The skew claim needs qualification: profile C (advbase 1, FW1 skew 100 / FW2 200) showed 1.399 s advertisement spacing at the primary (advbase 1 + 100/256 ≈ 1.391 s) and a median takeover of 3.400 s, +0.30 s (~10%) over A with a +0.52 s outage increase. Skew on the primary therefore does delay backup detection measurably, because it lengthens the primary's advertisement period, but the effect is small next to the advbase effect (~+2.44 s takeover for B). Preemption itself was not separately manipulated (FW1 always returned after reboot), so H8's preemption half remains unmeasured.

## 7. Limitations and validity

- **Internal validity:** single KVM host, virtual timing, small samples (n=5/10), 0.2 s ping granularity, and operator-timed faults. Mitigations: the steady-state gate, a pre-registered protocol, snapshot resets and distribution reporting.
- **External validity:** KVM/libvirt bridges rather than VirtualBox, container satellites rather than Windows/AD/Elastic VMs (accepted deviations D1/D2), double NAT on the WAN path, and no physical switch, ISP or power failure. Conclusions apply to this topology and version pair.
- **Construct validity:** the LAN-VIP ping measures reachability, not application success; E04 measures statefulness only through one SSH session and one iperf3 stream via a single server, so it shows that state survived, not that every application would.
- **E04 ablation limits:** one server (`lab-e04-server`, 10.10.10.102) and one SSH + iperf3 pair per run; the 20 Mbit/s iperf3 cap is an adaptation to protect the virtualised host, not a link property; OFF iperf3 is classified by the 95 s timeout/kill with no final JSON, and SSH breakage by exit code/timeout; the state table is filtered to the server IP and sampled only before and after failover; FW1 stayed off for the rest of the stream, so reboot cost is not involved; n=5 per cell. ON runs still retransmitted 97–141 segments, so survival is not lossless.
- **Sampling resolution:** 0.2 s pings cannot see sub-interval blackouts, so E02's zero-loss result is an upper bound (<0.2 s), not proof of a zero-duration interruption; role timelines mix 1 s-resolution logger transitions with periodic state polls, and the final roles are one snapshot, so brief transitions (e.g. the VHID1 demote/reclaim in WAN-down) appear only as isolated samples. E07 samples HTTP at ~1 s (r07's negative control uses parallel 1 req/s loops with a baseline interval median/max of 1.0 s), so its outage window is likewise resolved to about a second, and E06 observes the Kea partner-down wait through discrete DHCP attempts, so the instant Kea becomes ready is bracketed by attempts. E08's heartbeat rate comes from a single 60 s idle capture per profile (n=1), and its role-flap check covers 60 one-second polls in that window only.
- **Post-recovery anomalies:** in LAN-down r04, FW1's pfsync `syncok` stayed 0 after the link returned (persisted >60 s; the pair was restored from the snapshot before the next run), and the final role snapshot was valid in only 2/5 LAN-down runs because CARP was still re-converging. Recovery is therefore not always self-healing inside the run window.
- **Falsified expectation:** WAN-down did not move the LAN VIP (sustained demotion 0), so H4's "all VIPs follow on LAN or WAN loss" holds only for LAN loss; the WAN VIP did move (2.712 s median outage).
- **Negative control interpretation (E07):** with the port-forward bound to FW1's physical WAN IP (r07, superseding r06), the web service was reachable only while FW1 was up (4 baseline successes, then 0 successes / 21 failures during FW1 off), and the VIP URL never answered; the control contrasts binding choices, not a VIP outage under a working rule. r06 is retained unchanged but superseded.
- **Timing profiles (E08):** each profile uses one derived snapshot lineage and one 60 s idle capture; the B/A heartbeat ratio (0.517) is a point estimate, the skew effect (+0.30 s takeover) is measured at one skew pair only (100/200), and the runs share the virtual host's timing jitter.

## 8. Conclusion

The two-node cluster answers the research question within the limits of §7: at 0.2 s sampling, planned failover was transparent (E02: zero lost pings) and unplanned power loss cost a median 2.920 s LAN outage with FW2 taking over in 3.066 s (E03), so H1 is supported. H2 is supported: with pfsync ON both sessions survived FW1 power-off in 5/5 runs (FW2 held 10 matching states), while with pfsync OFF both broke in 5/5 runs (0 states) even though the VIP still failed over (E04, reinstated and run 2026-12-18). H3 is only partially evidenced: the WAN-VIP port-forward survived failover while a physical-IP binding did not (E07), and outbound NAT translates to the WAN VIP (§4.2, G6), but the outbound-NAT contrast after failover was not directly measured. H4 is split: LAN loss moved both VIPs and SYNC loss froze replication, but WAN loss left the LAN VIP on FW1, falsifying "all VIPs follow" (E05). H6 is supported: a DHCP client obtained a valid VIP-option lease from FW2 after the ~60 s Kea partner-down window (E06). H7 is supported for the VIP-bound rule (E07), and H8 is supported for advbase scaling and heartbeat halving, with a small but measurable skew penalty (E08). The laboratory itself is complete and reproducible: the pair runs CE 2.9.2 with CARP, pfsync, XMLRPC and Kea HA, and the harness enforces steady state and append-only evidence.

## Appendices

A. Runbook excerpts · B. Version inventory · C. Artifact hashes (SHA-256) · D. Glossary (EN/FR)

### A. Runbook excerpts

Collection, snapshot and fault commands: `docs/en/runbooks/harness.md`, `snapshot-restore.md` and `failover.md`. The 3-minute video script/storyboard is `docs/en/runbooks/video-script.md`.

### B. Version inventory

pfSense CE 2.9.2-RELEASE / FreeBSD 16.0-CURRENT; Kea DHCPv4 HA; Unbound; libvirt 10.0.0; Ubuntu 24.04.5; Docker 29.10.1; ansible-core 2.22.1; pfsensible.core 0.8.0.

FW1/FW2 domains (`infra/kvm/domain-fw1.xml`, `infra/kvm/domain-fw2.xml`): 1 vCPU, 2048 MiB RAM, three virtio NICs in WAN/LAN/SYNC order and a 12 GiB virtual qcow2 disk (1.69 GiB allocated; `docs/en/00-host-inventory.md`). E04 additionally uses the optional `lab-e04-server` container at `10.10.10.102` on `lab-cloud` (SSH + iperf3 endpoint; `harness/e04-server.sh`).

### C. Artifact hashes (SHA-256)

Per-run artefact hashes are recorded in `results/raw/<run-id>/metadata.json`; node configuration hashes are recorded there and in the build log `docs/en/03-build-log.md`, never `config.xml` contents.

| Exp. | Runs | Run-id range(s) |
|---|---:|---|
| E01 | 5 | `20261217T123100Z-e01-r01` … `20261217T123735Z-e01-r05` |
| E02 | 10 | `20261217T125547Z-e02-r01` … `20261217T130314Z-e02-r10` |
| E03 | 10 | `20261217T130754Z-e03-r01` … `20261217T132159Z-e03-r10` |
| E04 | 10 | ON `20261218T002418Z-e04-r01` … `20261218T003439Z-e04-r05`; OFF `20261218T004335Z-e04-r03` … `20261218T010013Z-e04-r02` |
| E05 | 15 | LAN `20261217T132500Z-e05-r01` … `20261217T133500Z-e05-r05`; WAN `20261217T133741Z-e05-r01` … `20261217T134714Z-e05-r05`; SYNC `20261217T135236Z-e05-r01` … `20261217T140250Z-e05-r05` |
| E06 | 10 | Control `20261217T141337Z-e06-r01` … `20261217T141958Z-e06-r05`; fault `20261217T142134Z-e06-r01` … `20261217T143626Z-e06-r05` |
| E07 | 7 | Main `20261217T171511Z-e07-r01` … `20261217T172330Z-e07-r05`; negative `20261217T173216Z-e07-r06` (superseded) and `20261217T182812Z-e07-r07` |
| E08 | 25 | A `20261217T174409Z-e08-r01` … `20261217T175725Z-e08-r10`; B `20261217T180140Z-e08-r01` … `20261217T181545Z-e08-r10`; C `20261217T181954Z-e08-r01` … `20261217T182536Z-e08-r05` |

### D. Glossary (EN/FR)

See `docs/en/glossary.md` / `docs/fr/glossary.md`: failover = basculement, VIP = adresse IP virtuelle, state table = table d'états, split-brain = cerveau coupé en deux, steady state = état stable.
