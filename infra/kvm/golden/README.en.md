# infra/kvm/golden — M1 golden state (start, verify, export, snapshot)

[Français](README.fr.md)

`golden.py` drives the already-defined FW1/FW2 libvirt domains
(`virsh -c qemu:///system`) through the M1 golden-state sequence
(issue #10):

```text
start -> verify -> export-configs -> snapshot
```

It captures the **verified per-node base-config state** that is already
applied on the FW1/FW2 disks as golden snapshots, and exports private
`config.xml` backups whose SHA-256 hashes can go into the build log.
It never creates bridges, shims, disks or domains, never uses `sudo`,
and never writes a `config.xml` into the git repository.

## Prerequisites

- M1 persistent host network applied (#9): bridges `br-cloud`,
  `br-lan`, `br-sync` and macvlan shims `cloud-shim` (10.10.10.1/24,
  WAN gateway segment) and `lan-shim` (10.10.20.2/24, LAN segment)
  exist. See `../host-bridges.sh` and its README; `golden.py` only
  *checks* for them and fails with an actionable message if they are
  missing.
- The FW1/FW2 domains are defined on `qemu:///system` with their
  installed disks (`virtio`, bus-0 slots), as in
  `../domain-fw1.xml` / `../domain-fw2.xml`. Per-node base configs are
  already applied on disk: FW1 = WAN 10.10.10.11/24, LAN
  10.10.20.252/24, SYNC 172.16.20.1/30; FW2 = WAN 10.10.10.12/24, LAN
  10.10.20.253/24, SYNC 172.16.20.2/30. NIC order on both domains is
  WAN (`br-cloud`), LAN (`br-lan`), SYNC (`br-sync`).
- Python 3.10+ available as `python3`. Two third-party packages are
  imported lazily, only where needed: `requests` for `export-configs`
  and `paramiko` for the SSH part of `verify` (install e.g.
  `sudo apt install python3-requests python3-paramiko` or
  `python3 -m pip install --user requests paramiko`). Everything else
  is standard library.

## Environment variables (no secrets in git, none on the CLI)

| Variable | Meaning |
|---|---|
| `PFSENSE_USER` | GUI/SSH user (default: `admin`) |
| `PFSENSE_PASSWORD` | GUI/SSH password. Required for `export-configs`; `verify` runs its SSH checks only when it is set. Never pass it as a CLI argument (shell history / process list), never commit it. Until it is changed it is the installer default. |
| `PFSENSE_HA_ALLOW_BACKUP_IN_REPO=1` | Exceptional override that lets `export-configs` write inside a git working tree. Off by default; see "Backup location" below. |
| `REQUESTS_CA_BUNDLE` / `CURL_CA_BUNDLE` | CA bundle file/directory to verify GUI TLS when no `--ca-file` is given (`--ca-file` wins; an invalid bundle is an error, never silently ignored). With neither, GUI TLS is unverified and a loud warning is printed. |

```bash
export PFSENSE_PASSWORD='…'   # from your secret store, not from git
```

## Run sequence

From the repository root:

```bash
python3 infra/kvm/golden/golden.py start            # check links, start VMs, wait for GUIs (~180 s)
python3 infra/kvm/golden/golden.py verify           # strict checks, PASS/FAIL summary
python3 infra/kvm/golden/golden.py export-configs   # private config.xml backups + SHA-256
python3 infra/kvm/golden/golden.py snapshot         # graceful shutdown, golden snapshots, VMs left off
```

### `start`

Verifies that `br-cloud`, `br-lan`, `br-sync`, `cloud-shim` and
`lan-shim` exist (fails listing the missing ones and pointing at #9 /
`host-bridges.sh`), starts `fw1`/`fw2` with
`virsh -c qemu:///system start` if they are shut off (already-running
VMs are left alone), then waits up to `--timeout` seconds (default
180) for both `https://10.10.20.252/` and `https://10.10.20.253/` to
answer HTTP 200 (TLS verified only with `--ca-file` or a valid `REQUESTS_CA_BUNDLE`/`CURL_CA_BUNDLE` — lab GUIs use self-signed certificates; otherwise unverified, with a loud warning). This is the only subcommand that changes VM power
state, besides the shutdown inside `snapshot`.

### `verify`

Read-only. Prints a `[PASS]`/`[FAIL]`/`[SKIP]` line per check and a
final summary; exits non-zero if anything failed:

- both domains are `running` (`virsh domstate`);
- `virsh domiflist` NIC sources are exactly
  `br-cloud`, `br-lan`, `br-sync` in that order (WAN/LAN/SYNC);
- both GUIs answer HTTP 200;
- `ping` reaches 10.10.20.252 and 10.10.20.253;
- if `PFSENSE_PASSWORD` is set: SSH (paramiko; host keys verified against `~/.ssh/known_hosts` by default — seed it with `ssh-keyscan`/an OpenSSH login first, or pass `verify --auto-add-host-key` for explicit first-contact TOFU) into both nodes and assert
  `vtnet0` = 10.10.10.11/.12, `vtnet1` = 10.10.20.252/.253,
  `vtnet2` = 172.16.20.1/.2 and hostname `fw1`/`fw2`
  (a `fw1.lab.local`-style FQDN is accepted). Without the password
  these two checks are reported as `[SKIP]` and the run is *partial*.

### `export-configs`

Logs in to both GUIs (`__csrf_magic` handling on `/index.php`, then
the "Download configuration as XML" action on `/diag_backup.php` —
the same flow as the earlier `pfdownload.py` session script), then
validates that each download parses as `<pfsense>` XML and records
its SHA-256. Both configs are downloaded and validated **before**
anything is written, so a failure on FW2 leaves no half backup.

Backup location and secret policy:

- Default: `~/.local/share/pfsense-ha-lab/backups/<UTC timestamp>/`
  (e.g. `20261215T123456Z/`), created with mode `0700`; every file is
  `0600`. `--backup-dir PATH` overrides the directory.
- Writing inside a git working tree is **refused by default**
  (checked before any login), even with `--backup-dir`; set
  `PFSENSE_HA_ALLOW_BACKUP_IN_REPO=1` only if you knowingly want that.
  `config.xml` backups must never be committed (see `.gitignore`).
- Contents: `fw1-config.xml`, `fw2-config.xml`, `SHA256SUMS`, and
  `manifest.json` (UTC creation time, per-node source URL, file name,
  size, SHA-256, hostname found in the config). **Only the hashes in
  `SHA256SUMS` belong in the build log** — never paste a `config.xml`
  or the password there.

### `snapshot`

Idempotent. Creates, per `docs/en/runbooks/snapshot-restore.md`:

| Snapshot | Domains | Meaning here |
|---|---|---|
| `fw1-clean` | fw1 | Verified FW1 per-node base config |
| `fw2-clean` | fw2 | Verified FW2 per-node base config |
| `fw-clean` | fw1 **and** fw2 | Pair checkpoint: identical NIC order, unique per-node IPs |

These capture the verified base-config state **already applied on
disk**. They are *not* fresh-install captures — that state cannot be
recreated without reinstalling, because the base configs were already
restored onto the disks. Run `export-configs` first so the matching
`config.xml` hashes are on record.

Deterministic behaviour: if every golden snapshot already exists,
nothing happens (no shutdown). Otherwise `golden.py` gracefully
shuts down whichever VMs are running (`virsh shutdown`, waits —
never `destroy`), creates the missing disk-only snapshots with
`virsh -c qemu:///system snapshot-create-as`, lists the snapshots,
and **leaves the VMs shut off**. Run `start` again when you need them
running. A snapshot is not a backup: keep the exported `config.xml`
copies too.

Rollback to a golden checkpoint:

```bash
virsh -c qemu:///system snapshot-list fw1
virsh -c qemu:///system snapshot-revert fw1 fw-clean   # and the same on fw2
python3 infra/kvm/golden/golden.py start
```

### `status`

Informational, read-only summary: host links, domain state, NIC
bridges, snapshot names, GUI reachability. Unlike `verify` it does
not fail on shut-off VMs.

## Expected output for the build log

Record, per gate: the `verify` summary line (`verify: … PASS …`),
the two SHA-256 lines printed by `export-configs` (plus the backup
directory path and its `manifest.json` timestamp), and the
`snapshot-list` output for both domains from `snapshot`. Example
shape (hashes abbreviated):

```text
verify: 10 PASS, 0 FAIL, 0 SKIP (10 checks)
verify: PASS
fw1-config.xml sha256=<64 hex chars>
fw2-config.xml sha256=<64 hex chars>
export-configs: OK, backup directory ~/.local/share/pfsense-ha-lab/backups/20261215T123456Z/ (mode 0700)
  fw1-clean, fw-clean   (snapshot-list fw1)
  fw2-clean, fw-clean   (snapshot-list fw2)
```

## What is and is not automated

Automated: bridge/shim *existence* checks, VM start/stop for the
snapshot, GUI/ping/NIC/SSH verification, config.xml download +
hashing, golden snapshot creation.

Not automated (other issues / manual steps): creating or persisting
host bridges, shims, NAT rules (#9); defining domains or creating
disks; pfSense installation; restoring a `config.xml` into a guest;
any HA configuration (CARP, pfsync, XMLRPC sync) — later milestones.

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| `start`: "required host bridges/shims are missing" | Persistent host network (#9) not applied yet; see Prerequisites. |
| GUI wait times out in `start` | Guest still booting (retry), LAN segment down (`lan-shim`/`br-lan`, host routes), or guest console shows an error (`virsh -c qemu:///system console fw1`). |
| `verify` FAIL on NIC bridges | Domain NIC order/sources drifted from `domain-fw*.xml`; fix the domain definition — order is contractual for later XMLRPC sync. |
| SSH checks `[SKIP]` | `PFSENSE_PASSWORD` unset in this shell; export it to enable them. |
| SSH auth failure | Wrong `PFSENSE_USER`/`PFSENSE_PASSWORD`, or SSH not enabled in the guest base config. |
| SSH host-key verification failed | Host key not in `~/.ssh/known_hosts` (default RejectPolicy); seed it (`ssh-keyscan <LAN IP>`) or use `verify --auto-add-host-key` for explicit TOFU. |
| CA bundle error / TLS warning | `--ca-file`/`REQUESTS_CA_BUNDLE` points at a missing/unreadable bundle (fix or unset it), or neither is set so GUI TLS is unverified (loud warning). |
| `paramiko`/`requests` missing | Install per Prerequisites; `start`/`status` (and `verify` without a password) work without them. |
| "refusing to write … inside a git working tree" | Backup dir is inside the repo; use the default location or a path outside it (see override above). |
