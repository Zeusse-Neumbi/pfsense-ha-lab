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
cleanup_tmp() {
  if [[ -n "${tmp_iso:-}" ]]; then
    rm -f -- "$tmp_iso"
  fi
}
# NOTE: no trap is armed yet. Cleanup is armed only after a temp file
# has actually been created with mktemp in confirmed apply mode
# (below), so check mode / unconfirmed runs never assign a deletable
# pathname and can never remove a pre-existing file.

usage() {
  echo "Usage: $0 [--apply] [--src-dir DIR] [--img-dir DIR] [--disk-size SIZE]"
  echo "Check-only by default; --apply requires LAB_CONFIRM=YES and root."
  echo "Options taking a value require it present and not starting with '--'."
}

require_value() {
  # $1 = option name; value is $2 (may be unset under set -u, hence ${2:-}).
  if [[ -z "${2:-}" || "${2:-}" == --* ]]; then
    echo "error: $1 requires a value argument" >&2
    usage >&2
    exit 2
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
  # The unattended ISO is required for install_fw.py; build it BEFORE
  # staging (../build-unattended-iso.sh). Fail fast, before copying
  # anything, rather than warning and exiting 0 with an unusable stage.
  if [[ ! -f "$SRC_DIR/pfSense-CE-2.7.2-unattended.iso" ]]; then
    echo "error: unattended ISO not found (build it first with ../build-unattended-iso.sh): $SRC_DIR/pfSense-CE-2.7.2-unattended.iso" >&2
    exit 1
  fi
fi

# True if $1 (a destination ISO path) is attached to a domain that is
# not shut off (running/paused/crashed/...). Read-only virsh probes;
# when virsh/the system URI is unreachable this simply reports false.
iso_attached_to_running_domain() {
  local dest="$1" dom state hits
  command -v virsh >/dev/null 2>&1 || return 1
  for dom in fw1 fw2; do
    state="$(virsh -c qemu:///system domstate "$dom" 2>/dev/null || true)"
    [[ -n "$state" && "$state" != "shut off" ]] || continue
    hits="$(virsh -c qemu:///system domblklist "$dom" --details 2>/dev/null | awk -v d="$dest" '$NF == d { n++ } END { print n + 0 }')"
    [[ "$hits" != "0" ]] && return 0
  done
  return 1
}

run mkdir -p "$IMG_DIR"

# ISOs: copy the stock and unattended installers when present (the
# unattended one is built by ../build-unattended-iso.sh; --apply already
# failed above if it is missing). A missing stock ISO is skipped with a
# warning. Never truncate a destination ISO in place (`cp -f` would
# corrupt it under a running guest): refuse when it is attached to a
# non-shut-off domain, otherwise copy to a mktemp file in the same
# directory (apply mode only; check mode creates nothing and arms
# no cleanup trap) and atomically rename it over the destination.
for iso in pfSense-CE-2.7.2-RELEASE-amd64.iso pfSense-CE-2.7.2-unattended.iso; do
  dest_iso="$IMG_DIR/$iso"
  if [[ -f "$SRC_DIR/$iso" ]]; then
    if iso_attached_to_running_domain "$dest_iso"; then
      echo "error: refusing to stage $iso: $dest_iso is attached to a running (non-shut-off) fw1/fw2 domain; shut the domain(s) off first" >&2
      exit 1
    fi
    if [[ "$APPLY" == "1" ]]; then
      # Confirmed apply only: create the staging file with mktemp
      # (unique, never a pre-existing predictable path) and arm
      # cleanup only after creation. Check mode assigns no
      # deletable pathname (tmp_iso stays empty, no trap armed).
      tmp_iso="$(mktemp "$dest_iso.tmp.XXXXXX")"
      trap cleanup_tmp EXIT
      stage_tmp="$tmp_iso"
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
