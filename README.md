# pfSense High-Availability Laboratory — Subject 8

[Français](README.fr.md)

Bilingual research-grade laboratory for **Subject 8: pfSense high availability
(CARP, pfsync, VIP, XMLRPC configuration synchronisation)**.

## Design in one page

- Hypervisor: **KVM/libvirt on a Linux host** (non-VirtualBox hybrid architecture
  confirmed acceptable by the instructor on 2026-12-15; assignment deviation
  documented in `docs/en/04-equivalence-matrix.md`).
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

**Phase 2 in progress — remediation milestones M0 and M1 complete
(2026-12-15); next is M2.** Design and documentation are complete; the host
has KVM/libvirt, Docker and Ansible installed (pfSense CE 2.7.2 unattended
installation solved), and FW1/FW2 base configurations are installed on their
disks. M1 delivered persistent NetworkManager lab networking
(`lab-br-lan`/`lab-br-sync`/`lab-br-cloud` + `lab-lan-shim`/`lab-cloud-shim`,
autoconnect; sysctl `ip_forward=1`), provisioning scripts under
`infra/kvm/provision/`, the single scoped no-argument root bootstrap
`infra/kvm/root-bootstrap.sh`, and the golden state: `verify` 10 PASS /
0 FAIL / 0 SKIP, config backups exported outside the repo to
`/home/nkz/.local/share/pfsense-ha-lab/backups/20261215T102415Z` (mode
0700/0600, `SHA256SUMS` verified), and golden snapshots `fw1-clean`,
`fw2-clean` and `fw-clean` on both domains. The VMs are left shut off; the
bridges show `DOWN`/`NO-CARRIER` and the shims `LOWERLAYERDOWN` until a VM
provides carrier, then reconnect automatically. No experiments or
`results/raw/` evidence runs exist yet; a live host-reboot persistence test
is still pending. Next work: M2 host NAT/Internet path (#13) and pfSense
package/Ansible prerequisites (#14). The ordered remediation plan
(issues #1–#27, gates G0–G7) is
[`docs/en/05-remediation-plan.md`](docs/en/05-remediation-plan.md); evidence
rules are in [`docs/en/06-evidence-policy.md`](docs/en/06-evidence-policy.md).
Verified host facts: [`docs/en/00-host-inventory.md`](docs/en/00-host-inventory.md).

Workflow: **issue-driven, PR-only** — `main` is protected and merges require
reported checks (starting with `make check`) and CodeRabbit approval on the
current head (or a documented human override). See
[`CONTRIBUTING.en.md`](CONTRIBUTING.en.md),
[`docs/en/07-coderabbit.md`](docs/en/07-coderabbit.md) and the evidence
policy above.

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
| CodeRabbit review | `docs/en/07-coderabbit.md` | `docs/fr/07-coderabbit.md` |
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
