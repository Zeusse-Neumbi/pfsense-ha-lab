# Runbook — Snapshots

Canonical checkpoints (libvirt internal/qcow2 snapshots):

| Snapshot | Meaning |
|---|---|
| `fw1-clean`, `fw2-clean` | Verified per-node base config (M1 golden state; **not** fresh-install captures — the base configs were already applied on disk). They predate the offline sudo package (M2 #14): restoring one alone removes the Ansible sudo prerequisite. |
| `fw-clean` | Pair checkpoint on both nodes: identical interface order, unique per-node base IPs (same verified M1 golden state; also predates the offline sudo package) |
| `ha-pre` | Pair checkpoint taken before the M3 HA changes (fallback; superseded by `ha-working`) |
| `pfsync-on` | SYNC rules + pfsync configured both nodes |
| `xmlrpc-on` | Configuration sync verified |
| `ha-working` | M3 #15 HA verified (2.7.2): pfsync/XMLRPC/CARP up, FW1 MASTER / FW2 BACKUP. Pair checkpoint taken **disk-only with both VMs gracefully shut off** on 2026-12-16; **pre-CE-2.9.2 rollback checkpoint** |
| `services-ready` | M3 #16 verified on **CE 2.9.2 / FreeBSD 16** (2026-12-17): Kea DHCPv4 HA, LAN pool, DNS via VIP, outbound NAT to WAN VIP; containers verified. Pair checkpoint taken **disk-only with both VMs gracefully shut off** on 2026-12-17; **reference for M4 experiments** |
| `services-ready-pfsync-off` | Derived from `services-ready` with `e04-pfsync-off.yml` (pfsync disabled; E04 ablation OFF cell). Boot-verified 2026-12-18 with the gate variant `STEADY_STATE_PFSYNC=off` (17/17 PASS; asserts pfsync configuration off and `pfsync0` without `syncdev`); created 2026-12-18, **never recreate it in place** |
| `services-ready-e07` | Derived from `services-ready` with `e07-port-forward.yml` (WAN VIP port-forward to web; E07 main runs; also restored by negative-control r07, which rebinds the rule live to the physical WAN IP). Boot-verified; created 2026-12-17 |
| `services-ready-e07-phys` | Derived from `services-ready` for the E07 negative control (forward bound to FW1's physical WAN 10.10.10.11; used by r06, superseded by r07). Boot-verified; created 2026-12-17 |
| `services-ready-timingA` | Derived from `services-ready` for E08 profile A (advbase 1, FW1 skew 1 / FW2 101). Boot-verified; created 2026-12-17 |
| `services-ready-timingB` | Derived from `services-ready` for E08 profile B (advbase 2, skew 1/101). Boot-verified; created 2026-12-17 |
| `services-ready-timingC` | Derived from `services-ready` for E08 profile C (advbase 1, FW1 skew 100 / FW2 200). Boot-verified; created 2026-12-17 |

> Caveat: the golden checkpoints predate the offline sudo package
> (M2 #14). Restoring one alone removes `pfSense-pkg-sudo` and breaks the
> Ansible prerequisite; reinstall the pinned package before running Ansible.
> The M3 checkpoints `ha-pre`, `ha-working` (2.7.2) and `services-ready`
> (2.9.2) were added alongside the golden snapshots, which were left
> untouched. Restoring `ha-working` returns the pair to 2.7.2 (no Kea HA or
> services); use `services-ready` for M4 runs. The derived snapshots
> (`services-ready-pfsync-off`, `services-ready-e07*`,
> `services-ready-timing*`) are **derived from `services-ready`** with
> `e04-pfsync-off.yml` / `e07-port-forward.yml` / `e08-carp-profile.yml` —
> never recreate them in place. Each was boot-verified with the steady-state
> gate PASS: `pfsync syncok: 1` on both nodes for the E07/E08 snapshots, and
> for the ablated E04 cell the gate variant `STEADY_STATE_PFSYNC=off` (pfsync
> expected off). Applying an E08 profile live
> transiently left fw2 `syncok: 0` until the pair was shut down/snapshotted
> and rebooted. E07 negative control r07 restores `services-ready-e07` and
> rebinds the rule live to the physical WAN IP; `services-ready-e07-phys`
> (used by the superseded r06) is retained but not used by r07.

## Creating a checkpoint

Create pair checkpoints on **both** nodes from the same verified
state, with both VMs shut off for a disk-only checkpoint (example: the
`ha-working` reference, created 2026-12-16):

```bash
virsh -c qemu:///system snapshot-list fw1
virsh -c qemu:///system snapshot-list fw2
virsh -c qemu:///system snapshot-create-as fw1 ha-working "CARP up, FW1 MASTER"
virsh -c qemu:///system snapshot-create-as fw2 ha-working "CARP up, FW2 BACKUP"
```

`ha-working` (2.7.2 rollback) and `services-ready` (2.9.2 reference) already
exist on both nodes; do not recreate them in place. Derive a new name for a
new state from the applicable checkpoint. The M1 golden checkpoints (`fw1-clean`
on fw1, `fw2-clean` on fw2, and `fw-clean` on both nodes) are created by
[`infra/kvm/golden/golden.py`](../../../infra/kvm/golden/README.en.md):
run `start -> verify -> export-configs -> snapshot` from the repo
root. `snapshot` gracefully shuts the VMs down first, skips existing
names idempotently, lists the snapshots afterwards, and leaves the
VMs shut off (run `start` again to power them on). Export `config.xml`
first — a snapshot is not a backup — and record only its SHA-256 in
the build log (see the golden README for the backup location).

## Restoring a pair checkpoint (shut-off snapshots)

> Reverting only `fw1` to a pair checkpoint while `fw2` stays on a
> different state desynchronises the pair. Pair snapshots
> (`fw-clean`, `ha-pre`, `pfsync-on`, `xmlrpc-on`, `ha-working`,
> `services-ready`, …) must always be reverted on **both** nodes.
> For snapshots taken shut off, both VMs are shut off first
> (below); for snapshots taken while running, see "Restoring an
> active snapshot" below. **Neither node may start (or resume)
> until BOTH reverts have succeeded.**

```bash
# 1. Shut off BOTH nodes first (graceful; wait for 'shut off').
virsh -c qemu:///system shutdown fw1
virsh -c qemu:///system shutdown fw2
test "$(virsh -c qemu:///system domstate fw1)" = "shut off" &&
test "$(virsh -c qemu:///system domstate fw2)" = "shut off" &&

# 2. Revert the pair checkpoint on BOTH fw1 and fw2. The && chain
#    stops here if either revert fails: do NOT start anything (see
#    recovery below).
virsh -c qemu:///system snapshot-revert fw1 fw-clean &&
virsh -c qemu:///system snapshot-revert fw2 fw-clean &&

# 3. Start the pair again and verify (reached only if both reverts
#    above succeeded).
python3 infra/kvm/golden/golden.py start &&
python3 infra/kvm/golden/golden.py verify
```

If a `domstate` test fails only because a graceful shutdown is
still in progress, wait for `shut off` and re-check; do not
proceed to step 2 until both tests pass.

**If either revert fails — STOP, start neither node.** Do not run
`golden.py start`: in this shut-off state it would start both
nodes in different states. Recovery:

1. Leave/keep both nodes **shut off** (the node whose revert
   succeeded stays shut off; verify with `domstate` on both).
2. Run `snapshot-list` on both and read the failing `virsh` error;
   confirm the intended checkpoint exists on the node whose revert
   failed (per-node names: `fw1-clean` only on fw1, `fw2-clean`
   only on fw2; `fw-clean` on both).
3. Fix the cause, then complete **every pending revert** before
   starting either node: retry the failed revert **and any revert
   the `&&` chain skipped** — e.g. if the fw1 revert failed, the
   fw2 revert was never attempted, even though both nodes can
   report `shut off`. Re-run `snapshot-revert` for both nodes (at
   minimum the failed and every skipped revert), then re-check
   both nodes' states before starting the pair. Never leave a
   skipped revert pending while starting the other node.
4. If the pair cannot be completed that way (e.g. the checkpoint
   is missing on one node), leave both nodes shut off and restore
   the pair by another verified route on **both** nodes — e.g.
   restore the exported `config.xml` backups, or recreate the pair
   checkpoint from the same verified state on both nodes. Never
   start a mismatched pair. The `pfrestore.py` GUI restore needs
   a *running* node, so restore the backups **one node at a time,
   isolated**: keep the other node shut off for the whole
   operation (no sync/CARP/XMLRPC peer is running; `br-sync` has
   no host interface, so there is no sync traffic to a shut-off
   peer), start **only** the target node with
   `virsh -c qemu:///system start fwX` (never `golden.py start`,
   which starts both), wait until its GUI is reachable, run
   `infra/kvm/provision/pfrestore.py` for that node only (pass
   `--ca-file <CA bundle>` if you want TLS verification; otherwise
   the lab's self-signed certificate is accepted unverified, with
   a warning), wait out any reboot it triggers and verify the
   node, then **shut the target node off again and confirm
   `shut off` before touching the other node** — never leave a
   restored node running against an unrestored peer. Repeat for
   the second node with its own backup. Only once **both** nodes
   are restored and verified and both are shut off may you start
   the pair together (`golden.py start`, then `verify`).

### Restoring an active snapshot (taken while running)

Snapshots created while the VMs were running (without `--disk-only`)
are *active* (disk and RAM): a plain revert would return fw1 to
running immediately, before fw2 is reverted. The 2026-12-16
`ha-working` and `services-ready` checkpoints are **disk-only** (both VMs
were shut off), so restore either with the shut-off workflow above. For an active checkpoint,
revert both **paused** instead, and resume only after both reverts
succeed (replace `active-checkpoint` with its name):

```bash
virsh -c qemu:///system snapshot-revert --paused fw1 active-checkpoint &&
virsh -c qemu:///system snapshot-revert --paused fw2 active-checkpoint &&
test "$(virsh -c qemu:///system domstate fw1)" = "paused" &&
test "$(virsh -c qemu:///system domstate fw2)" = "paused" &&

# Only now, with both reverts done, resume the pair and verify
# (do not use `golden.py start` on paused domains).
virsh -c qemu:///system resume fw1 &&
virsh -c qemu:///system resume fw2 &&
python3 infra/kvm/golden/golden.py verify
```

If either paused revert fails, apply the same STOP/recovery rule:
resume **neither** node, keep the successfully reverted node
paused, fix the cause, then complete **every pending revert**
before resuming either node — retry the failed revert **and any
revert the `&&` chain skipped** (e.g. if the fw1 `--paused` revert
failed, fw2 was never attempted; re-running the already-succeeded
`--paused` revert is harmless and keeps the chain simple: re-run
both), and resume the pair only once both reverts have succeeded
and both domains report `paused`. If the successfully reverted
node was **shut off** instead of left paused, `virsh resume`
cannot resume it: run `snapshot-revert --paused` **again** for
that node first (this returns it to the checkpoint in the paused
state), and only then — with both reverts succeeded and both
nodes `paused` — resume the pair.

Per-node-only alternative (intentional single-node rollback, still
both nodes): revert `fw1-clean` on `fw1` **and** `fw2-clean` on
`fw2`, again with both VMs shut off, then `golden.py start` — if
either revert fails, stop and start neither (see recovery above).
Do not mix one node's clean snapshot with the other node's pair
snapshot.

> Note: for a non-root user, a bare `virsh` invocation defaults to
> `qemu:///session` and shows no system domains; the lab domains live on
> `qemu:///system`, so always pass `-c qemu:///system` (or set
> `LIBVIRT_DEFAULT_URI=qemu:///system`).

Rules: snapshot only from a known state; revert the pair checkpoint
(`services-ready` — 2.9.2, disk-only 2026-12-17 — before every M4
experiment run; `ha-working` is the 2.7.2 rollback checkpoint) on **both**
nodes — shut-off snapshots with both nodes off, active
snapshots with `--paused` — and start/resume neither node until both
reverts have succeeded; a snapshot is not a backup — also export
`config.xml` at each gate and record its SHA-256 in the build log. Those
exported backups are **plaintext** files, **not encrypted**, kept
outside the repo and git-ignored: `golden.py export-configs`
writes them mode `0600` in a `0700` directory under
`~/.local/share/pfsense-ha-lab/backups/<UTC timestamp>/`, and the
provision helpers write their `configs/` files mode `0600` under
`~/.local/share/pfsense-ha-lab/` (`$XDG_DATA_HOME/pfsense-ha-lab/`
when honoured by the helper). Their permissions and location
outside the repo are what protect them.
