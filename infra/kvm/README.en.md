# infra/kvm — KVM/libvirt layer

[Français](README.fr.md)

| File | Purpose |
|---|---|
| `domain-fw1.xml` / `domain-fw2.xml` | Libvirt domain templates: machine `q35`, 1 vCPU, 2 GB RAM, unattended pfSense CE 2.7.2 ISO on SATA CD-ROM, virtio disk + 3 virtio NICs pinned to legacy bus-0 PCI slots 7 (disk) and 4/5/6 (WAN/LAN/SYNC), boot `hd` then `cdrom`, `<cpu mode='host-passthrough'>`, serial + console (pty), VNC graphics |
| `build-unattended-iso.sh` | Remasters a pfSense CE 2.7.2 ISO for unattended install: patches `rc.local`/`auto`, swaps in the FreeBSD 14.1 `scriptedpart`, and adds loader.conf serial console (`comconsole,vidconsole`) plus virtio/e1000 module loads (`virtio_load`, `virtio_pci_load`, `virtio_blk_load`, `if_vtnet_load`, `if_em_load`). Requires `xorriso`, `growisofs`, `curl`, `xz`; downloads the FreeBSD 14.1 boot-only ISO from the archive mirror unless `FREEBSD_ISO` is set |
| `host-bridges.sh` | Persistent host network via NetworkManager. **Check-only by default** (prints planned commands, changes nothing; `--help` prints usage). `--apply` requires root + `LAB_CONFIRM=YES`, serializes with `flock` (`/run/lock/pfsense-ha-lab.lock`); creates/updates `lab-br-lan`/`lab-br-sync`/`lab-br-cloud` + `lab-lan-shim`/`lab-cloud-shim` (autoconnect, STP/multicast-snooping off, `br-sync` address-free), persists `ip_forward`, then polls up to ~15s and verifies live state plus persistent profile properties (`macvlan.mode` accepts parsable `2` or `bridge`) |
| `root-bootstrap.sh` | Single reviewed root entrypoint (no arguments accepted): installs missing host packages (incl. `qemu-system-x86`, `network-manager`, `iproute2`, `procps`, `util-linux`, `debconf`; preseeded via `debconf-set-selections` when present), serializes with `flock`, runs `host-bridges.sh --apply`, persists forwarding, verifies; logs to `/var/log/pfsense-ha-lab-bootstrap.log`. The only passwordless-sudo path (scoped sudoers, no args) — see the host-network runbook |
| `cloud-nat.nft` | nftables masquerade for the cloud segment (host NAT via `cloud-shim`) |
| `provision/` | Reconstructed provisioning helpers (image staging, unattended serial install, GUI config download/restore/base-config generation, SSH runner); see `provision/README.en.md` |

## Non-negotiable template choices (see research protocol)

- Interface type **bridge**, never macvtap/direct — CARP over macvtap is
  reported broken; Linux bridges forward the multicast heartbeats correctly.
- No `macTableManager="libvirt"` anywhere — it can break multicast and
  guest-initiated MAC changes (CARP virtual MACs).
- Identical NIC order on both domains: WAN, LAN, SYNC. XMLRPC sync assumes it.
- `make check` enforces this template contract (`tools/check_repo.py`: name, NIC order/bridges/MACs, PCI slots 4/5/6 + disk 7, serial) and recursive `infra/**/README.{en,fr}.md` pairing (`tools/check_i18n.py`).
- Virtio disk/NICs are pinned to bus-0 slots 7/4/5/6: pfSense's trimmed
  kernel enumerates no virtio/e1000 devices behind the q35 PCIe root ports
  (see build log, 2026-12-14).
- Disk/ISO paths point to `/var/lib/libvirt/images/`, including the remastered
  unattended ISO `pfSense-CE-2.7.2-unattended.iso`. The lab uses pfSense CE
  **2.7.2** (not 2.9.x, which required a Netgate Store account; the deviation
  is recorded in `docs/en/03-build-log.md`).

## Lab state (2026-12-15)

- FW1/FW2 are installed with base configs (restored via the GUI; both GUIs
  answered HTTP 200 on the LAN). Details: `docs/en/03-build-log.md`.
- No snapshots have been taken yet, and the host network (bridges/shims/
  nft/iptables) was ephemeral and lost on the 2026-12-15 reboot — the libvirt
  domains persisted but were shut off. Recovery is tracked in issues #9–#12
  and #13/#14.
- Host-network persistence is now scripted (M1 #9/#12): NetworkManager
  profiles (autoconnect) + sysctl forwarding via `host-bridges.sh` /
  `root-bootstrap.sh` — see
  [host-network runbook](../../docs/en/runbooks/host-network.md). Run the
  one-time `sudo ".../infra/kvm/root-bootstrap.sh"` (no arguments) to
  apply it on the host; NAT/firewall rules remain M2 (#13).

Define a domain from a template (already used for the FW1/FW2 installs):
`virsh define domain-fw1.xml`.
