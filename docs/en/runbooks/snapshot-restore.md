# Runbook — Snapshots

Canonical checkpoints (libvirt internal/qcow2 snapshots):

| Snapshot | Meaning |
|---|---|
| `fw1-clean`, `fw2-clean` | Fresh installs, base IPs |
| `fw-clean` | Both nodes, identical interface order, unique IPs |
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

> Note: for a non-root user, a bare `virsh` invocation defaults to
> `qemu:///session` and shows no system domains; the lab domains live on
> `qemu:///system`, so always pass `-c qemu:///system` (or set
> `LIBVIRT_DEFAULT_URI=qemu:///system`).

Rules: snapshot only from a known state; restore `ha-working` before every
experiment run; a snapshot is not a backup — also export `config.xml`
(encrypted, git-ignored) at each gate and record its SHA-256 in the build log.
