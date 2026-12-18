# Runbook — M4 harness (steady-state gate, fault injector, evidence)

The harness runs the experiments from a verified, reproducible state. It is
read-only except for the explicit `inject_fault.sh --apply` fault actions and
`collect_evidence.sh` publishing a new run directory.

## Prerequisites

- Non-interactive SSH keys installed on both firewalls (`infra/ansible`:
  `playbooks/harness-ssh-key.yml`, #18); `ssh -o BatchMode=yes admin@10.10.20.252 hostname`
  and `.253` must return `fw1.lab.local` / `fw2.lab.local` without a password.
- Pair checkpoint `services-ready` restored on **both** nodes (CE 2.9.2,
  Kea HA/DNS/WAN-VIP NAT + harness key), with fw1 MASTER / fw2 BACKUP.
- Host tools: `virsh`, `docker`, `ssh`, `ping`; no root/sudo is needed for the
  harness (fault links use libvirt `domif-setlink`, not host `ip link`).

## Steady-state gate (before every run)

```bash
harness/check_steady_state.sh
```

Checks (all must pass; exit 0 healthy, 1 not ready, 2 usage/tooling):
fw1/fw2 domains running; FW1 MASTER / FW2 BACKUP on both CARP VIPs (WAN
vhid2, LAN vhid1; fails on INIT/double-MASTER); pfsync Creator IDs 1 and 2,
`syncdev: vtnet2`, crossed `syncpeer`, `syncok: 1` on both; Kea DHCPv4
active with TCP 8765 listener and established HA peer session on both; and a
clean ping window to LAN VIP `10.10.20.254` (default 20 pings at 1 s,
0% loss). `STEADY_STATE_PING_COUNT`/`_INTERVAL`/`_TIMEOUT` override the
window for tests. `STEADY_STATE_PFSYNC=off` is the E04 ablated cell: it
replaces the two pfsync Creator-ID and pfsync0 syncdev checks with assertions
that `hasync/pfsyncenabled` is off and `pfsync0` has no active `syncdev`
(CARP roles, Kea HA, VIP ping and all other checks stay unchanged). Live run
on 2026-12-17: all 17 PASS lines, 19.8 s.

## E04 ablation cell (pfsync off)

The E04 OFF cell restores the derived snapshot `services-ready-pfsync-off`
(created 2026-12-18 from `services-ready` with `e04-pfsync-off.yml`; never
recreate it in place) and runs the gate as
`STEADY_STATE_PFSYNC=off harness/check_steady_state.sh` (boot-verified 17/17
PASS: pfsync configuration off and `pfsync0` without `syncdev`). The optional
traffic endpoint is managed with `harness/e04-server.sh start|stop|status`:
`lab-e04-server` on lab-cloud at 10.10.10.102, key-only sshd + iperf3, host
public key mounted read-only (no secrets in the image or repository); restart
it per run.

## Fault injection (E02/E03/E05)

Safe by default: without `--apply` it prints the planned action and changes
nothing. `--apply` requires `LAB_CONFIRM=YES`:

```bash
harness/inject_fault.sh <action>                 # dry-run
LAB_CONFIRM=YES harness/inject_fault.sh --apply <action>
```

| Action | Effect |
|---|---|
| `planned-fw1` | persistent CARP maintenance on FW1 (`pfSsh.php playback enablecarpmaint`) — planned failover E02; restore with `ssh admin@10.10.20.252 '/usr/local/sbin/pfSsh.php playback disablecarpmaint'` |
| `poweroff-fw1` | `virsh destroy fw1` — unplanned failure E03/E04 |
| `fw1-lan-down`, `fw1-wan-down`, `fw1-sync-down` | libvirt `domif-setlink fw1 <MAC> down` (cable pull on LAN/WAN/SYNC vNIC) — E05 |
| `fw1-up` | start FW1 if shut off, then `domif-setlink` up on all three vNICs (restore) |

Live smoke-tested 2026-12-17: `planned-fw1` moved CARP to FW2 and
`disablecarpmaint` restored FW1 MASTER; `poweroff-fw1` moved both VIPs to
FW2, `fw1-up` booted FW1 and CARP reconverged (FW1 MASTER / FW2 BACKUP);
`fw1-lan-down`, `fw1-wan-down` and `fw1-sync-down` removed the relevant
link/session and `fw1-up` restored links (matrix 26/26 PASS after restore).
After any fault action, rerun `harness/check_steady_state.sh`; allow ~20–30 s
after an FW1 boot for CARP to converge. Before a run, restore
`services-ready` on both nodes (see `snapshot-restore.md`).

## Evidence collection

`harness/collect_evidence.sh` publishes one immutable run directory under
`results/raw/<run-id>/` from a new timestamped run-id and supplied artifact
files (schema: `docs/en/06-evidence-policy.md`):

```bash
HYPOTHESIS=H1 OPERATOR=... PFSENSE_VERSION='pfSense CE 2.9.2-RELEASE' \
  CONFIG_SHA256_FW1=<64-hex> CONFIG_SHA256_FW2=<64-hex> \
  SNAPSHOT=services-ready NOTES='...' \
  harness/collect_evidence.sh E01 20261217T120000Z-e01-r01 \
  <artifact> [artifact...]
```

Optional `FAULT=<cell>` (E05: `lan-down`, `wan-down`, `sync-down`) and
`CARP_PROFILE=<A|B|C>` (E08) variables add the corresponding optional fields
to `metadata.json`. It validates metadata against
`results/metadata.schema.json`, hashes staged copies, refuses existing run
directories, and publishes atomically. Never edit an existing run: supersede
with a new run-id and reference the old one.
