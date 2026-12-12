# infra/ansible — pfSense reconciliation (Phase 8)

[Français](README.fr.md)

Purpose: prove that the GUI-built HA configuration (Phases 5–8) is
reproducible as code, using the community **`pfsensible.core`** collection.
The GUI remains canonical for learning and screenshots; Ansible runs in
check mode and must report **zero diff** against the GUI state.

| File | Purpose |
|---|---|
| `requirements.yml` | Declares `pfsensible.core` — **not installed by the scaffold** (`ansible-galaxy collection install -r requirements.yml` in Phase 8) |
| `ansible.cfg` | Local collections path, host-key checking for lab IPs |
| `inventory.example.ini` | fw1/fw2 via `lan-shim` reachability (`10.10.20.252/.253`), SSH as `admin` |
| `playbooks/check-ha.yml` | Skeleton: read-only assertions first (CARP status inputs, sync settings), write tasks added in Phase 8 |

Known caveats (collection README): modules need root on pfSense
(`pfSense-pkg-sudo`), and they do **not** trigger XMLRPC sync by themselves —
the `pfsense_rewrite_config` handler does. Never run GUI saves and Ansible
applies concurrently on synced objects; snapshot first (`ha-working`).
Secrets go in an Ansible Vault file (`vault.yml`, git-ignored), never in the
inventory example.
