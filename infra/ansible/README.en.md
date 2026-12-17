# infra/ansible — pfSense reconciliation (Phase 8)

[Français](README.fr.md)

Goal: keep the GUI-built HA configuration reproducible as code with the
community **`pfsensible.core`** collection. The GUI stays canonical for
learning and screenshots; the playbook is read-only and must report
**zero change** against it.

Verified 2026-12-16/17 against the live pair (pfSense CE 2.7.2, then upgraded
to CE 2.9.2): ansible-core 2.22.1, pfsensible.core 0.8.0, sudo 1.9.17p2,
pfSense-pkg-sudo 0.3_4.

| File | Purpose |
|---|---|
| `requirements.yml` | Declares `pfsensible.core`, pinned to the verified `0.8.0` (`ansible-galaxy collection install -r requirements.yml`) |
| `ansible.cfg` | Default `inventory.ini`, local + user collection paths, strict host-key checking (`known_hosts` must be pre-seeded) |
| `inventory.example.ini` | Example, **non-secret**: copy to git-ignored `inventory.ini`; fw1/fw2 (`10.10.20.252/.253`), SSH as `admin`, interpreter, expected WAN/LAN/SYNC IPs and subnets |
| `playbooks/check-ha.yml` | Read-only: baseline config assertions + sudo prerequisite checks; every task reports `changed=0` |
| `playbooks/ha-sync.yml` | Applies the HA baseline (PR1): pfsync over SYNC (`opt1`) with a per-node host ID and peer, plus the three SYNC pass rules (pfsync, XMLRPC 443, ICMP echo); idempotent, no XMLRPC target or CARP yet |
| `playbooks/ha-xmlrpc.yml` | Configures the XMLRPC configuration sync on the primary only (PR2: target `172.16.20.2`, `admin`, aliases) and measures an alias propagation probe (create, sync, latency assertion, always cleanup); the hasync task is idempotent |
| `playbooks/ha-carp.yml` | Applies the CARP VIPs (PR3): LAN `10.10.20.254/24` vhid 1 and WAN `10.10.10.254/24` vhid 2 on fw1 with advskew 1, enables rule and VIP synchronization, triggers the XMLRPC sync only when needed and asserts fw2 received both VIPs with advskew 101 (BACKUP) while fw1 is MASTER |
| `playbooks/tasks/verify-carp.yml` | Read-only CARP runtime assertions shared by `ha-carp.yml` and `verify-ha.yml`: role (fw1 MASTER, fw2 BACKUP), advskew (1/101), vhid/address per interface, no INIT, and `carp.allow`/`demotion`/`preempt` |
| `playbooks/verify-ha.yml` | Read-only: checks the hasync/pfsync baseline, the XMLRPC sync direction (target/credentials on fw1, passive fw2), the rule/VIP sync flags, the loaded SYNC rules, `pfsync0` interface/peer, peer reachability, the CARP VIP configuration and the CARP runtime state |
| `playbooks/services-ready.yml` | Applies #16 services on CE 2.9.2: Kea DHCP backend both nodes, Kea DHCPv4 HA (`pfsense_dhcp_ha`, primary fw1 / standby fw2, TCP 8765 + `HA Kea DHCP SYNC` rule on SYNC), LAN pool 10.10.20.150–199 gateway/DNS 10.10.20.254, hybrid outbound NAT to WAN CARP VIP 10.10.10.254, Unbound on LAN VIP + lo0 with `web.lab.local` → 10.10.20.10, sync flags and guarded XMLRPC rewrite |
| `playbooks/tasks/verify-services.yml` | Read-only service config/runtime assertions shared by `services-ready.yml` and `verify-services.yml`: Kea backend/HA roles, pool, NAT rule, resolver VIP/host override, Kea active + 8765 listener, NAT state, drill answer |
| `playbooks/verify-services.yml` | Standalone read-only #16 services verification |
| `playbooks/wan-vip-icmp.yml` | Applies the narrowly scoped WAN pass rule `Connectivity cloud-tester to WAN VIP` (ICMP echo-request `10.10.10.100` → `10.10.10.254`) on fw1, syncs it to fw2 by XMLRPC only when needed, then asserts from `pfctl -sr` on both nodes that the exact labelled rule is loaded |
| `playbooks/harness-ssh-key.yml` | Installs the harness public key (`harness_ssh_pubkey`) in the admin `authorizedkeys` on both firewalls for non-interactive `ssh -o BatchMode=yes`; replaces only that field, idempotent |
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

## Apply and verify the CARP VIPs (PR3)

`ha-carp.yml` creates the two CARP VIPs on the primary: LAN
`10.10.20.254/24` (vhid 1) and WAN `10.10.10.254/24` (vhid 2), with
`advbase 1` and `advskew 1`, using
`vault_carp_password | default(ansible_password)`. It also turns on the
firewall rule and virtual IP synchronization, then triggers the XMLRPC sync
only when the primary changed or fw2 is missing a VIP (a rerun is
`changed=0`). It polls fw2's configuration and asserts both VIPs arrived
with **advskew 101** (`rc.filter_synchronize` adds 100 on the secondary),
then asserts the live state on both nodes:

    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/ha-carp.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/ha-carp.yml  # changed=0
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/verify-ha.yml

Verified on the live pair (2026-12-16): fw1 is MASTER on both VIPs
(vhid 1 on LAN `vtnet1`, vhid 2 on WAN `vtnet0`, advskew 1) and fw2 is
BACKUP on both with advskew 101; no INIT and no double master,
`carp.allow=1`, `carp.demotion=0`, `carp.preempt=1` on both. Never run the
VIP module on fw2 with advskew 1: it stores 101 after the sync, and
lowering it to 1 would make both nodes MASTER. fw2 is only read and
asserted.

## Apply and verify the Kea HA/DNS/NAT services (#16)

Both nodes must be on **pfSense CE 2.9.2** (upgraded in place 2026-12-17;
`ha-working` remains the 2.7.2 rollback checkpoint). `pfsensible.core 0.8.0`
is supported on 2.9.2; rule labels use `tags=user_rule` + `descr=` there
(`verify-ha.yml`/`wan-vip-icmp.yml` accept both 2.7.x and 2.9.2 forms, #124).

`services-ready.yml` switches both nodes to the Kea DHCP backend and
restarts DHCP, configures Kea DHCPv4 HA (fw1 primary 172.16.20.1, fw2
standby 172.16.20.2, TCP 8765 over SYNC), the LAN pool 10.10.20.150–199 with
gateway/DNS 10.10.20.254, hybrid outbound NAT to the WAN CARP VIP
10.10.10.254, and Unbound on 10.10.20.254/lo0 with `web.lab.local` →
10.10.20.10. It syncs to fw2, waits for a triggered XMLRPC sync to settle
before setting fw2's node-local Kea backend (avoids the sync overwriting it),
then verifies both nodes. `verify-services.yml` re-runs the read-only checks:

    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass --check --diff playbooks/services-ready.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/services-ready.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/verify-services.yml

Live verified 2026-12-17 on CE 2.9.2: final rerun `fw1 ok=21 changed=0`,
`fw2 ok=9 changed=0`; `verify-services.yml` PASS both changed=0; Kea DHCPv4
active on both with established TCP 8765 HA session between 172.16.20.1/.2;
DHCP lease 10.10.20.150/.151 via LAN VIP; `web.lab.local` resolves to
10.10.20.10 via LAN VIP and `lab-dns`; client HTTPS state NATed to
10.10.10.254; snapshot `services-ready` created (config backup
`20261217T084126Z`). Pair was restarted from the snapshot state and
re-verified (see build log).

## Apply and verify the WAN VIP ICMP rule (#17)

`wan-vip-icmp.yml` ensures one WAN pass rule on fw1, scoped to the cloud
tester: ICMP echo-request from `10.10.10.100` to the WAN CARP VIP
`10.10.10.254`. It does not open WAN in general. fw2 receives the rule through
the XMLRPC configuration sync; `pfsense_rewrite_config` runs only when the
rule changed or fw2 lacks it, so a rerun reports `changed=0`. The playbook
polls fw2's configuration for the synced rule and then asserts on both nodes,
from `pfctl -sr`, that the loaded rule is the expected
pass rule labelled `USER_RULE: Connectivity cloud-tester to WAN VIP` on 2.7.x or `tags=user_rule`/`descr=Connectivity cloud-tester to WAN VIP` on 2.9.2.

    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass --check --diff playbooks/wan-vip-icmp.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/wan-vip-icmp.yml
    ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass playbooks/wan-vip-icmp.yml  # changed=0

Verified on the live pair (2026-12-17): first apply changed the rule and
triggered the sync on fw1 (`fw1 ok=8 changed=2`, `fw2 ok=2 changed=0`), the
rule loaded on both nodes, and the rerun reported `changed=0` on both
(`fw1 ok=7`, `fw2 ok=2`). Operational caveat: after the first apply, fw1
wedged (vCPU ~100%, SSH banner hung) and was recovered with
`virsh reset fw1`; the rule persisted on both nodes, CARP reconverged
(fw1 MASTER / fw2 BACKUP) and the idempotence rerun succeeded. Avoid
concurrent GUI/Ansible writes on synced objects; reset recovery is documented
in `docs/en/runbooks/snapshot-restore.md`.

## Non-interactive SSH key for the harness (#18)

`harness-ssh-key.yml` installs the harness public key in the `admin` user's
`authorizedkeys` on both firewalls, so `ssh -o BatchMode=yes admin@...` works
without a password prompt. It writes the base64-encoded field via a guarded
`pfsense_phpshell` update plus `local_user_set()`, supporting every OpenSSH
key type (ed25519, RSA, ECDSA, sk-*); the key body is validated with
`ssh-keygen -l` before either firewall is changed. Only `authorizedkeys` is
managed; the admin password and other user fields are untouched.

Use the existing `~/.ssh/id_ed25519.pub`, or generate a dedicated key (the
private key stays outside the repository and is never committed):

    ssh-keygen -t ed25519 -f ~/.ssh/harness_ed25519 -C "harness@lab"

Select the matching public key once; if you generated the dedicated key,
make that identity the default for the lab SSH targets (or load it with
`ssh-add ~/.ssh/harness_ed25519`) so verification, Ansible and
`harness/inject_fault.sh` all use it without `-i`:

    export SSH_PUBKEY="$HOME/.ssh/id_ed25519.pub"   # or ~/.ssh/harness_ed25519.pub
    # dedicated key only:
    cat >> ~/.ssh/config <<'EOF'
    Host 10.10.20.252 10.10.20.253
      IdentityFile ~/.ssh/harness_ed25519
      IdentitiesOnly yes
    EOF

Apply, then rerun the same command to check idempotence (`changed=0`):

    HARNESS_SSH_PUBKEY="$(cat "$SSH_PUBKEY")" \
      ansible-playbook -i inventory.ini -e @vault.yml --ask-vault-pass \
      playbooks/harness-ssh-key.yml

Verify from the host, without a password:

    ssh -o BatchMode=yes -o ConnectTimeout=5 admin@10.10.20.252 hostname
    ssh -o BatchMode=yes -o ConnectTimeout=5 admin@10.10.20.253 hostname

`harness/inject_fault.sh planned-fw1` uses this BatchMode SSH path;
`LAB_SSH_USER` / `LAB_FW1` override its user and target. Verified live on
2026-12-17 (pfSense CE 2.9.2, both nodes, default Ed25519 key): apply
`changed=1` per node, rerun `changed=0`; `ssh -o BatchMode=yes ... hostname`
returned `fw1.lab.local` / `fw2.lab.local` (uid 0) with no password prompt.
Also verified live: a temporary ECDSA key was installed (changed=1 per node),
BatchMode SSH succeeded with it, then the Ed25519 key was restored.

Keep secrets in the git-ignored `vault.yml` only, never in `inventory.ini`
or `inventory.example.ini`.
Never run a GUI save and an Ansible apply concurrently on synced objects;
snapshot (`services-ready`) first. The pfsensible modules do not trigger XMLRPC
sync by themselves: a `pfsense_rewrite_config` task does.
