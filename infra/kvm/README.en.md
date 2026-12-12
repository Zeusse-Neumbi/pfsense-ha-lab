# infra/kvm — KVM/libvirt layer

[Français](README.fr.md)

| File | Purpose |
|---|---|
| `domain-fw1.xml` / `domain-fw2.xml` | Libvirt domain templates: 1 vCPU, 2 GB RAM, virtio disk + 3 virtio NICs as `type='bridge'` on `br-cloud`/`br-lan`/`br-sync`, `<cpu mode='host-passthrough'>` |
| `host-bridges.sh` | **Check-only by default**: prints the bridges/shims it would create. `--apply` requires `LAB_CONFIRM=YES` and root |
| `cloud-nat.nft` | nftables masquerade for the cloud segment (host NAT via `cloud-shim`) |

## Non-negotiable template choices (see research protocol)

- Interface type **bridge**, never macvtap/direct — CARP over macvtap is
  reported broken; Linux bridges forward the multicast heartbeats correctly.
- No `macTableManager="libvirt"` anywhere — it can break multicast and
  guest-initiated MAC changes (CARP virtual MACs).
- Identical NIC order on both domains: WAN, LAN, SYNC. XMLRPC sync assumes it.
- Disk/ISO paths point to `/var/lib/libvirt/images/` — **nothing is downloaded
  by this scaffold**; Phase 2 supplies the official pfSense CE ISO.

Apply (Phase 1–2 only, reviewed first): `virsh define domain-fw1.xml`.
