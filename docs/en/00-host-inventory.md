# 00 — Host inventory (verified 2026-12-15)

Status: **verified measurement taken 2026-12-15**, after KVM/libvirt, Docker
and Ansible were installed and the pfSense VMs created. It supersedes the
preliminary Phase 0 scaffold measurement of 2026-12-12, whose values are
noted below only where they materially changed (append-only spirit: prior
values are recorded, not silently rewritten). Remediation tracking: issues
#1, #2, #8 and #9–#12 (see [`05-remediation-plan.md`](05-remediation-plan.md)).

## Host system

| Fact | Observed value (2026-12-15) |
|---|---|
| OS / kernel | Ubuntu 24.04.5 LTS, kernel `6.14.0-37-generic`, `x86_64` |
| Hostname | `nkz-HP-ProBook` |
| CPU | 4 logical CPUs |
| RAM | 15 GiB total (9.3 GiB available, 6.0 GiB used at measurement time) |
| Swap | 29 GiB, unused |
| Disk `/` | 183G size, 95G available (46% used) |
| Disk `/home` | 254G size, 48G available (81% used) |
| `/dev/kvm` | present: `crw-rw----+ root kvm` |
| User `nkz` groups | `libvirt`, `docker`, `kvm`, `vboxusers` (among others) |
| Privilege escalation | `sudo` requires a password; `pkexec` works only via a GUI polkit dialog — an operational bottleneck for unattended builds (see remediation #12) |

Prior (2026-12-12) comparisons: `/home` then had **13 GB free, 96 % used**.
Disk is **no longer the binding constraint**; RAM was and remains sufficient
(≥ 8 GB decision satisfied).

## Tooling present

| Tool | Observed |
|---|---|
| `virsh` / QEMU-KVM / libvirt | present, libvirt **10.0.0**; `virt-install`, `qemu-img` present |
| `docker` | **29.10.1**, service active and enabled |
| `ansible` | `ansible-core` **2.22.1** (`~/.local/bin`) + collection `pfsensible.core` **0.8.0** |
| VirtualBox | `/usr/bin/VBoxManage` present |
| Networking / capture | `nftables` 1.0.9, `iptables`, `tcpdump`, `iperf3`, `tshark` present |
| Media / lint / runtimes | `xorriso`, `growisofs`, `shellcheck` 0.9.0, `ruff` 0.12.0, `python` 3.13.9, `make` present |
| Services | NetworkManager active; `systemd-networkd` inactive; `nftables` service disabled; `docker` and `libvirtd` enabled |

Prior (2026-12-12): `virsh` and `ansible` were recorded **missing** and
`VBoxManage` absent. All three gaps are closed on the KVM path chosen.

## Virtualisation state (system libvirt)

- Default `virsh` URI is `qemu:///session` (empty). The lab domains are in
  the **system** instance: use `virsh -c qemu:///system`.
- Domains **`fw1` and `fw2` are defined, shut off, no autostart, no
  snapshots** (`virsh -c qemu:///system list --all`).
- Disk images exist: `/var/lib/libvirt/images/pfsense-ha-fw1.qcow2` and
  `pfsense-ha-fw2.qcow2` — 12 GiB virtual each, 1.69 GiB allocated each.
  ISO copies also sit in `/var/lib/libvirt/images`.
- Repo worktree totals ~3.0G including git-ignored ISOs and the diagnostic
  ISO — a cleanup candidate, not a blocker (see #8).

## Lab networking state (after reboot)

**Currently absent.** `br-lan`, `br-cloud`, `br-sync`, `lan-shim` and
`cloud-shim` do not exist; Docker has only the default `bridge`/`host`/`none`
networks; no lab containers are running. `ip_forward=1`. This is the
ephemeral-state loss recorded in the remediation plan (§1): persisted
definitions are remediation #9/#11, not a re-measurement.

## External connectivity (host)

- Host Wi-Fi `wlp0s20f3` holds the default route:
  `10.10.0.65/22` via `10.10.0.1`. The host address differs from the prior
  session — campus DHCP is dynamic, an external dependency outside the lab's
  control; nothing in the lab design may hard-code it.

## Implications recorded for the build

1. **Binding constraints are now persistence/reproducibility and privileged
   automation — not disk or RAM.** Bridges, NAT and helper scripts created
   interactively in one session did not survive the reboot; everything must
   be re-created from version-controlled, idempotent scripts (#9, #11) run
   through the single reviewed root bootstrap (#12). GUI polkit (`pkexec`)
   dialogs cannot be part of an unattended or repeatable build.
2. **The VMs are recoverable, not lost.** Domains, disks and base pfSense
   configurations exist in system libvirt; what is missing is golden
   snapshots (`fw1-clean`/`fw2-clean`/`fw-clean`, #10) — take them before
   any further change, and use `virsh -c qemu:///system` explicitly (the
   default session URI is empty and misleading).
3. **Tooling gaps that shaped Phase 0 are closed.** KVM/libvirt 10.0.0,
   Docker 29.10.1, Ansible 2.22.1 + `pfsensible.core` 0.8.0, and capture/lint
   tools are all present; remaining tooling work is the cloud-NAT path (#13)
   and pfSense-guest Ansible prerequisites (#14), tracked in the plan.
4. **Disk headroom is comfortable but shared.** `/` has 95G available and
   `/home` 48G (81% used); the ~3.0G worktree/ISO footprint is a cleanup
   candidate under #8, not a constraint on creating snapshots.

## Commands used (read-only)

```bash
hostname; uname -a; nproc; free -h; df -h / /home
ls -l /dev/kvm; id; groups
command -v virsh qemu-system-x86_64 virt-install qemu-img docker ansible \
  VBoxManage nft iptables tcpdump iperf3 tshark xorriso growisofs \
  shellcheck ruff python3 make
virsh --version; docker --version; ansible --version; nft --version
virsh -c qemu:///system list --all
virsh -c qemu:///system snapshot-list fw1; virsh -c qemu:///system snapshot-list fw2
ls -lh /var/lib/libvirt/images/
ip -br link; ip -br addr; ip route; sysctl net.ipv4.ip_forward
docker network ls; docker ps -a
systemctl is-active NetworkManager systemd-networkd docker libvirtd; \
  systemctl is-enabled docker libvirtd nftables
make inventory   # same facts, from the repo root
```
