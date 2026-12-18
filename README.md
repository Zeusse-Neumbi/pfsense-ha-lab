# pfSense High-Availability Laboratory — Subject 8

[Français](README.fr.md) · **Report:** [EN](report/main.en.md) · [FR](report/main.fr.md) · **LaTeX:** [EN](report/main.en.tex) · [FR](report/main.fr.tex) · **Build:** [Makefile](report/Makefile)

A reproducible two-node **pfSense CE 2.9.2** high-availability cluster on one Linux KVM/libvirt host, with eight protocolised experiments (**E01–E08**) and append-only, hashed evidence. The question: how does a stateful firewall pair behave under planned maintenance, power loss, link failures and pfsync ablation?

## What this is and why

A second firewall is not enough to make a stateful firewall highly available. Three things must move together: the shared address (**CARP** virtual IPs), the live connection and NAT state (**pfsync**), and the configuration (**XMLRPC** sync); DHCP (**Kea HA**) must keep handing out valid leases with VIP options.

> **Research question:** can a two-node pfSense cluster (CARP + pfsync + XMLRPC + VIPs + Kea DHCP HA) on a single modest KVM host provide **stateful, measurable failover** — quantified outage duration and survival of established sessions — under planned maintenance, unplanned power loss and single-link failures?

The lab keeps the firewall core at full fidelity (two pfSense VMs, three NICs each) and runs the satellite services as Docker macvlan containers on the same L2 segments. Declared deviations: **D1** KVM/libvirt instead of VirtualBox; **D2** a DNS container instead of Active Directory. See the [equivalence matrix](docs/en/04-equivalence-matrix.md).

## Experiments and results at a glance

**94 validated evidence runs:** 2 M2 infrastructure runs + 92 E01–E08 runs (n=5 per cell; n=10 for timing studies). Every number in the [report](report/main.en.md) cites its run-ids under `results/raw/<run-id>/`.

| Exp. | Question / fault | Headline result | Verdict |
|---|---|---|---|
| [E01](experiments/E01/README.en.md) | Baseline steady state and XMLRPC alias sync | Alias create 1.609 s / remove 1.509 s median; CARP, pfsync and Kea healthy; 5/5 pass | Baseline OK |
| [E02](experiments/E02/README.en.md) | H1: planned failover (maintenance mode) | 0.000 s ping outage at 0.2 s sampling; FW2→MASTER 1.093 s median; failback 0.000 s; 10/10 pass | H1 supported |
| [E03](experiments/E03/README.en.md) | H1: unplanned power loss (`virsh destroy fw1`) | LAN/WAN outage 2.920 / 3.025 s median; FW2 takeover 3.066 s; failback 0 lost pings; FW1 boot→MASTER 41.452 s; 10/10 pass | H1 supported |
| [E04](experiments/E04/README.en.md) | H2: pfsync ON vs OFF ablation | ON 5/5: SSH 60/60 ticks + iperf3 complete (150,077,440 B), FW2 10 states; OFF 5/5: both break, FW2 0 states; VIP moves in both | H2 supported |
| [E05](experiments/E05/README.en.md) | H4: failover by failure location (LAN / WAN / SYNC) | LAN-down moves both VIPs (FW1 demotion 240); WAN-down moves WAN VIP only, LAN stays on FW1; SYNC-down freezes config replication, no VIP move | H4 partial (WAN-down falsifies "all VIPs follow") |
| [E06](experiments/E06/README.en.md) | H6: Kea DHCP HA failover | Control lease 0.575 s median; after FW1 power-off, valid FW2 lease after 62.253 s median (partner-down ≈60 s) | H6 supported |
| [E07](experiments/E07/README.en.md) | H7: WAN VIP port-forward continuity | VIP-bound HTTP outage 3.155 s median; 21 successes while FW1 off; physical-IP negative control fails 21/21 | H7 supported; H3 partial |
| [E08](experiments/E08/README.en.md) | H8: CARP timing profiles A/B/C | Outage 2.817 / 5.207 / 3.336 s; heartbeat 0.967 / 0.500 / 0.717 per s; advbase scales, skew effect small but measurable | H8 supported (with skew nuance) |

![E03: power-loss failover outage and CARP timing](report/figures/e03_failover_outage.png)

*Figure E03 — power-loss failover (n=10): LAN/WAN VIP outage, takeover and FW1 boot-to-MASTER timing.*

![E04: pfsync ON vs OFF session survival and FW2 state count](report/figures/e04_pfsync_ablation.png)

*Figure E04 — pfsync ablation (n=5 per cell): SSH/iperf3 survival and FW2 matching states, ON vs OFF.*

## Architecture

![Logical architecture of the pfSense HA lab](docs/assets/architecture.svg)

- **Data path:** LAN clients use the LAN VIP `10.10.20.254` as gateway and DNS; the active node (FW1 MASTER) forwards and translates outbound traffic to the WAN VIP `10.10.10.254`.
- **Synchronisation:** CARP advertises VHID 1 (LAN) and VHID 2 (WAN); pfsync and Kea HA use the isolated SYNC link `172.16.20.0/30` (no host IP); XMLRPC copies configuration FW1 → FW2 over LAN.
- **Nodes:** FW1 primary `10.10.20.252` / `10.10.10.11` / `172.16.20.1` (skew 1, pfsync Creator ID 1); FW2 secondary `10.10.20.253` / `10.10.10.12` / `172.16.20.2` (skew 101, Creator ID 2).
- **Services:** macvlan containers provide `web` `.10`, `dns` `.11`, `syslog` `.12`, `client` `.100`, optional `kali` `.101` (attack profile), `cloud-tester` `10.10.10.100` and optional `lab-e04-server` `10.10.10.102` (E04 only); Kea pool is `.150–.199`.
- **Full details:** [address plan](docs/en/02-address-plan.md) and report §4 in [report/main.en.md](report/main.en.md).

## Screenshots from the lab

![CARP status on FW1 MASTER and FW2 BACKUP](docs/assets/screenshots/carp-status.png)

*Live `Status → CARP`: FW1 holds MASTER and FW2 BACKUP for LAN VIP `10.10.20.254` (VHID 1) and WAN VIP `10.10.10.254` (VHID 2); both nodes see pfsync Creator IDs 1 and 2.*

![Kea DHCPv4 HA settings on FW1 Primary and FW2 Standby](docs/assets/screenshots/kea-ha.png)

*Kea DHCPv4 HA in hot-standby: FW1 Primary (`172.16.20.1:8765`) and FW2 Standby (`172.16.20.2:8765`) peer over the isolated SYNC link.*

![Steady-state gate 17/17 PASS](docs/assets/screenshots/steady-state-gate.png)

*Every run starts after `harness/check_steady_state.sh` passes 17/17 checks — domains, CARP roles, pfsync, Kea HA peers and LAN VIP reachability.*

## How the experiments produce evidence

![Evidence pipeline: protocol → snapshot → steady-state gate → fault → evidence → report](docs/assets/evidence-pipeline.svg)

Protocols and hypotheses are fixed before measurement. Each run restores a boot-verified snapshot, passes the 17-check gate, injects one fault and writes immutable artifacts under `results/raw/<run-id>/`; the offline analyzer computes median/IQR/min/max and figures. See the [evidence policy](docs/en/06-evidence-policy.md), [results README](results/README.en.md) and [harness runbook](docs/en/runbooks/harness.md).

## Start here

- **First visit:** read this page, the architecture diagram above, then the [full report](report/main.en.md) ([LaTeX source](report/main.en.tex)).
- **Grader / researcher:** [research protocol](docs/en/01-research-protocol.md) → experiments ([E01](experiments/E01/README.en.md) … [E08](experiments/E08/README.en.md)) → [evidence policy](docs/en/06-evidence-policy.md) → [report Markdown](report/main.en.md) / [LaTeX](report/main.en.tex) → [video script](docs/en/runbooks/video-script.md).
- **Operator:** [harness runbook](docs/en/runbooks/harness.md) → [snapshot restore](docs/en/runbooks/snapshot-restore.md) → [failover](docs/en/runbooks/failover.md) → [host network](docs/en/runbooks/host-network.md) → [troubleshooting](docs/en/runbooks/troubleshooting.md).
- **Contributor:** [CONTRIBUTING](CONTRIBUTING.en.md) → [remediation plan](docs/en/05-remediation-plan.md) → [build log](docs/en/03-build-log.md) → [CodeRabbit policy](docs/en/07-coderabbit.md) → [glossary](docs/en/glossary.md).

## Repository map

| Path | What lives there | Start with |
|---|---|---|
| [`docs/en`](docs/en) · [`docs/fr`](docs/fr) | Protocol, address plan, build log, equivalence, remediation, evidence policy, glossary | [research protocol](docs/en/01-research-protocol.md) |
| [`docs/en/runbooks`](docs/en/runbooks) · [`docs/fr/runbooks`](docs/fr/runbooks) | Harness, snapshots, failover, host network, troubleshooting, video script | [harness runbook](docs/en/runbooks/harness.md) |
| [`experiments`](experiments) | Protocols E01–E08: hypothesis, method, metrics, pass rules and results | [E04 pfsync ablation](experiments/E04/README.en.md) |
| [`harness`](harness) | Steady-state gate, fault injector, evidence collector, E04 server helper | [check_steady_state.sh](harness/check_steady_state.sh) |
| [`infra`](infra) | KVM domains/bridges/golden images, Ansible pfSense config, Docker macvlan | [KVM README](infra/kvm/README.en.md) |
| [`results`](results) | Append-only raw evidence (`raw/<run-id>/`), metadata schema and policy | [results README](results/README.en.md) |
| [`report`](report) | Final EN/FR report (Markdown + LaTeX), Makefile and 8 figures | [report/main.en.md](report/main.en.md) |
| [`tools`](tools) | Offline analyzer, evidence/schema checks and CI helpers | [analyze_results.py](tools/analyze_results.py) |
| [`docs/assets`](docs/assets) | Architecture and evidence-pipeline diagrams, lab screenshots | [architecture.svg](docs/assets/architecture.svg) |

## Reproduce and verify

```bash
make check                    # i18n, repo/XML, hygiene, evidence schema, scripts and 181 Python tests
python3 tools/analyze_results.py --raw-dir results/raw --out-dir /tmp/pfsense-analysis
make -C report                # LaTeX build; requires latexmk + xelatex (PDFs are gitignored)
```

The pair currently rests on the boot-verified `services-ready` snapshot with the steady-state gate PASS. Snapshots and hashes are listed in the [snapshot runbook](docs/en/runbooks/snapshot-restore.md); full measurement steps are in the [harness runbook](docs/en/runbooks/harness.md).

## Status and conventions

- **Status (2026-12-18):** M0–M4 complete; E01–E08 measured and documented (94 validated runs); EN/FR report (Markdown + LaTeX) complete. Remaining before tag `v1.0-report`: course/instructor, member names/matricules, submission date, recorded ≤3-min video URL and instructor sign-off (tracked in issue #27 and the [remediation plan](docs/en/05-remediation-plan.md)).
- Code, scripts, JSON keys and commit tags are **English-only** (canonical). Every human-facing `.en.md` has a `.fr.md` twin; `make check-i18n` enforces pairing.
- `config.xml` backups and secrets are **never committed**; only SHA-256 hashes appear in run metadata. Raw `results/raw/<run-id>/` folders are **append-only**: never edit or delete a run; correct by creating a new run-id that references the old one.
- Workflow is **issue-driven and PR-only** on protected `main`; PRs stay ≤500 changed lines and require `hygiene`, `python`, `pr-policy` CI plus review. See [CONTRIBUTING](CONTRIBUTING.en.md) and the [CodeRabbit policy](docs/en/07-coderabbit.md).
