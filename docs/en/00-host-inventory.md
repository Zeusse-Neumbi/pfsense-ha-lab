# 00 — Host inventory (verified 2026-12-15)

Status: **verified measurement taken 2026-12-15**, after KVM/libvirt, Docker
and Ansible were installed, the pfSense VMs created, and M1 applied
(persistent host network, scoped root bootstrap, provisioning scripts and
golden snapshots/backup — see `03-build-log.md`). It supersedes the
preliminary Phase 0 scaffold measurement of 2026-12-12, whose values are
noted below only where they materially changed (append-only spirit: prior
values are recorded, not silently rewritten). Remediation tracking:
issues #1, #2, #8; M0 and M1 are complete and #9–#12 are closed.
Next is M2 (#13/#14; see [`05-remediation-plan.md`](05-remediation-plan.md)).
A live host-reboot persistence test has not yet been run: the NetworkManager
profiles and sysctl file are persisted, but that reboot proof is still
pending.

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
| Privilege escalation | General `sudo` requires a password and `pkexec` works only via a GUI polkit dialog, but M1 (#12, executed) added the scoped drop-in `/etc/sudoers.d/90-pfsense-ha-lab`: passwordless sudo for the exact no-argument path `infra/kvm/root-bootstrap.sh` only (no `NOPASSWD:ALL`, no `pkexec` in the build path); rerun is idempotent |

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
`VBoxManage` absent. All three gaps are closed on the KVM path chosen. The
M1 root bootstrap (#12, executed successfully) installed the missing host
packages, including `python3-paramiko` and `python3-requests` (verified
importable with `/usr/bin/python3`); its rerun is idempotent.

## Virtualisation state (system libvirt)

- Default `virsh` URI is `qemu:///session` (empty). The lab domains are in
  the **system** instance: use `virsh -c qemu:///system`.
- Domains **`fw1` and `fw2` are defined, shut off, no autostart**
  (`virsh -c qemu:///system list --all`). They were left shut off after the
  M1 golden run. **Golden snapshots now exist on both domains:** `fw1-clean`
  and `fw-clean` on fw1, `fw2-clean` and `fw-clean` on fw2 (created
  shut-off, 2026-12-15; see `03-build-log.md`). Golden `verify` passed
  10/10 (0 FAIL, 0 SKIP: GUIs HTTP 200, NIC order WAN/LAN/SYNC, SSH hostname
  and interface IPs). Config backups were exported **outside the repo** to
  `/home/nkz/.local/share/pfsense-ha-lab/backups/20261215T102415Z` (directory
  mode 0700, files 0600, `SHA256SUMS` verified; fw1 SHA-256
  `bea1860912085f9686e9b1e8aa1a028fa53a432183d761845f351454feb41c50`, fw2
  `a30eca96bb0d36eeb865973f53af4c03a93233f16b0a105eea983f0517db6b18`).
  Historical note: before M1, after the 2026-12-15 reboot there were no
  snapshots and no exported config backups — that gap is now closed by #10.
- Disk images exist: `/var/lib/libvirt/images/pfsense-ha-fw1.qcow2` and
  `pfsense-ha-fw2.qcow2` — 12 GiB virtual each, 1.69 GiB allocated each.
  ISO copies also sit in `/var/lib/libvirt/images`.
- Repo worktree totals ~3.0G including git-ignored ISOs and the diagnostic
  ISO — a cleanup candidate, not a blocker (see #8).

## Lab networking state (persistent, M1)

**Persistent NetworkManager profiles are present** (#9, applied by the
executed root bootstrap #12; provisioning committed under
`infra/kvm/provision/` and the network scripts in `infra/kvm/`):
`lab-br-lan`/`br-lan`, `lab-br-sync`/`br-sync`, `lab-br-cloud`/`br-cloud`,
`lab-lan-shim` (`lan-shim`, macvlan on `br-lan`, static `10.10.20.2/24`) and
`lab-cloud-shim` (`cloud-shim`, macvlan on `br-cloud`, static
`10.10.10.1/24`) — all `autoconnect=yes`, STP and multicast snooping off.
`/etc/sysctl.d/99-pfsense-ha-lab.conf` persists `net.ipv4.ip_forward=1`
(verified: `ip_forward=1`). With both VMs shut off the bridges are present
but `DOWN`/`NO-CARRIER` and the shims show `LOWERLAYERDOWN`/`unavailable`
with no `inet` address until a VM NIC provides carrier; a test start of fw1
alone reconnected both shims with their profile IPs within seconds (then
fw1 was shut down again). No lab containers are running — the satellite
containers approved in the hybrid architecture (#17 decision) are still
undeployed. Host NAT is **not** yet created (M2, #13). A live host-reboot
persistence test has not been run yet: the profiles and sysctl are
persisted, but full G1 reboot proof is still pending.

Historical note: immediately after the 2026-12-15 host reboot, the earlier
ephemeral bridges/shims/NAT and `/tmp` helpers were lost and the lab
network was absent; M1 #9/#11/#12 replaced them with the persisted,
repository-driven definitions above.

## External connectivity (host)

- Host Wi-Fi `wlp0s20f3` holds the default route:
  `10.10.0.65/22` via `10.10.0.1`. The host address differs from the prior
  session — campus DHCP is dynamic, an external dependency outside the lab's
  control; nothing in the lab design may hard-code it.

## Implications recorded for the build

1. **Binding constraints are now M2 NAT/connectivity and M3 HA
   configuration — not persistence basics, disk or RAM.** The M1 persistence
   basics are in place from version-controlled, idempotent scripts (#9,
   #11) applied through the single reviewed, scoped-sudo root bootstrap
   (#12, executed; no GUI polkit `pkexec` dialogs in the build path). What
   still blocks Internet/package claims is the host NAT/Internet path (#13)
   and its pfSense prerequisites (#14); what blocks experiment claims is
   the HA configuration (M3). One persistence item is still pending: a
   live host-reboot test of the network (profiles/sysctl are persisted,
   but that reboot run has not been done), so full G1 reboot proof must
   not yet be claimed.
2. **The VMs are recoverable and the golden state is captured.** Domains,
   disks and base pfSense configurations exist in system libvirt; golden
   snapshots `fw1-clean`/`fw2-clean`/`fw-clean` now exist on both domains
   (#10, verified 10/10) with config backups exported outside the repo
   (hashes recorded in the build log). Restore from those snapshots
   before any further change/experiment, and use
   `virsh -c qemu:///system` explicitly (the default session URI is empty
   and misleading). Leave the VMs shut off when not in use, as after the
   M1 golden run.
3. **Tooling gaps that shaped Phase 0 are closed.** KVM/libvirt 10.0.0,
   Docker 29.10.1, Ansible 2.22.1 + `pfsensible.core` 0.8.0, and capture/lint
   tools are all present; remaining tooling work is the cloud-NAT path (#13)
   and pfSense-guest Ansible prerequisites (#14), tracked in the plan.
4. **Disk headroom is comfortable but shared.** `/` has 95G available and
   `/home` 48G (81% used); the ~3.0G worktree/ISO footprint is a cleanup
   candidate under #8, not a constraint on the M1 snapshots/backups (taken
   outside the repo in the backup directory above).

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
nmcli -g connection.autoconnect connection show lab-br-lan; \
  nmcli -f macvlan.mode,macvlan.parent,ipv4.addresses connection show lab-lan-shim; \
  nmcli -f macvlan.mode,macvlan.parent,ipv4.addresses connection show lab-cloud-shim
cat /etc/sysctl.d/99-pfsense-ha-lab.conf
ls -ld /home/nkz/.local/share/pfsense-ha-lab/backups/20261215T102415Z; \
  (cd /home/nkz/.local/share/pfsense-ha-lab/backups/20261215T102415Z && sha256sum -c SHA256SUMS)
docker network ls; docker ps -a
systemctl is-active NetworkManager systemd-networkd docker libvirtd; \
  systemctl is-enabled docker libvirtd nftables
make inventory   # same facts, from the repo root
```
