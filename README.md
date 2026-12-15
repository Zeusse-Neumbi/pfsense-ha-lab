# pfSense High-Availability Laboratory — Subject 8

[Français](README.fr.md)

Bilingual research-grade laboratory for **Subject 8: pfSense high availability
(CARP, pfsync, VIP, XMLRPC configuration synchronisation)**.

## Design in one page

- Hypervisor: **KVM/libvirt on a Linux host** (assignment deviation documented in
  `docs/en/04-equivalence-matrix.md`).
- Two pfSense VMs (FW1 primary, FW2 secondary), 3 NICs each, identical
  interface order: WAN / LAN / OPT1=SYNC.
- LAN `10.10.20.0/24`, CARP VIP `10.10.20.254`; WAN `10.10.10.0/24`, CARP VIP
  `10.10.10.254`; SYNC `172.16.20.0/30` (isolated, firewalls only).
- Gateway/DNS for LAN clients = LAN CARP VIP. Outbound NAT translates to the
  **WAN CARP VIP**.
- LAN services (web, DNS, client, attacker, syslog) run as **Docker containers**
  on macvlan networks attached to the host bridges `br-lan` / `br-cloud`.
- Experiments **E01–E08** are protocolised in `experiments/`, with fault
  injection via `virsh` / tap link control and append-only raw evidence in
  `results/raw/`.

## Repository status

**Phase 2 in progress — remediation milestone M0.** Design and documentation
are complete; the host has KVM/libvirt, Docker and Ansible installed
(pfSense CE 2.7.2 unattended installation solved), and FW1/FW2 base
configurations are installed on their disks. After a host reboot the VMs are
shut off and the ephemeral lab bridges/NAT state and `/tmp` helper scripts
were lost; no snapshots, evidence or experiments exist yet. The ordered
remediation plan (issues #1–#27, gates G0–G7) is
[`docs/en/05-remediation-plan.md`](docs/en/05-remediation-plan.md); evidence
rules are in [`docs/en/06-evidence-policy.md`](docs/en/06-evidence-policy.md).
Verified host facts: [`docs/en/00-host-inventory.md`](docs/en/00-host-inventory.md).

Workflow: **issue-driven, PR-only** — `main` is protected and merges require
reported checks, starting with `make check`. See
[`CONTRIBUTING.en.md`](CONTRIBUTING.en.md) and the evidence policy above.

```bash
make check        # bilingual pairing, structure, XML sanity (offline, no downloads)
make help
```

## Documentation map

| Area | English | Français |
|---|---|---|
| Host inventory | `docs/en/00-host-inventory.md` | `docs/fr/00-host-inventory.md` |
| Research protocol | `docs/en/01-research-protocol.md` | `docs/fr/01-research-protocol.md` |
| Address plan | `docs/en/02-address-plan.md` | `docs/fr/02-address-plan.md` |
| Build log (lab notebook) | `docs/en/03-build-log.md` | `docs/fr/03-build-log.md` |
| Equivalence matrix | `docs/en/04-equivalence-matrix.md` | `docs/fr/04-equivalence-matrix.md` |
| Remediation plan | `docs/en/05-remediation-plan.md` | `docs/fr/05-remediation-plan.md` |
| Evidence policy | `docs/en/06-evidence-policy.md` | `docs/fr/06-evidence-policy.md` |
| Contributing | `CONTRIBUTING.en.md` | `CONTRIBUTING.fr.md` |
| Glossary | `docs/en/glossary.md` | `docs/fr/glossary.md` |
| Runbooks | `docs/en/runbooks/` | `docs/fr/runbooks/` |
| Experiments E01–E08 | `experiments/E0X/README.en.md` | `experiments/E0X/README.fr.md` |
| Final report skeleton | `report/main.en.md` | `report/main.fr.md` |

## Conventions

- Code, scripts, JSON keys and commit tags: **English only** (canonical).
- Every human-facing `.en.md` has a `.fr.md` twin; `make check-i18n` enforces it.
- `config.xml` backups and secrets are **never committed** — only SHA-256 hashes
  are recorded in run metadata. See `.gitignore`.
- Raw results are append-only: supersede a run with a new `<run-id>`, never edit.
