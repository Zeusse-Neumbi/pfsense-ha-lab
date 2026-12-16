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
| `ansible.cfg` | Default `inventory.ini`, local + user collection paths, lab host-key checking |
| `inventory.ini` | Tracked, **non-secret**: fw1/fw2 (`10.10.20.252/.253`), SSH as `admin`, interpreter, expected WAN/LAN/SYNC IPs and subnets |
| `playbooks/check-ha.yml` | Read-only: baseline config assertions + sudo prerequisite checks; every task reports `changed=0` |
| `pfsense-packages.yml` | Offline mirror base and pinned sudo packages (file names, versions, sha256) |

## Offline sudo side-load

`pkg.pfsense.org` has no A/AAAA DNS record (2026-12-16); only the SRV
record `_https._tcp.pkg.pfsense.org` resolves, to
`pkg00-atx.netgate.com` / `pkg01-atx.netgate.com`. The mirror still serves
packages, so both were downloaded from
`https://pkg00-atx.netgate.com/pfSense_v2_7_2_amd64-pfSense_v2_7_2/All/`
(exact files and sha256 in `pfsense-packages.yml`), checked with
`sha256sum`, copied to `/tmp` on each node and installed on both:

    env ASSUME_ALWAYS_YES=yes pkg add -f sudo-1.9.14p3.pkg
    env ASSUME_ALWAYS_YES=yes pkg add -f pfSense-pkg-sudo-0.3_8.pkg

## Run the read-only checks

    cd infra/ansible
    install -m 600 /dev/null vault.yml   # git-ignored
    vi vault.yml                        # ansible_password, ansible_become_password
    ansible-playbook -i inventory.ini -e @vault.yml playbooks/check-ha.yml

Expected: `PLAY RECAP` with `changed=0` and `failed=0` for fw1 and fw2.

Keep secrets in the git-ignored `vault.yml` only, never in `inventory.ini`.
Never run a GUI save and an Ansible apply concurrently on synced objects;
snapshot (`ha-working`) first. The pfsensible modules do not trigger XMLRPC
sync by themselves: the `pfsense_rewrite_config` handler does.
