# infra/ansible — pfSense reconciliation (Phase 8)

[Français](README.fr.md)

Goal: keep the GUI-built HA configuration reproducible as code with the
community **`pfsensible.core`** collection. The GUI stays canonical for
learning and screenshots; the playbook is read-only and must report
**zero change** against it.

Verified 2026-12-16 against the live pair: ansible-core 2.22.1,
pfsensible.core 0.8.0, sudo 1.9.14p3, pfSense-pkg-sudo 0.3_8.

| File | Purpose |
|---|---|
| `requirements.yml` | Declares `pfsensible.core`, pinned to the verified `0.8.0` (`ansible-galaxy collection install -r requirements.yml`) |
| `ansible.cfg` | Default `inventory.ini`, local + user collection paths, strict host-key checking (`known_hosts` must be pre-seeded) |
| `inventory.example.ini` | Example, **non-secret**: copy to git-ignored `inventory.ini`; fw1/fw2 (`10.10.20.252/.253`), SSH as `admin`, interpreter, expected WAN/LAN/SYNC IPs and subnets |
| `playbooks/check-ha.yml` | Read-only: baseline config assertions + sudo prerequisite checks; every task reports `changed=0` |
| `playbooks/ha-sync.yml` | Applies the HA baseline (PR1): pfsync over SYNC (`opt1`) with a per-node host ID and peer, plus the three SYNC pass rules (pfsync, XMLRPC 443, ICMP echo); idempotent, no XMLRPC target or CARP yet |
| `playbooks/ha-xmlrpc.yml` | Configures the XMLRPC configuration sync on the primary only (PR2: target `172.16.20.2`, `admin`, aliases) and measures an alias propagation probe (create, sync, latency assertion, always cleanup); the hasync task is idempotent |
| `playbooks/verify-ha.yml` | Read-only: checks the hasync/pfsync baseline, the XMLRPC sync direction (target/credentials on fw1, passive fw2), the loaded SYNC rules, `pfsync0` interface/peer and peer reachability |
| `pfsense-packages.yml` | Offline mirror base and pinned sudo packages (file names, versions, sha256) |

## Offline sudo side-load

`pkg.pfsense.org` has no A/AAAA DNS record (2026-12-16); only the SRV
record `_https._tcp.pkg.pfsense.org` resolves, to
`pkg00-atx.netgate.com` / `pkg01-atx.netgate.com`. The mirror still serves
packages, so both were downloaded from
`https://pkg00-atx.netgate.com/pfSense_v2_7_2_amd64-pfSense_v2_7_2/All/`
(exact files and sha256 in `pfsense-packages.yml`), checked with
`sha256sum`, copied to `/tmp` on each node and installed on both:

    env ASSUME_ALWAYS_YES=yes pkg add -f /tmp/sudo-1.9.14p3.pkg
    env ASSUME_ALWAYS_YES=yes pkg add -f /tmp/pfSense-pkg-sudo-0.3_8.pkg

## Run the read-only checks

    cd infra/ansible
    [ -e inventory.ini ] || cp inventory.example.ini inventory.ini   # git-ignored
    [ -e vault.yml ] || ansible-vault create vault.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/check-ha.yml

`vault.yml` is a genuine Ansible Vault file (mode 600) holding
`ansible_password` and `ansible_become_password`. The first command creates
it only when absent; later runs never overwrite it. Edit it with
`ansible-vault edit vault.yml`, or pass `--vault-password-file` pointing to
a file outside the repository instead of `--ask-vault-pass`.

Host keys must be pre-seeded in `known_hosts` because `ansible.cfg` sets
`host_key_checking = True`. Verify the lab entries before running:

    ssh-keygen -F 10.10.20.252
    ssh-keygen -F 10.10.20.253

Both must print a key. If one is missing, connect once manually (or use
`ssh-keyscan`) and compare the fingerprint out of band; never disable the
check to work around a mismatch.

Expected: `PLAY RECAP` with `changed=0` and `failed=0` for fw1 and fw2.

## Apply and verify the HA baseline (PR1)

Snapshot the pair first (`ha-pre`), because `ha-sync.yml` changes the live
configuration. A dry run is read-only:

    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass --check --diff playbooks/ha-sync.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/ha-sync.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/verify-ha.yml

PR1 only sets up pfsync/host IDs and the SYNC rules; XMLRPC configuration
synchronization and CARP virtual IPs follow in later PRs. Running
`ha-sync.yml` a second time must report `changed=0`.

## Apply and verify the XMLRPC sync (PR2)

`ha-xmlrpc.yml` sets the XMLRPC configuration sync on the primary only
(fw1 target `172.16.20.2`, user `admin`, password from `ansible_password`,
aliases enabled) and leaves fw2 passive. It then creates the temporary
`HA_SYNC_PROBE_M3` alias on fw1, triggers `pfsense_rewrite_config`, polls fw2
until the alias appears, asserts a latency of at most 10 s, and always
removes the alias (fw1 sync plus a direct fw2 fallback):

    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/ha-xmlrpc.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/ha-xmlrpc.yml  # hasync: changed=0
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/verify-ha.yml

Measured on the live pair (2026-12-16): probe visible on fw2 after
**3.753 s** on the first run and **3.5 s** on the rerun (limit 10 s, 2
attempts). The hasync task reports `changed=0` on the rerun; the probe
create/remove/rewrite tasks do change on every run by design. `--check`
only previews the hasync diff: the probe is skipped.

Keep secrets in the git-ignored `vault.yml` only, never in `inventory.ini`
or `inventory.example.ini`.
Never run a GUI save and an Ansible apply concurrently on synced objects;
snapshot (`ha-working`) first. The pfsensible modules do not trigger XMLRPC
sync by themselves: the `pfsense_rewrite_config` handler does.
