# 04 — Equivalence matrix (assignment topology → hybrid lab)

The assignment prescribes VirtualBox VMs: 1 NGFW, virtual switch, Windows 10,
Kali, web server, AD/DNS server, Elastic monitoring, Linux server. The hybrid
lab keeps the **firewall core at full fidelity** and replaces satellite VMs
with containers running on the same L2 segments. Deviations are declared here
so a grader never has to guess.

| Assignment item (original) | Hybrid replacement | Fidelity | Known limit |
|---|---|---|---|
| pfSense NGFW ×1 (+1 in HA pair) | **2 pfSense KVM VMs, unchanged** | Full | Hypervisor is KVM, not VirtualBox (deviation D1) |
| Virtual switch | Host Linux bridges `br-lan`, `br-cloud`, `br-sync` | Equivalent L2 | Managed by host netplan/NM, not VirtualBox |
| Web server VM | `web` nginx container `.10` | Equivalent for HTTP | — |
| AD/DNS server VM | `dns` dnsmasq container `.11` (DNS only) | Partial | **No Active Directory/Kerberos** (deviation D2) |
| Elastic monitoring VM | `syslog` container `.12` (+ optional Elastic Compose profile) | Partial by default | Full Elastic only on demand (RAM) |
| Windows 10 client VM | `client` Alpine container `.100` (+ optional powered-off Win10 VM) | Partial | No Windows-specific stack unless VM booted |
| Kali attack VM | `kali` tools container `.101` (profile `attack`) | Equivalent CLI | No GUI |
| Linux server VM | Containers on host + optional `linuxsrv` VM `.13` (off by default) | Equivalent for tests | — |

## Declared deviations

- **D1 — KVM instead of VirtualBox.** Justification: resource fit (≥ 8 GB host;
  full VM lab needs 12–18 GB), scriptable bridges/snapshots, CARP over Linux
  bridges is documented to work (macvtap avoided). Mitigation: identical
  pfSense configuration steps; the report states this deviation explicitly.
  *Instructor-approved: confirmed with the instructor on 2026-12-15 that the
  hybrid architecture is acceptable for Subject 8 (deviation D1 validated).*
- **D2 — DNS container instead of AD.** Justification: Subject 8 tests
  gateway/DNS *continuity through the VIP*, which dnsmasq exercises fully.
  AD features are not tested; if required, boot the optional Windows VM.
  *Instructor-approved: confirmed with the instructor on 2026-12-15 that the
  hybrid architecture is acceptable for Subject 8 (deviation D2 validated).*

If an instructor requires literal VirtualBox VMs for any row, that row's VM can
be added back (images are the only heavy cost) without changing the HA core,
address plan, or experiments.
