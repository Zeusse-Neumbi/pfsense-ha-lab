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

## Creating a checkpoint

Create pair checkpoints on **both** nodes from the same verified
state (example: the `ha-working` reference):

```bash
virsh -c qemu:///system snapshot-list fw1
virsh -c qemu:///system snapshot-list fw2
virsh -c qemu:///system snapshot-create-as fw1 ha-working "CARP up, FW1 MASTER"
virsh -c qemu:///system snapshot-create-as fw2 ha-working "CARP up, FW2 BACKUP"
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

## Restoring a checkpoint (pair procedure — never one node only)

> Reverting only `fw1` to a pair checkpoint while `fw2` stays on a
> different state desynchronises the pair. Pair snapshots
> (`fw-clean`, `pfsync-on`, `xmlrpc-on`, `ha-working`,
> `services-ready`, …) must always be reverted on **both** nodes,
> with both VMs shut off.

```bash
# 1. Shut off BOTH nodes first (graceful; wait for 'shut off').
virsh -c qemu:///system shutdown fw1
virsh -c qemu:///system shutdown fw2
virsh -c qemu:///system domstate fw1   # shut off
virsh -c qemu:///system domstate fw2   # shut off

# 2. Revert the pair checkpoint on BOTH fw1 and fw2.
virsh -c qemu:///system snapshot-revert fw1 fw-clean
virsh -c qemu:///system snapshot-revert fw2 fw-clean

# 3. Start the pair again and verify.
/usr/bin/python3 infra/kvm/golden/golden.py start
/usr/bin/python3 infra/kvm/golden/golden.py verify
```

Per-node-only alternative (intentional single-node rollback): revert
`fw1-clean` on `fw1` **and** `fw2-clean` on `fw2`, again with both
VMs shut off, then `golden.py start`. Do not mix one node's clean
snapshot with the other node's pair snapshot.

> Note: for a non-root user, a bare `virsh` invocation defaults to
> `qemu:///session` and shows no system domains; the lab domains live on
> `qemu:///system`, so always pass `-c qemu:///system` (or set
> `LIBVIRT_DEFAULT_URI=qemu:///system`).

Rules: snapshot only from a known state; shut both nodes off and
revert the pair checkpoint (`ha-working` before every experiment run)
on **both** nodes, then start; a snapshot is not a backup — also
export `config.xml` at each gate and record its SHA-256 in the build
log. Those exported backups are **plaintext** files (mode
`0600`, parent dirs `0700`) kept outside the repo under
`~/.local/share/pfsense-ha-lab/` (`$XDG_DATA_HOME/pfsense-ha-lab/...`:
`configs/` from the provision helpers, `backups/<UTC timestamp>/`
from `golden.py export-configs`) and git-ignored — they are **not
encrypted**, so their permissions and location are what protect them.
