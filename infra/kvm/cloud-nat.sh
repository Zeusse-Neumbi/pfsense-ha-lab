#!/usr/bin/env bash
# Install and persist host NAT for the lab: nftables table inet labnat plus
# two idempotent iptables FORWARD ACCEPT rules for cloud-shim traffic, and the
# NetworkManager dispatcher that reloads the NAT when the uplink changes. The
# loader it installs also re-asserts the bridge-netfilter calls disabled
# (#108), so NAT is not bound to the bridged pass of VM frames.
#
# Installs cloud-nat.nft, cloud-nat-load.sh, the
# 90-pfsense-ha-lab-nat dispatcher and the pfsense-ha-lab-nat.service oneshot
# unit, then enables and reloads-or-starts the unit so the rules are active
# now and at every boot. Apply is idempotent: files are only installed when
# they differ from the installed copies, and an unchanged, already active
# service is not reloaded, so live nft rule counters are preserved for
# diagnosis. Normally invoked by root-bootstrap.sh (preferred); this script is
# not a passwordless-sudo entrypoint on its own.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
NFT_SRC="$SCRIPT_DIR/cloud-nat.nft"
LOADER_SRC="$SCRIPT_DIR/cloud-nat-load.sh"
UNIT_SRC="$SCRIPT_DIR/pfsense-ha-lab-nat.service"
DISPATCHER_SRC="$SCRIPT_DIR/90-pfsense-ha-lab-nat"
NFT_DEST="/etc/pfsense-ha-lab/cloud-nat.nft"
LOADER_DEST="/etc/pfsense-ha-lab/cloud-nat-load.sh"
UNIT_DEST="/etc/systemd/system/pfsense-ha-lab-nat.service"
DISPATCHER_DEST="/etc/NetworkManager/dispatcher.d/90-pfsense-ha-lab-nat"
SERVICE="pfsense-ha-lab-nat.service"

usage() {
  cat <<'EOF'
Usage (root context; sudo resets the environment):
  sudo bash -c 'LAB_CONFIRM=YES /path/to/cloud-nat.sh --apply'
  # or: sudo -i; LAB_CONFIRM=YES /path/to/cloud-nat.sh --apply

--apply: validate cloud-nat.nft, install it with cloud-nat-load.sh, the
  90-pfsense-ha-lab-nat NetworkManager dispatcher and the
  pfsense-ha-lab-nat.service oneshot unit under /etc (only files that
  changed), then daemon-reload if the unit changed, enable the unit and
  reload-or-restart it only when something changed or it is not active, so
  table inet labnat, the nat POSTROUTING/FORWARD rules and the uplink-change
  reload are active now and after every boot. Re-running with unchanged
  files keeps the live nft counters for diagnosis instead of resetting them;
  force a reload after editing the sources with:
  systemctl reload pfsense-ha-lab-nat.service. Requires root (EUID 0) and
  LAB_CONFIRM=YES. Preferred entrypoint: root-bootstrap.sh.
--help:  show this help.

No other arguments are accepted.
EOF
}

main() {
  local cmd src enabled active changed unit_changed

  if [[ "$EUID" -ne 0 ]]; then
    echo "error: --apply requires root (EUID 0); run via root-bootstrap.sh" >&2
    exit 1
  fi
  if [[ "${LAB_CONFIRM:-}" != "YES" ]]; then
    echo "error: refusing to change host NAT without LAB_CONFIRM=YES" >&2
    printf "  root context: sudo -i; LAB_CONFIRM=YES %q --apply\n" "$0" >&2
    echo "  (plain 'sudo LAB_CONFIRM=YES ...' does not work: sudo resets the environment)" >&2
    exit 1
  fi
  for cmd in install systemctl nft bash sh cmp; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
      echo "error: required command not found: $cmd" >&2
      exit 1
    fi
  done
  # Serialize with root-bootstrap.sh / host-bridges.sh / a concurrent apply.
  # Re-entry safe: root-bootstrap.sh exports PFSENSE_HA_LAB_LOCK_HELD=1
  # after acquiring the lock itself.
  if [[ "${PFSENSE_HA_LAB_LOCK_HELD:-}" != "1" ]]; then
    if ! command -v flock >/dev/null 2>&1; then
      echo "error: flock not found (package util-linux); refusing to run unlocked" >&2
      exit 1
    fi
    exec 9>"/run/lock/pfsense-ha-lab.lock"
    if ! flock -n 9; then
      echo "error: another pfsense-ha-lab run holds /run/lock/pfsense-ha-lab.lock" >&2
      exit 1
    fi
    export PFSENSE_HA_LAB_LOCK_HELD=1
  fi

  for src in "$NFT_SRC" "$LOADER_SRC" "$UNIT_SRC" "$DISPATCHER_SRC"; do
    if [[ ! -f "$src" ]]; then
      echo "error: missing source file: $src" >&2
      exit 1
    fi
  done

  # Validate before overwriting installed copies or reloading the unit (root
  # can run the nft check against the live netlink state).
  if ! nft -c -f "$NFT_SRC"; then
    echo "error: $NFT_SRC failed 'nft -c -f'; not installing or reloading" >&2
    exit 1
  fi
  if ! bash -n "$LOADER_SRC"; then
    echo "error: $LOADER_SRC failed 'bash -n'; not installing" >&2
    exit 1
  fi
  if ! sh -n "$DISPATCHER_SRC"; then
    echo "error: $DISPATCHER_SRC failed 'sh -n'; not installing" >&2
    exit 1
  fi

  # Install only changed or missing files (cmp fails when the destination is
  # absent), tracking whether anything needs to be (re)loaded.
  changed=0
  unit_changed=0
  install -d -m 0755 /etc/pfsense-ha-lab
  if ! cmp -s "$NFT_SRC" "$NFT_DEST"; then
    install -m 0644 "$NFT_SRC" "$NFT_DEST"
    changed=1
  fi
  if ! cmp -s "$LOADER_SRC" "$LOADER_DEST"; then
    install -m 0755 "$LOADER_SRC" "$LOADER_DEST"
    changed=1
  fi
  if ! cmp -s "$UNIT_SRC" "$UNIT_DEST"; then
    install -m 0644 "$UNIT_SRC" "$UNIT_DEST"
    unit_changed=1
    changed=1
  fi
  install -d -m 0755 /etc/NetworkManager/dispatcher.d
  if ! cmp -s "$DISPATCHER_SRC" "$DISPATCHER_DEST"; then
    install -m 0755 "$DISPATCHER_SRC" "$DISPATCHER_DEST"
    changed=1
  fi

  if [[ "$unit_changed" -eq 1 ]]; then
    systemctl daemon-reload
  fi
  systemctl enable "$SERVICE"
  # reload-or-restart: once active this runs ExecReload (transactional nft
  # load, old table kept on failure) instead of stop+start, which would run
  # ExecStop (cleanup) before the new rules are loaded. Skip it when the
  # installed files are unchanged and the service is already active, so the
  # nft rule counters survive for the root-bootstrap diagnostic snapshot.
  if [[ "$changed" -eq 1 ]] || ! systemctl is-active --quiet "$SERVICE"; then
    systemctl reload-or-restart "$SERVICE"
  else
    echo "==> $SERVICE already active with installed files; skipping reload (counters preserved)"
  fi

  echo "==> nft list table inet labnat"
  nft list table inet labnat

  enabled="$(systemctl is-enabled "$SERVICE" 2>/dev/null || true)"
  active="$(systemctl is-active "$SERVICE" 2>/dev/null || true)"
  echo "==> $SERVICE: enabled=${enabled:-unknown} active=${active:-unknown}"
}

if [[ $# -gt 1 ]]; then
  echo "error: too many arguments" >&2
  usage >&2
  exit 2
fi
case "${1:-}" in
  --apply)
    main
    ;;
  --help | -h)
    usage
    ;;
  "")
    echo "error: missing argument (expected --apply or --help)" >&2
    usage >&2
    exit 2
    ;;
  *)
    printf 'error: unknown argument: %s\n' "$1" >&2
    usage >&2
    exit 2
    ;;
esac
