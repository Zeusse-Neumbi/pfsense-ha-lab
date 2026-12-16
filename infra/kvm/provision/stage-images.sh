#!/usr/bin/env bash
# Stage install media and VM disks into /var/lib/libvirt/images/.
#
# Consolidated reconstruction of the Dec 14-15 root-setup1/2/3.sh helpers
# that lived in /tmp and were lost on reboot. Those one-off pkexec steps
# copied the release/unattended ISOs into the libvirt image directory,
# created the 12G fw1/fw2 qcow2 disks if missing, and fixed ownership
# (root:libvirt-qemu) and modes. The third step also *recreated* the fw1
# disk unconditionally; that destructive one-off wipe is deliberately
# NOT preserved here — disks are created only when missing.
#
# SAFE BY DEFAULT: without arguments this script only PRINTS what it
# would do (check mode). Apply requires LAB_CONFIRM=YES and root:
#   LAB_CONFIRM=YES sudo ./stage-images.sh --apply
#
# Inputs default to infra/kvm/images/ (the gitignored output directory
# of ../build-unattended-iso.sh). Override with --src-dir / --img-dir,
# and the disk size with --disk-size.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
SRC_DIR="$REPO_ROOT/infra/kvm/images"
IMG_DIR="/var/lib/libvirt/images"
DISK_SIZE="12G"
APPLY=0
tmp_iso=""
# Armed only after mktemp in apply mode; check mode removes nothing.
cleanup_tmp() { [[ -n "${tmp_iso:-}" ]] && rm -f -- "$tmp_iso"; }

usage() {
  echo "Usage: $0 [--apply] [--src-dir DIR] [--img-dir DIR] [--disk-size SIZE]"
  echo "Check-only by default; --apply requires LAB_CONFIRM=YES and root."
  echo "Options taking a value require it present and not starting with '--'."
}

require_value() {
  if [[ -z "${2:-}" || "${2:-}" == --* ]]; then
    echo "error: $1 requires a value argument" >&2; usage >&2; exit 2
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --apply) APPLY=1 ;;
    --src-dir) require_value "$1" "${2:-}"; SRC_DIR="$2"; shift ;;
    --src-dir=*) require_value --src-dir "${1#--src-dir=}"; SRC_DIR="${1#--src-dir=}" ;;
    --img-dir) require_value "$1" "${2:-}"; IMG_DIR="$2"; shift ;;
    --img-dir=*) require_value --img-dir "${1#--img-dir=}"; IMG_DIR="${1#--img-dir=}" ;;
    --disk-size) require_value "$1" "${2:-}"; DISK_SIZE="$2"; shift ;;
    --disk-size=*) require_value --disk-size "${1#--disk-size=}"; DISK_SIZE="${1#--disk-size=}" ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done
SRC_DIR="${SRC_DIR%/}"; IMG_DIR="${IMG_DIR%/}"  # normalized: no trailing slashes

run() {
  if [[ "$APPLY" == "1" ]]; then
    printf '+ %s\n' "$*"
    "$@"
  else
    printf '[check] %s\n' "$*"
  fi
}

if [[ "$APPLY" == "1" && "${LAB_CONFIRM:-}" != "YES" ]]; then
  echo "Refusing to apply without LAB_CONFIRM=YES" >&2
  exit 1
fi
if [[ "$APPLY" == "1" && "$(id -u)" != "0" ]]; then
  echo "Refusing to apply without root (use sudo)" >&2
  exit 1
fi
if [[ "$APPLY" == "1" ]]; then
  command -v qemu-img >/dev/null || { echo "missing tool: qemu-img" >&2; exit 1; }
  # Fail fast (install_fw.py needs it) before copying anything.
  [[ -f "$SRC_DIR/pfSense-CE-2.7.2-unattended.iso" ]] || { echo "error: unattended ISO not found (build it first with ../build-unattended-iso.sh): $SRC_DIR/pfSense-CE-2.7.2-unattended.iso" >&2; exit 1; }
fi

run mkdir -p "$IMG_DIR"

# ISOs: never truncate in place — apply copies to a same-dir mktemp file
# and atomically renames; check mode creates nothing and arms no trap.
for iso in pfSense-CE-2.7.2-RELEASE-amd64.iso pfSense-CE-2.7.2-unattended.iso; do
  dest_iso="$IMG_DIR/$iso"
  if [[ -f "$SRC_DIR/$iso" ]]; then
    if [[ "$APPLY" == "1" ]]; then
      tmp_iso="$(mktemp "$dest_iso.tmp.XXXXXX")"; trap cleanup_tmp EXIT; stage_tmp="$tmp_iso"
    else
      stage_tmp="$dest_iso.tmp.XXXXXX"
    fi
    run cp -f "$SRC_DIR/$iso" "$stage_tmp"
    run chown root:libvirt-qemu "$stage_tmp"
    run chmod 644 "$stage_tmp"
    run mv -f "$stage_tmp" "$dest_iso"
    tmp_iso=""
  else
    echo "warning: source ISO not found, skipping: $SRC_DIR/$iso" >&2
  fi
done

# VM disks: create only when missing; never overwrite an installed node.
for node in fw1 fw2; do
  disk="$IMG_DIR/pfsense-ha-${node}.qcow2"
  if [[ "$APPLY" == "1" && -e "$disk" ]]; then
    echo "exists, leaving untouched: $disk"
    continue
  fi
  if [[ "$APPLY" != "1" && -e "$disk" ]]; then
    printf '[check] exists, would leave untouched: %s\n' "$disk"
    continue
  fi
  run qemu-img create -f qcow2 "$disk" "$DISK_SIZE"
  run chown root:libvirt-qemu "$disk"
  run chmod 664 "$disk"
done

if [[ "$APPLY" == "1" ]]; then
  run ls -lh "$IMG_DIR"
  echo "Staged. Define/start the domains with install_fw.py."
else
  echo "Check mode only — nothing was changed. Re-run with --apply after review."
fi
