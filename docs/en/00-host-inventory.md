# 00 — Host inventory (preliminary, Phase 0)

Status: **preliminary scaffold measurement** taken 2026-12-12 before any
installation. Phase 0 completion requires re-running `make inventory` after
KVM/libvirt and Ansible are installed (no downloads have been performed yet).

| Fact | Observed value |
|---|---|
| RAM | 15 Gi total (≈6.8 Gi available at measurement time) — satisfies the ≥ 8 GB decision |
| Swap | 29 Gi (unused) |
| Disk free on `/home` | **13 GB free, 96 % used — TIGHT** |
| `/dev/kvm` | present (`crw-rw----+ root kvm`) |
| `docker` | present (`/usr/bin/docker`) |
| `make`, `python3` | present |
| `virsh` (libvirt) | **missing — to be installed in Phase 0/1 (not done in scaffold)** |
| `ansible` | **missing — to be installed in Phase 0/8 (not done in scaffold)** |
| VirtualBox (`VBoxManage`) | missing — not needed for the KVM path |

## Implications recorded for the build

1. **Disk is the binding constraint**, not RAM. Two pfSense images at the
   planned 12 GB *thin* qcow2 should consume only a few GB each after install,
   but the 13 GB free budget must be re-checked before creating images, and
   old experiments/captures must be pruned (pcaps are git-ignored by default).
2. CPU core count and exact distro/NetworkManager-vs-networkd choice are still
   to be recorded here in Phase 0 — they decide how bridges are persisted.
3. KVM device exists, so the KVM path is viable; the missing `virsh` is a
   tooling gap, not a hardware gap.

## Commands used (read-only)

```bash
free -h; df -h .; ls -l /dev/kvm
command -v virsh docker ansible make python3 VBoxManage
make inventory   # same facts, from the repo root
```
