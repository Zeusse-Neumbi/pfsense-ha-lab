#!/usr/bin/env bash
# Install and persist host NAT (nftables table inet labnat) for the lab.
#
# Installs cloud-nat.nft and the pfsense-ha-lab-nat.service oneshot unit, then
# enables and (re)starts the unit so the table is loaded now and at every
# boot. Normally invoked by root-bootstrap.sh --apply; this script is not a
# passwordless-sudo entrypoint on its own.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
NFT_SRC="$SCRIPT_DIR/cloud-nat.nft"
UNIT_SRC="$SCRIPT_DIR/pfsense-ha-lab-nat.service"
NFT_DEST="/etc/pfsense-ha-lab/cloud-nat.nft"
UNIT_DEST="/etc/systemd/system/pfsense-ha-lab-nat.service"
SERVICE="pfsense-ha-lab-nat.service"

usage() {
  cat <<'EOF'
Usage: sudo cloud-nat.sh --apply

--apply: install /etc/pfsense-ha-lab/cloud-nat.nft and the
  pfsense-ha-lab-nat.service oneshot unit, then daemon-reload, enable and
  restart it so nftables table inet labnat is loaded now and after every
  boot. Requires root (EUID 0); normally invoked by root-bootstrap.sh.
--help:  show this help.

No other arguments are accepted.
EOF
}

main() {
  local cmd src enabled active

  if [[ "$EUID" -ne 0 ]]; then
    echo "error: --apply requires root (EUID 0); run via root-bootstrap.sh" >&2
    exit 1
  fi
  for cmd in install systemctl nft; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
      echo "error: required command not found: $cmd" >&2
      exit 1
    fi
  done
  for src in "$NFT_SRC" "$UNIT_SRC"; do
    if [[ ! -f "$src" ]]; then
      echo "error: missing source file: $src" >&2
      exit 1
    fi
  done

  install -d -m 0755 /etc/pfsense-ha-lab
  install -m 0644 "$NFT_SRC" "$NFT_DEST"
  install -m 0644 "$UNIT_SRC" "$UNIT_DEST"

  systemctl daemon-reload
  systemctl enable "$SERVICE"
  systemctl restart "$SERVICE"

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
