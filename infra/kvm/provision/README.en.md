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
| `stage-images.sh` | Copy the release/unattended ISOs from `infra/kvm/images/` into `/var/lib/libvirt/images/`, create the 12G `pfsense-ha-fw1/fw2.qcow2` disks if missing (never overwriting), fix `root:libvirt-qemu` ownership/modes. Check-only by default; `--apply` requires `LAB_CONFIRM=YES` and root **and fails if the unattended ISO is missing** (build it first — see flow below). Destination ISOs are never truncated in place: staging refuses an ISO attached to a running/non-shut-off domain, otherwise it copies to a temp file in the same directory and atomically renames. Consolidates `root-setup1/2/3.sh`. | `qemu-img` |
| `install_fw.py` | Unattended install driver: optionally destroy (with `--force`, any non-`shut off` state)/undefine/redefine a domain from `../domain-<node>.xml`, start it, attach to the serial console with pexpect, answer the `Console type` prompt (`xterm`), and capture the log while polling `virsh domblkinfo fwX vda` allocation until `--install-timeout`. Returns 0 **only** if the prompt was seen, allocation grew past `--allocation-threshold`, and reboot/progress/EOF console evidence was observed after the threshold (an unexpected capture error also fails). Exit 0 means that capture evidence completed — it does **not** prove the installed guest booted; the GUI export/`verify` step that follows is the required explicit fresh-boot check. Prompt timeout, EOF/no growth, or timeout without that evidence return non-zero. Every virsh call has a timeout and destroy/undefine exit codes are checked. `--reuse-domain` only starts/captures an already-defined domain. | `pexpect`, `virsh` on `qemu:///system` (via `sg libvirt` by default; `--without-sg` to run virsh directly), unattended ISO staged (see `../build-unattended-iso.sh`) |
| `make_base_config.py` | Generate per-node base configs from an exported FW1 `config.xml` (run `pfdownload.py` first): hostname `fw1`/`fw2`, domain `lab.local`, WAN `10.10.10.11`/`.12` /24 via gateway `10.10.10.1` (blockpriv/blockbogons/dhcphostname removed), LAN `10.10.20.252`/`.253` /24, OPT1=SYNC `172.16.20.1`/`.2` /30 enabled, DNS `1.1.1.1`/`8.8.8.8`, default gateway `WAN_GW`, SSH enabled. | — |
| `pfexport.py` | Diagnostic probe (the recovered exploration script): log in to a GUI and list the `diag_backup.php` form field names/status. Fails (non-zero) if the login POST errors or the backup page still shows the login form (`usernamefld`). Does not print CSRF tokens; HTML dumps only with `--save-html-dir`. | `requests` |
| `pfdownload.py` | Download `config.xml` from a node's GUI (`diag_backup.php` → “Download configuration as XML”) and save it outside the repo, mode `0600` from creation, printing its SHA-256. | `requests` |
| `pfrestore.py` | Restore a config on a node through the GUI multipart upload (`conffile`). HTTP < 400 alone is **not** success (pfSense error pages return 200): the response must contain explicit success and no error wording, or the full-restore reboot notice (“The firewall configuration has been changed.” / “The firewall is now rebooting.”), which counts as success with **no** verification download while the node reboots; or — when otherwise ambiguous (default `--verify-download`) — a re-downloaded config must canonically match the exact bytes this invocation uploaded (captured before the POST), excluding regenerated top-level `<rrddata>`/`<sshdata>` (stripped on restore / appended on download); that readback transfers the node's full live config, so it runs **only over TLS-verified HTTPS** (`--ca-file`, or a validated `REQUESTS_CA_BUNDLE`/`CURL_CA_BUNDLE` environment bundle, with an `https://` base URL; readback redirects are followed only when they stay on that HTTPS origin, cross-origin/downgraded redirects are refused), and an ambiguous response otherwise fails with no download. Ambiguous/timeout outcomes return non-zero (`--no-verify-download` disables the fallback and then ambiguous always fails); a refusal does not undo an upload the node may have applied — establish the node's current state before retrying or rebooting. The config argument must be **outside the repo** (enforced). Reboot the node afterwards (`virsh -c qemu:///system reboot fwX`) when the GUI asks. | `requests` |
| `pfssh.py` | Run one command on a node over SSH and exit with the remote status. Default command timeout 600 s (raised in-session for slow `pkg` runs); host keys are verified against `~/.ssh/known_hosts` unless `--auto-add-host-key` (lab TOFU) is passed. | `paramiko` |

## Typical flow (Dec 15, reconstructed)

Run every Python helper with **`/usr/bin/python3`** (its shebang):
on this host a bare `python3` may resolve to
`/opt/SageMath/bin/python3`, which lacks the apt-installed
`requests`/`paramiko`/`pexpect` that `/usr/bin/python3` sees
(`sudo apt install python3-requests python3-paramiko python3-pexpect`).

```bash
# 0. Build the unattended ISO BEFORE staging (stage-images.sh --apply
#    fails, non-zero, if it is missing), then stage media/disks as root
#    (check mode first). Shut fw1/fw2 off first if an ISO is attached.
infra/kvm/build-unattended-iso.sh          # writes infra/kvm/images/*unattended.iso
infra/kvm/provision/stage-images.sh
LAB_CONFIRM=YES sudo infra/kvm/provision/stage-images.sh --apply

# 1. Install both nodes from the unattended ISO (serial console).
#    Exit 0 means: prompt seen + allocation growth + reboot/progress/
#    EOF console evidence after the threshold. It does NOT prove the
#    guest booted — step 2's GUI export on a freshly booted guest is
#    the required fresh-boot check.
/usr/bin/python3 infra/kvm/provision/install_fw.py fw1 --force
/usr/bin/python3 infra/kvm/provision/install_fw.py fw2 --force

# 2. After first boot, export FW1's fresh config and derive base configs
export PFSENSE_PASSWORD='...'              # never commit this; see below
/usr/bin/python3 infra/kvm/provision/pfdownload.py https://10.10.20.252
/usr/bin/python3 infra/kvm/provision/make_base_config.py \
    ~/.local/share/pfsense-ha-lab/configs/10.10.20.252-config.xml

# 3. Restore each base config on its node, then reboot it.
#    Success requires explicit success/no-error wording, the
#    full-restore reboot notice (no download while rebooting), or a
#    matching verification download of the uploaded bytes (excluding
#    regenerated <rrddata>/<sshdata>; readback only over TLS-verified
#    HTTPS via --ca-file or a validated REQUESTS_CA_BUNDLE/
#    CURL_CA_BUNDLE bundle) — see the pfrestore.py row above.
/usr/bin/python3 infra/kvm/provision/pfrestore.py https://10.10.20.252 \
    ~/.local/share/pfsense-ha-lab/configs/fw1-base.xml
/usr/bin/python3 infra/kvm/provision/pfrestore.py https://10.10.20.253 \
    ~/.local/share/pfsense-ha-lab/configs/fw2-base.xml
sg libvirt -c "virsh -c qemu:///system reboot fw1"   # and fw2, if asked

# 4. First SSH contact: seed known_hosts (pfssh verifies by default,
#    RejectPolicy), or use the explicit TOFU flag once:
ssh-keyscan -H 10.10.20.252 >> ~/.ssh/known_hosts
ssh-keyscan -H 10.10.20.253 >> ~/.ssh/known_hosts
#    ...or, for that very first lab contact only:
/usr/bin/python3 infra/kvm/provision/pfssh.py --auto-add-host-key 10.10.20.252 "ping -c2 -W2 172.16.20.2"

# 5. Verify over SSH, e.g. SYNC reachability (172.16.20.1 <-> .2)
/usr/bin/python3 infra/kvm/provision/pfssh.py 10.10.20.252 "ping -c2 -W2 172.16.20.2"
```

First-connect note: `pfssh.py` (and `golden.py verify`) use
RejectPolicy by default, so a freshly installed node whose key is not
yet in `~/.ssh/known_hosts` fails loudly. Seed the key with
`ssh-keyscan` (above), log in once with OpenSSH, or pass the explicit
`--auto-add-host-key` flag for that first contact — never silently.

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
  repository. `pfrestore.py` likewise **refuses** a config argument
  inside the repo (and `--response-html` inside the repo). Secret
  files are created mode `0600` from the start (`os.open` +
  `fchmod` before writing, parents `0700`) — no permissive window.
  The files are plaintext locally protected by those modes (they are
  not encrypted). Only SHA-256 hashes of configs belong in run
  metadata.
- **TLS:** the pfSense GUIs use self-signed certificates. The scripts
  disable verification by default (with a loud warning) for the lab;
  pass `--ca-file <bundle>` to verify instead. `pfrestore.py` passes
  its selected bundle as per-request `verify` on every request
  (login, upload, and readback): an explicit `--ca-file` wins and
  may be a readable CA bundle file or a readable CA directory
  (Requests treats a directory `verify` as a CA directory/capath);
  when it is omitted, a validated
  `REQUESTS_CA_BUNDLE`/`CURL_CA_BUNDLE` environment bundle (existing
  readable file or directory, `REQUESTS_CA_BUNDLE` first) is used
  instead of being silently ignored — an invalid
  one is rejected before any privileged request — and only when
  neither the flag nor the environment provides a bundle does the
  historical unverified behaviour (loud warning) apply.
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
