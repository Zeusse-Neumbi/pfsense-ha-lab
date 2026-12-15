#!/usr/bin/env bash
# Build an unattended pfSense CE 2.7.2 installer ISO (for KVM lab installs).
#
# Method (documented in docs/*/03-build-log.md):
#   1. Extract /etc/rc.local, /usr/libexec/bsdinstall/auto and
#      /boot/loader.conf from the ISO.
#   2. Patch rc.local: skip copyright dialog, force IMODE=Install, reboot on
#      completion. Patch auto: PARTMODE="Auto (UFS)", nonInteractive=YES,
#      use `bsdinstall scriptedpart "$PARTITIONS"` instead of autopart.
#      Patch loader.conf: serial console (boot_serial="YES",
#      console="comconsole,vidconsole") plus virtio/e1000 module loads
#      (virtio_load, virtio_pci_load, virtio_blk_load, if_vtnet_load,
#      if_em_load) — pfSense's trimmed kernel does not auto-load them in
#      the installer (no vtbd/vtnet/em devices without these).
#   3. Replace scriptedpart with the FreeBSD 14.1 build from the 14.1
#      boot-only ISO on the archive mirror (below): a FreeBSD 14.4 build
#      fails on pfSense 2.7.2's FreeBSD 14.1 base ("Partitioning error");
#      the 14.1 build also carries the FreeBSD bug 273723 empty-fstab fix.
#   4. Graft the four files back with growisofs.
#
# Usage:
#   ./build-unattended-iso.sh [source.iso] [output.iso]
# Defaults: images/pfSense-CE-2.7.2-RELEASE-amd64.iso ->
#           images/pfSense-CE-2.7.2-unattended.iso
# Requires: xorriso, growisofs, curl, xz. Downloads the FreeBSD 14.1
# boot-only ISO (99 MB .xz) into the workdir unless FREEBSD_ISO is set.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SRC="${1:-$ROOT/infra/kvm/images/pfSense-CE-2.7.2-RELEASE-amd64.iso}"
OUT="${2:-$ROOT/infra/kvm/images/pfSense-CE-2.7.2-unattended.iso}"
# NOTE: FreeBSD 14.1 boot-only media has been pruned from the main mirrors.
# The archive mirror below carries the exact 14.1 ISO; its scriptedpart is
# built for FreeBSD 14.1, matching pfSense 2.7.2's base (a 14.4-built binary
# fails to run there). Fallback: extract scriptedpart from any FreeBSD 14.1
# boot-only ISO and pass FREEBSD_ISO=<path>.
FREEBSD_XZ_URL="http://ftpmirror.your.org/pub/FreeBSD-Archive/old-releases/amd64/amd64/ISO-IMAGES/14.1/FreeBSD-14.1-RELEASE-amd64-bootonly.iso.xz"

for t in xorriso growisofs curl xz; do
  command -v "$t" >/dev/null || { echo "missing tool: $t" >&2; exit 1; }
done
[[ -f "$SRC" ]] || { echo "source ISO not found: $SRC" >&2; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
cd "$WORK"

xorriso -osirrox on -indev "$SRC" \
  -extract /etc/rc.local rc.local \
  -extract /usr/libexec/bsdinstall/auto auto \
  -extract /boot/loader.conf loader.conf >/dev/null 2>&1

# Serial + VGA multicons: installer output readable on the serial console.
sed -i 's/^boot_serial=.*/boot_serial="YES"/' loader.conf
echo 'console="comconsole,vidconsole"' >> loader.conf
# pfSense's trimmed kernel does NOT auto-load virtio/em drivers in the
# installer (verified empirically: no vtbd/vtnet/em devices without these).
cat >> loader.conf <<'EOF'
virtio_load="YES"
virtio_pci_load="YES"
virtio_blk_load="YES"
if_vtnet_load="YES"
if_em_load="YES"
EOF

# --- Patch rc.local (verified against pfSense-CE-2.7.2 installer) ---
sed -ir '/^\texec 3>&1/,+6d' rc.local
sed -ir 's/IMODE=.*/IMODE=Install/; /IMODE=Install/{n;N;N;N;N;d}; /^exec 3>&1/d; s/bsddialog .* && reboot/reboot/' rc.local

# --- Patch auto (bsdinstall) ---
sed -ir 's/PARTMODE=.*/PARTMODE="Auto (UFS)"/; /PARTMODE="Auto (UFS)"/{n;N;N;N;N;N;d}' auto
sed -ir 's|^exec 3>&1|export PARTITIONS="DEFAULT"|; /export PARTITIONS=.*/a export nonInteractive="YES"' auto
# shellcheck disable=SC2016  # "$PARTITIONS" must stay literal in the patched bsdinstall script.
sed -ir 's|bsdinstall autopart|bsdinstall scriptedpart "$PARTITIONS"|; /bsdinstall fix_fstab.*/d' auto

# --- Fixed scriptedpart from FreeBSD 14.1 boot-only ISO ---
if [[ -n "${FREEBSD_ISO:-}" && -f "$FREEBSD_ISO" ]]; then
  FB="$FREEBSD_ISO"
else
  curl -L --fail -o freebsd.iso.xz "$FREEBSD_XZ_URL"
  xz -dk freebsd.iso.xz
  FB="$WORK/freebsd.iso"
fi
xorriso -osirrox on -indev "$FB" \
  -extract /usr/libexec/bsdinstall/scriptedpart scriptedpart >/dev/null 2>&1

# --- Graft into a copy of the source ISO ---
cp "$SRC" "$OUT"
growisofs -M "$OUT" -d -l -r -V "PFSENSE" \
  -graft-points \
  /usr/libexec/bsdinstall/scriptedpart=scriptedpart \
  /usr/libexec/bsdinstall/auto=auto \
  /boot/loader.conf=loader.conf \
  /etc/rc.local=rc.local

echo "unattended ISO ready: $OUT"
ls -lh "$OUT"
