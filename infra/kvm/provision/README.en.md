# infra/kvm/provision — pfSense provisioning helpers

[Français](README.fr.md)

Python helpers (plus one staging shell script) that were used to install
FW1/FW2 and to move base configurations onto them. They are **operator
tools, not part of `make check`**: they talk to libvirt
(`virsh -c qemu:///system`) and to the pfSense GUIs/SSH on the LAN
(`10.10.20.252` / `10.10.20.253`), so they only do something useful on
the lab host with the bridges and VMs up. Every script has `--help`
with its full option list; the examples below are the short form.

## Provenance

These scripts were reconstructed in Dec 2026 from the Dec 14–15 session
logs after the originals — written under `/tmp/opencode/` — were lost
in the 2026-12-15 host reboot (see `docs/en/03-build-log.md`). The
recovered behaviour is preserved (serial-console install driving,
GUI login/CSRF flow, base-config derivation, single-command SSH);
what changed in the cleanup is only safety and hygiene: argparse
interfaces, timeouts and exit codes, self-signed-TLS handling, no
hardcoded credentials, and config/backup outputs that default
*outside* the repository.

Recovered files that were throwaway diagnostics or predecessors
(`diag*.py`, `drive*.py`, `cap_serial.py`, `drive_serial.py`,
`sendkeys.py`, `root-diag.sh`) were deliberately **not** reconstructed.
The one-off `root-setup1/2/3.sh` image-staging steps were consolidated
into `stage-images.sh` below; its `--apply` mode never recreates an
existing disk (the original setup3 wiped fw1's disk unconditionally).

## Scripts

| Script | Purpose | Needs |
|---|---|---|
| `stage-images.sh` | Copy the release/unattended ISOs from `infra/kvm/images/` into `/var/lib/libvirt/images/`, create the 12G `pfsense-ha-fw1/fw2.qcow2` disks if missing (never overwriting), fix `root:libvirt-qemu` ownership/modes. Check-only by default; `--apply` requires `LAB_CONFIRM=YES` and root. Consolidates `root-setup1/2/3.sh`. | `qemu-img` |
| `install_fw.py` | Unattended install driver: optionally destroy (with `--force`)/undefine/redefine a domain from `../domain-<node>.xml`, start it, attach to the serial console with pexpect, answer the `Console type` prompt (`xterm`), and capture the log while polling `virsh domblkinfo fwX vda` allocation until `--install-timeout`. `--reuse-domain` only starts/captures an already-defined domain. | `pexpect`, `virsh` on `qemu:///system` (via `sg libvirt` by default; `--without-sg` to run virsh directly), unattended ISO staged (see `../build-unattended-iso.sh`) |
| `make_base_config.py` | Generate per-node base configs from an exported FW1 `config.xml` (run `pfdownload.py` first): hostname `fw1`/`fw2`, domain `lab.local`, WAN `10.10.10.11`/`.12` /24 via gateway `10.10.10.1` (blockpriv/blockbogons/dhcphostname removed), LAN `10.10.20.252`/`.253` /24, OPT1=SYNC `172.16.20.1`/`.2` /30 enabled, DNS `1.1.1.1`/`8.8.8.8`, default gateway `WAN_GW`, SSH enabled. | — |
| `pfexport.py` | Diagnostic probe (the recovered exploration script): log in to a GUI and list the `diag_backup.php` form field names/status. Use it to debug the field names `pfdownload.py`/`pfrestore.py` depend on. Does not print CSRF tokens; HTML dumps only with `--save-html-dir`. | `requests` |
| `pfdownload.py` | Download `config.xml` from a node's GUI (`diag_backup.php` → “Download configuration as XML”) and save it outside the repo, mode `0600`, printing its SHA-256. | `requests` |
| `pfrestore.py` | Restore a config on a node through the GUI multipart upload (`conffile`, exact uploaded bytes captured first). HTTP < 400 alone is not success: explicit success with no error wording (e.g. “could not be restored” is an error), or the full-restore reboot notice, counts as success; an ambiguous response needs a verification download canonically matching the uploaded bytes (excluding regenerated `<rrddata>`/`<sshdata>`), which runs only over TLS-verified HTTPS and follows only same-origin HTTPS redirects (upload too; cross-origin/downgraded redirects refused). TLS: explicit `--ca-file` (file or directory) wins over a validated `REQUESTS_CA_BUNDLE`/`CURL_CA_BUNDLE` env bundle (file or directory; invalid env rejected), passed per-request as `verify`. `--response-html` is written mode `0600`. Reboot the node afterwards (`virsh -c qemu:///system reboot fwX`) when the GUI asks. | `requests` |
| `pfssh.py` | Run one command on a node over SSH and exit with the remote status. Default command timeout 600 s (raised in-session for slow `pkg` runs); host keys are verified against `~/.ssh/known_hosts` unless `--auto-add-host-key` (lab TOFU) is passed. | `paramiko` |

Hardening note: run the Python helpers with `/usr/bin/python3` (their shebang; a bare `python3` may lack the apt `requests`/`paramiko`/`pexpect`). `pfssh.py` drains stdout/stderr concurrently, closes the channel on Ctrl-C, and creates a missing `known_hosts` only under `--auto-add-host-key` (TOFU); `install_fw.py` exits 0 only on prompt + allocation growth + post-threshold reboot/progress/EOF evidence (not proof the guest booted — still verify the fresh boot); `stage-images.sh` check mode creates nothing, and `--apply` (requiring the unattended ISO) stages ISOs via a trap-cleaned same-directory temp file atomically renamed into place; `pfdownload.py`/`pfexport.py` pass CA verification per request (`--ca-file` wins over a validated `REQUESTS_CA_BUNDLE`/`CURL_CA_BUNDLE` bundle) and write secrets mode `0600` through `_pfcommon.write_private` (also used by `make_base_config.py`).

## Typical flow (Dec 15, reconstructed)

```bash
# 0. Host side (root): stage media/disks — check mode first
infra/kvm/provision/stage-images.sh
LAB_CONFIRM=YES sudo infra/kvm/provision/stage-images.sh --apply
infra/kvm/build-unattended-iso.sh          # if the unattended ISO is stale

# 1. Install both nodes from the unattended ISO (serial console)
python3 infra/kvm/provision/install_fw.py fw1 --force
python3 infra/kvm/provision/install_fw.py fw2 --force

# 2. After first boot, export FW1's fresh config and derive base configs
export PFSENSE_PASSWORD='...'              # never commit this; see below
python3 infra/kvm/provision/pfdownload.py https://10.10.20.252
python3 infra/kvm/provision/make_base_config.py \
    ~/.local/share/pfsense-ha-lab/configs/10.10.20.252-config.xml

# 3. Restore each base config on its node, then reboot it
python3 infra/kvm/provision/pfrestore.py https://10.10.20.252 \
    ~/.local/share/pfsense-ha-lab/configs/fw1-base.xml
python3 infra/kvm/provision/pfrestore.py https://10.10.20.253 \
    ~/.local/share/pfsense-ha-lab/configs/fw2-base.xml
sg libvirt -c "virsh -c qemu:///system reboot fw1"   # and fw2, if asked

# 4. Verify over SSH, e.g. SYNC reachability (172.16.20.1 <-> .2)
python3 infra/kvm/provision/pfssh.py 10.10.20.252 "ping -c2 -W2 172.16.20.2"
```

## Secrets policy (do not weaken)

- **No passwords in this repo.** The GUI/SSH scripts read the user
  from `PFSENSE_USER` (default `admin`) and the password from
  `PFSENSE_PASSWORD`; when the variable is unset and stdin is a TTY
  they prompt with `getpass`, and when non-interactive without the
  variable they exit with an error. `install_fw.py` and
  `make_base_config.py` need no password. There is intentionally no
  `--password` flag to copy-paste into shell history.
- **`config.xml` is never committed.** `pfdownload.py` and
  `make_base_config.py` write under
  `~/.local/share/pfsense-ha-lab/configs/` by default (honouring
  `XDG_DATA_HOME`), mode `0600`, and refuse output paths inside the
  repository. `pfrestore.py` likewise expects its input kept outside
  the repo. Only SHA-256 hashes of configs belong in run metadata.
- **TLS:** the pfSense GUIs use self-signed certificates. The scripts
  disable verification by default (with a loud warning) for the lab;
  pass `--ca-file <bundle>` to verify instead.
- **SSH host keys:** `pfssh.py` verifies keys by default; the
  `--auto-add-host-key` TOFU shortcut is for first contact with a
  freshly installed lab node only.

## Known limitations (still open)

- **NAT/Internet path unresolved (#13):** host masquerade/FORWARD
  behaviour for the cloud segment stopped replies, so a node still
  cannot necessarily reach DNS/package mirrors via its WAN gateway
  (`10.10.10.1`). Anything depending on that — including the first
  `pfdownload.py` against a node whose LAN side is up but WAN is not —
  needs #9–#12 host recovery first.
- **sudo package prerequisite (#14):** `pkg install -y
  pfSense-pkg-sudo` was attempted on FW1 through `pfssh.py` and failed
  for lack of DNS/Internet (SRV error) — it depends on #13. Until
  then, run remote commands as the `admin` user over SSH as these
  scripts do, without sudo.
- The serial install driver assumes the current domain templates:
  q35, virtio disk `vda` pinned to bus-0 slot 7, virtio NICs on slots
  4/5/6 (WAN/LAN/SYNC), unattended ISO on the SATA CD-ROM. Changing
  the templates means changing `--disk-device` and the XML together.
