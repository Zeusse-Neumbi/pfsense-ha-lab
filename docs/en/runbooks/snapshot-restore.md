# Runbook — Snapshots

Canonical checkpoints (libvirt internal/qcow2 snapshots):

| Snapshot | Meaning |
|---|---|
| `fw1-clean`, `fw2-clean` | Verified per-node base config (M1 golden state; **not** fresh-install captures — the base configs were already applied on disk) |
| `fw-clean` | Pair checkpoint on both nodes: identical interface order, unique per-node base IPs (same verified M1 golden state) |
| `pfsync-on` | SYNC rules + pfsync configured both nodes |
| `xmlrpc-on` | Configuration sync verified |
| `ha-working` | CARP VIPs up: FW1 MASTER / FW2 BACKUP — **reference for experiments** |
| `services-ready` | NAT + Kea HA + DNS complete |
| `ha-working-pfsync-off` | Derived from `ha-working`, pfsync disabled (E04 ablation) |

```bash
virsh -c qemu:///system snapshot-list fw1
virsh -c qemu:///system snapshot-create-as fw1 ha-working "CARP up, FW1 MASTER"
virsh -c qemu:///system snapshot-revert fw1 ha-working   # restore point-in-time state
```

The M1 golden checkpoints (`fw1-clean`, `fw2-clean`, `fw-clean` on
both nodes) are created by
[`infra/kvm/golden/golden.py`](../../../infra/kvm/golden/README.en.md):
run `start -> verify -> export-configs -> snapshot` from the repo
root. `snapshot` gracefully shuts the VMs down first, skips existing
names idempotently, lists the snapshots afterwards, and leaves the
VMs shut off (run `start` again to power them on). Export `config.xml`
first — a snapshot is not a backup — and record only its SHA-256 in
the build log (see the golden README for the backup location).

> Note: for a non-root user, a bare `virsh` invocation defaults to
> `qemu:///session` and shows no system domains; the lab domains live on
> `qemu:///system`, so always pass `-c qemu:///system` (or set
> `LIBVIRT_DEFAULT_URI=qemu:///system`).

Rules: snapshot only from a known state; restore `ha-working` before every
experiment run; a snapshot is not a backup — also export `config.xml`
(encrypted, git-ignored) at each gate and record its SHA-256 in the build log.
