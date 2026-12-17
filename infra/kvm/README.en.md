# infra/kvm — KVM/libvirt layer

[Français](README.fr.md)

| File | Purpose |
|---|---|
| `domain-fw1.xml` / `domain-fw2.xml` | Libvirt domain templates: machine `q35`, 1 vCPU, 2 GB RAM, unattended pfSense CE 2.7.2 ISO on SATA CD-ROM, virtio disk + 3 virtio NICs pinned to legacy bus-0 PCI slots 7 (disk) and 4/5/6 (WAN/LAN/SYNC), boot `hd` then `cdrom`, `<cpu mode='host-passthrough'>`, serial + console (pty), VNC graphics |
| `build-unattended-iso.sh` | Remasters a pfSense CE 2.7.2 ISO for unattended install: patches `rc.local`/`auto`, swaps in the FreeBSD 14.1 `scriptedpart`, and adds loader.conf serial console (`comconsole,vidconsole`) plus virtio/e1000 module loads (`virtio_load`, `virtio_pci_load`, `virtio_blk_load`, `if_vtnet_load`, `if_em_load`). Requires `xorriso`, `growisofs`, `curl`, `xz`; downloads the FreeBSD 14.1 boot-only ISO from the archive mirror unless `FREEBSD_ISO` is set |
| `host-bridges.sh` | Persistent host network via NetworkManager. **Check-only by default** (prints planned commands, changes nothing; `--help` prints usage). `--apply` requires root + `LAB_CONFIRM=YES`, serializes with `flock` (`/run/lock/pfsense-ha-lab.lock`); creates/updates `lab-br-lan`/`lab-br-sync`/`lab-br-cloud` + `lab-lan-shim`/`lab-cloud-shim` (autoconnect, STP/multicast-snooping off, `br-sync` address-free), persists `ip_forward=1` and `bridge-nf-call-{iptables,ip6tables,arptables}=0` (plus `br_netfilter` in modules-load.d, #108), then polls up to ~15s and verifies live state plus persistent profile properties (`macvlan.mode` accepts parsable `2` or `bridge`). Already-active profiles are skipped, so `--apply` is safe while the VMs run |
| `root-bootstrap.sh` | Single reviewed root entrypoint (no arguments accepted): installs missing host packages (incl. `qemu-system-x86`, `network-manager`, `iproute2`, `procps`, `util-linux`, `debconf`; preseeded via `debconf-set-selections` when present), serializes with `flock`, runs `host-bridges.sh --apply`, persists forwarding and bridge-netfilter disable, installs/enables host NAT via `LAB_CONFIRM=YES cloud-nat.sh --apply`, verifies and snapshots diagnostics (nft/iptables/ufw, a conntrack sample when the tool is present, and a concurrent 3 s / 20-packet `tcpdump` sample on `cloud-shim` and `wlp0s20f3`); logs to `/var/log/pfsense-ha-lab-bootstrap.log`. The only passwordless-sudo path (scoped sudoers `/etc/sudoers.d/90-pfsense-ha-lab`, exact script path only, no args) — **executed successfully in M1 (#12)**; rerun is idempotent. See the host-network runbook |
| `cloud-nat.nft` | nftables table `inet labnat` for the cloud segment: forward accepts and per-rule diagnostic counters only, no NAT (NAT is iptables-nft, see `cloud-nat-load.sh`); scoped by source subnet and destination rather than interface; the subnet is a lab-controlled RFC1918 range (#108). #108's root cause was br_netfilter double-traversing bridge and routed passes, so `cloud-nat-load.sh` re-asserts the bridge-netfilter calls disabled. Installed to `/etc/pfsense-ha-lab/` and loaded persistently by `pfsense-ha-lab-nat.service` (M2 #13). Counters are visible with `nft list table inet labnat` |
| `cloud-nat.sh` | `--apply` helper (root **and** `LAB_CONFIRM=YES`, plus `--help`): validates the source with `nft -c -f`, installs `cloud-nat.nft`, `cloud-nat-load.sh`, `90-pfsense-ha-lab-nat` and `pfsense-ha-lab-nat.service` only when they differ from the installed copies, `daemon-reload` only if the unit changed, enables the unit and reload-or-restarts it only when something changed or it is inactive (an unchanged active service is skipped so live nft counters survive), then prints the loaded table and service state; takes `flock` (`/run/lock/pfsense-ha-lab.lock`) unless `root-bootstrap.sh` already holds it; safe to re-run. Run it in a root context (`sudo -i`, then `LAB_CONFIRM=YES … --apply`; plain `sudo LAB_CONFIRM=…` does not work because sudo resets the environment). Called by `root-bootstrap.sh` |
| `cloud-nat-load.sh` | Loader installed to `/etc/pfsense-ha-lab/cloud-nat-load.sh` (0755) and run by the unit: re-asserts `net.bridge.bridge-nf-call-{iptables,ip6tables,arptables}=0` (br_netfilter double pass, #108), validates (`nft -c -f`) and transactionally loads `cloud-nat.nft` (refusing a postrouting chain), then idempotently ensures (check `-C`, insert `-I … 1`) the `iptables-nft nat POSTROUTING` rules (RETURN for intra-lab `10.10.10.0/24` and multicast `224.0.0.0/4`, then explicit SNAT `--to-source` of the current default-route uplink IPv4 via `ip -4 route get 1.1.1.1`, or `LAB_UPLINK_IP` for tests; a changed lease, legacy MASQUERADE or duplicate is replaced; inspect with `iptables -t nat -S POSTROUTING \| grep 10.10.10.0/24`), the sole NAT path, and the FORWARD ACCEPT rules keyed on `10.10.10.0/24` and destination rather than interface (outbound `-s 10.10.10.0/24 ! -d 10.10.10.0/24`, return `-d 10.10.10.0/24 -m conntrack --ctstate ESTABLISHED,RELATED`) without flushing Docker/libvirt/UFW chains. The `inet labnat` table provides forward accepts/counters only; `--cleanup` deletes exactly those nat/FORWARD rules (all copies) and table `inet labnat` |
| `pfsense-ha-lab-nat.service` | systemd oneshot (`RemainAfterExit=yes`): `ExecStart`/`ExecReload` run `cloud-nat-load.sh` (re-assert bridge-netfilter off, transactional `inet labnat` load + idempotent nat POSTROUTING SNAT/RETURN rules + FORWARD accepts), `ExecStop` runs it with `--cleanup`. The distro `nftables.service` stays disabled. Teardown: `sudo systemctl disable --now pfsense-ha-lab-nat.service`, remove the unit plus `/etc/pfsense-ha-lab/cloud-nat.nft`, `cloud-nat-load.sh` and the dispatcher, then `sudo systemctl daemon-reload` |
| `90-pfsense-ha-lab-nat` | NetworkManager dispatcher installed to `/etc/NetworkManager/dispatcher.d/` (0755): on `up`, `dhcp4-change` or `connectivity-change` it logs the interface/event and runs `systemctl reload pfsense-ha-lab-nat.service` (best effort), so the explicit SNAT source follows a new uplink DHCP lease; other events are ignored (#108) |
| `provision/` | Reconstructed provisioning helpers committed in M1 (#11): image staging, unattended serial install, GUI config download/restore/base-config generation, SSH runner; see `provision/README.en.md` |
| `golden/` | M1 golden-state driver (`golden.py`): `start` → `verify` → `export-configs` → `snapshot` for FW1/FW2; see `golden/README.en.md` |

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
- **M1 is complete/live-verified (2026-12-15; #9–#12 closed).** Historical
  note: the pre-M1 host network was ephemeral and lost in the 2026-12-15
  reboot (domains persisted, shut off); recovery (#9–#12) is now delivered.
  Golden run: `golden.py` `verify` 10 PASS / 0 FAIL / 0 SKIP (GUIs 200, NIC
  order WAN/LAN/SYNC, SSH hostname + interface IPs); config backups outside
  the repo at
  `/home/nkz/.local/share/pfsense-ha-lab/backups/20261215T102415Z`
  (0700/0600, `SHA256SUMS` verified); golden snapshots `fw1-clean` (fw1),
  `fw2-clean` (fw2) and `fw-clean` (both domains) exist. VMs left shut off;
  no experiments or `results/raw/` evidence runs exist yet.
- Host-network persistence is applied (M1 #9/#12): NetworkManager profiles
  `lab-br-lan`/`lab-br-sync`/`lab-br-cloud` + `lab-lan-shim` (macvlan on
  `br-lan`, `10.10.20.2/24`) / `lab-cloud-shim` (`10.10.10.1/24`), all
  autoconnect with STP/multicast snooping off, plus `/etc/sysctl.d/
  99-pfsense-ha-lab.conf` (`ip_forward=1`, `bridge-nf-call-*=0` and
  `br_netfilter` in modules-load.d), via `host-bridges.sh` /
  `root-bootstrap.sh` — see
  [host-network runbook](../../docs/en/runbooks/host-network.md). The
  scoped no-argument `sudo ".../infra/kvm/root-bootstrap.sh"` was executed
  successfully (exact-path sudoers only; rerun idempotent). With the VMs
  off the bridges are `DOWN`/`NO-CARRIER` and the shims `LOWERLAYERDOWN`
  until a VM provides carrier, then they reconnect automatically. A live
  host-reboot persistence test is still pending (profiles/sysctl persisted;
  no full G1 reboot proof yet). NAT/firewall rules remain M2 (#13/#14 next).

Define a domain from a template (already used for the FW1/FW2 installs):
`virsh define domain-fw1.xml`.
